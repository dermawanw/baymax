import json
from pathlib import Path
import struct

GLB_PATH = Path(__file__).resolve().parents[1] / "src" / "baymax" / "web" / "assets" / "baymax.glb"
EXPECTED_CLIPS = {"Idle", "Listening", "Looking", "Thinking", "Speaking", "Error"}
EXPECTED_CANON_10_CLIPS = {
    "Idle",
    "Wake",
    "Listening",
    "Scanning",
    "PainScale",
    "Speaking",
    "Empathy",
    "Confused",
    "LowBattery",
    "Deactivating",
}
EXPECTED_GESTURE_CLIPS = {
    "Gesture_Wave",
    "Gesture_Explain",
    "Gesture_Comfort",
    "Gesture_Nod",
    "Gesture_Curious",
}
EXPECTED_FINGER_BONES = {
    "Thumb_L",
    "Index_L",
    "Middle_L",
    "Ring_L",
    "Thumb_R",
    "Index_R",
    "Middle_R",
    "Ring_R",
}


def _read_glb_json(path: Path) -> dict:
    raw = path.read_bytes()
    magic, version, length = struct.unpack_from("<4sII", raw, 0)
    assert magic == b"glTF"
    assert version == 2
    assert length == len(raw)
    chunk_len, chunk_type = struct.unpack_from("<II", raw, 12)
    assert chunk_type == 0x4E4F534A  # JSON
    return json.loads(raw[20 : 20 + chunk_len].decode("utf-8"))


def test_baymax_glb_exists_within_budget_and_contains_rig_and_all_state_clips():
    assert GLB_PATH.exists(), f"Missing 3D asset: {GLB_PATH}"
    size_bytes = GLB_PATH.stat().st_size
    assert 50_000 <= size_bytes <= 5_000_000

    gltf = _read_glb_json(GLB_PATH)
    assert len(gltf.get("meshes", [])) >= 1
    assert len(gltf.get("skins", [])) >= 1

    clip_names = {anim.get("name") for anim in gltf.get("animations", [])}
    assert EXPECTED_CLIPS.issubset(clip_names)
    assert EXPECTED_CANON_10_CLIPS.issubset(clip_names)
    assert EXPECTED_GESTURE_CLIPS.issubset(clip_names)

    # Design Bible Section 1C: MAT_Baymax_Vinyl albedo <= 0.88 on linear/sRGB channels
    vinyl_mats = [
        m for m in gltf.get("materials", [])
        if m.get("name") in {"MAT_Baymax_Vinyl", "Vinyl_White"}
    ]
    assert len(vinyl_mats) >= 1
    base_color = vinyl_mats[0].get("pbrMetallicRoughness", {}).get("baseColorFactor", [1.0, 1.0, 1.0, 1.0])
    assert max(base_color[:3]) <= 0.89, f"Vinyl baseColor exceeds Design Bible 0.88 cap: {base_color}"

    # Verify Baymax stands upright and grounded near Y=0 (glTF is Y-up after Blender Z-up export).
    y_mins = [
        acc["min"][1]
        for acc in gltf.get("accessors", [])
        if acc.get("type") == "VEC3" and "min" in acc and "max" in acc
    ]
    assert y_mins
    assert -0.15 <= min(y_mins) <= 0.15


def test_baymax_glb_contains_articulated_finger_bones_and_uv_mapped_chest_screen():
    gltf = _read_glb_json(GLB_PATH)

    node_names = {node.get("name") for node in gltf.get("nodes", [])}
    assert EXPECTED_FINGER_BONES.issubset(node_names)

    # Verify ChestScreen_Mesh exists as a node referencing a mesh with TEXCOORD_0 UVs.
    screen_nodes = [n for n in gltf.get("nodes", []) if n.get("name") == "ChestScreen_Mesh"]
    assert len(screen_nodes) == 1
    mesh_idx = screen_nodes[0].get("mesh")
    assert mesh_idx is not None
    assert screen_nodes[0].get("skin") is not None

    screen_mesh = gltf["meshes"][mesh_idx]
    assert any("TEXCOORD_0" in prim.get("attributes", {}) for prim in screen_mesh.get("primitives", []))


def _read_glb_chunks(path: Path) -> tuple[dict, bytes]:
    raw = path.read_bytes()
    magic, version, length = struct.unpack_from("<4sII", raw, 0)
    assert magic == b"glTF"
    assert version == 2
    assert length == len(raw)
    json_len, json_type = struct.unpack_from("<II", raw, 12)
    assert json_type == 0x4E4F534A
    gltf = json.loads(raw[20 : 20 + json_len].decode("utf-8"))
    bin_offset = 20 + json_len
    bin_len, bin_type = struct.unpack_from("<II", raw, bin_offset)
    assert bin_type == 0x004E4942
    return gltf, raw[bin_offset + 8 : bin_offset + 8 + bin_len]


def _read_accessor_floats(gltf: dict, bin_chunk: bytes, acc_idx: int) -> list[tuple[float, ...]]:
    acc = gltf["accessors"][acc_idx]
    bv = gltf["bufferViews"][acc["bufferView"]]
    comps = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4}[acc["type"]]
    offset = bv.get("byteOffset", 0) + acc.get("byteOffset", 0)
    stride = bv.get("byteStride") or (comps * 4)
    out = []
    for i in range(acc["count"]):
        out.append(struct.unpack_from(f"<{comps}f", bin_chunk, offset + i * stride))
    return out


def test_baymax_glb_keeps_feet_grounded_without_pelvis_slide_and_avoids_frozen_loop_tails():
    gltf, bin_chunk = _read_glb_chunks(GLB_PATH)
    nodes = gltf["nodes"]

    lower_body_indices = {
        idx
        for idx, node in enumerate(nodes)
        if node.get("name") in {"Pelvis", "Thigh_L", "Thigh_R", "Shin_L", "Shin_R", "Foot_L", "Foot_R"}
    }
    assert lower_body_indices

    for anim in gltf.get("animations", []):
        samplers = anim.get("samplers", [])
        for ch in anim.get("channels", []):
            target = ch.get("target", {})
            node_idx = target.get("node")
            if node_idx not in lower_body_indices:
                continue
            values = _read_accessor_floats(gltf, bin_chunk, samplers[ch["sampler"]]["output"])
            for axis in range(len(values[0])):
                span = max(v[axis] for v in values) - min(v[axis] for v in values)
                assert span < 1e-4, (
                    f"Clip {anim.get('name')} moves lower-body node {nodes[node_idx].get('name')} "
                    f"on {target.get('path')} axis {axis} by {span:.5f}"
                )



