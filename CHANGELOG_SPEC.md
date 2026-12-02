# CHANGELOG_SPEC — Doküman Uyumu, Katman Doğrulaması ve Çelişki Kaydı

> Bu dosya, kod değişikliği yapılmadan önce kaynak dokümanlar (`projects/the_unnamed_city/docs/*.md`), stüdyo motoru (`engine/*.py`) ve QA/denetim betikleri (`.agents/skills/*/scripts/*.py`) arasındaki uyumsuzlukların, ağız/katman kanıtlarının ve sorulması gereken doküman çelişkilerinin kaydıdır.

---

## 1. Doğrulanan Teknik Kanıtlar (Mevcut Kod & Asset İncelemesi)

1. **EP01 Ham Derleme Bulguları (`python3 engine/script_blueprint.py compile ... EP01`):**
   - Toplam shot: `57`, toplam süre: `184.49 sn` (kaynak `4_SEASON_SCRIPT.md` bölüm hedefi: `600 sn`).
   - Neden: `engine/script_blueprint.py` satır `501` (`est_sec = max(1.8, round(len(dlg["text"].split()) / 2.4, 2))`), sahne başlıklarındaki `[MM:SS - MM:SS]` damgalarını (`t0`, `t1`, `duration_sec`) yoksayıyor ve diyalogsuz sahne içi aksiyon sürelerini hiç üretmiyor.
   - `camera_angle`: `57/57` `'eye_level'` (`satır 482, 538, 571` sabit kodlu).
   - `camera_motion`: `57/57` `'auto'` (`satır 483, 539, 572` sabit kodlu).
   - `camera_style`: yalnızca `establishing_wide`, `over_the_shoulder`, `close_up` (`satır 481, 509, 537`).
   - `lighting_mood`: `57/57` `'rainy_blue'` (`satır 158–159` bölüm başındaki tek `ep_palette`'i her sahneye kopyalıyor; `satır 47` `PALETTE_TO_MOOD` içinde `"rain"` ilk sırada olduğu için `"cold rain-slicked asphalt"` tüm 57 shot'ı `rainy_blue` yapıyor).
   - `ost_cue`: `create_project.py` satır `338–341` yeni projelerde `lighting_moods`, `ost_mood_map`, `ost_cues`, `ost_prompts` alanlarını `{}` bırakıyor (`the_unnamed_city/project_config.json` dosyası ise daha sonra elle doldurulmuş).
   - `audio_vacuum`: yalnızca 1 shot (`EP01_S8_L29`), `satır 459` sadece son diyalog shot'ında sınırlı anahtar kelimelere bakıyor.
   - Karakter görünüm alanları: `2_CHARACTER_BIBLE.md` içindeki göz rengi, yara izi (`anchor scar`), yaş varyantı kostümü ve imza rekvizitler (`tweezers`, `music box`, `choker`, `charred brass gear`) `create_project.py` veya `script_blueprint.py` çıktısına (`master_character_sheets` / `character_states`) aktarılmıyor.

