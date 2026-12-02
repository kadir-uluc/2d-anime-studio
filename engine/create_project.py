"""
Universal New Anime Series Scaffolder (`engine/create_project.py`)
Creates a self-contained project directory under `projects/<slug>/` ready for
`bijutsu`, `onkyo`, `satsuei`, `series-composition`, `tts_synthesizer`, and `pipeline`.

Usage:
  python3 engine/create_project.py cyber_nocturne --title "Cyber Nocturne" --characters "akira:Charon,mei:Leda"
"""
import argparse
import json
import os
import re
import sys

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)

from studio_config import REPO_ROOT  # noqa: E402


BIBLE_TEMPLATE = """# {series_title} (`{slug}`) — Tier 1: Pitch Bible & Series Blueprint

## 1. Executive Logline & Format
- **Logline:** <Write your 1-2 sentence high-stakes micro-drama hook here.>
- **Subtitle Language:** `{lang}`
- **Visual Style:** Clean Cel-Shaded 2D Anime (16:9 Master + 9:16 Shorts)
- **Narrative Standard:** 4-Tier Deliverable Suite (`1. Pitch Bible` -> `2. Beat Sheet (25% Quarters)` -> `3. 6-Module Shooting Script` -> `4. Tech Cue Breakdowns & Pipeline JSON`)

## 2. World Pillars
- **Pillar 1 (Setting & Stakes):** <Define the central arena and ticking-clock stakes.>
- **Pillar 2 (Visual Palette & Mood):** <Define signature color keys and lighting contrasts.>
- **Pillar 3 (Talismanic Props):** <Name key recurring objects tracked across scenes.>

## 3. Canonical Cast & Gemini 3.8 Voice Lock
| Character ID | Display Name | Gemini 3.8 Voice | Side (`default_sign`) | Core Personality |
|---|---|---|---|---|
{cast_rows}

## 4. Master Character Sheet Checklist (`assets/v3_rig/`)
For each `<cid>`:
- `<cid>_torso.png` (1920x1080 transparent cutout, torso+neck stump only)
- `<cid>_head_neutral.png`, `mid.png`, `open.png`, `blink.png`, `half_blink.png`
- Optional expressive states: `angry.png`, `shock.png`, `sad.png`, `tearful.png`, `smirk.png`, `eye_dart.png`

## 5. Production Workflow Commands (4-Tier Standard)
```bash
# Tier 3 -> Pre-Handoff QC + Tier 4 Tech Cues + Episode JSON Compile
python3 engine/script_blueprint.py validate  projects/{slug}/scenes/EP01_SCRIPT.md
python3 engine/script_blueprint.py breakdown projects/{slug}/scenes/EP01_SCRIPT.md
python3 engine/script_blueprint.py compile   projects/{slug}/scenes/EP01_SCRIPT.md

# Director Audits
python3 .agents/skills/bijutsu-art-director/scripts/audit_assets.py projects/{slug}/scenes/EP01.json
python3 .agents/skills/onkyo-sound-director/scripts/audit_sound.py projects/{slug}/scenes/EP01.json
python3 .agents/skills/satsuei-dop-director/scripts/audit_cinematography.py projects/{slug}/scenes/EP01.json
python3 .agents/skills/series-composition-director/scripts/audit_continuity.py projects/{slug}/scenes

# Gemini 3.8 TTS + Blender 16:9 & 9:16 Render
python3 engine/tts_synthesizer.py projects/{slug}/scenes/EP01.json
python3 engine/pipeline.py projects/{slug}/scenes/EP01.json
```
"""

BEAT_SHEET_TEMPLATE = """# {series_title} (`{slug}`) — EP01 Tier 2: 25% Beat Sheet / Pacing Map

Target Runtime Budget: **05:00** (Strict ±5% tolerance per quarter -> `20%–30%` each)

| Quarter | Runtime % | Timecode | Dramatic Function | Key Scenes | Pipeline Trigger |
|---|---|---|---|---|---|
| **Q1: Hook & Ambience** | `00% – 25%` | `00:00 - 01:15` | World immersion, status quo & inciting catalyst | SCENE 1 | Environments, Ambient SFX |
| **Q2: Escalation & Friction** | `25% – 50%` | `01:15 - 02:30` | Direct clash, stakes magnified, first obstacle | SCENE 2 | Character Layout, VA |
| **Q3: Climax / Crisis** | `50% – 75%` | `02:30 - 03:45` | Irreversible turning point / rupture | SCENE 3 | VFX, Main OST, Inserts |
| **Q4: Resolution / Cliffhanger** | `75% – 100%` | `03:45 - 05:00` | Moral cost, silence vacuum, closing stinger | SCENE 4 | Heartbeat / Vacuum SFX, TBC |
"""

