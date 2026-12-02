---
name: series-composition-director
description: >-
  Japon Anime Dizi Kurgu & Devamlılık Şefi (Series Composition / シリーズ構成). Tüm bölümler boyunca hikâye
  devamlılığını, cliffhanger -> sonraki bölüm açılış bağlantısını, karakter bilgi/kostüm tutarlılığını,
  Shorts kanca dağılımını ve YouTube izleyici tutma (pacing) ritmini denetler.
---

# Series Composition — Dizi Kurgu & Devamlılık Şefi (シリーズ構成)

Sezon boyunca tüm bölümlerde olay örgüsünün kopmamasını, her bölümün güçlü bir kancayla açılıp güçlü bir *cliffhanger* ile kapanmasını ve sonraki bölümün tam kaldığı yerden devralmasını sağlar.

## Denetim Prosedürü

1. **Dizi Devamlılık Analiz Betiğini Çalıştır:**
   ```bash
   python3 ".agents/skills/series-composition-director/scripts/audit_continuity.py" "projects/<series_slug>/scenes"
   ```
   Betik tüm bölüm JSON'larını sırayla tarar ve şunları çıkarır:
   * Her bölümün plan sayısı, tahmini süresi, açılış repliği/mekânı ve kapanış (*cliffhanger*) repliği/mekânı.
   * Bölüm sonu (`EP0N` kapanış mekânı/olayı) ile sonraki bölüm açılışı (`EP0N+1` açılış mekânı/repliği) arasındaki köprü uyumu.
   * `master_character_sheets` tutarlılığı (karakter tarifleri bölümler arasında değişmiş mi).
   * YouTube Shorts kanca kesitlerinin (`shorts_clip_id`) dağılımı.

2. **Hikâye & Ritim Değerlendirmesi (Türkçe):**
   * Yeni bir bölüm yazılmadan önce önceki bölümün son sahnesini, açık kalan sırları ve karakter motivasyonlarını özetle.
   * Projenin kendi **Pitch Bible** ve **Sezon Senaryosu** yapısına sadık kal; zaman atlaması, kılık/kimlik değişimi, imza objeler ve bölüm sonu kapanış köprülerinin tutarlılığını doğrula.
   * **Shorts Kanca Politikası (`<= 30 sn`, kullanılıyorsa):** Her Shorts en fazla **`30 sn` (`18–30 sn`)** olur; tam sahne vermek yerine bölüm içinden seçilmiş **merak uyandırıcı kesit montajı** (*Kanca → Çatışma → Cevapsız soru*) kurgulanır.
