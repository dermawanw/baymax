"""Build, rig, animate, and export a Big Hero 6 reference-faithful 3D Baymax in Blender 5.2.1 LTS.

Phase 4B upgrades:
  - 8 articulated finger bones (Thumb/Index/Middle/Ring on L and R) with smooth knuckle weights
  - Conforming curved UV-mapped ChestScreen_Mesh skinned 1:1 to Pelvis/Spine/Chest
  - Expressive whole-body left-right sway + full arm-to-wrist-to-finger choreography across all 6 clips

Outputs:
  - assets/baymax.blend
  - src/baymax/web/assets/baymax.glb
"""

import math
from pathlib import Path
import bmesh
import bpy
from mathutils import Euler, Matrix, Vector

REPO_ROOT = Path(__file__).resolve().parents[1] if "__file__" in globals() else Path.cwd()
BLEND_OUT = REPO_ROOT / "assets" / "baymax.blend"
GLB_OUT = REPO_ROOT / "src" / "baymax" / "web" / "assets" / "baymax.glb"


def clear_scene() -> None:
    """Clear existing scene objects and unused data blocks without resetting Blender addons."""
    if bpy.context.active_object is not None and bpy.context.active_object.mode != "OBJECT":
        bpy.ops.object.mode_set(mode="OBJECT")

    for obj in list(bpy.data.objects):
        bpy.data.objects.remove(obj, do_unlink=True)
    for mesh in list(bpy.data.meshes):
        bpy.data.meshes.remove(mesh, do_unlink=True)
    for arm in list(bpy.data.armatures):
        bpy.data.armatures.remove(arm, do_unlink=True)
    for mat in list(bpy.data.materials):
        bpy.data.materials.remove(mat, do_unlink=True)
    for action in list(bpy.data.actions):
        bpy.data.actions.remove(action, do_unlink=True)
    for light in list(bpy.data.lights):
        bpy.data.lights.remove(light, do_unlink=True)
    for cam in list(bpy.data.cameras):
        bpy.data.cameras.remove(cam, do_unlink=True)
    for world in list(bpy.data.worlds):
        bpy.data.worlds.remove(world, do_unlink=True)


def create_materials() -> dict[str, bpy.types.Material]:
    def make_mat(
        name: str,
        color: tuple[float, float, float, float],
        *,
        roughness: float = 0.28,
        metallic: float = 0.0,
        coat_weight: float = 0.0,
        coat_roughness: float = 0.22,
        sheen_weight: float = 0.0,
        subsurface_weight: float = 0.0,
        alpha: float = 1.0,
    ) -> bpy.types.Material:
        mat = bpy.data.materials.new(name=name)
        if not mat.use_nodes:
            mat.use_nodes = True
        bsdf = next(n for n in mat.node_tree.nodes if n.type == "BSDF_PRINCIPLED")
        bsdf.inputs["Base Color"].default_value = color
        bsdf.inputs["Metallic"].default_value = metallic
        bsdf.inputs["Roughness"].default_value = roughness
        if "Alpha" in bsdf.inputs:
            bsdf.inputs["Alpha"].default_value = alpha
        if "Coat Weight" in bsdf.inputs:
            bsdf.inputs["Coat Weight"].default_value = coat_weight
        if "Coat Roughness" in bsdf.inputs:
            bsdf.inputs["Coat Roughness"].default_value = coat_roughness
        if "Sheen Weight" in bsdf.inputs:
            bsdf.inputs["Sheen Weight"].default_value = sheen_weight
        if "Subsurface Weight" in bsdf.inputs:
            bsdf.inputs["Subsurface Weight"].default_value = subsurface_weight
        if alpha < 1.0 and hasattr(mat, "blend_method"):
            mat.blend_method = "BLEND"
        return mat

    return {
        "vinyl": make_mat(
            "MAT_Baymax_Vinyl",
            (0.86, 0.86, 0.88, 1.0),
            roughness=0.27,
            coat_weight=0.35,
            coat_roughness=0.15,
            sheen_weight=0.08,
            subsurface_weight=0.12,
        ),
        "patch": make_mat(
            "MAT_Baymax_Panel_Accent",
            (0.80, 0.78, 0.79, 1.0),
            roughness=0.32,
            coat_weight=0.12,
            coat_roughness=0.28,
        ),
        "eye": make_mat(
            "MAT_Baymax_Eyes",
            (0.01, 0.01, 0.01, 1.0),
            roughness=0.17,
            coat_weight=0.20,
            coat_roughness=0.16,
        ),
        "seam": make_mat(
            "Seam_Line",
            (0.62, 0.65, 0.70, 1.0),
            roughness=0.52,
        ),
        # Transparent placeholder material replaced at runtime by Three.js backlit CanvasTexture
        "screen": make_mat(
            "ChestScreen_Mat",
            (1.0, 0.976, 0.933, 1.0),
            roughness=0.5,
            alpha=0.0,
        ),
    }


def _catmull_rom_sample(
    points: list[tuple[float, ...]], samples_per_seg: int = 4
) -> list[tuple[float, ...]]:
    n = len(points)
    dims = len(points[0])
    out: list[tuple[float, ...]] = []
    for i in range(n - 1):
        p0 = points[max(0, i - 1)]
        p1 = points[i]
        p2 = points[i + 1]
        p3 = points[min(n - 1, i + 2)]
        steps = samples_per_seg if i < n - 2 else samples_per_seg + 1
        for s in range(steps):
            t = s / samples_per_seg
            t2 = t * t
            t3 = t2 * t
            vals = []
            for d in range(dims):
                v = 0.5 * (
                    (2.0 * p1[d])
                    + (-p0[d] + p2[d]) * t
                    + (2.0 * p0[d] - 5.0 * p1[d] + 4.0 * p2[d] - p3[d]) * t2
                    + (-p0[d] + 3.0 * p1[d] - 3.0 * p2[d] + p3[d]) * t3
                )
                vals.append(v)
            out.append(tuple(vals))
    return out


def _new_mesh_obj(
    name: str,
    bm: bmesh.types.BMesh,
    mats: list[bpy.types.Material],
) -> bpy.types.Object:
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    mesh = bpy.data.meshes.new(name)
    bm.to_mesh(mesh)
    bm.free()
    for poly in mesh.polygons:
        poly.use_smooth = True
    obj = bpy.data.objects.new(name, mesh)
    bpy.context.collection.objects.link(obj)
    for mat in mats:
        obj.data.materials.append(mat)
    return obj


def _create_ellipsoid(
    name: str,
    center: tuple[float, float, float],
    radii: tuple[float, float, float],
    mat: bpy.types.Material,
    *,
    u_segs: int = 24,
    v_segs: int = 16,
    rot_euler: tuple[float, float, float] = (0.0, 0.0, 0.0),
) -> bpy.types.Object:
    bm = bmesh.new()
    bmesh.ops.create_uvsphere(bm, u_segments=u_segs, v_segments=v_segs, radius=1.0)
    scale_mat = Matrix.Diagonal((radii[0], radii[1], radii[2], 1.0))
    rot_mat = Euler(rot_euler, "XYZ").to_matrix().to_4x4()
    trans_mat = Matrix.Translation(Vector(center))
    bmesh.ops.transform(bm, matrix=trans_mat @ rot_mat @ scale_mat, verts=bm.verts)
    return _new_mesh_obj(name, bm, [mat])


def _create_spline_tube(
    name: str,
    control_pts: list[tuple[float, float, float, float, float]],
    mats: list[bpy.types.Material],
    *,
    segments: int = 28,
    samples_per_seg: int = 4,
    cap_start: bool = True,
    cap_end: bool = True,
) -> bpy.types.Object:
    pts = _catmull_rom_sample(control_pts, samples_per_seg=samples_per_seg)
    centers = [Vector((p[0], p[1], p[2])) for p in pts]
    radii_a = [max(0.005, p[3]) for p in pts]
    radii_b = [max(0.005, p[4]) for p in pts]

    bm = bmesh.new()
    ring_verts: list[list[bmesh.types.BMVert]] = []

    t0 = (centers[1] - centers[0]).normalized()
    ref = Vector((0.0, 1.0, 0.0)) if abs(t0.y) < 0.9 else Vector((1.0, 0.0, 0.0))
    normal = (ref - t0 * ref.dot(t0)).normalized()
    binormal = t0.cross(normal).normalized()

    frames: list[tuple[Vector, Vector, Vector]] = [(t0, normal, binormal)]
    for idx in range(1, len(centers)):
        if idx < len(centers) - 1:
            tan = (centers[idx + 1] - centers[idx - 1]).normalized()
        else:
            tan = (centers[idx] - centers[idx - 1]).normalized()
        prev_t, prev_n, _ = frames[-1]
        q = prev_t.rotation_difference(tan)
        n_vec = (q @ prev_n).normalized()
        b_vec = tan.cross(n_vec).normalized()
        frames.append((tan, n_vec, b_vec))

    if cap_start:
        tan0, n0, b0 = frames[0]
        ra0, rb0 = radii_a[0], radii_b[0]
        r_avg = 0.5 * (ra0 + rb0)
        for c in range(1, 4):
            phi = (math.pi * 0.5) * (c / 4.0)
            dist = -r_avg * math.cos(phi)
            s = math.sin(phi)
            ctr = centers[0] + tan0 * dist
            ring = []
            for i in range(segments):
                a = 2.0 * math.pi * i / segments
                pt = ctr + n0 * (ra0 * s * math.cos(a)) + b0 * (rb0 * s * math.sin(a))
                ring.append(bm.verts.new(pt))
            ring_verts.append(ring)

    for idx, ctr in enumerate(centers):
        _, n_vec, b_vec = frames[idx]
        ra, rb = radii_a[idx], radii_b[idx]
        ring = []
        for i in range(segments):
            a = 2.0 * math.pi * i / segments
            pt = ctr + n_vec * (ra * math.cos(a)) + b_vec * (rb * math.sin(a))
            ring.append(bm.verts.new(pt))
        ring_verts.append(ring)

    if cap_end:
        tan1, n1, b1 = frames[-1]
        ra1, rb1 = radii_a[-1], radii_b[-1]
        r_avg = 0.5 * (ra1 + rb1)
        for c in range(1, 4):
            phi = (math.pi * 0.5) * (1.0 - c / 4.0)
            dist = r_avg * math.cos(phi)
            s = math.sin(phi)
            ctr = centers[-1] + tan1 * dist
            ring = []
            for i in range(segments):
                a = 2.0 * math.pi * i / segments
                pt = ctr + n1 * (ra1 * s * math.cos(a)) + b1 * (rb1 * s * math.sin(a))
                ring.append(bm.verts.new(pt))
            ring_verts.append(ring)

    for idx in range(len(ring_verts) - 1):
        ra_r, rb_r = ring_verts[idx], ring_verts[idx + 1]
        for i in range(segments):
            j = (i + 1) % segments
            bm.faces.new((ra_r[i], ra_r[j], rb_r[j], rb_r[i]))

    if cap_start:
        tan0 = frames[0][0]
        pole = bm.verts.new(centers[0] - tan0 * (0.5 * (radii_a[0] + radii_b[0])))
        for i in range(segments):
            j = (i + 1) % segments
            bm.faces.new((ring_verts[0][j], ring_verts[0][i], pole))

    if cap_end:
        tan1 = frames[-1][0]
        pole = bm.verts.new(centers[-1] + tan1 * (0.5 * (radii_a[-1] + radii_b[-1])))
        for i in range(segments):
            j = (i + 1) % segments
            bm.faces.new((ring_verts[-1][i], ring_verts[-1][j], pole))

    return _new_mesh_obj(name, bm, mats)


