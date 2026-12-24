from baymax.vad import SpeechEndpointDetector


def test_detector_preserves_pre_roll_and_trims_trailing_silence():
    det = SpeechEndpointDetector(
        pre_roll_ms=64,      # 2 frames
        min_speech_ms=96,    # 3 frames
        min_silence_ms=128,  # 4 frames
        trailing_pad_ms=32,  # 1 frame
        start_timeout_ms=500,
    )

    assert det.process("w0", 0.05) == "waiting"
    assert det.process("w1", 0.05) == "waiting"
    assert det.process("w2", 0.05) == "waiting"
    assert det.process("s0", 0.80) == "speech_start"
    assert det.process("s1", 0.85) == "recording"
    assert det.process("s2", 0.70) == "recording"
    assert det.process("q0", 0.10) == "recording"
    assert det.process("q1", 0.10) == "recording"
    assert det.process("q2", 0.10) == "recording"
    assert det.process("q3", 0.10) == "done"

    # Keeps last 2 pre-roll frames + 3 speech frames + 1 trailing pad frame.
    assert det.collect() == ["w1", "w2", "s0", "s1", "s2", "q0"]


def test_detector_survives_brief_pause_mid_sentence():
    det = SpeechEndpointDetector(
        pre_roll_ms=32,
        min_speech_ms=64,
        min_silence_ms=128,  # 4 frames
        trailing_pad_ms=32,
    )

    assert det.process("s0", 0.8) == "speech_start"
    assert det.process("s1", 0.8) == "recording"
    # 2 frames of pause (< 4) should not stop recording
    assert det.process("p0", 0.1) == "recording"
    assert det.process("p1", 0.1) == "recording"
    # Speech resumes and resets silence counter
    assert det.process("s2", 0.9) == "recording"
    for i in range(3):
        assert det.process(f"q{i}", 0.1) == "recording"
    assert det.process("q3", 0.1) == "done"

    assert det.collect() == ["s0", "s1", "p0", "p1", "s2", "q0"]


def test_detector_ignores_brief_noise_spike_and_keeps_waiting():
    det = SpeechEndpointDetector(
        pre_roll_ms=32,
        min_speech_ms=96,    # 3 frames required
        min_silence_ms=64,   # 2 frames
        trailing_pad_ms=0,
        start_timeout_ms=640,
    )

    assert det.process("click", 0.9) == "speech_start"
    assert det.process("q0", 0.1) == "recording"
    assert det.process("q1", 0.1) == "waiting"

    assert det.process("s0", 0.8) == "speech_start"
    assert det.process("s1", 0.8) == "recording"
    assert det.process("s2", 0.8) == "recording"
    assert det.process("e0", 0.1) == "recording"
    assert det.process("e1", 0.1) == "done"

    assert det.collect() == ["q1", "s0", "s1", "s2"]


def test_detector_times_out_when_no_speech_detected():
    det = SpeechEndpointDetector(start_timeout_ms=96)  # 3 frames

    assert det.process("w0", 0.1) == "waiting"
    assert det.process("w1", 0.1) == "waiting"
    assert det.process("w2", 0.1) == "timeout"
    assert det.collect() == []


def test_detector_stops_at_max_speech_duration():
    det = SpeechEndpointDetector(pre_roll_ms=0, max_speech_ms=96)  # 3 frames

    assert det.process("s0", 0.9) == "speech_start"
    assert det.process("s1", 0.9) == "recording"
    assert det.process("s2", 0.9) == "done"
    assert det.collect() == ["s0", "s1", "s2"]
