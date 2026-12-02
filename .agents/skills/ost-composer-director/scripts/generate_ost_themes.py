#!/usr/bin/env python3
"""
Besteci (OST Composer) — Lyria 3.5 ile 4 Kanonik Enstrümantal Anime OST Teması Üreticisi.
Mevcut `.env` içindeki GEMINI_API_KEY ile çalışır; `audio/ost/` içinde zaten var olan dosyaları atlar.

Kullanım:
  python3 generate_ost_themes.py --dry-run
  python3 generate_ost_themes.py
  python3 generate_ost_themes.py --only ost_tension_betrayal
"""
import argparse
import base64
import json
import os
import subprocess
import sys
import urllib.error
import urllib.request

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..", ".."))
OST_DIR = os.path.join(ROOT, "audio", "ost")
FFMPEG = "/opt/local/bin/ffmpeg" if os.path.exists("/opt/local/bin/ffmpeg") else "ffmpeg"
URL = "https://generativelanguage.googleapis.com/v1beta/interactions"
MODEL = "lyria-3.5"

THEMES = {
    "ost_wedding_warm": (
        "Instrumental Japanese anime soundtrack, elegant warm romantic grand piano and lush chamber strings, "
        "luxury aristocratic wedding ballroom atmosphere, delicate harp arpeggios, emotional bittersweet elegance, "
        "no vocals, no percussion, seamless loopable cinematic score, 84 BPM."
    ),
    "ost_tension_betrayal": (
        "Instrumental Japanese anime dramatic thriller soundtrack, dark low cello ostinato, sharp staccato violin tension, "
        "sparse haunting minor-key piano chords, emotional betrayal and high-stakes boardroom confrontation, "
        "no vocals, cinematic orchestral suspense, 102 BPM."
    ),
    "ost_rainy_mystery": (
        "Instrumental Japanese anime nocturnal mystery soundtrack, minimalist cold glass-like piano melody, "
        "deep atmospheric warm synth pad and muted cello swells, rainy midnight skyscraper penthouse mood, "
        "enigmatic cool aristocratic tension, no vocals, 76 BPM."
    ),
    "ost_morning_hope": (
        "Instrumental Japanese anime rebirth soundtrack, crisp bright acoustic piano melody with gentle hopeful strings, "
        "golden morning sunlight streaming through curtains, quiet determination and strategic resolve, "
        "no vocals, clean modern anime drama OST, 92 BPM."
    ),
}


def load_api_key() -> str:
    for k in ("GEMINI_API_KEY", "GOOGLE_API_KEY"):
        v = os.environ.get(k, "").strip()
        if v and not v.startswith("PASTE_"):
            return v
    env_p = os.path.join(ROOT, ".env")
    if os.path.isfile(env_p):
        with open(env_p, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith("#") and "=" in line:
                    k, v = line.split("=", 1)
                    v = v.strip().strip("'").strip('"')
                    if k.strip() in ("GEMINI_API_KEY", "GOOGLE_API_KEY") and v and not v.startswith("PASTE_"):
                        return v
    sys.exit("[OST_ERROR] GEMINI_API_KEY bulunamadı (.env dosyasını kontrol edin).")


def generate_track(api_key: str, prompt: str, out_wav: str):
    payload = {
        "model": MODEL,
        "store": False,
        "input": prompt,
        "response_format": {"type": "audio", "mime_type": "audio/wav"},
    }
    req = urllib.request.Request(
        URL,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "x-goog-api-key": api_key,
            "Api-Revision": "2026-05-20",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=240) as resp:
            res = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        err = e.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"Lyria HTTP {e.code}: {err[:400]}") from e

    audio_b64, mime = None, ""
    for st in res.get("steps", []):
        if st.get("type") == "model_output":
            for c in st.get("content", []):
                if c.get("type") == "audio" and c.get("data"):
                    audio_b64 = c["data"]
                    mime = c.get("mime_type", "")
    if not audio_b64:
        raise RuntimeError(f"Lyria yanıtında ses bulunamadı: {str(res)[:300]}")

    raw_ext = ".mp3" if "mpeg" in mime or "mp3" in mime else ".wav"
    tmp_raw = out_wav + ".raw" + raw_ext
    with open(tmp_raw, "wb") as f:
        f.write(base64.b64decode(audio_b64))
    # Standardize to 44.1 kHz 16-bit stereo WAV for seamless FFmpeg crossfades
    subprocess.run(
        [FFMPEG, "-y", "-i", tmp_raw, "-ac", "2", "-ar", "44100", "-c:a", "pcm_s16le", out_wav],
        check=True, stderr=subprocess.DEVNULL,
    )
    os.remove(tmp_raw)


def main():
    ap = argparse.ArgumentParser(description="Lyria 3.5 Anime OST Generator")
    ap.add_argument("--dry-run", action="store_true", help="API çağırmadan mevcut/eksik OST durumunu göster")
    ap.add_argument("--only", help="Sadece tek bir temayı üret (ör. ost_tension_betrayal)")
    ap.add_argument("--project", help="Proje klasörü (OST'yi <project>/audio/ost içine yazar)")
    ap.add_argument("--out-dir", help="Özel OST çıktı klasörü (varsayılan: kök audio/ost)")
    args = ap.parse_args()

    out_dir = OST_DIR
    themes = dict(THEMES)
    if args.project:
        eng_dir = os.path.join(ROOT, "engine")
        if eng_dir not in sys.path:
            sys.path.insert(0, eng_dir)
        from studio_config import load_project_config  # noqa: E402
        cfg = load_project_config(args.project)
        out_dir = cfg["paths"]["ost"]
        if isinstance(cfg.get("ost_prompts"), dict):
            themes.update(cfg["ost_prompts"])
    if args.out_dir:
        out_dir = os.path.abspath(args.out_dir)

    os.makedirs(out_dir, exist_ok=True)
    targets = [args.only] if args.only else list(themes.keys())
    for t in targets:
        if t not in themes:
            sys.exit(f"[OST_ERROR] Bilinmeyen tema: {t}. Seçenekler: {', '.join(themes.keys())}")

    print(f"[OST_Composer] Klasör: {out_dir} | Model: {MODEL}")
    pending = []
    for name in targets:
        p = os.path.join(out_dir, f"{name}.wav")
        exists = os.path.isfile(p) and os.path.getsize(p) > 20000
        print(f"  {'✓' if exists else '→'} {name}.wav ({'hazır' if exists else 'üretilecek'})")
        if not exists:
            pending.append((name, p))

    if args.dry_run or not pending:
        print("[Bitti] Kuru çalıştırma." if args.dry_run else "[Bitti] Tüm OST temaları zaten hazır.")
        return

    api_key = load_api_key()
    for idx, (name, out_wav) in enumerate(pending, 1):
        print(f"[{idx}/{len(pending)}] '{name}' besteleniyor ({MODEL})...")
        generate_track(api_key, themes[name], out_wav)
        sz_mb = os.path.getsize(out_wav) / (1024 * 1024)
        print(f"  ✓ Kaydedildi: {out_wav} ({sz_mb:.2f} MB)")


if __name__ == "__main__":
    main()