def _create_torso(mats: dict[str, bpy.types.Material]) -> tuple[bpy.types.Object, list[tuple[float, float, float, float]]]:
    torso_ctrl = [
        (0.36, 0.14, 0.13, 0.000),
        (0.41, 0.30, 0.27, -0.008),
        (0.50, 0.45, 0.40, -0.022),
        (0.64, 0.54, 0.46, -0.040),
        (0.80, 0.575, 0.485, -0.048),
        (0.98, 0.545, 0.455, -0.042),
        (1.16, 0.490, 0.405, -0.028),
        (1.34, 0.425, 0.345, -0.014),
        (1.50, 0.340, 0.275, -0.004),
        (1.61, 0.235, 0.195, -0.004),
        (1.67, 0.145, 0.125, -0.008),
    ]
    torso_rings = _catmull_rom_sample(torso_ctrl, samples_per_seg=4)

    bm = bmesh.new()
    segments = 48
    rings: list[list[bmesh.types.BMVert]] = []
    for z, rx, ry, y_off in torso_rings:
        seam_dip = 0.0040 * math.exp(-(((z - 1.175) / 0.009) ** 2))
        ring = []
        for i in range(segments):
            a = 2.0 * math.pi * i / segments
            x = (rx - seam_dip) * math.cos(a)
            y = y_off + (ry - seam_dip) * math.sin(a)
            ring.append(bm.verts.new((x, y, z)))
        rings.append(ring)

    torso_mats = [mats["vinyl"]]

    for r_i in range(len(rings) - 1):
        r0, r1 = rings[r_i], rings[r_i + 1]
        for i in range(segments):
            j = (i + 1) % segments
            f = bm.faces.new((r0[i], r0[j], r1[j], r1[i]))
            f.material_index = 0

    z0, _, _, y0 = torso_rings[0]
    c_bot = bm.verts.new((0.0, y0, z0 - 0.01))
    for i in range(segments):
        j = (i + 1) % segments
        bm.faces.new((rings[0][j], rings[0][i], c_bot))

    z1, _, _, y1 = torso_rings[-1]
    c_top = bm.verts.new((0.0, y1, z1 + 0.01))
    for i in range(segments):
        j = (i + 1) % segments
        bm.faces.new((rings[-1][i], rings[-1][j], c_top))

    return _new_mesh_obj("Torso", bm, torso_mats), torso_rings


def _sample_torso_surface(
    torso_rings: list[tuple[float, float, float, float]], z_target: float, angle: float
) -> tuple[Vector, Vector]:
    def eval_ring(z_val: float) -> tuple[float, float, float]:
        for i in range(len(torso_rings) - 1):
            z0, rx0, ry0, y0 = torso_rings[i]
            z1, rx1, ry1, y1 = torso_rings[i + 1]
            if z0 <= z_val <= z1 and z1 > z0:
                t = (z_val - z0) / (z1 - z0)
                return (
                    rx0 + (rx1 - rx0) * t,
                    ry0 + (ry1 - ry0) * t,
                    y0 + (y1 - y0) * t,
                )
        _, rx, ry, y0 = torso_rings[-1]
        return rx, ry, y0

    def pt_at(z_v: float, a_v: float) -> Vector:
        rx, ry, y_off = eval_ring(z_v)
        return Vector((rx * math.cos(a_v), y_off + ry * math.sin(a_v), z_v))

    p = pt_at(z_target, angle)
    da = 0.02
    dz = 0.02
    tan_a = (pt_at(z_target, angle + da) - pt_at(z_target, angle - da)).normalized()
    tan_z = (pt_at(z_target + dz, angle) - pt_at(z_target - dz, angle)).normalized()
    normal = tan_a.cross(tan_z).normalized()
    if normal.dot(Vector((p.x, p.y, 0.0))) < 0:
        normal = -normal
    return p, normal


def _create_chest_screen_mesh(
    torso_rings: list[tuple[float, float, float, float]],
    mat: bpy.types.Material,
) -> bpy.types.Object:
    """Create a curved UV-mapped screen patch conforming tightly to Baymax's front belly/chest.

    U runs 0..1 left-to-right facing Baymax (-X to +X); V runs 0..1 bottom-to-top (Z=0.72..1.34).
    """
    cols = 24
    rows = 20
    z_min = 0.72
    z_max = 1.34
    angle_span = 0.60  # radians left and right of front center (-pi/2)
    normal_offset = 0.0055

    bm = bmesh.new()
    uv_layer = bm.loops.layers.uv.new("UVMap")

    grid: list[list[bmesh.types.BMVert]] = []
    for r in range(rows + 1):
        v_frac = r / rows
        z_val = z_min + (z_max - z_min) * v_frac
        row_verts: list[bmesh.types.BMVert] = []
        for c in range(cols + 1):
            u_frac = c / cols
            # -pi/2 - span is -X (viewer left), -pi/2 + span is +X (viewer right)
            angle = -math.pi * 0.5 + (2.0 * u_frac - 1.0) * angle_span
            pos, normal = _sample_torso_surface(torso_rings, z_val, angle)
            row_verts.append(bm.verts.new(pos + normal * normal_offset))
        grid.append(row_verts)

    for r in range(rows):
        for c in range(cols):
            v00 = grid[r][c]
            v10 = grid[r][c + 1]
            v11 = grid[r + 1][c + 1]
            v01 = grid[r + 1][c]
            face = bm.faces.new((v00, v10, v11, v01))
            u0, u1 = c / cols, (c + 1) / cols
            v0, v1 = r / rows, (r + 1) / rows
            uvs = [(u0, v0), (u1, v0), (u1, v1), (u0, v1)]
            for loop, uv in zip(face.loops, uvs):
                loop[uv_layer].uv = uv

    # Ensure face normals face strictly outward (-Y)
    for face in bm.faces:
        if face.normal.y > 0.0:
            face.normal_flip()

    mesh = bpy.data.meshes.new("ChestScreen_Mesh")
    bm.to_mesh(mesh)
    bm.free()
    for poly in mesh.polygons:
        poly.use_smooth = True
    obj = bpy.data.objects.new("ChestScreen_Mesh", mesh)
    bpy.context.collection.objects.link(obj)
    obj.data.materials.append(mat)
    return obj


def _create_chest_port(
    torso_rings: list[tuple[float, float, float, float]],
    mats: dict[str, bpy.types.Material],
) -> list[tuple[bpy.types.Object, str]]:
    parts: list[tuple[bpy.types.Object, str]] = []
    port_pos, normal = _sample_torso_surface(torso_rings, z_target=1.415, angle=-math.pi * 0.5 + 0.48)
    rot_quat = Vector((0.0, 0.0, 1.0)).rotation_difference(normal)
    rot_mat = rot_quat.to_matrix().to_4x4()

    x_ax = (rot_mat @ Vector((1.0, 0.0, 0.0))).normalized()
    y_ax = (rot_mat @ Vector((0.0, 1.0, 0.0))).normalized()

    def make_disc(name: str, radius: float, depth: float, offset_n: float, mat: bpy.types.Material) -> bpy.types.Object:
        bm = bmesh.new()
        bmesh.ops.create_cone(
            bm,
            cap_ends=True,
            cap_tris=False,
            segments=36,
            radius1=radius,
            radius2=radius * 0.97,
            depth=depth,
        )
        m = Matrix.Translation(port_pos + normal * offset_n) @ rot_mat
        bmesh.ops.transform(bm, matrix=m, verts=bm.verts)
        return _new_mesh_obj(name, bm, [mat])

    parts.append((make_disc("ChestPort_Outline", 0.062, 0.022, -0.007, mats["seam"]), "Chest"))
    parts.append((make_disc("ChestPort_Disc", 0.058, 0.022, -0.0055, mats["vinyl"]), "Chest"))

    slot_pts_2d = [
        (-0.054, -0.005),
        (-0.022, -0.005),
        (-0.012, 0.012),
        (0.012, 0.012),
        (0.022, -0.005),
        (0.054, -0.005),
    ]
    bm_slot = bmesh.new()
    rad = 0.0020
    segs = 8
    prev_ring = None
    for idx, (u, v) in enumerate(slot_pts_2d):
        ctr = port_pos + normal * 0.006 + x_ax * u + y_ax * v
        if idx < len(slot_pts_2d) - 1:
            du = slot_pts_2d[idx + 1][0] - u
            dv = slot_pts_2d[idx + 1][1] - v
        else:
            du = u - slot_pts_2d[idx - 1][0]
            dv = v - slot_pts_2d[idx - 1][1]
        tan = (x_ax * du + y_ax * dv).normalized()
        side_v = normal.cross(tan).normalized()
        ring = []
        for s in range(segs):
            a = 2.0 * math.pi * s / segs
            ring.append(bm_slot.verts.new(ctr + (side_v * math.cos(a) + normal * math.sin(a)) * rad))
        if prev_ring is not None:
            for s in range(segs):
                sn = (s + 1) % segs
                bm_slot.faces.new((prev_ring[s], prev_ring[sn], ring[sn], ring[s]))
        prev_ring = ring
    parts.append((_new_mesh_obj("ChestPort_SlotLine", bm_slot, [mats["seam"]]), "Chest"))
    return parts


def _create_leg_parts(side: str, sign: float, mats: dict[str, bpy.types.Material]) -> list[tuple[bpy.types.Object, str]]:
    bm = bmesh.new()
    segments = 32
    leg_ctrl = [
        (0.000, 0.165, 0.112, 0.135, -0.018),
        (0.025, 0.172, 0.138, 0.162, -0.018),
        (0.085, 0.184, 0.164, 0.184, -0.014),
        (0.185, 0.200, 0.188, 0.204, -0.008),
        (0.310, 0.214, 0.204, 0.216, -0.004),
        (0.425, 0.220, 0.212, 0.220, -0.002),
        (0.515, 0.212, 0.202, 0.206, 0.000),
    ]
    leg_profile = _catmull_rom_sample(leg_ctrl, samples_per_seg=3)
    leg_profile[0] = (0.0, leg_profile[0][1], leg_profile[0][2], leg_profile[0][3], leg_profile[0][4])

    rings = []
    for z, cx_abs, rx, ry, y_off in leg_profile:
        z_clamped = max(0.0, z)
        cx = sign * cx_abs
        ring = []
        for i in range(segments):
            a = 2.0 * math.pi * i / segments
            x_raw = cx + rx * math.cos(a)
            x = max(0.005, x_raw) if sign > 0 else min(-0.005, x_raw)
            y = y_off + ry * math.sin(a)
            ring.append(bm.verts.new((x, y, z_clamped)))
        rings.append(ring)

    leg_mats = [mats["vinyl"], mats["patch"]]
    for r_i in range(len(rings) - 1):
        r0, r1 = rings[r_i], rings[r_i + 1]
        z_mid = 0.5 * (leg_profile[r_i][0] + leg_profile[r_i + 1][0])
        is_toe_cap = z_mid < 0.055
        for i in range(segments):
            j = (i + 1) % segments
            f = bm.faces.new((r0[i], r0[j], r1[j], r1[i]))
            f.material_index = 1 if is_toe_cap else 0

    sole_center = bm.verts.new((sign * leg_profile[0][1], leg_profile[0][4], 0.0))
    for i in range(segments):
        j = (i + 1) % segments
        f = bm.faces.new((rings[0][j], rings[0][i], sole_center))
        f.material_index = 1

    top_center = bm.verts.new((sign * leg_profile[-1][1], 0.0, 0.54))
    for i in range(segments):
        j = (i + 1) % segments
        f = bm.faces.new((rings[-1][i], rings[-1][j], top_center))
        f.material_index = 0

    return [(_new_mesh_obj(f"Leg_{side}", bm, leg_mats), f"LEG_{side}")]


