"""
Universal 6-Module Script Blueprint Parser, Tech-Cue Extractor, Writer's QC Validator,
and Pipeline JSON Compiler (`engine/script_blueprint.py`, v1.0 Standard).

Supports the 4-Tier Script Package:
  1. Pitch Bible (`1_PITCH_BIBLE.md`)
  2. 25% Beat Sheet (`*_BEAT_SHEET.md` — Q1..Q4 timing matrix +/-5%)
  3. 6-Module Shooting Script (`*_SCRIPT.md`)
  4. Tech Cue Breakdowns + Pipeline JSON (`scenes/*.json`)

CLI Usage:
  python3 engine/script_blueprint.py validate  projects/<slug>/scenes/EP01_SCRIPT.md
  python3 engine/script_blueprint.py breakdown projects/<slug>/scenes/EP01_SCRIPT.md
  python3 engine/script_blueprint.py compile   projects/<slug>/scenes/EP01_SCRIPT.md
"""
import argparse
import json
import os
import re
import sys

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)

from studio_config import load_project_config, resolve_canonical_voices, resolve_project_dir  # noqa: E402

SCENE_RE = re.compile(
    r"^SCENE\s+(?P<no>[A-Za-z0-9_.-]+)\s*/\s*(?P<ie>INT/EXT|INT|EXT)\s*[.\-]\s*"
    r"(?P<loc>.+?)\s*-\s*(?P<time>[A-Z0-9 /_]+?)\s*"
    r"\[\s*(?P<t0>\d{1,2}:\d{2})\s*-\s*(?P<t1>\d{1,2}:\d{2})\s*\](?:\s*\[(?P<q>Q[1-4])\])?\s*$"
)
TRANSITION_PREFIXES = (
    "CUT TO:", "SMASH CUT TO:", "MATCH CUT TO:", "DISSOLVE TO:",
    "SOUND BRIDGE", "FADE OUT", "FADE TO BLACK", "WIPE TO:", "IRIS OUT",
)
UNOBSERVABLE_PATTERNS = [
    re.compile(r"\b(thinks to himself|thinks to herself|feels deep inside|secretly wonders|remembers in her mind|internally panics|decides silently)\b", re.IGNORECASE),
]

PALETTE_TO_MOOD = [
    (("rain", "blue", "storm", "cobalt", "downpour"), "rainy_blue"),
    (("emerald", "obsidian", "chiaroscuro", "crimson", "shadow", "neon", "high-contrast"), "dramatic_rim"),
    (("amber", "gold", "golden", "candle", "warm", "sunset"), "golden_bokeh"),
    (("morning", "sun", "sunlight", "dawn", "daylight"), "morning_sun"),
    (("silver", "ice", "cold", "clinical", "glamour", "steel"), "cold_glamour"),
]


def _mmss_to_sec(s: str) -> float:
    m, sec = s.strip().split(":", 1)
    return int(m) * 60.0 + int(sec)


def _infer_lighting_mood(cine_line: str, palette_line: str, time_str: str) -> str:
    txt = f"{cine_line} {palette_line} {time_str}".lower()
    for keys, mood in PALETTE_TO_MOOD:
        if any(k in txt for k in keys):
            return mood
    if "day" in txt or "morning" in txt:
        return "morning_sun"
    return "luxury_night"


def _infer_sfx(audio_line: str, action_lines: list) -> str:
    joined = (audio_line + " " + " ".join(action_lines)).lower()
    for kw, tag in (
        ("glass_shatter", "glass_shatter"), ("shatter", "glass_shatter"),
        ("thunder", "thunder"), ("lightning", "thunder"),
        ("elevator", "elevator_chime"), ("footstep", "footsteps_marble"),
        ("heartbeat", "heartbeat"), ("clink", "clink"), ("roulette", "clink"),
        ("dossier", "dossier_slide"), ("wind", "city_wind"), ("rain", "city_wind"),
        ("slam", "body_thud"), ("thud", "body_thud"), ("chime", "bell_chime"),
    ):
        if kw in joined:
            return tag
    return "none"


