---
name: satsuei-dop-director
description: >-
  Japon Anime Görüntü Yönetmeni (Satsuei Kantoku / DOP). Render ÖNCESİNDE bölüm JSON senaryosunu lens ritmi
  (35/50/75/85mm), 180° aks kuralı, ışık-renk sürekliliği (IROSHITEI_HYO lighting_mood), sahne geçiş köprüleri,
  headroom/altyazı güvenli alanı ve kamera temposu açısından denetler ve sinematik iyileştirme önerir.
---

# Satsuei Kantoku / Görüntü Yönetmeni (DOP)

Render başlamadan **önce** bölüm JSON'unu sinematografi açısından denetleyen uzman yönetmen yeteneğidir (`video-qa-director` render *sonrası* denetim yapar, `satsuei-dop-director` ise render *öncesi* kamera ve ışık tasarımı yapar).

## Denetim Prosedürü

1. **Otomatik Sinematografi Analiz Betiğini Çalıştır:**
   ```bash
   python3 ".agents/skills/satsuei-dop-director/scripts/audit_cinematography.py" "<bolum_json_yolu>"
   ```
   Betik şu metrikleri ve uyarıları çıkarır:
   * **Lens & Ölçek Dağılımı:** `35mm` (`establishing_wide`), `50mm` (`two_shot`), `75mm` (`over_the_shoulder`), `85mm` (`intense_push`) ve `cutaway_insert` oranları.
   * **Monotonluk Tespiti:** Aynı `camera_style`'ın art arda 3+ planda tekrarlanması (izleyici yorgunluğu).
   * **180° Aks Kuralı:** Aynı mekândaki ardışık `two_shot` planlarında `midground` karakterlerinin sol/sağ yer değiştirmesi.
   * **Işık-Renk Sürekliliği (`IROSHITEI_HYO`):** Aynı sahne içinde dramatik kırılma olmadan sert `lighting_mood` zıplamaları.
   * **Mekân Geçiş Köprüleri:** Farklı `ENV_*` mekânına `establishing_wide` olmadan ani geçiş (ışınlanma).
   * **Kadraj & Ön Plan Hijyeni:** Kara listedeki uçan poligon masa etiketleri, `V.O.` planında yanlış `lip_sync`.

2. **Anime Sinematografi & Storyboard Politikası (4 Temel Kural):**
   * **Klasik Sahne Giriş Formülü (`ELS → MS → CU`):** Yeni mekâna girerken sırayla 1) `establishing_wide` (`35mm` — neredeyiz?), 2) `medium_shot` (`42mm` — kim var?), 3) `close_up` / `intense_push` (`85mm` — ne hissediyor?) ritmini uygula.
   * **Aksiyon & Çatışma Kontrastı:** Art arda aynı ölçekte kalma; geniş ve dar planları çaprazla (`low_angle` + `medium_shot` hazırlık → `extreme_close_up` `110mm` vuruş/şok göz anı → `two_shot` / `cutaway_insert` + `dutch_angle` etki).
   * **Diyalog Monotonluğunu Kırma (`Max 4.5 sn` + 180° Aks + Tepki Kesmesi):** `4.5 sn`'den uzun tek plan bırakma (`_A`/`_B` böl); 180° aksını koru; `OTS` konuşmacı cümlesinin en vurucu yerinde dinleyicinin `MCU` tepkisine (`listener_reaction`) kes.
   * **Kompozisyon (`1/3 Kuralı + Bakış Boşluğu / Lead Room`):** Karakter sağa bakıyorsa sol 1/3'te, sola bakıyorsa sağ 1/3'te konumlandır; `camera_angle` (`eye_level`, `low_angle`, `high_angle`, `dutch_angle`) ve `camera_motion` (`auto`, `track_back`, `tilt_up`, `tilt_down`, `static`) ile duyguyu güçlendir.
   * **Belgeden Gelen Oran & Işık Kuralları:** Kadraj oranı (`aspect_ratio`: `2.39:1`, `16:9` vb.) ve görsel ışık kuralları projenin kendi `Pitch/Character Bible` belgelerinden okunur. Uygun yerlerde **`split_shadow` (`left`/`right` chiaroscuro yarım-yüz gölgesi)** ve **`visual_effect: "heartbeat_eye_flare"`** makro göz nabzı parlamasını uygula.
   * **Darbe Kareleri (`impact_frame: true`):** Tokat, kadeh kırılması, masaya dosya vurma veya doruk şok anlarında 2 karelik siyah-beyaz kontrast darbe flaşı (`impact_frame`) ve `camera_shake` kullan.

3. **Yönetmen Değerlendirmesi & İyileştirme Önerisi (Türkçe):**
   * **Sinematografi Özeti:** Lens dağılım tablosu ve sahne ışık haritası.
   * **Öncelikli İyileştirmeler:** Her bulgu için `shot_id` + mevcut ayar → önerilen sinematik ayar (ör. `two_shot` → `over_the_shoulder` veya `extreme_close_up` + `dutch_angle`).
   * Kullanıcı onaylarsa JSON üzerindeki `camera_style`, `camera_angle`, `lighting_mood` ve `location_time_caption` güncellemelerini uygula.

## Donanım & Render Politikası (MacBook Air M1 8 GB RAM / Blender 5.3)

1. **İşçi (Worker) Yönetimi:** Taslak (`--mode draft`) renderlarda en fazla **2 işçi** (`--workers 2`), yüksek çözünürlüklü final (`--mode final`) renderlarda 8 GB bellek taşmasını önlemek için **1 işçi** (`--workers 1`) kullan.
2. **Çözünürlük Stratejisi:**
   * Kontrol ve ön izleme çıktıları için **`960x402`** (`2.39:1`, `--mode draft`, `TAA=4`) kullan.
   * Finalde Blender'ı 8 GB RAM sınırında zorlamamak için **`1920x804`** (`--mode final`, `TAA=8`) temiz çıktı al; `3840x1608` (4K) gerekiyorsa render sonrası `--upscale-4k` (FFmpeg upscale) adımıyla yükselt. (Eğer kesin native 4K şartsa mutlaka 1 işçi ve düşük doku boyutuyla tek sahne test et.)
3. **Kalıcı Kare Önbelleği (Incremental Render):** Bölüm onaylanana kadar render alınan kareleri **silme**. macOS yeniden başlatmalarında kaybolmaması için `/tmp` yerine proje içindeki kalıcı **`cache/frames/<bolum>/`** klasörünü kullan. Revizyonlarda değişmeyen sahnelerin karelerini koru, yalnızca değişen sahneleri (`--shots`) yeniden render alıp birleştir.
4. **Parçalı Üretim:** Uzun bölümleri tek seferde değil, Act / Sahne bazlı parçalara bölerek (`--shots`) render et ve kurguda birleştir.
5. **Hafif Efekt Mimarisi:** Eklenecek 2D kemik (`Armature`) ve `Grease Pencil` efektlerini ağır fizik simülasyonları (`cloth`, `fluid`, `rigid body`) yerine hafif keyframe ve vektör katmanlarıyla kur. Yıldırım/flaş aydınlanmalarında EEVEE düşük sample'da kumlanma yapan yarı-saydam düzlemler yerine **`Grease Pencil` vektör çizgisi + `view_settings.exposure` anahtar karelemesi** kullan.
6. **İkili Diyalog Bakışı (`3/4 View`) & Dudak Canlılığı:** İkili diyaloglarda (`two_shot`) karakterler kameraya değil `3/4 View` katmanlarıyla birbirlerine bakar; dudaklar karakter bazlı RMS + `zcr` fonem analizli `GreasePencil` vektör geçişiyle çalışır.
