"""Build, rig, animate, and export the full-body 3D Baymax asset in Blender 5.2.1 LTS.

Outputs:
  - assets/baymax.blend
  - src/baymax/web/assets/baymax.glb (6 animation clips: Idle, Listening, Looking, Thinking, Speaking, Error)
"""

import math
from pathlib import Path
import bmesh
import bpy
from mathutils import Euler, Matrix, Vector

REPO_ROOT = Path(r"C:\Users\Mr.R\baymax")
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
        roughness: float = 0.35,
        metallic: float = 0.0,
        coat_weight: float = 0.0,
        coat_roughness: float = 0.3,
        sheen_weight: float = 0.0,
        subsurface_weight: float = 0.0,
        emission: tuple[float, float, float, float] | None = None,
        emission_strength: float = 0.0,
    ) -> bpy.types.Material:
        mat = bpy.data.materials.new(name=name)
        if not mat.use_nodes:
            mat.use_nodes = True
        bsdf = next(n for n in mat.node_tree.nodes if n.type == "BSDF_PRINCIPLED")
        bsdf.inputs["Base Color"].default_value = color
        bsdf.inputs["Metallic"].default_value = metallic
        bsdf.inputs["Roughness"].default_value = roughness
        if "Coat Weight" in bsdf.inputs:
            bsdf.inputs["Coat Weight"].default_value = coat_weight
        if "Coat Roughness" in bsdf.inputs:
            bsdf.inputs["Coat Roughness"].default_value = coat_roughness
        if "Sheen Weight" in bsdf.inputs:
            bsdf.inputs["Sheen Weight"].default_value = sheen_weight
        if "Subsurface Weight" in bsdf.inputs:
            bsdf.inputs["Subsurface Weight"].default_value = subsurface_weight
        if emission is not None and "Emission Color" in bsdf.inputs:
            bsdf.inputs["Emission Color"].default_value = emission
            bsdf.inputs["Emission Strength"].default_value = emission_strength
        return mat

    return {
        # Soft satin clinical-vinyl white
        "vinyl": make_mat(
            "Vinyl_White",
            (0.92, 0.94, 0.965, 1.0),
            roughness=0.33,
            coat_weight=0.22,
            coat_roughness=0.28,
            sheen_weight=0.14,
            subsurface_weight=0.05,
        ),
        # Glossy obsidian dark eyes
        "eye": make_mat(
            "Eye_Obsidian",
            (0.012, 0.014, 0.018, 1.0),
            roughness=0.10,
            coat_weight=0.45,
            coat_roughness=0.08,
        ),
        # Subtle recessed seam and chest port ring
        "seam": make_mat(
            "Seam_Grey",
            (0.66, 0.70, 0.76, 1.0),
            roughness=0.48,
        ),
        # Deliberate Baymax Coral-Red chest access-port accent (#D9383A)
        "coral": make_mat(
            "Port_Coral",
            (0.70, 0.045, 0.050, 1.0),
            roughness=0.28,
            emission=(0.75, 0.06, 0.07, 1.0),
            emission_strength=0.12,
        ),
    }


def _catmull_rom_sample(
    points: list[tuple[float, ...]], samples_per_seg: int = 4
) -> list[tuple[float, ...]]:
    """Oversample a control profile smoothly with Catmull-Rom interpolation."""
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


def _new_mesh_obj(name: str, bm: bmesh.types.BMesh, mat: bpy.types.Material) -> bpy.types.Object:
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    mesh = bpy.data.meshes.new(name)
    bm.to_mesh(mesh)
    bm.free()
    for poly in mesh.polygons:
        poly.use_smooth = True
    obj = bpy.data.objects.new(name, mesh)
    bpy.context.collection.objects.link(obj)
    obj.data.materials.append(mat)
    return obj


def _create_lathe_object(
    name: str,
    profile: list[tuple[float, float, float, float]],
    segments: int,
    mat: bpy.types.Material,
    *,
    cap_bottom: bool = True,
    cap_top: bool = True,
) -> bpy.types.Object:
    """Create a smooth lofted mesh from (z, rx, ry, y_offset) rings."""
    bm = bmesh.new()
    rings: list[list[bmesh.types.BMVert]] = []
    for z, rx, ry, y_off in profile:
        ring = []
        for i in range(segments):
            angle = (2.0 * math.pi * i) / segments
            x = rx * math.cos(angle)
            y = y_off + ry * math.sin(angle)
            ring.append(bm.verts.new((x, y, z)))
        rings.append(ring)

    for r_idx in range(len(rings) - 1):
        r0 = rings[r_idx]
        r1 = rings[r_idx + 1]
        for i in range(segments):
            j = (i + 1) % segments
            bm.faces.new((r0[i], r0[j], r1[j], r1[i]))

    if cap_bottom:
        z0, _, _, y0 = profile[0]
        c_bot = bm.verts.new((0.0, y0, z0 - 0.01))
        r0 = rings[0]
        for i in range(segments):
            j = (i + 1) % segments
            bm.faces.new((r0[j], r0[i], c_bot))

    if cap_top:
        z1, _, _, y1 = profile[-1]
        c_top = bm.verts.new((0.0, y1, z1 + 0.01))
        r1 = rings[-1]
        for i in range(segments):
            j = (i + 1) % segments
            bm.faces.new((r1[i], r1[j], c_top))

    return _new_mesh_obj(name, bm, mat)