def parse_shooting_script(md_path: str) -> dict:
    """Parses a 6-module Shooting Script Markdown file into structured scenes & cues."""
    with open(md_path, encoding="utf-8") as f:
        lines = [ln.rstrip("\n") for ln in f]

    title = os.path.splitext(os.path.basename(md_path))[0]
    ep_code = "EP01"
    for ln in lines[:25]:
        m_ep = re.search(r"\b(EP\d{2})\b", ln)
        if m_ep:
            ep_code = m_ep.group(1)
        if ln.startswith("# "):
            title = ln[2:].strip()

    scenes = []
    cur = None

    def flush_cur():
        if cur is not None:
            scenes.append(cur)

    i = 0
    while i < len(lines):
        raw = lines[i].strip()
        m = SCENE_RE.match(raw)
        if m:
            flush_cur()
            t0 = _mmss_to_sec(m.group("t0"))
            t1 = _mmss_to_sec(m.group("t1"))
            cur = {
                "scene_no": m.group("no"),
                "int_ext": m.group("ie"),
                "location": m.group("loc").strip(),
                "light_time": m.group("time").strip(),
                "start_s": t0,
                "end_s": t1,
                "duration_sec": max(1.0, t1 - t0),
                "declared_quarter": m.group("q"),
                "cinematography": "",
                "palette": "",
                "audio": "",
                "actions": [],
                "dialogues": [],
                "transition": "",
                "line_no": i + 1,
            }
            i += 1
            continue

        if cur is None:
            i += 1
            continue

        if not raw or set(raw) <= {"=", "-", "*"} or raw.startswith("#") or raw.startswith("```"):
            i += 1
            continue

        low = raw.lower()
        if low.startswith("cinematography:"):
            cur["cinematography"] = raw.split(":", 1)[1].strip()
            i += 1
            continue
        if low.startswith("palette:"):
            cur["palette"] = raw.split(":", 1)[1].strip()
            i += 1
            continue
        if low.startswith("audio:"):
            cur["audio"] = raw.split(":", 1)[1].strip()
            i += 1
            continue
        if any(raw.upper().startswith(tp) for tp in TRANSITION_PREFIXES):
            cur["transition"] = raw
            i += 1
            continue

        # Module 5: ALL-CAPS SPEAKER NAME (optional (V.O.))
        m_spk = re.match(r"^([A-Z][A-Z0-9_ ]{1,30})(\s*\(V\.O\.\))?\s*$", raw)
        if m_spk and raw.upper() == raw and not raw.startswith(("SCENE ", "MODULE ", "AUDIO:")):
            spk = m_spk.group(1).strip().title()
            is_vo = bool(m_spk.group(2))
            parenthetical = ""
            speech_parts = []
            j = i + 1
            if j < len(lines) and lines[j].strip().startswith("(") and lines[j].strip().endswith(")"):
                parenthetical = lines[j].strip()[1:-1].strip()
                j += 1
            while j < len(lines):
                nxt = lines[j].strip()
                if not nxt or nxt.upper().startswith(TRANSITION_PREFIXES) or SCENE_RE.match(nxt):
                    break
                if re.match(r"^([A-Z][A-Z0-9_ ]{1,30})(\s*\(V\.O\.\))?\s*$", nxt):
                    break
                speech_parts.append(nxt)
                j += 1
            cur["dialogues"].append({
                "speaker": spk,
                "is_vo": is_vo,
                "parenthetical": parenthetical,
                "text": " ".join(speech_parts).strip(),
                "line_no": i + 1,
            })
            i = j
            continue

        # Otherwise Module 4 Physical Action line
        cur["actions"].append(raw)
        i += 1

    flush_cur()
    total_dur = max([s["end_s"] for s in scenes] + [1.0])
    # Compute 25% sequence quarter allocation
    quarter_dur = {"Q1": 0.0, "Q2": 0.0, "Q3": 0.0, "Q4": 0.0}
    for s in scenes:
        q = s["declared_quarter"]
        if not q:
            ratio = ((s["start_s"] + s["end_s"]) * 0.5) / total_dur
            q = "Q1" if ratio < 0.25 else ("Q2" if ratio < 0.50 else ("Q3" if ratio < 0.75 else "Q4"))
        s["quarter"] = q
        quarter_dur[q] += s["duration_sec"]

    return {
        "source": os.path.abspath(md_path),
        "episode": ep_code,
        "title": title,
        "total_duration_sec": total_dur,
        "quarter_percentages": {k: round(100.0 * v / total_dur, 1) for k, v in quarter_dur.items()},
        "scenes": scenes,
    }


