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
    r"^(?:#{1,6}\s*)?SCENE\s+(?P<no>[A-Za-z0-9_.-]+)\s*/\s*(?P<ie>INT/EXT|INT\.?\s*&\s*EXT\.?|INT|EXT)\s*[.\-]\s*"
    r"(?P<loc>.+?)\s*-\s*(?P<time>.+?)\s*"
    r"\[\s*(?P<t0>\d{1,2}:\d{2})\s*-\s*(?P<t1>\d{1,2}:\d{2})\s*\](?:\s*\[(?P<q>Q[1-4])\])?\s*$"
)
EPISODE_HDR_RE = re.compile(r"^#{1,3}\s*EPISODE\s+(?P<ep>\d+)\s*:\s*(?P<title>.+?)\s*$", re.IGNORECASE)
SEQUENCE_HDR_RE = re.compile(
    r"^#{1,4}\s*\[\s*(?P<t0>\d{1,2}:\d{2})\s*-\s*(?P<t1>\d{1,2}:\d{2})\s*\]\s*SEQUENCE\s+(?P<seq>\d+)\s*:\s*(?P<title>.+?)\s*$",
    re.IGNORECASE,
)
TRANSITION_PREFIXES = (
    "CUT TO:", "SMASH CUT TO:", "MATCH CUT TO:", "DISSOLVE TO:",
    "SOUND BRIDGE", "FADE OUT", "FADE TO BLACK", "WIPE TO:", "IRIS OUT",
)
UNOBSERVABLE_PATTERNS = [
    re.compile(r"\b(thinks to himself|thinks to herself|feels deep inside|secretly wonders|remembers in her mind|internally panics|decides silently)\b", re.IGNORECASE),
]

