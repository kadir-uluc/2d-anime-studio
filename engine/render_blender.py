"""
Universal 2D Anime Studio Blender Renderer (`engine/render_blender.py`, v7.2)
Project-agnostic: reads `project_config.json` and live assets via `engine/studio_config.py`.
Runs headless inside Blender:
  blender -b --factory-startup -P engine/render_blender.py -- <batch.json> <master_wav> <out_dir> [--project <proj_dir>]
"""
import json
import math
import os
import random
import struct
import sys
import wave

import bmesh
import bpy

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)

from studio_config import (  # noqa: E402
    discover_character_specs,
    load_project_config,
    resolve_canvas_spec,
    resolve_insert_asset_path,
    resolve_project_dir,
    resolve_title_card_path,
)

# Populated inside main() from project_config.json + live workspace assets
# M1 8GB + Blender 5.3 Hardware Policy:
# - Draft: 960x402 (TAA=4, <=2 workers); Final: 1920x804 (TAA=8, 1 worker) + optional FFmpeg 4K upscale.
# - Lightweight FX Architecture: Any 2D Armature or Grease Pencil FX must use lightweight keyframe & vector
#   layers only (no heavy cloth, fluid, or rigid body physics simulations).
PROJ_CFG = {}
CANVAS_SPEC = {"aspect_ratio": "16:9", "width": 1920, "height": 1080, "letterbox_239": False}
TAA_SAMPLES = 8
ENV_DIR = ""
V3_DIR = ""
V6_DIR = ""
COMMON_SPR = ""
CHAR_SPECS = {}
INSERT_CFG = {}


def _smoothstep(a, b, x):
    t = max(0.0, min(1.0, (x - a) / max(1e-6, b - a)))
    return t * t * (3.0 - 2.0 * t)


def load_lipsync_env(wav_path: str, line_spans: list, fps: int = 24) -> dict:
    with wave.open(wav_path, "rb") as wf:
        sr = wf.getframerate()
        n = wf.getnframes()
        raw = wf.readframes(n)
    smp = struct.unpack(f"<{n * wf.getnchannels()}h", raw)
    ch = wf.getnchannels()
    if ch > 1:
        smp = smp[::ch]

    # Pass 1: compute per-frame RMS + ZCR (vowel frequency proxy) per line and track per-character peak RMS
    raw_lines = []
    char_peaks = {}
    for item in line_spans:
        f0 = max(1, int(round(item["start_s"] * fps)))
        f1 = max(f0, int(round(item["end_s"] * fps)))
        rms_vals = []
        zcr_vals = []
        for f in range(f0, f1 + 1):
            s0 = max(0, int(((f - 1) / fps) * sr))
            s1 = min(len(smp), int((f / fps) * sr))
            if s1 <= s0:
                rms_vals.append(0.0)
                zcr_vals.append(0.0)
            else:
                seg = smp[s0:s1]
                rms = math.sqrt(sum(x * x for x in seg) / len(seg)) / 32768.0
                rms_vals.append(rms)
                zc = sum(1 for i in range(1, len(seg)) if (seg[i] >= 0) != (seg[i - 1] >= 0))
                zcr_vals.append(zc / max(1, len(seg) - 1))
        spk = item.get("speaker", "").replace(" (V.O.)", "").strip().lower()
        if spk:
            pk = max(rms_vals) if rms_vals else 0.0
            char_peaks[spk] = max(char_peaks.get(spk, 0.0), pk)
        raw_lines.append((item["line_id"], spk, rms_vals, zcr_vals))

    # Pass 2: character-normalized RMS envelope + ZCR phoneme proxy
    env = {}
    for lid, spk, rms_vals, zcr_vals in raw_lines:
        if not spk:
            continue
        char_pk = max(0.008, char_peaks.get(spk, 0.008))
        norm_vals = [min(1.0, r / char_pk) for r in rms_vals]
        env[lid] = {
            "speaker": spk,
            "vals": norm_vals,
            "zcr": zcr_vals,
        }
    return env


def clear_scene():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    world = bpy.data.worlds.new("AnimeStudioWorld")
    bpy.context.scene.world = world
    world.use_nodes = True
    bg = world.node_tree.nodes.get("Background")
    if bg:
        bg.inputs[0].default_value = (0.015, 0.018, 0.032, 1.0)
        bg.inputs[1].default_value = 1.0


def _ensure_dir_material_and_plane(name, img_path, w, h, loc, alpha_mult=1.0, tint_rgb=(1.0, 1.0, 1.0)):
    mesh = bpy.data.meshes.new(name + "_M")
    obj = bpy.data.objects.new(name, mesh)
    bpy.context.scene.collection.objects.link(obj)
    obj.location = loc

    hw, hh = w / 2.0, h / 2.0
    bm = bmesh.new()
    v0, v1, v2, v3 = bm.verts.new((-hw, 0, -hh)), bm.verts.new((hw, 0, -hh)), bm.verts.new((hw, 0, hh)), bm.verts.new((-hw, 0, hh))
    face = bm.faces.new((v0, v1, v2, v3))
    uv_l = bm.loops.layers.uv.new("UVMap")
    for loop, uv in zip(face.loops, [(0, 0), (1, 0), (1, 1), (0, 1)]):
        loop[uv_l].uv = uv
    bm.to_mesh(mesh)
    bm.free()

    mat = bpy.data.materials.new(name + "_Mat")
    mat.use_nodes = True
    if hasattr(mat, "surface_render_method"):
        mat.surface_render_method = 'BLENDED'
    nt = mat.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    mix = nt.nodes.new("ShaderNodeMixShader")
    tr  = nt.nodes.new("ShaderNodeBsdfTransparent")
    em  = nt.nodes.new("ShaderNodeEmission")
    tex = nt.nodes.new("ShaderNodeTexImage")
    tex.image = bpy.data.images.load(os.path.abspath(img_path))
    tex.extension = 'CLIP'

    if tint_rgb != (1.0, 1.0, 1.0):
        t_mix = nt.nodes.new("ShaderNodeMix")
        t_mix.data_type = 'RGBA'
        t_mix.blend_type = 'MULTIPLY'
        t_mix.inputs["Factor"].default_value = 1.0
        t_mix.inputs["B"].default_value = (tint_rgb[0], tint_rgb[1], tint_rgb[2], 1.0)
        nt.links.new(tex.outputs["Color"], t_mix.inputs["A"])
        nt.links.new(t_mix.outputs["Result"], em.inputs["Color"])
    else:
        nt.links.new(tex.outputs["Color"], em.inputs["Color"])

    if alpha_mult < 0.999:
        mul = nt.nodes.new("ShaderNodeMath")
        mul.operation = 'MULTIPLY'
        mul.inputs[1].default_value = alpha_mult
        nt.links.new(tex.outputs["Alpha"], mul.inputs[0])
        nt.links.new(mul.outputs["Value"], mix.inputs["Fac"])
    else:
        nt.links.new(tex.outputs["Alpha"], mix.inputs["Fac"])

    nt.links.new(tr.outputs["BSDF"], mix.inputs[1])
    nt.links.new(em.outputs["Emission"], mix.inputs[2])
    nt.links.new(mix.outputs["Shader"], out.inputs["Surface"])
    obj.data.materials.append(mat)
    return obj


def make_plane(name, img_path, w, h, loc=(0, 0, 0), alpha_mult=1.0, tint_rgb=(1.0, 1.0, 1.0)):
    return _ensure_dir_material_and_plane(name, img_path, w, h, loc, alpha_mult, tint_rgb)


def add_heartbeat_flare_plane(cm_x: float, fg_y: float, cm_z: float, tf: int):
    """Amber pulse flare synchronized to dramatic heartbeat breaks before snapping back to cold grade."""
    mat = bpy.data.materials.new("Mat_HeartbeatFlare")
    mat.use_nodes = True
    if hasattr(mat, "surface_render_method"):
        mat.surface_render_method = 'BLENDED'
    nt = mat.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    mix = nt.nodes.new("ShaderNodeMixShader")
    tr = nt.nodes.new("ShaderNodeBsdfTransparent")
    em = nt.nodes.new("ShaderNodeEmission")
    em.inputs["Color"].default_value = (1.0, 0.68, 0.24, 1.0)
    em.inputs["Strength"].default_value = 1.4
    nt.links.new(tr.outputs["BSDF"], mix.inputs[1])
    nt.links.new(em.outputs["Emission"], mix.inputs[2])
    nt.links.new(mix.outputs["Shader"], out.inputs["Surface"])

    bpy.ops.mesh.primitive_plane_add(size=1.0, location=(cm_x, fg_y - 0.35, cm_z), rotation=(math.radians(90), 0, 0))
    pl = bpy.context.active_object
    pl.name = "FG_HeartbeatFlare"
    pl.scale = (14.0, 9.0, 1.0)
    pl.data.materials.append(mat)

    for f in range(1, tf + 1, 2):
        t_s = (f - 1) / 24.0
        beat = max(0.0, math.sin(t_s * math.pi * 2.2)) ** 6
        mix.inputs["Fac"].default_value = 0.28 * beat
        mix.inputs["Fac"].keyframe_insert("default_value", frame=f)


def add_optical_fade_plane(cm_x: float, fg_y: float, cm_z: float, tf: int, fade_in_frames: int = 0, fade_out_frames: int = 0):
    if fade_in_frames <= 0 and fade_out_frames <= 0:
        return
    mat = bpy.data.materials.new("Mat_OpticalFade")
    mat.use_nodes = True
    if hasattr(mat, "surface_render_method"):
        mat.surface_render_method = 'BLENDED'
    nt = mat.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    mix = nt.nodes.new("ShaderNodeMixShader")
    tr  = nt.nodes.new("ShaderNodeBsdfTransparent")
    em  = nt.nodes.new("ShaderNodeEmission")
    em.inputs["Color"].default_value = (0.015, 0.018, 0.032, 1.0)
    nt.links.new(tr.outputs["BSDF"], mix.inputs[1])
    nt.links.new(em.outputs["Emission"], mix.inputs[2])
    nt.links.new(mix.outputs["Shader"], out.inputs["Surface"])

    bpy.ops.mesh.primitive_plane_add(size=1.0, location=(cm_x, fg_y - 0.5, cm_z), rotation=(math.radians(90), 0, 0))
    pl = bpy.context.active_object
    pl.name = "FG_OpticalFade"
    pl.scale = (14.0, 9.0, 1.0)
    pl.data.materials.append(mat)

    for f in range(1, tf + 1, 2):
        alpha = 0.0
        if fade_in_frames > 0 and f <= fade_in_frames:
            alpha = max(alpha, 1.0 - _smoothstep(1.0, float(fade_in_frames + 1), float(f)))
        if fade_out_frames > 0 and f >= tf - fade_out_frames:
            alpha = max(alpha, _smoothstep(float(tf - fade_out_frames), float(tf), float(f)))
        mix.inputs["Fac"].default_value = alpha
        mix.inputs["Fac"].keyframe_insert("default_value", frame=f)


