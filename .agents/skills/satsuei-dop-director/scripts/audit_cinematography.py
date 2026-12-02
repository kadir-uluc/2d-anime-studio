#!/usr/bin/env python3
"""
Satsuei Kantoku (Görüntü Yönetmeni / DOP) — Render Öncesi Sinematografi Denetim Betiği.
Kullanım:
  python3 audit_cinematography.py projects/<series_slug>/scenes/EP01.json
"""
import argparse
import collections
import json
import os
import sys

ENGINE_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..", "..", "engine"))
if ENGINE_DIR not in sys.path:
    sys.path.insert(0, ENGINE_DIR)
from studio_config import load_project_config, resolve_project_dir  # noqa: E402

LENS_MAP = {
    "establishing_wide": "35mm_ELS",
    "medium_shot": "42mm_MS",
    "two_shot": "50mm_MCU",
    "over_the_shoulder": "75mm_OTS",
    "close_up": "85mm_CU",
    "intense_push": "85mm_CU_push",
    "extreme_close_up": "110mm_ECU",
    "cutaway_insert": "50mm_insert",
}


def main():
    ap = argparse.ArgumentParser(description="Pre-render anime cinematography audit")
    ap.add_argument("episode_json", help="Denetlenecek bölüm JSON dosyası")
    ap.add_argument("--project", help="Opsiyonel proje kök klasörü")
    args = ap.parse_args()

    if not os.path.isfile(args.episode_json):
        sys.exit(f"[DOP_ERROR] JSON bulunamadı: {args.episode_json}")

    try:
        proj_dir = resolve_project_dir(episode_json=args.episode_json, project_dir=args.project)
        floating_blacklist = set(load_project_config(proj_dir).get("blacklisted_fg_tags", []))
    except Exception:
        floating_blacklist = set()

    with open(args.episode_json, encoding="utf-8") as f:
        ep = json.load(f)

    shots = ep.get("shots", [])
    style_counts = collections.Counter()
    mood_counts = collections.Counter()
    warnings = []

    prev_env = None
    prev_style = None
    style_run = 0
    prev_two_pair = None
    prev_mood = None

    for idx, sh in enumerate(shots):
        sid = sh.get("shot_id", f"SHOT_{idx:02d}")
        cstyle = sh.get("camera_style", "unknown")
        mood = sh.get("lighting_mood", "unknown")
        loc = sh.get("location_preset", "")
        fg = sh.get("characters_in_frame", {}).get("foreground", "none")
        mid = sh.get("characters_in_frame", {}).get("midground", [])

        style_counts[f"{cstyle} ({LENS_MAP.get(cstyle, '?')})"] += 1
        mood_counts[mood] += 1

        # 1. Floating cutout blacklist
        if fg in floating_blacklist:
            warnings.append({"shot_id": sid, "type": "FLOATING_PROP", "msg": f"Yasaklı uçan masa etiketi: '{fg}'"})

        # 2. Scene jump without establishing_wide
        if loc.startswith("ENV_"):
            if prev_env is not None and loc != prev_env and cstyle != "establishing_wide":
                warnings.append({"shot_id": sid, "type": "SCENE_JUMP", "msg": f"{prev_env} -> {loc} geçişinde establishing_wide yok"})
            if loc != prev_env:
                prev_two_pair = None
                prev_mood = None
            prev_env = loc

        # 3. Monotonous consecutive camera_style (4+ in a row)
        if cstyle == prev_style and cstyle not in ("cutaway_insert",):
            style_run += 1
            if style_run == 4:
                warnings.append({"shot_id": sid, "type": "MONOTONY", "msg": f"Art arda 4+ kez '{cstyle}' tekrarı (lens çeşitliliği önerilir)"})
        else:
            prev_style = cstyle
            style_run = 1

        # 4. 180-degree axis check on consecutive two_shots in same room
        if cstyle == "two_shot" and len(mid) == 2:
            pair = (mid[0], mid[1])
            if prev_two_pair and set(pair) == set(prev_two_pair) and pair != prev_two_pair:
                warnings.append({"shot_id": sid, "type": "AXIS_180_FLIP", "msg": f"180° aks kırılması: {prev_two_pair} -> {pair}"})
            prev_two_pair = pair

        # 5. Mood shift audit within same room (info if abrupt without shock/angry)
        if loc.startswith("ENV_") and prev_mood and mood != prev_mood:
            emos = {cs.get("emotion_end", "") for cs in sh.get("character_states", [])}
            if not (emos & {"surprised", "shock", "angry", "tearful"}):
                warnings.append({"shot_id": sid, "type": "MOOD_SHIFT", "msg": f"Aynı mekânda ışık değişimi ({prev_mood} -> {mood})"})
        if loc.startswith("ENV_"):
            prev_mood = mood

        # 6. V.O. / listener lip_sync hygiene
        is_vo = bool(sh.get("dialogue", {}).get("is_vo", False))
        is_listener = sh.get("visual_focus") == "listener_reaction"
        if is_vo or is_listener:
            for cs in sh.get("character_states", []):
                if cs.get("lip_sync"):
                    warnings.append({"shot_id": sid, "type": "VO_LIPSYNC", "msg": f"{cs['character']} için V.O./dinleyici planında lip_sync=True"})

        # 7. Max single-shot duration check (> 4.5s static shot risk)
        dur_s = float(sh.get("duration_sec", 0.0))
        if dur_s > 4.5 and cstyle not in ("establishing_wide",):
            warnings.append({"shot_id": sid, "type": "LONG_SINGLE_SHOT", "msg": f"Tek plan süresi uzun ({dur_s:.1f}s > 4.5s) — _A/_B kesme veya tepki planı önerilir"})

        # 8. Cross-check camera_angle / camera_motion against staging prose directives
        st_low = sh.get("staging_and_interaction", "").lower()
        cang = sh.get("camera_angle", "eye_level")
        cmot = sh.get("camera_motion", "auto")
        if "crane" in st_low and cmot == "auto":
            warnings.append({"shot_id": sid, "type": "SPEC_CAMERA_MISMATCH", "msg": "Metinde 'crane' geçiyor ama camera_motion='auto'"})
        if ("low angle" in st_low or "low-angle" in st_low) and cang == "eye_level":
            warnings.append({"shot_id": sid, "type": "SPEC_CAMERA_MISMATCH", "msg": "Metinde 'low angle' geçiyor ama camera_angle='eye_level'"})
        if ("high angle" in st_low or "high-angle" in st_low) and cang == "eye_level":
            warnings.append({"shot_id": sid, "type": "SPEC_CAMERA_MISMATCH", "msg": "Metinde 'high angle' geçiyor ama camera_angle='eye_level'"})
        if "dutch" in st_low and cang == "eye_level":
            warnings.append({"shot_id": sid, "type": "SPEC_CAMERA_MISMATCH", "msg": "Metinde 'dutch' geçiyor ama camera_angle='eye_level'"})
        if ("macro" in st_low or "extreme close" in st_low) and cstyle != "extreme_close_up":
            warnings.append({"shot_id": sid, "type": "SPEC_CAMERA_MISMATCH", "msg": f"Metinde 'macro/ECU' geçiyor ama camera_style='{cstyle}'"})

    report = {
        "episode": ep.get("episode", "UNKNOWN"),
        "total_shots": len(shots),
        "lens_distribution": dict(style_counts),
        "lighting_mood_distribution": dict(mood_counts),
        "warning_count": len(warnings),
        "warnings": warnings,
    }
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