def validate_script(parsed: dict) -> dict:
    """Runs the 6-item Writer's Pre-Handoff Verification Checklist."""
    scenes = parsed["scenes"]
    errors = []
    warnings = []

    if not scenes:
        errors.append("Hiç 'SCENE <NO> / INT|EXT - ... [MM:SS - MM:SS]' modülü bulunamadı.")

    props_seen = {}
    for sc in scenes:
        sno = sc["scene_no"]
        # 1. Action is Observable (zero internal monologue in Module 4)
        act_blob = " ".join(sc["actions"])
        if not sc["actions"]:
            warnings.append({"scene": sno, "check": "observable_action", "msg": "Fiziksel eylem (Module 4) satırı yok."})
        for rx in UNOBSERVABLE_PATTERNS:
            m = rx.search(act_blob)
            if m:
                errors.append({"scene": sno, "check": "observable_action", "msg": f"Görülemeyen iç düşünce fiili: '{m.group(0)}'"})

        # 2. Subtext in Parentheticals
        for dlg in sc["dialogues"]:
            if not dlg["parenthetical"]:
                errors.append({"scene": sno, "check": "subtext_parenthetical", "msg": f"{dlg['speaker']} satırında (duygu/alt-metin yönergesi) eksik."})
            if not dlg["text"]:
                errors.append({"scene": sno, "check": "dialogue_text", "msg": f"{dlg['speaker']} konuşma metni boş."})

        # 3. Prop Continuity tracking ([PROP: ...] and italicized sound/prop cues)
        for pm in re.findall(r"\[PROP:\s*([^\]]+)\]", act_blob, re.IGNORECASE):
            props_seen.setdefault(pm.strip(), []).append(sno)

        # 4. Palette Consistency (Module 2)
        if not sc["cinematography"] or not sc["palette"]:
            errors.append({"scene": sno, "check": "palette_consistency", "msg": "Module 2 'Cinematography:' veya 'Palette:' satırı eksik."})

        # 5. Audio / Visual Cut Points (Module 3 & Module 6)
        if not sc["audio"]:
            errors.append({"scene": sno, "check": "audio_layer", "msg": "Module 3 'AUDIO:' katmanı eksik."})
        if not sc["transition"]:
            errors.append({"scene": sno, "check": "audio_driven_cut", "msg": "Module 6 geçiş komutu ('CUT TO:', 'FADE OUT.' vb.) eksik."})

    # 6. Runtime Compliance (+/-5% around 25% per quarter when 4 quarters exist)
    q_pct = parsed["quarter_percentages"]
    non_zero_q = [q for q, pct in q_pct.items() if pct > 0]
    if len(non_zero_q) == 4:
        for q, pct in q_pct.items():
            if not (20.0 <= pct <= 30.0):
                warnings.append({"scene": q, "check": "runtime_25pct", "msg": f"{q} süresi %{pct:.1f} (hedef %20-%30 arası, +/-5% bütçe)"})

    return {
        "episode": parsed["episode"],
        "scene_count": len(scenes),
        "total_duration_sec": parsed["total_duration_sec"],
        "quarter_percentages": q_pct,
        "props_tracked": props_seen,
        "error_count": len(errors),
        "warning_count": len(warnings),
        "errors": errors,
        "warnings": warnings,
        "handoff_ready": len(errors) == 0,
    }


