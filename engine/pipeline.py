"""
Universal 2D Anime Production Pipeline (`engine/pipeline.py`, v7.2)
Project-agnostic master audio + OST + Blender parallel render + 16:9 Master + smart 9:16 Shorts exporter.

CLI Usage:
  python3 engine/pipeline.py projects/<slug>/scenes/EP01.json
  python3 engine/pipeline.py projects/<slug>/scenes/EP01.json --workers 6
"""
import argparse
import concurrent.futures
import hashlib
import json
import math
import os
import random
import re
import shutil
import struct
import subprocess
import sys
import wave

from PIL import Image, ImageDraw, ImageFont

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)

from studio_config import (  # noqa: E402
    DEFAULT_BLENDER,
    DEFAULT_FFMPEG,
    discover_character_specs,
    load_project_config,
    resolve_audio_mastering_spec,
    resolve_canvas_spec,
    resolve_ost_path,
    resolve_project_dir,
)

BLENDER_SCRIPT = os.path.join(SCRIPT_DIR, "render_blender.py")
FFMPEG = DEFAULT_FFMPEG
BLENDER = DEFAULT_BLENDER


def read_wav_mono(path: str) -> tuple:
    with wave.open(path, "rb") as wf:
        sr = wf.getframerate()
        n = wf.getnframes()
        raw = wf.readframes(n)
    smp = struct.unpack(f"<{n * wf.getnchannels()}h", raw)
    if wf.getnchannels() > 1:
        smp = smp[:: wf.getnchannels()]
    return sr, list(smp)


