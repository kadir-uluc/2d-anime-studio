"""
Blender 5.3.0 Articulated 2D Anime Rig Engine (`engine/rig_2d_blender.py`)
Replaces rigid rocking-cardboard cutouts and rectangular pixel-patch mouths with:
  1. Subdivided character torso & head meshes driven by an anatomical Blender Armature
     (grounded hips, breathing chest, independent L/R shoulders & arms, neck/head pivot, hair sway).
  2. Clean untouched `neutral` face texture + split-edge lip slit + Shape Keys (`jaw_open`,
     `mouth_wide`, `brow_furrow`, `brow_shock`, `eyelid_close`) with shaded inner-mouth backing.
  3. 3D falling rain streaks and drifting atmospheric mist in camera depth.
"""
import math
import os
import random
import bmesh
import bpy


def _smoothstep(edge0: float, edge1: float, x: float) -> float:
    if edge1 == edge0:
        return 0.0
    t = max(0.0, min(1.0, (x - edge0) / (edge1 - edge0)))
    return t * t * (3.0 - 2.0 * t)


def _gauss(d: float, sigma: float) -> float:
    return math.exp(-(d * d) / max(1e-6, 2.0 * sigma * sigma))


def _build_iro_material(name: str, img_path: str, iro_cfg: dict, has_split_shadow: bool = False):
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    if hasattr(mat, "surface_render_method"):
        mat.surface_render_method = "BLENDED"
    nt = mat.node_tree
    nt.nodes.clear()

    out = nt.nodes.new("ShaderNodeOutputMaterial")
    mix = nt.nodes.new("ShaderNodeMixShader")
    tr = nt.nodes.new("ShaderNodeBsdfTransparent")
    em = nt.nodes.new("ShaderNodeEmission")

    tex = nt.nodes.new("ShaderNodeTexImage")
    img_db = bpy.data.images.load(os.path.abspath(img_path))
    tex.image = img_db
    tex.extension = "CLIP"

    # Subtle lighting mood grade + rim highlight
    r_c, g_c, b_c = iro_cfg.get("ambient_tint", (1.0, 1.0, 1.0))
    tint = nt.nodes.new("ShaderNodeMix")
    tint.data_type = "RGBA"
    tint.blend_type = "MULTIPLY"
    tint.inputs["Factor"].default_value = float(iro_cfg.get("tint_fac", 0.14))
    tint.inputs["B"].default_value = (r_c, g_c, b_c, 1.0)
    nt.links.new(tex.outputs["Color"], tint.inputs["A"])
    cur_col = tint.outputs["Result"]

    sp_gain_sock = None
    sp_flip_sock = None
    if has_split_shadow:
        sp_tc = nt.nodes.new("ShaderNodeTexCoord")
        sp_sep = nt.nodes.new("ShaderNodeSeparateXYZ")
        nt.links.new(sp_tc.outputs["UV"], sp_sep.inputs["Vector"])

        sp_ramp = nt.nodes.new("ShaderNodeValToRGB")
        sp_ramp.color_ramp.elements[0].position = 0.47
        sp_ramp.color_ramp.elements[0].color = (1.0, 1.0, 1.0, 1.0)
        sp_ramp.color_ramp.elements[1].position = 0.53
        sp_ramp.color_ramp.elements[1].color = (0.0, 0.0, 0.0, 1.0)
        nt.links.new(sp_sep.outputs["X"], sp_ramp.inputs["Fac"])

        sp_dir = nt.nodes.new("ShaderNodeMath")
        sp_dir.operation = "SUBTRACT"
        sp_dir.name = "SplitShadowFlip"
        sp_dir.inputs[0].default_value = 0.0
        nt.links.new(sp_ramp.outputs["Color"], sp_dir.inputs[1])

        sp_abs = nt.nodes.new("ShaderNodeMath")
        sp_abs.operation = "ABSOLUTE"
        nt.links.new(sp_dir.outputs["Value"], sp_abs.inputs[0])

        sp_gain = nt.nodes.new("ShaderNodeMath")
        sp_gain.operation = "MULTIPLY"
        sp_gain.name = "SplitShadowGain"
        sp_gain.inputs[1].default_value = 0.0
        nt.links.new(sp_abs.outputs["Value"], sp_gain.inputs[0])

        sp_tint = nt.nodes.new("ShaderNodeMix")
        sp_tint.data_type = "RGBA"
        sp_tint.blend_type = "MULTIPLY"
        sp_tint.inputs["B"].default_value = (0.28, 0.30, 0.38, 1.0)
        nt.links.new(sp_gain.outputs["Value"], sp_tint.inputs["Factor"])
        nt.links.new(cur_col, sp_tint.inputs["A"])
        cur_col = sp_tint.outputs["Result"]
        sp_gain_sock = sp_gain.inputs[1]
        sp_flip_sock = sp_dir.inputs[0]

    nt.links.new(cur_col, em.inputs["Color"])
    nt.links.new(tex.outputs["Alpha"], mix.inputs["Fac"])
    nt.links.new(tr.outputs["BSDF"], mix.inputs[1])
    nt.links.new(em.outputs["Emission"], mix.inputs[2])
    nt.links.new(mix.outputs["Shader"], out.inputs["Surface"])
    return mat, sp_gain_sock, sp_flip_sock