def extract_tech_breakdown(parsed: dict) -> dict:
    """Generates Tier 4 Cross-Department Tech Cue Breakdown (Art, Sound, Props, Cast)."""
    environments = {}
    audio_cues = []
    props = []
    cast_lines = []

    for sc in parsed["scenes"]:
        loc_slug = "ENV_" + re.sub(r"[^A-Z0-9]+", "_", sc["location"].upper()).strip("_")
        environments[loc_slug] = {
            "slugline_location": sc["location"],
            "int_ext": sc["int_ext"],
            "light_time": sc["light_time"],
            "cinematography": sc["cinematography"],
            "palette": sc["palette"],
            "recommended_mood": _infer_lighting_mood(sc["cinematography"], sc["palette"], sc["light_time"]),
        }
        audio_cues.append({
            "scene": sc["scene_no"],
            "timecode": f"{sc['start_s']:.0f}s-{sc['end_s']:.0f}s",
            "quarter": sc["quarter"],
            "audio": sc["audio"],
            "sfx_token": _infer_sfx(sc["audio"], sc["actions"]),
            "transition": sc["transition"],
        })
        for pm in re.findall(r"\[PROP:\s*([^\]]+)\]", " ".join(sc["actions"]), re.IGNORECASE):
            props.append({"scene": sc["scene_no"], "prop": pm.strip()})
        for dlg in sc["dialogues"]:
            cast_lines.append({
                "scene": sc["scene_no"],
                "speaker": dlg["speaker"],
                "is_vo": dlg["is_vo"],
                "vocal_direction": dlg["parenthetical"],
                "word_count": len(dlg["text"].split()),
            })

    return {
        "episode": parsed["episode"],
        "title": parsed["title"],
        "quarter_percentages": parsed["quarter_percentages"],
        "environments": environments,
        "audio_cues": audio_cues,
        "props": props,
        "cast_lines": cast_lines,
    }