def add_impact_flash_plane(cm_x: float, fg_y: float, cm_z: float, tf: int, impact_frame: int = 3):
    mat = bpy.data.materials.new("Mat_ImpactFlash")
    mat.use_nodes = True
    if hasattr(mat, "surface_render_method"):
        mat.surface_render_method = 'BLENDED'
    nt = mat.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    mix = nt.nodes.new("ShaderNodeMixShader")
    tr  = nt.nodes.new("ShaderNodeBsdfTransparent")
    em  = nt.nodes.new("ShaderNodeEmission")
    em.inputs["Color"].default_value = (0.98, 0.99, 1.0, 1.0)
    em.inputs["Strength"].default_value = 1.6
    nt.links.new(tr.outputs["BSDF"], mix.inputs[1])
    nt.links.new(em.outputs["Emission"], mix.inputs[2])
    nt.links.new(mix.outputs["Shader"], out.inputs["Surface"])

    bpy.ops.mesh.primitive_plane_add(size=1.0, location=(cm_x, fg_y - 0.4, cm_z), rotation=(math.radians(90), 0, 0))
    pl = bpy.context.active_object
    pl.name = "FG_ImpactFlash"
    pl.scale = (14.0, 9.0, 1.0)
    pl.data.materials.append(mat)

    for f in range(1, tf + 1, 2):
        if abs(f - impact_frame) <= 1:
            alpha = 0.55
        elif abs(f - (impact_frame + 2)) <= 1:
            alpha = 0.22
        else:
            alpha = 0.0
        mix.inputs["Fac"].default_value = alpha
        mix.inputs["Fac"].keyframe_insert("default_value", frame=f)


def _add_flash_overlay(shot: dict, tf: int):
    if shot.get("camera_flash") or shot.get("sfx") in ("camera_flash", "lightning"):
        fmat = bpy.data.materials.new("Mat_FlashOverlay")
        fmat.use_nodes = True
        if hasattr(fmat, "surface_render_method"):
            fmat.surface_render_method = 'BLENDED'
        nt = fmat.node_tree
        nt.nodes.clear()
        o, m, tr, em = (
            nt.nodes.new("ShaderNodeOutputMaterial"),
            nt.nodes.new("ShaderNodeMixShader"),
            nt.nodes.new("ShaderNodeBsdfTransparent"),
            nt.nodes.new("ShaderNodeEmission"),
        )
        em.inputs["Color"].default_value = (1.0, 1.0, 1.0, 1.0)
        em.inputs["Strength"].default_value = 1.5
        nt.links.new(tr.outputs["BSDF"], m.inputs[1])
        nt.links.new(em.outputs["Emission"], m.inputs[2])
        nt.links.new(m.outputs["Shader"], o.inputs["Surface"])
        bpy.ops.mesh.primitive_plane_add(size=1.0, location=(0, -4.5, 1.3), rotation=(math.radians(90), 0, 0))
        fl = bpy.context.active_object
        fl.scale = (8.0, 5.0, 1.0)
        fl.data.materials.append(fmat)
        for f in range(1, tf + 1, 2):
            fac_v = 0.38 if f in (5, 7, 23, 25) else 0.0
            m.inputs["Fac"].default_value = fac_v
            m.inputs["Fac"].keyframe_insert("default_value", frame=f)


IROSHITEI_HYO = {
    "rainy_blue": {
        "tint": (0.86, 0.92, 1.05),
        "rim_color": (0.52, 0.80, 1.00),
        "rim_strength": 0.52,
        "rim_uv_dx": 0.0085,
        "shock_shadow": (0.24, 0.32, 0.56),
        "angry_shadow": (0.30, 0.22, 0.36),
    },
    "dramatic_rim": {
        "tint": (0.90, 0.90, 0.99),
        "rim_color": (0.76, 0.86, 1.00),
        "rim_strength": 0.62,
        "rim_uv_dx": 0.0095,
        "shock_shadow": (0.25, 0.30, 0.54),
        "angry_shadow": (0.34, 0.20, 0.28),
    },
    "golden_bokeh": {
        "tint": (1.04, 0.97, 0.90),
        "rim_color": (1.00, 0.88, 0.62),
        "rim_strength": 0.48,
        "rim_uv_dx": -0.0085,
        "shock_shadow": (0.32, 0.34, 0.54),
        "angry_shadow": (0.38, 0.24, 0.28),
    },
    "morning_sun": {
        "tint": (1.02, 1.00, 0.96),
        "rim_color": (1.00, 0.96, 0.82),
        "rim_strength": 0.45,
        "rim_uv_dx": -0.0085,
        "shock_shadow": (0.32, 0.36, 0.56),
        "angry_shadow": (0.36, 0.24, 0.30),
    },
    "cold_glamour": {
        "tint": (0.93, 0.96, 1.03),
        "rim_color": (0.72, 0.88, 1.00),
        "rim_strength": 0.48,
        "rim_uv_dx": 0.0085,
        "shock_shadow": (0.26, 0.32, 0.56),
        "angry_shadow": (0.34, 0.22, 0.32),
    },
    "warm_tension": {
        "tint": (1.02, 0.94, 0.89),
        "rim_color": (1.00, 0.78, 0.55),
        "rim_strength": 0.50,
        "rim_uv_dx": -0.0085,
        "shock_shadow": (0.30, 0.28, 0.48),
        "angry_shadow": (0.38, 0.19, 0.22),
    },
    "luxury_night": {
        "tint": (0.91, 0.94, 1.03),
        "rim_color": (0.64, 0.82, 1.00),
        "rim_strength": 0.52,
        "rim_uv_dx": 0.0085,
        "shock_shadow": (0.26, 0.31, 0.55),
        "angry_shadow": (0.32, 0.21, 0.32),
    },
    "soft_interior": {
        "tint": (1.00, 0.99, 0.98),
        "rim_color": (0.96, 0.96, 1.00),
        "rim_strength": 0.34,
        "rim_uv_dx": 0.0075,
        "shock_shadow": (0.30, 0.34, 0.55),
        "angry_shadow": (0.36, 0.23, 0.29),
    },
}


def _get_iroshitei(mood: str) -> dict:
    table = dict(IROSHITEI_HYO)
    table.update(PROJ_CFG.get("lighting_moods", {}))
    return table.get(mood, table["luxury_night"])


def _build_satsuei_rim_and_tint_output(nt, base_col_sock, base_alp_sock, ref_img, iro_cfg: dict):
    tint_mix = nt.nodes.new("ShaderNodeMix")
    tint_mix.data_type = 'RGBA'
    tint_mix.blend_type = 'MULTIPLY'
    tint_mix.inputs["Factor"].default_value = 1.0
    t_r, t_g, t_b = iro_cfg["tint"]
    tint_mix.inputs["B"].default_value = (t_r, t_g, t_b, 1.0)
    nt.links.new(base_col_sock, tint_mix.inputs["A"])

    tex_coord = nt.nodes.new("ShaderNodeTexCoord")
    mapping = nt.nodes.new("ShaderNodeMapping")
    mapping.inputs["Location"].default_value = (iro_cfg["rim_uv_dx"], 0.0, 0.0)
    nt.links.new(tex_coord.outputs["UV"], mapping.inputs["Vector"])

    rim_tex = nt.nodes.new("ShaderNodeTexImage")
    rim_tex.image = ref_img
    rim_tex.extension = 'CLIP'
    nt.links.new(mapping.outputs["Vector"], rim_tex.inputs["Vector"])

    sub_a = nt.nodes.new("ShaderNodeMath")
    sub_a.operation = 'SUBTRACT'
    sub_a.use_clamp = True
    nt.links.new(base_alp_sock, sub_a.inputs[0])
    nt.links.new(rim_tex.outputs["Alpha"], sub_a.inputs[1])

    mul_a = nt.nodes.new("ShaderNodeMath")
    mul_a.operation = 'MULTIPLY'
    mul_a.use_clamp = True
    nt.links.new(sub_a.outputs["Value"], mul_a.inputs[0])
    nt.links.new(base_alp_sock, mul_a.inputs[1])

    mul_str = nt.nodes.new("ShaderNodeMath")
    mul_str.operation = 'MULTIPLY'
    mul_str.use_clamp = True
    mul_str.inputs[1].default_value = iro_cfg["rim_strength"]
    nt.links.new(mul_a.outputs["Value"], mul_str.inputs[0])

    rim_add = nt.nodes.new("ShaderNodeMix")
    rim_add.data_type = 'RGBA'
    rim_add.blend_type = 'SCREEN'
    r_r, r_g, r_b = iro_cfg["rim_color"]
    rim_add.inputs["B"].default_value = (r_r, r_g, r_b, 1.0)
    nt.links.new(mul_str.outputs["Value"], rim_add.inputs["Factor"])
    nt.links.new(tint_mix.outputs["Result"], rim_add.inputs["A"])
    return rim_add.outputs["Result"]


def make_iroshitei_plane(name, img_path, w, h, iro_cfg, loc=(0, 0, 0), pivot_uv=(0.5, 0.5)):
    mesh = bpy.data.meshes.new(name + "_M")
    obj = bpy.data.objects.new(name, mesh)
    bpy.context.scene.collection.objects.link(obj)
    obj.location = loc

    px, pz = pivot_uv
    x0, x1 = -px * w, (1.0 - px) * w
    z0, z1 = -pz * h, (1.0 - pz) * h
    bm = bmesh.new()
    v0, v1, v2, v3 = bm.verts.new((x0, 0, z0)), bm.verts.new((x1, 0, z0)), bm.verts.new((x1, 0, z1)), bm.verts.new((x0, 0, z1))
    face = bm.faces.new((v0, v1, v2, v3))
    uv_l = bm.loops.layers.uv.new("UVMap")
    for loop, uv in zip(face.loops, [(0, 0), (1, 0), (1, 1), (0, 1)]):
        loop[uv_l].uv = uv
    bm.to_mesh(mesh)
    bm.free()

    mat = bpy.data.materials.new(name + "_Mat")
    mat.use_nodes = True
    if hasattr(mat, "surface_render_method"):
        mat.surface_render_method = 'BLENDED'
    nt = mat.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    mix = nt.nodes.new("ShaderNodeMixShader")
    tr  = nt.nodes.new("ShaderNodeBsdfTransparent")
    em  = nt.nodes.new("ShaderNodeEmission")
    tex = nt.nodes.new("ShaderNodeTexImage")
    img_db = bpy.data.images.load(os.path.abspath(img_path))
    tex.image = img_db
    tex.extension = 'CLIP'

    styled_col = _build_satsuei_rim_and_tint_output(nt, tex.outputs["Color"], tex.outputs["Alpha"], img_db, iro_cfg)
    nt.links.new(styled_col, em.inputs["Color"])
    nt.links.new(tex.outputs["Alpha"], mix.inputs["Fac"])
    nt.links.new(tr.outputs["BSDF"], mix.inputs[1])
    nt.links.new(em.outputs["Emission"], mix.inputs[2])
    nt.links.new(mix.outputs["Shader"], out.inputs["Surface"])
    obj.data.materials.append(mat)
    return obj