def _create_grid_mesh(
    name: str,
    w: float,
    h: float,
    nx: int,
    nz: int,
    pivot_uv: tuple = (0.5, 0.15),
    split_slit_uv: tuple = None,
):
    """Creates a subdivided 2D quad mesh on X-Z plane with UVMap and exact-row horizontal mouth slit."""
    px, pz = pivot_uv
    mesh = bpy.data.meshes.new(name + "_M")
    obj = bpy.data.objects.new(name, mesh)
    bpy.context.scene.collection.objects.link(obj)

    v_vals = [iz / nz for iz in range(nz + 1)]
    if split_slit_uv is not None:
        mu0, mu1, mv = split_slit_uv
        nearest_iz = min(range(1, nz), key=lambda k: abs(v_vals[k] - mv))
        v_vals[nearest_iz] = mv

    bm = bmesh.new()
    grid = []
    for v in v_vals:
        z = (v - pz) * h
        row = []
        for ix in range(nx + 1):
            u = ix / nx
            x = (u - px) * w
            vert = bm.verts.new((x, 0.0, z))
            row.append((vert, u, v))
        grid.append(row)

    uv_l = bm.loops.layers.uv.new("UVMap")
    for iz in range(nz):
        for ix in range(nx):
            v00, u00, w00 = grid[iz][ix]
            v10, u10, w10 = grid[iz][ix + 1]
            v11, u11, w11 = grid[iz + 1][ix + 1]
            v01, u01, w01 = grid[iz + 1][ix]
            f = bm.faces.new((v00, v10, v11, v01))
            for lp, uv in zip(f.loops, [(u00, w00), (u10, w10), (u11, w11), (u01, w01)]):
                lp[uv_l].uv = uv

    bm.verts.ensure_lookup_table()
    bm.edges.ensure_lookup_table()

    # Split horizontal edges along exact `mv` row so upper & lower lips separate smoothly in Shape Keys
    if split_slit_uv is not None:
        mu0, mu1, mv = split_slit_uv
        edges_to_split = []
        for e in bm.edges:
            va, vb = e.verts[0], e.verts[1]
            ua = va.co.x / w + px
            ub = vb.co.x / w + px
            va_v = va.co.z / h + pz
            vb_v = vb.co.z / h + pz
            if abs(va_v - mv) < 1e-4 and abs(vb_v - mv) < 1e-4:
                um = 0.5 * (ua + ub)
                if mu0 <= um <= mu1:
                    edges_to_split.append(e)
        if edges_to_split:
            bmesh.ops.split_edges(bm, edges=edges_to_split)

    bm.to_mesh(mesh)
    bm.free()
    return obj


