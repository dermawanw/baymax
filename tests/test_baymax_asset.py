import json
from pathlib import Path
import struct

GLB_PATH = Path(__file__).resolve().parents[1] / "src" / "baymax" / "web" / "assets" / "baymax.glb"
EXPECTED_CLIPS = {"Idle", "Listening", "Looking", "Thinking", "Speaking", "Error"}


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
