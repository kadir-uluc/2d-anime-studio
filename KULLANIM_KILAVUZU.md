# 2D Katmanlı Rig Anime Stüdyosu — Kullanım Kılavuzu (`v7.2`)

Bu stüdyo; senaryo denetimi, Gemini 3.8 ile çoklu konuşmacı seslendirme (TTS), Lyria 3.5 ile dinamik anime müziği (OST), Blender Eevee ile 2D katmanlı rig animasyonu (`1920x1080` 16:9) ve konuşmacı takipli YouTube Shorts (`1080x1920` 9:16) üretimini tek çatı altında birleştiren **proje bağımsız (evrensel)** bir üretim hattıdır.

---

## 1. Dizin Mimarisi

```text
2D Anime Dizi/
├── engine/                        # Evrensel stüdyo motoru (dizi bağımsızdır)
│   ├── studio_config.py           # Proje bulma, project_config.json ve varlık keşfi
│   ├── create_project.py          # Yeni dizi iskeleti & 4 aşamalı senaryo şablonu
│   ├── script_blueprint.py        # 6 modüllü senaryo QC, %25 çeyrek hesabı & JSON derleyici
│   ├── tts_synthesizer.py         # Gemini 3.8 TTS toplu seslendirme & hizalı kesim
│   ├── render_blender.py          # Blender Eevee 2D katmanlı rig & Iroshitei renderer
│   └── pipeline.py                # Uçtan uca 16:9 Master + 9:16 Shorts üretim hattı
├── .agents/skills/                # Yapay zekâ yönetmen & kalite kontrol skill'leri
│   ├── bijutsu-art-director/      # Sanat & sprite denetimi (audit_assets.py)
│   ├── onkyo-sound-director/      # Ses kastı & zamanlama denetimi (audit_sound.py)
│   ├── ost-composer-director/     # Lyria 3.5 çoklu OST üretici (generate_ost_themes.py)
│   ├── satsuei-dop-director/      # Kamera, lens & ışık denetimi (audit_cinematography.py)
│   ├── series-composition-director/# Bölüm devamlılık & Shorts denetimi (audit_continuity.py)
│   └── video-qa-director/         # Çıktı MP4 teknik QA kontrolü (inspect_video.py)
├── assets/common_sprites/         # Ortak efekt katmanları (shock_lines, TBC kartı vb.)
├── audio/ost/                     # Paylaşılan temel enstrümantal OST temaları
├── projects/
│   └── <dizi_slug>/               # Her seri için tamamen yalıtılmış klasör
│       ├── project_config.json    # Karakter sesleri, rig koordinatları ve insert ayarları
│       ├── SERIES_BIBLE.md        # Dizi evreni, karakter tutarlılığı ve kast kilidi
│       ├── assets/
│       │   ├── environments/      # 16:9 arka plan görselleri (.jpg/.png)
│       │   ├── v3_rig/            # Transparan karakter torso & head sprite'ları (.png)
│       │   └── v6_rig/            # Özel insert katmanları ve title card'lar
│       ├── audio/
│       │   ├── ost/               # Diziye özel OST (yoksa kök audio/ost kullanılır)
│       │   └── <bolum_adi>/       # Bölüm bazlı L01.wav, L02.wav ... ses dosyaları
│       ├── scenes/                # Bölüm JSON senaryoları (EP01.json, EP02.json...)
│       └── output/                # Üretilen 16:9 Master MP4 ve output/shorts/ klipleri
├── KULLANIM_KILAVUZU.md           # Bu kılavuz
└── .env                           # GEMINI_API_KEY=... (asla Git'e yüklenmez!)
```

---

## 2. Sistem Gereksinimleri ve Kurulum

1. **Blender** (macOS varsayılan yolu: `/Applications/Blender.app/Contents/MacOS/Blender` veya `PATH` üzerinde `blender`)
2. **FFmpeg & FFprobe** (varsayılan: `/opt/local/bin/ffmpeg`, `/opt/local/bin/ffprobe` veya `PATH` üzerinde)
3. **Python 3 + Pillow** (`pip install pillow`)
4. **Gemini API Anahtarı:** Proje kökündeki `.env` dosyasına ekleyin:
   ```env
   GEMINI_API_KEY="AIza..."
   ```
   > **Güvenlik:** `.gitignore` dosyası `.env` dosyasını korur; API anahtarınızı hiçbir zaman koda veya Git deposuna yazmayın.

---

## 3. Sıfırdan Yeni Bir Anime Dizisi Başlatma

### Adım 1 — Yeni Proje İskeleti Oluşturun
```bash
python3 engine/create_project.py benim_dizim \
  --title "Benim Yeni Dizim" \
  --characters "akira:Charon,mei:Leda,ren:Kore" \
  --lang en-US
```
Bu komut `projects/benim_dizim/` altında tüm alt klasörleri, `project_config.json` dosyasını ve `SERIES_BIBLE.md` şablonunu otomatik oluşturur.

