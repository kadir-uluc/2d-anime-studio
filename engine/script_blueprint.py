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

from studio_config import (  # noqa: E402
    load_project_config,
    parse_character_bible,
    parse_ost_cue_sheet,
    resolve_canonical_voices,
    resolve_project_dir,
)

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
    (("amber", "gold", "golden", "candle", "warm", "sunset", "sepia", "copper", "incandescent", "oil lamp"), "golden_bokeh"),
    (("emerald", "obsidian", "chiaroscuro", "crimson", "shadow", "neon", "high-contrast", "inferno", "boiler", "red alert"), "dramatic_rim"),
    (("fluorescent", "sickly", "interrogation", "clinical", "silver", "ice", "cold", "glamour", "steel", "limestone", "graphite"), "cold_glamour"),
    (("morning", "sun", "sunlight", "dawn", "daylight"), "morning_sun"),
    (("rain", "blue", "storm", "cobalt", "downpour", "gale", "mud", "drizzle", "torrential"), "rainy_blue"),
]

VACUUM_KEYWORDS = (
    "dead silent",
    "audio vacuum",
    "goes silent",
    "sound drops out",
    "thump... thump",
    "empty coffin",
    "hollow coffin",
    "frozen gaze",
    "silence tells",
    "heartbeat vacuum",
)


def _mmss_to_sec(s: str) -> float:
    m, sec = s.strip().split(":", 1)
    return int(m) * 60.0 + int(sec)


def _infer_lighting_mood(cine_line: str, palette_line: str, time_str: str, action_blob: str = "", ep_palette: str = "") -> str:
    # Prioritize scene-specific lighting/atmosphere text BEFORE episode-wide fallback palette
    scene_txt = f"{cine_line} {palette_line} {action_blob} {time_str}".lower()
    for keys, mood in PALETTE_TO_MOOD:
        if any(k in scene_txt for k in keys):
            return mood
    ep_txt = ep_palette.lower()
    for keys, mood in PALETTE_TO_MOOD:
        if any(k in ep_txt for k in keys):
            return mood
    if "day" in scene_txt or "morning" in scene_txt:
        return "morning_sun"
    return "luxury_night"


def parse_camera_directives(text: str, default_style: str = "medium_shot") -> tuple:
    """Parses camera style, angle, and motion cues from prose/cinematography lines."""
    low = (text or "").lower()
    style = default_style
    angle = "eye_level"
    motion = "auto"
    matched = False

    if "crane" in low or "vinç" in low:
        style = "establishing_wide"
        motion = "crane_down" if any(k in low for k in ("descend", "down", "into", "belly")) else "crane_up"
        matched = True
    if any(k in low for k in ("macro", "extreme close", "ultra-close", "ecu")):
        style = "extreme_close_up"
        motion = "push_in"
        matched = True
    elif any(k in low for k in ("over-the-shoulder", "over the shoulder", "ots")):
        style = "over_the_shoulder"
        matched = True
    elif any(k in low for k in ("close-up", "close up")):
        style = "close_up"
        matched = True
    elif any(k in low for k in ("wide shot", "wide ", "establishing", "sweeping", "panoramic")):
        style = "establishing_wide"
        matched = True

    if any(k in low for k in ("low angle", "low-angle", "tilting up", "tilt up", "looming", "towering")):
        angle = "low_angle"
        matched = True
    elif any(k in low for k in ("high angle", "high-angle", "tilting down", "tilt down", "looking down", "from above")):
        angle = "high_angle"
        matched = True
    elif "dutch" in low:
        angle = "dutch_angle"
        matched = True

    if any(k in low for k in ("tilt up", "tilting up")):
        motion = "tilt_up"
        matched = True
    elif any(k in low for k in ("tilt down", "tilting down")):
        motion = "tilt_down"
        matched = True
    elif any(k in low for k in ("track back", "pull back", "pulling back")):
        motion = "track_back"
        matched = True
    elif any(k in low for k in ("track", "push in", "push-in", "zoom in", "darts", "sweeping")):
        if motion == "auto":
            motion = "track_in"
        matched = True

    return style, angle, motion, matched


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
            cur["has_explicit_palette"] = bool(cur["palette"])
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


