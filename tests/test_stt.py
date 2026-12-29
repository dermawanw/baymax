import threading
import pytest


def test_record_vad_returns_empty_array_and_closes_stream_when_stop_event_set():
    np = pytest.importorskip("numpy")
    from baymax import stt as stt_mod

    closed = []

    class _DummyStream:
        def __init__(self, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            closed.append(True)
            return False

    class _DummyVAD:
        def reset(self):
            pass

        def probability(self, frame):
            return 0.0

    instance = stt_mod.BaymaxSTT.__new__(stt_mod.BaymaxSTT)
    instance._vad = _DummyVAD()

    orig_sd = stt_mod.sd
    try:
        stt_mod.sd = type("_SD", (), {"InputStream": _DummyStream})()
        stop = threading.Event()
        stop.set()
        audio = instance.record_vad(stop_event=stop)
    finally:
        stt_mod.sd = orig_sd

    assert isinstance(audio, np.ndarray)
    assert audio.size == 0
    assert closed == [True]


def test_initial_prompt_includes_voice_vision_and_health_panel_phrases():
    pytest.importorskip("numpy")
    from baymax.stt import INITIAL_PROMPT

    prompt_lower = INITIAL_PROMPT.lower()
    for phrase in (
        "recent health logs",
        "health history",
        "close",
        "hide",
        "can you see me",
        "what do you see",
        "look at this",
        "minimize",
        "hide baymax",
    ):
        assert phrase in prompt_lower