def _create_ellipsoid(
    name: str,
    center: tuple[float, float, float],
    radii: tuple[float, float, float],
    mat: bpy.types.Material,
    *,
    u_segs: int = 28,
    v_segs: int = 18,
    rot_euler: tuple[float, float, float] = (0.0, 0.0, 0.0),
) -> bpy.types.Object:
    bm = bmesh.new()
    bmesh.ops.create_uvsphere(bm, u_segments=u_segs, v_segments=v_segs, radius=1.0)
    scale_mat = Matrix.Diagonal((radii[0], radii[1], radii[2], 1.0))
    rot_mat = Euler(rot_euler, "XYZ").to_matrix().to_4x4()
    trans_mat = Matrix.Translation(Vector(center))
    bmesh.ops.transform(bm, matrix=trans_mat @ rot_mat @ scale_mat, verts=bm.verts)
    return _new_mesh_obj(name, bm, mat)


def _create_spline_tube(
    name: str,
    control_pts: list[tuple[float, float, float, float]],
    mat: bpy.types.Material,
    *,
    segments: int = 24,
    samples_per_seg: int = 4,
    cap_start: bool = True,
    cap_end: bool = True,
) -> bpy.types.Object:
    """Create a smooth continuous inflatable tube along (x, y, z, radius) control points."""
    pts = _catmull_rom_sample(control_pts, samples_per_seg=samples_per_seg)
    centers = [Vector((p[0], p[1], p[2])) for p in pts]
    radii = [max(0.005, p[3]) for p in pts]

    bm = bmesh.new()
    ring_verts: list[list[bmesh.types.BMVert]] = []

    # Parallel transport frame so rings never twist along the limb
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

    # Rounded start hemisphere
    if cap_start:
        tan0, n0, b0 = frames[0]
        r0 = radii[0]
        for c in range(1, 4):
            phi = (math.pi * 0.5) * (c / 4.0)
            dist = -r0 * math.cos(phi)
            rad = r0 * math.sin(phi)
            ctr = centers[0] + tan0 * dist
            ring = []
            for i in range(segments):
                a = 2.0 * math.pi * i / segments
                pt = ctr + (n0 * math.cos(a) + b0 * math.sin(a)) * rad
                ring.append(bm.verts.new(pt))
            ring_verts.append(ring)

    # Smooth spline body rings
    for idx, ctr in enumerate(centers):
        _, n_vec, b_vec = frames[idx]
        rad = radii[idx]
        ring = []
        for i in range(segments):
            a = 2.0 * math.pi * i / segments
            pt = ctr + (n_vec * math.cos(a) + b_vec * math.sin(a)) * rad
            ring.append(bm.verts.new(pt))
        ring_verts.append(ring)

    # Rounded end hemisphere
    if cap_end:
        tan1, n1, b1 = frames[-1]
        r1 = radii[-1]
        for c in range(1, 4):
            phi = (math.pi * 0.5) * (1.0 - c / 4.0)
            dist = r1 * math.cos(phi)
            rad = r1 * math.sin(phi)
            ctr = centers[-1] + tan1 * dist
            ring = []
            for i in range(segments):
                a = 2.0 * math.pi * i / segments
                pt = ctr + (n1 * math.cos(a) + b1 * math.sin(a)) * rad
                ring.append(bm.verts.new(pt))
            ring_verts.append(ring)

    for idx in range(len(ring_verts) - 1):
        ra, rb = ring_verts[idx], ring_verts[idx + 1]
        for i in range(segments):
            j = (i + 1) % segments
            bm.faces.new((ra[i], ra[j], rb[j], rb[i]))

    if cap_start:
        tan0 = frames[0][0]
        pole = bm.verts.new(centers[0] - tan0 * radii[0])
        for i in range(segments):
            j = (i + 1) % segments
            bm.faces.new((ring_verts[0][j], ring_verts[0][i], pole))
    if cap_end:
        tan1 = frames[-1][0]
        pole = bm.verts.new(centers[-1] + tan1 * radii[-1])
        for i in range(segments):
            j = (i + 1) % segments
            bm.faces.new((ring_verts[-1][i], ring_verts[-1][j], pole))

    return _new_mesh_obj(name, bm, mat)


def _sample_torso_surface(
    torso_rings: list[tuple[float, float, float, float]], z_target: float, angle: float
) -> tuple[Vector, Vector]:
    """Interpolate exact surface point and outward normal on the torso lathe."""
    idx = 0
    for i in range(len(torso_rings) - 1):
        if torso_rings[i][0] <= z_target <= torso_rings[i + 1][0]:
            idx = i
            break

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
        _, rx, ry, y0 = torso_rings[idx]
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
    # Ensure normal points outward from torso center axis
    if normal.dot(Vector((p.x, p.y, 0.0))) < 0:
        normal = -normal
    return p, normal


