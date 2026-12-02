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