PALETTE_TO_MOOD = [
    (("rain", "blue", "storm", "cobalt", "downpour", "gale", "mud"), "rainy_blue"),
    (("emerald", "obsidian", "chiaroscuro", "crimson", "shadow", "neon", "high-contrast", "inferno", "boiler"), "dramatic_rim"),
    (("amber", "gold", "golden", "candle", "warm", "sunset", "sepia", "copper"), "golden_bokeh"),
    (("morning", "sun", "sunlight", "dawn", "daylight"), "morning_sun"),
    (("silver", "ice", "cold", "clinical", "glamour", "steel", "limestone", "graphite"), "cold_glamour"),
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


def _slice_episode_lines(lines: list, target_ep: str = None) -> tuple:
    """Extracts lines for a single episode from either a single-episode or full-season script."""
    ep_blocks = []
    cur_block = None
    for idx, ln in enumerate(lines):
        m_ep = EPISODE_HDR_RE.match(ln.strip())
        if m_ep:
            if cur_block is not None:
                ep_blocks.append(cur_block)
            ep_num = int(m_ep.group("ep"))
            cur_block = {
                "episode": f"EP{ep_num:02d}",
                "title": m_ep.group("title").strip(),
                "start": idx,
                "lines": [ln],
            }
        elif cur_block is not None:
            cur_block["lines"].append(ln)
    if cur_block is not None:
        ep_blocks.append(cur_block)

    if not ep_blocks:
        return None, None, lines

    if target_ep:
        norm = target_ep.strip().upper()
        if norm.isdigit():
            norm = f"EP{int(norm):02d}"
        for blk in ep_blocks:
            if blk["episode"] == norm:
                return blk["episode"], blk["title"], blk["lines"]
        raise ValueError(f"Episode '{target_ep}' bulunamadı. Mevcutlar: {[b['episode'] for b in ep_blocks]}")

    return ep_blocks[0]["episode"], ep_blocks[0]["title"], ep_blocks[0]["lines"]


def parse_shooting_script(md_path: str, target_ep: str = None) -> dict:
    """
    Parses BOTH:
      - 6-Module Shooting Scripts (`SCENE N / ... [Q1..Q4]`, `Cinematography:`, `Palette:`, `AUDIO:`)
      - Design-Bible Sequence Shooting Scripts (`## EPISODE N:`, `### [MM:SS] SEQUENCE`, `#### SCENE N / ...`, `*EPISODE CAPTION:*`)
    """
    with open(md_path, encoding="utf-8") as f:
        all_lines = [ln.rstrip("\n") for ln in f]

    blk_ep, blk_title, lines = _slice_episode_lines(all_lines, target_ep=target_ep)
    script_mode = "sequence_bible" if blk_ep else "six_module"

    title = blk_title or os.path.splitext(os.path.basename(md_path))[0]
    ep_code = blk_ep or "EP01"
    ep_palette = ""
    ep_audio_tex = ""
    ep_caption = ""

    for ln in lines[:25]:
        s = ln.strip()
        if not blk_ep:
            m_ep = re.search(r"\b(EP\d{2})\b", ln)
            if m_ep:
                ep_code = m_ep.group(1)
            if ln.startswith("# "):
                title = ln[2:].strip()
        if s.lower().startswith("**color palette:**"):
            ep_palette = s.split(":", 1)[1].strip("* ").strip()
        elif s.lower().startswith("**audio texture:**"):
            ep_audio_tex = s.split(":", 1)[1].strip("* ").strip()

    scenes = []
    cur = None
    cur_sequence = ""

    def flush_cur():
        if cur is not None:
            if not cur["palette"] and ep_palette:
                cur["palette"] = ep_palette
            if not cur["audio"] and ep_audio_tex:
                cur["audio"] = ep_audio_tex
            scenes.append(cur)

    i = 0
    while i < len(lines):
        raw = lines[i].strip()
        m_seq = SEQUENCE_HDR_RE.match(raw)
        if m_seq:
            cur_sequence = f"SEQ{int(m_seq.group('seq')):02d}: {m_seq.group('title').strip()}"
            i += 1
            continue

        m = SCENE_RE.match(raw)
        if m:
            flush_cur()
            t0 = _mmss_to_sec(m.group("t0"))
            t1 = _mmss_to_sec(m.group("t1"))
            cur = {
                "scene_no": m.group("no"),
                "sequence": cur_sequence,
                "int_ext": m.group("ie").replace(".", "").replace(" ", ""),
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

        if raw.lower().startswith("*episode caption:*") or raw.lower().startswith("*title card:*"):
            j = i + 1
            cap_parts = []
            while j < len(lines):
                nxt = lines[j].strip()
                if not nxt or set(nxt) <= {"=", "-", "*"}:
                    break
                cap_parts.append(nxt.strip("*\" "))
                j += 1
            ep_caption = " | ".join(cap_parts)
            i = j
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
            cur["audio"] = (cur["audio"] + "; " if cur["audio"] else "") + raw.split(":", 1)[1].strip()
            i += 1
            continue
        if any(raw.upper().startswith(tp) for tp in TRANSITION_PREFIXES):
            cur["transition"] = raw
            i += 1
            continue

        # Module 5: ALL-CAPS SPEAKER NAME (optional (V.O.) / (O.S.) or slash alias like KAEL / JULIAN)
        m_spk = re.match(r"^([A-Z][A-Z0-9_ /.-]{1,34})(\s*\((?:V\.O\.|O\.S\.)\))?\s*$", raw)
        if m_spk and raw.upper() == raw and not raw.startswith(("SCENE ", "MODULE ", "AUDIO:", "FADE ", "CUT ", "SMASH ", "MATCH ")):
            spk_raw = m_spk.group(1).strip()
            spk = spk_raw.split("/")[-1].strip().title()
            is_vo = bool(m_spk.group(2))
            parenthetical = ""
            speech_parts = []
            j = i + 1
            if j < len(lines) and lines[j].strip().startswith("(") and lines[j].strip().endswith(")"):
                parenthetical = lines[j].strip()[1:-1].strip()
                j += 1
            while j < len(lines):
                nxt = lines[j].strip()
                if not nxt or nxt.upper().startswith(TRANSITION_PREFIXES) or SCENE_RE.match(nxt) or SEQUENCE_HDR_RE.match(nxt):
                    break
                if nxt.lower().startswith(("*episode caption:*", "*title card:*")):
                    break
                if re.match(r"^([A-Z][A-Z0-9_ /.-]{1,34})(\s*\((?:V\.O\.|O\.S\.)\))?\s*$", nxt):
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

        # Otherwise Physical Action line
        cur["actions"].append(raw)
        i += 1

    flush_cur()
    total_dur = max([s["end_s"] for s in scenes] + [1.0])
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
        "script_mode": script_mode,
        "episode": ep_code,
        "title": title,
        "episode_palette": ep_palette,
        "episode_audio_texture": ep_audio_tex,
        "episode_caption": ep_caption,
        "total_duration_sec": total_dur,
        "quarter_percentages": {k: round(100.0 * v / total_dur, 1) for k, v in quarter_dur.items()},
        "scenes": scenes,
    }


def validate_script(parsed: dict) -> dict:
    """Runs verification checklist adapted to either 6-module or sequence_bible script mode."""
    scenes = parsed["scenes"]
    is_six_module = parsed.get("script_mode") == "six_module"
    errors = []
    warnings = []

    if not scenes:
        errors.append("Hiç 'SCENE <NO> / INT|EXT ... [MM:SS - MM:SS]' modülü bulunamadı.")

    props_seen = {}
    for sc in scenes:
        sno = sc["scene_no"]
        act_blob = " ".join(sc["actions"])
        if not sc["actions"]:
            warnings.append({"scene": sno, "check": "observable_action", "msg": "Fiziksel eylem satırı yok."})
        for rx in UNOBSERVABLE_PATTERNS:
            m = rx.search(act_blob)
            if m:
                errors.append({"scene": sno, "check": "observable_action", "msg": f"Görülemeyen iç düşünce fiili: '{m.group(0)}'"})

        for dlg in sc["dialogues"]:
            if not dlg["parenthetical"]:
                msg = f"{dlg['speaker']} satırında (duygu/alt-metin yönergesi) eksik."
                if is_six_module:
                    errors.append({"scene": sno, "check": "subtext_parenthetical", "msg": msg})
                else:
                    warnings.append({"scene": sno, "check": "subtext_parenthetical", "msg": msg})
            if not dlg["text"]:
                errors.append({"scene": sno, "check": "dialogue_text", "msg": f"{dlg['speaker']} konuşma metni boş."})

        for pm in re.findall(r"\[PROP:\s*([^\]]+)\]", act_blob, re.IGNORECASE):
            props_seen.setdefault(pm.strip(), []).append(sno)

        if is_six_module:
            if not sc["cinematography"] or not sc["palette"]:
                errors.append({"scene": sno, "check": "palette_consistency", "msg": "Module 2 'Cinematography:' veya 'Palette:' satırı eksik."})
            if not sc["audio"]:
                errors.append({"scene": sno, "check": "audio_layer", "msg": "Module 3 'AUDIO:' katmanı eksik."})
            if not sc["transition"]:
                errors.append({"scene": sno, "check": "audio_driven_cut", "msg": "Module 6 geçiş komutu ('CUT TO:', 'FADE OUT.' vb.) eksik."})

    q_pct = parsed["quarter_percentages"]
    non_zero_q = [q for q, pct in q_pct.items() if pct > 0]
    if is_six_module and len(non_zero_q) == 4:
        for q, pct in q_pct.items():
            if not (20.0 <= pct <= 30.0):
                warnings.append({"scene": q, "check": "runtime_25pct", "msg": f"{q} süresi %{pct:.1f} (hedef %20-%30 arası, +/-5% bütçe)"})

    return {
        "episode": parsed["episode"],
        "script_mode": parsed.get("script_mode", "six_module"),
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


def _infer_ambience_profile(audio_line: str, action_lines: list, mood: str, int_ext: str) -> str:
    txt = (audio_line + " " + " ".join(action_lines)).lower()
    if "mud" in txt or "cemetery" in txt or "sludge" in txt:
        return "rain_mud"
    if "downpour" in txt or "torrential" in txt or "lashes" in txt:
        return "rain_heavy"
    if "rain" in txt or "drizzle" in txt or mood == "rainy_blue":
        return "rain_muffled_interior" if "INT" in int_ext.upper() else "rain_soft"
    if "boiler" in txt or "furnace" in txt or "steam" in txt:
        return "boiler_rumble"
    if "drip" in txt or "dungeon" in txt or "subterranean" in txt:
        return "cavern_drip"
    if "rocking chair" in txt or "bone-dry" in txt:
        return "room_dry"
    if "wind" in txt or "EXT" in int_ext.upper():
        return "wind_night"
    return "room_quiet"


def _resolve_ost_cue_for_scene(ep_code: str, sc: dict, cfg: dict) -> str:
    cues = cfg.get("ost_cues") or {}
    mid_s = 0.5 * (sc["start_s"] + sc["end_s"])
    if isinstance(cues, dict):
        ep_cues = cues.get(ep_code, cues.get("default", []))
        if isinstance(ep_cues, list):
            for c in ep_cues:
                if float(c.get("start_s", -1)) <= mid_s <= float(c.get("end_s", -1)):
                    return c.get("cue", "")
    return ""


def compile_to_episode_json(parsed: dict, proj_dir: str, out_json: str) -> str:
    """Converts a validated Shooting Script (6-module or sequence_bible) into universal v7.2 `engine/pipeline.py` JSON."""
    cfg = load_project_config(proj_dir)
    voices = resolve_canonical_voices(cfg)
    char_ids = set(cfg.get("characters", {}).keys()) | set(voices.keys())
    export_shorts = bool(cfg.get("export_shorts", False))

    shots = []
    line_idx = 1

    for sc in parsed["scenes"]:
        loc_slug = "ENV_" + re.sub(r"[^A-Z0-9]+", "_", sc["location"].upper()).strip("_")
        bg_asset = loc_slug.lower()
        mood = _infer_lighting_mood(sc["cinematography"], sc["palette"], sc["light_time"])
        sfx = _infer_sfx(sc["audio"], sc["actions"])
        amb_prof = _infer_ambience_profile(sc["audio"], sc["actions"], mood, sc["int_ext"])
        ost_cue = _resolve_ost_cue_for_scene(parsed["episode"], sc, cfg)
        action_summary = " ".join(sc["actions"]) if sc["actions"] else f"Establishing view of {sc['location']}."
        has_vacuum = any(k in action_summary.lower() for k in ("dead silent", "audio vacuum", "goes silent", "thump... thump"))
        sc_speakers = []
        for d in sc["dialogues"]:
            cid = d["speaker"].lower().replace(" ", "_")
            if cid not in sc_speakers:
                sc_speakers.append(cid)
        mid_cast = [c for c in sc_speakers if not char_ids or c in char_ids][:2]

        # 1. Opening Establishing Wide Transition Shot for every scene
        shots.append({
            "shot_id": f"{parsed['episode']}_S{sc['scene_no']}_OPEN",
            "sequence_quarter": sc["quarter"],
            "duration_sec": 2.4,
            "shorts_hook_clip": export_shorts and sc["quarter"] == "Q1",
            "shorts_clip_id": "SHORTS_01" if (export_shorts and sc["quarter"] == "Q1") else "",
            "_director_note": f"{sc.get('sequence') or sc['quarter']} Bridge: {sc['cinematography']} | Palette: {sc['palette']}",
            "location_preset": loc_slug,
            "location_time_caption": f"{sc['location'].upper()} — {sc['light_time']}",
            "lighting_mood": mood,
            "ost_cue": ost_cue,
            "ambience_profile": amb_prof,
            "audio_vacuum": False,
            "camera_style": "establishing_wide",
            "camera_angle": "eye_level",
            "camera_motion": "auto",
            "impact_frame": False,
            "visual_focus": "architecture_transition",
            "prop_state": "default",
            "characters_in_frame": {"foreground": "none", "midground": [], "background": bg_asset},
            "staging_and_interaction": action_summary,
            "character_states": [],
            "sfx": sfx if sfx != "none" else ("city_wind" if "EXT" in sc["int_ext"].upper() else "none"),
            "audio_ref": f"TRANSITION_S{sc['scene_no']}",
            "dialogue": {"speaker": "", "voice": "", "is_vo": False, "vocal_direction": "", "tts_text": "", "subtitle_en": ""},
        })

        # 2. Dialogue shots (split >4.5s spoken turns cleanly into _A/_B cuts)
        for d_i, dlg in enumerate(sc["dialogues"]):
            lid = f"L{line_idx:02d}"
            line_idx += 1
            spk_l = dlg["speaker"].lower().replace(" ", "_")
            voice = voices.get(spk_l) or voices.get(dlg["speaker"].lower(), "")
            est_sec = max(1.8, round(len(dlg["text"].split()) / 2.4, 2))
            is_vo = dlg["is_vo"]
            other = [c for c in mid_cast if c != spk_l]
            two_pair = [spk_l, other[0]] if other else ([spk_l] if (not char_ids or spk_l in char_ids) else [])
            states_speaker = [
                {"character": c, "pose_layer": "neutral", "emotion_start": "neutral", "emotion_end": "neutral", "lip_sync": (c == spk_l and not is_vo), "micro_loops": ["breathing"]}
                for c in two_pair
            ]
            cstyle = "over_the_shoulder" if len(two_pair) == 2 else "close_up"
            shot_vac = has_vacuum and (d_i == len(sc["dialogues"]) - 1)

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
                        "shorts_hook_clip": export_shorts and sc["quarter"] in ("Q1", "Q3"),
                        "shorts_clip_id": "SHORTS_01" if (export_shorts and sc["quarter"] == "Q1") else ("SHORTS_02" if (export_shorts and sc["quarter"] == "Q3") else ""),
                        "_director_note": f"Audio-sync cut {part} | Subtext: {dlg['parenthetical']}",
                        "location_preset": loc_slug,
                        "lighting_mood": mood,
                        "ost_cue": ost_cue,
                        "ambience_profile": amb_prof,
                        "audio_vacuum": shot_vac and part == "B",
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
                    "shorts_hook_clip": export_shorts and sc["quarter"] in ("Q1", "Q4"),
                    "shorts_clip_id": "SHORTS_01" if (export_shorts and sc["quarter"] == "Q1") else ("SHORTS_03" if (export_shorts and sc["quarter"] == "Q4") else ""),
                    "_director_note": f"Subtext: {dlg['parenthetical']} | Transition: {sc['transition']}",
                    "location_preset": loc_slug,
                    "lighting_mood": mood,
                    "ost_cue": ost_cue,
                    "ambience_profile": amb_prof,
                    "audio_vacuum": shot_vac,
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
        "aspect_ratio": cfg.get("aspect_ratio", "16:9"),
        "export_shorts": cfg.get("export_shorts", False),
        "framerate": int(cfg.get("fps", 24)),
        "quarter_percentages": parsed["quarter_percentages"],
        "master_character_sheets": {cid: cfg["characters"][cid] for cid in cfg.get("characters", {})},
        "shots": shots,
    }
    with open(out_json, "w", encoding="utf-8") as f:
        json.dump(ep_payload, f, ensure_ascii=False, indent=2)
    return out_json


def main():
    ap = argparse.ArgumentParser(description="Universal Shooting Script Validator, Breakdown & Compiler")
    ap.add_argument("action", choices=["validate", "breakdown", "compile"], help="Action to run on the Shooting Script")
    ap.add_argument("script_md", help="Path to *_SCRIPT.md or Season Script markdown")
    ap.add_argument("--episode", help="Episode code inside multi-episode season script (e.g. EP01)")
    ap.add_argument("--project", help="Project root directory (auto-detected if omitted)")
    ap.add_argument("--out", help="Output path for breakdown or compiled JSON")
    args = ap.parse_args()

    parsed = parse_shooting_script(args.script_md, target_ep=args.episode)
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