def compile_to_episode_json(parsed: dict, proj_dir: str, out_json: str) -> str:
    """Converts a validated 6-module Shooting Script into universal `engine/pipeline.py` JSON."""
    cfg = load_project_config(proj_dir)
    voices = resolve_canonical_voices(cfg)
    char_ids = list(cfg.get("characters", {}).keys())

    shots = []
    line_idx = 1

    for sc in parsed["scenes"]:
        loc_slug = "ENV_" + re.sub(r"[^A-Z0-9]+", "_", sc["location"].upper()).strip("_")
        bg_asset = loc_slug.lower()
        mood = _infer_lighting_mood(sc["cinematography"], sc["palette"], sc["light_time"])
        sfx = _infer_sfx(sc["audio"], sc["actions"])
        action_summary = " ".join(sc["actions"]) if sc["actions"] else f"Establishing view of {sc['location']}."
        sc_speakers = []
        for d in sc["dialogues"]:
            cid = d["speaker"].lower()
            if cid not in sc_speakers:
                sc_speakers.append(cid)
        mid_cast = [c for c in sc_speakers if not char_ids or c in char_ids][:2]

        # 1. Opening Establishing Wide Transition Shot for every scene
        shots.append({
            "shot_id": f"{parsed['episode']}_S{sc['scene_no']}_OPEN",
            "sequence_quarter": sc["quarter"],
            "duration_sec": 2.4,
            "shorts_hook_clip": sc["quarter"] == "Q1",
            "shorts_clip_id": "SHORTS_01" if sc["quarter"] == "Q1" else "",
            "_director_note": f"{sc['quarter']} Bridge: {sc['cinematography']} | Palette: {sc['palette']}",
            "location_preset": loc_slug,
            "location_time_caption": f"{sc['location'].upper()} — {sc['light_time']}",
            "lighting_mood": mood,
            "camera_style": "establishing_wide",
            "camera_angle": "eye_level",
            "camera_motion": "auto",
            "impact_frame": False,
            "visual_focus": "architecture_transition",
            "prop_state": "default",
            "characters_in_frame": {"foreground": "none", "midground": [], "background": bg_asset},
            "staging_and_interaction": action_summary,
            "character_states": [],
            "sfx": sfx if sfx != "none" else "city_wind",
            "audio_ref": f"TRANSITION_S{sc['scene_no']}",
            "dialogue": {"speaker": "", "voice": "", "is_vo": False, "vocal_direction": "", "tts_text": "", "subtitle_en": ""},
        })

        # 2. Dialogue shots (split >4.5s spoken turns cleanly into _A/_B cuts)
        for d_i, dlg in enumerate(sc["dialogues"]):
            lid = f"L{line_idx:02d}"
            line_idx += 1
            spk_l = dlg["speaker"].lower()
            voice = voices.get(spk_l, "")
            est_sec = max(1.8, round(len(dlg["text"].split()) / 2.4, 2))
            is_vo = dlg["is_vo"]
            other = [c for c in mid_cast if c != spk_l]
            two_pair = [spk_l, other[0]] if other else ([spk_l] if (not char_ids or spk_l in char_ids) else [])
            states_speaker = [
                {"character": c, "pose_layer": "neutral", "emotion_start": "neutral", "emotion_end": "neutral", "lip_sync": (c == spk_l and not is_vo), "micro_loops": ["breathing"]}
                for c in two_pair
            ]
            cstyle = "over_the_shoulder" if len(two_pair) == 2 else "close_up"

            if est_sec > 4.5 and len(dlg["text"].split()) >= 10:
                words = dlg["text"].split()
                half = len(words) // 2
                sub_a = " ".join(words[:half])
                sub_b = " ".join(words[half:])
                for part, dur_p, sub_p, focus_p in (
                    ("A", round(est_sec * 0.5, 2), sub_a, "speaker"),
                    ("B", round(est_sec * 0.5, 2), sub_b, "listener_reaction" if other else "speaker"),
                ):
                    st_p = [
                        {"character": c, "pose_layer": "neutral", "emotion_start": "neutral", "emotion_end": "neutral", "lip_sync": (focus_p == "speaker" and c == spk_l and not is_vo), "micro_loops": ["breathing"]}
                        for c in two_pair
                    ]
                    shots.append({
                        "shot_id": f"{parsed['episode']}_S{sc['scene_no']}_{lid}_{part}",
                        "sequence_quarter": sc["quarter"],
                        "duration_sec": min(4.2, max(1.6, dur_p)),
                        "shorts_hook_clip": sc["quarter"] in ("Q1", "Q3"),
                        "shorts_clip_id": "SHORTS_01" if sc["quarter"] == "Q1" else ("SHORTS_02" if sc["quarter"] == "Q3" else ""),
                        "_director_note": f"Audio-sync cut {part} | Subtext: {dlg['parenthetical']}",
                        "location_preset": loc_slug,
                        "lighting_mood": mood,
                        "camera_style": cstyle if part == "A" else ("close_up" if other else "intense_push"),
                        "camera_angle": "eye_level",
                        "camera_motion": "auto",
                        "impact_frame": False,
                        "visual_focus": focus_p,
                        "prop_state": "default",
                        "characters_in_frame": {"foreground": f"ots_{other[0]}_right" if (cstyle == "over_the_shoulder" and other and part == "A") else "none", "midground": two_pair, "background": bg_asset},
                        "staging_and_interaction": action_summary if d_i == 0 else f"{dlg['speaker']} responds.",
                        "character_states": st_p,
                        "sfx": "none",
                        "audio_ref": f"{lid}_{part}",
                        "dialogue": {
                            "speaker": f"{dlg['speaker']} (V.O.)" if is_vo else dlg["speaker"],
                            "voice": voice,
                            "is_vo": is_vo,
                            "vocal_direction": dlg["parenthetical"] if part == "A" else "",
                            "tts_text": dlg["text"] if part == "A" else "",
                            "subtitle_en": sub_p,
                        },
                    })
            else:
                shots.append({
                    "shot_id": f"{parsed['episode']}_S{sc['scene_no']}_{lid}",
                    "sequence_quarter": sc["quarter"],
                    "duration_sec": min(4.3, est_sec),
                    "shorts_hook_clip": sc["quarter"] in ("Q1", "Q4"),
                    "shorts_clip_id": "SHORTS_01" if sc["quarter"] == "Q1" else ("SHORTS_03" if sc["quarter"] == "Q4" else ""),
                    "_director_note": f"Subtext: {dlg['parenthetical']} | Transition: {sc['transition']}",
                    "location_preset": loc_slug,
                    "lighting_mood": mood,
                    "camera_style": cstyle,
                    "camera_angle": "eye_level",
                    "camera_motion": "auto",
                    "impact_frame": False,
                    "visual_focus": "speaker",
                    "prop_state": "default",
                    "characters_in_frame": {"foreground": "none", "midground": two_pair, "background": bg_asset},
                    "staging_and_interaction": action_summary if d_i == 0 else f"{dlg['speaker']} delivers line.",
                    "character_states": states_speaker,
                    "sfx": "none",
                    "audio_ref": lid,
                    "dialogue": {
                        "speaker": f"{dlg['speaker']} (V.O.)" if is_vo else dlg["speaker"],
                        "voice": voice,
                        "is_vo": is_vo,
                        "vocal_direction": dlg["parenthetical"],
                        "tts_text": dlg["text"],
                        "subtitle_en": dlg["text"],
                    },
                })

    os.makedirs(os.path.dirname(os.path.abspath(out_json)), exist_ok=True)
    ep_payload = {
        "project_title": cfg["series_title"],
        "episode": parsed["episode"],
        "engine_version": "v7.2_7role_studio",
        "title_en": parsed["title"],
        "language": cfg.get("subtitle_language", "en-US"),
        "aspect_ratio": "16:9_center_safe_9:16",
        "framerate": int(cfg.get("fps", 24)),
        "quarter_percentages": parsed["quarter_percentages"],
        "master_character_sheets": {cid: cfg["characters"][cid] for cid in cfg.get("characters", {})},
        "shots": shots,
    }
    with open(out_json, "w", encoding="utf-8") as f:
        json.dump(ep_payload, f, ensure_ascii=False, indent=2)
    return out_json


