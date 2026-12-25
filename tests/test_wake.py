import threading
import pytest
from baymax import wake
from baymax.wake import WakeWordGate, get_default_wake_model, resolve_wake_model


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


def test_get_default_wake_model_prefers_local_custom_model(tmp_path, monkeypatch):
    custom_file = tmp_path / "hey_bay_max.onnx"
    custom_file.write_bytes(b"fake-onnx")
    monkeypatch.setattr(wake, "CUSTOM_WAKE_MODEL_PATH", custom_file)

    assert get_default_wake_model() == custom_file.as_posix()


def test_get_default_wake_model_falls_back_to_builtin(tmp_path, monkeypatch):
    monkeypatch.setattr(wake, "CUSTOM_WAKE_MODEL_PATH", tmp_path / "missing.onnx")

    assert get_default_wake_model() == wake.DEFAULT_WAKE_MODEL


def test_wait_for_wake_returns_none_and_closes_stream_when_stop_event_set():
    np = pytest.importorskip("numpy")
    closed = []

    class _DummyStream:
        def __init__(self, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            closed.append(True)
            return False

    class _DummySD:
        InputStream = _DummyStream

    listener = wake.BaymaxWakeWord.__new__(wake.BaymaxWakeWord)
    listener._np = np
    listener._sd = _DummySD()
    listener.label = "hey_bay_max"
    listener.gate = WakeWordGate(threshold=0.5, patience=1, cooldown_s=0.0)
    listener.reset = lambda: None

    stop = threading.Event()
    stop.set()
    assert listener.wait_for_wake(stop_event=stop) is None
    assert closed == [True]