def _create_chest_port(
    torso_rings: list[tuple[float, float, float, float]],
    mats: dict[str, bpy.types.Material],
) -> list[tuple[bpy.types.Object, str]]:
    """Build Baymax's signature flush circular chest access port on his left chest (+X)."""
    parts: list[tuple[bpy.types.Object, str]] = []
    # angle = -pi/2 is dead front (-Y); shift slightly toward +X (Baymax's left chest)
    port_pos, normal = _sample_torso_surface(torso_rings, z_target=1.22, angle=-math.pi * 0.5 + 0.43)
    rot_quat = Vector((0.0, 0.0, 1.0)).rotation_difference(normal)
    rot_mat = rot_quat.to_matrix().to_4x4()

    def make_disc(name: str, radius: float, depth: float, offset_n: float, mat: bpy.types.Material) -> bpy.types.Object:
        bm = bmesh.new()
        bmesh.ops.create_cone(
            bm,
            cap_ends=True,
            cap_tris=False,
            segments=32,
            radius1=radius,
            radius2=radius * 0.96,
            depth=depth,
        )
        m = Matrix.Translation(port_pos + normal * offset_n) @ rot_mat
        bmesh.ops.transform(bm, matrix=m, verts=bm.verts)
        return _new_mesh_obj(name, bm, mat)

    # Embedded flush into the vinyl torso curvature so nothing floats in side view
    parts.append((make_disc("ChestPort_Rim", 0.068, 0.024, -0.006, mats["seam"]), "Chest"))
    parts.append((make_disc("ChestPort_Coral", 0.058, 0.024, -0.004, mats["coral"]), "Chest"))
    parts.append((make_disc("ChestPort_Cap", 0.050, 0.024, -0.002, mats["vinyl"]), "Chest"))
    return parts


def _create_leg_parts(side: str, sign: float, mats: dict[str, bpy.types.Material]) -> list[tuple[bpy.types.Object, str]]:
    """Create stubby inflatable Baymax leg and flat-bottomed rounded foot grounded at Z = 0."""
    hip_x = sign * 0.215
    bm = bmesh.new()
    segments = 28
    leg_ctrl = [
        (0.000, 0.114, 0.142, -0.028),
        (0.022, 0.130, 0.158, -0.026),
        (0.075, 0.138, 0.156, -0.018),
        (0.165, 0.144, 0.148, -0.008),
        (0.285, 0.154, 0.152, -0.002),
        (0.415, 0.168, 0.164, 0.000),
        (0.535, 0.162, 0.156, 0.000),
    ]
    leg_profile = _catmull_rom_sample(leg_ctrl, samples_per_seg=3)
    # Force bottom ring strictly at Z = 0.0
    leg_profile[0] = (0.0, leg_profile[0][1], leg_profile[0][2], leg_profile[0][3])

    rings = []
    for z, rx, ry, y_off in leg_profile:
        z_clamped = max(0.0, z)
        ring = []
        for i in range(segments):
            a = 2.0 * math.pi * i / segments
            x = hip_x + rx * math.cos(a)
            y = y_off + ry * math.sin(a)
            ring.append(bm.verts.new((x, y, z_clamped)))
        rings.append(ring)

    for r_i in range(len(rings) - 1):
        r0, r1 = rings[r_i], rings[r_i + 1]
        for i in range(segments):
            j = (i + 1) % segments
            bm.faces.new((r0[i], r0[j], r1[j], r1[i]))

    sole_center = bm.verts.new((hip_x, leg_profile[0][3], 0.0))
    for i in range(segments):
        j = (i + 1) % segments
        bm.faces.new((rings[0][j], rings[0][i], sole_center))

    top_center = bm.verts.new((hip_x, 0.0, 0.56))
    for i in range(segments):
        j = (i + 1) % segments
        bm.faces.new((rings[-1][i], rings[-1][j], top_center))

    return [(_new_mesh_obj(f"Leg_{side}", bm, mats["vinyl"]), f"LEG_{side}")]


def _create_arm_parts(side: str, sign: float, mats: dict[str, bpy.types.Material]) -> list[tuple[bpy.types.Object, str]]:
    """Create ONE continuous plump inflatable Baymax arm + iconic 4-fingered hand."""
    parts: list[tuple[bpy.types.Object, str]] = []

    # Continuous spline from tucked shoulder socket down to rounded wrist
    arm_ctrl = [
        (sign * 0.36, -0.010, 1.30, 0.132),
        (sign * 0.45, -0.010, 1.25, 0.136),
        (sign * 0.53, -0.012, 1.09, 0.128),
        (sign * 0.57, -0.016, 0.93, 0.120),
        (sign * 0.60, -0.030, 0.77, 0.110),
        (sign * 0.615, -0.044, 0.63, 0.092),
    ]
    arm_tube = _create_spline_tube(
        f"Arm_{side}",
        arm_ctrl,
        mats["vinyl"],
        segments=24,
        samples_per_seg=4,
    )
    parts.append((arm_tube, f"ARM_{side}"))

    # Soft rounded palm blending naturally from wrist
    palm = _create_ellipsoid(
        f"Palm_{side}",
        (sign * 0.618, -0.048, 0.565),
        (0.072, 0.080, 0.086),
        mats["vinyl"],
        u_segs=20,
        v_segs=14,
        rot_euler=(0.06, -sign * 0.08, 0.0),
    )
    parts.append((palm, f"Hand_{side}"))

    # Iconic 4 plump Baymax fingers: 1 thumb + 3 curved stubby fingers
    thumb = _create_spline_tube(
        f"Thumb_{side}",
        [
            (sign * 0.590, -0.095, 0.570, 0.030),
            (sign * 0.568, -0.130, 0.528, 0.026),
            (sign * 0.555, -0.145, 0.495, 0.022),
        ],
        mats["vinyl"],
        segments=14,
        samples_per_seg=2,
    )
    parts.append((thumb, f"Hand_{side}"))

    finger_specs = [
        ("Index", -0.052, 0.452, 0.026, 0.020),
        ("Middle", -0.008, 0.442, 0.027, 0.021),
        ("Ring", 0.036, 0.454, 0.025, 0.019),
    ]
    for fname, y_rel, tip_z, r_base, r_tip in finger_specs:
        finger = _create_spline_tube(
            f"Finger_{fname}_{side}",
            [
                (sign * 0.618, -0.048 + y_rel, 0.525, r_base),
                (sign * 0.606, -0.055 + y_rel, 0.486, (r_base + r_tip) * 0.5),
                (sign * 0.592, -0.060 + y_rel, tip_z, r_tip),
            ],
            mats["vinyl"],
            segments=14,
            samples_per_seg=2,
        )
        parts.append((finger, f"Hand_{side}"))

    return parts


