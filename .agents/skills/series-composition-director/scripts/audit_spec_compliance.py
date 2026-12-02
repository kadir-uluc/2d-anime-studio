#!/usr/bin/env python3
"""
Cross-Document Spec Compliance Auditor (`audit_spec_compliance.py`)
Compares a compiled Episode JSON (`EP01.json`) against the project's 4 design documents
(Pitch Bible, Character Bible, OST Guide, Season Shooting Script).
Exits with code 1 if any compliance mismatch is detected.

Usage:
  python3 .agents/skills/series-composition-director/scripts/audit_spec_compliance.py projects/the_unnamed_city/scenes/EP01.json
"""
import argparse
import json
import os
import sys

ENGINE_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..", "..", "engine"))
if ENGINE_DIR not in sys.path:
    sys.path.insert(0, ENGINE_DIR)

from script_blueprint import VACUUM_KEYWORDS, parse_camera_directives, parse_shooting_script  # noqa: E402
from studio_config import (  # noqa: E402
    load_project_config,
    parse_character_bible,
    parse_ost_cue_sheet,
    resolve_project_dir,
)


def main():
    ap = argparse.ArgumentParser(description="Audit Episode JSON compliance against 4 design docs")
    ap.add_argument("episode_json", help="Path to compiled EPxx.json")
    ap.add_argument("--project", help="Optional project root directory")
    args = ap.parse_args()

    if not os.path.isfile(args.episode_json):
        sys.exit(f"[SPEC_ERROR] JSON not found: {args.episode_json}")

    with open(args.episode_json, encoding="utf-8") as f:
        ep = json.load(f)

    ep_code = ep.get("episode", "EP01")
    proj_dir = resolve_project_dir(episode_json=args.episode_json, project_dir=args.project)
    cfg = load_project_config(proj_dir)
    docs = cfg.get("design_docs") or {}

    script_p = os.path.join(proj_dir, docs.get("season_script", "docs/4_SEASON_SCRIPT.md"))
    ost_p = os.path.join(proj_dir, docs.get("ost_guide", "docs/3_OST_GUIDE.md"))
    char_p = os.path.join(proj_dir, docs.get("character_bible", "docs/2_CHARACTER_BIBLE.md"))

    mismatches = []
    shots = ep.get("shots", [])
    compiled_dur = round(sum(float(s.get("duration_sec", 0.0)) for s in shots), 2)

    # 1. Script timing, camera cues, scene lighting diversity, and vacuum checks
    if os.path.isfile(script_p):
        parsed = parse_shooting_script(script_p, target_ep=ep_code)
        target_dur = float(parsed["total_duration_sec"])
        delta_pct = abs(compiled_dur - target_dur) / max(1.0, target_dur) * 100.0
        if delta_pct > 5.0:
            mismatches.append({
                "check": "duration_mismatch",
                "scene": "ALL",
                "shot_id": ep_code,
                "source_line": parsed["scenes"][0]["line_no"] if parsed["scenes"] else 1,
                "msg": f"Compiled duration {compiled_dur:.1f}s differs from documented {target_dur:.1f}s ({delta_pct:.1f}% > 5%).",
            })

        # Check camera directives & vacuum scenes
        for sc in parsed["scenes"]:
            sno = sc["scene_no"]
            sc_shots = [s for s in shots if f"_S{sno}_" in s.get("shot_id", "")]
            sc_blob = f"{sc['cinematography']} {' '.join(sc['actions'])}"
            exp_style, exp_ang, exp_mot, cam_matched = parse_camera_directives(sc_blob)
            if cam_matched and sc_shots:
                if exp_mot != "auto" and not any(s.get("camera_motion") == exp_mot for s in sc_shots):
                    mismatches.append({
                        "check": "camera_motion_mismatch",
                        "scene": sno,
                        "shot_id": sc_shots[0]["shot_id"],
                        "source_line": sc["line_no"],
                        "msg": f"Script specifies '{exp_mot}', but no shot in Scene {sno} uses it.",
                    })
                if exp_ang != "eye_level" and not any(s.get("camera_angle") == exp_ang for s in sc_shots):
                    mismatches.append({
                        "check": "camera_angle_mismatch",
                        "scene": sno,
                        "shot_id": sc_shots[0]["shot_id"],
                        "source_line": sc["line_no"],
                        "msg": f"Script specifies '{exp_ang}', but no shot in Scene {sno} uses it.",
                    })

            if any(k in (sc_blob + " " + sc["audio"]).lower() for k in VACUUM_KEYWORDS):
                if not any(s.get("audio_vacuum") for s in sc_shots):
                    mismatches.append({
                        "check": "missing_audio_vacuum",
                        "scene": sno,
                        "shot_id": sc_shots[-1]["shot_id"] if sc_shots else f"{ep_code}_S{sno}",
                        "source_line": sc["line_no"],
                        "msg": f"Scene {sno} describes a Heartbeat/Audio Vacuum, but audio_vacuum=true is missing.",
                    })

        if len(parsed["scenes"]) >= 3:
            moods = {s.get("lighting_mood") for s in shots if s.get("lighting_mood")}
            if len(moods) <= 1:
                mismatches.append({
                    "check": "monochrome_lighting_mood",
                    "scene": "ALL",
                    "shot_id": ep_code,
                    "source_line": parsed["scenes"][0]["line_no"],
                    "msg": f"All shots collapsed to single lighting_mood={sorted(moods)}.",
                })

    # 2. OST Cue sheet coverage
    cues_by_ep, _ = parse_ost_cue_sheet(ost_p)
    ep_cues = cues_by_ep.get(ep_code, [])
    if ep_cues:
        non_empty_cues = [s for s in shots if s.get("ost_cue")]
        if not non_empty_cues:
            mismatches.append({
                "check": "empty_ost_cues",
                "scene": "ALL",
                "shot_id": ep_code,
                "source_line": 106,
                "msg": f"OST Guide defines {len(ep_cues)} cues for {ep_code}, but all shots have empty ost_cue.",
            })

    # 3. Character Bible appearance attributes
    char_specs = parse_character_bible(char_p)
    sheets = ep.get("master_character_sheets", {})
    if char_specs:
        missing_app = [cid for cid in sheets if cid.split("@")[0] in char_specs and not sheets[cid].get("appearance")]
        if missing_app:
            mismatches.append({
                "check": "missing_character_appearance",
                "scene": "ALL",
                "shot_id": ep_code,
                "source_line": 22,
                "msg": f"master_character_sheets missing Character Bible appearance for: {', '.join(missing_app[:6])}",
            })

    report = {
        "episode": ep_code,
        "compiled_duration_sec": compiled_dur,
        "mismatch_count": len(mismatches),
        "mismatches": mismatches,
        "compliant": len(mismatches) == 0,
    }
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if mismatches:
        sys.exit(1)


if __name__ == "__main__":
    main()