def _resolve_ost_cue_for_time(ep_code: str, mid_s: float, cfg: dict) -> str:
    cues = cfg.get("ost_cues") or {}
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

    # Auto-enrich OST cues & Character Bible appearance directly from design docs if missing in config
    if not cfg.get("ost_cues"):
        ost_rel = (cfg.get("design_docs") or {}).get("ost_guide", "docs/3_OST_GUIDE.md")
        ost_p = os.path.join(proj_dir, ost_rel)
        cues_doc, prompts_doc = parse_ost_cue_sheet(ost_p)
        if cues_doc:
            cfg["ost_cues"] = cues_doc
        if prompts_doc and not cfg.get("ost_prompts"):
            cfg["ost_prompts"] = prompts_doc

    char_doc_rel = (cfg.get("design_docs") or {}).get("character_bible", "docs/2_CHARACTER_BIBLE.md")
    char_bible_specs = parse_character_bible(os.path.join(proj_dir, char_doc_rel))

    enriched_sheets = {}
    for cid, cdata in cfg.get("characters", {}).items():
        sheet = dict(cdata)
        base_cid = cid.split("@")[0].lower()
        if base_cid in char_bible_specs and "appearance" not in sheet:
            sheet["appearance"] = char_bible_specs[base_cid]
        enriched_sheets[cid] = sheet

    def _char_appearance(cid_val: str) -> dict:
        base_c = cid_val.split("@")[0].lower()
        return enriched_sheets.get(cid_val, {}).get("appearance") or char_bible_specs.get(base_c, {})

    shots = []
    compile_warnings = []
    line_idx = 1

    for sc in parsed["scenes"]:
        loc_slug = "ENV_" + re.sub(r"[^A-Z0-9]+", "_", sc["location"].upper()).strip("_")
        bg_asset = loc_slug.lower()
        action_summary = " ".join(sc["actions"]) if sc["actions"] else f"Establishing view of {sc['location']}."
        mood = _infer_lighting_mood(
            sc["cinematography"],
            sc["palette"],
            sc["light_time"],
            action_blob=action_summary,
            ep_palette=parsed.get("episode_palette", ""),
        )
        if not sc.get("has_explicit_palette"):
            compile_warnings.append({
                "scene": sc["scene_no"],
                "type": "missing_scene_palette",
                "msg": f"Scene {sc['scene_no']} lacks explicit Palette line; inferred '{mood}' from scene actions/time.",
            })

        sfx = _infer_sfx(sc["audio"], sc["actions"])
        amb_prof = _infer_ambience_profile(sc["audio"], sc["actions"], mood, sc["int_ext"])
        sc_mid_s = 0.5 * (sc["start_s"] + sc["end_s"])
        ost_cue = _resolve_ost_cue_for_time(parsed["episode"], sc_mid_s, cfg)
        has_vacuum = any(k in (action_summary + " " + sc["audio"]).lower() for k in VACUUM_KEYWORDS)

        cam_style_sc, cam_angle_sc, cam_motion_sc, cam_matched = parse_camera_directives(
            f"{sc['cinematography']} {action_summary}", default_style="establishing_wide"
        )
        if not cam_matched:
            compile_warnings.append({
                "scene": sc["scene_no"],
                "type": "no_explicit_camera_directive",
                "msg": f"Scene {sc['scene_no']} has no explicit camera keyword; used defaults.",
            })

        sc_speakers = []
        for d in sc["dialogues"]:
            cid = d["speaker"].lower().replace(" ", "_")
            if cid not in sc_speakers:
                sc_speakers.append(cid)
        mid_cast = [c for c in sc_speakers if not char_ids or c in char_ids][:2]

        # Build dialogue shots first so we know exact spoken budget vs [MM:SS - MM:SS] scene duration
        dlg_shots = []
        for d_i, dlg in enumerate(sc["dialogues"]):
            lid = f"L{line_idx:02d}"
            line_idx += 1
            spk_l = dlg["speaker"].lower().replace(" ", "_")
            voice = voices.get(spk_l) or voices.get(dlg["speaker"].lower(), "")
            est_sec = max(1.8, round(len(dlg["text"].split()) / 2.4, 2))
            is_vo = dlg["is_vo"]
            other = [c for c in mid_cast if c != spk_l]
            two_pair = [spk_l, other[0]] if other else ([spk_l] if (not char_ids or spk_l in char_ids) else [])
            d_style, d_angle, d_motion, _ = parse_camera_directives(
                f"{dlg['parenthetical']} {sc['cinematography']}",
                default_style="over_the_shoulder" if len(two_pair) == 2 else "close_up",
            )
            if cam_angle_sc != "eye_level" and d_angle == "eye_level":
                d_angle = cam_angle_sc

            def _mk_state(char_id, does_lip):
                st = {
                    "character": char_id,
                    "pose_layer": "neutral",
                    "emotion_start": "neutral",
                    "emotion_end": "neutral",
                    "lip_sync": does_lip,
                    "micro_loops": ["breathing"],
                }
                app = _char_appearance(char_id)
                if app:
                    st["appearance"] = app
                return st

            shot_vac = has_vacuum and (d_i == len(sc["dialogues"]) - 1)
            if est_sec > 4.5 and len(dlg["text"].split()) >= 10:
                words = dlg["text"].split()
                half = len(words) // 2
                for part, dur_p, sub_p, focus_p in (
                    ("A", min(4.2, max(1.6, round(est_sec * 0.5, 2))), " ".join(words[:half]), "speaker"),
                    ("B", min(4.2, max(1.6, round(est_sec * 0.5, 2))), " ".join(words[half:]), "listener_reaction" if other else "speaker"),
                ):
                    dlg_shots.append({
                        "shot_id": f"{parsed['episode']}_S{sc['scene_no']}_{lid}_{part}",
                        "sequence_quarter": sc["quarter"],
                        "duration_sec": dur_p,
                        "shorts_hook_clip": export_shorts and sc["quarter"] in ("Q1", "Q3"),
                        "shorts_clip_id": "SHORTS_01" if (export_shorts and sc["quarter"] == "Q1") else ("SHORTS_02" if (export_shorts and sc["quarter"] == "Q3") else ""),
                        "_director_note": f"Audio-sync cut {part} | Subtext: {dlg['parenthetical']}",
                        "location_preset": loc_slug,
                        "lighting_mood": mood,
                        "ost_cue": ost_cue,
                        "ambience_profile": amb_prof,
                        "audio_vacuum": shot_vac and part == "B",
                        "camera_style": d_style if part == "A" else ("close_up" if other else "intense_push"),
                        "camera_angle": d_angle,
                        "camera_motion": d_motion if part == "A" else "track_in",
                        "impact_frame": False,
                        "visual_focus": focus_p,
                        "prop_state": "default",
                        "characters_in_frame": {"foreground": f"ots_{other[0]}_right" if (d_style == "over_the_shoulder" and other and part == "A") else "none", "midground": two_pair, "background": bg_asset},
                        "staging_and_interaction": action_summary if d_i == 0 else f"{dlg['speaker']} responds.",
                        "character_states": [_mk_state(c, focus_p == "speaker" and c == spk_l and not is_vo) for c in two_pair],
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
                dlg_shots.append({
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
                    "camera_style": d_style,
                    "camera_angle": d_angle,
                    "camera_motion": d_motion,
                    "impact_frame": False,
                    "visual_focus": "speaker",
                    "prop_state": "default",
                    "characters_in_frame": {"foreground": "none", "midground": two_pair, "background": bg_asset},
                    "staging_and_interaction": action_summary if d_i == 0 else f"{dlg['speaker']} delivers line.",
                    "character_states": [_mk_state(c, c == spk_l and not is_vo) for c in two_pair],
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

        # Allocate non-dialogue [MM:SS - MM:SS] duration across Opening + Action Beats so scene matches target runtime
        target_sc_dur = float(sc.get("duration_sec", 0.0))
        dlg_dur_sum = sum(float(s["duration_sec"]) for s in dlg_shots)
        rem_s = max(2.4, target_sc_dur - dlg_dur_sum) if target_sc_dur > 0 else 2.4

        open_dur = round(min(6.0, max(2.4, rem_s * 0.25 if rem_s > 8.0 else rem_s)), 2)
        left_s = round(max(0.0, rem_s - open_dur), 2)

        shots.append({
            "shot_id": f"{parsed['episode']}_S{sc['scene_no']}_OPEN",
            "sequence_quarter": sc["quarter"],
            "duration_sec": open_dur,
            "shorts_hook_clip": export_shorts and sc["quarter"] == "Q1",
            "shorts_clip_id": "SHORTS_01" if (export_shorts and sc["quarter"] == "Q1") else "",
            "_director_note": f"{sc.get('sequence') or sc['quarter']} Bridge: {sc['cinematography']} | Palette: {sc['palette']}",
            "location_preset": loc_slug,
            "location_time_caption": f"{sc['location'].upper()} — {sc['light_time']}",
            "lighting_mood": mood,
            "ost_cue": ost_cue,
            "ambience_profile": amb_prof,
            "audio_vacuum": False,
            "camera_style": cam_style_sc,
            "camera_angle": cam_angle_sc,
            "camera_motion": cam_motion_sc,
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

        # Interleave action/atmosphere beats if scene has remaining timestamp budget
        action_sentences = [ln.strip() for ln in sc["actions"] if ln.strip()] or [action_summary]
        beat_styles = ["medium_shot", "close_up", "establishing_wide", "extreme_close_up" if has_vacuum else "two_shot"]
        beat_angles = [cam_angle_sc if cam_angle_sc != "eye_level" else "eye_level", "low_angle", "high_angle", "eye_level"]
        beat_motions = [cam_motion_sc if cam_motion_sc != "auto" else "track_in", "track_back", "tilt_up", "auto"]
        act_idx = 1
        while left_s >= 1.5:
            b_dur = round(min(6.0, left_s) if left_s <= 7.5 else 5.0, 2)
            left_s = round(left_s - b_dur, 2)
            sent = action_sentences[(act_idx - 1) % len(action_sentences)]
            b_st, b_ang, b_mot, _ = parse_camera_directives(
                sent, default_style=beat_styles[(act_idx - 1) % len(beat_styles)]
            )
            if b_ang == "eye_level":
                b_ang = beat_angles[(act_idx - 1) % len(beat_angles)]
            if b_mot == "auto":
                b_mot = beat_motions[(act_idx - 1) % len(beat_motions)]
            is_vac_beat = has_vacuum and (not dlg_shots) and (left_s < 1.5)
            shots.append({
                "shot_id": f"{parsed['episode']}_S{sc['scene_no']}_ACT{act_idx:02d}",
                "sequence_quarter": sc["quarter"],
                "duration_sec": b_dur,
                "shorts_hook_clip": False,
                "shorts_clip_id": "",
                "_director_note": f"Timestamp action beat ({sc['start_s']:.0f}s-{sc['end_s']:.0f}s)",
                "location_preset": loc_slug,
                "lighting_mood": mood,
                "ost_cue": ost_cue,
                "ambience_profile": amb_prof,
                "audio_vacuum": is_vac_beat,
                "camera_style": b_st,
                "camera_angle": b_ang,
                "camera_motion": b_mot,
                "impact_frame": any(k in sent.lower() for k in ("bang", "crash", "slam", "crack", "lightning")),
                "visual_focus": "shared_prop" if any(k in sent.lower() for k in ("music box", "cog", "gear", "gun", "knife")) else "architecture_transition",
                "prop_state": "default",
                "characters_in_frame": {"foreground": "none", "midground": mid_cast[:1] if (mid_cast and act_idx % 2 == 0) else [], "background": bg_asset},
                "staging_and_interaction": sent,
                "character_states": [{"character": mid_cast[0], "pose_layer": "neutral", "emotion_start": "neutral", "emotion_end": "neutral", "lip_sync": False, "micro_loops": ["breathing"]}] if (mid_cast and act_idx % 2 == 0) else [],
                "sfx": _infer_sfx(sc["audio"], [sent]),
                "audio_ref": f"SILENT_ACT_{sc['scene_no']}_{act_idx:02d}" if is_vac_beat else f"TRANSITION_S{sc['scene_no']}_A{act_idx:02d}",
                "dialogue": {"speaker": "", "voice": "", "is_vo": False, "vocal_direction": "", "tts_text": "", "subtitle_en": ""},
            })
            act_idx += 1

        shots.extend(dlg_shots)

    compiled_dur = round(sum(float(s["duration_sec"]) for s in shots), 2)
    target_dur = round(float(parsed["total_duration_sec"]), 2)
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
        "target_duration_sec": target_dur,
        "compiled_duration_sec": compiled_dur,
        "duration_delta_sec": round(compiled_dur - target_dur, 2),
        "quarter_percentages": parsed["quarter_percentages"],
        "compile_warnings": compile_warnings,
        "master_character_sheets": enriched_sheets,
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