def make_iroshitei_head(name, cid, state_files, w, h, neck_uv, parent_torso, iro_cfg, eye_uv_cfg=None):
    mesh = bpy.data.meshes.new(name + "_M")
    obj = bpy.data.objects.new(name, mesh)
    bpy.context.scene.collection.objects.link(obj)

    px, pz = neck_uv
    obj.parent = parent_torso
    obj.location = ((px - 0.5) * w, -0.02, (pz - 0.15) * h)

    x0, x1 = -px * w, (1.0 - px) * w
    z0, z1 = -pz * h, (1.0 - pz) * h
    bm = bmesh.new()
    v0, v1, v2, v3 = bm.verts.new((x0, 0, z0)), bm.verts.new((x1, 0, z0)), bm.verts.new((x1, 0, z1)), bm.verts.new((x0, 0, z1))
    face = bm.faces.new((v0, v1, v2, v3))
    uv_l = bm.loops.layers.uv.new("UVMap")
    for loop, uv in zip(face.loops, [(0, 0), (1, 0), (1, 1), (0, 1)]):
        loop[uv_l].uv = uv
    bm.to_mesh(mesh)
    bm.free()

    mat = bpy.data.materials.new(name + "_ShadowHead_Mat")
    mat.use_nodes = True
    if hasattr(mat, "surface_render_method"):
        mat.surface_render_method = 'BLENDED'
    nt = mat.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    tr  = nt.nodes.new("ShaderNodeBsdfTransparent")
    fmix = nt.nodes.new("ShaderNodeMixShader")

    keys = list(state_files.keys())
    if "neutral" in keys:
        keys = ["neutral"] + [k for k in keys if k != "neutral"]
    tnodes = {}
    for k, path in state_files.items():
        tn = nt.nodes.new("ShaderNodeTexImage")
        tn.image = bpy.data.images.load(os.path.abspath(path))
        tn.extension = 'CLIP'
        tnodes[k] = tn

    cur_col = tnodes[keys[0]].outputs["Color"]
    cur_alp = tnodes[keys[0]].outputs["Alpha"]
    facs = {}
    for k in keys[1:]:
        cm = nt.nodes.new("ShaderNodeMix")
        cm.data_type = 'RGBA'
        cm.inputs["Factor"].default_value = 0.0
        nt.links.new(cur_col, cm.inputs["A"])
        nt.links.new(tnodes[k].outputs["Color"], cm.inputs["B"])
        cur_col = cm.outputs["Result"]

        am = nt.nodes.new("ShaderNodeMix")
        am.data_type = 'FLOAT'
        am.inputs["Factor"].default_value = 0.0
        nt.links.new(cur_alp, am.inputs["A"])
        nt.links.new(tnodes[k].outputs["Alpha"], am.inputs["B"])
        cur_alp = am.outputs["Result"]
        facs[k] = (cm.inputs["Factor"], am.inputs["Factor"])

    if eye_uv_cfg is None:
        eye_uv_cfg = (neck_uv[0], min(0.88, neck_uv[1] + 0.15), 0.115, 0.055)
    cx_uv, cy_uv, rx_uv, ry_uv = eye_uv_cfg
    tc_sh = nt.nodes.new("ShaderNodeTexCoord")
    mp_sh = nt.nodes.new("ShaderNodeMapping")
    mp_sh.inputs["Location"].default_value = (-cx_uv / rx_uv, -cy_uv / ry_uv, 0.0)
    mp_sh.inputs["Scale"].default_value = (1.0 / rx_uv, 1.0 / ry_uv, 1.0)
    nt.links.new(tc_sh.outputs["UV"], mp_sh.inputs["Vector"])

    grad = nt.nodes.new("ShaderNodeTexGradient")
    grad.gradient_type = 'QUADRATIC_SPHERE'
    nt.links.new(mp_sh.outputs["Vector"], grad.inputs["Vector"])

    sh_gain = nt.nodes.new("ShaderNodeMath")
    sh_gain.operation = 'MULTIPLY'
    sh_gain.name = "DramaticShadowGain"
    sh_gain.inputs[1].default_value = 0.0
    nt.links.new(grad.outputs["Fac"], sh_gain.inputs[0])

    sh_tint = nt.nodes.new("ShaderNodeMix")
    sh_tint.data_type = 'RGBA'
    sh_tint.blend_type = 'MULTIPLY'
    s_r, s_g, s_b = iro_cfg["shock_shadow"]
    sh_tint.inputs["B"].default_value = (s_r, s_g, s_b, 1.0)
    nt.links.new(sh_gain.outputs["Value"], sh_tint.inputs["Factor"])
    nt.links.new(cur_col, sh_tint.inputs["A"])

    styled_head_col = _build_satsuei_rim_and_tint_output(nt, sh_tint.outputs["Result"], cur_alp, tnodes[keys[0]].image, iro_cfg)

    # Chiaroscuro half-face shadow (optional per-shot or per-character split_shadow: left | right)
    sp_tc = nt.nodes.new("ShaderNodeTexCoord")
    sp_sep = nt.nodes.new("ShaderNodeSeparateXYZ")
    nt.links.new(sp_tc.outputs["UV"], sp_sep.inputs["Vector"])

    sp_ramp = nt.nodes.new("ShaderNodeValToRGB")
    sp_ramp.color_ramp.elements[0].position = 0.48
    sp_ramp.color_ramp.elements[0].color = (1.0, 1.0, 1.0, 1.0)
    sp_ramp.color_ramp.elements[1].position = 0.52
    sp_ramp.color_ramp.elements[1].color = (0.0, 0.0, 0.0, 1.0)
    nt.links.new(sp_sep.outputs["X"], sp_ramp.inputs["Fac"])

    sp_dir = nt.nodes.new("ShaderNodeMath")
    sp_dir.operation = 'SUBTRACT'
    sp_dir.name = "SplitShadowFlip"
    sp_dir.inputs[0].default_value = 0.0
    nt.links.new(sp_ramp.outputs["Color"], sp_dir.inputs[1])

    sp_abs = nt.nodes.new("ShaderNodeMath")
    sp_abs.operation = 'ABSOLUTE'
    nt.links.new(sp_dir.outputs["Value"], sp_abs.inputs[0])

    sp_gain = nt.nodes.new("ShaderNodeMath")
    sp_gain.operation = 'MULTIPLY'
    sp_gain.name = "SplitShadowGain"
    sp_gain.inputs[1].default_value = 0.0
    nt.links.new(sp_abs.outputs["Value"], sp_gain.inputs[0])

    sp_tint = nt.nodes.new("ShaderNodeMix")
    sp_tint.data_type = 'RGBA'
    sp_tint.blend_type = 'MULTIPLY'
    sp_tint.inputs["B"].default_value = (0.28, 0.30, 0.38, 1.0)
    nt.links.new(sp_gain.outputs["Value"], sp_tint.inputs["Factor"])
    nt.links.new(styled_head_col, sp_tint.inputs["A"])

    em = nt.nodes.new("ShaderNodeEmission")
    nt.links.new(sp_tint.outputs["Result"], em.inputs["Color"])
    nt.links.new(cur_alp, fmix.inputs["Fac"])
    nt.links.new(tr.outputs["BSDF"], fmix.inputs[1])
    nt.links.new(em.outputs["Emission"], fmix.inputs[2])
    nt.links.new(fmix.outputs["Shader"], out.inputs["Surface"])
    obj.data.materials.append(mat)
    return obj, facs, keys[0], sh_gain.inputs[1], sh_tint.inputs["B"], sp_gain.inputs[1], sp_dir.inputs[0]


def set_head_state(facs, active_state, frame):
    for k, (cf, af) in facs.items():
        v = 1.0 if k == active_state else 0.0
        cf.default_value = v
        af.default_value = v
        cf.keyframe_insert("default_value", frame=frame)
        af.keyframe_insert("default_value", frame=frame)


# Canonical 2D Grease Pencil mouth shape parameters: (half_width, open_height, lip_curve_sad, roundness)
_GP_MOUTH_PARAMS = {
    "closed":  (0.030, 0.0012, -0.0022, 0.0),
    "mid":     (0.027, 0.0095, -0.0010, 0.25),
    "open":    (0.029, 0.0195,  0.0000, 0.55),
    "round_o": (0.017, 0.0155,  0.0000, 0.95),
    "wide_e":  (0.036, 0.0080,  0.0010, 0.15),
}


def _eval_gp_mouth_strokes(params: tuple, scale_x: float = 1.0) -> tuple:
    """Builds 3 lightweight vector strokes (cavity_fill, lip_stroke, center_line) from interpolated mouth params."""
    hw, oh, sad, rnd = params
    hw *= scale_x
    # 12-point closed loop for mouth cavity + lip contour
    n_pts = 12
    cavity_pts = []
    for i in range(n_pts):
        ang = 2.0 * math.pi * i / n_pts
        x = hw * math.cos(ang)
        # Upper vs lower lip curve
        s = math.sin(ang)
        if s >= 0:
            z = oh * s + sad * (1.0 - (x / max(1e-4, hw)) ** 2)
        else:
            z = oh * s * (1.0 + 0.18 * rnd)
        cavity_pts.append((x, 0.0, z))
    # Upper & lower outer lip contour
    upper_pts = [(-hw * 1.08, 0.0, sad * 0.5), (-hw * 0.45, 0.0, oh * 0.85 + 0.003), (0.0, 0.0, oh * 0.72 + 0.002), (hw * 0.45, 0.0, oh * 0.85 + 0.003), (hw * 1.08, 0.0, sad * 0.5)]
    lower_pts = [(-hw * 0.92, 0.0, -oh * 0.55 - 0.002), (-hw * 0.35, 0.0, -oh * 1.05 - 0.004), (0.0, 0.0, -oh * 1.12 - 0.004), (hw * 0.35, 0.0, -oh * 1.05 - 0.004), (hw * 0.92, 0.0, -oh * 0.55 - 0.002)]
    return cavity_pts, upper_pts, lower_pts


