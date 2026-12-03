"""
Universal Studio Configuration & Dynamic Asset Discovery (`engine/studio_config.py`).
Eliminates hardcoded project names, character specs, voices, and insert maps so the
2D Layered Rig Anime Pipeline works identically across any series under `projects/<slug>/`.
"""
import json
import os
import re
import shutil

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
SHARED_ASSETS_DIR = os.path.join(REPO_ROOT, "assets")
SHARED_OST_DIR = os.path.join(REPO_ROOT, "audio", "ost")

DEFAULT_FFMPEG = shutil.which("ffmpeg") or "/opt/local/bin/ffmpeg"
DEFAULT_FFPROBE = shutil.which("ffprobe") or "/opt/local/bin/ffprobe"
DEFAULT_BLENDER = shutil.which("blender") or "/Applications/Blender.app/Contents/MacOS/Blender"


def resolve_project_dir(episode_json: str = None, project_dir: str = None) -> str:
    """Finds the root directory of a project from an explicit `--project` path or an episode JSON path."""
    if project_dir:
        return os.path.abspath(project_dir)
    if episode_json:
        cur = os.path.dirname(os.path.abspath(episode_json))
        for _ in range(5):
            if os.path.isfile(os.path.join(cur, "project_config.json")) or os.path.isdir(os.path.join(cur, "assets")):
                return cur
            parent = os.path.dirname(cur)
            if parent == cur:
                break
            cur = parent
        # Fallback: parent of `scenes/` if present, else parent of the JSON file
        jdir = os.path.dirname(os.path.abspath(episode_json))
        if os.path.basename(jdir) == "scenes":
            return os.path.dirname(jdir)
        return jdir
    # Last resort: single project under `projects/` if there is only one
    projs_root = os.path.join(REPO_ROOT, "projects")
    if os.path.isdir(projs_root):
        subs = [
            os.path.join(projs_root, d)
            for d in sorted(os.listdir(projs_root))
            if os.path.isdir(os.path.join(projs_root, d)) and not d.startswith(".")
        ]
        if len(subs) == 1:
            return subs[0]
    raise RuntimeError("Proje klasörü belirlenemedi. `--project <proje_dizini>` veya proje içi bölüm JSON yolu verin.")


def _abs_in_proj(proj_dir: str, rel_or_abs: str) -> str:
    if os.path.isabs(rel_or_abs):
        return rel_or_abs
    return os.path.abspath(os.path.join(proj_dir, rel_or_abs))


ASPECT_RATIO_PRESETS = {
    "16:9": (1920, 1080, False),
    "16:9_center_safe_9:16": (1920, 1080, False),
    "2.39:1": (1920, 804, False),
    "2.39:1_anamorphic": (1920, 804, False),
    "2.39:1_letterbox": (1920, 1080, True),
    "2.35:1": (1920, 816, False),
    "9:16": (1080, 1920, False),
}