SHOOTING_SCRIPT_TEMPLATE = """# {series_title} (`{slug}`) — EP01 Tier 3: 6-Module Shooting Script

---

SCENE 1 / INT. MAIN HALL - NIGHT [00:00 - 01:15] [Q1]
Cinematography: 16:9 Wide Architectural Setup (35mm -> 50mm). High-contrast rim lighting.
Palette: Midnight indigo, silver steel, amber accent lamps.
AUDIO: Distant city wind hum, slow ticking clock [OST Cue: mystery_secrets].

{char_a_title} stands beside the floor-to-ceiling window holding [PROP: sealed_contract]. Rain streaks cross the glass pane.

{char_a_upper}
(Low, measured poise, barely concealing quiet fury)
We agreed to settle this before midnight. You are three minutes late.

{char_b_upper}
(Cool, unhurried amusement stepping into the key light)
And yet you waited anyway. *CLINK.*

{char_b_title} sets a silver ring beside the contract on the lacquered table.
CUT TO:

---

SCENE 2 / INT. ARCHIVE CORRIDOR - NIGHT [01:15 - 02:30] [Q2]
Cinematography: 75mm Over-the-Shoulder compression, shallow depth of field.
Palette: Cold slate blue, harsh overhead fluorescent highlights.
AUDIO: Crisp leather footsteps on marble [SFX: footsteps_marble], tense low cello drone [OST Cue: tension_betrayal].

{char_b_title} blocks the exit doorway with one gloved hand on the frame.

{char_b_upper}
(Sharp, challenging cadence leaning forward)
Sign the addendum, or watch tomorrow's board vote erase everything you built.

{char_a_title} lifts [PROP: sealed_contract] and slides the folder edge forward without blinking.
MATCH CUT TO:

---

SCENE 3 / INT. COUNCIL CHAMBER - NIGHT [02:30 - 03:45] [Q3]
Cinematography: 85mm Telephoto Push, Dutch angle tilt on impact beat.
Palette: Crimson warning glow, obsidian shadow, sharp white highlight flash.
AUDIO: Sudden gavel slam [SFX: body_thud], percussive bass hit [OST Cue: climax_revelation].

{char_a_title} slams the signed ledger onto the mahogany table in front of {char_b_title}.

{char_a_upper}
(Icily calm, rising razor-sharp authority)
Read clause seven aloud. As of tonight, I own the controlling vote.

{char_b_upper}
(Breathless, shocked recoil)
No... that signature wasn't cleared until morning!

Glass shatters beside the lectern: *CRASH.*
SMASH CUT TO:

---

SCENE 4 / INT. PENTHOUSE BALCONY - LATE NIGHT [03:45 - 05:00] [Q4]
Cinematography: 85mm Close-Up tightening to 110mm ECU eyes.
Palette: Rainy cobalt blue, stark moonlight rim.
AUDIO: Vacuum of silence breaking into heavy heartbeat [SFX: heartbeat], solitary piano chord [OST Cue: climax_revelation].

{char_a_title} turns back toward the skyline as a black envelope slips under the suite door.

{char_a_upper} (V.O.)
(Whispering, haunted realization)
Wait... nobody knew I came back tonight.

Lightning wipes the frame silver over the crumpled black seal.
FADE OUT.
"""


def parse_characters(spec: str) -> list:
    if not spec or not spec.strip():
        return [("protagonist", "Kore"), ("rival", "Charon")]
    out = []
    for part in spec.split(","):
        part = part.strip()
        if not part:
            continue
        if ":" in part:
            cid, voice = part.split(":", 1)
        else:
            cid, voice = part, "Kore"
        cid_clean = re.sub(r"[^a-z0-9_]", "_", cid.strip().lower()).strip("_")
        out.append((cid_clean, voice.strip()))
    return out