* `--characters`: `<karakter_id>:<Gemini3.8SesAdi>` biçiminde tanımlanır.
* `default_sign`: İki kişilik veya tekli planlarda kadraj yönünü belirler (`1.0` = sol/protagonist ağırlıklı kadraj, `-1.0` = sağ/karşı taraf). `project_config.json` içinden her karakter için `w`, `h`, `neck_uv`, `eye_shadow_uv` ve `default_sign` özelleştirilebilir.

### Adım 2 — Sanat Varlıklarını Hazırlayın (`assets/`)
1. **Arka Planlar (`assets/environments/`):** `1920x1080` tam sahne arka planları (`<location_preset.lower()>.jpg` / `.png`). Mobilyalar arka planın parçası olmalıdır; karakter/sahne üstünde havada uçan kesme mobilya katmanı kullanılmaz.
2. **Karakter Rig Katmanları (`assets/v3_rig/`):** Her `<cid>` için en az şu transparan PNG dosyaları bulunmalıdır:
   * `<cid>_torso.png` (Sadece gövde + boyun kökü; arka plan şeffaf)
   * `<cid>_head_neutral.png`, `<cid>_head_mid.png`, `<cid>_head_open.png`, `<cid>_head_blink.png`, `<cid>_head_half_blink.png`
   * İsteğe bağlı ifadeler (motor diskte gördüğünü otomatik yükler): `angry.png`, `shock.png`, `sad.png`, `tearful.png`, `smirk.png`, `eye_dart.png`
3. **Insert ve Başlık Kartları (`assets/v6_rig/`):** Yakın plan insert veya bölüm açılış kartı görselleri. Katmanlı hareketli insert'ler (`ring_slam`, `glass_shatter` vb.) gerekiyorsa `project_config.json` içindeki `inserts` bölümüne tanımlanır.