_GP_MOUTH_PROFILES = {
    "elena": {
        "front_uv": (0.5011, 0.7510),
        "3q_uv": (0.5670, 0.8317),
        "lip_color": (0.65, 0.04, 0.08, 1.0),
        "cavity_color": (0.18, 0.03, 0.06, 1.0),
        "hw_scale": 0.92,
        "up_rad": (0.0020, 0.0011),
        "lo_rad": (0.0022, 0.0012),
        "single_line_closed": False,
    },
    "kael": {
        "front_uv": (0.5050, 0.7767),
        "3q_uv": (0.5346, 0.8225),
        "lip_color": (0.06, 0.03, 0.03, 1.0),
        "cavity_color": (0.30, 0.08, 0.10, 1.0),
        "hw_scale": 1.18,
        "up_rad": (0.0019, 0.0012),
        "lo_rad": (0.0016, 0.0010),
        "single_line_closed": True,
    },
}


def create_gp_mouth_rig(cid: str, head_obj, sp: dict, is_3q: bool):
    """Creates a lightweight Grease Pencil mouth object parented to the character head."""
    gp = bpy.data.grease_pencils.new(f"{cid}_MouthGP")
    obj = bpy.data.objects.new(f"{cid}_GPMouth", gp)
    bpy.context.scene.collection.objects.link(obj)
    obj.parent = head_obj

    prof_key = "elena" if cid.startswith("elena") else cid
    prof = _GP_MOUTH_PROFILES.get(prof_key, _GP_MOUTH_PROFILES["kael"])

    # Exact UV offset from neck_uv pivot to mouth center
    neck_u, neck_v = sp["neck_uv"]
    if is_3q:
        mouth_u, mouth_v = prof["3q_uv"]
        scale_x = 0.74 * prof["hw_scale"]
    else:
        mouth_u, mouth_v = prof["front_uv"]
        scale_x = prof["hw_scale"]
    obj.location = ((mouth_u - neck_u) * sp["w"], -0.015, (mouth_v - neck_v) * sp["h"])

    # 0: MouthCavity (fill), 1: LipColor (lipstick or dark anime ink), 2: Teeth, 3: Tongue
    m_cav = bpy.data.materials.new(f"{cid}_GPCavity")
    bpy.data.materials.create_gpencil_data(m_cav)
    m_cav.grease_pencil.show_stroke = False
    m_cav.grease_pencil.show_fill = True
    m_cav.grease_pencil.fill_color = prof["cavity_color"]
    gp.materials.append(m_cav)

    m_lip = bpy.data.materials.new(f"{cid}_GPLip")
    bpy.data.materials.create_gpencil_data(m_lip)
    m_lip.grease_pencil.show_stroke = True
    m_lip.grease_pencil.color = prof["lip_color"]
    gp.materials.append(m_lip)

    m_teeth = bpy.data.materials.new(f"{cid}_GPTeeth")
    bpy.data.materials.create_gpencil_data(m_teeth)
    m_teeth.grease_pencil.show_stroke = True
    m_teeth.grease_pencil.color = (0.95, 0.94, 0.92, 1.0)
    gp.materials.append(m_teeth)

    m_tongue = bpy.data.materials.new(f"{cid}_GPTongue")
    bpy.data.materials.create_gpencil_data(m_tongue)
    m_tongue.grease_pencil.show_stroke = True
    m_tongue.grease_pencil.color = (0.76, 0.34, 0.38, 1.0)
    gp.materials.append(m_tongue)

    lyr = gp.layers.new("Mouth", set_active=True)
    if hasattr(lyr, "use_lights"):
        lyr.use_lights = False
    return {"obj": obj, "layer": lyr, "scale_x": scale_x, "prof": prof}


def set_gp_mouth_frame(gp_rig: dict, frame: int, params: tuple):
    """Writes interpolated Grease Pencil mouth strokes for a given frame."""
    lyr = gp_rig["layer"]
    prof = gp_rig["prof"]
    frm = lyr.frames.new(frame)
    cav_pts, up_pts, lo_pts = _eval_gp_mouth_strokes(params, scale_x=gp_rig["scale_x"])
    is_closed_line = prof["single_line_closed"] and (params[1] <= 0.0025)
    if is_closed_line:
        frm.drawing.add_strokes([len(up_pts)])
        st1 = frm.drawing.strokes[0]
        st1.material_index = 1
        for i, co in enumerate(up_pts):
            st1.points[i].position = co
            st1.points[i].radius = prof["up_rad"][0] if 1 <= i <= 3 else prof["up_rad"][1]
        return

    hw, oh, _, _ = params
    hw_s = hw * gp_rig["scale_x"]
    show_teeth = oh > 0.0065
    show_tongue = oh > 0.0095

    stroke_counts = [len(cav_pts)]
    if show_teeth:
        stroke_counts.append(3)
    if show_tongue:
        stroke_counts.append(3)
    stroke_counts.extend([len(up_pts), len(lo_pts)])

    frm.drawing.add_strokes(stroke_counts)
    idx_s = 0
    # Stroke 0: dark interior cavity
    st0 = frm.drawing.strokes[idx_s]
    idx_s += 1
    st0.material_index = 0
    if hasattr(st0, "cyclic"):
        st0.cyclic = True
    for i, co in enumerate(cav_pts):
        st0.points[i].position = co
        st0.points[i].radius = 0.001

    # Optional subtle upper teeth
    if show_teeth:
        st_t = frm.drawing.strokes[idx_s]
        idx_s += 1
        st_t.material_index = 2
        t_pts = [(-hw_s * 0.56, -0.001, oh * 0.42), (0.0, -0.001, oh * 0.48), (hw_s * 0.56, -0.001, oh * 0.42)]
        for i, co in enumerate(t_pts):
            st_t.points[i].position = co
            st_t.points[i].radius = 0.0022

    # Optional subtle tongue highlight
    if show_tongue:
        st_g = frm.drawing.strokes[idx_s]
        idx_s += 1
        st_g.material_index = 3
        g_pts = [(-hw_s * 0.40, -0.001, -oh * 0.56), (0.0, -0.001, -oh * 0.48), (hw_s * 0.40, -0.001, -oh * 0.56)]
        for i, co in enumerate(g_pts):
            st_g.points[i].position = co
            st_g.points[i].radius = 0.0028

    # Upper lip
    st1 = frm.drawing.strokes[idx_s]
    idx_s += 1
    st1.material_index = 1
    for i, co in enumerate(up_pts):
        st1.points[i].position = co
        st1.points[i].radius = prof["up_rad"][0] if 1 <= i <= 3 else prof["up_rad"][1]
    # Lower lip
    st2 = frm.drawing.strokes[idx_s]
    st2.material_index = 1
    for i, co in enumerate(lo_pts):
        st2.points[i].position = co
        st2.points[i].radius = prof["lo_rad"][0] if 1 <= i <= 3 else prof["lo_rad"][1]


def spawn_studio_char(cid: str, x: float, z: float, iro_cfg: dict, y: float = 0.0, arm_prop=None, facing: str = "front"):
    sp = CHAR_SPECS[cid]
    base_torso = sp.get("torso_path") or os.path.join(V3_DIR, f"{cid}_torso.png")
    prefix = os.path.splitext(os.path.basename(base_torso))[0]
    if prefix.endswith("_torso"):
        prefix = prefix[:-6]

    use_3q = False
    torso_path = base_torso
    states_map = sp["states"]
    if facing in ("left", "right"):
        t3q = os.path.join(V3_DIR, f"{prefix}_3q_torso.png")
        h3q_neu = os.path.join(V3_DIR, f"{prefix}_3q_head_neutral.png")
        if os.path.exists(t3q) and os.path.exists(h3q_neu):
            use_3q = True
            torso_path = t3q
            states_map = {}
            for st_name in ["neutral", "half_blink", "blink", "mid", "open", "round", "wide"]:
                cand = os.path.join(V3_DIR, f"{prefix}_3q_head_{st_name}.png")
                if os.path.exists(cand):
                    states_map[st_name] = cand

    torso = make_iroshitei_plane(
        f"{cid}_Torso", torso_path,
        sp["w"], sp["h"], iro_cfg, loc=(x, y, z), pivot_uv=(0.5, 0.15)
    )
    if use_3q and facing == "left":
        torso.scale = (-1.0, 1.0, 1.0)
    arm_obj = None
    if arm_prop:
        ap = os.path.join(V3_DIR, arm_prop)
        if os.path.exists(ap):
            is_left_side_char = float(sp.get("default_sign", -1.0)) > 0
            puv = (0.18, 0.18) if (is_left_side_char and "deed" not in arm_prop) else (0.82, 0.18)
            arm_obj = make_iroshitei_plane(
                f"{cid}_ArmProp", ap, sp["w"] * 0.65, sp["h"] * 0.45, iro_cfg,
                loc=((puv[0] - 0.5) * sp["w"], -0.04, (puv[1] - 0.15) * sp["h"]), pivot_uv=puv
            )
            arm_obj.parent = torso
    head, facs, base_st, sh_gain_sock, sh_col_sock, sp_gain_sock, sp_flip_sock = make_iroshitei_head(
        f"{cid}_Head", cid, states_map, sp["w"], sp["h"], sp["neck_uv"],
        torso, iro_cfg, eye_uv_cfg=sp.get("eye_shadow_uv")
    )
    gp_mouth = None
    ml_cand = os.path.join(V3_DIR, f"{prefix}_{'3q_' if use_3q else ''}head_mouthless.png")
    if os.path.exists(ml_cand):
        # Swap neutral face plate to clean mouthless texture and attach Grease Pencil mouth rig
        ml_states = dict(states_map)
        ml_states["neutral"] = ml_cand
        bpy.data.objects.remove(head, do_unlink=True)
        head, facs, base_st, sh_gain_sock, sh_col_sock, sp_gain_sock, sp_flip_sock = make_iroshitei_head(
            f"{cid}_Head", cid, ml_states, sp["w"], sp["h"], sp["neck_uv"],
            torso, iro_cfg, eye_uv_cfg=sp.get("eye_shadow_uv")
        )
        gp_mouth = create_gp_mouth_rig(cid, head, sp, is_3q=use_3q)
    return torso, head, arm_obj, facs, base_st, sh_gain_sock, sh_col_sock, sp_gain_sock, sp_flip_sock, gp_mouth


