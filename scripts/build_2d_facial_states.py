"""
Builds studio-clean RGBA 2D anime character sprites (zero green fringe) and
4x-supersampled hand-drawn cel-shaded facial expression states for:
- Haruto: base (closed), talk_mid, talk_open, blink
- Aoi:    base (listening), blink, happy_smile (closed-eye ^ ^ warm smile, mouth closed)
Plus a crisp 2D cel-shaded foreground wooden cafe table + porcelain teacup RGBA layer!
"""
import os
import math
import numpy as np
from PIL import Image, ImageDraw, ImageFilter

os.makedirs("assets/sprites_2d", exist_ok=True)
os.makedirs("renders/rig2d_prep", exist_ok=True)


def chroma_key_clean(src_path, dst_path):
    img = Image.open(src_path).convert("RGBA")
    arr = np.array(img, dtype=np.float32)
    r, g, b = arr[:, :, 0], arr[:, :, 1], arr[:, :, 2]

    max_rb = np.maximum(r, b)
    green_excess = g - max_rb

    # Crisp alpha matte
    alpha = np.clip((62.0 - green_excess) / (62.0 - 20.0), 0.0, 1.0)
    alpha = np.where(alpha < 0.10, 0.0, alpha)
    alpha = np.where(alpha > 0.90, 1.0, alpha)

    # Erode alpha slightly by 1px to eliminate any residual JPEG chroma halo
    alpha_img = Image.fromarray((alpha * 255).astype(np.uint8), mode="L")
    alpha_eroded = alpha_img.filter(ImageFilter.MinFilter(3))
    # Smooth 0.6px anti-aliased edge
    alpha_clean = alpha_eroded.filter(ImageFilter.GaussianBlur(0.6))
    a_np = np.array(alpha_clean, dtype=np.float32) / 255.0

    # Aggressive green-spill suppression on all pixels where G > max(R, B)
    g_clean = np.where(green_excess > 6.0, np.minimum(g, max_rb), g)

    out = np.stack([r, g_clean, b, a_np * 255.0], axis=-1).astype(np.uint8)
    out_img = Image.fromarray(out, mode="RGBA")
    out_img.save(dst_path)
    return out_img


def _paint_soft_skin_patch(base_img, box, skin_rgb, feather=6):
    """Seamlessly paints over an eye or mouth region using exact sampled skin tone."""
    out = base_img.copy()
    x0, y0, x1, y1 = box
    mask = Image.new("L", out.size, 0)
    md = ImageDraw.Draw(mask)
    md.ellipse([x0, y0, x1, y1], fill=255)
    mask = mask.filter(ImageFilter.GaussianBlur(feather))
    patch = Image.new("RGBA", out.size, skin_rgb + (255,))
    # Preserve original alpha of character
    orig_a = out.split()[3]
    out = Image.composite(patch, out, mask)
    out.putalpha(orig_a)
    return out