def spawn_articulated_char(
    cid: str,
    sp: dict,
    x_pos: float,
    y_pos: float,
    z_pos: float,
    iro_cfg: dict,
    mouth_uv: tuple,
    eye_uv: tuple,
    mouth_half_w: float = 0.018,
):
    """Builds an Armature + Weighted Torso Mesh + Shape-Key Split-Slit Head Rig in Blender."""
    w, h = float(sp["w"]), float(sp["h"])
    neck_uv = tuple(sp.get("neck_uv", (0.5, 0.65)))
    nu, nv = neck_uv
    mu, mv = mouth_uv
    eu, ev = eye_uv

    torso_path = sp.get("torso_path")
    head_path = sp["states"].get("neutral") or next(iter(sp["states"].values()))

    # 1. Build Armature
    arm_data = bpy.data.armatures.new(f"{cid}_Arm")
    arm_obj = bpy.data.objects.new(f"{cid}_Rig", arm_data)
    bpy.context.scene.collection.objects.link(arm_obj)
    arm_obj.location = (x_pos, y_pos, z_pos)

    bpy.context.view_layer.objects.active = arm_obj
    bpy.ops.object.mode_set(mode="EDIT")
    eb = arm_data.edit_bones

    def _u_to_x(u):
        return (u - 0.5) * w

    def _v_to_z(v):
        return (v - 0.15) * h

    hip = eb.new("hip_root")
    hip.head = (0.0, 0.0, _v_to_z(0.08))
    hip.tail = (0.0, 0.0, _v_to_z(0.28))

    spine = eb.new("spine_chest")
    spine.parent = hip
    spine.head = (0.0, 0.0, _v_to_z(0.28))
    spine.tail = (_u_to_x(nu), 0.0, _v_to_z(nv))

    arm_l = eb.new("arm_L")
    arm_l.parent = spine
    arm_l.head = (_u_to_x(0.27), 0.0, _v_to_z(nv - 0.08))
    arm_l.tail = (_u_to_x(0.18), 0.0, _v_to_z(0.20))

    arm_r = eb.new("arm_R")
    arm_r.parent = spine
    arm_r.head = (_u_to_x(0.73), 0.0, _v_to_z(nv - 0.08))
    arm_r.tail = (_u_to_x(0.82), 0.0, _v_to_z(0.20))

    neck = eb.new("neck_head")
    neck.parent = spine
    neck.head = (_u_to_x(nu), 0.0, _v_to_z(nv))
    neck.tail = (_u_to_x(nu), 0.0, _v_to_z(min(0.96, nv + 0.24)))

    bpy.ops.object.mode_set(mode="OBJECT")

    # 2. Build Weighted Subdivided Torso Mesh
    torso_obj = _create_grid_mesh(f"{cid}_TorsoMesh", w, h, nx=28, nz=38, pivot_uv=(0.5, 0.15))
    torso_obj.parent = arm_obj
    t_mat, _, _ = _build_iro_material(f"{cid}_TorsoMat", torso_path, iro_cfg, has_split_shadow=False)
    torso_obj.data.materials.append(t_mat)

    vg_hip = torso_obj.vertex_groups.new(name="hip_root")
    vg_spine = torso_obj.vertex_groups.new(name="spine_chest")
    vg_arm_l = torso_obj.vertex_groups.new(name="arm_L")
    vg_arm_r = torso_obj.vertex_groups.new(name="arm_R")
    vg_neck = torso_obj.vertex_groups.new(name="neck_head")

    for vtx in torso_obj.data.vertices:
        u = vtx.co.x / w + 0.5
        v = vtx.co.z / h + 0.15

        w_hip = 1.0 - _smoothstep(0.10, 0.34, v)
        w_neck = _smoothstep(nv - 0.04, nv + 0.04, v)
        # Arms inhabit outer left/right bands below shoulder level
        w_al = _smoothstep(0.32, 0.21, u) * _smoothstep(0.06, 0.20, v) * (1.0 - _smoothstep(nv - 0.05, nv + 0.04, v))
        w_ar = _smoothstep(0.68, 0.79, u) * _smoothstep(0.06, 0.20, v) * (1.0 - _smoothstep(nv - 0.05, nv + 0.04, v))
        w_sp = max(0.0, 1.0 - w_hip - w_neck) * max(0.0, 1.0 - max(w_al, w_ar))

        tot = w_hip + w_sp + w_al + w_ar + w_neck
        if tot < 1e-5:
            w_sp, tot = 1.0, 1.0
        for vg, wt in ((vg_hip, w_hip), (vg_spine, w_sp), (vg_arm_l, w_al), (vg_arm_r, w_ar), (vg_neck, w_neck)):
            if wt > 1e-4:
                vg.add([vtx.index], wt / tot, "REPLACE")

    arm_mod = torso_obj.modifiers.new(name="Armature", type="ARMATURE")
    arm_mod.object = arm_obj

    # 3. Build Split-Slit Shape-Key Head Mesh driven cleanly by the same `arm_obj` (`neck_head` weight=1.0)
    nx_h, nz_h = 64, 78
    head_obj = _create_grid_mesh(
        f"{cid}_HeadMesh",
        w,
        h,
        nx=nx_h,
        nz=nz_h,
        pivot_uv=(0.5, 0.15),
        split_slit_uv=(mu - mouth_half_w, mu + mouth_half_w, mv),
    )
    head_obj.location = (0.0, -0.018, 0.0)
    head_obj.parent = arm_obj
    vg_h_neck = head_obj.vertex_groups.new(name="neck_head")
    vg_h_neck.add(list(range(len(head_obj.data.vertices))), 1.0, "REPLACE")
    h_arm_mod = head_obj.modifiers.new(name="Armature", type="ARMATURE")
    h_arm_mod.object = arm_obj

    h_mat, sp_gain_sock, sp_flip_sock = _build_iro_material(f"{cid}_HeadMat", head_path, iro_cfg, has_split_shadow=True)
    head_obj.data.materials.append(h_mat)

    # Crisp cel-shaded anime inner-mouth backing plane right behind the split mouth slit
    cav_mesh = bpy.data.meshes.new(f"{cid}_MouthCav_M")
    cav_obj = bpy.data.objects.new(f"{cid}_MouthCav", cav_mesh)
    bpy.context.scene.collection.objects.link(cav_obj)
    bm_c = bmesh.new()
    cw, ch = w * (mouth_half_w * 1.95), h * 0.032
    cx_w, cz_w = _u_to_x(mu), _v_to_z(mv - 0.008)
    v0 = bm_c.verts.new((cx_w - cw * 0.5, -0.010, cz_w - ch * 0.5))
    v1 = bm_c.verts.new((cx_w + cw * 0.5, -0.010, cz_w - ch * 0.5))
    v2 = bm_c.verts.new((cx_w + cw * 0.5, -0.010, cz_w + ch * 0.5))
    v3 = bm_c.verts.new((cx_w - cw * 0.5, -0.010, cz_w + ch * 0.5))
    f_c = bm_c.faces.new((v0, v1, v2, v3))
    uv_c = bm_c.loops.layers.uv.new("UVMap")
    for lp, uv in zip(f_c.loops, [(0, 0), (1, 0), (1, 1), (0, 1)]):
        lp[uv_c].uv = uv
    bm_c.to_mesh(cav_mesh)
    bm_c.free()
    cav_obj.parent = arm_obj
    vg_c_neck = cav_obj.vertex_groups.new(name="neck_head")
    vg_c_neck.add(list(range(len(cav_obj.data.vertices))), 1.0, "REPLACE")
    c_arm_mod = cav_obj.modifiers.new(name="Armature", type="ARMATURE")
    c_arm_mod.object = arm_obj

    cav_mat = bpy.data.materials.new(f"{cid}_MouthCavMat")
    cav_mat.use_nodes = True
    if hasattr(cav_mat, "surface_render_method"):
        cav_mat.surface_render_method = "BLENDED"
    cnt = cav_mat.node_tree
    cnt.nodes.clear()
    c_out = cnt.nodes.new("ShaderNodeOutputMaterial")
    c_em = cnt.nodes.new("ShaderNodeEmission")
    c_tc = cnt.nodes.new("ShaderNodeTexCoord")
    c_sep = cnt.nodes.new("ShaderNodeSeparateXYZ")
    cnt.links.new(c_tc.outputs["UV"], c_sep.inputs["Vector"])
    # Crisp anime cel mouth interior: lower tongue -> deep burgundy throat -> upper teeth -> top lip shadow
    c_ramp = cnt.nodes.new("ShaderNodeValToRGB")
    c_ramp.color_ramp.elements[0].position = 0.24
    c_ramp.color_ramp.elements[0].color = (0.58, 0.23, 0.25, 1.0)
    el_mid = c_ramp.color_ramp.elements.new(0.34)
    el_mid.color = (0.14, 0.03, 0.04, 1.0)
    el_hi = c_ramp.color_ramp.elements.new(0.64)
    el_hi.color = (0.14, 0.03, 0.04, 1.0)
    el_t = c_ramp.color_ramp.elements.new(0.69)
    el_t.color = (0.90, 0.88, 0.85, 1.0)
    el_t2 = c_ramp.color_ramp.elements.new(0.84)
    el_t2.color = (0.90, 0.88, 0.85, 1.0)
    c_ramp.color_ramp.elements[-1].position = 0.89
    c_ramp.color_ramp.elements[-1].color = (0.14, 0.03, 0.04, 1.0)
    cnt.links.new(c_sep.outputs["Y"], c_ramp.inputs["Fac"])
    cnt.links.new(c_ramp.outputs["Color"], c_em.inputs["Color"])
    cnt.links.new(c_em.outputs["Emission"], c_out.inputs["Surface"])
    cav_obj.data.materials.append(cav_mat)

    # Create Basis + Expression/Lip-Sync Shape Keys on `head_obj`
    basis = head_obj.shape_key_add(name="Basis", from_mix=False)
    basis.interpolation = "KEY_LINEAR"

    sk_jaw = head_obj.shape_key_add(name="jaw_open", from_mix=False)
    sk_wide = head_obj.shape_key_add(name="mouth_wide", from_mix=False)
    sk_shock = head_obj.shape_key_add(name="brow_shock", from_mix=False)
    sk_furrow = head_obj.shape_key_add(name="brow_furrow", from_mix=False)
    sk_squint = head_obj.shape_key_add(name="eye_squint", from_mix=False)

    mv_snap = mv
    uv_layer = head_obj.data.uv_layers.active.data
    vert_uv = {}
    for poly in head_obj.data.polygons:
        for li in poly.loop_indices:
            vi = head_obj.data.loops[li].vertex_index
            uv_p = uv_layer[li].uv
            vert_uv[vi] = (uv_p.x, uv_p.y)

    vert_avg_v = {}
    bm_r = bmesh.new()
    bm_r.from_mesh(head_obj.data)
    bm_r.verts.ensure_lookup_table()
    for v_b in bm_r.verts:
        if v_b.link_faces:
            cy = sum(sum(l.vert.co.z for l in f.loops) / len(f.loops) for f in v_b.link_faces) / len(v_b.link_faces)
            vert_avg_v[v_b.index] = cy / h + 0.15
        else:
            vert_avg_v[v_b.index] = v_b.co.z / h + 0.15
    bm_r.free()

    for idx, vtx in enumerate(head_obj.data.vertices):
        u, v = vert_uv[idx]
        avg_v = vert_avg_v[idx]
        co0 = basis.data[idx].co
        du_m = u - mu
        dv_m = v - mv_snap

        # 1. `jaw_open`: natural almond-shaped anime mouth opening pinned strictly at mouth corners
        t_corn = abs(du_m) / max(1e-5, mouth_half_w)
        jaw_falloff_x = ((1.0 - t_corn * t_corn) ** 1.35) if t_corn < 1.0 else 0.0
        if avg_v < mv_snap:
            jaw_falloff_z = _gauss(dv_m + 0.010, 0.024)
            dz_jaw = -0.044 * jaw_falloff_x * jaw_falloff_z
            sk_jaw.data[idx].co = (co0.x, co0.y, co0.z + dz_jaw)
        else:
            lip_lift = 0.004 * jaw_falloff_x * _gauss(dv_m, 0.008)
            sk_jaw.data[idx].co = (co0.x, co0.y, co0.z + lip_lift)

        # 2. `mouth_wide`: widens mouth corners horizontally for "ee/eh" vowels
        corner_w = _gauss(dv_m, 0.014) * _gauss(abs(du_m) - 0.024, 0.020)
        dx_wide = (0.014 if du_m >= 0 else -0.014) * corner_w
        sk_wide.data[idx].co = (co0.x + dx_wide, co0.y, co0.z)

        # 3. `brow_shock`: raises eyebrows cleanly + widens upper eyelids
        brow_v = ev + 0.030
        shock_w = _gauss(u - eu, 0.085) * _gauss(v - brow_v, 0.025)
        sk_shock.data[idx].co = (co0.x, co0.y, co0.z + 0.026 * shock_w)

        # 4. `brow_furrow`: pulls inner brows inward & slightly down (Damian menace / Kael tension)
        du_e = u - eu
        fur_x = _gauss(abs(du_e) - 0.028, 0.028)
        fur_z = _gauss(v - brow_v, 0.020)
        dx_fur = (-0.012 if du_e > 0 else 0.012) * fur_x * fur_z
        dz_fur = -0.014 * _gauss(du_e, 0.030) * fur_z
        sk_furrow.data[idx].co = (co0.x + dx_fur, co0.y, co0.z + dz_fur)

        # 5. `eye_squint` / micro blink squash: gently draws upper lid downward onto lower lid
        lid_w = _gauss(u - eu, 0.075)
        if v >= ev:
            dz_sq = -0.024 * lid_w * _gauss(v - (ev + 0.012), 0.014)
        else:
            dz_sq = 0.010 * lid_w * _gauss(v - (ev - 0.010), 0.012)
        sk_squint.data[idx].co = (co0.x, co0.y, co0.z + dz_sq)

    return {
        "armature": arm_obj,
        "torso": torso_obj,
        "head": head_obj,
        "mouth_cav": cav_obj,
        "split_gain": sp_gain_sock,
        "split_flip": sp_flip_sock,
        "shape_keys": {
            "jaw_open": sk_jaw,
            "mouth_wide": sk_wide,
            "brow_shock": sk_shock,
            "brow_furrow": sk_furrow,
            "eye_squint": sk_squint,
        },
    }


