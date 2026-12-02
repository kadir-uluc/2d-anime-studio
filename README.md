# 2D Anime Studio (`v7.2`)

Project-agnostic **2D Layered Rig Anime Production Engine** combining AI screenwriting/direction skills, Gemini 3.8 multi-speaker TTS synthesis, Lyria 3.5 dynamic OST composition, Blender Eevee 2D rig compositing (`1920x1080` 16:9), and automated speaker-tracked YouTube Shorts (`1080x1920` 9:16).

## Documentation
- **[Kullanım Kılavuzu (Türkçe)](KULLANIM_KILAVUZU.md)** — Sıfırdan kurulum, yeni proje oluşturma, seslendirme, render ve QA adımları.
- **[Studio Architecture Overview](ANTIGRAVITY_ANIME_PIPELINE.md)** — Engine modules & multi-project CLI reference.

## Quick Start
```bash
# 1. Scaffold a new anime series (4-Tier Bible + Beat Sheet + 6-Module Script)
python3 engine/create_project.py my_series \
  --title "My Series" \
  --characters "hero:Charon,heroine:Kore" \
  --lang en-US

# 2. Validate 6-Module Script (25% Quarter Pacing +/-5% & QC), extract Breakdown & compile JSON
python3 engine/script_blueprint.py validate  projects/my_series/scenes/EP01_SCRIPT.md
python3 engine/script_blueprint.py breakdown projects/my_series/scenes/EP01_SCRIPT.md
python3 engine/script_blueprint.py compile   projects/my_series/scenes/EP01_SCRIPT.md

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
