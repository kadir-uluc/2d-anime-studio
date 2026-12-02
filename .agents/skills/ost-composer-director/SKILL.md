---
name: ost-composer-director
description: >-
  Japon Anime Bestecisi ve Çoklu OST Yönetmeni (Music Composer / OST Director). Sahne atmosferlerine
  (lighting_mood) göre 4 temel enstrümantal anime OST temasını (Lyria 3.5 veya harici WAV) yönetir ve
  cinematic_pipeline_v6_2.py içinde yumuşak crossfade ile Stem 2 (Auto-Ducked BGM) kanalına bağlar.
---

# Besteci & Çoklu OST Yönetmeni (`ost-composer-director`)

Dizide tüm sahnelerde tek bir müzik çalması yerine, sahnenin duygusal atmosferine (`lighting_mood`) göre dinamik olarak değişen ve yumuşak geçişlerle (`1.6 sn crossfade`) bağlanan **4 özgün anime OST temasını** yönetir.

## 4 Kanonik OST Teması (`audio/ost/`)

| Dosya Adı | Eşleşen `lighting_mood` | Duygu & Enstrümantasyon |
| :--- | :--- | :--- |
| `ost_wedding_warm.wav` | `golden_bokeh` | Sıcak yaylılar, romantik piyano, zarif balo salonu |
| `ost_tension_betrayal.wav` | `dramatic_rim` | Koyu çello ostinato, gergin piyano, ihanet ve yüzleşme |
| `ost_rainy_mystery.wav` | `rainy_blue`, `cold_glamour` | Gece minimalist piyano, soğuk atmosferik gizem (Kael teması) |
| `ost_morning_hope.wav` | `morning_sun` | Ferah akustik piyano ve hafif yaylılar, uyanış ve strateji |

## Kullanım Prosedürü

1. **OST Durumunu Kontrol Et (API çağırmadan):**
   ```bash
   python3 ".agents/skills/ost-composer-director/scripts/generate_ost_themes.py" --dry-run
   ```
2. **Eksik OST Temalarını `Lyria 3.5` ile Üret (bir kez üretilir, 10 bölümde kullanılır):**
   ```bash
   python3 ".agents/skills/ost-composer-director/scripts/generate_ost_themes.py"
   ```
   * Not: İsterseniz kendi hazırladığınız (Suno/Udio/telifsiz) enstrümantal `.wav` dosyalarını aynı isimlerle `audio/ost/` içine bırakabilirsiniz; mevcut dosyalar asla üzerine yazılmaz.
3. **Otomatik Çoklu OST Miksajı (`cinematic_pipeline_v6_2.py`):**
   * `build_v7_1_multi_ost_bgm_stem()` her planın `lighting_mood` bilgisini okuyarak ilgili OST dosyasını seçer, sahne geçişlerinde `1.6 sn` yumuşak `acrossfade` ile birleştirir ve `Stem 2` (Auto-Ducked BGM) kanalına verir.
   * `audio/ost/` içinde eksik tema varsa otomatik olarak varsayılan `audio/ep01_bgm.wav` kullanılır (render asla çökmez).
