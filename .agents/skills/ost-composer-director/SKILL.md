---
name: ost-composer-director
description: >-
  Japon Anime Bestecisi ve Çoklu OST Yönetmeni (Music Composer / OST Director). Sahne atmosferlerine
  (lighting_mood) veya proje özel ost_prompts / ost_mood_map tanımlarına göre enstrümantal anime OST
  temalarını (Lyria 3.5 veya harici WAV) yönetir ve engine/pipeline.py içinde yumuşak crossfade ile
  Stem 2 (Auto-Ducked BGM) kanalına bağlar.
---

# Besteci & Çoklu OST Yönetmeni (`ost-composer-director`)

Dizide tüm sahnelerde tek bir müzik çalması yerine, sahnenin duygusal atmosferine (`lighting_mood` veya `project_config.json` içindeki `ost_mood_map`) göre dinamik olarak değişen ve yumuşak geçişlerle (`1.6 sn crossfade`) bağlanan **çoklu enstrümantal anime OST temalarını** yönetir.

## Varsayılan Evrensel OST Temaları (`audio/ost/` veya `<proje>/audio/ost/`)

| Dosya Adı | Varsayılan `lighting_mood` | Duygu & Enstrümantasyon |
| :--- | :--- | :--- |
| `ost_romance_yearning.wav` | `morning_sun`, `soft_interior`, `golden_bokeh` | Sıcak yaylılar, duygusal piyano, zarif atmosfer |
| `ost_mystery_secrets.wav` | `luxury_night`, `cold_glamour` | Gece minimalist piyano, soğuk atmosferik gizem ve gerilim |
| `ost_tension_betrayal.wav` | `dramatic_rim`, `warm_tension` | Koyu çello ostinato, gergin piyano, yüzleşme ve gerilim |
| `ost_climax_revelation.wav` | `rainy_blue` | Dramatik orkestral doruk, fırtına ve kırılma anı |

> **Proje Bazlı Özelleştirme (Belgeden Üretime):** Her seri kendi `OST Guide` belgesi ve `project_config.json` dosyası içinde `ost_mood_map`, `ost_cues` (bölüm + zaman damgası bazlı cue haritası) ve `ost_prompts` (karakter leitmotif'leri + bölüm varyasyonları) tanımlayarak seriye özgü müzik direktiflerini kullanabilir (`--project <proje_dizini>`).

## Kullanım Prosedürü

1. **OST Durumunu Kontrol Et (API çağırmadan):**
   ```bash
   python3 ".agents/skills/ost-composer-director/scripts/generate_ost_themes.py" --project projects/<series_slug> --dry-run
   ```
2. **Eksik OST Temalarını `Lyria 3.5` ile Üret:**
   ```bash
   python3 ".agents/skills/ost-composer-director/scripts/generate_ost_themes.py" --project projects/<series_slug>
   ```
   * Not: İsterseniz kendi hazırladığınız enstrümantal `.wav` dosyalarını aynı isimlerle `<proje>/audio/ost/` içine bırakabilirsiniz; mevcut dosyalar asla üzerine yazılmaz.
3. **Otomatik Çoklu OST & Audio Vacuum Miksajı (`engine/pipeline.py`):**
   * `build_adaptive_ost_bed()` önce planın **`ost_cue`** değerini, yoksa `lighting_mood` -> `ost_mood_map` eşlemesini okuyarak ilgili OST dosyasını seçer, sahne geçişlerinde `1.6 sn` yumuşak crossfade ile birleştirir ve `audio_vacuum: true` anlarında 1 karede `0 dB`'e keser.
   * `audio/ost/` içinde eksik tema varsa otomatik olarak `project_config.json` içindeki `default_bgm` (veya sessiz katman) kullanılır (render asla çökmez).
