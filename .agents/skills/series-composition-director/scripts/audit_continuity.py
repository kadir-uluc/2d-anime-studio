#!/usr/bin/env python3
"""
Series Composition (Dizi Kurgu & Devamlılık Şefi) — Çoklu Bölüm Devamlılık Denetim Betiği.
Kullanım:
  python3 audit_continuity.py projects/son_dugun_cani/scenes
"""
import argparse
import glob
import json
import os
import sys


def main():
    ap = argparse.ArgumentParser(description="Multi-episode anime series continuity audit")
    ap.add_argument("scenes_dir", help="Bölüm JSON dosyalarının bulunduğu klasör")
    args = ap.parse_args()

    files = sorted(glob.glob(os.path.join(args.scenes_dir, "EP*.json")))
    if not files:
        sys.exit(f"[SERIES_ERROR] Bölüm JSON bulunamadı: {args.scenes_dir}")

    episodes = []
    ref_sheets = None
    sheet_diffs = []

    for fp in files:
        with open(fp, encoding="utf-8") as f:
            ep = json.load(f)
        shots = ep.get("shots", [])
        if not shots:
            continue
        first_s = shots[0]
        last_s = shots[-1]
        est_dur = round(sum(float(s.get("duration_sec", 4.0)) for s in shots), 1)
        shorts_durs = {}
        for s in shots:
            if s.get("shorts_hook_clip") and s.get("shorts_clip_id"):
                val = s["shorts_clip_id"]
                cids = val if isinstance(val, list) else [x.strip() for x in str(val).split(",") if x.strip()]
                for cid in cids:
                    shorts_durs[cid] = round(shorts_durs.get(cid, 0.0) + float(s.get("duration_sec", 4.0)), 1)
        shorts_warnings = [f"{cid}: ~{dur}s > 30s limit" for cid, dur in sorted(shorts_durs.items()) if dur > 30.0]

        sheets = ep.get("master_character_sheets", {})
        if ref_sheets is None:
            ref_sheets = sheets
        else:
            for k, v in sheets.items():
                if k in ref_sheets and ref_sheets[k] != v:
                    sheet_diffs.append({"episode": ep.get("episode"), "character": k, "note": "Master character sheet tanımı değişmiş"})

        episodes.append({
            "file": os.path.basename(fp),
            "episode": ep.get("episode"),
            "title": ep.get("title_en", ""),
            "shots": len(shots),
            "est_duration_sec": est_dur,
            "shorts_clips": shorts_durs,
            "shorts_over_30s": shorts_warnings,
            "opening": {
                "location": first_s.get("location_preset"),
                "speaker": first_s.get("dialogue", {}).get("speaker"),
                "line": first_s.get("dialogue", {}).get("subtitle_en", ""),
            },
            "cliffhanger": {
                "location": last_s.get("location_preset"),
                "speaker": last_s.get("dialogue", {}).get("speaker"),
                "line": last_s.get("dialogue", {}).get("subtitle_en", ""),
            },
        })

    bridges = []
    for i in range(len(episodes) - 1):
        a, b = episodes[i], episodes[i + 1]
        bridges.append({
            "from": f"{a['episode']} ({a['cliffhanger']['location']})",
            "to": f"{b['episode']} ({b['opening']['location']})",
            "same_location": a["cliffhanger"]["location"] == b["opening"]["location"],
        })

    print(json.dumps({
        "episode_count": len(episodes),
        "episodes": episodes,
        "episode_bridges": bridges,
        "character_sheet_diffs": sheet_diffs,
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
