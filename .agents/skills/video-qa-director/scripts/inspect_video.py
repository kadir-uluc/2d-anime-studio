#!/usr/bin/env python3
"""
Video QA Director — Teknik Denetim & Kare Çıkarma Betiği.
Kullanım:
  python3 inspect_video.py <video.mp4> --out-dir /tmp/qa_frames --frames 8
"""
import argparse
import json
import os
import re
import subprocess
import sys

ENGINE_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..", "..", "engine"))
if ENGINE_DIR not in sys.path:
    sys.path.insert(0, ENGINE_DIR)
from studio_config import load_project_config, resolve_audio_mastering_spec, resolve_project_dir  # noqa: E402

FFMPEG = "/opt/local/bin/ffmpeg" if os.path.exists("/opt/local/bin/ffmpeg") else "ffmpeg"
FFPROBE = "/opt/local/bin/ffprobe" if os.path.exists("/opt/local/bin/ffprobe") else "ffprobe"


def run_cmd(cmd):
    return subprocess.run(cmd, capture_output=True, text=True)


def main():
    ap = argparse.ArgumentParser(description="Video QA technical audit & frame extractor")
    ap.add_argument("video", help="Denetlenecek MP4 dosya yolu")
    ap.add_argument("--out-dir", required=True, help="Çıkarılacak PNG karelerin klasörü")
    ap.add_argument("--frames", type=int, default=8, help="Çıkarılacak kare sayısı (varsayılan: 8)")
    ap.add_argument("--manifest", help="Opsiyonel *_manifest.json (hedef aspect_ratio ve bilinçli audio_vacuum pencerelerini doğrular)")
    ap.add_argument("--project", help="Opsiyonel proje klasörü (project_config.json audio_mastering hedefi için)")
    ap.add_argument("--target-lufs", type=float, default=None, help="Beklenen hedef LUFS (varsayılan: project_config.json)")
    args = ap.parse_args()

    if not os.path.isfile(args.video):
        sys.exit(f"[QA_ERROR] Video bulunamadı: {args.video}")
    os.makedirs(args.out_dir, exist_ok=True)

    vacuum_windows = []
    dialogue_moments = []
    expected_canvas = None
    audio_spec = {"target_lufs": -24.0, "lufs_tol": 1.5, "true_peak_max": -1.5}
    try:
        proj_dir = resolve_project_dir(episode_json=args.manifest or args.video, project_dir=args.project)
        audio_spec = resolve_audio_mastering_spec(load_project_config(proj_dir))
    except Exception:
        pass

    target_lufs = args.target_lufs if args.target_lufs is not None else float(audio_spec["target_lufs"])
    lufs_tol = float(audio_spec.get("lufs_tol", 1.5))
    tp_max = float(audio_spec.get("true_peak_max", -1.5))

    if args.manifest and os.path.isfile(args.manifest):
        with open(args.manifest, encoding="utf-8") as mf:
            mdata = json.load(mf)
        expected_canvas = mdata.get("canvas")
        if args.target_lufs is None and mdata.get("target_lufs") is not None:
            target_lufs = float(mdata["target_lufs"])
        for sh in mdata.get("shots", []):
            if sh.get("audio_vacuum"):
                vacuum_windows.append((float(sh.get("start_s", 0.0)), float(sh.get("end_s", 0.0))))
            if any(cs.get("lip_sync") for cs in sh.get("character_states", [])):
                s0 = float(sh.get("start_s", 0.0))
                s1 = float(sh.get("end_s", s0 + 1.0))
                dialogue_moments.append({
                    "shot_id": sh.get("shot_id", ""),
                    "ts": round(0.5 * (s0 + s1), 2),
                })

    # 1. ffprobe stream & container info
    pr = run_cmd([FFPROBE, "-v", "error", "-show_format", "-show_streams", "-of", "json", args.video])
    if pr.returncode != 0:
        sys.exit(f"[QA_ERROR] ffprobe hatası: {pr.stderr}")
    info = json.loads(pr.stdout)
    v_stream = next((s for s in info.get("streams", []) if s.get("codec_type") == "video"), None)
    a_stream = next((s for s in info.get("streams", []) if s.get("codec_type") == "audio"), None)

    v_dur = float(v_stream.get("duration", info["format"].get("duration", 0))) if v_stream else 0.0
    a_dur = float(a_stream.get("duration", 0)) if a_stream else 0.0
    total_dur = float(info["format"].get("duration", v_dur))
    size_mb = round(os.path.getsize(args.video) / (1024 * 1024), 2)

    fps_str = v_stream.get("r_frame_rate", "0/1") if v_stream else "0/1"
    num, den = (int(x) for x in fps_str.split("/")) if "/" in fps_str else (float(fps_str), 1)
    fps = round(num / max(1, den), 3)

    # 2. Loudness (ebur128) + blackdetect + silencedetect in a single ffmpeg pass
    ff = run_cmd([
        FFMPEG, "-i", args.video,
        "-vf", "blackdetect=d=0.5:pix_th=0.10",
        "-af", "ebur128=peak=true,silencedetect=n=-45dB:d=2.5",
        "-f", "null", "-",
    ])
    err = ff.stderr

    i_m = re.findall(r"Integrated loudness:[\s\S]*?I:\s*([-\d.]+)\s*LUFS", err)
    tp_m = re.findall(r"True peak:[\s\S]*?Peak:\s*([-\d.]+)\s*dBFS", err)
    lufs = float(i_m[-1]) if i_m else None
    true_peak = float(tp_m[-1]) if tp_m else None

    blacks = [
        {"start": float(a), "end": float(b), "dur": float(c)}
        for a, b, c in re.findall(r"black_start:([\d.]+)\s+black_end:([\d.]+)\s+black_duration:([\d.]+)", err)
    ]
    silences = [
        {
            "start": max(0.0, round(float(a) - float(b), 3)),
            "end": float(a),
            "dur": float(b),
            "intentional_vacuum": any(v0 <= float(a) <= v1 + 0.5 for v0, v1 in vacuum_windows),
        }
        for a, b in re.findall(r"silence_end:\s*([\d.]+)\s*\|\s*silence_duration:\s*([\d.]+)", err)
    ]

    # 3. Extract evenly spaced frames + dialogue lip-sync inspection frames, verifying ffmpeg returncode
    n_frames = max(1, args.frames)
    t_start = min(0.8, total_dur * 0.05)
    t_end = max(t_start + 0.1, total_dur - 0.8)
    extracted = []
    frame_errors = []
    for k in range(n_frames):
        ts = t_start + (t_end - t_start) * (k / max(1, n_frames - 1)) if n_frames > 1 else total_dur * 0.5
        out_png = os.path.join(args.out_dir, f"frame_{k+1:02d}_{ts:05.1f}s.png")
        fr = run_cmd([FFMPEG, "-y", "-ss", f"{ts:.2f}", "-i", args.video, "-frames:v", "1", out_png])
        if fr.returncode != 0 or not os.path.isfile(out_png):
            frame_errors.append({"time_sec": round(ts, 2), "returncode": fr.returncode, "stderr": fr.stderr[-200:]})
        else:
            extracted.append({"time_sec": round(ts, 2), "path": out_png})

    dialogue_frames = []
    for dm in dialogue_moments[:6]:
        ts = min(max(0.1, dm["ts"]), max(0.2, total_dur - 0.1))
        out_png = os.path.join(args.out_dir, f"dlg_{dm['shot_id']}_{ts:05.1f}s.png")
        fr = run_cmd([FFMPEG, "-y", "-ss", f"{ts:.2f}", "-i", args.video, "-frames:v", "1", out_png])
        if fr.returncode != 0 or not os.path.isfile(out_png):
            frame_errors.append({"shot_id": dm["shot_id"], "time_sec": round(ts, 2), "returncode": fr.returncode})
        else:
            dialogue_frames.append({"shot_id": dm["shot_id"], "time_sec": round(ts, 2), "path": out_png})

    res_str = f"{v_stream['width']}x{v_stream['height']}" if v_stream else "NONE"
    exp_res = f"{expected_canvas['width']}x{expected_canvas['height']}" if isinstance(expected_canvas, dict) and expected_canvas.get("width") else None
    av_drift = round(abs(v_dur - a_dur), 3)
    unintended_silences = [s for s in silences if not s.get("intentional_vacuum")]

    checks = {
        "resolution": "pass" if (exp_res is None or res_str == exp_res) else "fail",
        "av_drift": "pass" if av_drift <= 0.15 else "fail",
        "loudness_lufs": "pass" if (lufs is not None and abs(lufs - target_lufs) <= lufs_tol) else "fail",
        "true_peak": "pass" if (true_peak is not None and true_peak <= tp_max) else "fail",
        "black_segments": "pass" if not blacks else "fail",
        "unintended_silences": "pass" if not unintended_silences else "fail",
        "frame_extraction": "pass" if not frame_errors else "fail",
    }
    all_tech_pass = all(v == "pass" for v in checks.values())
    decision = "ONAY_BEKLIYOR" if all_tech_pass else "REVİZYON"

    report = {
        "video": os.path.abspath(args.video),
        "size_mb": size_mb,
        "resolution": res_str,
        "expected_canvas": expected_canvas,
        "fps": fps,
        "video_dur_sec": round(v_dur, 3),
        "audio_dur_sec": round(a_dur, 3),
        "av_drift_sec": av_drift,
        "target_lufs": target_lufs,
        "integrated_lufs": lufs,
        "true_peak_dbfs": true_peak,
        "black_segments": blacks,
        "long_silences": silences,
        "checks": checks,
        "decision": decision,
        "görsel_inceleme_gerekli": True,
        "frame_extraction_errors": frame_errors,
        "extracted_frames": extracted,
        "dialogue_frames": dialogue_frames,
    }
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