def _create_arm_parts(side: str, sign: float, mats: dict[str, bpy.types.Material]) -> list[tuple[bpy.types.Object, str]]:
    parts: list[tuple[bpy.types.Object, str]] = []

    arm_ctrl = [
        (sign * 0.27, -0.008, 1.48, 0.100, 0.095),
        (sign * 0.40, -0.010, 1.38, 0.128, 0.118),
        (sign * 0.52, -0.012, 1.20, 0.155, 0.145),
        (sign * 0.62, -0.014, 0.99, 0.182, 0.172),
        (sign * 0.69, -0.018, 0.80, 0.194, 0.184),
        (sign * 0.69, -0.024, 0.66, 0.174, 0.160),
        (sign * 0.65, -0.032, 0.57, 0.132, 0.114),
    ]
    arm_tube = _create_spline_tube(
        f"Arm_{side}",
        arm_ctrl,
        [mats["vinyl"]],
        segments=30,
        samples_per_seg=4,
    )
    parts.append((arm_tube, f"ARM_{side}"))

    palm = _create_ellipsoid(
        f"Palm_{side}",
        (sign * 0.635, -0.032, 0.545),
        (0.095, 0.112, 0.095),
        mats["vinyl"],
        u_segs=22,
        v_segs=16,
        rot_euler=(0.04, sign * 0.18, 0.0),
    )
    parts.append((palm, f"Hand_{side}"))

    thumb_base = _create_ellipsoid(
        f"ThumbBase_{side}",
        (sign * 0.595, -0.095, 0.535),
        (0.058, 0.056, 0.056),
        mats["vinyl"],
        u_segs=18,
        v_segs=14,
    )
    parts.append((thumb_base, f"Hand_{side}"))

    # Articulated thumb weighted cleanly from Hand_{side} knuckle -> Thumb_{side}
    thumb = _create_spline_tube(
        f"Thumb_{side}",
        [
            (sign * 0.585, -0.105, 0.525, 0.036, 0.036),
            (sign * 0.562, -0.125, 0.478, 0.033, 0.033),
            (sign * 0.540, -0.118, 0.445, 0.028, 0.028),
        ],
        [mats["vinyl"]],
        segments=16,
        samples_per_seg=2,
    )
    parts.append((thumb, f"FINGER_Thumb_{side}"))

    # Articulated Index, Middle, Ring fingers weighted cleanly from Hand_{side} knuckle -> finger bone
    finger_specs = [
        ("Index", -0.055, 0.428, 0.036, 0.028),
        ("Middle", -0.005, 0.418, 0.038, 0.029),
        ("Ring", 0.045, 0.432, 0.035, 0.027),
    ]
    for fname, y_rel, tip_z, r_base, r_tip in finger_specs:
        finger = _create_spline_tube(
            f"Finger_{fname}_{side}",
            [
                (sign * 0.655, -0.030 + y_rel, 0.520, r_base, r_base),
                (sign * 0.642, -0.036 + y_rel, 0.468, (r_base + r_tip) * 0.52, (r_base + r_tip) * 0.52),
                (sign * 0.598, -0.042 + y_rel, tip_z, r_tip, r_tip),
            ],
            [mats["vinyl"]],
            segments=16,
            samples_per_seg=2,
        )
        parts.append((finger, f"FINGER_{fname}_{side}"))

    return parts


def _create_head_and_face(mats: dict[str, bpy.types.Material]) -> list[tuple[bpy.types.Object, str]]:
    parts: list[tuple[bpy.types.Object, str]] = []

    bm = bmesh.new()
    bmesh.ops.create_uvsphere(bm, u_segments=44, v_segments=28, radius=1.0)
    head_center = Vector((0.0, -0.014, 1.792))
    rx, ry, rz = 0.210, 0.165, 0.148
    for v in bm.verts:
        nx, ny, nz = v.co.x, v.co.y, v.co.z
        cheek_boost = 1.0 + 0.055 * (1.0 - abs(nz)) * (nx * nx)
        bottom_tuck = 0.90 if nz < 0.0 else 1.0
        front_flatten = 0.95 if ny < 0.0 else 1.0
        v.co = Vector(
            (
                head_center.x + nx * rx * cheek_boost,
                head_center.y + ny * ry * front_flatten,
                head_center.z + nz * rz * bottom_tuck,
            )
        )
    parts.append((_new_mesh_obj("Head", bm, [mats["vinyl"]]), "Head"))

    def face_y(x: float, z: float) -> float:
        dx = x / (rx * 1.01)
        dz_scale = rz * (0.90 if z < head_center.z else 1.0)
        dz = (z - head_center.z) / dz_scale
        inside = max(0.05, 1.0 - dx * dx - dz * dz)
        return head_center.y - (ry * 0.95) * math.sqrt(inside)

    eye_z = 1.805
    eye_x = 0.080

    for side, sign in (("L", 1.0), ("R", -1.0)):
        ex = sign * eye_x
        ey = face_y(ex, eye_z) - 0.001
        eye = _create_ellipsoid(
            f"Eye_{side}",
            (ex, ey, eye_z),
            (0.0255, 0.012, 0.0265),
            mats["eye"],
            u_segs=24,
            v_segs=16,
            rot_euler=(0.0, 0.0, sign * 0.28),
        )
        parts.append((eye, f"EyeBlink_{side}"))

    bm_bridge = bmesh.new()
    steps = 18
    tube_segs = 12
    bridge_rad = 0.0040
    bridge_rings = []
    for s in range(steps + 1):
        t = s / steps
        x = -eye_x + (2.0 * eye_x) * t
        y = face_y(x, eye_z) - 0.0022
        dx_step = 0.005
        dy_step = face_y(x + dx_step, eye_z) - face_y(x - dx_step, eye_z)
        tan = Vector((2.0 * dx_step, dy_step, 0.0)).normalized()
        up = Vector((0.0, 0.0, 1.0))
        out = tan.cross(up).normalized()
        ring = []
        for i in range(tube_segs):
            a = 2.0 * math.pi * i / tube_segs
            pt = Vector((x, y, eye_z)) + (out * math.cos(a) + up * math.sin(a)) * bridge_rad
            ring.append(bm_bridge.verts.new(pt))
        bridge_rings.append(ring)

    for idx in range(len(bridge_rings) - 1):
        r0, r1 = bridge_rings[idx], bridge_rings[idx + 1]
        for i in range(tube_segs):
            j = (i + 1) % tube_segs
            bm_bridge.faces.new((r0[i], r0[j], r1[j], r1[i]))

    parts.append((_new_mesh_obj("Eye_Bridge", bm_bridge, [mats["eye"]]), "Head"))
    return parts


def build_baymax_parts(
    mats: dict[str, bpy.types.Material],
) -> tuple[list[tuple[bpy.types.Object, str]], bpy.types.Object]:
    parts: list[tuple[bpy.types.Object, str]] = []
    torso, torso_rings = _create_torso(mats)
    parts.append((torso, "TORSO"))

    parts.extend(_create_chest_port(torso_rings, mats))
    parts.extend(_create_head_and_face(mats))
    parts.extend(_create_leg_parts("L", 1.0, mats))
    parts.extend(_create_leg_parts("R", -1.0, mats))
    parts.extend(_create_arm_parts("L", 1.0, mats))
    parts.extend(_create_arm_parts("R", -1.0, mats))

    screen_obj = _create_chest_screen_mesh(torso_rings, mats["screen"])
    return parts, screen_obj


def build_armature() -> bpy.types.Object:
    arm_data = bpy.data.armatures.new("BaymaxArmature")
    arm_obj = bpy.data.objects.new("BaymaxArmature", arm_data)
    bpy.context.collection.objects.link(arm_obj)
    bpy.context.view_layer.objects.active = arm_obj
    bpy.ops.object.mode_set(mode="EDIT")

    eb = arm_data.edit_bones

    def add_bone(
        name: str,
        head: tuple[float, float, float],
        tail: tuple[float, float, float],
        parent_name: str | None = None,
        align_z: Vector | None = None,
    ) -> bpy.types.EditBone:
        bone = eb.new(name)
        bone.head = Vector(head)
        bone.tail = Vector(tail)
        if parent_name is not None:
            bone.parent = eb[parent_name]
        if align_z is not None:
            bone.align_roll(align_z)
        return bone

    back_vec = Vector((0.0, 1.0, 0.0))
    add_bone("Root", (0.0, 0.0, 0.0), (0.0, 0.0, 0.24), align_z=back_vec)
    add_bone("Pelvis", (0.0, 0.0, 0.48), (0.0, 0.0, 0.78), "Root", align_z=back_vec)
    add_bone("Spine", (0.0, 0.0, 0.78), (0.0, 0.0, 1.18), "Pelvis", align_z=back_vec)
    add_bone("Chest", (0.0, 0.0, 1.18), (0.0, 0.0, 1.60), "Spine", align_z=back_vec)
    add_bone("Neck", (0.0, -0.008, 1.60), (0.0, -0.012, 1.68), "Chest", align_z=back_vec)
    add_bone("Head", (0.0, -0.014, 1.68), (0.0, -0.014, 1.94), "Neck", align_z=back_vec)

    add_bone("EyeBlink_L", (0.080, -0.158, 1.805), (0.080, -0.158, 1.855), "Head", align_z=back_vec)
    add_bone("EyeBlink_R", (-0.080, -0.158, 1.805), (-0.080, -0.158, 1.855), "Head", align_z=back_vec)

    front_vec = Vector((0.0, -1.0, 0.0))
    for side, sign in (("L", 1.0), ("R", -1.0)):
        add_bone(
            f"Shoulder_{side}",
            (sign * 0.26, -0.008, 1.48),
            (sign * 0.42, -0.010, 1.36),
            "Chest",
            align_z=front_vec,
        )
        add_bone(
            f"UpperArm_{side}",
            (sign * 0.42, -0.010, 1.36),
            (sign * 0.62, -0.014, 0.99),
            f"Shoulder_{side}",
            align_z=front_vec,
        )
        add_bone(
            f"Forearm_{side}",
            (sign * 0.62, -0.014, 0.99),
            (sign * 0.65, -0.032, 0.58),
            f"UpperArm_{side}",
            align_z=front_vec,
        )
        add_bone(
            f"Hand_{side}",
            (sign * 0.65, -0.032, 0.58),
            (sign * 0.62, -0.042, 0.46),
            f"Forearm_{side}",
            align_z=front_vec,
        )

        # 4 articulated finger bones per hand parented to Hand_{side}
        add_bone(
            f"Thumb_{side}",
            (sign * 0.585, -0.105, 0.525),
            (sign * 0.540, -0.118, 0.445),
            f"Hand_{side}",
            align_z=front_vec,
        )
        add_bone(
            f"Index_{side}",
            (sign * 0.655, -0.085, 0.520),
            (sign * 0.598, -0.097, 0.428),
            f"Hand_{side}",
            align_z=front_vec,
        )
        add_bone(
            f"Middle_{side}",
            (sign * 0.655, -0.035, 0.520),
            (sign * 0.598, -0.047, 0.418),
            f"Hand_{side}",
            align_z=front_vec,
        )
        add_bone(
            f"Ring_{side}",
            (sign * 0.655, 0.015, 0.520),
            (sign * 0.598, 0.003, 0.432),
            f"Hand_{side}",
            align_z=front_vec,
        )

        add_bone(
            f"Thigh_{side}",
            (sign * 0.21, 0.0, 0.46),
            (sign * 0.19, 0.0, 0.24),
            "Pelvis",
            align_z=front_vec,
        )
        add_bone(
            f"Shin_{side}",
            (sign * 0.19, 0.0, 0.24),
            (sign * 0.17, 0.0, 0.08),
            f"Thigh_{side}",
            align_z=front_vec,
        )
        add_bone(
            f"Foot_{side}",
            (sign * 0.17, 0.0, 0.08),
            (sign * 0.17, -0.10, 0.03),
            f"Shin_{side}",
        )

    bpy.ops.object.mode_set(mode="OBJECT")
    return arm_obj


def _smoothstep(edge0: float, edge1: float, x: float) -> float:
    if edge1 == edge0:
        return 1.0 if x >= edge1 else 0.0
    t = max(0.0, min(1.0, (x - edge0) / (edge1 - edge0)))
    return t * t * (3.0 - 2.0 * t)


