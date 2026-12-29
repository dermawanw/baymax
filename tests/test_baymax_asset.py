import json
from pathlib import Path
import struct

GLB_PATH = Path(__file__).resolve().parents[1] / "src" / "baymax" / "web" / "assets" / "baymax.glb"
EXPECTED_CLIPS = {"Idle", "Listening", "Looking", "Thinking", "Speaking", "Error"}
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