def write_wav_mono(path: str, sr: int, samples: list):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with wave.open(path, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(struct.pack(f"<{len(samples)}h", *[max(-32767, min(32767, int(x))) for x in samples]))


def build_tbc_en_card(out_png: str, text: str = "TO BE CONTINUED..."):
    W, H = 1920, 1080
    im = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.rectangle([W - 410, H - 96, W - 46, H - 38], fill=(8, 10, 18, 175), outline=(210, 178, 118, 220), width=2)
    font = None
    for fp in ["/System/Library/Fonts/Supplemental/Georgia Bold.ttf", "/System/Library/Fonts/Supplemental/Arial Bold.ttf"]:
        if os.path.exists(fp):
            font = ImageFont.truetype(fp, 25)
            break
    if font is None:
        font = ImageFont.load_default()
    d.text((W - 352, H - 76), text, font=font, fill=(12, 14, 22, 235))
    d.text((W - 355, H - 79), text, font=font, fill=(242, 246, 255, 255))
    im.save(out_png)


def ensure_common_sprites(cfg: dict):
    """Ensures shared TBC overlay sprite exists for ending cliffhanger cards."""
    cspr = cfg["paths"]["common_sprites"]
    os.makedirs(cspr, exist_ok=True)
    tbc_png = os.path.join(cspr, "to_be_continued_en_fg.png")
    if not os.path.isfile(tbc_png):
        build_tbc_en_card(tbc_png)


def find_pause_frac(smp: list, sr: int, fmin: float, fmax: float) -> float:
    win = int(0.16 * sr)
    step = int(0.02 * sr)
    i_start = int(fmin * len(smp))
    i_end = max(i_start + step, int(fmax * len(smp)) - win)
    best_pos, best_e = int(0.5 * (fmin + fmax) * len(smp)), 1e18
    for pos in range(i_start, i_end, step):
        e = sum(abs(x) for x in smp[pos : pos + win]) / win
        if e < best_e:
            best_e = e
            best_pos = pos + win // 2
    return round(best_pos / max(1, len(smp)), 3)


def fmt_srt_time(sec: float) -> str:
    sec = max(0.0, sec)
    h = int(sec // 3600)
    m = int((sec % 3600) // 60)
    s = sec % 60
    return f"{h:02d}:{m:02d}:{s:06.3f}".replace(".", ",")


def base_lid(aref: str) -> str:
    return re.sub(r"_[A-Z]$", "", aref)


FLOATING_CUTOUT_BLACKLIST = set()


def run_enshutsu_and_sakkan_coc_gates(raw_shots: list, cfg: dict, char_specs: dict = None) -> dict:
    v3_dir = cfg["paths"]["v3_rig"]
    char_specs = char_specs or {}
    blacklist = FLOATING_CUTOUT_BLACKLIST | set(cfg.get("blacklisted_fg_tags", []))
    coc_fixes = 0
    dlg_cuts = 0
    multi_or_ots = 0
    prev_env = None

    for idx, sh in enumerate(raw_shots):
        fg = sh.get("characters_in_frame", {}).get("foreground", "none")
        if fg in blacklist:
            sh["characters_in_frame"]["foreground"] = "none"
            coc_fixes += 1

        sub = sh.get("dialogue", {}).get("subtitle_en", "")
        assert "_director_note" not in sub and "<" not in sub, f"[Enshutsu_Gate] Subtitle leak in {sh['shot_id']}: {sub}"

        is_vo = bool(sh.get("dialogue", {}).get("is_vo", False))
        is_listener = (sh.get("visual_focus") == "listener_reaction")
        tts_t = sh.get("dialogue", {}).get("tts_text", "")
        for cs in sh.get("character_states", []):
            cid = cs["character"]
            t_path = char_specs.get(cid, {}).get("torso_path") or os.path.join(v3_dir, f"{cid}_torso.png")
            assert os.path.exists(t_path), f"[Sakkan_COC] Missing torso for {cid} ({t_path})"
            if (is_vo or is_listener) and cs.get("lip_sync"):
                cs["lip_sync"] = False
                coc_fixes += 1
            if "micro_gesture" not in cs:
                app_info = cs.get("appearance") or cfg.get("characters", {}).get(cid.split("@")[0], {}).get("appearance", {})
                stage_low = (sh.get("staging_and_interaction", "") + " " + sh.get("_director_note", "")).lower()
                scene_averts = any(k in stage_low for k in ("looks away", "avoids eye", "evasive", "avert gaze", "staring at his boots"))
                if "<sigh>" in tts_t or "<whispers>" in tts_t:
                    cs["micro_gesture"] = "subtle_sigh"
                elif cs.get("lip_sync") and (app_info.get("avert_gaze") or scene_averts) and not app_info.get("unblinking"):
                    cs["micro_gesture"] = "avert_gaze_pre_speech"

        cstyle = sh.get("camera_style", "")
        loc = sh.get("location_preset", "")
        if cstyle in ("two_shot", "medium_shot", "over_the_shoulder", "intense_push", "close_up", "extreme_close_up"):
            dlg_cuts += 1
            if cstyle in ("two_shot", "medium_shot", "over_the_shoulder"):
                multi_or_ots += 1
        if loc.startswith("ENV_"):
            if prev_env is not None and loc != prev_env and cstyle != "establishing_wide":
                print(f"[Enshutsu_Warning] Scene jump {prev_env} -> {loc} at {sh['shot_id']} without establishing_wide!")
            prev_env = loc

    ots_ratio = 100.0 * multi_or_ots / max(1, dlg_cuts)
    report = {
        "dialogue_cuts": dlg_cuts,
        "multi_or_ots_pct": round(ots_ratio, 1),
        "coc_auto_corrections": coc_fixes,
    }
    print(f"[Enshutsu + Sakkan COC] ✓ Verified {len(raw_shots)} cuts | Two-Shot+OTS={ots_ratio:.1f}% | Auto-COC fixes={coc_fixes}")
    return report


def build_caption_overlay_png(caption_text: str, out_png: str, width: int = 1920, height: int = 1080):
    W, H = int(width), int(height)
    sc = max(1.0, W / 1920.0)
    im = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    try:
        f_top = ImageFont.truetype("/System/Library/Fonts/Supplemental/Arial Bold.ttf", int(round(19 * sc)))
        f_bot = ImageFont.truetype("/System/Library/Fonts/Supplemental/Georgia Bold.ttf", int(round(25 * sc)))
    except Exception:
        f_top = f_bot = ImageFont.load_default()

    if " — " in caption_text:
        loc_part, time_part = caption_text.split(" — ", 1)
    else:
        time_part, loc_part = "LOCATION TRANSITION", caption_text

    w1 = d.textbbox((0, 0), time_part, font=f_top)[2]
    w2 = d.textbbox((0, 0), loc_part, font=f_bot)[2]
    tw = max(w1, w2)
    pad_x = int(round(34 * sc))
    bx0, bx1 = (W - tw) // 2 - pad_x, (W + tw) // 2 + pad_x
    by0 = int(H * 0.78)
    by1 = by0 + int(round(100 * sc))
    d.rounded_rectangle([bx0, by0, bx1, by1], radius=int(round(10 * sc)), fill=(10, 14, 24, 218), outline=(212, 182, 118, 240), width=max(2, int(round(2 * sc))))
    d.text((W // 2, by0 + int(round(28 * sc))), time_part, fill=(175, 222, 255, 255), font=f_top, anchor="mm")
    d.line([(bx0 + int(round(28 * sc)), by0 + int(round(48 * sc))), (bx1 - int(round(28 * sc)), by0 + int(round(48 * sc)))], fill=(212, 182, 118, 145), width=max(1, int(round(sc))))
    d.text((W // 2, by0 + int(round(73 * sc))), loc_part, fill=(250, 246, 236, 255), font=f_bot, anchor="mm")
    im.save(out_png)


def apply_vo_ethereal_air(samples: list, sr: int) -> list:
    d1, d2 = int(0.055 * sr), int(0.115 * sr)
    n = len(samples)
    out = [0] * n
    for i in range(n):
        v = samples[i]
        if i >= d1:
            v += 0.16 * samples[i - d1]
        if i >= d2:
            v += 0.08 * samples[i - d2]
        out[i] = max(-32000, min(32000, int(v)))
    return out


def synth_dramatic_sfx(sr: int, total_samples: int, events: list) -> list:
    buf = [0.0] * total_samples
    random.seed(99)

    def add_at(sec, vals):
        i0 = max(0, int(sec * sr))
        for k, v in enumerate(vals):
            if i0 + k < total_samples:
                buf[i0 + k] += v

    for kind, t0 in events:
        if kind == "clink":
            n = int(0.9 * sr)
            add_at(t0, [9500 * math.exp(-5.0 * i / sr) * (0.6 * math.sin(math.tau * 2793 * i / sr) + 0.4 * math.sin(math.tau * 4186 * i / sr)) for i in range(n)])
        elif kind == "glass_shatter":
            n = int(0.95 * sr)
            add_at(t0, [(random.uniform(-1, 1) * 14500 * math.exp(-4.2 * i / sr)) + sum(4200 * math.sin(math.tau * f0 * i / sr) * math.exp(-6.5 * i / sr) for f0 in (2450, 3680, 5120)) for i in range(n)])
        elif kind == "body_thud":
            n = int(0.45 * sr)
            add_at(t0 + 0.25, [15500 * math.sin(math.tau * (78 - 40 * (i / n)) * i / sr) * math.exp(-8.5 * i / sr) for i in range(n)])
        elif kind == "rewind_clock":
            for k in range(8):
                n = int(0.09 * sr)
                add_at(t0 + k * 0.22, [8500 * math.sin(math.tau * (1200 + k * 180) * i / sr) * math.exp(-22.0 * i / sr) for i in range(n)])
            n2 = int(1.3 * sr)
            add_at(t0 + 1.5, [11000 * math.exp(-2.2 * i / sr) * math.sin(math.tau * (880 + 900 * (i / n2)) * i / sr) for i in range(n2)])
        elif kind == "camera_flash":
            for off in [0.05, 0.45]:
                n = int(0.14 * sr)
                add_at(t0 + off, [(random.uniform(-1, 1) * 5200 * math.exp(-28.0 * i / sr)) + 3200 * math.sin(math.tau * 3400 * i / sr) * math.exp(-16.0 * i / sr) for i in range(n)])
        elif kind == "dossier_slide":
            n = int(0.45 * sr)
            add_at(t0, [random.uniform(-1, 1) * 5500 * math.sin(math.pi * (i / n)) * math.exp(-2.5 * (i / n)) for i in range(n)])
        elif kind == "pen_sign":
            for off, dur_s in [(0.0, 0.22), (0.28, 0.30), (0.65, 0.18)]:
                n = int(dur_s * sr)
                add_at(t0 + off, [random.uniform(-1, 1) * 4200 * (0.5 + 0.5 * math.sin(math.tau * 32 * i / sr)) for i in range(n)])
        elif kind in ("bell_chime", "seal_chime"):
            n = int(1.5 * sr)
            add_at(t0, [10200 * math.exp(-2.4 * i / sr) * (0.5 * math.sin(math.tau * 1568 * i / sr) + 0.35 * math.sin(math.tau * 2349 * i / sr) + 0.15 * math.sin(math.tau * 3136 * i / sr)) for i in range(n)])
        elif kind == "heartbeat":
            for off in [0.0, 0.26, 0.90, 1.16]:
                n = int(0.22 * sr)
                add_at(t0 + off, [13200 * math.sin(math.tau * 52 * i / sr) * math.exp(-14.0 * i / sr) for i in range(n)])
        elif kind == "thunder":
            n = int(1.8 * sr)
            vals, lp = [], 0.0
            for i in range(n):
                raw = random.uniform(-1, 1) * math.exp(-2.0 * (i / sr)) * 22000
                lp = 0.94 * lp + 0.06 * raw
                vals.append(lp)
            add_at(t0, vals)
        elif kind == "elevator_chime":
            n1 = int(0.85 * sr)
            add_at(t0 + 0.10, [7800 * math.exp(-3.4 * i / sr) * math.sin(math.tau * 1318.5 * i / sr) for i in range(n1)])
            add_at(t0 + 0.52, [7800 * math.exp(-3.0 * i / sr) * math.sin(math.tau * 1108.7 * i / sr) for i in range(n1)])
            for step_k in range(3):
                ns = int(0.09 * sr)
                add_at(t0 + 1.15 + step_k * 0.42, [4200 * math.exp(-26.0 * i / sr) * (random.uniform(-1, 1) * 0.6 + 0.4 * math.sin(math.tau * 210 * i / sr)) for i in range(ns)])
        elif kind == "footsteps_marble":
            for step_k in range(4):
                ns = int(0.10 * sr)
                add_at(t0 + 0.15 + step_k * 0.44, [5200 * math.exp(-24.0 * i / sr) * (random.uniform(-1, 1) * 0.65 + 0.35 * math.sin(math.tau * 240 * i / sr)) for i in range(ns)])
        elif kind == "car_arrival":
            n = int(1.9 * sr)
            vals, lp = [], 0.0
            for i in range(n):
                env = math.sin(math.pi * (i / n))
                raw = random.uniform(-1, 1) * 9500 * env
                lp = 0.92 * lp + 0.08 * raw
                vals.append(lp)
            add_at(t0, vals)
        elif kind == "city_wind":
            n = int(2.2 * sr)
            vals, lp = [], 0.0
            for i in range(n):
                env = math.sin(math.pi * (i / n))
                raw = random.uniform(-1, 1) * 7200 * env
                lp = 0.95 * lp + 0.05 * raw
                vals.append(lp + 2200 * env * math.sin(math.tau * 440 * i / sr) * 0.15)
            add_at(t0, vals)
        elif kind == "insert_focus_whoosh":
            n = int(0.24 * sr)
            vals, lp = [], 0.0
            for i in range(n):
                u = i / n
                env = math.sin(math.pi * u) * math.exp(-2.2 * u)
                raw = random.uniform(-1, 1) * 4600 * env
                lp = 0.84 * lp + 0.16 * raw
                tone = 2100 * env * math.sin(math.tau * (520 + 680 * u) * i / sr)
                vals.append(lp + tone)
            add_at(t0, vals)
        elif kind == "anime_shock_sting":
            n = int(0.75 * sr)
            vals = []
            for i in range(n):
                t = i / sr
                env = math.exp(-5.8 * t) * min(1.0, t / 0.015)
                v = 11500 * env * (0.48 * math.sin(math.tau * 78 * t) + 0.32 * math.sin(math.tau * 155 * t) + 0.20 * math.sin(math.tau * 980 * t))
                vals.append(v)
            add_at(t0, vals)
        elif kind == "tinnitus_8khz":
            n = int(2.6 * sr)
            add_at(t0, [2600 * math.sin(math.pi * (i / n)) * math.sin(math.tau * 8000 * i / sr) for i in range(n)])
        elif kind == "gear_tick":
            for k in range(3):
                n = int(0.06 * sr)
                add_at(t0 + k * 0.24, [7200 * math.exp(-42.0 * i / sr) * (0.6 * math.sin(math.tau * 3400 * i / sr) + 0.4 * math.sin(math.tau * 5100 * i / sr)) for i in range(n)])
        elif kind in ("gunshot", "match_strike", "door_slam", "gavel_slam"):
            n = int((0.55 if kind in ("gunshot", "door_slam") else 0.28) * sr)
            decay = 9.0 if kind == "gunshot" else 14.0
            peak = 22000 if kind == "gunshot" else 16000
            add_at(t0, [(random.uniform(-1, 1) * peak * math.exp(-decay * i / sr)) + 9000 * math.sin(math.tau * 95 * i / sr) * math.exp(-12.0 * i / sr) for i in range(n)])
        elif kind == "handcuff_clack":
            for off in (0.0, 0.14):
                n = int(0.08 * sr)
                add_at(t0 + off, [10500 * math.exp(-36.0 * i / sr) * (0.5 * math.sin(math.tau * 3900 * i / sr) + 0.5 * random.uniform(-1, 1)) for i in range(n)])
        elif kind == "heartbeat_vacuum":
            for k in range(4):
                for off in (0.0, 0.28):
                    n = int(0.24 * sr)
                    add_at(t0 + k * 0.92 + off, [15500 * math.sin(math.tau * 60 * i / sr) * math.exp(-13.0 * i / sr) for i in range(n)])
    return [max(-32000, min(32000, int(x))) for x in buf]


def build_foley_and_ambience_stem(sr: int, total_samples: int, shots_meta: list, sfx_events: list) -> list:
    rng = random.Random(707)
    amb = [0.0] * total_samples
    lp_rain, lp_room = 0.0, 0.0
    vacuum_spans = []

    amb_presets = {
        "rain_soft": (320.0, 0.11, True),
        "rain_heavy": (640.0, 0.22, True),
        "rain_muffled_interior": (75.0, 0.03, True),
        "rain_mud": (480.0, 0.16, True),
        "wind_night": (260.0, 0.06, False),
        "boiler_rumble": (340.0, 0.04, False),
        "cavern_drip": (110.0, 0.03, False),
        "room_dry": (0.0, 0.0, False),
        "room_quiet": (125.0, 0.04, False),
    }

    for idx, sm in enumerate(shots_meta):
        i0 = max(0, int(sm["start_s"] * sr))
        i1 = min(total_samples, int(sm["end_s"] * sr))
        if sm.get("audio_vacuum"):
            vacuum_spans.append((i0, i1))
            sfx_events.append(("heartbeat_vacuum", sm["start_s"] + 0.04))
            continue

        mood = sm.get("mood", "luxury_night")
        loc = sm.get("loc", "")
        prof = sm.get("ambience_profile")
        if not prof:
            if (mood == "rainy_blue") or any(k in loc for k in ("RAIN", "STORM", "HARBOR", "DOCK", "BRIDGE", "CEMETERY")):
                prof = "rain_soft"
            elif (mood in ("luxury_night", "dramatic_rim")) and any(k in loc for k in ("EXT_", "ROOF", "OVERLOOK", "ALLEY", "TERRACE")):
                prof = "wind_night"
            else:
                prof = "room_quiet"
        amp, coef, is_rain_mode = amb_presets.get(prof, (125.0, 0.04, False))

        if amp > 0.0:
            fade_len = min(int(0.08 * sr), max(1, (i1 - i0) // 4))
            for i in range(i0, i1):
                env = 1.0
                if i - i0 < fade_len:
                    env = (i - i0) / fade_len
                elif i1 - i < fade_len:
                    env = (i1 - i) / fade_len
                raw = rng.uniform(-1.0, 1.0) * amp * env
                if is_rain_mode:
                    lp_rain = (1.0 - coef) * lp_rain + coef * raw
                    amb[i] += lp_rain
                else:
                    lp_room = (1.0 - coef) * lp_room + coef * raw
                    amb[i] += lp_room

        sfx_tag = sm.get("sfx") or ""
        if idx > 0 and sm.get("cstyle") == "establishing_wide" and sfx_tag in ("", "none"):
            sfx_events.append(("city_wind" if is_rain_mode or prof == "wind_night" else "footsteps_marble", sm["start_s"] + 0.05))
        if (not loc.startswith("ENV_")) and (not loc.startswith("TITLE_")) and sfx_tag in ("", "none"):
            sfx_events.append(("insert_focus_whoosh", sm["start_s"] + 0.02))
        if sm.get("has_shock_sfx") and sfx_tag in ("", "none"):
            sfx_events.append(("anime_shock_sting", sm["start_s"] + 0.02))

    # Instant 1-frame (0 dB) hard drop of ambient foley during Audio Vacuum windows
    for v0, v1 in vacuum_spans:
        for i in range(max(0, v0), min(total_samples, v1)):
            amb[i] = 0.0

    sfx_buf = synth_dramatic_sfx(sr, total_samples, sfx_events)
    return [max(-32000, min(32000, int(amb[i] + sfx_buf[i]))) for i in range(total_samples)]


def compute_smart_shorts_crop_x(shot: dict, char_specs: dict) -> int:
    cstyle = shot.get("camera_style", "medium_shot")
    loc = shot.get("location_preset", "")
    chars = shot.get("characters_in_frame", {})
    mid = chars.get("midground", [])
    fg = chars.get("foreground", "none")

    if not loc.startswith("ENV_") or len(mid) != 1:
        return 656

    c0 = mid[0]
    default_sign = float(char_specs.get(c0, {}).get("default_sign", -1.0))

    if cstyle in ("intense_push", "close_up", "extreme_close_up"):
        return 748 if default_sign > 0 else 564

    if cstyle == "over_the_shoulder":
        if default_sign > 0 and fg != f"ots_{c0}_left":
            return 510
        return 802

    return 748 if default_sign > 0 else 564


def auto_detect_shorts_hooks(shots: list, total_dur: float, count: int = 3) -> list:
    """Finds up to `count` natural `<=29.5s` Shorts slices around dramatic beats if none supplied."""
    anchors = [sh for sh in shots if any(k in sh.get("shot_id", "") for k in ("_01", "_03", "_05", "_10")) or sh.get("impact_frame")]
    picks = []
    used_windows = []
    for sh in anchors:
        t0 = max(0.0, sh["start_s"])
        t1 = min(total_dur, t0 + 29.5)
        if t1 - t0 < 15.0:
            t0 = max(0.0, t1 - 28.0)
        if any(not (t1 <= u0 or t0 >= u1) for u0, u1 in used_windows):
            continue
        used_windows.append((t0, t1))
        picks.append((f"Short_{len(picks)+1}_{sh['shot_id']}", round(t0, 2), round(t1, 2)))
        if len(picks) >= count:
            break
    if not picks:
        picks.append(("Short_1_Opening", 0.0, round(min(29.5, total_dur), 2)))
    return picks


def build_adaptive_ost_bed(sr: int, total_samples: int, shots_meta: list, cfg: dict, fallback_bgm_wav: str, out_ost_wav: str) -> str:
    custom_map = cfg.get("ost_mood_map", {})
    mood_to_ost = {
        "morning_sun": "ost_romance_yearning",
        "soft_interior": "ost_romance_yearning",
        "golden_bokeh": "ost_romance_yearning",
        "luxury_night": "ost_mystery_secrets",
        "cold_glamour": "ost_mystery_secrets",
        "dramatic_rim": "ost_tension_betrayal",
        "warm_tension": "ost_tension_betrayal",
        "rainy_blue": "ost_climax_revelation",
    }
    mood_to_ost.update(custom_map)

    candidate_themes = set(mood_to_ost.values()) | set(cfg.get("ost_prompts", {}).keys())
    for sm in shots_meta:
        if sm.get("ost_cue"):
            candidate_themes.add(sm["ost_cue"])

    loaded_themes = {}
    for theme_name in candidate_themes:
        p = resolve_ost_path(theme_name, cfg)
        if p:
            tsr, tsmp = read_wav_mono(p)
            if tsr == sr and tsmp:
                loaded_themes[theme_name] = tsmp
                print(f"  [Multi-OST] Loaded `{theme_name}` ({len(tsmp)/sr:.1f}s) from {p}")

    if not loaded_themes:
        if fallback_bgm_wav and os.path.exists(fallback_bgm_wav):
            print("  [Multi-OST] No modular OST stems found -> falling back to single BGM stem.")
            return fallback_bgm_wav
        write_wav_mono(out_ost_wav, sr, [0] * total_samples)
        print("  [Multi-OST] No OST/BGM files found -> generated silent BGM bed.")
        return out_ost_wav

    default_theme = next(iter(loaded_themes.keys()))
    theme_per_sample = [default_theme] * total_samples
    vacuum_spans = []
    for sm in shots_meta:
        cue_name = sm.get("ost_cue")
        t_name = cue_name if (cue_name and cue_name in loaded_themes) else mood_to_ost.get(sm["mood"], default_theme)
        if t_name not in loaded_themes:
            t_name = default_theme
        i0 = max(0, min(total_samples, int(sm["start_s"] * sr)))
        i1 = max(0, min(total_samples, int(sm["end_s"] * sr)))
        if sm.get("audio_vacuum"):
            vacuum_spans.append((i0, i1))
        for idx in range(i0, i1):
            theme_per_sample[idx] = t_name

    xfade = int(1.6 * sr)
    bed = [0.0] * total_samples
    cur_start = 0
    while cur_start < total_samples:
        t_name = theme_per_sample[cur_start]
        cur_end = cur_start + 1
        while cur_end < total_samples and theme_per_sample[cur_end] == t_name:
            cur_end += 1
        src = loaded_themes[t_name]
        n_src = len(src)
        a = max(0, cur_start - (xfade if cur_start > 0 else 0))
        b = min(total_samples, cur_end + (xfade if cur_end < total_samples else 0))
        for i in range(a, b):
            w = 1.0
            if cur_start > 0 and i < cur_start + xfade:
                w = min(w, (i - a) / max(1, (cur_start + xfade) - a))
            if cur_end < total_samples and i > cur_end - xfade:
                w = min(w, (b - i) / max(1, b - (cur_end - xfade)))
            bed[i] += src[i % n_src] * max(0.0, min(1.0, w))
        cur_start = cur_end

    # Instant 1-frame Audio Vacuum score mute
    for v0, v1 in vacuum_spans:
        for i in range(max(0, v0), min(total_samples, v1)):
            bed[i] = 0.0

    write_wav_mono(out_ost_wav, sr, [int(max(-32000, min(32000, x))) for x in bed])
    print(f"[Multi-OST Composer] ✓ Seamless dynamic OST bed compiled -> {out_ost_wav}")
    return out_ost_wav


def _worker_render(args):
    batch_json, master_wav, frames_root, proj_dir, log_path = args
    cmd = [
        BLENDER, "-b", "--factory-startup", "-P", BLENDER_SCRIPT, "--",
        batch_json, master_wav, frames_root, "--project", proj_dir,
    ]
    with open(log_path, "w") as lf:
        subprocess.run(cmd, stdout=lf, stderr=subprocess.STDOUT, check=True)
    return os.path.basename(batch_json)


def _shot_cache_hash(sh: dict, canvas: dict, taa_samples: int, line_spans: list) -> str:
    """Deterministic hash for incremental frame caching per shot."""
    lid = base_lid(sh.get("audio_ref", ""))
    relevant_spans = [sp for sp in line_spans if isinstance(sp, dict) and sp.get("line_id") == lid]
    payload = json.dumps(
        {"shot": sh, "w": canvas["width"], "h": canvas["height"], "taa": taa_samples, "spans": relevant_spans},
        sort_keys=True, ensure_ascii=False,
    ).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()[:16]


def produce_episode(
    ep_json_path: str,
    audio_dir: str = None,
    bgm_wav: str = None,
    out_master: str = None,
    shorts_dir: str = None,
    project_dir: str = None,
    work_tag: str = None,
    workers: int = 1,
    skip_render: bool = False,
    skip_shorts: bool = False,
    mode: str = "final",
    only_shots: list = None,
    force_render: bool = False,
    upscale_4k: bool = False,
):
    proj_dir = resolve_project_dir(episode_json=ep_json_path, project_dir=project_dir)
    cfg = load_project_config(proj_dir)
    char_specs = discover_character_specs(cfg)
    fps = int(cfg.get("fps", 24))
    ensure_common_sprites(cfg)

    with open(ep_json_path, encoding="utf-8") as f:
        ep = json.load(f)
    raw_shots = ep["shots"]
    ep_stem = os.path.splitext(os.path.basename(ep_json_path))[0].lower()
    canvas = resolve_canvas_spec(cfg, ep)

    # MacBook Air M1 (8 GB RAM) + Blender 5.3 Hardware Policy
    mode = (mode or "final").lower()
    if mode == "draft":
        canvas["width"] = max(2, (canvas["width"] // 2) // 2 * 2)
        canvas["height"] = max(2, (canvas["height"] // 2) // 2 * 2)
        workers = min(max(1, workers), 2)
        taa_samples = 4
    else:
        # Final / high-res: strict 1 worker to prevent 8 GB unified memory OOM
        workers = 1
        taa_samples = 8

    if audio_dir is None:
        audio_dir = os.path.join(cfg["paths"]["audio"], ep_stem)
    if bgm_wav is None:
        default_bgm = cfg.get("default_bgm", "default_bgm")
        bgm_wav = (
            resolve_ost_path(default_bgm, cfg)
            or resolve_ost_path("main_theme", cfg)
            or os.path.join(cfg["paths"]["audio"], f"{default_bgm}.wav")
        )
    if out_master is None:
        suffix = "DRAFT" if mode == "draft" else "MASTER"
        out_master = os.path.join(
            cfg["paths"]["output"],
            f"{os.path.splitext(os.path.basename(ep_json_path))[0]}_{suffix}_{canvas['width']}x{canvas['height']}.mp4",
        )
    if shorts_dir is None:
        shorts_dir = os.path.join(cfg["paths"]["output"], "shorts")

    do_shorts = (not skip_shorts) and (canvas["export_shorts"] or bool(ep.get("shorts_hooks")) or any(sh.get("shorts_hook_clip") for sh in raw_shots))

    os.makedirs(cfg["paths"]["output"], exist_ok=True)
    if do_shorts:
        os.makedirs(shorts_dir, exist_ok=True)
    # Persistent project cache (survives macOS reboots, never wiped until final approval)
    cache_root = os.path.join(proj_dir, "cache")
    work_dir = os.path.join(cache_root, "work", ep_stem)
    frames_root = os.path.join(cache_root, "frames", ep_stem)
    os.makedirs(work_dir, exist_ok=True)
    os.makedirs(frames_root, exist_ok=True)

    run_enshutsu_and_sakkan_coc_gates(raw_shots, cfg, char_specs=char_specs)

    wav_cache = {}
    sr = 44100
    for sh in raw_shots:
        aref = sh.get("audio_ref", "")
        if (not aref) or aref.startswith(("SILENT", "MA_", "TRANSITION", "TITLE")):
            continue
        lid = base_lid(aref)
        if lid not in wav_cache:
            wp = os.path.join(audio_dir, f"{lid}.wav")
            assert os.path.exists(wp), f"Missing line WAV: {wp}"
            lsr, smp = read_wav_mono(wp)
            sr = lsr
            wav_cache[lid] = apply_vo_ethereal_air(smp, sr) if sh.get("dialogue", {}).get("is_vo") else smp

    pause_cache = {}
    for lid, smp in wav_cache.items():
        pause_cache[lid] = find_pause_frac(smp, sr, 0.34, 0.68)

    shots = []
    cur_t = 0.0
    placed_lines = set()
    speech_buf = []
    line_spans = []
    sfx_events = []
    srt_entries = []
    shots_meta = []

    def append_silence(sec):
        nonlocal cur_t
        speech_buf.extend([0] * max(0, int(round(sec * sr))))
        cur_t += sec

    prev_sid_pfx = None
    prev_spk = None
    for idx, rsh in enumerate(raw_shots):
        sh = json.loads(json.dumps(rsh))
        aref = sh.get("audio_ref", "")
        lid = base_lid(aref) if aref else ""
        sid = sh["shot_id"]
        sid_pfx = sid.split("_")[0]
        cur_spk = sh.get("dialogue", {}).get("speaker", "").replace(" (V.O.)", "").strip().lower()

        t_start = round(cur_t, 3)

        sh["_fade_in_f"] = 0
        sh["_fade_out_f"] = 0
        if idx == 0:
            sh["_fade_in_f"] = 10
        elif prev_sid_pfx is not None and sid_pfx != prev_sid_pfx:
            sh["_fade_in_f"] = 7
        if idx == len(raw_shots) - 1:
            sh["_fade_out_f"] = 12
        elif idx + 1 < len(raw_shots) and raw_shots[idx + 1]["shot_id"].split("_")[0] != sid_pfx:
            sh["_fade_out_f"] = 6
        prev_sid_pfx = sid_pfx

        if sh.get("sfx"):
            sfx_events.append((sh["sfx"], t_start))

        if (not aref) or aref.startswith(("SILENT", "MA_", "TRANSITION", "TITLE")):
            dur_s = float(sh.get("duration_sec", 2.0))
            append_silence(dur_s)
            sh["duration_sec"] = dur_s
            sh["_pause_frac"] = 0.50
        elif aref.endswith("_A") or aref.endswith("_B"):
            smp = wav_cache[lid]
            pf = pause_cache[lid]
            sh["_pause_frac"] = pf
            split_idx = int(pf * len(smp))
            if aref.endswith("_A"):
                chunk = smp[:split_idx]
                dur_s = max(round(len(chunk) / sr, 3), 1.0)
                speech_buf.extend(chunk)
                pad_s = dur_s - len(chunk) / sr
                if pad_s > 0:
                    speech_buf.extend([0] * int(round(pad_s * sr)))
                cur_t += dur_s
                if lid not in placed_lines:
                    placed_lines.add(lid)
                    line_spans.append({
                        "line_id": lid,
                        "speaker": sh["dialogue"].get("speaker", ""),
                        "start_s": t_start,
                        "end_s": t_start + len(smp) / sr,
                    })
                sh["duration_sec"] = dur_s
            else:
                chunk = smp[split_idx:]
                dur_s = max(round(len(chunk) / sr, 3), 1.0)
                speech_buf.extend(chunk)
                pad_s = dur_s - len(chunk) / sr
                if pad_s > 0:
                    speech_buf.extend([0] * int(round(pad_s * sr)))
                cur_t += dur_s
                append_silence(0.28)
                dur_s += 0.28
                sh["duration_sec"] = round(dur_s, 3)
        else:
            smp = wav_cache[lid]
            sh["_pause_frac"] = 0.50
            pre_gap = 0.34 if (prev_spk and cur_spk and cur_spk != prev_spk) else 0.14
            if idx == 0:
                pre_gap = 0.12
            post_gap = 0.30 if (sh.get("dialogue", {}).get("is_vo") or sh.get("camera_style") in ("intense_push", "reaction_cut", "extreme_close_up")) else 0.22

            append_silence(pre_gap)
            l_start = cur_t
            speech_buf.extend(smp)
            cur_t += len(smp) / sr
            l_end = cur_t
            append_silence(post_gap)

            if lid not in placed_lines:
                placed_lines.add(lid)
                line_spans.append({
                    "line_id": lid,
                    "speaker": sh["dialogue"].get("speaker", ""),
                    "start_s": round(l_start, 3),
                    "end_s": round(l_end, 3),
                })
            sh["duration_sec"] = round(pre_gap + len(smp) / sr + post_gap, 3)

        prev_spk = cur_spk or prev_spk
        nf = max(12, int(round(sh["duration_sec"] * fps)))
        if nf % 2 == 1:
            nf += 1
        exact_dur = nf / float(fps)
        sh["duration_sec"] = exact_dur
        cur_t = t_start + exact_dur
        target_samples = int(round(cur_t * sr))
        if len(speech_buf) < target_samples:
            speech_buf.extend([0] * (target_samples - len(speech_buf)))
        elif len(speech_buf) > target_samples:
            speech_buf = speech_buf[:target_samples]

        sub_txt = sh.get("dialogue", {}).get("subtitle_en", "").strip()
        if sub_txt:
            srt_entries.append((len(srt_entries) + 1, t_start + 0.05, t_start + exact_dur - 0.06, sub_txt))

        loc_cap = sh.get("location_time_caption", "").strip()
        if loc_cap:
            build_caption_overlay_png(loc_cap, os.path.join(frames_root, f"_cap_{sid}.png"), width=canvas["width"], height=canvas["height"])

        em_tags = [cs.get("emotion_end", "") for cs in sh.get("character_states", [])]
        shots_meta.append({
            "shot_id": sid,
            "start_s": t_start,
            "end_s": cur_t,
            "mood": sh.get("lighting_mood", "luxury_night"),
            "ost_cue": sh.get("ost_cue", ""),
            "ambience_profile": sh.get("ambience_profile", ""),
            "audio_vacuum": bool(sh.get("audio_vacuum", False)),
            "loc": sh.get("location_preset", ""),
            "cstyle": sh.get("camera_style", ""),
            "sfx": sh.get("sfx"),
            "has_shock_sfx": any(e in ("surprised", "shock") for e in em_tags) or (sh.get("characters_in_frame", {}).get("foreground") == "shock_lines"),
        })

        sh["start_s"] = round(t_start, 3)
        sh["end_s"] = round(cur_t, 3)
        sh["frames"] = nf
        sh["crop_x_9x16"] = compute_smart_shorts_crop_x(sh, char_specs)
        shots.append(sh)

    total_dur = round(len(speech_buf) / sr, 3)
    print(f"[UniversalPipeline] Total duration = {total_dur:.2f}s across {len(shots)} cuts.")

    sp_wav = os.path.join(work_dir, "stem_speech.wav")
    sfx_wav = os.path.join(work_dir, "stem_sfx.wav")
    bgm_bed_wav = os.path.join(work_dir, "stem_ost_bed.wav")
    master_wav = os.path.join(work_dir, "master_mix.wav")
    srt_path = os.path.join(work_dir, "subtitles.srt")

    write_wav_mono(sp_wav, sr, speech_buf)
    write_wav_mono(sfx_wav, sr, build_foley_and_ambience_stem(sr, len(speech_buf), shots_meta, sfx_events))
    active_bgm_wav = build_adaptive_ost_bed(sr, len(speech_buf), shots_meta, cfg, bgm_wav, bgm_bed_wav)

    audio_spec = resolve_audio_mastering_spec(cfg)
    target_lufs = audio_spec["target_lufs"]
    if audio_spec["preserve_dynamic_range"]:
        # Measure integrated loudness of the dialogue stem so we can anchor it linearly to target_lufs (-24 LKFS)
        # with ZERO LRA compression, preserving the full 30 dB+ theatrical dynamic range from OST Bible Sec. 5.
        probe_lufs = subprocess.run(
            [FFMPEG, "-i", sp_wav, "-af", "ebur128=peak=true", "-f", "null", "-"],
            capture_output=True, text=True,
        )
        m_i = re.findall(r"Integrated loudness:[\s\S]*?I:\s*([-\d.]+)\s*LUFS", probe_lufs.stderr)
        sp_lufs = float(m_i[-1]) if m_i else target_lufs
        gain_db = max(-18.0, min(18.0, target_lufs - sp_lufs))
        master_filter = (
            f"[0:a]aformat=sample_fmts=flt:sample_rates=44100:channel_layouts=mono,highpass=f=85,"
            f"volume={gain_db:.2f}dB,asplit=2[sp_sc][sp_mix];"
            "[1:a]aformat=sample_fmts=flt:sample_rates=44100:channel_layouts=mono,atrim=0:" + f"{total_dur:.3f},volume=0.22[bgm_raw];"
            "[bgm_raw][sp_sc]sidechaincompress=threshold=0.012:ratio=5:attack=25:release=380[bgm_ducked];"
            "[2:a]aformat=sample_fmts=flt:sample_rates=44100:channel_layouts=mono,volume=0.82[sfx];"
            "[sp_mix][bgm_ducked][sfx]amix=inputs=3:duration=first:dropout_transition=0:normalize=0,"
            f"apad=whole_dur={total_dur + 3.5:.3f},alimiter=limit={audio_spec['true_peak_max']:.1f}dB:level=false,"
            f"aresample=44100,atrim=0:{total_dur:.3f},asetpts=PTS-STARTPTS[aout]"
        )
    else:
        master_filter = (
            "[0:a]aformat=sample_fmts=flt:sample_rates=44100:channel_layouts=mono,highpass=f=85,volume=1.35,asplit=2[sp_sc][sp_mix];"
            "[1:a]aformat=sample_fmts=flt:sample_rates=44100:channel_layouts=mono,atrim=0:" + f"{total_dur:.3f},volume=0.26[bgm_raw];"
            "[bgm_raw][sp_sc]sidechaincompress=threshold=0.015:ratio=5:attack=25:release=380[bgm_ducked];"
            "[2:a]aformat=sample_fmts=flt:sample_rates=44100:channel_layouts=mono,volume=0.78[sfx];"
            "[sp_mix][bgm_ducked][sfx]amix=inputs=3:duration=first:dropout_transition=0:normalize=0,"
            f"apad=whole_dur={total_dur + 3.5:.3f},alimiter=limit={audio_spec['true_peak_max']:.1f}dB:level=false,"
            f"aresample=44100,atrim=0:{total_dur:.3f},asetpts=PTS-STARTPTS[aout]"
        )

    subprocess.run([
        FFMPEG, "-y",
        "-i", sp_wav, "-stream_loop", "-1", "-i", active_bgm_wav, "-i", sfx_wav,
        "-filter_complex", master_filter,
        "-map", "[aout]", "-ac", "1", "-ar", "44100", master_wav,
    ], check=True, stderr=subprocess.DEVNULL)

    with open(srt_path, "w", encoding="utf-8") as sf:
        for idx_s, s0, s1, txt in srt_entries:
            sf.write(f"{idx_s}\n{fmt_srt_time(s0)} --> {fmt_srt_time(s1)}\n{txt}\n\n")

    if not skip_render:
        shots_to_render = []
        only_set = set(only_shots) if only_shots else None
        for sh in shots:
            sid = sh["shot_id"]
            s_dir = os.path.join(frames_root, sid)
            hash_file = os.path.join(s_dir, ".shot_hash")
            cur_hash = _shot_cache_hash(sh, canvas, taa_samples, line_spans)
            expected_pngs = len(range(1, sh["frames"] + 1, 2))
            existing_pngs = len([fn for fn in os.listdir(s_dir) if fn.startswith("frame_") and fn.endswith(".png")]) if os.path.isdir(s_dir) else 0
            cached_ok = (not force_render) and os.path.isfile(hash_file) and open(hash_file).read().strip() == cur_hash and existing_pngs >= expected_pngs
            if only_set is not None and sid not in only_set:
                continue
            if cached_ok and (only_set is None):
                continue
            shots_to_render.append((sh, s_dir, hash_file, cur_hash))

        if not shots_to_render:
            print(f"[UniversalPipeline] ✓ All {len(shots)} shots matched persistent cache -> skipping Blender.")
        else:
            print(f"[UniversalPipeline] Incremental render: {len(shots_to_render)}/{len(shots)} shots (mode={mode}, workers={workers}, taa={taa_samples})")
            batches = [[] for _ in range(max(1, workers))]
            for i, (sh, _, _, _) in enumerate(shots_to_render):
                batches[i % len(batches)].append(sh)

            batch_jobs = []
            for b_idx, b_shots in enumerate(batches):
                if not b_shots:
                    continue
                b_json = os.path.join(work_dir, f"batch_{b_idx}.json")
                with open(b_json, "w", encoding="utf-8") as f:
                    json.dump({"project_dir": proj_dir, "canvas": canvas, "taa_samples": taa_samples, "line_frame_spans": line_spans, "shots": b_shots}, f)
                batch_jobs.append((b_json, master_wav, frames_root, proj_dir, os.path.join(work_dir, f"blender_{b_idx}.log")))

            with concurrent.futures.ProcessPoolExecutor(max_workers=len(batch_jobs)) as ex:
                for done_name in ex.map(_worker_render, batch_jobs):
                    print(f"  ✓ Batch completed: {done_name}")

            for _, _, hash_file, cur_hash in shots_to_render:
                os.makedirs(os.path.dirname(hash_file), exist_ok=True)
                with open(hash_file, "w") as hf:
                    hf.write(cur_hash)

    concat_list = os.path.join(work_dir, "concat_master.txt")
    with open(concat_list, "w") as cf:
        for sh in shots:
            s_dir = os.path.join(frames_root, sh["shot_id"])
            seg_mp4 = os.path.join(work_dir, f"seg_{sh['shot_id']}.mp4")
            subprocess.run([
                FFMPEG, "-y", "-framerate", str(max(1, fps // 2)), "-pattern_type", "glob",
                "-i", f"{s_dir}/frame_*.png",
                "-vf", f"fps={fps},format=yuv420p",
                "-frames:v", str(sh["frames"]),
                "-c:v", "libx264", "-preset", "veryfast", "-crf", "16",
                seg_mp4,
            ], check=True, stderr=subprocess.DEVNULL)
            cf.write(f"file '{seg_mp4}'\n")

    raw_vid = os.path.join(work_dir, "master_silent.mp4")
    subprocess.run([FFMPEG, "-y", "-f", "concat", "-safe", "0", "-i", concat_list, "-c", "copy", raw_vid], check=True, stderr=subprocess.DEVNULL)

    srt_esc = srt_path.replace("\\", "/").replace(":", "\\:")
    sub_margin_v = 14 if canvas["height"] < 900 else 18
    sub_font_sz = 14 if canvas["height"] < 900 else 16
    style_master = f"FontName=Helvetica Neue,FontSize={sub_font_sz},Bold=1,PrimaryColour=&H00FFFFFF,OutlineColour=&H000A0A0C,BorderStyle=1,Outline=1.4,Shadow=0.8,Alignment=2,MarginV={sub_margin_v}"
    vf_chain = f"subtitles='{srt_esc}':force_style='{style_master}',eq=saturation=1.06:contrast=1.02"
    if canvas["letterbox_239"] and canvas["height"] == 1080:
        vf_chain = f"drawbox=x=0:y=0:w=iw:h=138:color=black@1.0:t=fill,drawbox=x=0:y=942:w=iw:h=138:color=black@1.0:t=fill,{vf_chain}"
    subprocess.run([
        FFMPEG, "-y", "-i", raw_vid, "-i", master_wav,
        "-vf", vf_chain,
        "-c:v", "libx264", "-preset", "medium", "-crf", "15", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "192k", "-t", f"{total_dur:.3f}", out_master,
    ], check=True, stderr=subprocess.DEVNULL)
    print(f"[UniversalPipeline] ✓ Master ({canvas['aspect_ratio']} / {canvas['width']}x{canvas['height']}) READY -> {out_master}")

    if upscale_4k and mode != "draft":
        up_w = max(2, (canvas["width"] * 2) // 2 * 2)
        up_h = max(2, (canvas["height"] * 2) // 2 * 2)
        out_4k = os.path.join(
            cfg["paths"]["output"],
            f"{os.path.splitext(os.path.basename(ep_json_path))[0]}_MASTER_{up_w}x{up_h}.mp4",
        )
        subprocess.run([
            FFMPEG, "-y", "-i", out_master,
            "-vf", f"scale={up_w}:{up_h}:flags=lanczos,unsharp=3:3:0.4",
            "-c:v", "libx264", "-preset", "medium", "-crf", "15", "-pix_fmt", "yuv420p",
            "-c:a", "copy", out_4k,
        ], check=True, stderr=subprocess.DEVNULL)
        print(f"[UniversalPipeline] ✓ 4K Post-Render Upscale READY -> {out_4k}")

    if do_shorts:
        concat_9x16 = os.path.join(work_dir, "concat_9x16.txt")
        crop_w = max(2, int(round(canvas["height"] * 9 / 16)) // 2 * 2)
        with open(concat_9x16, "w") as cf:
            for sh in shots:
                seg_m = os.path.join(work_dir, f"seg_{sh['shot_id']}.mp4")
                seg_916 = os.path.join(work_dir, f"seg916_{sh['shot_id']}.mp4")
                cx = min(max(0, sh["crop_x_9x16"]), max(0, canvas["width"] - crop_w))
                subprocess.run([
                    FFMPEG, "-y", "-i", seg_m,
                    "-vf", f"crop={crop_w}:{canvas['height']}:{cx}:0,scale=1080:1920:flags=lanczos",
                    "-c:v", "libx264", "-preset", "veryfast", "-crf", "16", "-pix_fmt", "yuv420p", seg_916,
                ], check=True, stderr=subprocess.DEVNULL)
                cf.write(f"file '{seg_916}'\n")

        raw_9x16 = os.path.join(work_dir, "master_9x16_silent.mp4")
        subprocess.run([FFMPEG, "-y", "-f", "concat", "-safe", "0", "-i", concat_9x16, "-c", "copy", raw_9x16], check=True, stderr=subprocess.DEVNULL)

        shorts_raw = ep.get("shorts_hooks") or []
        shorts_defs = []
        if shorts_raw and isinstance(shorts_raw[0], dict):
            for i_h, h in enumerate(shorts_raw, start=1):
                t0 = float(h.get("start_s", 0.0))
                t1 = min(float(h.get("end_s", t0 + 29.0)), t0 + 29.5)
                shorts_defs.append((h.get("name", f"Short_{i_h}"), t0, t1))
        else:
            shorts_defs = auto_detect_shorts_hooks(shots, total_dur)

        style_9x16 = "FontName=Arial Bold,FontSize=20,PrimaryColour=&H00FFFFFF,OutlineColour=&H00120E0A,BorderStyle=1,Outline=2.5,Shadow=1.0,Alignment=2,MarginV=58"
        for s_name, t0, t1 in shorts_defs:
            dur = round(min(t1, total_dur) - t0, 3)
            if dur <= 1.0:
                continue
            out_short = os.path.join(shorts_dir, f"{ep_stem}_{s_name}_9x16.mp4")
            subprocess.run([
                FFMPEG, "-y", "-ss", f"{t0:.3f}", "-t", f"{dur:.3f}", "-i", raw_9x16,
                "-ss", f"{t0:.3f}", "-t", f"{dur:.3f}", "-i", master_wav,
                "-vf", f"subtitles='{srt_esc}':force_style='{style_9x16}'",
                "-c:v", "libx264", "-preset", "medium", "-crf", "16", "-pix_fmt", "yuv420p",
                "-c:a", "aac", "-b:a", "192k", "-t", f"{dur:.3f}", out_short,
            ], check=True, stderr=subprocess.DEVNULL)
            print(f"  ✓ 9:16 Short ({dur:.2f}s) -> {out_short}")

    manifest_out = os.path.join(cfg["paths"]["output"], f"{ep_stem}_manifest.json")
    with open(manifest_out, "w", encoding="utf-8") as mf:
        json.dump({"episode": ep.get("episode"), "canvas": canvas, "target_lufs": target_lufs, "duration_sec": total_dur, "shots": shots, "line_frame_spans": line_spans}, mf, ensure_ascii=False, indent=2)


def main():
    ap = argparse.ArgumentParser(description="Universal 2D Layered Rig Anime Pipeline (Document-Driven Aspect Ratio)")
    ap.add_argument("episode_json", help="Path to episode JSON (e.g. projects/<slug>/scenes/EP01.json)")
    ap.add_argument("--project", help="Project root directory (auto-detected if omitted)")
    ap.add_argument("--audio-dir", help="Line WAV directory (default: audio/<ep_stem>)")
    ap.add_argument("--bgm", help="Fallback BGM WAV if no modular OST stems exist")
    ap.add_argument("--out-master", "--out-16x9", dest="out_master", help="Output Master MP4 path")
    ap.add_argument("--shorts-dir", help="Output directory for <=30s 9:16 Shorts")
    ap.add_argument("--workers", type=int, default=1, help="Parallel Blender worker count (draft max=2, final=1 on 8GB M1)")
    ap.add_argument("--mode", choices=["draft", "final"], default="final", help="Render profile: draft (960x402, <=2 workers) or final (1920x804, 1 worker, 8 TAA)")
    ap.add_argument("--shots", help="Comma-separated shot_ids to force re-render (e.g. EP01P_S05,EP01P_S06)")
    ap.add_argument("--force-render", action="store_true", help="Ignore persistent frame cache and re-render all shots")
    ap.add_argument("--upscale-4k", action="store_true", help="Post-render FFmpeg 2x upscale (3840x1608) after 1920x804 final")
    ap.add_argument("--skip-render", action="store_true", help="Reuse existing rendered frames and re-mux audio/video")
    ap.add_argument("--skip-shorts", action="store_true", help="Skip 9:16 Shorts export")
    args = ap.parse_args()
    only_shots = [s.strip() for s in args.shots.split(",") if s.strip()] if args.shots else None
    produce_episode(
        args.episode_json,
        audio_dir=args.audio_dir,
        bgm_wav=args.bgm,
        out_master=args.out_master,
        shorts_dir=args.shorts_dir,
        project_dir=args.project,
        workers=args.workers,
        skip_render=args.skip_render,
        skip_shorts=args.skip_shorts,
        mode=args.mode,
        only_shots=only_shots,
        force_render=args.force_render,
        upscale_4k=args.upscale_4k,
    )


if __name__ == "__main__":
    main()
