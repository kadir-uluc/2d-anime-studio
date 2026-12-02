"""
v7.2 Reusable 2D Anime Puppet Rig Preparation Utilities:
- `chroma_key_green`: Clean green-spill-suppressed RGBA sprite extraction.
- `slice_head_and_torso`: Splits full RGBA character sprites into articulated `<char>_torso.png` + `<char>_head_<state>.png`.
- `shift_eye_pupils`: Generates authentic `eye_dart` head variants by shifting iris/pupil coordinates smoothly.
"""
import os
import numpy as np
from PIL import Image, ImageDraw, ImageFilter


def chroma_key_green(src_path: str, dst_path: str):
    img = Image.open(src_path).convert("RGBA")
    arr = np.array(img, dtype=np.float32)
    r, g, b = arr[:, :, 0], arr[:, :, 1], arr[:, :, 2]
    max_rb = np.maximum(r, b)
    green_excess = g - max_rb
    alpha = np.clip((75.0 - green_excess) / (75.0 - 28.0), 0.0, 1.0)
    alpha = np.where(alpha < 0.05, 0.0, alpha)
    alpha = np.where(alpha > 0.92, 1.0, alpha)
    g_clean = np.where(green_excess > 12.0, np.minimum(g, max_rb + 6.0), g)
    out = np.stack([r, g_clean, b, alpha * 255.0], axis=-1).astype(np.uint8)
    out_img = Image.fromarray(out, mode="RGBA")
    os.makedirs(os.path.dirname(dst_path), exist_ok=True)
    out_img.save(dst_path)
    return out_img


def slice_head_and_torso(spr_dir: str, out_rig_dir: str, char_name: str, neck_y_px: int, state_map: dict):
    os.makedirs(out_rig_dir, exist_ok=True)
    base = Image.open(os.path.join(spr_dir, f"{char_name}_base.png")).convert("RGBA")
    _, H = base.size
    y_grid = np.arange(H, dtype=np.float32)[:, None]

    torso_mask = np.clip((y_grid - (neck_y_px - 28.0)) / 46.0, 0.0, 1.0)
    t_arr = np.array(base, dtype=np.float32)
    t_arr[:, :, 3] *= torso_mask
    Image.fromarray(t_arr.astype(np.uint8), "RGBA").save(os.path.join(out_rig_dir, f"{char_name}_torso.png"))

    head_mask = np.clip(((neck_y_px + 26.0) - y_grid) / 36.0, 0.0, 1.0)
    for st_name, src_file in state_map.items():
        st_im = Image.open(os.path.join(spr_dir, src_file)).convert("RGBA")
        h_arr = np.array(st_im, dtype=np.float32)
        h_arr[:, :, 3] *= head_mask
        Image.fromarray(h_arr.astype(np.uint8), "RGBA").save(os.path.join(out_rig_dir, f"{char_name}_head_{st_name}.png"))


def shift_eye_pupils(base_img: Image.Image, eye_boxes: list, dx: int, dy: int) -> Image.Image:
    out = base_img.copy()
    for (x0, y0, x1, y1) in eye_boxes:
        crop = base_img.crop((x0, y0, x1, y1))
        shifted = Image.new("RGBA", crop.size, (0, 0, 0, 0))
        shifted.paste(crop, (dx, dy))
        m = Image.new("L", crop.size, 0)
        md = ImageDraw.Draw(m)
        w, h = crop.size
        md.ellipse([4, 4, w - 4, h - 3], fill=235)
        m = m.filter(ImageFilter.GaussianBlur(2.0))
        region = out.crop((x0, y0, x1, y1))
        out.paste(Image.composite(shifted, region, m), (x0, y0))
    return out