def animate_articulated_char(
    rig: dict,
    tf: int,
    fps: int = 24,
    sign_to_center: float = 1.0,
    pose_mode: str = "neutral",
    speaks: bool = False,
    lip_vals: list = None,
    blink_frames: list = None,
    phase: float = 0.0,
):
    """Animates Armature bones with follow-through (no boat swaying!) and 24fps shape-key lip-sync."""
    arm = rig["armature"]
    sks = rig["shape_keys"]
    lip_vals = lip_vals or []
    blink_frames = blink_frames or []

    bpy.context.view_layer.objects.active = arm
    bpy.ops.object.mode_set(mode="POSE")
    pb = arm.pose.bones

    # Set Euler XYZ on all bones cleanly
    for b in pb.values():
        b.rotation_mode = "XYZ"

    # Keyframe every frame (`step = 1`, true 24fps smoothness)
    for f in range(1, tf + 1):
        t = (f - 1) / fps
        p = _smoothstep(0.0, 1.0, (f - 1) / max(1, tf - 1))

        # Subtle ribcage breathing (chest rises/expands slightly, HIPS STAY ROCK SOLID!)
        breath = math.sin(t * 2.1 + phase)
        # Follow-through phase lag for head & arms (natural anime overlapping action)
        breath_lag = math.sin(t * 2.1 + phase - 0.55)
        breath_arm = math.sin(t * 2.1 + phase - 0.35)

        spine_pitch = 0.0
        spine_roll = 0.0
        head_pitch = 0.0
        head_roll = 0.0
        arm_l_rot = 0.0
        arm_r_rot = 0.0
        shudder_x = 0.0

        if pose_mode == "lean_in_menace":
            # Damian leaning forward/inward menacingly while head lowers and levels eyes
            spine_roll = -3.8 * sign_to_center * p + 0.35 * breath
            spine_pitch = 3.2 * p
            head_roll = 2.4 * sign_to_center * p + 0.6 * breath_lag
            head_pitch = -2.2 * p
            arm_l_rot = 2.2 * p + 0.5 * breath_arm
            arm_r_rot = -2.0 * p - 0.5 * breath_arm
        elif pose_mode == "tender_lean":
            # Kael gentle earnest lean toward Elena + subtle expressive arm gesture during speech
            spine_roll = -2.2 * sign_to_center * math.sin(p * math.pi * 0.75) + 0.3 * breath
            head_roll = 1.1 * sign_to_center * p + 0.7 * breath_lag
            head_pitch = 1.4 * math.sin(p * math.pi)
            speak_gest = (1.5 * math.sin(t * 3.8 + phase)) if speaks else 0.0
            arm_l_rot = 1.2 * breath_arm + speak_gest * 0.5
            arm_r_rot = -1.2 * breath_arm - speak_gest
        elif pose_mode == "tearful_listen":
            # Elena sad slight recoil + gentle downcast head + breath shoulder lift
            spine_roll = 1.2 * sign_to_center * p + 0.35 * breath
            head_pitch = -3.6 * _smoothstep(0.15, 0.85, p) + 0.5 * breath_lag
            head_roll = -1.6 * sign_to_center * p
            arm_l_rot = -0.8 * breath_arm
            arm_r_rot = 0.8 * breath_arm
        elif pose_mode == "shock_recoil":
            # Kael startled jolt back on beat + subtle freeze tremble
            jolt = math.exp(-0.22 * max(0, f - 3)) if f >= 3 else 0.0
            spine_pitch = -4.2 * (1.0 - 0.35 * jolt)
            head_pitch = 3.0 * (1.0 - 0.4 * jolt)
            shudder_x = 0.0045 * math.sin(f * 2.9)
            arm_l_rot = 3.2 + 0.9 * jolt
            arm_r_rot = -3.2 - 0.9 * jolt
        else:
            spine_roll = 0.25 * breath
            head_roll = 0.55 * breath_lag
            arm_l_rot = 0.6 * breath_arm
            arm_r_rot = -0.6 * breath_arm

        # Apply pose to bones (hip_root remains stationary!)
        pb["hip_root"].location = (shudder_x, 0.0, 0.0)
        pb["hip_root"].keyframe_insert("location", frame=f)

        pb["spine_chest"].rotation_euler = (math.radians(spine_pitch), math.radians(spine_roll), 0.0)
        pb["spine_chest"].scale = (1.0 + 0.008 * breath, 1.0, 1.0 + 0.010 * breath)
        pb["spine_chest"].keyframe_insert("rotation_euler", frame=f)
        pb["spine_chest"].keyframe_insert("scale", frame=f)

        pb["arm_L"].rotation_euler = (0.0, math.radians(arm_l_rot), 0.0)
        pb["arm_R"].rotation_euler = (0.0, math.radians(arm_r_rot), 0.0)
        pb["arm_L"].keyframe_insert("rotation_euler", frame=f)
        pb["arm_R"].keyframe_insert("rotation_euler", frame=f)

        pb["neck_head"].rotation_euler = (math.radians(head_pitch), math.radians(head_roll), 0.0)
        pb["neck_head"].keyframe_insert("rotation_euler", frame=f)

        # Shape Key Lip-Sync + Micro-Expressions (smooth 24fps curves!)
        jaw_val = 0.0
        wide_val = 0.0
        if speaks and lip_vals:
            vi = min(len(lip_vals) - 1, max(0, int(((f - 1) / max(1, tf - 1)) * (len(lip_vals) - 1))))
            amp = lip_vals[vi]
            # Slight temporal smoothing across neighbors prevents jitter
            prev_a = lip_vals[max(0, vi - 1)]
            next_a = lip_vals[min(len(lip_vals) - 1, vi + 1)]
            smooth_a = 0.25 * prev_a + 0.50 * amp + 0.25 * next_a
            jaw_val = max(0.0, min(1.0, (smooth_a - 0.07) * 1.20))
            # Vary width slightly across syllables so vowel shapes alternate naturally
            wide_val = max(0.0, min(0.85, jaw_val * (0.45 + 0.45 * math.sin(t * 11.5 + phase))))
        elif pose_mode == "shock_recoil":
            jaw_val = 0.0  # Clenched silent shock (no thin teeth sliver on idle shock)

        sks["jaw_open"].value = jaw_val
        sks["mouth_wide"].value = wide_val
        sks["brow_shock"].value = 0.85 if pose_mode == "shock_recoil" else 0.0
        sks["brow_furrow"].value = 0.85 if pose_mode == "lean_in_menace" else (0.45 if pose_mode == "tearful_listen" else 0.0)

        # Smooth blink envelope (~5 frames close/open)
        sq = 0.0
        for bc in blink_frames:
            d = abs(f - bc)
            if d <= 2.5:
                sq = max(sq, 1.0 - (d / 2.8))
        sks["eye_squint"].value = sq

        for sk in sks.values():
            sk.keyframe_insert("value", frame=f)

    bpy.ops.object.mode_set(mode="OBJECT")