def compute_camera_rig(shot: dict, lens_mm: float = 50.0) -> tuple:
    if isinstance(shot.get("cam0"), (list, tuple)) and isinstance(shot.get("cam1"), (list, tuple)):
        return list(shot["cam0"]), list(shot["cam1"])
    if isinstance(shot.get("cam0"), (list, tuple)):
        c0 = list(shot["cam0"])
        return c0, list(c0)

    cs = shot.get("camera_style", "medium_shot")
    chars = shot.get("characters_in_frame", {})
    mid = chars.get("midground", [])
    fg_tag = chars.get("foreground", "none")

    lens_scale = lens_mm / 50.0
    ch_ratio = float(CANVAS_SPEC.get("height", 1080)) / max(1.0, float(CANVAS_SPEC.get("width", 1920)))
    wide_y_mult = 1.14 if ch_ratio < 0.5 else 1.0
    z_off = float(shot.get("camera_z_offset", 0.0))
    y_off = float(shot.get("camera_y_offset", 0.0))

    base_y = -4.25 * lens_scale * wide_y_mult + y_off
    cu_y = -3.80 * lens_scale * wide_y_mult + y_off

    if cs == "establishing_wide":
        return [0.0, -4.65 * lens_scale + y_off, 1.32 + z_off], [0.0, -4.35 * lens_scale + y_off, 1.28 + z_off]

    if cs == "two_shot" and len(mid) == 2:
        return [0.0, base_y, 1.36 + z_off], [0.0, base_y + 0.14 * lens_scale, 1.36 + z_off]

    if cs in ("medium_shot", "establishing_medium"):
        return [0.0, base_y + 0.08 * lens_scale, 1.36 + z_off], [0.0, base_y + 0.22 * lens_scale, 1.37 + z_off]

    if cs == "over_the_shoulder" and len(mid) == 1:
        c0 = mid[0]
        s0 = float(CHAR_SPECS.get(c0, {}).get("default_sign", -1.0))
        if s0 > 0 and fg_tag != f"ots_{c0}_left":
            x_cam = -0.34
        else:
            x_cam = 0.34
        return [x_cam, cu_y - 0.06 * lens_scale, 1.42 + z_off], [x_cam, cu_y + 0.06 * lens_scale, 1.43 + z_off]

    if len(mid) == 1:
        c0 = mid[0]
        s0 = float(CHAR_SPECS.get(c0, {}).get("default_sign", -1.0))
        sp = CHAR_SPECS.get(c0, {"w": 1.50, "h": 2.76, "neck_uv": (0.50, 0.28)})
        face_x_off = (sp["neck_uv"][0] - 0.5) * sp["w"] * 0.7
        if cs in ("close_up", "intense_push", "reaction_cut", "extreme_close_up"):
            cx = (0.35 if s0 > 0 else -0.35) + face_x_off
            y0 = (-2.68 if cs == "extreme_close_up" else (-3.10 if cs == "intense_push" else -3.38)) * lens_scale * wide_y_mult + y_off
            y1 = (-2.42 if cs == "extreme_close_up" else (-2.68 if cs == "intense_push" else -3.14)) * lens_scale * wide_y_mult + y_off
            return [cx, y0, 1.54 + z_off], [cx, y1, 1.56 + z_off]
        return [0.28 if s0 > 0 else -0.28, base_y, 1.40 + z_off], [0.28 if s0 > 0 else -0.28, base_y + 0.16 * lens_scale, 1.41 + z_off]

    return [0.0, -4.35 * lens_scale + y_off, 1.35 + z_off], [0.0, -4.15 * lens_scale + y_off, 1.35 + z_off]


def add_foreground_bokeh_and_dust(cm_x: float, cm_y: float, cm_z: float, lens_scale: float, iro_cfg: dict, tf: int, seed: int = 1):
    rng = random.Random(100 + seed)
    r, g, b = iro_cfg["rim_color"]
    mat = bpy.data.materials.new("Mat_BokehOrb")
    mat.use_nodes = True
    if hasattr(mat, "surface_render_method"):
        mat.surface_render_method = 'BLENDED'
    nt = mat.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    mix = nt.nodes.new("ShaderNodeMixShader")
    tr  = nt.nodes.new("ShaderNodeBsdfTransparent")
    em  = nt.nodes.new("ShaderNodeEmission")
    em.inputs["Color"].default_value = (min(1.0, r * 0.9 + 0.1), min(1.0, g * 0.9 + 0.1), min(1.0, b * 0.9 + 0.1), 1.0)
    em.inputs["Strength"].default_value = 1.4

    tc = nt.nodes.new("ShaderNodeTexCoord")
    mp = nt.nodes.new("ShaderNodeMapping")
    mp.inputs["Location"].default_value = (-1.0, -1.0, 0.0)
    mp.inputs["Scale"].default_value = (2.0, 2.0, 1.0)
    nt.links.new(tc.outputs["UV"], mp.inputs["Vector"])

    grad = nt.nodes.new("ShaderNodeTexGradient")
    grad.gradient_type = 'QUADRATIC_SPHERE'
    nt.links.new(mp.outputs["Vector"], grad.inputs["Vector"])

    mul_a = nt.nodes.new("ShaderNodeMath")
    mul_a.operation = 'MULTIPLY'
    mul_a.inputs[1].default_value = 0.24
    nt.links.new(grad.outputs["Fac"], mul_a.inputs[0])

    nt.links.new(mul_a.outputs["Value"], mix.inputs["Fac"])
    nt.links.new(tr.outputs["BSDF"], mix.inputs[1])
    nt.links.new(em.outputs["Emission"], mix.inputs[2])
    nt.links.new(mix.outputs["Shader"], out.inputs["Surface"])

    fg_y = cm_y + 3.8 * lens_scale
    for k in range(5):
        ox0 = cm_x + rng.uniform(-2.1, 2.1)
        oz0 = cm_z + rng.uniform(-0.8, 1.1)
        oy = fg_y + rng.uniform(-0.25, 0.45)
        sz = rng.uniform(0.055, 0.145)
        bpy.ops.mesh.primitive_plane_add(size=1.0, location=(ox0, oy, oz0), rotation=(math.radians(90), 0, 0))
        orb = bpy.context.active_object
        orb.name = f"FG_BokehOrb_{k}"
        orb.scale = (sz, sz, 1.0)
        orb.data.materials.append(mat)
        dx = rng.uniform(-0.07, 0.07)
        dz = rng.uniform(0.04, 0.11)
        for f in range(1, tf + 1, 2):
            p = (f - 1) / max(1, tf - 1)
            orb.location = (ox0 + dx * p, oy, oz0 + dz * p)
            orb.keyframe_insert("location", frame=f)


def add_dynamic_lightning_gp(tf: int, flash_frame: int = 15, duration_frames: int = 4, cm_x: float = 0.0, cm_y: float = -4.5, cm_z: float = 1.45, fg_y: float = -0.3):
    """Lightweight Blender 5.3 Grease Pencil vector lightning + 3-4 frame exposure flash (no noise/physics)."""
    gp = bpy.data.grease_pencils.new("DynamicLightningGP")
    obj = bpy.data.objects.new("BG_DynamicLightning", gp)
    bpy.context.scene.collection.objects.link(obj)

    mat = bpy.data.materials.new("LightningGPMat")
    bpy.data.materials.create_gpencil_data(mat)
    mat.grease_pencil.show_stroke = True
    mat.grease_pencil.color = (0.92, 0.97, 1.0, 1.0)
    gp.materials.append(mat)

    lyr = gp.layers.new("Bolt", set_active=True)
    if hasattr(lyr, "use_lights"):
        lyr.use_lights = False
    frm = lyr.frames.new(1)
    # Jagged bolt + 2 branches placed in sky plane behind characters (y=4.2)
    strokes_pts = [
        [(2.6, 4.2, 3.6), (2.35, 4.2, 2.95), (2.55, 4.2, 2.45), (2.15, 4.2, 1.85), (2.32, 4.2, 1.35), (2.05, 4.2, 0.90)],
        [(2.35, 4.2, 2.95), (1.95, 4.2, 2.50), (1.80, 4.2, 2.15)],
        [(2.55, 4.2, 2.45), (2.85, 4.2, 2.05), (2.95, 4.2, 1.75)],
    ]
    frm.drawing.add_strokes([len(p) for p in strokes_pts])
    for s_idx, pts in enumerate(strokes_pts):
        st = frm.drawing.strokes[s_idx]
        st.material_index = 0
        for i, co in enumerate(pts):
            st.points[i].position = co
            st.points[i].radius = 0.025 if s_idx == 0 else 0.014

    end_f = flash_frame + max(2, duration_frames) - 1
    vs = bpy.context.scene.view_settings
    for f in range(1, tf + 1, 2):
        is_on = (flash_frame <= f <= end_f)
        obj.hide_render = not is_on
        obj.keyframe_insert("hide_render", frame=f)
        # Clean zero-noise scene illumination flash via view_settings.exposure
        if f == flash_frame or f == flash_frame + 1:
            vs.exposure = 1.25
        elif flash_frame < f <= end_f:
            vs.exposure = 0.55
        else:
            vs.exposure = 0.0
        vs.keyframe_insert("exposure", frame=f)


