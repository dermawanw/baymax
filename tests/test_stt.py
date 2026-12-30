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


def test_stt_defaults_to_multilingual_small_model_and_auto_language():
    import inspect

    np = pytest.importorskip("numpy")
    from baymax import stt as stt_mod

    sig = inspect.signature(stt_mod.BaymaxSTT.__init__)
    assert sig.parameters["model_size"].default == "small"
    assert sig.parameters["language"].default is None

    captured = {}

    class _FakeModel:
        def transcribe(self, audio, **kwargs):
            captured.update(kwargs)
            return ([type("_Seg", (), {"text": "Kenapa kepala saya pusing?"})()], None)

    instance = stt_mod.BaymaxSTT.__new__(stt_mod.BaymaxSTT)
    instance.model = _FakeModel()
    instance.language = None
    text = instance.transcribe(np.ones(1600, dtype=np.float32))
    assert text == "Kenapa kepala saya pusing?"
    assert captured["language"] is None
    assert "baymax" in captured["initial_prompt"].lower()
    assert captured["condition_on_previous_text"] is False
    assert captured["vad_filter"] is True


def test_initial_prompt_excludes_destructive_exit_phrases():
    pytest.importorskip("numpy")
    from baymax.stt import INITIAL_PROMPT

    prompt_lower = INITIAL_PROMPT.lower()
    assert "satisfied with my care" not in prompt_lower
    assert "puas dengan perawatan" not in prompt_lower


def test_transcribe_filters_low_confidence_hallucinations_silence_and_fillers():
    np = pytest.importorskip("numpy")
    from baymax import stt as stt_mod

    def _seg(text: str, *, no_speech_prob: float = 0.05, avg_logprob: float = -0.25, compression_ratio: float = 1.0):
        return type(
            "_Seg",
            (),
            {
                "text": text,
                "no_speech_prob": no_speech_prob,
                "avg_logprob": avg_logprob,
                "compression_ratio": compression_ratio,
            },
        )()

    calls = []

    class _StubModel:
        def __init__(self, segments):
            self._segments = segments

        def transcribe(self, audio, **kwargs):
            calls.append(kwargs)
            return (list(self._segments), None)

    speech = np.full(16000, 0.08, dtype=np.float32)

    # 1. Near-silent audio must short-circuit to "" without invoking Whisper.
    silent_stt = stt_mod.BaymaxSTT.__new__(stt_mod.BaymaxSTT)
    silent_stt.model = _StubModel([_seg("Thank you.")])
    silent_stt.language = None
    assert silent_stt.transcribe(np.full(16000, 0.0005, dtype=np.float32)) == ""
    assert calls == []

    # 2. High no_speech_prob hallucination -> rejected.
    nospeech_stt = stt_mod.BaymaxSTT.__new__(stt_mod.BaymaxSTT)
    nospeech_stt.model = _StubModel([_seg(" Thank you.", no_speech_prob=0.92, avg_logprob=-0.80)])
    nospeech_stt.language = None
    assert nospeech_stt.transcribe(speech) == ""

    # 3. Very low logprob hallucination -> rejected.
    lowprob_stt = stt_mod.BaymaxSTT.__new__(stt_mod.BaymaxSTT)
    lowprob_stt.model = _StubModel([_seg(" I am satisfied with my care.", no_speech_prob=0.20, avg_logprob=-1.35)])
    lowprob_stt.language = None
    assert lowprob_stt.transcribe(speech) == ""

    # 4. Short non-lexical filler / phantom caption ("Hmm.", "Thank you for watching.") -> rejected.
    for phantom in ("Hmm.", "hm...", "Uh", "Thank you for watching.", "Terima kasih telah menonton."):
        filler_stt = stt_mod.BaymaxSTT.__new__(stt_mod.BaymaxSTT)
        filler_stt.model = _StubModel([_seg(phantom, no_speech_prob=0.10, avg_logprob=-0.30)])
        filler_stt.language = None
        assert filler_stt.transcribe(speech) == "", f"Should reject filler/phantom: {phantom}"

    # 5. Legitimate clear speech still passes untouched.
    real_stt = stt_mod.BaymaxSTT.__new__(stt_mod.BaymaxSTT)
    real_stt.model = _StubModel([_seg(" Halo Baymax, kepala saya pusing.", no_speech_prob=0.04, avg_logprob=-0.22)])
    real_stt.language = None
    assert real_stt.transcribe(speech) == "Halo Baymax, kepala saya pusing."


def test_record_vad_defaults_resist_brief_hmm_and_allow_natural_pause():
    import inspect

    pytest.importorskip("numpy")
    from baymax.stt import BaymaxSTT

    sig = inspect.signature(BaymaxSTT.record_vad)
    assert sig.parameters["min_speech_ms"].default >= 300
    assert sig.parameters["min_silence_ms"].default >= 1400