def _create_head_and_face(mats: dict[str, bpy.types.Material]) -> list[tuple[bpy.types.Object, str]]:
    """Create Baymax's pillowy wide oval head nestled snugly onto the torso with iconic connected eyes."""
    parts: list[tuple[bpy.types.Object, str]] = []

    # Short soft tucked neck fillet (no clunky tall cylinder step)
    neck_profile = _catmull_rom_sample(
        [
            (1.44, 0.185, 0.160, -0.006),
            (1.48, 0.138, 0.122, -0.008),
            (1.52, 0.118, 0.106, -0.010),
            (1.56, 0.128, 0.114, -0.012),
        ],
        samples_per_seg=3,
    )
    neck = _create_lathe_object("Neck", neck_profile, segments=28, mat=mats["vinyl"])
    parts.append((neck, "Neck"))

    # Wide pillowy oval head nestled warmly right above shoulders
    bm = bmesh.new()
    bmesh.ops.create_uvsphere(bm, u_segments=40, v_segments=26, radius=1.0)
    head_center = Vector((0.0, -0.016, 1.695))
    rx, ry, rz = 0.246, 0.178, 0.165
    for v in bm.verts:
        nx, ny, nz = v.co.x, v.co.y, v.co.z
        cheek_boost = 1.0 + 0.045 * (1.0 - abs(nz)) * (nx * nx)
        front_flatten = 0.94 if ny < 0.0 else 1.0
        v.co = Vector(
            (
                head_center.x + nx * rx * cheek_boost,
                head_center.y + ny * ry * front_flatten,
                head_center.z + nz * rz,
            )
        )
    parts.append((_new_mesh_obj("Head", bm, mats["vinyl"]), "Head"))

    def face_y(x: float, z: float) -> float:
        dx = x / (rx * 1.01)
        dz = (z - head_center.z) / rz
        inside = max(0.05, 1.0 - dx * dx - dz * dz)
        return head_center.y - (ry * 0.94) * math.sqrt(inside)

    eye_z = 1.698
    eye_x = 0.088

    for side, sign in (("L", 1.0), ("R", -1.0)):
        ex = sign * eye_x
        ey = face_y(ex, eye_z) - 0.002
        eye = _create_ellipsoid(
            f"Eye_{side}",
            (ex, ey, eye_z),
            (0.025, 0.014, 0.028),
            mats["eye"],
            u_segs=20,
            v_segs=14,
            rot_euler=(0.0, 0.0, sign * 0.28),
        )
        parts.append((eye, f"EyeBlink_{side}"))

    bm_bridge = bmesh.new()
    steps = 16
    tube_segs = 12
    bridge_rad = 0.0046
    bridge_rings = []
    for s in range(steps + 1):
        t = s / steps
        x = -eye_x + (2.0 * eye_x) * t
        y = face_y(x, eye_z) - 0.003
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

    parts.append((_new_mesh_obj("Eye_Bridge", bm_bridge, mats["eye"]), "Head"))
    return parts


