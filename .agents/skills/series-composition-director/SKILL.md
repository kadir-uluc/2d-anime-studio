---
name: series-composition-director
description: >-
  Japon Anime Dizi Kurgu & Devamlılık Şefi (Series Composition / シリーズ構成). Tüm bölümler boyunca hikâye
  devamlılığını, cliffhanger -> sonraki bölüm açılış bağlantısını, karakter bilgi/kostüm tutarlılığını,
  Shorts kanca dağılımını ve YouTube izleyici tutma (pacing) ritmini denetler.
---

# Series Composition — Dizi Kurgu & Devamlılık Şefi (シリーズ構成)

10 bölümlük dizi boyunca olay örgüsünün kopmamasını, her bölümün güçlü bir kancayla açılıp güçlü bir *cliffhanger* ile kapanmasını ve sonraki bölümün tam kaldığı yerden devralmasını sağlar.

## Denetim Prosedürü

1. **Dizi Devamlılık Analiz Betiğini Çalıştır:**
   ```bash
   python3 ".agents/skills/series-composition-director/scripts/audit_continuity.py" "projects/son_dugun_cani/scenes"
   ```
   Betik tüm bölüm JSON'larını sırayla tarar ve şunları çıkarır:
   * Her bölümün plan sayısı, tahmini süresi, açılış repliği/mekânı ve kapanış (*cliffhanger*) repliği/mekânı.
   * Bölüm sonu (`EP0N` kapanış mekânı/olayı) ile sonraki bölüm açılışı (`EP0N+1` açılış mekânı/repliği) arasındaki köprü uyumu.
   * `master_character_sheets` tutarlılığı (karakter tarifleri bölümler arasında değişmiş mi).
   * YouTube Shorts kanca kesitlerinin (`shorts_clip_id`) dağılımı.

2. **Hikâye & Ritim Değerlendirmesi (Türkçe):**
   * Yeni bir bölüm yazılmadan önce önceki bölümün son sahnesini, açık kalan sırları ve karakter motivasyonlarını özetle.
   * **4 Parçalı Web Melodram İskeleti:** Her bölümde 1) **Soğuk Açılış (`Cold Open` — ilk 15–30 sn kriz/şok kancası, ardından kısa açılış kartı)**, 2) **Gelişme & Çatışma** (en fazla 2–3 tekrar kullanılabilir kapalı mekan, en fazla 3–4 konuşan karakter), 3) **Yüzleşme / Doruk Noktası** (dramatik ironi + sır ifşası), 4) **Mikro-Cliffhanger** (tam sır söylenecekken veya şok anında kesme).
   * **Tek Odak (`A + Kısa B`) & Sır-İfşa Döngüsü:** Ana çiftin krizini (`A`) ve entrikayı körükleyen kısa yan çatışmayı (`B`) yürüt; her 2–3 bölümde küçük bir sırrı açığa çıkarıp hemen daha büyük bir gizem yarat.
   * **Shorts Kanca Politikası (`<= 30 sn`):** Her Shorts en fazla **`30 sn` (`18–30 sn`)** olur; tam sahne vermek yerine bölüm içinden seçilmiş **merak uyandırıcı kesit montajı** (*Kanca → Çatışma → Cevapsız soru*) kurgulanır.