def resolve_canvas_spec(cfg: dict, ep: dict = None) -> dict:
    """
    Resolves output resolution and letterbox framing strictly from episode JSON / project_config.json
    (which are populated from the project's Pitch/Character design documents).
    """
    ep = ep or {}
    ar_raw = str(ep.get("aspect_ratio") or cfg.get("aspect_ratio") or "16:9").strip()
    ar_key = ar_raw.lower().replace(" ", "")

    res_override = ep.get("resolution")
    if not res_override and ep.get("width") and ep.get("height"):
        res_override = [ep["width"], ep["height"]]
    if not res_override:
        res_override = cfg.get("resolution")
    if isinstance(res_override, (list, tuple)) and len(res_override) == 2:
        w, h = int(res_override[0]), int(res_override[1])
        letterbox = bool(ep.get("letterbox", cfg.get("letterbox", "letterbox" in ar_key)))
    elif ar_key in ASPECT_RATIO_PRESETS:
        w, h, letterbox = ASPECT_RATIO_PRESETS[ar_key]
    elif ":" in ar_key:
        try:
            num_s, den_s = ar_key.split(":", 1)
            ratio = float(num_s) / max(0.01, float(den_s))
            if ratio >= 1.0:
                w = 1920
                h = max(2, int(round(w / ratio)) // 2 * 2)
            else:
                h = 1920
                w = max(2, int(round(h * ratio)) // 2 * 2)
            letterbox = "letterbox" in ar_key
        except ValueError:
            w, h, letterbox = 1920, 1080, False
    else:
        w, h, letterbox = 1920, 1080, False

    export_shorts = ep.get("export_shorts")
    if export_shorts is None:
        export_shorts = cfg.get("export_shorts")
    if export_shorts is None:
        export_shorts = ("9:16" in ar_key)

    return {
        "aspect_ratio": ar_raw,
        "width": w,
        "height": h,
        "letterbox_239": letterbox,
        "export_shorts": bool(export_shorts),
    }


def load_project_config(proj_dir: str) -> dict:
    """Loads `<proj_dir>/project_config.json` with clean studio defaults."""
    proj_dir = os.path.abspath(proj_dir)
    cfg_path = os.path.join(proj_dir, "project_config.json")
    raw = {}
    if os.path.isfile(cfg_path):
        with open(cfg_path, encoding="utf-8") as f:
            raw = json.load(f)

    p_cfg = raw.get("paths", {})
    common_rel = p_cfg.get("common_sprites", "assets/common_sprites")
    common_cand = _abs_in_proj(proj_dir, common_rel)
    if not os.path.isdir(common_cand):
        shared_common = os.path.join(SHARED_ASSETS_DIR, "common_sprites")
        if os.path.isdir(shared_common):
            common_cand = shared_common

    ost_cand = _abs_in_proj(proj_dir, p_cfg.get("ost", "audio/ost"))

    paths = {
        "project_dir": proj_dir,
        "environments": _abs_in_proj(proj_dir, p_cfg.get("environments", "assets/environments")),
        "v3_rig": _abs_in_proj(proj_dir, p_cfg.get("v3_rig", "assets/v3_rig")),
        "v6_rig": _abs_in_proj(proj_dir, p_cfg.get("v6_rig", "assets/v6_rig")),
        "common_sprites": common_cand,
        "audio": _abs_in_proj(proj_dir, p_cfg.get("audio", "audio")),
        "ost": ost_cand,
        "scenes": _abs_in_proj(proj_dir, p_cfg.get("scenes", "scenes")),
        "output": _abs_in_proj(proj_dir, p_cfg.get("output", "output")),
    }

    tts_cfg = {
        "model": "gemini-3.8-flash-tts",
        "max_turns_per_batch": 8,
    }
    tts_cfg.update(raw.get("tts", {}))

    return {
        "project_slug": raw.get("project_slug", os.path.basename(proj_dir)),
        "series_title": raw.get("series_title", os.path.basename(proj_dir).replace("_", " ").title()),
        "subtitle_language": raw.get("subtitle_language", "en-US"),
        "fps": int(raw.get("fps", 24)),
        "aspect_ratio": raw.get("aspect_ratio", "16:9"),
        "resolution": raw.get("resolution"),
        "letterbox": raw.get("letterbox", False),
        "export_shorts": raw.get("export_shorts"),
        "episode_duration_sec": raw.get("episode_duration_sec", 600),
        "design_docs": raw.get("design_docs", {}),
        "paths": paths,
        "characters": raw.get("characters", {}),
        "voices": raw.get("voices", {}),
        "inserts": raw.get("inserts", {}),
        "title_cards": raw.get("title_cards", {}),
        "lighting_moods": raw.get("lighting_moods", {}),
        "ost_mood_map": raw.get("ost_mood_map", {}),
        "ost_cues": raw.get("ost_cues", {}),
        "ost_prompts": raw.get("ost_prompts", {}),
        "audio_mastering": raw.get("audio_mastering", {}),
        "default_bgm": raw.get("default_bgm", "default_bgm"),
        "blacklisted_fg_tags": raw.get("blacklisted_fg_tags", []),
        "tts": tts_cfg,
        "_config_path": cfg_path if os.path.isfile(cfg_path) else None,
    }


def _mmss_sec(txt: str) -> float:
    m, s = txt.strip().split(":", 1)
    return int(m) * 60.0 + int(s)


def parse_ost_cue_sheet(ost_md_path: str) -> tuple:
    """Parses `| Ep | Cue Title | Timestamp | Instrumentation | ... |` and Leitmotif sections from OST Guide."""
    if not ost_md_path or not os.path.isfile(ost_md_path):
        return {}, {}
    with open(ost_md_path, encoding="utf-8") as f:
        lines = f.read().splitlines()

    cues_by_ep = {}
    row_re = re.compile(
        r"^\|\s*\*{0,2}(?P<ep>\d{1,2})\*{0,2}\s*\|\s*\*?(?P<title>[^|*]+?)\*?\s*\|\s*"
        r"(?P<t0>\d{1,2}:\d{2})\s*[–-]\s*(?P<t1>\d{1,2}:\d{2})\s*\|\s*(?P<inst>[^|]+?)\|"
    )
    for ln in lines:
        m = row_re.match(ln.strip())
        if not m:
            continue
        ep_code = f"EP{int(m.group('ep')):02d}"
        title = m.group("title").strip()
        cue_slug = "cue_" + re.sub(r"[^a-z0-9]+", "_", title.lower()).strip("_")
        cues_by_ep.setdefault(ep_code, []).append({
            "title": title,
            "cue": cue_slug,
            "start_s": _mmss_sec(m.group("t0")),
            "end_s": _mmss_sec(m.group("t1")),
            "instrumentation": m.group("inst").strip(),
        })

    prompts = {}
    cur_key = None
    cur_parts = []
    for ln in lines:
        m_lm = re.match(r'^#{2,5}\s*LEITMOTIF\s+\d+\s*:\s*"([^"]+)"', ln.strip(), re.IGNORECASE)
        if m_lm:
            if cur_key and cur_parts:
                prompts[cur_key] = "Instrumental anime score, " + " ".join(cur_parts)[:360]
            cur_key = "ost_" + re.sub(r"[^a-z0-9]+", "_", m_lm.group(1).lower().strip()).strip("_")
            cur_parts = []
        elif cur_key:
            if ln.strip().startswith("---"):
                if cur_parts:
                    prompts[cur_key] = "Instrumental anime score, " + " ".join(cur_parts)[:360]
                cur_key = None
                cur_parts = []
            elif any(k in ln.lower() for k in ("key signature", "lead instrumentation", "emotional core")):
                cur_parts.append(re.sub(r"[*_`]", "", ln.split(":", 1)[-1]).strip())
    if cur_key and cur_parts:
        prompts[cur_key] = "Instrumental anime score, " + " ".join(cur_parts)[:360]

    return cues_by_ep, prompts


def parse_character_bible(char_md_path: str) -> dict:
    """Extracts eye_color, scar, wardrobe, props, and gaze behavior per character from Character Bible."""
    if not char_md_path or not os.path.isfile(char_md_path):
        return {}
    with open(char_md_path, encoding="utf-8") as f:
        lines = f.read().splitlines()

    specs = {}
    cur_cid = None
    for idx, ln in enumerate(lines):
        s = ln.strip()
        if set(s) == {"="} and idx + 1 < len(lines):
            hdr = lines[idx + 1].strip()
            if hdr and not set(hdr) == {"="}:
                first_tok = re.split(r"[\s(]+", hdr)[0].lower()
                if first_tok and first_tok.isalpha():
                    cur_cid = first_tok
                    specs.setdefault(cur_cid, {
                        "eye_color": "",
                        "scar": "",
                        "wardrobe": "",
                        "props": [],
                        "avert_gaze": False,
                        "unblinking": False,
                    })
            continue
        if not cur_cid:
            continue
        low = s.lower()
        clean = re.sub(r"[*`]", "", s)
        if "eyes:" in low:
            specs[cur_cid]["eye_color"] = clean.split("Eyes:", 1)[-1].strip()
        elif "anchor scar:" in low or "scar:" in low:
            specs[cur_cid]["scar"] = clean.split(":", 1)[-1].strip()
        elif "wardrobe:" in low:
            specs[cur_cid]["wardrobe"] = clean.split("Wardrobe:", 1)[-1].strip()
        elif any(k in low for k in ("visual motifs", "music box", "choker", "brass gear", "tweezers", "hunting knife")):
            val = clean.split(":", 1)[-1].strip()
            if val and val not in specs[cur_cid]["props"]:
                specs[cur_cid]["props"].append(val[:120])
        if "rarely maintains eye contact" in low or "evasive" in low:
            specs[cur_cid]["avert_gaze"] = True
        if "unblinking" in low or "absolute stillness" in low:
            specs[cur_cid]["unblinking"] = True
    return specs


def resolve_audio_mastering_spec(cfg: dict) -> dict:
    """Resolves dialogue anchor LKFS and dynamic range from project_config or OST Guide."""
    am = dict(cfg.get("audio_mastering") or {})
    if "target_lufs" in am:
        return {
            "target_lufs": float(am["target_lufs"]),
            "lufs_tol": float(am.get("lufs_tol", 1.5)),
            "true_peak_max": float(am.get("true_peak_max", -1.5)),
            "preserve_dynamic_range": bool(am.get("preserve_dynamic_range", float(am["target_lufs"]) <= -20.0)),
            "source": "project_config.audio_mastering",
        }
    proj_dir = cfg.get("paths", {}).get("project_dir")
    ost_rel = (cfg.get("design_docs") or {}).get("ost_guide", "docs/3_OST_GUIDE.md")
    if proj_dir:
        ost_p = _abs_in_proj(proj_dir, ost_rel)
        if os.path.isfile(ost_p):
            txt = open(ost_p, encoding="utf-8").read()
            m_lkfs = re.search(r"(-24)\s*(?:LKFS|LUFS)", txt, re.IGNORECASE)
            if m_lkfs:
                return {
                    "target_lufs": -24.0,
                    "lufs_tol": 1.5,
                    "true_peak_max": -1.5,
                    "preserve_dynamic_range": True,
                    "source": os.path.basename(ost_p),
                }
    return {
        "target_lufs": -24.0,
        "lufs_tol": 1.5,
        "true_peak_max": -1.5,
        "preserve_dynamic_range": True,
        "source": "ost_bible_default",
    }


def resolve_canonical_voices(cfg: dict) -> dict:
    """Returns `{character_id_lower: voice_name}` including character variants from project_config.json."""
    out = {}
    for k, v in cfg.get("voices", {}).items():
        if v:
            out[k.lower().strip()] = v
    for cid, cspec in cfg.get("characters", {}).items():
        if isinstance(cspec, dict):
            base_v = cspec.get("voice")
            if base_v:
                out[cid.lower().strip()] = base_v
            for vname, vspec in (cspec.get("variants") or {}).items():
                if isinstance(vspec, dict) and (vspec.get("voice") or base_v):
                    out[f"{cid.lower().strip()}@{vname.lower().strip()}"] = vspec.get("voice") or base_v
                    out[vname.lower().strip()] = vspec.get("voice") or base_v
    return out


def discover_character_specs(cfg: dict) -> dict:
    """
    Merges `project_config.json["characters"]` (and optional `variants`) with live sprite files in `assets/v3_rig/`.
    Supports base IDs (`kael`) as well as era/costume variants (`kael@young`, `julian`, etc.).
    """
    v3_dir = cfg["paths"]["v3_rig"]
    cfg_chars = cfg.get("characters", {})
    found_cids = list(cfg_chars.keys())

    if os.path.isdir(v3_dir):
        for fn in sorted(os.listdir(v3_dir)):
            if fn.endswith("_torso.png"):
                cid = fn[: -len("_torso.png")]
                if cid not in found_cids:
                    found_cids.append(cid)

    def _build_entry(cid_key: str, cdef: dict, idx: int, base_torso_fallback: str = None) -> dict:
        w = float(cdef.get("w", 1.50))
        h = float(cdef.get("h", 2.76))
        neck = tuple(cdef.get("neck_uv", [0.50, 0.28]))
        eye_uv = tuple(cdef.get("eye_shadow_uv", [neck[0], min(0.88, neck[1] + 0.15), 0.115, 0.055]))
        default_sign = float(cdef.get("default_sign", 1.0 if (idx % 2 == 0) else -1.0))

        torso_rel = cdef.get("torso") or f"{cid_key}_torso.png"
        torso_path = _abs_in_proj(v3_dir, torso_rel) if not os.path.isabs(torso_rel) else torso_rel
        if not os.path.isfile(torso_path) and base_torso_fallback:
            torso_path = base_torso_fallback

        states = {}
        if isinstance(cdef.get("states"), dict):
            for st_name, rel_p in cdef["states"].items():
                p = _abs_in_proj(v3_dir, rel_p) if not os.path.isabs(rel_p) else rel_p
                if os.path.isfile(p):
                    states[st_name] = p

        # Auto-discover `<sprite_prefix>_head_<state>.png` on disk
        sprite_prefix = cdef.get("sprite_prefix") or cid_key
        prefix = f"{sprite_prefix}_head_"
        if os.path.isdir(v3_dir):
            for fn in sorted(os.listdir(v3_dir)):
                if fn.startswith(prefix) and fn.endswith(".png"):
                    st_name = fn[len(prefix) : -len(".png")]
                    states.setdefault(st_name, os.path.join(v3_dir, fn))
        if "neutral" in states:
            states = {"neutral": states["neutral"], **{k: v for k, v in states.items() if k != "neutral"}}

        return {
            "w": w,
            "h": h,
            "neck_uv": (float(neck[0]), float(neck[1])),
            "eye_shadow_uv": (float(eye_uv[0]), float(eye_uv[1]), float(eye_uv[2]), float(eye_uv[3])),
            "default_sign": default_sign,
            "voice": cdef.get("voice"),
            "torso_path": torso_path,
            "states": states,
        }

    specs = {}
    for idx, cid in enumerate(found_cids):
        cdef = cfg_chars.get(cid, {})
        base_spec = _build_entry(cid, cdef, idx)
        specs[cid] = base_spec
        for vname, vspec in (cdef.get("variants") or {}).items():
            if not isinstance(vspec, dict):
                continue
            merged = dict(cdef)
            merged.pop("variants", None)
            merged.update(vspec)
            v_key = f"{cid}@{vname}"
            v_prefix = vspec.get("sprite_prefix") or f"{cid}_{vname}"
            merged.setdefault("sprite_prefix", v_prefix)
            merged.setdefault("torso", f"{v_prefix}_torso.png")
            v_entry = _build_entry(v_prefix, merged, idx, base_torso_fallback=base_spec["torso_path"])
            if not v_entry["states"] and base_spec["states"]:
                v_entry["states"] = dict(base_spec["states"])
            specs[v_key] = v_entry
            specs.setdefault(v_prefix, v_entry)
    return specs


def resolve_insert_asset_path(loc_preset: str, v6_dir: str, cfg: dict = None) -> str | None:
    """Finds matching insert PNG path from `project_config.json` or `assets/v6_rig/`."""
    inserts_cfg = (cfg or {}).get("inserts", {})
    if loc_preset in inserts_cfg:
        icfg = inserts_cfg[loc_preset]
        if icfg.get("bg_image"):
            return _abs_in_proj(v6_dir, icfg["bg_image"])
        if icfg.get("image"):
            return _abs_in_proj(v6_dir, icfg["image"])
        layers = icfg.get("layers") or []
        if layers:
            return _abs_in_proj(v6_dir, layers[0]["image"])

    # Auto-resolve naming conventions in v6_rig
    candidates = [
        f"{loc_preset}.png",
        f"{loc_preset.lower()}.png",
    ]
    if loc_preset.startswith("INSERT_"):
        stem = loc_preset[len("INSERT_") :].lower()
        candidates.extend([f"{stem}.png", f"insert_{stem}.png"])
    # Also try stripping EPxx_ prefix
    m = re.match(r"^EP\d+_(.+)$", loc_preset)
    if m:
        stem = m.group(1).lower()
        candidates.extend([f"{stem}.png", f"{loc_preset.lower()}.png"])

    for cand in candidates:
        p = os.path.join(v6_dir, cand)
        if os.path.isfile(p):
            return p
    return None


def resolve_title_card_path(loc_preset: str, v6_dir: str, v3_dir: str, cfg: dict = None) -> str | None:
    """Resolves `TITLE_*` card PNG from `project_config.json` or `assets/v6_rig/` / `assets/v3_rig/`."""
    t_cfg = (cfg or {}).get("title_cards", {})
    if loc_preset in t_cfg:
        rel = t_cfg[loc_preset]
        for base in (cfg["paths"]["project_dir"], v6_dir, v3_dir):
            cand = rel if os.path.isabs(rel) else os.path.join(base, rel)
            if os.path.isfile(cand):
                return cand
    for folder in (v6_dir, v3_dir):
        for fn in (f"{loc_preset}.png", f"{loc_preset.lower()}.png"):
            cand = os.path.join(folder, fn)
            if os.path.isfile(cand):
                return cand
    return None


def resolve_ost_path(theme_name: str, cfg: dict) -> str | None:
    """Searches project `audio/ost/` first, then shared `<repo>/audio/ost/` for `<theme_name>.wav`."""
    fname = theme_name if theme_name.endswith(".wav") else f"{theme_name}.wav"
    for d in (cfg["paths"]["ost"], SHARED_OST_DIR):
        p = os.path.join(d, fname)
        if os.path.isfile(p):
            return p
    return None