def spawn_3d_rain_and_mist(cm_x: float, cm_y: float, cm_z: float, tf: int, seed: int = 1, slow_motion: bool = False):
    """Creates real falling 3D rain streaks across multiple Y-depth layers for parallax & motion."""
    mat = bpy.data.materials.new("Mat_3DRainStreak")
    mat.use_nodes = True
    if hasattr(mat, "surface_render_method"):
        mat.surface_render_method = "BLENDED"
    nt = mat.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    mix = nt.nodes.new("ShaderNodeMixShader")
    tr = nt.nodes.new("ShaderNodeBsdfTransparent")
    em = nt.nodes.new("ShaderNodeEmission")
    em.inputs["Color"].default_value = (0.76, 0.86, 0.96, 1.0)
    em.inputs["Strength"].default_value = 1.35

    tc = nt.nodes.new("ShaderNodeTexCoord")
    mp = nt.nodes.new("ShaderNodeMapping")
    mp.inputs["Location"].default_value = (-1.0, -1.0, 0.0)
    mp.inputs["Scale"].default_value = (2.0, 2.0, 1.0)
    nt.links.new(tc.outputs["UV"], mp.inputs["Vector"])
    grad = nt.nodes.new("ShaderNodeTexGradient")
    grad.gradient_type = "QUADRATIC_SPHERE"
    nt.links.new(mp.outputs["Vector"], grad.inputs["Vector"])
    alpha_sc = nt.nodes.new("ShaderNodeMath")
    alpha_sc.operation = "MULTIPLY"
    alpha_sc.inputs[1].default_value = 0.38
    nt.links.new(grad.outputs["Fac"], alpha_sc.inputs[0])
    nt.links.new(alpha_sc.outputs["Value"], mix.inputs["Fac"])
    nt.links.new(tr.outputs["BSDF"], mix.inputs[1])
    nt.links.new(em.outputs["Emission"], mix.inputs[2])
    nt.links.new(mix.outputs["Shader"], out.inputs["Surface"])

    rng = random.Random(700 + seed)
    drop_speed = 0.032 if slow_motion else 0.145
    wind_x = -0.018

    for k in range(34):
        bpy.ops.mesh.primitive_plane_add(size=1.0, rotation=(math.radians(90), math.radians(6.5), 0.0))
        dr = bpy.context.active_object
        dr.name = f"Rain3D_{k:02d}"
        depth_y = cm_y + rng.uniform(1.6, 5.8)
        rx0 = cm_x + rng.uniform(-2.6, 2.6)
        rz0 = cm_z + rng.uniform(-0.8, 2.2)
        dr.scale = (rng.uniform(0.004, 0.008), rng.uniform(0.24, 0.48), 1.0)
        dr.data.materials.append(mat)
        cycle_h = 2.8
        for f in range(1, tf + 1):
            step = f - 1
            z_cur = rz0 - ((step * drop_speed) % cycle_h)
            x_cur = rx0 + ((step * wind_x) % 0.9)
            dr.location = (x_cur, depth_y, z_cur)
            dr.keyframe_insert("location", frame=f)
