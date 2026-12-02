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
        "paths": paths,
        "characters": raw.get("characters", {}),
        "voices": raw.get("voices", {}),
        "inserts": raw.get("inserts", {}),
        "title_cards": raw.get("title_cards", {}),
        "lighting_moods": raw.get("lighting_moods", {}),
        "ost_mood_map": raw.get("ost_mood_map", {}),
        "ost_prompts": raw.get("ost_prompts", {}),
        "blacklisted_fg_tags": raw.get("blacklisted_fg_tags", []),
        "tts": tts_cfg,
        "_config_path": cfg_path if os.path.isfile(cfg_path) else None,
    }


def resolve_canonical_voices(cfg: dict) -> dict:
    """Returns `{character_id_lower: voice_name}` from project_config.json."""
    out = {}
    for k, v in cfg.get("voices", {}).items():
        if v:
            out[k.lower().strip()] = v
    for cid, cspec in cfg.get("characters", {}).items():
        if isinstance(cspec, dict) and cspec.get("voice"):
            out[cid.lower().strip()] = cspec["voice"]
    return out


def discover_character_specs(cfg: dict) -> dict:
    """
    Merges `project_config.json["characters"]` with live sprite files in `assets/v3_rig/`.
    Automatically discovers `<cid>_head_<state>.png` files so new states work without boilerplate.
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

    specs = {}
    for idx, cid in enumerate(found_cids):
        cdef = cfg_chars.get(cid, {})
        w = float(cdef.get("w", 1.50))
        h = float(cdef.get("h", 2.76))
        neck = tuple(cdef.get("neck_uv", [0.50, 0.28]))
        eye_uv = tuple(cdef.get("eye_shadow_uv", [neck[0], min(0.88, neck[1] + 0.15), 0.115, 0.055]))
        default_sign = float(cdef.get("default_sign", 1.0 if (idx % 2 == 0) else -1.0))

        states = {}
        if isinstance(cdef.get("states"), dict):
            for st_name, rel_p in cdef["states"].items():
                p = _abs_in_proj(v3_dir, rel_p) if not os.path.isabs(rel_p) else rel_p
                if os.path.isfile(p):
                    states[st_name] = p

        # Auto-discover `<cid>_head_<state>.png` on disk
        prefix = f"{cid}_head_"
        if os.path.isdir(v3_dir):
            for fn in sorted(os.listdir(v3_dir)):
                if fn.startswith(prefix) and fn.endswith(".png"):
                    st_name = fn[len(prefix) : -len(".png")]
                    states.setdefault(st_name, os.path.join(v3_dir, fn))

        specs[cid] = {
            "w": w,
            "h": h,
            "neck_uv": (float(neck[0]), float(neck[1])),
            "eye_shadow_uv": (float(eye_uv[0]), float(eye_uv[1]), float(eye_uv[2]), float(eye_uv[3])),
            "default_sign": default_sign,
            "voice": cdef.get("voice"),
            "states": states,
        }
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