def _assign_part_weights(obj: bpy.types.Object, weight_mode: str) -> None:
    groups: dict[str, bpy.types.VertexGroup] = {}

    def add_w(bone_name: str, v_idx: int, weight: float) -> None:
        if weight <= 1e-4:
            return
        vg = groups.get(bone_name)
        if vg is None:
            vg = obj.vertex_groups.new(name=bone_name)
            groups[bone_name] = vg
        vg.add([v_idx], weight, "REPLACE")

    for v in obj.data.vertices:
        z = v.co.z
        if weight_mode == "TORSO":
            w_chest = _smoothstep(1.02, 1.34, z)
            w_pelvis = 1.0 - _smoothstep(0.56, 0.88, z)
            w_spine = max(0.0, 1.0 - w_chest - w_pelvis)
            total = w_pelvis + w_spine + w_chest
            add_w("Pelvis", v.index, w_pelvis / total)
            add_w("Spine", v.index, w_spine / total)
            add_w("Chest", v.index, w_chest / total)
        elif weight_mode.startswith("LEG_"):
            side = weight_mode.split("_")[1]
            w_thigh = _smoothstep(0.18, 0.32, z)
            w_foot = 1.0 - _smoothstep(0.05, 0.12, z)
            w_shin = max(0.0, 1.0 - w_thigh - w_foot)
            total = w_thigh + w_shin + w_foot
            add_w(f"Thigh_{side}", v.index, w_thigh / total)
            add_w(f"Shin_{side}", v.index, w_shin / total)
            add_w(f"Foot_{side}", v.index, w_foot / total)
        elif weight_mode.startswith("ARM_"):
            side = weight_mode.split("_")[1]
            w_chest = _smoothstep(1.42, 1.54, z)
            w_sh = _smoothstep(1.24, 1.44, z) * (1.0 - w_chest)
            w_up = _smoothstep(0.90, 1.12, z) * (1.0 - w_chest - w_sh)
            w_ha = 1.0 - _smoothstep(0.54, 0.65, z)
            w_lo = max(0.0, 1.0 - w_chest - w_sh - w_up - w_ha)
            total = w_chest + w_sh + w_up + w_lo + w_ha
            add_w("Chest", v.index, w_chest / total)
            add_w(f"Shoulder_{side}", v.index, w_sh / total)
            add_w(f"UpperArm_{side}", v.index, w_up / total)
            add_w(f"Forearm_{side}", v.index, w_lo / total)
            add_w(f"Hand_{side}", v.index, w_ha / total)
        elif weight_mode.startswith("FINGER_"):
            _, fname, side = weight_mode.split("_")
            # Blend smoothly at knuckle (z=0.525..0.485) so fingers flex cleanly without tearing
            w_hand = _smoothstep(0.490, 0.530, z)
            w_finger = 1.0 - w_hand
            add_w(f"Hand_{side}", v.index, w_hand)
            add_w(f"{fname}_{side}", v.index, w_finger)
        else:
            add_w(weight_mode, v.index, 1.0)


def join_and_bind_meshes(
    parts: list[tuple[bpy.types.Object, str]],
    screen_obj: bpy.types.Object,
    arm_obj: bpy.types.Object,
) -> tuple[bpy.types.Object, bpy.types.Object]:
    for obj, weight_mode in parts:
        _assign_part_weights(obj, weight_mode)

    bpy.ops.object.select_all(action="DESELECT")
    for obj, _ in parts:
        obj.select_set(True)
    bpy.context.view_layer.objects.active = parts[0][0]
    bpy.ops.object.join()

    baymax_mesh = bpy.context.view_layer.objects.active
    baymax_mesh.name = "Baymax_Mesh"
    baymax_mesh.parent = arm_obj
    arm_mod = baymax_mesh.modifiers.new(name="Armature", type="ARMATURE")
    arm_mod.object = arm_obj

    # Bind ChestScreen_Mesh separately with IDENTICAL Torso weights so it sways & breathes 1:1
    _assign_part_weights(screen_obj, "TORSO")
    screen_obj.parent = arm_obj
    screen_mod = screen_obj.modifiers.new(name="Armature", type="ARMATURE")
    screen_mod.object = arm_obj

    return baymax_mesh, screen_obj


def _reset_pose(arm_obj: bpy.types.Object) -> None:
    for pb in arm_obj.pose.bones:
        pb.rotation_mode = "XYZ"
        pb.location = (0.0, 0.0, 0.0)
        pb.rotation_euler = (0.0, 0.0, 0.0)
        pb.scale = (1.0, 1.0, 1.0)


def _key_bones(
    arm_obj: bpy.types.Object,
    frame: int,
    poses: dict[str, dict[str, tuple[float, float, float]]],
    all_animated_bones: list[str],
) -> None:
    _reset_pose(arm_obj)
    for bone_name, channels in poses.items():
        pb = arm_obj.pose.bones[bone_name]
        if "rot" in channels:
            rx, ry, rz = channels["rot"]
            pb.rotation_euler = (math.radians(rx), math.radians(ry), math.radians(rz))
        if "loc" in channels:
            pb.location = channels["loc"]
        if "scale" in channels:
            pb.scale = channels["scale"]

    for bone_name in all_animated_bones:
        pb = arm_obj.pose.bones[bone_name]
        pb.keyframe_insert(data_path="rotation_euler", frame=frame)
        pb.keyframe_insert(data_path="location", frame=frame)
        pb.keyframe_insert(data_path="scale", frame=frame)


def _sway_pose(shift: float, lean_deg: float = 4.0) -> dict[str, dict[str, tuple[float, float, float]]]:
    """Build a natural left-right Baymax marshmallow upper-body sway with 0mm foot slide.

    Because Thigh/Shin/Foot branch from Pelvis (below Spine), driving lateral sway through Spine
    and Chest rocks the entire plump belly, chest, arms, and head smoothly left/right while keeping
    feet 100% locked flat at Z = 0. Spine local +X points toward -X_world and local +Y points +Z_world.
    """
    return {
        "Spine": {
            "loc": (-shift, -abs(shift) * 0.14, 0.0),
            "rot": (0.0, 0.0, -lean_deg * 0.85),
        },
        "Chest": {"rot": (0.0, 0.0, -lean_deg * 0.65)},
        "Head": {"rot": (0.0, 0.0, lean_deg * 0.70)},
    }


def _merge_poses(
    *pose_dicts: dict[str, dict[str, tuple[float, float, float]]],
) -> dict[str, dict[str, tuple[float, float, float]]]:
    merged: dict[str, dict[str, tuple[float, float, float]]] = {}
    for pd in pose_dicts:
        for bone, chans in pd.items():
            if bone not in merged:
                merged[bone] = dict(chans)
                continue
            dst = merged[bone]
            for ch, val in chans.items():
                if ch in dst and ch in {"rot", "loc"}:
                    dst[ch] = (dst[ch][0] + val[0], dst[ch][1] + val[1], dst[ch][2] + val[2])
                else:
                    dst[ch] = val
    return merged


def _fingers_pose(
    side: str,
    *,
    thumb: tuple[float, float, float] = (0.0, 0.0, 0.0),
    index: tuple[float, float, float] = (0.0, 0.0, 0.0),
    middle: tuple[float, float, float] = (0.0, 0.0, 0.0),
    ring: tuple[float, float, float] = (0.0, 0.0, 0.0),
) -> dict[str, dict[str, tuple[float, float, float]]]:
    return {
        f"Thumb_{side}": {"rot": thumb},
        f"Index_{side}": {"rot": index},
        f"Middle_{side}": {"rot": middle},
        f"Ring_{side}": {"rot": ring},
    }


def _key_blink_frames(
    arm_obj: bpy.types.Object,
    blink_frames: list[int],
    end_frame: int,
    *,
    rest_scale_y: float = 1.0,
    closed_scale_y: float = 0.05,
    half_width: int = 3,
) -> None:
    """Key crisp vertical eye blinks (scale Y -> 0.05) per Design Bible Section 2A."""
    eye_bones = ("EyeBlink_L", "EyeBlink_R")

    def set_eyes(frame: int, scale_y: float) -> None:
        for bname in eye_bones:
            pb = arm_obj.pose.bones[bname]
            pb.scale = (1.0, scale_y, 1.0)
            pb.keyframe_insert(data_path="scale", frame=frame)

    set_eyes(1, rest_scale_y)
    for bf in blink_frames:
        set_eyes(max(2, bf - half_width), rest_scale_y)
        set_eyes(bf, closed_scale_y)
        set_eyes(min(end_frame - 1, bf + half_width), rest_scale_y)
    set_eyes(end_frame, rest_scale_y)


