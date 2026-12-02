"""
Universal Gemini 3.8 TTS Synthesizer (`engine/tts_synthesizer.py`)
Project-agnostic batch voice synthesizer with Onkyo single-model lock,
resume-safe `.wav` caching, and Gemini multimodal silence-snapped slicing.

Usage:
  python3 engine/tts_synthesizer.py projects/<slug>/scenes/EP01.json --dry-run
  python3 engine/tts_synthesizer.py projects/<slug>/scenes/EP02_V7_2_EN.json
"""
import argparse
import base64
import json
import os
import re
import struct
import subprocess
import sys
import time
import urllib.error
import urllib.request
import wave

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)

from studio_config import (  # noqa: E402
    DEFAULT_FFMPEG,
    REPO_ROOT,
    load_project_config,
    resolve_canonical_voices,
    resolve_project_dir,
)

FFMPEG = DEFAULT_FFMPEG
INTERACTIONS_URL = "https://generativelanguage.googleapis.com/v1beta/interactions"


def base_lid(aref: str) -> str:
    return re.sub(r"_[A-Z]$", "", aref)


def load_api_key(proj_dir: str = None) -> str:
    for env_name in ("GEMINI_API_KEY", "GOOGLE_API_KEY"):
        val = os.environ.get(env_name, "").strip()
        if val and not val.startswith("PASTE_"):
            return val
    candidates = [os.path.join(REPO_ROOT, ".env")]
    if proj_dir:
        candidates.insert(0, os.path.join(proj_dir, ".env"))
    for dotenv_path in candidates:
        if os.path.exists(dotenv_path):
            with open(dotenv_path, encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if line and not line.startswith("#") and "=" in line:
                        k, v = line.split("=", 1)
                        v = v.strip().strip("'").strip('"')
                        if k.strip() in ("GEMINI_API_KEY", "GOOGLE_API_KEY") and v and not v.startswith("PASTE_"):
                            return v
    raise RuntimeError("GEMINI_API_KEY bulunamadı! Lütfen .env dosyasına GEMINI_API_KEY=... ekleyin.")


def extract_episode_lines(ep_json: dict, canonical_voices: dict) -> list:
    lines = []
    seen = set()
    for sh in ep_json.get("shots", []):
        aref = sh.get("audio_ref", "")
        if not aref or aref.startswith("SILENT") or aref.startswith("MA_"):
            continue
        lid = base_lid(aref)
        if lid in seen:
            continue
        dlg = sh.get("dialogue", {})
        tts_txt = (dlg.get("tts_text") or "").strip()
        if not tts_txt:
            continue
        seen.add(lid)
        spk = dlg.get("speaker", "").replace(" (V.O.)", "").strip()
        voice = canonical_voices.get(spk.lower()) or dlg.get("voice")
        if not voice:
            raise RuntimeError(f"'{spk}' ({lid}) için ses tanımlı değil (`project_config.json` veya JSON `dialogue.voice` kontrol edin).")
        lines.append({
            "line_id": lid,
            "scene_id": sh["shot_id"].split("_")[0],
            "speaker": spk or "Narrator",
            "voice": voice,
            "is_vo": bool(dlg.get("is_vo", False)),
            "style": dlg.get("vocal_direction", "natural dramatic anime delivery"),
            "tts_text": tts_txt,
        })
    return lines


def group_lines_into_batches(lines: list, max_turns: int = 8) -> list:
    """Groups lines by scene first, chunking to `<= max_turns` per TTS request."""
    batches = []
    cur = []
    cur_scene = None
    for it in lines:
        if cur and (it["scene_id"] != cur_scene or len(cur) >= max_turns):
            batches.append(cur)
            cur = []
        cur_scene = it["scene_id"]
        cur.append(it)
    if cur:
        batches.append(cur)
    return batches


def call_38_tts(api_key: str, items: list, model: str) -> tuple:
    speakers = []
    for it in items:
        pair = (it["speaker"], it["voice"])
        if pair not in speakers:
            speakers.append(pair)
    multi = len(speakers) > 1
    content = []
    for i, it in enumerate(items):
        ann = {"type": "speech_metadata", "style": it["style"]}
        if multi:
            ann["speaker"] = it["speaker"]
        txt = it["tts_text"] + (" <long pause>" if i < len(items) - 1 else "")
        content.append({"type": "text", "text": txt, "annotations": [ann]})
    speech_cfg = {"speakers": [{"speaker": s, "voice": v} for s, v in speakers]} if multi else [{"voice": speakers[0][1]}]

    body = json.dumps({
        "model": model,
        "store": False,
        "input": [{"type": "user_input", "content": content}],
        "response_format": {"type": "audio"},
        "generation_config": {"speech_config": speech_cfg},
    }, ensure_ascii=False).encode("utf-8")

    for att in range(1, 5):
        req = urllib.request.Request(
            INTERACTIONS_URL,
            data=body,
            method="POST",
            headers={"Content-Type": "application/json; charset=utf-8", "x-goog-api-key": api_key},
        )
        try:
            with urllib.request.urlopen(req, timeout=180) as resp:
                res = json.loads(resp.read().decode("utf-8"))
            for st in res.get("steps", []):
                if st.get("type") == "model_output":
                    for c in st.get("content", []):
                        if c.get("type") == "audio" and c.get("data"):
                            return base64.b64decode(c["data"]), c.get("mime_type", ""), model
            raise RuntimeError(f"No audio block in response: {res}")
        except urllib.error.HTTPError as e:
            err = e.read().decode("utf-8", errors="replace")
            if e.code == 429 and ("per day" in err.lower() or "rpd" in err.lower()):
                raise RuntimeError(f"{model} daily RPD quota exhausted: {err[:240]}") from e
            if e.code in (429, 500, 502, 503, 504) and att < 4:
                wait_s = (22 if e.code == 429 else 8) * att
                print(f"  [HTTP {e.code} on {model}] sleeping {wait_s}s...")
                time.sleep(wait_s)
                continue
            raise RuntimeError(f"HTTP {e.code} on {model}: {err[:300]}") from e
    raise RuntimeError(f"TTS request failed on {model}")


def raw_audio_to_24k_wav(audio_bytes: bytes, dst_wav: str):
    if audio_bytes[:4] == b"RIFF":
        tmp = dst_wav + ".riff.wav"
        with open(tmp, "wb") as f:
            f.write(audio_bytes)
        subprocess.run([FFMPEG, "-y", "-i", tmp, "-ac", "1", "-ar", "24000", dst_wav], check=True, stderr=subprocess.DEVNULL)
        os.remove(tmp)
    else:
        with wave.open(dst_wav, "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(24000)
            wf.writeframes(audio_bytes)


def save_wav_to_44k_mono(wav_bytes: bytes, out_wav: str, is_vo: bool = False):
    raw_wav = out_wav + ".raw.wav"
    with open(raw_wav, "wb") as f:
        f.write(wav_bytes)
    af = "highpass=f=75,aecho=0.8:0.86:42:0.18,dynaudnorm=f=150:g=7" if is_vo else "highpass=f=75,dynaudnorm=f=150:g=7"
    subprocess.run([FFMPEG, "-y", "-i", raw_wav, "-af", af, "-ac", "1", "-ar", "44100", out_wav], check=True, stderr=subprocess.DEVNULL)
    os.remove(raw_wav)


def align_and_slice_batch(api_key: str, mono24k_wav: str, turn_items: list, out_dir: str, aligner_models=("gemini-3.5-flash-lite", "gemini-4-hydrogen")):
    with wave.open(mono24k_wav, "rb") as wf:
        sr = wf.getframerate()
        nf = wf.getnframes()
        smp = list(struct.unpack(f"<{nf}h", wf.readframes(nf)))
    total_dur = len(smp) / sr

    if len(turn_items) == 1:
        boundaries = []
    else:
        with open(mono24k_wav, "rb") as f:
            b64_wav = base64.b64encode(f.read()).decode("ascii")
        desc_lines = []
        for idx, it in enumerate(turn_items, start=1):
            clean_txt = re.sub(r"<[^>]+>", "", it["tts_text"]).strip()
            desc_lines.append(f"Turn {idx} ({it['line_id']} - {it['speaker']}): \"{clean_txt}\"")
        prompt = (
            f"This {total_dur:.2f}-second audio file contains {len(turn_items)} consecutive spoken dialogue turns:\n"
            + "\n".join(desc_lines)
            + f"\n\nReturn the exact split timestamps in seconds (`split_seconds`, array of {len(turn_items)-1} numbers) "
            f"marking the silence boundary AFTER Turn 1, AFTER Turn 2, ... up to AFTER Turn {len(turn_items)-1}."
        )
        out_txt = ""
        for align_model in aligner_models:
            payload = {
                "model": align_model,
                "store": False,
                "input": [{"type": "user_input", "content": [
                    {"type": "audio", "data": b64_wav, "mime_type": "audio/wav"},
                    {"type": "text", "text": prompt},
                ]}],
                "response_format": {
                    "type": "text",
                    "mime_type": "application/json",
                    "schema": {
                        "type": "object",
                        "properties": {"split_seconds": {"type": "array", "items": {"type": "number"}}},
                        "required": ["split_seconds"],
                    },
                },
            }
            for att in range(1, 4):
                req = urllib.request.Request(
                    INTERACTIONS_URL,
                    data=json.dumps(payload).encode("utf-8"),
                    headers={"Content-Type": "application/json; charset=utf-8", "x-goog-api-key": api_key},
                    method="POST",
                )
                try:
                    with urllib.request.urlopen(req, timeout=90) as resp:
                        res = json.loads(resp.read().decode("utf-8"))
                    for st in res.get("steps", []):
                        if st.get("type") == "model_output":
                            for c in st.get("content", []):
                                if c.get("type") == "text":
                                    out_txt += c.get("text", "")
                    break
                except urllib.error.HTTPError as e:
                    if e.code in (429, 500, 502, 503, 504) and att < 3:
                        time.sleep(6 * att)
                        continue
                    print(f"    [Aligner warn on {align_model}] HTTP {e.code}, trying next...")
                    break
            if out_txt:
                break
        if not out_txt:
            raise RuntimeError("Audio aligner failed on all models!")
        raw_splits = json.loads(out_txt)["split_seconds"]
        print(f"    [Aligner] split_seconds={raw_splits} (total={total_dur:.2f}s)")

        boundaries = []
        win = int(0.08 * sr)
        step = int(0.01 * sr)
        for t_est in raw_splits:
            c_idx = int(max(0.4, min(total_dur - 0.4, float(t_est))) * sr)
            lo = max(win, c_idx - int(0.55 * sr))
            hi = min(len(smp) - win, c_idx + int(0.55 * sr))
            best_p, best_e = c_idx, 1e18
            for p in range(lo, max(lo + step, hi), step):
                e = sum(abs(x) for x in smp[p - win // 2 : p + win // 2]) / win
                if e < best_e:
                    best_e = e
                    best_p = p
            boundaries.append(best_p)

    cuts = [0] + boundaries + [len(smp)]
    for idx, it in enumerate(turn_items):
        seg = smp[cuts[idx] : cuts[idx + 1]]
        a, b = 0, len(seg)
        while a < b - int(0.08 * sr) and abs(seg[a]) < 150:
            a += 1
        while b > a + int(0.08 * sr) and abs(seg[b - 1]) < 150:
            b -= 1
        seg = seg[max(0, a - int(0.04 * sr)) : min(len(seg), b + int(0.07 * sr))]
        tmp_seg = os.path.join(out_dir, f"_{it['line_id']}_tmp.wav")
        with wave.open(tmp_seg, "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(sr)
            wf.writeframes(struct.pack(f"<{len(seg)}h", *seg))
        with open(tmp_seg, "rb") as rf:
            b_data = rf.read()
        os.remove(tmp_seg)
        out_wav = os.path.join(out_dir, f"{it['line_id']}.wav")
        save_wav_to_44k_mono(b_data, out_wav, is_vo=it["is_vo"])
        print(f"    ✓ Word-aligned {it['line_id']}.wav ({len(seg)/sr:.2f}s, {it['speaker']})")


def verify_wavs(out_dir: str, lines: list) -> list:
    anomalies = []
    for it in lines:
        p = os.path.join(out_dir, f"{it['line_id']}.wav")
        if not os.path.isfile(p):
            anomalies.append((it["line_id"], "MISSING", 0.0, 0))
            continue
        with wave.open(p, "rb") as wf:
            sr = wf.getframerate()
            nf = wf.getnframes()
            dur = nf / float(sr)
            raw = wf.readframes(nf)
            smp = struct.unpack(f"<{nf * wf.getnchannels()}h", raw)
            pk = max(abs(x) for x in smp) if smp else 0
        wc = len(it["tts_text"].split())
        if pk < 500 or dur < 0.45 or dur > 12.5:
            anomalies.append((it["line_id"], f"wc={wc}", round(dur, 2), pk))
    print(f"[VerifyWAVs] Checked {len(lines)} WAVs | anomalies={len(anomalies)}: {anomalies}")
    return anomalies


def main():
    ap = argparse.ArgumentParser(description="Universal Gemini 3.8 TTS Episode Synthesizer (Onkyo Single-Model Lock)")
    ap.add_argument("episode_json", help="Episode JSON path")
    ap.add_argument("--project", help="Project root directory (auto-detected if omitted)")
    ap.add_argument("--out-dir", help="Output WAV directory (default: audio/<ep_stem>)")
    ap.add_argument("--model", help="Override TTS model (default from project_config.json or gemini-3.8-flash-tts)")
    ap.add_argument("--max-turns", type=int, help="Max dialogue turns per TTS batch (default: 8)")
    ap.add_argument("--dry-run", action="store_true", help="Inspect pending lines & batches without API calls")
    args = ap.parse_args()

    proj_dir = resolve_project_dir(episode_json=args.episode_json, project_dir=args.project)
    cfg = load_project_config(proj_dir)
    canonical_voices = resolve_canonical_voices(cfg)

    with open(args.episode_json, encoding="utf-8") as f:
        ep = json.load(f)

    ep_stem = os.path.splitext(os.path.basename(args.episode_json))[0].lower()
    out_dir = args.out_dir or os.path.join(cfg["paths"]["audio"], ep_stem)
    os.makedirs(out_dir, exist_ok=True)

    tts_model = args.model or cfg["tts"].get("model", "gemini-3.8-flash-tts")
    max_turns = args.max_turns or int(cfg["tts"].get("max_turns_per_batch", 8))

    lines = extract_episode_lines(ep, canonical_voices)
    pending = [it for it in lines if not os.path.isfile(os.path.join(out_dir, f"{it['line_id']}.wav"))]
    batches = group_lines_into_batches(pending, max_turns=max_turns)

    print(
        f"[UniversalTTS] Project={cfg['project_slug']} | Ep={ep.get('episode', ep_stem)} | "
        f"Model={tts_model} (Onkyo Locked) | Lines={len(lines)} | Cached={len(lines)-len(pending)} | "
        f"Pending={len(pending)} -> {len(batches)} TTS API call(s)"
    )
    if args.dry_run:
        for b_i, batch in enumerate(batches, start=1):
            print(f"  Batch {b_i}: {[x['line_id'] + ':' + x['speaker'] for x in batch]}")
        verify_wavs(out_dir, lines)
        return

    if not batches:
        print("[UniversalTTS] Tüm satırlar zaten önbellekte mevcut!")
        verify_wavs(out_dir, lines)
        return

    api_key = load_api_key(proj_dir)
    for b_i, batch in enumerate(batches, start=1):
        bname = f"B{b_i}_{batch[0]['line_id']}_{batch[-1]['line_id']}"
        print(f"  [{b_i}/{len(batches)}] Synthesizing {bname} ({len(batch)} turns via {tts_model})...")
        raw_bytes, _mime, used_m = call_38_tts(api_key, batch, model=tts_model)
        tmp_24k = os.path.join(out_dir, f"_{bname}_24k.wav")
        raw_audio_to_24k_wav(raw_bytes, tmp_24k)
        align_and_slice_batch(api_key, tmp_24k, batch, out_dir)
        os.remove(tmp_24k)
        print(f"    ✓ Batch {bname} finished ({used_m}).")
        time.sleep(2.5)

    verify_wavs(out_dir, lines)


if __name__ == "__main__":
    main()
