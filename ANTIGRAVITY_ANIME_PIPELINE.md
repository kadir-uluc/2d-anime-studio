# Universal 2D Anime Studio Engine (`v7.2`)

This workspace hosts the **Universal Design-to-Production 2D Layered Rig Anime Pipeline**: a project-agnostic director, voice synthesis, Blender compositing (respecting each series' documented `aspect_ratio` such as `16:9` or `2.39:1`), Cue-Sheet OST + Audio Vacuum mixer, and optional `9:16` Shorts exporter.

## 1. Studio Architecture
- **`engine/`** (Shared universal motor — never edit per series):
  - `engine/studio_config.py`: Resolves `project_config.json`, document-driven `aspect_ratio`/`resolution`, character rigs + variants (`assets/v3_rig/`), inserts (`assets/v6_rig/`), shared sprites, and OST stems.
  - `engine/create_project.py`: Scaffolds any new anime series under `projects/<slug>/` from existing 4 design documents (`--pitch-bible`, `--character-bible`, `--ost-guide`, `--script`) or clean templates.
  - `engine/script_blueprint.py`: Validates & compiles BOTH **Sequence-based Season Scripts** (`--episode EP01`) and **6-Module Scripts** (`Q1–Q4 ±5%`) into `v7.2_7role_studio` JSON.
  - `engine/tts_synthesizer.py`: Universal Gemini 3.8 TTS batch synthesizer with Onkyō single-model lock (`gemini-3.8-flash-tts` / `gemini-3.8-flash-lite-tts`), resume-safe WAV cache, and word-aligned slicing.
  - `engine/render_blender.py`: Universal Blender Eevee 2D layered rig renderer (document-driven resolution, Iroshitei color grading, chiaroscuro split-face shadows, rim-lights, dynamic eye shadow gradients, heartbeat eye flare, micro-drift camera, circular bokeh, fade/impact frames).
  - `engine/pipeline.py`: End-to-end episode producer (Enshutsu/Sakkan COC gates, Cue-Sheet OST + Audio Vacuum + Ambience Hierarchy mix, `-14 LUFS`, dynamic Master + optional `9:16` Shorts).
- **`.agents/skills/`** (Multi-project director & QA skills):
  - `autonomous-anime-director-v7-en` / `autonomous-anime-director-v7` (Screenwriter & Director)
  - `bijutsu-art-director` (`audit_assets.py`)
  - `onkyo-sound-director` (`audit_sound.py`)
  - `ost-composer-director` (`generate_ost_themes.py`)
  - `satsuei-dop-director` (`audit_cinematography.py`)
  - `series-composition-director` (`audit_continuity.py`)
  - `video-qa-director` (`inspect_video.py`)
- **`projects/<slug>/`** (Isolated series workspaces, e.g., `projects/my_series/`):
  - `project_config.json`, `SERIES_BIBLE.md`, `assets/{environments,v3_rig,v6_rig}`, `audio/`, `scenes/`, `output/`

## 2. Starting a New Anime Series
```bash
# 1) Create series workspace & project_config.json
python3 engine/create_project.py <series_slug> \
  --title "Series Title" \
  --characters "hero:Charon,heroine:Kore" \
  --lang en-US

# 2) Check pre-render audits (zero hardcoded dependencies)
python3 .agents/skills/bijutsu-art-director/scripts/audit_assets.py projects/<series_slug>/scenes/EP01.json
python3 .agents/skills/onkyo-sound-director/scripts/audit_sound.py projects/<series_slug>/scenes/EP01.json
python3 .agents/skills/satsuei-dop-director/scripts/audit_cinematography.py projects/<series_slug>/scenes/EP01.json
python3 .agents/skills/series-composition-director/scripts/audit_continuity.py projects/<series_slug>/scenes

# 3) Synthesize voices (dry-run first to inspect batch count & RPD quota)
python3 engine/tts_synthesizer.py projects/<series_slug>/scenes/EP01.json --dry-run
python3 engine/tts_synthesizer.py projects/<series_slug>/scenes/EP01.json

# 4) Compose OST if needed (optional --project for series-specific OSTs)
python3 .agents/skills/ost-composer-director/scripts/generate_ost_themes.py --dry-run

# 5) Render 16:9 Master + 9:16 Shorts
python3 engine/pipeline.py projects/<series_slug>/scenes/EP01.json
```