def build_animations(arm_obj: bpy.types.Object) -> None:
    bpy.context.scene.render.fps = 30
    bpy.context.view_layer.objects.active = arm_obj
    bpy.ops.object.mode_set(mode="POSE")

    # Animate Spine upward + arms/fingers so Pelvis/Thigh/Shin/Foot remain 100% locked flat on Z=0
    animated_bones = [
        "Spine",
        "Chest",
        "Neck",
        "Head",
        "Shoulder_L",
        "UpperArm_L",
        "Forearm_L",
        "Hand_L",
        "Thumb_L",
        "Index_L",
        "Middle_L",
        "Ring_L",
        "Shoulder_R",
        "UpperArm_R",
        "Forearm_R",
        "Hand_R",
        "Thumb_R",
        "Index_R",
        "Middle_R",
        "Ring_R",
    ]

    if arm_obj.animation_data is None:
        arm_obj.animation_data_create()

    def make_clip(
        name: str,
        end_frame: int,
        keyframes: list[tuple[int, dict[str, dict[str, tuple[float, float, float]]]]],
        blink_frames: list[int] | None = None,
        *,
        eye_rest_scale_y: float = 1.0,
        blink_half_width: int = 3,
    ) -> None:
        action = bpy.data.actions.new(name=name)
        action.use_fake_user = True
        arm_obj.animation_data.action = action
        for frame, pose in keyframes:
            _key_bones(arm_obj, frame, pose, animated_bones)
        _key_blink_frames(
            arm_obj,
            blink_frames or [],
            end_frame,
            rest_scale_y=eye_rest_scale_y,
            half_width=blink_half_width,
        )

        track = arm_obj.animation_data.nla_tracks.new()
        track.name = name
        strip = track.strips.new(name, 1, action)
        strip.action_frame_start = 1
        strip.action_frame_end = end_frame
        if hasattr(strip, "action_slot") and hasattr(action, "slots") and len(action.slots) > 0:
            strip.action_slot = action.slots[0]
        track.mute = False

    # Axis signs verified visually in Blender 5.2 renders & matched to Big Hero 6 video (00:00-00:29):
    # - L arm (+X, viewer right): UpperArm_L rot_z > 0 swings OUTWARD; rot_z < 0 inward
    # - R arm (-X, viewer left):  UpperArm_R rot_z < 0 swings OUTWARD; rot_z > 0 inward
    # - UpperArm/Forearm rot_x > 0 lifts arm FORWARD & UP toward viewer (-Y)
    # - Forearm rot_y turns palm toward viewer: R hand rot_y > 0 opens palm flat forward; L hand rot_y < 0 opens forward
    # - Fingers: L hand rot_z > 0 opens/splays outward, rot_z < 0 curls inward;
    #            R hand rot_z < 0 opens/splays outward, rot_z > 0 curls inward

    # 1. Idle (150 frames = 5.0s): slow plush inflatable left-right sway + calm heavy arms + soft finger relaxation
    idle_center = _merge_poses(
        {
            "UpperArm_L": {"rot": (2.0, 0.0, 2.5)},
            "Forearm_L": {"rot": (3.0, -3.0, 1.5)},
            "Hand_L": {"rot": (0.0, 0.0, 2.5)},
            "UpperArm_R": {"rot": (2.0, 0.0, -2.5)},
            "Forearm_R": {"rot": (3.0, 3.0, -1.5)},
            "Hand_R": {"rot": (0.0, 0.0, -2.5)},
        },
        _fingers_pose("L", thumb=(3.0, 0.0, 2.0), index=(0.0, 0.0, -5.0), middle=(0.0, 0.0, -7.0), ring=(0.0, 0.0, -9.0)),
        _fingers_pose("R", thumb=(3.0, 0.0, -2.0), index=(0.0, 0.0, 5.0), middle=(0.0, 0.0, 7.0), ring=(0.0, 0.0, 9.0)),
    )
    idle_left = _merge_poses(
        _sway_pose(-0.028, -3.2),
        {
            "Spine": {"rot": (-1.0, 0.0, 0.0), "scale": (1.018, 1.009, 1.018)},
            "Chest": {"rot": (-1.0, 0.0, 0.0), "scale": (1.020, 1.009, 1.020)},
            "UpperArm_L": {"rot": (4.5, 0.0, 7.0)},
            "Forearm_L": {"rot": (6.0, -7.0, 2.5)},
            "Hand_L": {"rot": (2.5, 0.0, 5.0)},
            "UpperArm_R": {"rot": (1.5, 0.0, -2.5)},
            "Forearm_R": {"rot": (3.5, 3.0, -1.5)},
            "Hand_R": {"rot": (1.5, 0.0, -2.5)},
        },
        _fingers_pose("L", thumb=(8.0, 0.0, 7.0), index=(0.0, 0.0, 6.0), middle=(0.0, 0.0, 4.0), ring=(0.0, 0.0, 2.0)),
        _fingers_pose("R", thumb=(2.0, 0.0, -2.0), index=(0.0, 0.0, 8.0), middle=(0.0, 0.0, 10.0), ring=(0.0, 0.0, 12.0)),
    )
    idle_right = _merge_poses(
        _sway_pose(0.028, 3.2),
        {
            "Spine": {"rot": (-1.0, 0.0, 0.0), "scale": (1.018, 1.009, 1.018)},
            "Chest": {"rot": (-1.0, 0.0, 0.0), "scale": (1.020, 1.009, 1.020)},
            "UpperArm_L": {"rot": (1.5, 0.0, 2.5)},
            "Forearm_L": {"rot": (3.5, -3.0, 1.5)},
            "Hand_L": {"rot": (1.5, 0.0, 2.5)},
            "UpperArm_R": {"rot": (4.5, 0.0, -7.0)},
            "Forearm_R": {"rot": (6.0, 7.0, -2.5)},
            "Hand_R": {"rot": (2.5, 0.0, -5.0)},
        },
        _fingers_pose("L", thumb=(2.0, 0.0, 2.0), index=(0.0, 0.0, -8.0), middle=(0.0, 0.0, -10.0), ring=(0.0, 0.0, -12.0)),
        _fingers_pose("R", thumb=(8.0, 0.0, -7.0), index=(0.0, 0.0, -6.0), middle=(0.0, 0.0, -4.0), ring=(0.0, 0.0, -2.0)),
    )
    make_clip(
        "Idle",
        150,
        [
            (1, idle_center),
            (38, idle_left),
            (76, idle_center),
            (114, idle_right),
            (150, idle_center),
        ],
        blink_frames=[78],
    )

    # 2. Listening (120 frames = 4.0s): calm inquisitive head tilt (00:06 style) + soft plush sway + gentle open hands at sides
    listen_l = _merge_poses(
        _sway_pose(-0.024, -2.8),
        {
            "Spine": {"rot": (3.0, 0.0, 0.0), "scale": (1.012, 1.006, 1.012)},
            "Chest": {"rot": (2.2, 0.0, 0.0)},
            "Head": {"rot": (2.5, 2.0, 8.5)},
            "UpperArm_L": {"rot": (9.0, 0.0, 9.0)},
            "Forearm_L": {"rot": (12.0, -16.0, 4.0)},
            "Hand_L": {"rot": (4.0, -5.0, 8.0)},
            "UpperArm_R": {"rot": (7.0, 0.0, -8.0)},
            "Forearm_R": {"rot": (10.0, 14.0, -3.0)},
            "Hand_R": {"rot": (3.0, 4.0, -6.0)},
        },
        _fingers_pose("L", thumb=(10.0, 0.0, 10.0), index=(0.0, 0.0, 12.0), middle=(0.0, 0.0, 10.0), ring=(0.0, 0.0, 8.0)),
        _fingers_pose("R", thumb=(8.0, 0.0, -8.0), index=(0.0, 0.0, -10.0), middle=(0.0, 0.0, -8.0), ring=(0.0, 0.0, -6.0)),
    )
    listen_r = _merge_poses(
        _sway_pose(0.024, 2.8),
        {
            "Spine": {"rot": (3.6, 0.0, 0.0), "scale": (1.020, 1.009, 1.020)},
            "Chest": {"rot": (2.6, 0.0, 0.0), "scale": (1.016, 1.007, 1.016)},
            "Head": {"rot": (2.0, -2.0, 10.5)},
            "UpperArm_L": {"rot": (7.0, 0.0, 8.0)},
            "Forearm_L": {"rot": (10.0, -14.0, 3.0)},
            "Hand_L": {"rot": (3.0, -4.0, 6.0)},
            "UpperArm_R": {"rot": (9.0, 0.0, -9.0)},
            "Forearm_R": {"rot": (12.0, 16.0, -4.0)},
            "Hand_R": {"rot": (4.0, 5.0, -8.0)},
        },
        _fingers_pose("L", thumb=(8.0, 0.0, 8.0), index=(0.0, 0.0, 10.0), middle=(0.0, 0.0, 8.0), ring=(0.0, 0.0, 6.0)),
        _fingers_pose("R", thumb=(10.0, 0.0, -10.0), index=(0.0, 0.0, -12.0), middle=(0.0, 0.0, -10.0), ring=(0.0, 0.0, -8.0)),
    )
    make_clip(
        "Listening",
        120,
        [
            (1, listen_l),
            (61, listen_r),
            (120, listen_l),
        ],
        blink_frames=[86],
    )

    # 3. Looking (120 frames = 4.0s): deliberate slow head scan left-center-right + calm arms at sides so chest scan glows clear
    look_center = _merge_poses(
        {
            "Spine": {"rot": (2.0, 0.0, 0.0)},
            "Chest": {"rot": (1.2, 0.0, 0.0)},
            "Head": {"rot": (-1.0, 0.0, 0.0)},
            "UpperArm_L": {"rot": (5.0, 0.0, 7.0)},
            "Forearm_L": {"rot": (7.0, -10.0, 2.5)},
            "Hand_L": {"rot": (2.0, 0.0, 5.0)},
            "UpperArm_R": {"rot": (5.0, 0.0, -7.0)},
            "Forearm_R": {"rot": (7.0, 10.0, -2.5)},
            "Hand_R": {"rot": (2.0, 0.0, -5.0)},
        },
        _fingers_pose("L", thumb=(8.0, 0.0, 6.0), index=(0.0, 0.0, 8.0), middle=(0.0, 0.0, 6.0), ring=(0.0, 0.0, 4.0)),
        _fingers_pose("R", thumb=(8.0, 0.0, -6.0), index=(0.0, 0.0, -8.0), middle=(0.0, 0.0, -6.0), ring=(0.0, 0.0, -4.0)),
    )
    look_left = _merge_poses(
        _sway_pose(-0.028, -3.2),
        {
            "Spine": {"rot": (2.2, 3.0, 0.0), "scale": (1.012, 1.006, 1.012)},
            "Chest": {"rot": (1.6, 3.5, 0.0)},
            "Head": {"rot": (-2.0, 15.0, 3.0)},
            "UpperArm_L": {"rot": (8.0, 0.0, 10.0)},
            "Forearm_L": {"rot": (10.0, -14.0, 4.0)},
            "Hand_L": {"rot": (4.0, 0.0, 8.0)},
            "UpperArm_R": {"rot": (4.0, 0.0, -6.0)},
            "Forearm_R": {"rot": (6.0, 8.0, -2.0)},
        },
        _fingers_pose("L", thumb=(10.0, 0.0, 8.0), index=(0.0, 0.0, 12.0), middle=(0.0, 0.0, 10.0), ring=(0.0, 0.0, 8.0)),
        _fingers_pose("R", thumb=(5.0, 0.0, -5.0), index=(0.0, 0.0, -4.0), middle=(0.0, 0.0, -2.0), ring=(0.0, 0.0, 0.0)),
    )
    look_right = _merge_poses(
        _sway_pose(0.028, 3.2),
        {
            "Spine": {"rot": (2.2, -3.0, 0.0), "scale": (1.012, 1.006, 1.012)},
            "Chest": {"rot": (1.6, -3.5, 0.0)},
            "Head": {"rot": (-2.0, -15.0, -3.0)},
            "UpperArm_L": {"rot": (4.0, 0.0, 6.0)},
            "Forearm_L": {"rot": (6.0, -8.0, 2.0)},
            "UpperArm_R": {"rot": (8.0, 0.0, -10.0)},
            "Forearm_R": {"rot": (10.0, 14.0, -4.0)},
            "Hand_R": {"rot": (4.0, 0.0, -8.0)},
        },
        _fingers_pose("L", thumb=(5.0, 0.0, 5.0), index=(0.0, 0.0, 4.0), middle=(0.0, 0.0, 2.0), ring=(0.0, 0.0, 0.0)),
        _fingers_pose("R", thumb=(10.0, 0.0, -8.0), index=(0.0, 0.0, -12.0), middle=(0.0, 0.0, -10.0), ring=(0.0, 0.0, -8.0)),
    )
    make_clip(
        "Looking",
        120,
        [
            (1, look_center),
            (31, look_left),
            (61, look_center),
            (91, look_right),
            (120, look_center),
        ],
        blink_frames=[61],
    )

    # 4. Thinking (120 frames = 4.0s): calm rocking plush sway + pensive head tilt + right hand subtle finger articulation
    think_a = _merge_poses(
        _sway_pose(-0.026, -3.0),
        {
            "Spine": {"rot": (-0.8, 0.0, 0.0)},
            "Chest": {"rot": (-1.0, 0.0, 0.0)},
            "Head": {"rot": (4.0, 5.0, -7.5)},
            "UpperArm_R": {"rot": (24.0, 0.0, -14.0)},
            "Forearm_R": {"rot": (30.0, 24.0, 4.0)},
            "Hand_R": {"rot": (8.0, 10.0, -6.0)},
            "UpperArm_L": {"rot": (4.0, 0.0, 6.0)},
            "Forearm_L": {"rot": (6.0, -8.0, 2.0)},
            "Hand_L": {"rot": (2.0, 0.0, 4.0)},
        },
        _fingers_pose("R", thumb=(10.0, 0.0, -8.0), index=(0.0, 0.0, -18.0), middle=(0.0, 0.0, 12.0), ring=(0.0, 0.0, 18.0)),
        _fingers_pose("L", thumb=(4.0, 0.0, 4.0), index=(0.0, 0.0, -6.0), middle=(0.0, 0.0, -8.0), ring=(0.0, 0.0, -10.0)),
    )
    think_mid = _merge_poses(
        _sway_pose(0.026, 3.0),
        {
            "Spine": {"rot": (-1.5, 0.0, 0.0), "scale": (1.016, 1.008, 1.016)},
            "Chest": {"rot": (-1.5, 0.0, 0.0), "scale": (1.016, 1.008, 1.016)},
            "Head": {"rot": (2.5, 7.5, -9.5)},
            "UpperArm_R": {"rot": (29.0, 0.0, -17.0)},
            "Forearm_R": {"rot": (35.0, 30.0, 7.0)},
            "Hand_R": {"rot": (12.0, 12.0, 5.0)},
            "UpperArm_L": {"rot": (7.0, 0.0, 8.0)},
            "Forearm_L": {"rot": (9.0, -12.0, 3.0)},
            "Hand_L": {"rot": (4.0, 0.0, 6.0)},
        },
        _fingers_pose("R", thumb=(14.0, 0.0, -14.0), index=(0.0, 0.0, 12.0), middle=(0.0, 0.0, -18.0), ring=(0.0, 0.0, -14.0)),
        _fingers_pose("L", thumb=(8.0, 0.0, 8.0), index=(0.0, 0.0, 8.0), middle=(0.0, 0.0, 6.0), ring=(0.0, 0.0, 4.0)),
    )
    think_c = _merge_poses(
        _sway_pose(0.0, 0.0),
        {
            "Spine": {"rot": (-1.2, 0.0, 0.0), "scale": (1.008, 1.004, 1.008)},
            "Head": {"rot": (3.2, 6.0, -8.5)},
            "UpperArm_R": {"rot": (26.5, 0.0, -15.5)},
            "Forearm_R": {"rot": (32.5, 27.0, 5.5)},
            "Hand_R": {"rot": (10.0, 11.0, 0.0)},
            "UpperArm_L": {"rot": (5.5, 0.0, 7.0)},
            "Forearm_L": {"rot": (7.5, -10.0, 2.5)},
        },
        _fingers_pose("R", thumb=(10.0, 0.0, -10.0), index=(0.0, 0.0, -10.0), middle=(0.0, 0.0, -10.0), ring=(0.0, 0.0, 14.0)),
        _fingers_pose("L", thumb=(6.0, 0.0, 6.0), index=(0.0, 0.0, 2.0), middle=(0.0, 0.0, 0.0), ring=(0.0, 0.0, -2.0)),
    )
    make_clip(
        "Thinking",
        120,
        [
            (1, think_a),
            (31, think_c),
            (61, think_mid),
            (91, think_c),
            (120, think_a),
        ],
        blink_frames=[94],
    )

    # 5. Speaking (120 frames = 4.0s): calm, natural conversational talking posture (NO repeating wave!)
    #    Subtle alternating open-hand emphasis at lower torso + gentle plush sway and breathing.
    speak_calm_l = _merge_poses(
        _sway_pose(-0.022, -2.4),
        {
            "Spine": {"rot": (-0.6, 0.0, 0.0), "scale": (1.015, 1.007, 1.015)},
            "Chest": {"rot": (-0.5, 1.5, 0.0), "scale": (1.014, 1.006, 1.014)},
            "Head": {"rot": (0.8, -1.5, 2.5)},
            "UpperArm_R": {"rot": (12.0, 8.0, -10.0)},
            "Forearm_R": {"rot": (22.0, 18.0, -4.0)},
            "Hand_R": {"rot": (4.0, 6.0, -6.0)},
            "UpperArm_L": {"rot": (7.0, -4.0, 7.0)},
            "Forearm_L": {"rot": (12.0, -10.0, 2.5)},
            "Hand_L": {"rot": (2.0, -3.0, 4.0)},
        },
        _fingers_pose("R", thumb=(8.0, 0.0, -8.0), index=(0.0, 0.0, -10.0), middle=(0.0, 0.0, -8.0), ring=(0.0, 0.0, -6.0)),
        _fingers_pose("L", thumb=(5.0, 0.0, 5.0), index=(0.0, 0.0, 4.0), middle=(0.0, 0.0, 2.0), ring=(0.0, 0.0, 0.0)),
    )
    speak_calm_r = _merge_poses(
        _sway_pose(0.022, 2.4),
        {
            "Spine": {"rot": (-1.0, 0.0, 0.0), "scale": (1.020, 1.009, 1.020)},
            "Chest": {"rot": (-0.8, -1.5, 0.0), "scale": (1.018, 1.008, 1.018)},
            "Head": {"rot": (-0.4, 1.5, -2.5)},
            "UpperArm_R": {"rot": (7.0, 4.0, -7.0)},
            "Forearm_R": {"rot": (12.0, 10.0, -2.5)},
            "Hand_R": {"rot": (2.0, 3.0, -4.0)},
            "UpperArm_L": {"rot": (12.0, -8.0, 10.0)},
            "Forearm_L": {"rot": (22.0, -18.0, 4.0)},
            "Hand_L": {"rot": (4.0, -6.0, 6.0)},
        },
        _fingers_pose("R", thumb=(5.0, 0.0, -5.0), index=(0.0, 0.0, -4.0), middle=(0.0, 0.0, -2.0), ring=(0.0, 0.0, 0.0)),
        _fingers_pose("L", thumb=(8.0, 0.0, 8.0), index=(0.0, 0.0, 10.0), middle=(0.0, 0.0, 8.0), ring=(0.0, 0.0, 6.0)),
    )
    make_clip(
        "Speaking",
        120,
        [
            (1, speak_calm_l),
            (61, speak_calm_r),
            (120, speak_calm_l),
        ],
        blink_frames=[48, 102],
    )

    # 6. Error (120 frames = 4.0s): comforting slow left-right sway + gentle head shake + calm open palms
    err_mid = _merge_poses(
        {
            "Spine": {"rot": (2.2, 0.0, 0.0)},
            "Chest": {"rot": (1.8, 0.0, 0.0)},
            "Head": {"rot": (5.0, 0.0, 0.0)},
            "UpperArm_L": {"rot": (12.0, 0.0, 12.0)},
            "Forearm_L": {"rot": (18.0, -32.0, 6.0)},
            "Hand_L": {"rot": (8.0, -10.0, 12.0)},
            "UpperArm_R": {"rot": (12.0, 0.0, -12.0)},
            "Forearm_R": {"rot": (18.0, 32.0, -6.0)},
            "Hand_R": {"rot": (8.0, 10.0, -12.0)},
        },
        _fingers_pose("L", thumb=(12.0, 0.0, 12.0), index=(0.0, 0.0, 14.0), middle=(0.0, 0.0, 12.0), ring=(0.0, 0.0, 10.0)),
        _fingers_pose("R", thumb=(12.0, 0.0, -12.0), index=(0.0, 0.0, -14.0), middle=(0.0, 0.0, -12.0), ring=(0.0, 0.0, -10.0)),
    )
    err_left = _merge_poses(
        _sway_pose(-0.022, -2.6),
        err_mid,
        {"Head": {"rot": (1.0, 12.0, 2.0)}},
    )
    err_right = _merge_poses(
        _sway_pose(0.022, 2.6),
        err_mid,
        {"Head": {"rot": (1.0, -12.0, -2.0)}},
    )
    make_clip(
        "Error",
        120,
        [
            (1, err_mid),
            (31, err_left),
            (61, err_mid),
            (91, err_right),
            (120, err_mid),
        ],
        blink_frames=[61],
    )

    # --- Phase 5 Conversational Gesture Clips (driven dynamically by LLM context) ---

    # 7. Gesture_Wave (105 frames = 3.5s): Iconic Big Hero 6 00:19-00:24 greeting wave (played once on greeting)
    wave_rest = _merge_poses(
        _sway_pose(-0.014, -1.6),
        {
            "Spine": {"rot": (-0.6, 0.0, 0.0), "scale": (1.012, 1.006, 1.012)},
            "Chest": {"rot": (-0.6, 1.0, 0.0)},
            "Head": {"rot": (0.5, -1.0, 2.0)},
            "UpperArm_R": {"rot": (8.0, 0.0, -6.0)},
            "Forearm_R": {"rot": (10.0, 10.0, -2.0)},
            "Hand_R": {"rot": (2.0, 4.0, -4.0)},
            "UpperArm_L": {"rot": (3.0, 0.0, 4.0)},
            "Forearm_L": {"rot": (5.0, -6.0, 1.5)},
            "Hand_L": {"rot": (2.0, 0.0, 3.0)},
        },
        _fingers_pose("R", thumb=(6.0, 0.0, -6.0), index=(0.0, 0.0, -6.0), middle=(0.0, 0.0, -4.0), ring=(0.0, 0.0, -2.0)),
        _fingers_pose("L", thumb=(4.0, 0.0, 4.0), index=(0.0, 0.0, -4.0), middle=(0.0, 0.0, -6.0), ring=(0.0, 0.0, -8.0)),
    )
    wave_a = _merge_poses(
        _sway_pose(0.022, 2.4),
        {
            "Spine": {"rot": (-1.2, 0.0, 0.0), "scale": (1.020, 1.010, 1.020)},
            "Chest": {"rot": (-1.0, -1.5, 0.0), "scale": (1.018, 1.008, 1.018)},
            "Head": {"rot": (-0.5, 1.5, -2.0)},
            "Shoulder_R": {"rot": (2.0, 0.0, -12.0)},
            "UpperArm_R": {"rot": (16.0, 28.0, -38.0)},
            "Forearm_R": {"rot": (96.0, 42.0, -12.0)},
            "Hand_R": {"rot": (-10.0, 14.0, -8.0)},
            "UpperArm_L": {"rot": (4.0, 0.0, 5.5)},
            "Forearm_L": {"rot": (6.0, -8.0, 2.0)},
            "Hand_L": {"rot": (3.0, 0.0, 4.0)},
        },
        _fingers_pose("R", thumb=(14.0, 0.0, -16.0), index=(-6.0, 0.0, -20.0), middle=(-6.0, 0.0, -16.0), ring=(-6.0, 0.0, -12.0)),
        _fingers_pose("L", thumb=(5.0, 0.0, 5.0), index=(0.0, 0.0, -2.0), middle=(0.0, 0.0, -4.0), ring=(0.0, 0.0, -6.0)),
    )
    wave_b = _merge_poses(
        _sway_pose(-0.018, -2.0),
        {
            "Spine": {"rot": (-1.5, 0.0, 0.0), "scale": (1.022, 1.010, 1.022)},
            "Chest": {"rot": (-1.2, 1.5, 0.0)},
            "Head": {"rot": (0.8, -1.5, 3.0)},
            "Shoulder_R": {"rot": (3.0, 0.0, -14.0)},
            "UpperArm_R": {"rot": (18.0, 30.0, -42.0)},
            "Forearm_R": {"rot": (98.0, 46.0, 6.0)},
            "Hand_R": {"rot": (-8.0, 16.0, 8.0)},
            "UpperArm_L": {"rot": (3.0, 0.0, 4.5)},
            "Forearm_L": {"rot": (5.0, -6.0, 1.5)},
            "Hand_L": {"rot": (2.0, 0.0, 3.0)},
        },
        _fingers_pose("R", thumb=(12.0, 0.0, -12.0), index=(-4.0, 0.0, -14.0), middle=(-4.0, 0.0, -10.0), ring=(-4.0, 0.0, -8.0)),
        _fingers_pose("L", thumb=(4.0, 0.0, 4.0), index=(0.0, 0.0, -4.0), middle=(0.0, 0.0, -6.0), ring=(0.0, 0.0, -8.0)),
    )
    make_clip(
        "Gesture_Wave",
        105,
        [
            (1, wave_rest),
            (24, wave_a),
            (46, wave_b),
            (68, wave_a),
            (105, wave_rest),
        ],
        blink_frames=[56],
    )

    # 8. Gesture_Explain (120 frames = 4.0s): calm open-palm presenting while keeping chest clear
    explain_a = _merge_poses(
        _sway_pose(-0.020, -2.2),
        {
            "Spine": {"rot": (1.6, 0.0, 0.0), "scale": (1.016, 1.008, 1.016)},
            "Chest": {"rot": (1.2, 2.0, 0.0), "scale": (1.016, 1.007, 1.016)},
            "Head": {"rot": (0.8, -2.0, 3.5)},
            "Shoulder_R": {"rot": (2.0, 0.0, -5.0)},
            "UpperArm_R": {"rot": (20.0, 14.0, -18.0)},
            "Forearm_R": {"rot": (46.0, 28.0, -10.0)},
            "Hand_R": {"rot": (-4.0, 10.0, -12.0)},
            "Shoulder_L": {"rot": (2.0, 0.0, 4.0)},
            "UpperArm_L": {"rot": (14.0, -10.0, 14.0)},
            "Forearm_L": {"rot": (34.0, -20.0, 6.0)},
            "Hand_L": {"rot": (-2.0, -6.0, 8.0)},
        },
        _fingers_pose("R", thumb=(12.0, 0.0, -14.0), index=(-4.0, 0.0, -18.0), middle=(-4.0, 0.0, -14.0), ring=(-4.0, 0.0, -10.0)),
        _fingers_pose("L", thumb=(10.0, 0.0, 10.0), index=(-2.0, 0.0, 12.0), middle=(-2.0, 0.0, 10.0), ring=(-2.0, 0.0, 8.0)),
    )
    explain_b = _merge_poses(
        _sway_pose(0.020, 2.2),
        {
            "Spine": {"rot": (1.4, 0.0, 0.0), "scale": (1.020, 1.009, 1.020)},
            "Chest": {"rot": (1.0, -2.0, 0.0), "scale": (1.018, 1.008, 1.018)},
            "Head": {"rot": (-0.6, 2.0, -3.5)},
            "Shoulder_R": {"rot": (2.0, 0.0, -4.0)},
            "UpperArm_R": {"rot": (14.0, 10.0, -14.0)},
            "Forearm_R": {"rot": (34.0, 20.0, -6.0)},
            "Hand_R": {"rot": (-2.0, 6.0, -8.0)},
            "Shoulder_L": {"rot": (2.0, 0.0, 5.0)},
            "UpperArm_L": {"rot": (20.0, -14.0, 18.0)},
            "Forearm_L": {"rot": (46.0, -28.0, 10.0)},
            "Hand_L": {"rot": (-4.0, -10.0, 12.0)},
        },
        _fingers_pose("R", thumb=(10.0, 0.0, -10.0), index=(-2.0, 0.0, -12.0), middle=(-2.0, 0.0, -10.0), ring=(-2.0, 0.0, -8.0)),
        _fingers_pose("L", thumb=(12.0, 0.0, 14.0), index=(-4.0, 0.0, 18.0), middle=(-4.0, 0.0, 14.0), ring=(-4.0, 0.0, 10.0)),
    )
    make_clip(
        "Gesture_Explain",
        120,
        [
            (1, explain_a),
            (61, explain_b),
            (120, explain_a),
        ],
        blink_frames=[54],
    )

    # 9. Gesture_Comfort (120 frames = 4.0s): warm empathetic lean, gentle comforting head tilt & open low palms
    comfort_a = _merge_poses(
        _sway_pose(-0.018, -2.0),
        {
            "Spine": {"rot": (4.2, 0.0, 0.0), "scale": (1.016, 1.008, 1.016)},
            "Chest": {"rot": (2.8, 0.0, 0.0), "scale": (1.016, 1.007, 1.016)},
            "Head": {"rot": (3.8, 1.5, -7.5)},
            "UpperArm_L": {"rot": (16.0, -10.0, 9.0)},
            "Forearm_L": {"rot": (32.0, -22.0, -4.0)},
            "Hand_L": {"rot": (4.0, -8.0, 8.0)},
            "UpperArm_R": {"rot": (16.0, 10.0, -9.0)},
            "Forearm_R": {"rot": (32.0, 22.0, 4.0)},
            "Hand_R": {"rot": (4.0, 8.0, -8.0)},
        },
        _fingers_pose("L", thumb=(10.0, 0.0, 10.0), index=(0.0, 0.0, 12.0), middle=(0.0, 0.0, 10.0), ring=(0.0, 0.0, 8.0)),
        _fingers_pose("R", thumb=(10.0, 0.0, -10.0), index=(0.0, 0.0, -12.0), middle=(0.0, 0.0, -10.0), ring=(0.0, 0.0, -8.0)),
    )
    comfort_b = _merge_poses(
        _sway_pose(0.018, 2.0),
        {
            "Spine": {"rot": (4.8, 0.0, 0.0), "scale": (1.022, 1.010, 1.022)},
            "Chest": {"rot": (3.2, 0.0, 0.0), "scale": (1.020, 1.009, 1.020)},
            "Head": {"rot": (6.2, -1.5, -5.0)},
            "UpperArm_L": {"rot": (18.0, -12.0, 11.0)},
            "Forearm_L": {"rot": (36.0, -26.0, -3.0)},
            "Hand_L": {"rot": (6.0, -10.0, 10.0)},
            "UpperArm_R": {"rot": (18.0, 12.0, -11.0)},
            "Forearm_R": {"rot": (36.0, 26.0, 3.0)},
            "Hand_R": {"rot": (6.0, 10.0, -10.0)},
        },
        _fingers_pose("L", thumb=(12.0, 0.0, 12.0), index=(0.0, 0.0, 14.0), middle=(0.0, 0.0, 12.0), ring=(0.0, 0.0, 10.0)),
        _fingers_pose("R", thumb=(12.0, 0.0, -12.0), index=(0.0, 0.0, -14.0), middle=(0.0, 0.0, -12.0), ring=(0.0, 0.0, -10.0)),
    )
    make_clip(
        "Gesture_Comfort",
        120,
        [
            (1, comfort_a),
            (61, comfort_b),
            (120, comfort_a),
        ],
        blink_frames=[62],
    )

    # 10. Gesture_Nod (72 frames = 2.4s): warm clear double nod of confirmation (played once)
    nod_up = _merge_poses(
        {
            "Spine": {"rot": (-0.6, 0.0, 0.0), "scale": (1.012, 1.006, 1.012)},
            "Chest": {"rot": (-0.4, 0.0, 0.0)},
            "Head": {"rot": (-2.0, 0.0, 0.0)},
            "UpperArm_L": {"rot": (6.0, -4.0, 6.0)},
            "Forearm_L": {"rot": (12.0, -10.0, 2.0)},
            "UpperArm_R": {"rot": (6.0, 4.0, -6.0)},
            "Forearm_R": {"rot": (12.0, 10.0, -2.0)},
        },
        _fingers_pose("L", thumb=(6.0, 0.0, 6.0), index=(0.0, 0.0, 4.0), middle=(0.0, 0.0, 2.0), ring=(0.0, 0.0, 0.0)),
        _fingers_pose("R", thumb=(6.0, 0.0, -6.0), index=(0.0, 0.0, -4.0), middle=(0.0, 0.0, -2.0), ring=(0.0, 0.0, 0.0)),
    )
    nod_down = _merge_poses(
        {
            "Spine": {"rot": (2.0, 0.0, 0.0), "scale": (1.018, 1.008, 1.018)},
            "Chest": {"rot": (1.6, 0.0, 0.0)},
            "Head": {"rot": (13.0, 0.0, 0.0)},
            "UpperArm_L": {"rot": (9.0, -6.0, 8.0)},
            "Forearm_L": {"rot": (16.0, -14.0, 3.0)},
            "UpperArm_R": {"rot": (9.0, 6.0, -8.0)},
            "Forearm_R": {"rot": (16.0, 14.0, -3.0)},
        },
        _fingers_pose("L", thumb=(8.0, 0.0, 8.0), index=(0.0, 0.0, 8.0), middle=(0.0, 0.0, 6.0), ring=(0.0, 0.0, 4.0)),
        _fingers_pose("R", thumb=(8.0, 0.0, -8.0), index=(0.0, 0.0, -8.0), middle=(0.0, 0.0, -6.0), ring=(0.0, 0.0, -4.0)),
    )
    make_clip(
        "Gesture_Nod",
        72,
        [
            (1, nod_up),
            (18, nod_down),
            (36, nod_up),
            (54, nod_down),
            (72, nod_up),
        ],
        blink_frames=[36],
    )

    # 11. Gesture_Curious (120 frames = 4.0s): Big Hero 6 00:06 inquisitive head tilt + soft questioning hand
    curious_a = _merge_poses(
        _sway_pose(-0.020, -2.4),
        {
            "Spine": {"rot": (2.8, 0.0, 0.0), "scale": (1.014, 1.007, 1.014)},
            "Chest": {"rot": (2.0, 1.5, 0.0)},
            "Head": {"rot": (4.5, 3.5, 13.5)},
            "UpperArm_R": {"rot": (16.0, 12.0, -16.0)},
            "Forearm_R": {"rot": (38.0, 26.0, -8.0)},
            "Hand_R": {"rot": (-3.0, 10.0, -10.0)},
            "UpperArm_L": {"rot": (4.0, 0.0, 6.0)},
            "Forearm_L": {"rot": (6.0, -8.0, 2.0)},
            "Hand_L": {"rot": (2.0, 0.0, 4.0)},
        },
        _fingers_pose("R", thumb=(12.0, 0.0, -12.0), index=(-3.0, 0.0, -16.0), middle=(-3.0, 0.0, -12.0), ring=(-3.0, 0.0, -8.0)),
        _fingers_pose("L", thumb=(4.0, 0.0, 4.0), index=(0.0, 0.0, -4.0), middle=(0.0, 0.0, -6.0), ring=(0.0, 0.0, -8.0)),
    )
    curious_b = _merge_poses(
        _sway_pose(0.016, 1.8),
        {
            "Spine": {"rot": (3.2, 0.0, 0.0), "scale": (1.018, 1.008, 1.018)},
            "Chest": {"rot": (2.2, -1.0, 0.0)},
            "Head": {"rot": (5.5, -1.5, 11.0)},
            "UpperArm_R": {"rot": (18.0, 14.0, -18.0)},
            "Forearm_R": {"rot": (42.0, 30.0, -6.0)},
            "Hand_R": {"rot": (-4.0, 12.0, -8.0)},
            "UpperArm_L": {"rot": (6.0, 0.0, 7.0)},
            "Forearm_L": {"rot": (8.0, -10.0, 2.5)},
            "Hand_L": {"rot": (3.0, 0.0, 5.0)},
        },
        _fingers_pose("R", thumb=(14.0, 0.0, -14.0), index=(-4.0, 0.0, -18.0), middle=(-4.0, 0.0, -14.0), ring=(-4.0, 0.0, -10.0)),
        _fingers_pose("L", thumb=(6.0, 0.0, 6.0), index=(0.0, 0.0, 2.0), middle=(0.0, 0.0, 0.0), ring=(0.0, 0.0, -2.0)),
    )
    make_clip(
        "Gesture_Curious",
        120,
        [
            (1, curious_a),
            (61, curious_b),
            (120, curious_a),
        ],
        blink_frames=[74],
    )

    # --- Design Bible Section 2B: Complete 10-State Canon Clips ---

    # 12. Wake (27 frames = 0.9s): head aligns to camera, shoulders perk 1-2cm, 2deg lean, confirm blink
    wake_start = {
        "Spine": {"rot": (0.0, 0.0, 0.0), "scale": (1.0, 1.0, 1.0)},
        "Chest": {"rot": (0.0, 0.0, 0.0)},
        "Head": {"rot": (-2.0, 3.0, 2.0)},
        "Shoulder_L": {"loc": (0.0, 0.0, 0.0)},
        "Shoulder_R": {"loc": (0.0, 0.0, 0.0)},
    }
    wake_perk = {
        "Spine": {"rot": (2.0, 0.0, 0.0), "scale": (1.016, 1.008, 1.016)},
        "Chest": {"rot": (1.2, 0.0, 0.0), "scale": (1.014, 1.008, 1.014)},
        "Head": {"rot": (0.0, 0.0, 0.0)},
        "Shoulder_L": {"loc": (0.0, 0.015, 0.0), "rot": (0.0, 0.0, 3.5)},
        "Shoulder_R": {"loc": (0.0, 0.015, 0.0), "rot": (0.0, 0.0, -3.5)},
        "UpperArm_L": {"rot": (4.0, 0.0, 4.0)},
        "UpperArm_R": {"rot": (4.0, 0.0, -4.0)},
    }
    make_clip(
        "Wake",
        27,
        [(1, wake_start), (14, wake_perk), (27, wake_perk)],
        blink_frames=[14],
        blink_half_width=2,
    )

    # 13. Scanning (66 frames = 2.2s): vertical head sweep +8 -> -10 -> 0, ZERO blinks, hands raised +8deg
    scan_hands = {
        "Spine": {"rot": (0.5, 0.0, 0.0), "scale": (1.010, 1.004, 1.010)},
        "Chest": {"rot": (0.0, 0.0, 0.0)},
        "UpperArm_L": {"rot": (10.0, -6.0, 6.0)},
        "Forearm_L": {"rot": (18.0, -8.0, 2.0)},
        "UpperArm_R": {"rot": (10.0, 6.0, -6.0)},
        "Forearm_R": {"rot": (18.0, 8.0, -2.0)},
    }
    make_clip(
        "Scanning",
        66,
        [
            (1, _merge_poses(scan_hands, {"Head": {"rot": (-8.0, 0.0, 0.0)}})),
            (33, _merge_poses(scan_hands, {"Head": {"rot": (10.0, 0.0, 0.0)}})),
            (66, _merge_poses(scan_hands, {"Head": {"rot": (0.0, 0.0, 0.0)}})),
        ],
        blink_frames=[],  # Section 2B: zero blinks during vertical sensor sweep
    )

    # 14. PainScale (90 frames = 3.0s): head dip -4deg then gaze forward, proud chest presenting display
    pain_proud = {
        "Spine": {"rot": (-1.5, 0.0, 0.0), "scale": (1.018, 1.008, 1.018)},
        "Chest": {"rot": (-2.0, 0.0, 0.0), "scale": (1.016, 1.008, 1.016)},
        "UpperArm_L": {"rot": (2.0, 0.0, 3.0)},
        "UpperArm_R": {"rot": (2.0, 0.0, -3.0)},
    }
    make_clip(
        "PainScale",
        90,
        [
            (1, _merge_poses(pain_proud, {"Head": {"rot": (0.0, 0.0, 0.0)}})),
            (22, _merge_poses(pain_proud, {"Head": {"rot": (4.0, 0.0, 0.0)}})),
            (54, _merge_poses(pain_proud, {"Head": {"rot": (0.0, 0.0, 0.0)}})),
            (90, _merge_poses(pain_proud, {"Head": {"rot": (0.0, 0.0, 0.0)}})),
        ],
        blink_frames=[46],
        blink_half_width=4,
    )

    # 15. Empathy (120 frames = 4.0s): roll -10, pitch -5, slow 0.35s blink, open gentle hug +28deg, lean +4deg
    empathy_a = _merge_poses(
        {
            "Spine": {"rot": (4.0, 0.0, 0.0), "scale": (1.015, 1.007, 1.015)},
            "Chest": {"rot": (2.5, 0.0, 0.0), "scale": (1.014, 1.007, 1.014)},
            "Head": {"rot": (5.0, 0.0, -10.0)},
            "UpperArm_L": {"rot": (28.0, -14.0, 14.0)},
            "Forearm_L": {"rot": (34.0, -18.0, -4.0)},
            "UpperArm_R": {"rot": (28.0, 14.0, -14.0)},
            "Forearm_R": {"rot": (34.0, 18.0, 4.0)},
        },
        _fingers_pose("L", thumb=(10.0, 0.0, 10.0), index=(0.0, 0.0, 10.0), middle=(0.0, 0.0, 8.0), ring=(0.0, 0.0, 6.0)),
        _fingers_pose("R", thumb=(10.0, 0.0, -10.0), index=(0.0, 0.0, -10.0), middle=(0.0, 0.0, -8.0), ring=(0.0, 0.0, -6.0)),
    )
    empathy_b = _merge_poses(
        empathy_a,
        {
            "Spine": {"rot": (0.8, 0.0, 0.0), "scale": (1.022, 1.010, 1.022)},
            "Head": {"rot": (1.0, 0.0, 1.5)},
        },
    )
    make_clip(
        "Empathy",
        120,
        [(1, empathy_a), (61, empathy_b), (120, empathy_a)],
        blink_frames=[56],
        blink_half_width=5,
    )

    # 16. Confused (72 frames = 2.4s): sharp roll +16deg (0.5s), frozen static torso (1.0s), return (0.7s), double blink
    confused_base = _merge_poses(
        {
            "Spine": {"rot": (0.0, 0.0, 0.0), "scale": (1.008, 1.004, 1.008)},
            "Chest": {"rot": (0.0, 0.0, 0.0)},
            "UpperArm_L": {"rot": (3.0, 0.0, 3.0)},
            "UpperArm_R": {"rot": (3.0, 0.0, -3.0)},
        },
        _fingers_pose("L", thumb=(4.0, 0.0, -4.0), index=(8.0, 0.0, -6.0), middle=(8.0, 0.0, -6.0), ring=(8.0, 0.0, -6.0)),
        _fingers_pose("R", thumb=(4.0, 0.0, 4.0), index=(8.0, 0.0, 6.0), middle=(8.0, 0.0, 6.0), ring=(8.0, 0.0, 6.0)),
    )
    make_clip(
        "Confused",
        72,
        [
            (1, _merge_poses(confused_base, {"Head": {"rot": (0.0, 0.0, 0.0)}})),
            (15, _merge_poses(confused_base, {"Head": {"rot": (1.5, 0.0, 16.0)}})),
            (48, _merge_poses(confused_base, {"Head": {"rot": (1.5, 0.0, 16.0)}})),
            (72, _merge_poses(confused_base, {"Head": {"rot": (0.0, 0.0, 0.0)}})),
        ],
        blink_frames=[24, 38],
        blink_half_width=2,
    )

    # 17. LowBattery (120 frames = 4.0s): drooped head pitch -15, roll +12, half-closed eyes, torso scale Y -4%
    low_a = {
        "Spine": {"rot": (3.0, 0.0, 2.0), "scale": (1.020, 0.960, 1.020)},
        "Chest": {"rot": (3.0, 0.0, 2.0), "scale": (1.015, 0.965, 1.015)},
        "Head": {"rot": (15.0, 0.0, 12.0)},
        "UpperArm_L": {"rot": (4.0, 0.0, 2.0)},
        "UpperArm_R": {"rot": (4.0, 0.0, -2.0)},
    }
    low_b = {
        "Spine": {"rot": (4.5, 0.0, 3.0), "scale": (1.026, 0.954, 1.026)},
        "Chest": {"rot": (4.0, 0.0, 2.5), "scale": (1.020, 0.960, 1.020)},
        "Head": {"rot": (18.0, 0.0, 13.5)},
        "UpperArm_L": {"rot": (5.0, 0.0, 1.5)},
        "UpperArm_R": {"rot": (5.0, 0.0, -1.5)},
    }
    make_clip(
        "LowBattery",
        120,
        [(1, low_a), (61, low_b), (120, low_a)],
        blink_frames=[70],
        eye_rest_scale_y=0.55,
        blink_half_width=6,
    )

    # 18. Deactivating (78 frames = 2.6s): 0.5s long blink -> head lowers -8deg, shoulders relax, subtle deflate
    deact_start = {
        "Spine": {"rot": (0.0, 0.0, 0.0), "scale": (1.012, 1.006, 1.012)},
        "Chest": {"rot": (0.0, 0.0, 0.0), "scale": (1.010, 1.005, 1.010)},
        "Head": {"rot": (0.0, 0.0, 0.0)},
    }
    deact_end = {
        "Spine": {"rot": (2.0, 0.0, 0.0), "scale": (0.988, 0.972, 0.988)},
        "Chest": {"rot": (2.0, 0.0, 0.0), "scale": (0.988, 0.975, 0.988)},
        "Head": {"rot": (8.0, 0.0, 0.0)},
        "Shoulder_L": {"loc": (0.0, -0.014, 0.0)},
        "Shoulder_R": {"loc": (0.0, -0.014, 0.0)},
        "UpperArm_L": {"rot": (2.0, 0.0, 1.0)},
        "UpperArm_R": {"rot": (2.0, 0.0, -1.0)},
    }
    make_clip(
        "Deactivating",
        78,
        [(1, deact_start), (24, deact_start), (66, deact_end), (78, deact_end)],
        blink_frames=[18],
        blink_half_width=7,
    )

    arm_obj.animation_data.action = None
    _reset_pose(arm_obj)
    bpy.ops.object.mode_set(mode="OBJECT")


