---
name: video-qa-director
description: >-
  Bağımsız 2D Anime Video Kalite Kontrol (QA) Yönetmeni. Üretilen MP4 videolarını teknik (ffprobe, -24 LKFS / proje hedefi,
  siyah kare, sessizlik, A/V senkron kayması) ve görsel (kare kare kadraj, dudak senkronu, yüz gölgesi, bokeh/artefakt,
  altyazı temizliği, sahne geçişleri) açılarından denetler ve ONAY / REVİZYON raporu üretir.
---

# Video QA Director (Sō Sakkan + Teknik Kalite Kontrol)

Üretilen herhangi bir anime bölüm veya önizleme MP4 videosunu **bağımsız bir denetçi** gibi kontrol eder. Yalnızca kanıtlanmış (ölçülen veya karede gözle görülen) bulguları raporlar.

## Denetim Prosedürü

1. **Teknik & Kare Çıkarma Betiğini Çalıştır:**
   ```bash
   python3 ".agents/skills/video-qa-director/scripts/inspect_video.py" "<video_mp4_yolu>" --out-dir "<gecici_klasor>" --frames 8 [--manifest "<output>/<ep>_manifest.json"]
   ```
   Betik şu ölçümleri JSON + özet olarak verir:
   * Çözünürlük (proje belgelerindeki `aspect_ratio` hedefi ile karşılaştırılır), FPS, codec, video süresi, ses süresi ve **A/V kayma farkı (`av_drift_sec`)**
   * **Entegre ses seviyesi (`I` LUFS)** ve **True Peak (`TP` dBTP)** (`hedef: proje OST rehberine göre -24.0 ± 1.5 LKFS veya web için -14.0 ± 1.5 LUFS`, `TP <= -0.5 dBTP`)
   * **Siyah kare tespiti (`blackdetect`)** — beklenmeyen 0.5 sn+ siyah boşluklar
   * **Uzun sessizlik tespiti (`silencedetect`)** — 2.5 sn+ ölü sessizlikler (`--manifest` verilirse `audio_vacuum: true` olan bilinçli dramatik sessizlikleri `intentional_vacuum: true` olarak ayırır)
   * Video boyunca eşit aralıklı (veya sahne değişimlerinden) PNG kareler (`frame_01.png` ... `frame_NN.png`)

2. **Görsel Kare İncelemesi (`read_file` ile):**
   Çıkarılan tüm PNG kareleri görsel olarak incele ve her karede şunları kontrol et:
   * **Kadraj & Kompozisyon:** Kesik kafa/göz, havada uçan kesme masa/mobilya, yanlış katman sıralaması.
   * **Çizim & Renk (`Iroshitei`):** Göz rengi uyuşmazlığı, yüz gölgesinin (`IROSHITEI_HYO`) taşması/sert kesilmesi, ön plan bokeh/toz katmanında dikdörtgen/şerit artefaktı.
   * **Altyazı Hijyeni:** Okunaklılık, taşma, `<tag>` veya `_director_note` sızıntısı, iç seslerde (`V.O.`) italik stil.
   * **Dudak Senkronu & İfade:** Konuşma anında doğal ağız açıklığı, `V.O.` / başlık kartında kapalı ağız.

3. **Geçici Kareleri Temizle** (`--out-dir` klasörünü sil — SSD'de çöp bırakma).

4. **Standart Karar Raporu (Türkçe):**
   * **Karar:** `✅ ONAY` veya `⚠️ REVİZYON GEREKLİ`
   * **Teknik Özet Tablosu:** Çözünürlük, FPS, Süre, A/V Kayması, LUFS, True Peak, Siyah Kare / Sessizlik.
   * **Görsel Bulgular:** Varsa her hata için **zaman damgası (`mm:ss`) + net açıklama + önerilen düzeltme**. Hata yoksa açıkça *"Görsel hata bulunmadı"* yaz.