def build_baymax_parts(mats: dict[str, bpy.types.Material]) -> list[tuple[bpy.types.Object, str]]:
    parts: list[tuple[bpy.types.Object, str]] = []

    # Oversampled Catmull-Rom smooth pear-shaped inflatable torso (silky belly curve, zero crease)
    torso_ctrl = [
        (0.41, 0.23, 0.20, 0.000),
        (0.48, 0.40, 0.35, -0.015),
        (0.60, 0.51, 0.45, -0.036),
        (0.75, 0.555, 0.495, -0.050),
        (0.92, 0.535, 0.470, -0.044),
        (1.09, 0.475, 0.408, -0.026),
        (1.24, 0.405, 0.335, -0.012),
        (1.37, 0.320, 0.262, -0.005),
        (1.46, 0.215, 0.180, -0.005),
        (1.50, 0.145, 0.125, -0.006),
    ]
    torso_rings = _catmull_rom_sample(torso_ctrl, samples_per_seg=4)
    torso = _create_lathe_object("Torso", torso_rings, segments=40, mat=mats["vinyl"])
    parts.append((torso, "TORSO"))

    parts.extend(_create_chest_port(torso_rings, mats))
    parts.extend(_create_head_and_face(mats))
    parts.extend(_create_leg_parts("L", 1.0, mats))
    parts.extend(_create_leg_parts("R", -1.0, mats))
    parts.extend(_create_arm_parts("L", 1.0, mats))
    parts.extend(_create_arm_parts("R", -1.0, mats))
    return parts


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

    # Align torso/head bones so local +Z points toward +Y (back), meaning local +X pitches forward (-Y)
    back_vec = Vector((0.0, 1.0, 0.0))
    add_bone("Root", (0.0, 0.0, 0.0), (0.0, 0.0, 0.24), align_z=back_vec)
    add_bone("Pelvis", (0.0, 0.0, 0.50), (0.0, 0.0, 0.74), "Root", align_z=back_vec)
    add_bone("Spine", (0.0, 0.0, 0.74), (0.0, 0.0, 1.06), "Pelvis", align_z=back_vec)
    add_bone("Chest", (0.0, 0.0, 1.06), (0.0, 0.0, 1.46), "Spine", align_z=back_vec)
    add_bone("Neck", (0.0, -0.008, 1.46), (0.0, -0.012, 1.56), "Chest", align_z=back_vec)
    add_bone("Head", (0.0, -0.016, 1.56), (0.0, -0.016, 1.84), "Neck", align_z=back_vec)

    # Eye blink bones centered right at each eye so local Y (along bone axis) scales height cleanly
    add_bone("EyeBlink_L", (0.088, -0.174, 1.698), (0.088, -0.174, 1.748), "Head", align_z=back_vec)
    add_bone("EyeBlink_R", (-0.088, -0.174, 1.698), (-0.088, -0.174, 1.748), "Head", align_z=back_vec)

    # Align arm bones so local +Z points toward -Y (front), meaning:
    #   - local -X rotates the downward-pointing arm FORWARD & UP toward -Y (front of Baymax)!
    #   - local +Z (for L) / -Z (for R) raises the arm outward away from torso!
    front_vec = Vector((0.0, -1.0, 0.0))
    for side, sign in (("L", 1.0), ("R", -1.0)):
        add_bone(
            f"Shoulder_{side}",
            (sign * 0.28, -0.010, 1.30),
            (sign * 0.44, -0.010, 1.26),
            "Chest",
            align_z=front_vec,
        )
        add_bone(
            f"UpperArm_{side}",
            (sign * 0.44, -0.010, 1.26),
            (sign * 0.57, -0.016, 0.93),
            f"Shoulder_{side}",
            align_z=front_vec,
        )
        add_bone(
            f"Forearm_{side}",
            (sign * 0.57, -0.016, 0.93),
            (sign * 0.615, -0.044, 0.63),
            f"UpperArm_{side}",
            align_z=front_vec,
        )
        add_bone(
            f"Hand_{side}",
            (sign * 0.615, -0.044, 0.63),
            (sign * 0.615, -0.052, 0.46),
            f"Forearm_{side}",
            align_z=front_vec,
        )
        add_bone(
            f"Thigh_{side}",
            (sign * 0.215, 0.0, 0.48),
            (sign * 0.215, 0.0, 0.26),
            "Pelvis",
            align_z=front_vec,
        )
        add_bone(
            f"Shin_{side}",
            (sign * 0.215, 0.0, 0.26),
            (sign * 0.215, 0.0, 0.08),
            f"Thigh_{side}",
            align_z=front_vec,
        )
        add_bone(
            f"Foot_{side}",
            (sign * 0.215, 0.0, 0.08),
            (sign * 0.215, -0.12, 0.04),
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
    """Assign smooth analytical bone weights before joining into one skinned mesh."""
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
            w_chest = _smoothstep(0.94, 1.24, z)
            w_pelvis = 1.0 - _smoothstep(0.56, 0.84, z)
            w_spine = max(0.0, 1.0 - w_chest - w_pelvis)
            total = w_pelvis + w_spine + w_chest
            add_w("Pelvis", v.index, w_pelvis / total)
            add_w("Spine", v.index, w_spine / total)
            add_w("Chest", v.index, w_chest / total)
        elif weight_mode.startswith("LEG_"):
            side = weight_mode.split("_")[1]
            w_thigh = _smoothstep(0.20, 0.34, z)
            w_foot = 1.0 - _smoothstep(0.06, 0.14, z)
            w_shin = max(0.0, 1.0 - w_thigh - w_foot)
            total = w_thigh + w_shin + w_foot
            add_w(f"Thigh_{side}", v.index, w_thigh / total)
            add_w(f"Shin_{side}", v.index, w_shin / total)
            add_w(f"Foot_{side}", v.index, w_foot / total)
        elif weight_mode.startswith("ARM_"):
            side = weight_mode.split("_")[1]
            # Smooth continuous transition from Chest/Shoulder -> UpperArm -> Forearm -> Hand
            w_sh = _smoothstep(1.18, 1.36, z)
            w_up = _smoothstep(0.84, 1.02, z) * (1.0 - w_sh)
            w_ha = 1.0 - _smoothstep(0.58, 0.70, z)
            w_lo = max(0.0, 1.0 - w_sh - w_up - w_ha)
            total = w_sh + w_up + w_lo + w_ha
            add_w(f"Shoulder_{side}", v.index, w_sh / total)
            add_w(f"UpperArm_{side}", v.index, w_up / total)
            add_w(f"Forearm_{side}", v.index, w_lo / total)
            add_w(f"Hand_{side}", v.index, w_ha / total)
        else:
            add_w(weight_mode, v.index, 1.0)


def join_and_bind_mesh(
    parts: list[tuple[bpy.types.Object, str]],
    arm_obj: bpy.types.Object,
) -> bpy.types.Object:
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
    return baymax_mesh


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


def build_animations(arm_obj: bpy.types.Object) -> None:
    bpy.context.scene.render.fps = 30
    bpy.context.view_layer.objects.active = arm_obj
    bpy.ops.object.mode_set(mode="POSE")

    animated_bones = [
        "Pelvis",
        "Spine",
        "Chest",
        "Neck",
        "Head",
        "EyeBlink_L",
        "EyeBlink_R",
        "Shoulder_L",
        "UpperArm_L",
        "Forearm_L",
        "Hand_L",
        "Shoulder_R",
        "UpperArm_R",
        "Forearm_R",
        "Hand_R",
    ]

    if arm_obj.animation_data is None:
        arm_obj.animation_data_create()

    def make_clip(
        name: str,
        end_frame: int,
        keyframes: list[tuple[int, dict[str, dict[str, tuple[float, float, float]]]]],
    ) -> None:
        action = bpy.data.actions.new(name=name)
        action.use_fake_user = True
        arm_obj.animation_data.action = action
        for frame, pose in keyframes:
            _key_bones(arm_obj, frame, pose, animated_bones)

        track = arm_obj.animation_data.nla_tracks.new()
        track.name = name
        strip = track.strips.new(name, 1, action)
        strip.action_frame_start = 1
        strip.action_frame_end = end_frame
        if hasattr(strip, "action_slot") and hasattr(action, "slots") and len(action.slots) > 0:
            strip.action_slot = action.slots[0]
        track.mute = False

    # Note on aligned bone axes (right-hand rule X = Y x Z):
    # - Spine/Chest/Head (tail +Z, local +Z toward +Y):
    #     +X = lean/nod forward (-Y), +Y = yaw left, +Z = tilt head right
    # - EyeBlink_L/R (tail +Z): local Y scale squashes vertical height -> blink!
    # - UpperArm/Forearm/Hand (tail -Z, local +Z toward -Y, so local +X points toward -X):
    #     +X = lift arm FORWARD & UP toward front (-Y)
    #     UpperArm_L -Z = swing L arm outward; UpperArm_R +Z = swing R arm outward

    # 1. Idle: calm inflatable breathing + occasional soft blink (96 frames = 3.2s)
    idle_rest = {
        "UpperArm_L": {"rot": (2.0, 0.0, -3.0)},
        "UpperArm_R": {"rot": (2.0, 0.0, 3.0)},
    }
    idle_inhale = {
        "Spine": {"rot": (-1.5, 0.0, 0.0), "scale": (1.022, 1.012, 1.022)},
        "Chest": {"rot": (-1.5, 0.0, 0.0), "scale": (1.025, 1.010, 1.025)},
        "Head": {"rot": (1.5, 0.0, 0.0)},
        "UpperArm_L": {"rot": (4.0, 0.0, -7.0)},
        "UpperArm_R": {"rot": (4.0, 0.0, 7.0)},
    }
    idle_blink = {
        **idle_rest,
        "Spine": {"rot": (-0.6, 0.0, 0.0), "scale": (1.008, 1.004, 1.008)},
        "EyeBlink_L": {"scale": (1.0, 0.08, 1.0)},
        "EyeBlink_R": {"scale": (1.0, 0.08, 1.0)},
    }
    make_clip(
        "Idle",
        96,
        [
            (1, idle_rest),
            (46, idle_inhale),
            (68, idle_rest),
            (72, idle_blink),
            (76, idle_rest),
            (96, idle_rest),
        ],
    )

    # 2. Listening: attentive slight forward lean + endearing head tilt (72 frames = 2.4s)
    listen_a = {
        "Spine": {"rot": (4.0, 0.0, 0.0), "scale": (1.01, 1.005, 1.01)},
        "Chest": {"rot": (3.0, 0.0, 0.0)},
        "Head": {"rot": (-3.0, 2.0, 9.0)},
        "UpperArm_L": {"rot": (8.0, 0.0, -8.0)},
        "Forearm_L": {"rot": (10.0, 0.0, 0.0)},
        "UpperArm_R": {"rot": (8.0, 0.0, 8.0)},
        "Forearm_R": {"rot": (10.0, 0.0, 0.0)},
    }
    listen_b = {
        "Spine": {"rot": (5.0, 0.0, 0.0), "scale": (1.024, 1.012, 1.024)},
        "Chest": {"rot": (3.5, 0.0, 0.0), "scale": (1.02, 1.008, 1.02)},
        "Head": {"rot": (-2.0, 3.0, 11.5)},
        "UpperArm_L": {"rot": (11.0, 0.0, -11.0)},
        "Forearm_L": {"rot": (14.0, 0.0, 0.0)},
        "UpperArm_R": {"rot": (11.0, 0.0, 11.0)},
        "Forearm_R": {"rot": (14.0, 0.0, 0.0)},
    }
    listen_blink = {
        **listen_a,
        "EyeBlink_L": {"scale": (1.0, 0.08, 1.0)},
        "EyeBlink_R": {"scale": (1.0, 0.08, 1.0)},
    }
    make_clip(
        "Listening",
        72,
        [
            (1, listen_a),
            (36, listen_b),
            (54, listen_a),
            (58, listen_blink),
            (62, listen_a),
            (72, listen_a),
        ],
    )

    # 3. Looking: upright visual inspection with smooth left-right head scan (84 frames = 2.8s)
    look_center = {
        "Spine": {"rot": (2.5, 0.0, 0.0)},
        "Chest": {"rot": (1.5, 0.0, 0.0)},
        "Head": {"rot": (-2.0, 0.0, 0.0)},
        "UpperArm_L": {"rot": (6.0, 0.0, -6.0)},
        "UpperArm_R": {"rot": (6.0, 0.0, 6.0)},
    }
    look_left = {
        "Spine": {"rot": (3.0, 3.5, 0.0), "scale": (1.015, 1.008, 1.015)},
        "Chest": {"rot": (2.0, 4.0, 0.0)},
        "Head": {"rot": (-3.0, 16.0, 3.0)},
        "UpperArm_L": {"rot": (8.0, 0.0, -8.0)},
        "UpperArm_R": {"rot": (5.0, 0.0, 5.0)},
    }
    look_right = {
        "Spine": {"rot": (3.0, -3.5, 0.0), "scale": (1.015, 1.008, 1.015)},
        "Chest": {"rot": (2.0, -4.0, 0.0)},
        "Head": {"rot": (-3.0, -16.0, -3.0)},
        "UpperArm_L": {"rot": (5.0, 0.0, -5.0)},
        "UpperArm_R": {"rot": (8.0, 0.0, 8.0)},
    }
    look_blink = {
        **look_center,
        "EyeBlink_L": {"scale": (1.0, 0.08, 1.0)},
        "EyeBlink_R": {"scale": (1.0, 0.08, 1.0)},
    }
    make_clip(
        "Looking",
        84,
        [
            (1, look_center),
            (22, look_left),
            (40, look_center),
            (43, look_blink),
            (46, look_center),
            (66, look_right),
            (84, look_center),
        ],
    )

    # 4. Thinking: gentle upward head tilt + right hand raised thoughtfully forward (90 frames = 3.0s)
    think_a = {
        "Spine": {"rot": (-1.0, 0.0, -2.0)},
        "Chest": {"rot": (-1.5, 0.0, -2.0)},
        "Head": {"rot": (-7.0, 6.0, -8.0)},
        "UpperArm_R": {"rot": (34.0, 0.0, 14.0)},
        "Forearm_R": {"rot": (42.0, 0.0, -14.0)},
        "Hand_R": {"rot": (10.0, 0.0, 0.0)},
        "UpperArm_L": {"rot": (4.0, 0.0, -5.0)},
    }
    think_b = {
        "Spine": {"rot": (-2.0, 0.0, 2.0), "scale": (1.02, 1.01, 1.02)},
        "Chest": {"rot": (-2.0, 0.0, 2.0), "scale": (1.02, 1.01, 1.02)},
        "Head": {"rot": (-9.0, 9.0, -11.0)},
        "UpperArm_R": {"rot": (40.0, 0.0, 16.0)},
        "Forearm_R": {"rot": (48.0, 0.0, -16.0)},
        "Hand_R": {"rot": (14.0, 0.0, 0.0)},
        "UpperArm_L": {"rot": (6.0, 0.0, -7.0)},
    }
    make_clip(
        "Thinking",
        90,
        [
            (1, think_a),
            (45, think_b),
            (90, think_a),
        ],
    )

    # 5. Speaking: iconic warm Baymax forward greeting wave + calm cadence (78 frames = 2.6s)
    speak_a = {
        "Spine": {"rot": (-1.0, 0.0, 0.0), "scale": (1.012, 1.006, 1.012)},
        "Chest": {"rot": (-1.0, 2.0, 0.0)},
        "Head": {"rot": (1.0, -2.0, 4.0)},
        "UpperArm_R": {"rot": (52.0, 0.0, 20.0)},
        "Forearm_R": {"rot": (46.0, 0.0, 10.0)},
        "Hand_R": {"rot": (8.0, 0.0, 10.0)},
        "UpperArm_L": {"rot": (14.0, 0.0, -10.0)},
        "Forearm_L": {"rot": (18.0, 0.0, 0.0)},
    }
    speak_b = {
        "Spine": {"rot": (-2.0, 0.0, 0.0), "scale": (1.026, 1.012, 1.026)},
        "Chest": {"rot": (-1.5, -2.0, 0.0), "scale": (1.022, 1.01, 1.022)},
        "Head": {"rot": (-2.0, 2.0, -3.0)},
        "UpperArm_R": {"rot": (58.0, 0.0, 26.0)},
        "Forearm_R": {"rot": (52.0, 0.0, -14.0)},
        "Hand_R": {"rot": (10.0, 0.0, -12.0)},
        "UpperArm_L": {"rot": (18.0, 0.0, -13.0)},
        "Forearm_L": {"rot": (24.0, 0.0, 0.0)},
    }
    speak_blink = {
        **speak_a,
        "EyeBlink_L": {"scale": (1.0, 0.08, 1.0)},
        "EyeBlink_R": {"scale": (1.0, 0.08, 1.0)},
    }
    make_clip(
        "Speaking",
        78,
        [
            (1, speak_a),
            (20, speak_b),
            (40, speak_a),
            (58, speak_b),
            (66, speak_blink),
            (70, speak_a),
            (78, speak_a),
        ],
    )

    # 6. Error: empathetic gentle head shake + softly relaxed arms (72 frames = 2.4s)
    err_mid = {
        "Spine": {"rot": (3.0, 0.0, 0.0)},
        "Chest": {"rot": (2.5, 0.0, 0.0)},
        "Head": {"rot": (6.0, 0.0, 0.0)},
        "UpperArm_L": {"rot": (4.0, 0.0, -4.0)},
        "UpperArm_R": {"rot": (4.0, 0.0, 4.0)},
    }
    err_left = {
        **err_mid,
        "Head": {"rot": (7.0, 12.0, 2.0)},
    }
    err_right = {
        **err_mid,
        "Head": {"rot": (7.0, -12.0, -2.0)},
    }
    make_clip(
        "Error",
        72,
        [
            (1, err_mid),
            (18, err_left),
            (36, err_mid),
            (54, err_right),
            (72, err_mid),
        ],
    )

    arm_obj.animation_data.action = None
    _reset_pose(arm_obj)
    bpy.ops.object.mode_set(mode="OBJECT")


def setup_preview_studio() -> None:
    """Add soft clinical studio lighting and camera for Blender previewing."""
    world = bpy.data.worlds.new("StudioWorld")
    bpy.context.scene.world = world
    if not world.use_nodes:
        world.use_nodes = True
    bg = next((n for n in world.node_tree.nodes if n.type == "BACKGROUND"), None)
    if bg is not None:
        bg.inputs["Color"].default_value = (0.88, 0.90, 0.93, 1.0)
        bg.inputs["Strength"].default_value = 0.8

    def add_area_light(name: str, loc: tuple[float, float, float], target: tuple[float, float, float], energy: float, size: float) -> None:
        ldata = bpy.data.lights.new(name=name, type="AREA")
        ldata.energy = energy
        ldata.size = size
        lobj = bpy.data.objects.new(name=name, object_data=ldata)
        bpy.context.collection.objects.link(lobj)
        lobj.location = Vector(loc)
        direction = Vector(target) - lobj.location
        lobj.rotation_euler = direction.to_track_quat("-Z", "Y").to_euler()

    add_area_light("KeyLight", (2.6, -3.2, 3.0), (0.0, 0.0, 1.0), energy=180.0, size=2.4)
    add_area_light("FillLight", (-2.8, -2.4, 1.8), (0.0, 0.0, 1.0), energy=85.0, size=2.8)
    add_area_light("RimLight", (0.2, 2.8, 2.6), (0.0, 0.0, 1.2), energy=120.0, size=2.2)

    cam_data = bpy.data.cameras.new("PreviewCamera")
    cam_data.lens = 50.0
    cam_obj = bpy.data.objects.new("PreviewCamera", cam_data)
    bpy.context.collection.objects.link(cam_obj)
    cam_obj.location = Vector((0.0, -3.9, 1.15))
    cam_obj.rotation_euler = (Vector((0.0, 0.0, 0.96)) - cam_obj.location).to_track_quat("-Z", "Y").to_euler()
    bpy.context.scene.camera = cam_obj


def export_assets(arm_obj: bpy.types.Object, mesh_obj: bpy.types.Object) -> None:
    BLEND_OUT.parent.mkdir(parents=True, exist_ok=True)
    GLB_OUT.parent.mkdir(parents=True, exist_ok=True)

    bpy.ops.wm.save_as_mainfile(filepath=str(BLEND_OUT))

    bpy.ops.object.select_all(action="DESELECT")
    arm_obj.select_set(True)
    mesh_obj.select_set(True)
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
    parts = build_baymax_parts(mats)
    arm_obj = build_armature()
    mesh_obj = join_and_bind_mesh(parts, arm_obj)
    build_animations(arm_obj)
    setup_preview_studio()
    export_assets(arm_obj, mesh_obj)

    poly_count = len(mesh_obj.data.polygons)
    tri_count = sum(len(p.vertices) - 2 for p in mesh_obj.data.polygons)
    min_z = min(v.co.z for v in mesh_obj.data.vertices)
    max_z = max(v.co.z for v in mesh_obj.data.vertices)
    glb_kb = GLB_OUT.stat().st_size / 1024.0
    print(
        f"Baymax built: {poly_count} polys (~{tri_count} tris), "
        f"Z=[{min_z:.3f}, {max_z:.3f}], GLB={glb_kb:.1f} KB"
    )


if __name__ == "__main__":
    build_all()