def setup_preview_studio() -> None:
    world = bpy.data.worlds.new("StudioWorld")
    bpy.context.scene.world = world
    if not world.use_nodes:
        world.use_nodes = True
    bg = next((n for n in world.node_tree.nodes if n.type == "BACKGROUND"), None)
    if bg is not None:
        bg.inputs["Color"].default_value = (0.90, 0.92, 0.95, 1.0)
        bg.inputs["Strength"].default_value = 0.85

    def add_area_light(name: str, loc: tuple[float, float, float], target: tuple[float, float, float], energy: float, size: float) -> None:
        ldata = bpy.data.lights.new(name=name, type="AREA")
        ldata.energy = energy
        ldata.size = size
        lobj = bpy.data.objects.new(name=name, object_data=ldata)
        bpy.context.collection.objects.link(lobj)
        lobj.location = Vector(loc)
        direction = Vector(target) - lobj.location
        lobj.rotation_euler = direction.to_track_quat("-Z", "Y").to_euler()

    add_area_light("KeyLight", (2.6, -3.2, 3.1), (0.0, 0.0, 1.0), energy=190.0, size=2.4)
    add_area_light("FillLight", (-2.8, -2.4, 1.8), (0.0, 0.0, 1.0), energy=90.0, size=2.8)
    add_area_light("RimLight", (0.2, 2.8, 2.6), (0.0, 0.0, 1.2), energy=130.0, size=2.2)

    cam_data = bpy.data.cameras.new("PreviewCamera")
    cam_data.lens = 50.0
    cam_obj = bpy.data.objects.new("PreviewCamera", cam_data)
    bpy.context.collection.objects.link(cam_obj)
    cam_obj.location = Vector((0.0, -4.0, 1.10))
    cam_obj.rotation_euler = (Vector((0.0, 0.0, 0.98)) - cam_obj.location).to_track_quat("-Z", "Y").to_euler()
    bpy.context.scene.camera = cam_obj


