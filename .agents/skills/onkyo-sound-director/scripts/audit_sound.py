#!/usr/bin/env python3
"""
Onkyō Kantoku (Ses Yönetmeni) — Bölüm Ses, Kadro ve vocal_direction Denetim Betiği.
Kullanım:
  python3 audit_sound.py projects/son_dugun_cani/scenes/EP02_V6_2_EN.json --audio-dir projects/son_dugun_cani/audio/ep02_v6_en
"""
import argparse
import json
import os
import re
import sys

ENGINE_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..", "..", "engine"))
if ENGINE_DIR not in sys.path:
    sys.path.insert(0, ENGINE_DIR)
from studio_config import load_project_config, resolve_canonical_voices, resolve_project_dir  # noqa: E402


def load_cli_canonical_voices() -> dict:
    ep_arg = next((a for a in sys.argv[1:] if not a.startswith("-") and a.endswith(".json")), None)
    proj_arg = None
    if "--project" in sys.argv:
        idx_p = sys.argv.index("--project")
        if idx_p + 1 < len(sys.argv):
            proj_arg = sys.argv[idx_p + 1]
    try:
        proj_dir = resolve_project_dir(episode_json=ep_arg, project_dir=proj_arg)
        return resolve_canonical_voices(load_project_config(proj_dir))
    except Exception:
        return {}


CANONICAL_VOICES = load_cli_canonical_voices()
EPISODE_SEEN_VOICES = {}
FORBIDDEN_TIMBRE = [
    "baritone", "bass", "tenor", "soprano", "alto", "velvet", "velvety", "husky", "raspy",
    "gravelly", "smoky", "nasal", "youthful", "young", "elderly", "aged", "childlike",
    "girlish", "boyish", "deep-voiced", "deep voice", "high-pitched", "low-pitched",
]


def base_lid(aref: str) -> str:
    return re.sub(r"_[A-Z]$", "", aref)


def main():
    ap = argparse.ArgumentParser(description="Anime sound director (Onkyo Kantoku) audit")
    ap.add_argument("episode_json")
    ap.add_argument("--audio-dir", help="Opsiyonel WAV klasörü (eksik ses kontrolü için)")
    ap.add_argument("--project", help="Opsiyonel proje kök klasörü")
    args = ap.parse_args()

    if not os.path.isfile(args.episode_json):
        sys.exit(f"[ONKYO_ERROR] JSON bulunamadı: {args.episode_json}")

    with open(args.episode_json, encoding="utf-8") as f:
        ep = json.load(f)

    shots = ep.get("shots", [])
    voice_mismatches = []
    timbre_warnings = []
    unknown_speakers = set()
    lids = set()
    vo_count = 0

    for sh in shots:
        sid = sh.get("shot_id", "")
        aref = sh.get("audio_ref", "")
        if aref.startswith(("TRANSITION", "SILENT", "MA_")) or aref == "TITLE":
            continue
        lid = base_lid(aref)
        lids.add(lid)
        dlg = sh.get("dialogue", {})
        if dlg.get("is_vo"):
            vo_count += 1
        spk = dlg.get("speaker", "").replace("(V.O.)", "").strip()
        if spk:
            k_spk = spk.lower()
            expected = CANONICAL_VOICES.get(k_spk)
            if CANONICAL_VOICES:
                if not expected:
                    unknown_speakers.add(spk)
                elif dlg.get("voice") and dlg["voice"] != expected:
                    voice_mismatches.append({"shot_id": sid, "line_id": lid, "speaker": spk, "found": dlg["voice"], "expected": expected})
            elif dlg.get("voice"):
                seen_v = EPISODE_SEEN_VOICES.setdefault(k_spk, dlg["voice"])
                if dlg["voice"] != seen_v:
                    voice_mismatches.append({"shot_id": sid, "line_id": lid, "speaker": spk, "found": dlg["voice"], "expected": seen_v})

        vdir = dlg.get("vocal_direction", "")
        if vdir:
            hits = [t for t in FORBIDDEN_TIMBRE if re.search(rf"\b{re.escape(t)}\b", vdir, re.IGNORECASE)]
            if hits:
                timbre_warnings.append({"shot_id": sid, "line_id": lid, "terms": hits, "vocal_direction": vdir})

    missing_wavs = []
    if args.audio_dir:
        for lid in sorted(lids):
            p = os.path.join(args.audio_dir, f"{lid}.wav")
            if not (os.path.isfile(p) and os.path.getsize(p) > 4000):
                missing_wavs.append(lid)

    report = {
        "episode": ep.get("episode", "UNKNOWN"),
        "unique_audio_lines": len(lids),
        "vo_shots": vo_count,
        "unknown_speakers": sorted(unknown_speakers),
        "voice_mismatch_count": len(voice_mismatches),
        "voice_mismatches": voice_mismatches,
        "timbre_drift_risk_count": len(timbre_warnings),
        "timbre_drift_risks": timbre_warnings,
        "missing_wavs": missing_wavs if args.audio_dir else "not_checked",
    }
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
