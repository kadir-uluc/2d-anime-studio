# 2D Anime Studio (`v7.2`)

Project-agnostic **Design-to-Production 2D Layered Rig Anime Engine** combining AI screenwriting/direction skills, Gemini 3.8 multi-speaker TTS synthesis, Lyria 3.5 Cue-Sheet OST & Audio Vacuum mixing, Blender Eevee 2D rig compositing (with document-driven `aspect_ratio` such as `16:9` or `2.39:1` anamorphic), and optional speaker-tracked `9:16` Shorts.

## Documentation
- **[Kullanım Kılavuzu (Türkçe)](KULLANIM_KILAVUZU.md)** — Sıfırdan kurulum, belgeden proje oluşturma, seslendirme, render ve QA adımları.
- **[Studio Architecture Overview](ANTIGRAVITY_ANIME_PIPELINE.md)** — Engine modules & multi-project CLI reference.

## Quick Start
```bash
# 1. Scaffold from your 4 design documents (reads aspect_ratio & runtime from bibles)
python3 engine/create_project.py my_series \
  --pitch-bible path/to/pitch-bible.md \
  --character-bible path/to/character-bible.md \
  --ost-guide path/to/ost-guide.md \
  --script path/to/season-script.md \
  --characters "hero:Charon,heroine:Kore"

# 2. Validate, extract Breakdown & compile Episode JSON (supports 6-Module or Season Sequence Scripts)
python3 engine/script_blueprint.py validate  projects/my_series/docs/4_SEASON_SCRIPT.md --episode EP01
python3 engine/script_blueprint.py breakdown projects/my_series/docs/4_SEASON_SCRIPT.md --episode EP01
python3 engine/script_blueprint.py compile   projects/my_series/docs/4_SEASON_SCRIPT.md --episode EP01 --out projects/my_series/scenes/EP01.json

# 3. Run pre-render director & continuity audits
python3 .agents/skills/bijutsu-art-director/scripts/audit_assets.py projects/my_series/scenes/EP01.json
python3 .agents/skills/onkyo-sound-director/scripts/audit_sound.py projects/my_series/scenes/EP01.json
python3 .agents/skills/satsuei-dop-director/scripts/audit_cinematography.py projects/my_series/scenes/EP01.json
python3 .agents/skills/series-composition-director/scripts/audit_continuity.py projects/my_series/scenes

# 3. Synthesize voices (Gemini 3.8 TTS, resume-safe)
python3 engine/tts_synthesizer.py projects/my_series/scenes/EP01.json

# 4. Render 16:9 Master + <=30s 9:16 Shorts
python3 engine/pipeline.py projects/my_series/scenes/EP01.json --workers 6
```