def export_assets(
    arm_obj: bpy.types.Object,
    mesh_obj: bpy.types.Object,
    screen_obj: bpy.types.Object,
) -> None:
    BLEND_OUT.parent.mkdir(parents=True, exist_ok=True)
    GLB_OUT.parent.mkdir(parents=True, exist_ok=True)

    bpy.ops.wm.save_as_mainfile(filepath=str(BLEND_OUT))

    bpy.ops.object.select_all(action="DESELECT")
    arm_obj.select_set(True)
    mesh_obj.select_set(True)
    screen_obj.select_set(True)
    bpy.context.view_layer.objects.active = arm_obj

    bpy.ops.export_scene.gltf(
        filepath=str(GLB_OUT),
        export_format="GLB",
        use_selection=True,
        export_apply=False,
        export_materials="EXPORT",
        export_animations=True,
        export_animation_mode="NLA_TRACKS",
        export_nla_strips=True,
        export_anim_slide_to_zero=True,
    )


def build_all() -> None:
    clear_scene()
    mats = create_materials()
    parts, screen_obj = build_baymax_parts(mats)
    arm_obj = build_armature()
    mesh_obj, screen_obj = join_and_bind_meshes(parts, screen_obj, arm_obj)
    build_animations(arm_obj)
    setup_preview_studio()
    export_assets(arm_obj, mesh_obj, screen_obj)

    poly_count = len(mesh_obj.data.polygons) + len(screen_obj.data.polygons)
    tri_count = sum(len(p.vertices) - 2 for p in mesh_obj.data.polygons) + sum(
        len(p.vertices) - 2 for p in screen_obj.data.polygons
    )
    min_z = min(v.co.z for v in mesh_obj.data.vertices)
    max_z = max(v.co.z for v in mesh_obj.data.vertices)
    glb_kb = GLB_OUT.stat().st_size / 1024.0
    print(
        f"Baymax 4B built: {poly_count} polys (~{tri_count} tris), "
        f"Z=[{min_z:.3f}, {max_z:.3f}], GLB={glb_kb:.1f} KB"
    )


if __name__ == "__main__":
    build_all()