def _draw_supersampled(base_img, draw_fn, scale=4):
    """Draws crisp anti-aliased anime ink/cel shapes at 4x resolution and composites onto base_img."""
    w, h = base_img.size
    overlay = Image.new("RGBA", (w * scale, h * scale), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    draw_fn(draw, scale)
    overlay_small = overlay.resize((w, h), Image.Resampling.LANCZOS)
    out = Image.alpha_composite(base_img.convert("RGBA"), overlay_small)
    out.putalpha(base_img.split()[3])
    return out


def build_haruto_states(base_img):
    # Sample exact cheek skin color near mouth
    skin = base_img.getpixel((520, 290))[:3]
    eye_skin = base_img.getpixel((525, 252))[:3]
    ink = (36, 26, 24, 255)

    # 1. Haruto Talk Mid (half-open speaking anime mouth)
    h_mid = _paint_soft_skin_patch(base_img, (526, 300, 570, 319), skin, feather=4)
    def draw_mid(d, s):
        # Soft open anime mouth polygon (3/4 right profile)
        pts = [(531*s, 306*s), (550*s, 307*s), (566*s, 308*s), (562*s, 315*s), (546*s, 316*s), (534*s, 312*s)]
        d.polygon(pts, fill=(162, 86, 86, 255))
        # Subtle warm tongue highlight at bottom
        d.ellipse([540*s, 311*s, 560*s, 317*s], fill=(208, 128, 126, 255))
        # Clean upper tooth strip
        d.polygon([(534*s, 307*s), (563*s, 308*s), (561*s, 310*s), (536*s, 310*s)], fill=(252, 248, 244, 255))
        # Crisp dark anime ink outline
        d.line([(530*s, 306*s), (549*s, 307*s), (567*s, 308*s)], fill=ink, width=int(2.4*s))
        d.line([(534*s, 312*s), (547*s, 316*s), (562*s, 315*s)], fill=ink, width=int(1.6*s))
    h_mid = _draw_supersampled(h_mid, draw_mid)
    h_mid.save("assets/sprites_2d/haruto_talk_mid.png")

    # 2. Haruto Talk Open (wider A/O speaking anime mouth)
    h_open = _paint_soft_skin_patch(base_img, (526, 299, 570, 325), skin, feather=4)
    def draw_open(d, s):
        pts = [(530*s, 305*s), (550*s, 306*s), (566*s, 308*s), (563*s, 321*s), (546*s, 323*s), (534*s, 316*s)]
        d.polygon(pts, fill=(148, 72, 74, 255))
        d.ellipse([538*s, 314*s, 562*s, 324*s], fill=(206, 122, 120, 255))
        d.polygon([(533*s, 306*s), (563*s, 308*s), (561*s, 311*s), (535*s, 310*s)], fill=(252, 248, 244, 255))
        d.line([(529*s, 305*s), (550*s, 306*s), (567*s, 308*s)], fill=ink, width=int(2.5*s))
        d.line([(534*s, 316*s), (546*s, 323*s), (563*s, 321*s)], fill=ink, width=int(1.8*s))
    h_open = _draw_supersampled(h_open, draw_open)
    h_open.save("assets/sprites_2d/haruto_talk_open.png")

    # 3. Haruto Blink (clean closed eyelid curves)
    h_blink = _paint_soft_skin_patch(base_img, (500, 218, 554, 248), eye_skin, feather=4)
    h_blink = _paint_soft_skin_patch(h_blink, (574, 228, 598, 254), eye_skin, feather=3)
    def draw_hblink(d, s):
        d.arc([502*s, 228*s, 550*s, 244*s], start=10, end=170, fill=ink, width=int(3.2*s))
        d.arc([575*s, 236*s, 597*s, 249*s], start=15, end=165, fill=ink, width=int(2.8*s))
    h_blink = _draw_supersampled(h_blink, draw_hblink)
    h_blink.save("assets/sprites_2d/haruto_blink.png")

    # Preview comparison strip
    h_open.crop((376, 144, 646, 408)).save("renders/rig2d_prep/preview_haruto_talk_open.png")
    print("[Prep2D] ✓ Built Haruto facial states (base, talk_mid, talk_open, blink)")


def build_aoi_states(base_img):
    skin_l = base_img.getpixel((348, 352))[:3]
    skin_r = base_img.getpixel((448, 360))[:3]
    ink = (42, 28, 24, 255)

    # 1. Aoi Natural Blink (downward gentle eyelash curve, mouth 100% closed)
    a_blink = _paint_soft_skin_patch(base_img, (314, 275, 372, 344), skin_l, feather=4)
    a_blink = _paint_soft_skin_patch(a_blink, (408, 272, 512, 346), skin_r, feather=4)
    def draw_ablink(d, s):
        d.arc([323*s, 306*s, 362*s, 328*s], start=15, end=170, fill=ink, width=int(3.6*s))
        d.arc([420*s, 304*s, 496*s, 329*s], start=10, end=172, fill=ink, width=int(4.2*s))
    a_blink = _draw_supersampled(a_blink, draw_ablink)
    a_blink.save("assets/sprites_2d/aoi_blink.png")

    # 2. Aoi Warm Relieved Closed-Eye Smile (⌒ ⌒ anime arcs + soft rosy blush, mouth 100% closed!)
    a_happy = _paint_soft_skin_patch(base_img, (314, 275, 372, 344), skin_l, feather=4)
    a_happy = _paint_soft_skin_patch(a_happy, (408, 272, 512, 346), skin_r, feather=4)
    def draw_ahappy(d, s):
        # Soft warm rosy cheek blush
        d.ellipse([322*s, 342*s, 356*s, 362*s], fill=(244, 162, 152, 68))
        d.ellipse([434*s, 344*s, 488*s, 368*s], fill=(244, 162, 152, 78))
        # Crisp upward curved anime happy-eye arcs (^ ^)
        d.arc([323*s, 298*s, 363*s, 330*s], start=192, end=348, fill=ink, width=int(4.2*s))
        d.arc([420*s, 296*s, 496*s, 334*s], start=190, end=350, fill=ink, width=int(4.8*s))
    a_happy = _draw_supersampled(a_happy, draw_ahappy)
    a_happy.save("assets/sprites_2d/aoi_happy_smile.png")

    a_happy.crop((250, 192, 555, 504)).save("renders/rig2d_prep/preview_aoi_happy_smile.png")
    print("[Prep2D] ✓ Built Aoi facial states (base, blink, happy_smile)")


def build_2d_anime_table_fg():
    """Creates a crisp cel-shaded 2D anime foreground wooden cafe table + porcelain teacup (1280x720 RGBA)."""
    W, H = 1280, 720
    s = 2
    img = Image.new("RGBA", (W * s, H * s), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    ink = (42, 24, 16, 255)

    # Warm Wooden Cafe Table in perspective across lower foreground
    table_pts = [(140*s, 618*s), (1140*s, 618*s), (1280*s, 720*s), (0, 720*s)]
    d.polygon(table_pts, fill=(138, 84, 46, 255))
    # Subtle warm highlight plank band
    d.polygon([(180*s, 622*s), (1100*s, 622*s), (1175*s, 668*s), (105*s, 668*s)], fill=(158, 98, 54, 255))
    # Wood grain lines clipped neatly inside table trapezoid
    for y_off in [635, 658, 684, 706]:
        frac = (y_off - 618) / (720 - 618)
        lx = int(140 * (1.0 - frac)) + 4
        rx = int(1140 + 140 * frac) - 4
        d.line([(lx*s, y_off*s), (rx*s, y_off*s)], fill=(104, 60, 30, 140), width=2*s)
    d.line([(140*s, 618*s), (1140*s, 618*s)], fill=ink, width=3*s)
    d.line([(140*s, 618*s), (0, 720*s)], fill=ink, width=3*s)
    d.line([(1140*s, 618*s), (1280*s, 720*s)], fill=ink, width=3*s)

    # Contact shadow under saucer
    cx, cy = 625, 646
    d.ellipse([(cx-92)*s, (cy-12)*s, (cx+92)*s, (cy+24)*s], fill=(54, 28, 14, 120))

    # Cel-shaded Porcelain Saucer
    d.ellipse([(cx-84)*s, (cy-16)*s, (cx+84)*s, (cy+18)*s], fill=(238, 232, 220, 255), outline=ink, width=3*s)
    d.ellipse([(cx-62)*s, (cy-10)*s, (cx+62)*s, (cy+12)*s], fill=(212, 204, 190, 255), outline=(145, 134, 120, 255), width=2*s)

    # Teacup Handle (right side)
    d.arc([(cx+44)*s, (cy-62)*s, (cx+84)*s, (cy-18)*s], start=270, end=90, fill=ink, width=9*s)
    d.arc([(cx+46)*s, (cy-60)*s, (cx+81)*s, (cy-20)*s], start=270, end=90, fill=(244, 238, 228, 255), width=4*s)

    # Teacup Body (tapered anime porcelain cup with cel-shade shadow side)
    cup_pts = [(cx-52)*s, (cy-74)*s, (cx+52)*s, (cy-74)*s, (cx+40)*s, (cy+2)*s, (cx-40)*s, (cy+2)*s]
    d.polygon(cup_pts, fill=(246, 241, 232, 255))
    # Right-side cel shadow
    d.polygon([(cx+10)*s, (cy-72)*s, (cx+52)*s, (cy-74)*s, (cx+40)*s, (cy+2)*s, (cx+6)*s, (cy+2)*s], fill=(214, 206, 194, 255))
    # Rounded cup base
    d.chord([(cx-40)*s, (cy-10)*s, (cx+40)*s, (cy+12)*s], start=0, end=180, fill=(224, 216, 204, 255))
    # Rim & warm dark tea inside
    d.ellipse([(cx-52)*s, (cy-86)*s, (cx+52)*s, (cy-62)*s], fill=(248, 244, 236, 255), outline=ink, width=3*s)
    d.ellipse([(cx-44)*s, (cy-81)*s, (cx+44)*s, (cy-66)*s], fill=(96, 48, 22, 255), outline=(58, 28, 12, 255), width=2*s)
    # Tea surface specular highlight
    d.ellipse([(cx-28)*s, (cy-77)*s, (cx-8)*s, (cy-72)*s], fill=(235, 195, 150, 180))
    # Cup side ink outlines
    d.line([(cx-52)*s, (cy-74)*s, (cx-40)*s, (cy+2)*s], fill=ink, width=3*s)
    d.line([(cx+52)*s, (cy-74)*s, (cx+40)*s, (cy+2)*s], fill=ink, width=3*s)
    d.arc([(cx-40)*s, (cy-10)*s, (cx+40)*s, (cy+12)*s], start=0, end=180, fill=ink, width=3*s)

    out = img.resize((W, H), Image.Resampling.LANCZOS)
    out.save("assets/sprites_2d/cafe_table_fg.png")
    print("[Prep2D] ✓ Built 2D cel-shaded foreground table & teacup layer")


if __name__ == "__main__":
    h_src = "/Users/kadiruluc/.gemini/antigravity/brain/839e7a89-f9ac-4d0f-973e-c278948bf939/haruto_cafe_raw_1795814121615.jpg"
    a_src = "/Users/kadiruluc/.gemini/antigravity/brain/839e7a89-f9ac-4d0f-973e-c278948bf939/aoi_cafe_raw_1795814123312.jpg"

    h_base = chroma_key_clean(h_src, "assets/sprites_2d/haruto_base.png")
    a_base = chroma_key_clean(a_src, "assets/sprites_2d/aoi_base.png")

    build_haruto_states(h_base)
    build_aoi_states(a_base)
    build_2d_anime_table_fg()