def create_project(slug: str, title: str = None, characters_spec: str = "", lang: str = "en-US", tts_model: str = "gemini-3.8-flash-tts", base_dir: str = None) -> str:
    slug_clean = re.sub(r"[^a-z0-9_]", "_", slug.strip().lower()).strip("_")
    if not slug_clean:
        raise ValueError("Geçerli bir proje slug adı verin.")

    projects_root = os.path.abspath(base_dir) if base_dir else os.path.join(REPO_ROOT, "projects")
    proj_dir = os.path.join(projects_root, slug_clean)
    if os.path.exists(proj_dir):
        raise FileExistsError(f"Proje zaten mevcut: {proj_dir}")

    series_title = title or slug_clean.replace("_", " ").title()
    chars = parse_characters(characters_spec)

    for rel in (
        "assets/environments",
        "assets/v3_rig",
        "assets/v6_rig",
        "audio/ost",
        "scenes",
        "scenes/breakdowns",
        "output/shorts",
    ):
        os.makedirs(os.path.join(proj_dir, rel), exist_ok=True)

    # Link or initialize shared common_sprites if available in repo root
    repo_common = os.path.join(REPO_ROOT, "assets", "common_sprites")
    proj_common = os.path.join(proj_dir, "assets", "common_sprites")
    rel_common_cfg = os.path.relpath(repo_common, proj_dir) if os.path.isdir(repo_common) else "assets/common_sprites"
    if not os.path.isdir(repo_common):
        os.makedirs(proj_common, exist_ok=True)

    rel_ost_cfg = "audio/ost"

    char_map = {}
    cast_rows = []
    for idx, (cid, voice) in enumerate(chars):
        sign = 1.0 if idx % 2 == 0 else -1.0
        char_map[cid] = {
            "voice": voice,
            "w": 1.50,
            "h": 2.76,
            "neck_uv": [0.50, 0.28],
            "eye_shadow_uv": [0.50, 0.43, 0.115, 0.055],
            "default_sign": sign,
        }
        cast_rows.append(f"| `{cid}` | {cid.title()} | `{voice}` | `{sign}` | <Role & Motivation> |")

    config = {
        "project_slug": slug_clean,
        "series_title": series_title,
        "subtitle_language": lang,
        "fps": 24,
        "paths": {
            "environments": "assets/environments",
            "v3_rig": "assets/v3_rig",
            "v6_rig": "assets/v6_rig",
            "common_sprites": rel_common_cfg,
            "audio": "audio",
            "ost": rel_ost_cfg,
            "scenes": "scenes",
            "output": "output",
        },
        "tts": {
            "model": tts_model,
            "max_turns_per_batch": 8,
        },
        "characters": char_map,
        "title_cards": {},
        "inserts": {},
    }

    cfg_path = os.path.join(proj_dir, "project_config.json")
    with open(cfg_path, "w", encoding="utf-8") as f:
        json.dump(config, f, ensure_ascii=False, indent=2)

    bible_path = os.path.join(proj_dir, "SERIES_BIBLE.md")
    pitch_path = os.path.join(proj_dir, "1_PITCH_BIBLE.md")
    bible_txt = BIBLE_TEMPLATE.format(
        series_title=series_title,
        slug=slug_clean,
        lang=lang,
        cast_rows="\n".join(cast_rows),
    )
    for bp in (bible_path, pitch_path):
        with open(bp, "w", encoding="utf-8") as f:
            f.write(bible_txt)

    char_a = chars[0][0] if chars else "protagonist"
    char_b = chars[1][0] if len(chars) > 1 else char_a
    beat_path = os.path.join(proj_dir, "scenes", "EP01_BEAT_SHEET.md")
    with open(beat_path, "w", encoding="utf-8") as f:
        f.write(BEAT_SHEET_TEMPLATE.format(series_title=series_title, slug=slug_clean))

    script_path = os.path.join(proj_dir, "scenes", "EP01_SCRIPT.md")
    with open(script_path, "w", encoding="utf-8") as f:
        f.write(SHOOTING_SCRIPT_TEMPLATE.format(
            series_title=series_title,
            slug=slug_clean,
            char_a_title=char_a.title(),
            char_b_title=char_b.title(),
            char_a_upper=char_a.upper(),
            char_b_upper=char_b.upper(),
        ))

    print(f"[CreateProject] ✓ Created '{series_title}' at: {proj_dir}")
    print(f"  - Config      : {cfg_path}")
    print(f"  - Pitch Bible : {pitch_path}")
    print(f"  - Beat Sheet  : {beat_path}")
    print(f"  - Script      : {script_path}")
    return proj_dir


def main():
    ap = argparse.ArgumentParser(description="Scaffold a new universal 2D anime project")
    ap.add_argument("slug", help="Project folder slug (e.g. cyber_nocturne)")
    ap.add_argument("--title", help="Human-readable series title")
    ap.add_argument("--characters", default="", help="Comma-separated <cid>:<GeminiVoice> list (e.g. akira:Charon,mei:Leda)")
    ap.add_argument("--lang", default="en-US", help="Subtitle/dialogue language tag")
    ap.add_argument("--tts-model", default="gemini-3.8-flash-tts", choices=["gemini-3.8-flash-tts", "gemini-3.8-flash-lite-tts"])
    ap.add_argument("--base-dir", help="Override projects/ parent directory")
    args = ap.parse_args()
    create_project(
        args.slug,
        title=args.title,
        characters_spec=args.characters,
        lang=args.lang,
        tts_model=args.tts_model,
        base_dir=args.base_dir,
    )


if __name__ == "__main__":
    main()
