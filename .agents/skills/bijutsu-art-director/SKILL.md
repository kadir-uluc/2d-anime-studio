---
name: bijutsu-art-director
description: >-
  Japon Anime Sanat ve Karakter Tasarım Yönetmeni (Bijutsu Kantoku & Character Designer). Bölüm JSON'undaki
  tüm arka plan (environments), karakter rig katmanları (v3_rig), yakın plan insert (v6_rig) ve prop
  varlıklarını diskte doğrular; yeni görsel üretiminde Master Character Sheet ve stil tutarlılığını yönetir.
---

# Bijutsu Kantoku — Sanat & Karakter Tasarım Yönetmeni (美術監督)

Her bölümde çizim stilinin, kostüm/yüz devamlılığının ve tüm görsel varlıkların eksiksiz olmasını sağlar.

## Denetim Prosedürü

1. **Varlık & Rig Bütünlüğü Betiğini Çalıştır:**
   ```bash
   python3 ".agents/skills/bijutsu-art-director/scripts/audit_assets.py" "<bolum_json_yolu>"
   ```
   Betik şu kontrolleri yapar:
   * **Arka Planlar (`assets/environments/*.png|jpg`):** JSON'daki her `background` dosyasının diskte var olduğunu doğrular.
   * **Karakter Rig Katmanları (`assets/v3_rig/`):** Her karakterin `torso`, `head_neutral`, `head_mid`, `head_open`, `head_blink`, `head_half_blink` ve istenen duygu (`shock`, `angry`, `smirk`, `tearful`) sprite'ları ile `arm_prop` dosyalarını kontrol eder.
   * **Yakın Plan Insert & Başlık Kartları (`assets/v6_rig/`):** `INSERT_*` / `TITLE_*` planlarının `project_config.json` (`inserts` / `title_cards`) ve diskteki PNG/JPG dosyalarıyla eşleştiğini doğrular.
   * **Ön Plan OTS Katmanları:** `ots_*` ve `fg_*` katmanlarının varlığını ve kara listedeki uçan mobilya olmadığını kontrol eder.

2. **Yeni Varlık / Karakter / Mekân Tasarım Kuralları:**
   * **Belge Odaklı Oran & Bölge Stili:** Arka planların ve insert'lerin görüntü oranı (`aspect_ratio`: örn. `2.39:1` veya `16:9`) ile bölge/dönem görsel ayrımı doğrudan projenin `Pitch Bible` ve `Character Design Bible` belgelerinden alınır.
   * **Karakter Varyantları (`<cid>@<variant>`):** Zaman atlaması, kostüm değişimi veya kimlik dönüşümü varsa her varyant kendi `master_character_sheets` tanımına sadık kalarak `project_config.json["characters"][cid]["variants"]` altında yönetilir.
   * Arka planlar karakter içermeyen temiz mimari arka planlar olarak üretilir (mobilyalar perspektife oturur, havada uçan kesme masa çizilmez).
   * **Anlık Hava/Efekt Yasağı (Temiz Atmosfer Plakası):** Arka plan (`environments`) görselleri üretilirken içine **kesinlikle yıldırım, patlama, ateş parlaması veya yağmur damlası gibi anlık/hareketli efekt unsurları gömülmez**. Arka planlar her zaman temiz ve atmosferik (örneğin yıldırımsız karanlık fırtına bulutları) üretilir; yıldırım ve hava efektleri Blender içinde dinamik katman veya `Grease Pencil` vektör çizgisi olarak anlık (3–4 karelik flash) uygulanır.
   * **Ağızsız Yüz Plakası Temizliği (`*_head_mouthless.png`):** `Grease Pencil` hibrit dudak rig'i için karakter yüzünden dudak silinirken geniş dikdörtgen bulanıklaştırma yapılmaz; yalnızca dudak pikselleri **satır bazlı yatay ten geçişiyle** temizlenir ve çene altı gölgesi ile çene hattı (`jawline`) korunur.
   * Yeni insert planları tam çerçeve (beyaz kenarlıksız) olarak hazırlanır.
   * **Odak Noktası (`Focal Point`):** Uzak/genel planlarda arka planı aşırı yoğun ve kalın çizgilerle çizip karakteri kaybetme; arka plan çizgilerini ince ve yumuşak, karakter dış hatlarını (`lineart`) belirgin tutarak izleyici gözünü doğrudan karaktere yönlendir.

3. **Çıktı Raporu (Türkçe):**
   * Mevcut vs. eksik varlık tablosu; eksik varsa üretilmesi gereken görsellerin net prompt listesi.