def _render_configured_insert(loc_preset: str, tf: int, shot: dict = None) -> tuple | None:
    """Renders any configured or auto-discovered insert shot cleanly."""
    icfg = PROJ_CFG.get("inserts", {}).get(loc_preset)
    if icfg and icfg.get("layers"):
        bg_path = os.path.join(V6_DIR, icfg["bg_image"]) if not os.path.isabs(icfg["bg_image"]) else icfg["bg_image"]
        make_plane("BG_InsertBase", bg_path, 5.2, 2.95, loc=(0.0, 2.0, 0.25))
        mode = icfg.get("anim_mode", "layers")
        imp_f = int(icfg.get("impact_frame", 9))

        for lidx, lyr in enumerate(icfg["layers"]):
            lp = os.path.join(V6_DIR, lyr["image"]) if not os.path.isabs(lyr["image"]) else lyr["image"]
            lw, lh = float(lyr.get("w", 2.4)), float(lyr.get("h", 1.5))
            ly = float(lyr.get("y", 0.3))
            lz0 = float(lyr.get("z0", lyr.get("z", 0.3)))
            lz1 = float(lyr.get("z1", lz0))
            lx0 = float(lyr.get("x0", 0.0))
            lx1 = float(lyr.get("x1", lx0))
            rot0 = float(lyr.get("rot0", 0.0))
            rot1 = float(lyr.get("rot1", rot0))
            lname = lyr.get("name", f"Rig_Layer_{lidx}")
            obj = make_plane(lname, lp, lw, lh, loc=(lx0, ly, lz0))

            if mode == "drop_impact":
                is_base_prop = lyr.get("role") == "base_prop" or lidx == 0
                for f in range(1, tf + 1, 2):
                    if is_base_prop:
                        if f < imp_f:
                            obj.location = (lx0, ly, lz0 + 0.03 * math.sin(f * 0.7))
                        else:
                            bounce = math.exp(-0.28 * (f - imp_f)) * 0.045 * math.sin((f - imp_f) * 1.8)
                            obj.location = (lx0, ly, lz1 + bounce)
                    else:
                        if f < imp_f:
                            p = _smoothstep(1.0, float(imp_f), float(f))
                            obj.location = (lx0 + (lx1 - lx0) * p, ly, lz0 + (lz1 - lz0) * p)
                            obj.rotation_euler = (0.0, math.radians(rot0 + (rot1 - rot0) * p), 0.0)
                        else:
                            bounce = math.exp(-0.30 * (f - imp_f)) * 0.055 * math.sin((f - imp_f) * 2.1)
                            obj.location = (lx1, ly, lz1 + bounce)
                            obj.rotation_euler = (0.0, math.radians(rot1), 0.0)
                    obj.keyframe_insert("location", frame=f)
                    obj.keyframe_insert("rotation_euler", frame=f)
            elif mode == "burst_reveal":
                hide_on_impact = bool(lyr.get("hide_after_impact", False))
                drift_on_impact = bool(lyr.get("drift_after_impact", False))
                for f in range(1, tf + 1, 2):
                    if hide_on_impact:
                        if f < imp_f:
                            p = (f - 1) / max(1, imp_f - 1)
                            obj.location = (lx0, ly, lz0 - (lz0 - lz1) * (p * p))
                            obj.rotation_euler = (0.0, math.radians(22.0 * p), 0.0)
                        else:
                            obj.location = (lx0, ly, 12.0)
                    else:
                        if f < imp_f:
                            obj.location = (lx0, ly, 12.0)
                        else:
                            p = _smoothstep(float(imp_f), float(min(tf, imp_f + 18)), float(f))
                            obj.location = (lx0, ly, lz0 - 0.14 * p if drift_on_impact else lz0)
                            sc = 0.78 + 0.34 * p
                            obj.scale = (sc, 1.0, sc)
                            obj.keyframe_insert("scale", frame=f)
                    obj.keyframe_insert("location", frame=f)
                    obj.keyframe_insert("rotation_euler", frame=f)
            else:
                for f in range(1, tf + 1, 2):
                    p = _smoothstep(1.0, float(max(2, tf)), float(f))
                    obj.location = (lx0 + (lx1 - lx0) * p, ly, lz0 + (lz1 - lz0) * p)
                    obj.rotation_euler = (0.0, math.radians(rot0 + (rot1 - rot0) * p), 0.0)
                    obj.keyframe_insert("location", frame=f)
                    obj.keyframe_insert("rotation_euler", frame=f)

        return (
            list(icfg.get("cam0", [0.0, -3.55, 0.28])),
            list(icfg.get("cam1", [0.0, -3.28, 0.26])),
            float(icfg.get("lens_mm", 50.0)),
            imp_f,
        )

    # Single-plane insert (configured or auto-discovered from assets/v6_rig/)
    img_path = resolve_insert_asset_path(loc_preset, V6_DIR, PROJ_CFG)
    if img_path and os.path.isfile(img_path):
        ch_ratio = float(CANVAS_SPEC.get("height", 1080)) / max(1.0, float(CANVAS_SPEC.get("width", 1920)))
        default_ps = [4.95, round(4.95 * ch_ratio, 4)]
        pw, ph = (icfg.get("plane_size", default_ps) if icfg else default_ps)
        ploc = tuple(icfg.get("plane_loc", [0.0, 1.5, 0.25]) if icfg else [0.0, 1.5, 0.25])
        make_plane("BG_Insert", img_path, float(pw), float(ph), loc=ploc)
        cam0 = list(shot["cam0"]) if (shot and isinstance(shot.get("cam0"), (list, tuple))) else list(icfg.get("cam0", [0.0, -3.55, 0.26]) if icfg else [0.0, -3.55, 0.26])
        cam1 = list(shot["cam1"]) if (shot and isinstance(shot.get("cam1"), (list, tuple))) else (list(cam0) if (shot and isinstance(shot.get("cam0"), (list, tuple))) else list(icfg.get("cam1", [0.0, -3.22, 0.24]) if icfg else [0.0, -3.22, 0.24]))
        lens_mm = float(shot["lens_mm"]) if (shot and "lens_mm" in shot) else float(icfg.get("lens_mm", 50.0) if icfg else 50.0)
        imp_f = icfg.get("impact_frame") if icfg else None
        return cam0, cam1, lens_mm, imp_f

    return None