def main():
    ap = argparse.ArgumentParser(description="Universal 6-Module Script Validator, Breakdown & Compiler")
    ap.add_argument("action", choices=["validate", "breakdown", "compile"], help="Action to run on the Shooting Script")
    ap.add_argument("script_md", help="Path to *_SCRIPT.md")
    ap.add_argument("--project", help="Project root directory (auto-detected if omitted)")
    ap.add_argument("--out", help="Output path for breakdown or compiled JSON")
    args = ap.parse_args()

    parsed = parse_shooting_script(args.script_md)
    if args.action == "validate":
        rep = validate_script(parsed)
        print(json.dumps(rep, ensure_ascii=False, indent=2))
        if not rep["handoff_ready"]:
            sys.exit(1)
    elif args.action == "breakdown":
        bd = extract_tech_breakdown(parsed)
        out_p = args.out or os.path.join(os.path.dirname(os.path.abspath(args.script_md)), "breakdowns", f"{parsed['episode']}_TECH_CUES.json")
        os.makedirs(os.path.dirname(out_p), exist_ok=True)
        with open(out_p, "w", encoding="utf-8") as f:
            json.dump(bd, f, ensure_ascii=False, indent=2)
        print(json.dumps({"breakdown_written": out_p, "environments": list(bd["environments"].keys()), "audio_cues": len(bd["audio_cues"]), "cast_lines": len(bd["cast_lines"])}, ensure_ascii=False, indent=2))
    elif args.action == "compile":
        rep = validate_script(parsed)
        if not rep["handoff_ready"]:
            print(json.dumps(rep, ensure_ascii=False, indent=2))
            sys.exit(1)
        proj_dir = resolve_project_dir(episode_json=args.script_md, project_dir=args.project)
        out_json = args.out or os.path.join(os.path.dirname(os.path.abspath(args.script_md)), f"{parsed['episode']}.json")
        res = compile_to_episode_json(parsed, proj_dir, out_json)
        print(json.dumps({"compiled_json": res, "episode": parsed["episode"], "quarter_percentages": parsed["quarter_percentages"]}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
