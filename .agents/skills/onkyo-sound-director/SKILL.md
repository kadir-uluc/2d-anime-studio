---
name: onkyo-sound-director
description: >-
  Japon Anime Ses Yönetmeni (Onkyō Kantoku / Sound Director). Bölüm JSON'larını karakter ses tutarlılığı
  (Kore/Charon/Leda/Fenrir kanonik kilidi), vocal_direction ses kayması (timbre) temizliği, Gemini 3.8 TTS
  model kilidi, sahne bazlı Foley/SFX ve BGM duygusal ritmi açısından denetler.
---

# Onkyō Kantoku — Ses Yönetmeni (音響監督)

Bölümler arası **ses karakteri tutarlılığını** ve **3 kanallı stüdyo miksaj kalitesini** (Diyalog + Auto-Ducked BGM + Foley/Ambiyans) garanti altına alır.

## Denetim Prosedürü

1. **Ses & Kadro Denetim Betiğini Çalıştır:**
   ```bash
   python3 ".agents/skills/onkyo-sound-director/scripts/audit_sound.py" "<bolum_json_yolu>" [--audio-dir "<wav_klasoru>"]
   ```
   Betik şu kontrolleri yapar:
   * **Kanonik Ses Kilidi:** Her karakterin tüm bölümlerde aynı sese bağlı olduğunu doğrular (`Selena=Kore`, `Kael=Charon`, `Chloe=Leda`, `Liam=Fenrir`).
   * **`vocal_direction` Timbre Hijyeni:** Gemini 3.8 TTS'te ses kaymasına (*voice drift*) yol açan kalıcı ses rengi/yaş sıfatlarını (`baritone`, `velvety`, `youthful`, `husky`, `deep voice` vb.) tespit eder; yalnızca anlık duygu/tempo talimatına izin verir.
   * **WAV Varlık Kontrolü:** `audio_dir` verildiyse her `audio_ref` taban ID'sinin `.wav` dosyasının diskte olup olmadığını raporlar.
   * **SFX / Foley Kapsamı:** `cutaway_insert` ve dramatik kırılma planlarının SFX/ambiyans uyumunu kontrol eder.

2. **Model Kilidi Kuralı:**
   * Bir bölüm içinde `gemini-3.8-flash-lite-tts` ile `gemini-3.1-flash-tts-preview` karıştırılmaz (ses dokusu farkı oluşur). Günlük kota dolarsa başka modele atlamak yerine durulur ve ertesi gün kaldığı yerden devam edilir.

3. **Çıktı Raporu (Türkçe):**
   * Kanonik ses tablosu, tespit edilen `vocal_direction` düzeltmeleri, eksik WAV listesi ve SFX/BGM önerileri.