2. **Ağız / Katman Sırası Kanıtı (`render_blender.py`, `rig_2d_blender.py`, `assets/v3_rig/`):**
   - `engine/render_blender.py` `make_iroshitei_head` (`satır 448`): Kafa düzlemi gövdenin (`y=0`) önünde **`y = -0.02`** konumunda (kamera `-Y`'den `+Y`'ye baktığı için doğru sırada, yüzün önünde) ve `mid`/`open`/`blink` durumları aynı düzlem üzerinde `ShaderNodeMix` ile değişir (`satır 479–496`). Yani `render_blender.py`'de Z-katman sırası yüzün arkasında kalma hatası yok.
   - Ancak `render_blender.py` içinde iki doğrulanmış gerçek hata var:
     1. `satır 71` konuşmacıyı `"damian"` olarak yazarken `satır 919` (`lspk == cid`) karşılaştırması `"damian" == "damian@24"` yüzünden `False` döner ve varyant karakterlerde dudak senkronu hiç tetiklenmez.
     2. `projects/the_unnamed_city/assets/v3_rig/*_head_open.png` / `_mid.png` (`scripts/prep_2d_rig_sprites.py`) yüz üstüne yapıştırılmış piksel yamalarıdır (`kael_head_open.png` diff `y=[337,351]`, `damian_24` `y=[321,346]`, `elena_22` `y=[429,453]`).
   - `engine/rig_2d_blender.py` (Armature + Shape-Key prototipi):
     - `cav_obj` (ağız içi) `y = -0.010` (`satır 293`), `head_obj` (yüz mesh'i) `y = -0.018` (`satır 277`) — Z katmanı doğru.
     - Önceki prototipte Kael'in konuşan ağzının altta görünmesinin kanıtlanan nedeni: `kael_head_neutral.png` (896x1200) üzerinde gerçek dudak çizgisi `y = 346 px` (`v = 0.7117`) iken ilk prototip `v = 0.6975` (`y = 363 px` alt dudak gölgesi) satırını bölmüş; Damian'da ise (`y = 328 px`, `v = 0.7267` yerine çene gölgesi `y = 344 px` bölündüğü ve `L02.wav` zarfı normalize edilmediği için) hareket kaybolmuştu. Piksel cetveliyle doğrulandı ve prototipte düzeltildi.

3. **Lip-Sync & `avert_gaze_pre_speech` (`engine/pipeline.py` satır `136–150`):**
   - `satır 143–145`: `is_vo` veya `visual_focus == "listener_reaction"` durumunda `lip_sync = False` kapanıyor; `video-qa-director/SKILL.md` satır `31` (*"`V.O.` / başlık kartında kapalı ağız"*) ile uyumludur.
   - `satır 149–150`: Her 3 shot'ta bir (`idx % 3 == 0`) konuşan karaktere otomatik `micro_gesture = "avert_gaze_pre_speech"` atanıyor — aşağıda Çelişki #4 olarak listelendi.

4. **QA & Audit Betikleri:**
   - `.agents/skills/video-qa-director/scripts/inspect_video.py` (`satır 39, 97–117`): `expected_canvas` değerini okuyor ama `resolution` ile karşılaştırmıyor; `ffmpeg` kare çıkarma `returncode` kontrolü yapmıyor; `pass/fail`, `görsel_inceleme_gerekli` veya diyalog anlarından seçilmiş kare alanı üretmiyor.
   - `.agents/skills/satsuei-dop-director/scripts/audit_cinematography.py`, `audit_assets.py`, `audit_sound.py`, `audit_continuity.py`: Bölüm JSON'u ile 4 kaynak doküman arasında çapraz uyum kontrolü yapmıyorlar; `audit_spec_compliance.py` henüz yok.

---

## 2. Kod Değiştirmeden Önce Karar Bekleyen Çelişkiler (Sorular)

### Çelişki 1 — Ses Miksajı & QA Hedefi (`-24 LKFS / 30+ dB` vs `-14 LUFS / 11 LRA`)
- **Kaynak Doküman (`3_OST_GUIDE.md` satır `141–142`):** Diyalog anchor **-24 LKFS (±1 LUFS)**, sıkıştırılmamış **30 dB+ dinamik aralık** (25 dB – 105 dB).
- **Mevcut Kod & Skill'ler (`engine/pipeline.py` satır `790`, `ANTIGRAVITY_ANIME_PIPELINE.md` satır `12`, `video-qa-director/SKILL.md` satır `4, 21`):** `loudnorm=I=-14:TP=-1.5:LRA=11` (`-14 ± 1.5 LUFS`, web/YouTube streaming hedefi).
- **Soru 1:** Bu projede hem `pipeline.py` hem de `video-qa-director` (`SKILL.md` + `inspect_video.py`) hedefini tamamen `-24 LKFS (±1)` + `LRA` sınırını kaldıran sinema/yayın moduna mı çekelim, yoksa `project_config.json` içinde `audio_mastering.target_lufs` / `dynamic_range_db` okuyup `-24` (The Unnamed City gibi sinema serileri) ve `-14` (YouTube varsayılanı) arasında dinamik seçim mi yapalım?

### Çelişki 2 — Bölüm Süresi (`600 sn` vs Diyalog Yoğunluğu `~184.5 sn`)
- **Kaynak Doküman (`1_PITCH_BIBLE.md` satır `3`, `4_SEASON_SCRIPT.md` satır `25`):** Her bölüm `10:00` dakika (`600 sn`) ve sahne `[MM:SS - MM:SS]` damgalarının toplamı `600 sn`.
- **Senaryo Gerçeği (`4_SEASON_SCRIPT.md` EP01):** Ör. Scene 1 `[00:00 - 00:35]` = `35 sn` hiç diyalog yok; Scene 2 `[00:35 - 02:20]` = `105 sn` yalnızca 6 diyalog satırı var (toplam konuşma süresi `~185 sn`).
- **Soru 2:** `compile_to_episode_json` `[MM:SS - MM:SS]` süresini birebir `600 sn` tutturmak için kalan `~415 sn`'lik sessiz/aksiyon sürelerini sahne içi **otomatik çoklu aksiyon/atmosfer/insert/tepki ara planlarına** (`3–5 sn` kesmeler halinde) bölerek mi doldursun, yoksa her sahnenin sonuna uzun aksiyon blokları mı eklesin?

### Çelişki 3 — Sahne Bazlı Palet / Işık Kaynağı (`4_SEASON_SCRIPT.md`)
- **Kaynak Doküman:** `4_SEASON_SCRIPT.md` yalnızca bölüm başında tek bir `**Color Palette:**` satırı veriyor (`satır 26`), sahnelerin içinde ayrı `Palette:` başlığı yok (`cinematography:` başlığı da ayrı satır değil, aksiyon paragraflarının içinde *"Dusty amber morning light"*, *"cold gray light"*, *"sweeping crane shot"* şeklinde geçiyor).
- **Soru 3:** `sequence_bible` modunda her sahne için `lighting_mood` değeri sahnenin aksiyon/ışık metninden ve sahne sırasından (`DAWN`, `AFTERNOON`, `NIGHT`, `fluorescent`, `amber`) çıkarılıp bölüm paleti yalnızca fallback olarak kullanılsın mı — ayrıca açık sahne paleti yoksa `validate` / `audit_spec_compliance.py` uyarı olarak raporlasın mı?

### Çelişki 4 — `avert_gaze_pre_speech` Kuralı vs Karakter Kişilikleri
- **`engine/pipeline.py` satır `149–150`:** Her 3. diyalog shot'ında konuşmacıya otomatik `avert_gaze_pre_speech` (konuşma öncesi göz kaçırma) ekleniyor.
- **`2_CHARACTER_BIBLE.md` (`satır 61, 80, 101`):** Julian *"gaze is unblinking"* (asla göz kaçırmaz), Damian yüzüne dik dik yaklaşır, yalnızca Elena savunmacı olarak göz kaçırır (*"Glances are defensive and evasive"*).
- **Soru 4:** Bu otomatik `idx % 3 == 0` göz kaçırma kuralını kaldırıp yalnızca `character_bible` profiline (veya senaryo yönergesine) göre uygulayalım mı?

### Çelişki 5 — `render_blender.py` Varsayılan Rig Modu & Karakter Asset Eksikleri
- `render_blender.py` içinde hem eski PNG-swap kartonu hem de yeni `rig_2d_blender.py` (Armature + Shape-Key) + PNG Sequence (`v8.0`) bulunuyor; öte yandan `EP01..EP13` boyunca adı geçen bazı karakterlerin (`julian`, `elena@30`, `damian@32`, `armand`, `martha`, `roxy`, `baron_vance`, `lucy`) `assets/v3_rig/` sprite'ları henüz diskte yok (yalnızca EP01 + Teaser kastı var).
- **Soru 5:** `render_blender.py` içinde ana mod olarak `rig_2d_blender.py` (Armature + Shape-Key + `action_sequence` varsa Sequence) mı varsayılan olsun, yoksa `--rig-mode` ile seçilebilir mi yapılsın?

---

## 3. Uygulanan Değişiklikler (Commit Kaydı & Doküman Karşılıkları)

- **Commit `fa05a68` — Spec Katmanı (`engine/studio_config.py`, `engine/create_project.py`, `engine/script_blueprint.py`):**
  - `studio_config.py`: `parse_ost_cue_sheet()`, `parse_character_bible()`, `resolve_audio_mastering_spec()` eklendi (`3_OST_GUIDE.md` Cue tablosu, `-24 LKFS`, `2_CHARACTER_BIBLE.md` yara izi/göz rengi/kostüm/rekvizit ve `avert_gaze`/`unblinking` profili).
  - `create_project.py`: `create_project()` artık `--ost-guide` ve `--character-bible` dosyalarından `ost_cues`, `ost_prompts` ve karakter `appearance` alanlarını boş `{}` yerine otomatik dolduruyor.
  - `script_blueprint.py`: `parse_camera_directives()` (`crane`, `tilt`, `macro`, `low/high/dutch`, `OTS`, `CU`, `wide`, `track`), sahne bazlı `_infer_lighting_mood()` (aksiyon/ışık önceliği + açık `Palette:` uyarısı), `[MM:SS - MM:SS]` süre/aksiyon ara plan bölünmesi (`compile_to_episode_json()` -> EP01 `600.0 sn`, `136` shot), genişletilmiş `VACUUM_KEYWORDS` ve `target_duration_sec`/`compiled_duration_sec`/`compile_warnings` alanları eklendi.
- **Commit `5193a50` — Renderer (`engine/render_blender.py`):**
  - `render_shot()`: `extreme_close_up`/`macro` için `110mm` lens, `crane_down`/`crane_up`/`track_in`/`push_in`/`pan_left`/`pan_right`/`tilt_up`/`tilt_down` kamera hareketleri, `staging_and_interaction` fallback kamera ayrıştırması ve `lspk == cid.split("@")[0]` varyant dudak senkronu düzeltmesi uygulandı (`2.39:1` düzlem oranları ve `neutral` öncelik sırası korundu).
- **Commit `60f516b` — Ses & Göz Kaçırma (`engine/pipeline.py`):**
  - `run_enshutsu_and_sakkan_coc_gates()`: Kör `idx % 3 == 0` `avert_gaze_pre_speech` kuralı kaldırıldı; yalnızca karakterin `appearance.avert_gaze` profiline göre ve `unblinking` olmayan karakterlere uygulanıyor.
  - `produce_episode()`: `resolve_audio_mastering_spec()` ile `3_OST_GUIDE.md` hedefli `-24.0 LKFS` diyalog anchor'u ve LRA=11 sıkıştırması olmadan `alimiter` korumalı `30 dB+` dinamik aralık desteği eklendi; manifest'e `target_lufs` yazılıyor.
- **Commit `607d4f9` — QA & Uyum Denetimleri (`inspect_video.py`, `video-qa-director/SKILL.md`, `audit_cinematography.py`, `audit_sound.py`, `audit_spec_compliance.py`):**
  - `inspect_video.py`: `expected_canvas` karşılaştırması, `-24.0` (veya manifest `target_lufs`) eşik kontrolleri (`checks`), `ffmpeg` kare çıkarma `returncode` kontrolü, manifest diyalog anlarından `dialogue_frames` çıkarımı ve `REVİZYON` / `ONAY_BEKLIYOR` + `görsel_inceleme_gerekli: true` kararı eklendi.
  - `audit_cinematography.py`: `SPEC_CAMERA_MISMATCH` çapraz kontrolü eklendi.
  - `audit_spec_compliance.py`: 4 kaynak doküman ile derlenmiş bölüm JSON'unu (süre, kamera yönergeleri, OST cue'ları, ışık çeşitliliği, vakum anları, karakter görünümü) karşılaştırıp uyumsuzlukta çıkış kodu `1` dönen denetleyici eklendi.

### Doğrulama Çıktıları
- `python3 engine/script_blueprint.py validate projects/the_unnamed_city/docs/4_SEASON_SCRIPT.md --episode EP01` → `error_count: 0`, `handoff_ready: true`, `total_duration_sec: 600.0`.
- `audit_spec_compliance.py projects/the_unnamed_city/scenes/EP01.json` (eski çıktı) → `mismatch_count: 5`, `compliant: false`, `exit=1`.
- Yeni derlenen `EP01` üzerinde `audit_spec_compliance.py` → `compiled_duration_sec: 600.0`, `mismatch_count: 0`, `compliant: true`, `exit=0`.
- `inspect_video.py projects/the_unnamed_city/output/RIG_TEST_PROTO_1920x804.mp4` → `-15.4 LUFS` vs `-24.0` hedefi için `loudness_lufs: "fail"`, `decision: "REVİZYON"`, `görsel_inceleme_gerekli: true`.