def render_shot(shot: dict, idx: int, env: dict, out_root: str):
    clear_scene()
    fps = int(PROJ_CFG.get("fps", 24))
    sid = shot["shot_id"]
    tf = max(12, int(round(shot["duration_sec"] * fps)))
    mood = shot.get("lighting_mood", "luxury_night")
    iro_cfg = _get_iroshitei(mood)

    loc_preset = shot["location_preset"]
    title_path = resolve_title_card_path(loc_preset, V6_DIR, V3_DIR, PROJ_CFG)
    is_title = bool(title_path) or loc_preset.startswith("TITLE_")

    lens_mm = float(shot.get("lens_mm", 50.0))
    if "lens_mm" not in shot:
        cs = shot.get("camera_style", "")
        if cs == "establishing_wide":
            lens_mm = 35.0
        elif cs == "medium_shot":
            lens_mm = 42.0
        elif cs == "two_shot":
            lens_mm = 50.0
        elif cs in ("close_up", "over_the_shoulder", "reaction_cut"):
            lens_mm = 75.0
        elif cs == "intense_push":
            lens_mm = 85.0
        elif cs in ("extreme_close_up", "macro"):
            lens_mm = 110.0

    action_impact_f = None
    insert_res = _render_configured_insert(loc_preset, tf, shot=shot) if (not is_title and not loc_preset.startswith("ENV_")) else None

    ch_ratio = float(CANVAS_SPEC.get("height", 1080)) / max(1.0, float(CANVAS_SPEC.get("width", 1920)))

    if is_title and title_path:
        make_plane("BG_Title", title_path, 4.95, round(4.95 * ch_ratio, 4), loc=(0.0, 1.5, 0.25))
        cam0 = list(shot["cam0"]) if isinstance(shot.get("cam0"), (list, tuple)) else [0.0, -3.45, 0.25]
        cam1 = list(shot["cam1"]) if isinstance(shot.get("cam1"), (list, tuple)) else [0.0, -3.10, 0.25]
        lens_mm = float(shot.get("lens_mm", 50.0))
    elif insert_res is not None:
        cam0, cam1, lens_mm, action_impact_f = insert_res
    else:
        bg_key = shot.get("characters_in_frame", {}).get("background") or loc_preset.lower()
        bg_path = None
        for folder in (ENV_DIR, V6_DIR):
            for stem in (bg_key, loc_preset.lower()):
                for ext in (".png", ".jpg", ".jpeg", ""):
                    cand = os.path.join(folder, f"{stem}{ext}")
                    if os.path.isfile(cand):
                        bg_path = cand
                        break
                if bg_path:
                    break
            if bg_path:
                break
        if bg_path is None:
            bg_path = os.path.join(ENV_DIR, f"{bg_key}.png")
        bg_obj = make_plane("BG_Env", bg_path, 12.2, round(12.2 * ch_ratio, 4), loc=(0.0, 3.2, 1.48))

        bg_sc0 = 1.00
        bg_sc1 = 1.028 if shot.get("camera_style") in ("establishing_wide", "two_shot", "intense_push") else 1.014
        bg_dx = 0.04 if idx % 2 == 0 else -0.04
        for f in range(1, tf + 1, 2):
            p = _smoothstep(0.0, 1.0, (f - 1) / max(1, tf - 1))
            sc = bg_sc0 + (bg_sc1 - bg_sc0) * p
            bg_obj.scale = (sc, 1.0, sc)
            bg_obj.location = (bg_dx * p, 3.2, 1.48)
            bg_obj.keyframe_insert("scale", frame=f)
            bg_obj.keyframe_insert("location", frame=f)

        _add_flash_overlay(shot, tf)
        cam0, cam1 = compute_camera_rig(shot, lens_mm=lens_mm)

        chars = shot.get("characters_in_frame", {})
        mid_chars = chars.get("midground", [])
        fg_tag = chars.get("foreground", "none")

        actors = {}
        cstates = {cs["character"]: cs for cs in shot.get("character_states", [])}
        pos_map = [-0.65, 0.65] if len(mid_chars) == 2 else [0.0]

        for i_c, cid in enumerate(mid_chars):
            if cid not in CHAR_SPECS:
                continue
            cs = cstates.get(cid, {})
            if shot.get("camera_style") == "over_the_shoulder" and len(mid_chars) == 1:
                if "_right" in fg_tag:
                    x_pos = -0.52
                elif "_left" in fg_tag:
                    x_pos = 0.52
                else:
                    s0 = float(CHAR_SPECS[cid].get("default_sign", -1.0))
                    x_pos = -0.65 if (s0 > 0 and fg_tag != f"ots_{cid}_left") else 0.65
            elif len(mid_chars) == 1:
                x_pos = 0.35 if float(CHAR_SPECS[cid].get("default_sign", -1.0)) > 0 else -0.35
            else:
                x_pos = pos_map[i_c]
            y_pos = 0.05 * i_c
            facing = cs.get("facing")
            if not facing:
                if len(mid_chars) >= 2:
                    facing = "right" if x_pos < 0 else "left"
                elif shot.get("camera_style") == "over_the_shoulder" and len(mid_chars) == 1:
                    facing = "right" if x_pos < 0 else "left"
                else:
                    facing = "front"
            torso, head, arm_obj, facs, base_st, sh_gain_sock, sh_col_sock, sp_gain_sock, sp_flip_sock, gp_mouth = spawn_studio_char(
                cid, x_pos, -0.05, iro_cfg, y=y_pos, arm_prop=cs.get("arm_prop"), facing=facing
            )
            actors[cid] = (torso, head, arm_obj, facs, base_st, x_pos, y_pos, cs, sh_gain_sock, sh_col_sock, sp_gain_sock, sp_flip_sock, gp_mouth)

        aref = shot.get("audio_ref", "")
        lid = aref[:-2] if (aref.endswith("_A") or aref.endswith("_B")) else aref
        linfo = env.get(lid, {})
        lvals = linfo.get("vals", [])
        lspk = linfo.get("speaker", "")

        seg_start = 0.0
        seg_end = 1.0
        if aref.endswith("_A"):
            seg_end = float(shot.get("_pause_frac", 0.50))
        elif aref.endswith("_B"):
            seg_start = float(shot.get("_pause_frac", 0.50))

        rng = random.Random(42 + idx)
        blink_centers = []
        if tf >= 36:
            blink_centers.append(rng.randint(14, tf - 14))
        if tf >= 88:
            blink_centers.append(rng.randint(int(tf * 0.65), tf - 10))

        for cid, (torso, head, arm_obj, facs, base_st, x_pos, y_pos, cs, sh_gain_sock, sh_col_sock, sp_gain_sock, sp_flip_sock, gp_mouth) in actors.items():
            speaks = (bool(cs.get("lip_sync", False)) and (lspk == cid or lspk == cid.split("@")[0]))
            emo_start = cs.get("emotion_start", "neutral")
            emo_end = cs.get("emotion_end", emo_start)
            loops = cs.get("micro_loops", ["breathing"])
            lean_dir = cs.get("lean_dir", "none")
            micro_gest = cs.get("micro_gesture", "none")
            phase = rng.uniform(0.0, 3.14)

            split_sh = cs.get("split_shadow") or shot.get("split_shadow", "none")
            if split_sh in ("left", "right"):
                sp_flip_sock.default_value = 0.0 if split_sh == "left" else 1.0
                sp_gain_sock.default_value = 0.72
            else:
                sp_gain_sock.default_value = 0.0

            if "angry" in (emo_start, emo_end) or "cold_glare" in (emo_start, emo_end):
                ar, ag, ab = iro_cfg["angry_shadow"]
                sh_col_sock.default_value = (ar, ag, ab, 1.0)
            sh_w0 = 0.62 if emo_start in ("surprised", "shock", "angry", "cold_glare") else 0.0
            sh_w1 = 0.62 if emo_end in ("surprised", "shock", "angry", "cold_glare") else 0.0

            sp = CHAR_SPECS[cid]
            arm_bx = ((0.18 if float(sp.get("default_sign", -1.0)) > 0 else 0.82) - 0.5) * sp["w"]

            last_mouth_st = base_st
            mouth_hold_until = 0
            cur_gp_params = _GP_MOUTH_PARAMS["closed"]
            lzcr = linfo.get("zcr", [])
            for f in range(1, tf + 1, 2):
                raw_p = (f - 1) / max(1, tf - 1)
                p = _smoothstep(0.0, 1.0, raw_p)
                t_sec = (f - 1) / 24.0
                dx = 0.0
                # Slow natural breathing on Z axis for all characters
                dz = 0.004 * math.sin(t_sec * 1.45 + phase)
                if lean_dir == "in":
                    dx = (-0.09 if x_pos > 0 else 0.09) * p
                elif lean_dir == "back":
                    dx = (0.09 if x_pos > 0 else -0.09) * p
                elif lean_dir == "turn":
                    dx = (-0.06 if x_pos > 0 else 0.06) * math.sin(p * math.pi)
                if "shudder" in loops and p >= 0.4:
                    dx += 0.007 * math.sin(f * 3.8)
                torso_rot_y = 0.6 * math.sin(t_sec * 1.1 + phase) if "sway" in loops else 0.0
                torso.location = (x_pos + dx, y_pos, -0.05 + dz)
                torso.rotation_euler = (0.0, math.radians(torso_rot_y), 0.0)
                torso.keyframe_insert("location", frame=f)
                torso.keyframe_insert("rotation_euler", frame=f)

                rot_y = 1.2 * math.sin(t_sec * 1.2 + phase) if "head_sway" in loops else 0.0
                if cs.get("lip_sync", False):
                    rot_y += 1.5 * math.sin(t_sec * 2.1 + phase * 0.7)
                if "nod" in loops:
                    rot_y += 2.6 * math.sin(p * math.pi * 2.0)
                if micro_gest == "subtle_nod":
                    rot_y += 4.2 * math.sin(p * math.pi)
                elif micro_gest == "head_shake_slight":
                    dx += 0.012 * math.sin(p * math.pi * 3.0)
                elif micro_gest == "avert_gaze_pre_speech" and f <= 13:
                    rot_y += -3.8 * math.sin(_smoothstep(0.0, 13.0, f) * math.pi)
                elif micro_gest == "subtle_sigh":
                    rot_y += 3.5 * math.sin(min(1.0, p * 1.6) * math.pi)
                if emo_end == "surprised":
                    rot_y += -4.5 * p
                elif emo_end == "sad":
                    rot_y += 4.8 * p
                head.rotation_euler = (0.0, math.radians(rot_y), 0.0)
                head.keyframe_insert("rotation_euler", frame=f)

                if arm_obj is not None:
                    prop_n = cs.get("arm_prop", "")
                    if "toast" in prop_n or "champagne" in prop_n:
                        arm_rot = 4.0 * math.sin(t_sec * 1.2 + phase)
                        arm_dz = 0.025 * math.sin(p * math.pi)
                    else:
                        arm_rot = 2.0 * math.sin(t_sec * 1.1 + phase)
                        arm_dz = 0.015 * p
                    arm_obj.location = (arm_bx, -0.04, (0.18 - 0.15) * sp["h"] + arm_dz)
                    arm_obj.rotation_euler = (0.0, math.radians(arm_rot), 0.0)
                    arm_obj.keyframe_insert("location", frame=f)
                    arm_obj.keyframe_insert("rotation_euler", frame=f)

                amp = 0.0
                zcr_val = 0.0
                if speaks and lvals:
                    pos_in_wav = seg_start + (seg_end - seg_start) * (f - 1) / max(1, tf - 1)
                    vi = min(len(lvals) - 1, max(0, int(pos_in_wav * (len(lvals) - 1))))
                    amp = lvals[vi]
                    if lzcr and vi < len(lzcr):
                        zcr_val = lzcr[vi]

                can_blink = (not (speaks and amp >= 0.09)) and (emo_end not in ("surprised", "shock")) and ("blink" in facs)
                is_full_blink = can_blink and (f in blink_centers)
                is_half_blink = can_blink and any(abs(f - bc) == 2 for bc in blink_centers)
                is_dart = (
                    (("eye_dart" in loops) and (0.28 <= p <= 0.66) and not speaks and emo_end not in ("surprised", "shock"))
                    or (micro_gest == "avert_gaze_pre_speech" and f <= 9)
                )

                # Mouth state selection: Grease Pencil interpolated hybrid OR sprite swap
                is_speech_end = speaks and (f >= max(1, tf - 3))
                if gp_mouth is not None:
                    # Keep mouthless face plate on neutral/blink states; drive mouth with interpolated GP
                    if is_full_blink:
                        st_pick = "blink"
                    elif is_half_blink and "half_blink" in facs:
                        st_pick = "half_blink"
                    else:
                        st_pick = base_st
                    set_head_state(facs, st_pick, f)

                    if (not speaks) or is_speech_end or amp <= 0.12:
                        tgt_shape = "closed"
                    elif amp > 0.50:
                        tgt_shape = "open"
                    elif amp > 0.16 and zcr_val < 0.075:
                        tgt_shape = "round_o"
                    elif amp > 0.16 and zcr_val > 0.135:
                        tgt_shape = "wide_e"
                    else:
                        tgt_shape = "mid"
                    tgt_p = _GP_MOUTH_PARAMS[tgt_shape]
                    # 2-3 frame smooth vector interpolation
                    alpha_lerp = 0.55 if tgt_shape != "closed" else 0.65
                    cur_gp_params = tuple(c + (t - c) * alpha_lerp for c, t in zip(cur_gp_params, tgt_p))
                    set_gp_mouth_frame(gp_mouth, f, cur_gp_params)
                else:
                    if is_full_blink:
                        st_pick = "blink"
                    elif is_half_blink and "half_blink" in facs:
                        st_pick = "half_blink"
                    elif speaks and (not is_speech_end):
                        if amp > 0.68 and "wide" in facs:
                            cand_m = "wide"
                        elif amp > 0.44 and "open" in facs:
                            cand_m = "open"
                        elif amp > 0.28 and "round" in facs:
                            cand_m = "round"
                        elif amp > 0.14 and "mid" in facs:
                            cand_m = "mid"
                        else:
                            cand_m = base_st

                        if cand_m != last_mouth_st:
                            if f >= mouth_hold_until:
                                last_mouth_st = cand_m
                                mouth_hold_until = f + 2
                        st_pick = last_mouth_st
                    elif is_speech_end:
                        last_mouth_st = base_st
                        st_pick = base_st
                    elif is_dart and "eye_dart" in facs:
                        st_pick = "eye_dart"
                    elif (not speaks) and emo_end in facs and p >= 0.35:
                        st_pick = emo_end
                    elif (not speaks) and emo_start in facs and p < 0.35:
                        st_pick = emo_start
                    else:
                        st_pick = base_st
                    set_head_state(facs, st_pick, f)

                sh_tr = _smoothstep(0.08, 0.48, raw_p)
                sh_gain_sock.default_value = sh_w0 + (sh_w1 - sh_w0) * sh_tr
                sh_gain_sock.keyframe_insert("default_value", frame=f)

        lens_scale = lens_mm / 50.0
        cm_x = 0.5 * (cam0[0] + cam1[0])
        cm_y = 0.5 * (cam0[1] + cam1[1])
        cm_z = 0.5 * (cam0[2] + cam1[2])
        fg_y = cm_y + 4.2 * lens_scale

        if fg_tag == "shock_lines":
            sp_obj = make_plane("FG_Shock", os.path.join(COMMON_SPR, "shock_lines_fg.png"), 3.25, 1.84, loc=(cm_x, fg_y, cm_z))
            for f in range(1, tf + 1, 2):
                j = 1.0 + 0.025 * math.sin(f * 1.6)
                sp_obj.scale = (j, 1.0, j)
                sp_obj.keyframe_insert("scale", frame=f)
        elif fg_tag == "tbc_cliffhanger_en":
            make_plane("FG_Shock", os.path.join(COMMON_SPR, "shock_lines_fg.png"), 3.25, 1.84, loc=(cm_x, fg_y - 0.05, cm_z), alpha_mult=0.55)
            tbc = make_plane("FG_TBC", os.path.join(COMMON_SPR, "to_be_continued_en_fg.png"), 3.10, 1.75, loc=(cm_x, fg_y - 0.15, cm_z))
            for f in range(1, tf + 1, 2):
                tbc.location.z = cm_z if f >= int(tf * 0.45) else (cm_z + 5.0)
                tbc.keyframe_insert("location", frame=f)
        elif fg_tag and fg_tag != "none":
            # Generic OTS / foreground PNG lookup across v3_rig and v6_rig
            fg_path = None
            for folder in (V3_DIR, V6_DIR, COMMON_SPR):
                cand = os.path.join(folder, f"{fg_tag}.png")
                if os.path.isfile(cand):
                    fg_path = cand
                    break
            if fg_path:
                tilt_off = -0.50 if shot.get("camera_motion") == "tilt_up" else 0.0
                make_plane("FG_OTS", fg_path, 4.20, 2.75, loc=(cm_x, fg_y, cm_z - 0.24 + tilt_off))

    lens_scale = lens_mm / 50.0
    cam_motion = shot.get("camera_motion", "static")
    cam_angle = shot.get("camera_angle", "eye_level")
    has_explicit_cam1 = isinstance(shot.get("cam1"), (list, tuple))

    if not is_title and not has_explicit_cam1:
        if cam_motion == "track_back":
            cam1 = [cam0[0], cam0[1] - 0.85 * lens_scale, cam0[2]]
        elif cam_motion in ("track_in", "push_in"):
            cam1 = [cam0[0], cam0[1] + 0.65 * lens_scale, cam0[2]]
        elif cam_motion == "crane_down":
            cam0 = [cam0[0] - 0.14, cam0[1] - 0.55 * lens_scale, cam0[2] + 0.82]
        elif cam_motion == "crane_up":
            cam1 = [cam1[0] + 0.14, cam1[1] - 0.55 * lens_scale, cam1[2] + 0.82]
        elif cam_motion == "tilt_up":
            cam0 = [cam0[0], cam0[1], cam0[2] - 0.62]
        elif cam_motion == "tilt_down":
            cam0 = [cam0[0], cam0[1], cam0[2] + 0.52]
        elif cam_motion == "pan_left":
            cam1 = [cam0[0] - 0.55, cam0[1], cam0[2]]
        elif cam_motion == "pan_right":
            cam1 = [cam0[0] + 0.55, cam0[1], cam0[2]]
        elif cam_motion in ("static", "hold"):
            cam1 = list(cam0)

    cm_x = 0.5 * (cam0[0] + cam1[0])
    cm_y = 0.5 * (cam0[1] + cam1[1])
    cm_z = 0.5 * (cam0[2] + cam1[2])
    fg_y = cm_y + 4.2 * lens_scale
    cap_dist = 4.0 * lens_scale

    if not is_title:
        add_foreground_bokeh_and_dust(cm_x, cm_y, cm_z, lens_scale, iro_cfg, tf, seed=idx)

    imp_cfg = shot.get("impact_frame")
    do_impact = (imp_cfg is True) or (imp_cfg is None and shot.get("sfx") in ("body_thud", "glass_shatter"))
    if do_impact and not is_title:
        imp_f = action_impact_f if action_impact_f is not None else (3 if int(shot.get("_fade_in_f", 0)) > 0 else 1)
        add_impact_flash_plane(cm_x, fg_y, cm_z, tf, impact_frame=imp_f)

    if shot.get("visual_effect") == "heartbeat_eye_flare" and not is_title:
        add_heartbeat_flare_plane(cm_x, fg_y, cm_z, tf)

    if (shot.get("lightning_flash") or shot.get("sfx") == "thunder") and not is_title:
        lf_start = int(shot.get("lightning_frame", max(5, tf // 3)))
        if lf_start % 2 == 0:
            lf_start += 1
        add_dynamic_lightning_gp(tf, flash_frame=lf_start, duration_frames=4, cm_x=cm_x, cm_y=cm_y, cm_z=cm_z, fg_y=fg_y)

    loc_cap_obj = None
    loc_cap = shot.get("location_time_caption", "").strip()
    cap_png = os.path.join(out_root, f"_cap_{sid}.png")
    if loc_cap and os.path.exists(cap_png):
        loc_cap_obj = make_plane("FG_LocCaption", cap_png, 2.88, round(2.88 * ch_ratio, 4), loc=(cm_x, cm_y + cap_dist, cm_z))

    add_optical_fade_plane(
        cm_x, fg_y, cm_z, tf,
        fade_in_frames=int(shot.get("_fade_in_f", 0)),
        fade_out_frames=int(shot.get("_fade_out_f", 0)),
    )

    for mat in bpy.data.materials:
        if mat.node_tree and mat.node_tree.animation_data and mat.node_tree.animation_data.action:
            if "OpticalFade" in mat.name:
                continue
            for fc in getattr(mat.node_tree.animation_data.action, "fcurves", []):
                if "DramaticShadowGain" in getattr(fc, "data_path", ""):
                    continue
                for kp in fc.keyframe_points:
                    kp.interpolation = 'CONSTANT'

    cam_d = bpy.data.cameras.new("StudioCam")
    cam_d.type, cam_d.lens = 'PERSP', lens_mm
    cam_d.sensor_fit = 'HORIZONTAL'
    cam_o = bpy.data.objects.new("StudioCam", cam_d)
    bpy.context.scene.collection.objects.link(cam_o)
    bpy.context.scene.camera = cam_o
    cam_o.rotation_euler = (math.radians(90), 0.0, 0.0)

    has_shake = bool(shot.get("camera_shake", False)) or (shot.get("sfx") in ("body_thud", "glass_shatter"))
    drift_scale = 0.0 if is_title else (0.65 if lens_mm >= 75.0 else 1.0)

    angle_pitch, angle_roll, angle_z_off = 0.0, 0.0, 0.0
    if not is_title:
        if cam_angle == "low_angle":
            angle_pitch, angle_z_off = math.radians(3.0), -0.32
        elif cam_angle == "high_angle":
            angle_pitch, angle_z_off = math.radians(-3.0), 0.32
        elif cam_angle == "dutch_angle":
            angle_roll = math.radians(4.8 if idx % 2 == 0 else -4.8)

    for f in range(1, tf + 1, 2):
        p = _smoothstep(0.0, 1.0, (f - 1) / max(1, tf - 1))
        t_sec = (f - 1) / 24.0
        md_x = 0.016 * drift_scale * math.sin(t_sec * 1.35 + idx * 1.7)
        md_z = 0.007 * drift_scale * math.cos(t_sec * 0.95 + idx * 2.3)
        md_roll = math.radians(0.08 * drift_scale * math.sin(t_sec * 0.80 + idx))

        sx_shk, sz_shk = 0.0, 0.0
        shk_f0 = action_impact_f if action_impact_f is not None else 1
        if has_shake and shk_f0 <= f <= shk_f0 + 15:
            decay = math.exp(-0.24 * (f - shk_f0))
            sx_shk = 0.09 * decay * math.sin(f * 2.7)
            sz_shk = 0.06 * decay * math.cos(f * 3.1)
        cx_f = cam0[0] + (cam1[0] - cam0[0]) * p + md_x + sx_shk
        cy_f = cam0[1] + (cam1[1] - cam0[1]) * p
        cz_f = cam0[2] + (cam1[2] - cam0[2]) * p + md_z + sz_shk + angle_z_off
        cam_o.location = (cx_f, cy_f, cz_f)
        cam_o.rotation_euler = (math.radians(90) + angle_pitch, angle_roll + md_roll, 0.0)
        cam_o.keyframe_insert("location", frame=f)
        cam_o.keyframe_insert("rotation_euler", frame=f)
        if loc_cap_obj is not None:
            loc_cap_obj.location = (cx_f, cy_f + cap_dist, cz_f)
            loc_cap_obj.rotation_euler = (0.0, md_roll, 0.0)
            loc_cap_obj.keyframe_insert("location", frame=f)
            loc_cap_obj.keyframe_insert("rotation_euler", frame=f)

    scene = bpy.context.scene
    scene.render.fps = fps
    scene.frame_start, scene.frame_end, scene.frame_step = 1, tf, 2
    scene.render.resolution_x = int(CANVAS_SPEC.get("width", 1920))
    scene.render.resolution_y = int(CANVAS_SPEC.get("height", 1080))
    scene.render.resolution_percentage = 100
    scene.render.engine = 'BLENDER_EEVEE'
    if hasattr(scene, 'eevee') and hasattr(scene.eevee, 'taa_render_samples'):
        scene.eevee.taa_render_samples = int(TAA_SAMPLES)
    scene.view_settings.view_transform = 'Standard'
    scene.render.image_settings.file_format = 'PNG'
    scene.render.image_settings.color_mode = 'RGB'

    out_dir = os.path.abspath(os.path.join(out_root, sid))
    os.makedirs(out_dir, exist_ok=True)
    scene.render.filepath = os.path.join(out_dir, "frame_")
    bpy.ops.render.render(animation=True)
    print(f"[UniversalRenderer] ✓ {sid} (lens={int(lens_mm)}mm, mood={mood}, {tf}f={tf/float(fps):.3f}s)")


def init_project_context(proj_dir: str, ep_meta: dict = None):
    global PROJ_CFG, CANVAS_SPEC, ENV_DIR, V3_DIR, V6_DIR, COMMON_SPR, CHAR_SPECS, INSERT_CFG
    PROJ_CFG = load_project_config(proj_dir)
    CANVAS_SPEC = resolve_canvas_spec(PROJ_CFG, ep_meta)
    ENV_DIR = PROJ_CFG["paths"]["environments"]
    V3_DIR = PROJ_CFG["paths"]["v3_rig"]
    V6_DIR = PROJ_CFG["paths"]["v6_rig"]
    COMMON_SPR = PROJ_CFG["paths"]["common_sprites"]
    CHAR_SPECS = discover_character_specs(PROJ_CFG)
    INSERT_CFG = PROJ_CFG.get("inserts", {})


def main():
    argv = sys.argv
    args = argv[argv.index("--") + 1:] if "--" in argv else []
    proj_dir = None
    pos = []
    i = 0
    while i < len(args):
        if args[i] == "--project" and i + 1 < len(args):
            proj_dir = args[i + 1]
            i += 2
        else:
            pos.append(args[i])
            i += 1
    batch_json, master_wav, out_root = pos[0], pos[1], pos[2]
    with open(batch_json, encoding="utf-8") as f:
        bdata = json.load(f)
    proj_dir = proj_dir or bdata.get("project_dir") or os.environ.get("ANIME_PROJECT_DIR")
    if not proj_dir:
        proj_dir = resolve_project_dir(episode_json=batch_json)
    global TAA_SAMPLES
    init_project_context(proj_dir, ep_meta=bdata.get("canvas") or bdata)
    TAA_SAMPLES = int(bdata.get("taa_samples", 4 if CANVAS_SPEC.get("width", 1920) < 1280 else 8))
    env = load_lipsync_env(master_wav, bdata.get("line_frame_spans", []), fps=int(PROJ_CFG.get("fps", 24)))
    for i_s, sh in enumerate(bdata["shots"]):
        render_shot(sh, i_s, env, out_root)


if __name__ == "__main__":
    main()