### Adım 3 — 4 Katmanlı Senaryo Paketi ve 6 Modüllü Sahne Mimarisi
Yeni seri üretiminde tüm bölümler standart **4 Katmanlı Paket** üzerinden hazırlanır (`create_project.py` otomatik şablonları üretir):
1. **Pitch Bible (`1_PITCH_BIBLE.md` / `SERIES_BIBLE.md`):** Format, logline, evren sütunları ve ses kastı kilidi.
2. **Beat Sheet (`scenes/EP01_BEAT_SHEET.md`):** %25'lik 4 Çeyrek zamanlama bütçesi (**Q1** `%00–25` Kanca/Atmosfer, **Q2** `%25–50` Tırmanma, **Q3** `%50–75` Doruk/Kriz, **Q4** `%75–100` Çözülme/Cliffhanger — her çeyrek `±%5` tolerans içinde).
3. **6 Modüllü Çekim Senaryosu (`scenes/EP01_SCRIPT.md`):** Her sahne şu 6 modülden oluşur:
   * `SCENE [NO] / [INT/EXT] - [MEKAN] - [IŞIK/ZAMAN] [[MM:SS] - [MM:SS]] [Q1..Q4]`
   * `Cinematography:` + `Palette:` (Işık ve renk paleti token'ları)
   * `AUDIO:` (Diegetic `[SFX]`, ortam uğultusu, `[OST Cue: ...]`)
   * **Fiziksel Eylem:** Yalnızca kameranın görebildiği aksiyon ve `[PROP: ...]` nesneleri (**iç düşünce cümlesi yasak**)
   * **Diyalog:** `KARAKTER ADI` + `(Alt-metin / ses tonu parantezi)` + konuşma repliği
   * **Geçiş Vektörü:** Sahne sonu kesin kesme (`CUT TO:`, `SMASH CUT TO:`, `MATCH CUT TO:`, `FADE OUT.`)
4. **Teknik İşaret Dökümü ve JSON Derleme (`script_blueprint.py`):**
   ```bash
   # 6 maddelik Teslim Öncesi QC doğrulaması (Eylem gözlemi, parantez alt-metin, obje, palet, kesme, ±%5 çeyrek süre)
   python3 engine/script_blueprint.py validate  projects/benim_dizim/scenes/EP01_SCRIPT.md

   # Departman teknik dökümü (breakdowns/EP01_TECH_CUES.json)
   python3 engine/script_blueprint.py breakdown projects/benim_dizim/scenes/EP01_SCRIPT.md

   # Pipeline için hazır EP01.json dosyasına derle
   python3 engine/script_blueprint.py compile   projects/benim_dizim/scenes/EP01_SCRIPT.md
   ```

---

## 4. Üretim Öncesi 4 Yönetmen Denetimi

Render ve API harcaması yapmadan önce sırayla tüm yönetmen script'lerini çalıştırın:

```bash
EP="projects/benim_dizim/scenes/EP01.json"

# 1. Sanat & Rig Denetimi (Bijutsu)
python3 .agents/skills/bijutsu-art-director/scripts/audit_assets.py "$EP"

# 2. Ses Kastı & V.O. Denetimi (Onkyō)
python3 .agents/skills/onkyo-sound-director/scripts/audit_sound.py "$EP"

# 3. Kamera, Lens & Işık Sürekliliği (Satsuei DOP)
python3 .agents/skills/satsuei-dop-director/scripts/audit_cinematography.py "$EP"

# 4. Sezon / Bölüm Devamlılığı (Series Composition)
python3 .agents/skills/series-composition-director/scripts/audit_continuity.py projects/benim_dizim/scenes
```

---

## 5. Seslendirme (Gemini 3.8 TTS) ve OST Müziği

### Seslendirme
* **Tek Model Kilidi:** Bir bölüm içinde baştan sona aynı TTS modeli kullanılır (`project_config.json -> tts.model`, varsayılan `gemini-3.8-flash-tts`).
* **Kota Verimliliği:** Diyaloglar otomatik olarak sahnelere göre en fazla 8 repliklik (`--max-turns 8`) gruplara bölünür. Bu sayede `~55` repliklik bir bölüm yalnızca `~7-8` API isteği harcar.
* **Önbellekten Devam Etme:** Oluşan `L01.wav`, `L02.wav` dosyaları atlanır; kota dolarsa ertesi gün yenilemeden (`00:00 PST` = `11:00 TRT`) sonra aynı komutu tekrar çalıştırmak yeterlidir.

```bash
# Önce API harcamadan kaç batch gerekeceğini görün:
python3 engine/tts_synthesizer.py projects/benim_dizim/scenes/EP01.json --dry-run

# Gerçek seslendirme:
python3 engine/tts_synthesizer.py projects/benim_dizim/scenes/EP01.json
```

### Arka Plan Müziği (OST)
```bash
# Kök veya proje bazlı OST durumunu kontrol edin:
python3 .agents/skills/ost-composer-director/scripts/generate_ost_themes.py --project projects/benim_dizim --dry-run

# Eksik temaları üretin:
python3 .agents/skills/ost-composer-director/scripts/generate_ost_themes.py --project projects/benim_dizim
```

---

## 6. Final Render (16:9 Master + 9:16 Shorts) ve QA

Tüm WAV dosyaları ve görseller hazır olduğunda tek komutla tam üretimi başlatın:

```bash
python3 engine/pipeline.py projects/benim_dizim/scenes/EP01.json --workers 6
```

**Faydalı bayraklar:**
* `--workers 4`: Paralel Blender worker sayısını belirler (Mac RAM/CPU durumuna göre ayarlayın).
* `--skip-render`: Blender kareleri zaten hazırsa sadece ses miksajı, altyazı ve MP4 paketlemeyi yeniden yapar.
* `--audio-dir <yol>`: Varsayılan `audio/<bolum_adi>` yerine özel bir ses klasörü gösterir.

### Video Kalite Kontrol (QA)
Üretilen MP4 dosyalarını yayınlamadan önce teknik olarak doğrulayın:
```bash
python3 .agents/skills/video-qa-director/scripts/inspect_video.py \
  projects/benim_dizim/output/EP01_MASTER_16x9.mp4 \
  --out-dir /tmp/qa_ep01 --frames 6
```
Kontrol hedefleri: `av_drift_sec` değerinin `0.0` (veya `< 0.05s`) olması, ses seviyesinin yaklaşık `-14 LUFS` civarında olması, istenmeyen uzun siyah kare veya sessizlik bloklarının bulunmaması.

---

## 7. Mevcut Projeye (`son_dugun_cani` Bölüm 2) Kaldığı Yerden Devam Etme

Bölüm 2 için `L01.wav..L25.wav` zaten önbellekte hazırdır. Kalan `L26–L55` (4 batch) ve ardından tam render için:

```bash
# 1) Kalan 30 repliği seslendir (4 TTS isteği)
python3 engine/tts_synthesizer.py projects/son_dugun_cani/scenes/EP02_V7_2_EN.json

# 2) Ses denetimini doğrula
python3 .agents/skills/onkyo-sound-director/scripts/audit_sound.py \
  projects/son_dugun_cani/scenes/EP02_V7_2_EN.json \
  --audio-dir projects/son_dugun_cani/audio/ep02_v7_2_en

# 3) Bölüm 2 16:9 Master + 3x 9:16 Shorts üret
python3 engine/pipeline.py projects/son_dugun_cani/scenes/EP02_V7_2_EN.json --workers 6
```

---

## 8. Sık Karşılaşılan Hatalar ve Çözümleri

* **`429 RESOURCE_EXHAUSTED (per day / RPD)`:** Free-tier günlük TTS isteği (`10 istek/gün`) dolmuştur. Aynı modelle devam etmek için sıfırlanma saatini (`11:00 TRT`) bekleyip `tts_synthesizer.py` komutunu yeniden çalıştırın (mevcut `.wav` dosyalarını tekrar üretmez).
* **`[Sakkan_COC] Missing torso for <cid>`:** `projects/<slug>/assets/v3_rig/<cid>_torso.png` dosyası eksik veya adı yanlış yazılmış demektir.
* **`Missing line WAV`:** `pipeline.py` çalıştırmadan önce `tts_synthesizer.py` ile tüm diyalog satırlarının üretildiğinden emin olun.
* **`GEMINI_API_KEY bulunamadı`:** Kök dizindeki `.env` dosyasında geçerli bir `GEMINI_API_KEY=...` satırı olduğundan emin olun.
