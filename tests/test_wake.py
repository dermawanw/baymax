import pytest
from baymax.wake import WakeWordGate, resolve_wake_model


def test_gate_requires_consecutive_frames_above_threshold():
    gate = WakeWordGate(threshold=0.5, patience=2, cooldown_s=0.0)
    gate.arm(now=10.0)

    assert gate.update(0.6, now=10.1) is False
    # Dip below threshold resets streak
    assert gate.update(0.2, now=10.2) is False
    assert gate.update(0.7, now=10.3) is False
    assert gate.update(0.8, now=10.4) is True
    # Streak resets after trigger
    assert gate.update(0.8, now=10.5) is False


def test_gate_suppresses_triggers_during_cooldown():
    gate = WakeWordGate(threshold=0.5, patience=1, cooldown_s=1.0)
    gate.arm(now=100.0)

    assert gate.update(0.95, now=100.2) is False
    assert gate.update(0.95, now=100.99) is False
    assert gate.update(0.95, now=101.0) is True


def test_resolve_wake_model_accepts_custom_onnx_path(tmp_path):
    custom_file = tmp_path / "hey_baymax.onnx"
    custom_file.write_bytes(b"fake-onnx")

    label, resolved = resolve_wake_model(str(custom_file))
    assert label == "hey_baymax"
    assert resolved == str(custom_file.resolve())


def test_resolve_wake_model_rejects_missing_onnx_path(tmp_path):
    missing = tmp_path / "hey_baymax.onnx"
    with pytest.raises(FileNotFoundError):
        resolve_wake_model(str(missing))
