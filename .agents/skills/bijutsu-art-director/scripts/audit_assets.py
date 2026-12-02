#!/usr/bin/env python3
"""
Bijutsu Kantoku (Sanat Yönetmeni) — Bölüm Görsel Varlık & Rig Bütünlüğü Denetim Betiği.
Kullanım:
  python3 audit_assets.py projects/<series_slug>/scenes/EP01.json
"""
import argparse
from collections import deque
import json
import os
import sys

try:
    from PIL import Image
except ImportError:
    Image = None

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..", ".."))
ENGINE_DIR = os.path.join(ROOT, "engine")
if ENGINE_DIR not in sys.path:
    sys.path.insert(0, ENGINE_DIR)
from studio_config import discover_character_specs, load_project_config, resolve_project_dir  # noqa: E402


def _resolve_cli_dirs():
    ep_arg = next((a for a in sys.argv[1:] if not a.startswith("-") and a.endswith(".json")), None)
    proj_arg = None
    if "--project" in sys.argv:
        idx_p = sys.argv.index("--project")
        if idx_p + 1 < len(sys.argv):
            proj_arg = sys.argv[idx_p + 1]
    proj_dir = resolve_project_dir(episode_json=ep_arg, project_dir=proj_arg)
    cfg = load_project_config(proj_dir)
    char_specs = discover_character_specs(cfg)
    return proj_dir, cfg, char_specs, cfg["paths"]["environments"], cfg["paths"]["v3_rig"], cfg["paths"]["v6_rig"]


PROJ, CFG, CHAR_SPECS, ENV_DIR, V3_DIR, V6_DIR = _resolve_cli_dirs()

EMO_TO_SPRITE = {
    "neutral": "neutral",
    "smirk": "smirk",
    "angry": "angry",
    "surprised": "shock",
    "shock": "shock",
    "tearful": "tearful",
}


FLOATING_BLACKLIST = set(CFG.get("blacklisted_fg_tags", []))
PROCEDURAL_FG = {"none", "shock_lines", "tbc_cliffhanger_en"}


def count_interior_alpha_holes(png_path: str) -> int:
    """Detects interior transparent pixels (e.g. accidental eye/face alpha cutouts) not connected to image borders."""
    if Image is None or not os.path.isfile(png_path):
        return 0
    im = Image.open(png_path).convert("RGBA")
    w, h = im.size
    px = im.load()
    ext = [[False] * w for _ in range(h)]
    q = deque()
    for x in range(w):
        for y in (0, h - 1):
            if px[x, y][3] < 240 and not ext[y][x]:
                ext[y][x] = True
                q.append((x, y))
    for y in range(h):
        for x in (0, w - 1):
            if px[x, y][3] < 240 and not ext[y][x]:
                ext[y][x] = True
                q.append((x, y))
    while q:
        x, y = q.popleft()
        for nx, ny in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
            if 0 <= nx < w and 0 <= ny < h and not ext[ny][nx] and px[nx, ny][3] < 240:
                ext[ny][nx] = True
                q.append((nx, ny))
    return sum(1 for y in range(h) for x in range(w) if px[x, y][3] < 240 and not ext[y][x])


def main():
    ap = argparse.ArgumentParser(description="Anime art director (Bijutsu Kantoku) asset audit")
    ap.add_argument("episode_json")
    ap.add_argument("--project", help="Opsiyonel proje kök klasörü")
    args = ap.parse_args()

    if not os.path.isfile(args.episode_json):
        sys.exit(f"[BIJUTSU_ERROR] JSON bulunamadı: {args.episode_json}")

    with open(args.episode_json, encoding="utf-8") as f:
        ep = json.load(f)

    missing_bgs = set()
    missing_core_sprites = set()
    optional_emotion_fallbacks = set()
    blacklisted_fg_tags = set()
    missing_props = set()
    missing_inserts = set()
    used_chars = set()
    used_bgs = set()

    for sh in ep.get("shots", []):
        loc = sh.get("location_preset", "")
        cif = sh.get("characters_in_frame", {})
        bg = cif.get("background", "")
        fg = cif.get("foreground", "none")

        if loc.startswith("INSERT_") or loc.startswith("TITLE_"):
            found = any(os.path.isfile(os.path.join(V6_DIR, f"{bg}{ext}")) for ext in (".png", ".jpg", ""))
            if bg and not found:
                missing_inserts.add(f"{loc} -> {bg}")
        elif bg:
            used_bgs.add(bg)
            if not any(os.path.isfile(os.path.join(ENV_DIR, f"{bg}{ext}")) for ext in (".png", ".jpg", ".jpeg", "")):
                missing_bgs.add(f"{bg}.png/.jpg")

        if fg in FLOATING_BLACKLIST:
            blacklisted_fg_tags.add(fg)
        elif fg and fg not in PROCEDURAL_FG:
            if not os.path.isfile(os.path.join(V3_DIR, f"{fg}.png")):
                missing_props.add(f"fg:{fg}.png")

        for cs in sh.get("character_states", []):
            cid = cs["character"]
            used_chars.add(cid)
            sp = CHAR_SPECS.get(cid, {})
            torso_p = sp.get("torso_path") or os.path.join(V3_DIR, f"{cid}_torso.png")
            if not os.path.isfile(torso_p):
                missing_core_sprites.add(os.path.basename(torso_p))
            states_map = sp.get("states", {})
            for req_st in ("neutral", "mid", "open", "blink", "half_blink"):
                st_p = states_map.get(req_st) or os.path.join(V3_DIR, f"{cid}_head_{req_st}.png")
                if not os.path.isfile(st_p):
                    missing_core_sprites.add(os.path.basename(st_p))
            for emo_k in ("emotion_start", "emotion_end"):
                sp_st = EMO_TO_SPRITE.get(cs.get(emo_k, "neutral"), "neutral")
                fn_p = states_map.get(sp_st) or os.path.join(V3_DIR, f"{cid}_head_{sp_st}.png")
                if not os.path.isfile(fn_p):
                    optional_emotion_fallbacks.add(os.path.basename(fn_p))
            arm_p = cs.get("arm_prop")
            if arm_p and not os.path.isfile(os.path.join(V3_DIR, arm_p)):
                missing_props.add(f"arm:{arm_p}")

    sprite_alpha_holes = []
    for cid in sorted(used_chars):
        p = CHAR_SPECS.get(cid, {}).get("states", {}).get("neutral") or os.path.join(V3_DIR, f"{cid}_head_neutral.png")
        n_h = count_interior_alpha_holes(p)
        if n_h > 10:
            sprite_alpha_holes.append({"file": os.path.basename(p), "transparent_pixels": n_h})

    report = {
        "episode": ep.get("episode", "UNKNOWN"),
        "characters_used": sorted(used_chars),
        "backgrounds_used": sorted(used_bgs),
        "missing_backgrounds": sorted(missing_bgs),
        "missing_core_sprites": sorted(missing_core_sprites),
        "optional_emotion_fallbacks": sorted(optional_emotion_fallbacks),
        "blacklisted_fg_auto_stripped": sorted(blacklisted_fg_tags),
        "missing_props_or_fg": sorted(missing_props),
        "missing_inserts": sorted(missing_inserts),
        "sprite_alpha_holes": sprite_alpha_holes,
        "ready_for_render": not (missing_bgs or missing_core_sprites or missing_props or missing_inserts or sprite_alpha_holes),
    }
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
