import json
import threading
from baymax.state import BaymaxState, OverlayController
from baymax.vision import VisionError
from baymax.voice import (
    CLOSE_PANEL_REPLY,
    EXIT_REPLY,
    MINIMIZE_REPLY,
    VISION_DISABLED_REPLY,
    VISION_ERROR_REPLY,
    VOICE_SYSTEM_PROMPT,
    clean_for_speech,
    is_close_panel_command,
    is_exit_command,
    is_minimize_command,
    is_vision_command,
    parse_args,
    reply_asks_pain_scale,
    resolve_vision_images,
    run_voice_loop,
)


def test_clean_for_speech_strips_markdown_and_normalizes_whitespace():
    raw = "## Summary\n**Hello** _there_, check `BMI`!\n\n  Take   a breath."
    assert clean_for_speech(raw) == "Summary Hello there, check BMI! Take a breath."


def test_clean_for_speech_handles_empty_or_symbols_only():
    assert clean_for_speech("  ***   ") == ""


def test_voice_system_prompt_mentions_tools():
    assert "calculate_bmi" in VOICE_SYSTEM_PROMPT
    assert "log_health_note" in VOICE_SYSTEM_PROMPT
    assert "get_recent_health_logs" in VOICE_SYSTEM_PROMPT


def test_voice_system_prompt_acknowledges_voice_modality():
    assert "microphone" in VOICE_SYSTEM_PROMPT
    assert "speaker" in VOICE_SYSTEM_PROMPT


def test_parse_args_defaults_and_overrides():
    default_args = parse_args([])
    assert default_args.wake is None
    assert default_args.threshold == 0.45
    assert default_args.manual is False

    custom_args = parse_args(["--wake", "data/hey_bay_max.onnx", "--threshold", "0.65", "--manual"])
    assert custom_args.wake == "data/hey_bay_max.onnx"
    assert custom_args.threshold == 0.65
    assert custom_args.manual is True


def test_is_exit_command_matches_explicit_exit_phrases():
    assert is_exit_command("Stop your system.") is True
    assert is_exit_command("I'm satisfied with my care.") is True
    assert is_exit_command("Please shut down") is True
    assert is_exit_command("Goodbye!") is True
    assert is_exit_command("Bye Baymax.") is True


def test_is_exit_command_avoids_health_false_positives():
    assert is_exit_command("") is False
    assert is_exit_command("I can't stop coughing.") is False
    assert is_exit_command("I quit smoking last week.") is False
    assert is_exit_command("I am not satisfied with my care.") is False
    assert is_exit_command("I can't go to sleep.") is False


def test_is_vision_command_matches_explicit_vision_phrases():
    assert is_vision_command("Baymax, look at this rash.") is True
    assert is_vision_command("Can you take a look at my wrist?") is True
    assert is_vision_command("What do you see here?") is True
    assert is_vision_command("Can you see this medicine bottle?") is True
    assert is_vision_command("Can you see me?") is True
    assert is_vision_command("Do you see me?") is True
    assert is_vision_command("And now what you see.") is True
    assert is_vision_command("What can you see?") is True
    assert is_vision_command("Look again.") is True
    assert is_vision_command("Take another look.") is True
    assert is_vision_command("Please use your camera.") is True
    assert is_vision_command("Take a photo of this.") is True


def test_is_vision_command_avoids_casual_speech_false_positives():
    assert is_vision_command("") is False
    assert is_vision_command("I see a doctor tomorrow.") is False
    assert is_vision_command("I feel dizzy when I look up.") is False
    assert is_vision_command("Check my recent health logs.") is False
    assert is_vision_command("I looked tired today.") is False
    assert is_vision_command("Can you take a look at my recent health logs?") is False
    assert is_vision_command("It hurts to look at my phone screen.") is False
    assert is_vision_command("Please don't use your camera.") is False
    assert is_vision_command("Don't look at this right now.") is False
    assert is_vision_command("Do not take a picture.") is False
    assert is_vision_command("I don't know what this is, look at this.") is True


def test_voice_parse_args_camera_and_no_vision_flags():
    defaults = parse_args([])
    assert defaults.camera == 0
    assert defaults.no_vision is False
    assert defaults.no_sfx is False

    custom = parse_args(["--camera", "2", "--no-vision", "--no-sfx"])
    assert custom.camera == 2
    assert custom.no_vision is True
    assert custom.no_sfx is True


def test_voice_system_prompt_acknowledges_vision_and_safety_boundary():
    prompt_lower = VOICE_SYSTEM_PROMPT.lower()
    assert "image" in prompt_lower or "snapshot" in prompt_lower
    assert "diagnos" in prompt_lower
    assert "cannot see" not in prompt_lower


def test_resolve_vision_images_handles_normal_disabled_and_camera_error(capsys):
    called = []

    def ok_capture(camera_index):
        called.append(camera_index)
        return b"\xff\xd8snap"

    assert resolve_vision_images("My head hurts", vision_enabled=True, capture_fn=ok_capture) == (
        None,
        None,
    )
    assert called == []

    assert resolve_vision_images("Look at this", vision_enabled=False, capture_fn=ok_capture) == (
        None,
        VISION_DISABLED_REPLY,
    )
    assert called == []

    assert resolve_vision_images(
        "Look at this", vision_enabled=True, camera_index=2, capture_fn=ok_capture
    ) == ([b"\xff\xd8snap"], None)
    assert called == [2]

    def fail_capture(_camera_index):
        raise VisionError("no webcam available on index 0")

    assert resolve_vision_images(
        "What do you see?", vision_enabled=True, capture_fn=fail_capture
    ) == (None, VISION_ERROR_REPLY)
    assert "no webcam available on index 0" in capsys.readouterr().out


def test_is_close_panel_command_matches_explicit_phrases_and_avoids_false_positives():
    assert is_close_panel_command("Close health logs.") is True
    assert is_close_panel_command("Please hide my health history.") is True
    assert is_close_panel_command("Close the health logs.") is True
    assert is_close_panel_command("Hide the health history.") is True
    assert is_close_panel_command("Hide the panel.") is True
    assert is_close_panel_command("Close panel") is True
    assert is_close_panel_command("Close logs.") is True
    assert is_close_panel_command("Hide history.") is True
    assert is_close_panel_command("Close it.") is True
    assert is_close_panel_command("Hide it.") is True
    assert is_close_panel_command("Dismiss.") is True

    assert is_close_panel_command("") is False
    assert is_close_panel_command("Don't close it.") is False
    assert is_close_panel_command("Please don't hide the panel.") is False
    assert is_close_panel_command("I feel dizzy when I close my eyes.") is False
    assert is_close_panel_command("Show my health logs.") is False


def test_voice_parse_args_ui_flags():
    defaults = parse_args([])
    assert defaults.ui is False
    assert defaults.edge == "right"
    assert defaults.hide_delay == 3.0
    assert defaults.show_idle is False

    custom = parse_args(["--ui", "--edge", "left", "--hide-delay", "5.5", "--show-idle"])
    assert custom.ui is True
    assert custom.edge == "left"
    assert custom.hide_delay == 5.5
    assert custom.show_idle is True


def test_run_voice_loop_emits_states_opens_and_closes_health_panel_and_exits():
    ctrl = OverlayController(hide_delay_s=3.0, show_idle=False)
    spoken = []
    states_seen = []

    orig_emit = ctrl.emit

    def recording_emit(event):
        states_seen.append(event)
        orig_emit(event)
        ctrl.drain(now=10.0)

    ctrl.emit = recording_emit

    transcripts = iter(
        [
            "Show my recent health logs.",
            "Close health logs.",
            "Stop your system.",
            "I am satisfied with my care.",
        ]
    )

    class _FakeSTT:
        def record_vad(self, *, stop_event=None):
            return [0.1]

        def transcribe(self, audio):
            return next(transcripts)

    class _FakeTTS:
        def speak(self, text):
            spoken.append(text)

    def fake_turn(
        history,
        user_text,
        *,
        images=None,
        system_prompt="",
        on_tool_call=None,
        on_tool_result=None,
    ):
        if on_tool_call:
            on_tool_call("get_recent_health_logs", {"limit": 5})
        if on_tool_result:
            on_tool_result(
                "get_recent_health_logs",
                {"limit": 5},
                json.dumps(
                    {
                        "count": 1,
                        "entries": [
                            {
                                "timestamp": "2026-12-25T14:00:00+00:00",
                                "note": "Mild headache",
                                "pain_scale": 2,
                            }
                        ],
                    }
                ),
            )
        return "You logged a mild headache with pain level 2."

    args = parse_args(["--manual", "--ui"])
    run_voice_loop(
        stt=_FakeSTT(),
        tts=_FakeTTS(),
        wake=None,
        args=args,
        controller=ctrl,
        stop_event=threading.Event(),
        input_fn=lambda _: "",
        turn_fn=fake_turn,
    )

    assert any(ev.health_logs_loading for ev in states_seen)
    assert any(ev.health_logs and ev.health_logs[0].note == "Mild headache" for ev in states_seen)
    assert any(ev.close_health_logs for ev in states_seen)
    assert states_seen[-1].shutdown is True
    assert ctrl.shutdown_requested is True
    assert CLOSE_PANEL_REPLY in spoken
    assert any("cannot deactivate until you say you are satisfied" in s.lower() for s in spoken)
    assert any("deactivate" in s.lower() and "goodbye" in s.lower() for s in spoken)


def test_run_voice_loop_preserves_error_state_without_immediate_idle_overwrite():
    ctrl = OverlayController(hide_delay_s=3.0, show_idle=False)
    states_seen = []

    orig_emit = ctrl.emit

    def recording_emit(event):
        states_seen.append(event)
        orig_emit(event)
        ctrl.drain(now=10.0)

    ctrl.emit = recording_emit

    transcripts = iter(["Hello Baymax", "I am satisfied with my care."])

    class _FakeSTT:
        def record_vad(self, *, stop_event=None):
            return [0.1]

        def transcribe(self, audio):
            return next(transcripts)

    class _FakeTTS:
        def speak(self, text):
            pass

    def failing_turn(*args, **kwargs):
        raise ConnectionError("Ollama offline")

    args = parse_args(["--manual", "--ui"])
    run_voice_loop(
        stt=_FakeSTT(),
        tts=_FakeTTS(),
        wake=None,
        args=args,
        controller=ctrl,
        stop_event=threading.Event(),
        input_fn=lambda _: "",
        turn_fn=failing_turn,
    )

    error_idx = next(i for i, ev in enumerate(states_seen) if ev.state is BaymaxState.ERROR)
    # Next event after ConnectionError must be the next LISTENING turn, NOT an immediate IDLE overwrite.
    assert states_seen[error_idx + 1].state is BaymaxState.LISTENING


def test_run_voice_loop_handles_vision_error_tool_error_and_ignores_close_when_panel_closed():
    ctrl = OverlayController(hide_delay_s=3.0, show_idle=False)
    states_seen = []
    turns_called = []

    orig_emit = ctrl.emit

    def recording_emit(event):
        states_seen.append(event)
        orig_emit(event)
        ctrl.drain(now=10.0)

    ctrl.emit = recording_emit

    transcripts = iter(
        [
            "Close panel.",  # Panel is closed: must go to turn_fn, not close_health_logs
            "Look at this.",  # Camera fails -> ERROR state
            "Show my health logs.",  # Tool returns error string -> health_logs_error
            "I am satisfied with my care.",
        ]
    )

    class _FakeSTT:
        def record_vad(self, *, stop_event=None):
            return [0.1]

        def transcribe(self, audio):
            return next(transcripts)

    class _FakeTTS:
        def speak(self, text):
            pass

    def fake_turn(
        history,
        user_text,
        *,
        images=None,
        system_prompt="",
        on_tool_call=None,
        on_tool_result=None,
    ):
        turns_called.append(user_text)
        if "health logs" in user_text.lower() and on_tool_result:
            on_tool_result("get_recent_health_logs", {}, "Error saat menjalankan: unreadable")
        return "Done."

    def failing_camera(_camera_index):
        raise VisionError("camera disconnected")

    args = parse_args(["--manual", "--ui"])
    run_voice_loop(
        stt=_FakeSTT(),
        tts=_FakeTTS(),
        wake=None,
        args=args,
        controller=ctrl,
        stop_event=threading.Event(),
        input_fn=lambda _: "",
        turn_fn=fake_turn,
        capture_fn=failing_camera,
    )

    assert "Close panel." in turns_called
    assert not any(ev.close_health_logs for ev in states_seen)
    assert any(ev.state is BaymaxState.ERROR and "Camera" in ev.subtitle for ev in states_seen)
    assert any(ev.health_logs_error and "unreadable" in ev.health_logs_error for ev in states_seen)


def test_voice_parse_args_ui_mode_defaults_to_3d_and_accepts_2d():
    assert parse_args([]).ui_mode == "3d"
    assert parse_args(["--ui", "--ui-mode", "2d"]).ui_mode == "2d"
    assert parse_args(["--ui", "--ui-mode", "3d"]).ui_mode == "3d"


def test_is_minimize_command_matches_explicit_phrases_and_avoids_health_false_positives():
    for phrase in (
        "Minimize.",
        "Minimize window",
        "Please minimize Baymax.",
        "Hide Baymax.",
        "Hide the window.",
        "Step back.",
        "Baymax go to sleep.",
        "Go to sleep.",
        "Please go to sleep.",
    ):
        assert is_minimize_command(phrase) is True, phrase

    for phrase in (
        "",
        "Don't minimize.",
        "Do not hide Baymax.",
        "I can't go to sleep.",
        "I want to go to sleep.",
        "Help me go to sleep.",
        "I have trouble going to sleep.",
        "How can I minimize my headache pain?",
        "How do I minimize swelling on my ankle?",
        "Ways to minimize side effects.",
        "I took a step back and twisted my ankle.",
    ):
        assert is_minimize_command(phrase) is False, phrase


def test_run_voice_loop_emits_summon_and_handles_voice_minimize_command():
    ctrl = OverlayController(hide_delay_s=3.0, show_idle=False)
    spoken = []
    states_seen = []
    turns_called = []

    orig_emit = ctrl.emit

    def recording_emit(event):
        states_seen.append(event)
        orig_emit(event)
        ctrl.drain(now=10.0)

    ctrl.emit = recording_emit

    transcripts = iter(["Minimize window.", "I am satisfied with my care."])

    class _FakeSTT:
        def record_vad(self, *, stop_event=None):
            return [0.1]

        def transcribe(self, audio):
            return next(transcripts)

    class _FakeTTS:
        def speak(self, text):
            spoken.append(text)

    def fake_turn(history, user_text, **kwargs):
        turns_called.append(user_text)
        return "Okay."

    args = parse_args(["--manual", "--ui"])
    run_voice_loop(
        stt=_FakeSTT(),
        tts=_FakeTTS(),
        wake=None,
        args=args,
        controller=ctrl,
        stop_event=threading.Event(),
        input_fn=lambda _: "",
        turn_fn=fake_turn,
    )

    assert any(ev.state is BaymaxState.LISTENING and ev.summon for ev in states_seen)
    assert MINIMIZE_REPLY in spoken
    assert any(ev.minimize_window for ev in states_seen)
    # Speaking MINIMIZE_REPLY must precede emitting minimize_window=True.
    speak_idx = next(i for i, ev in enumerate(states_seen) if ev.subtitle == MINIMIZE_REPLY)
    min_idx = next(i for i, ev in enumerate(states_seen) if ev.minimize_window)
    assert min_idx > speak_idx
    assert "Minimize window." not in turns_called

    # Without a UI controller, "Minimize window." is not intercepted.
    no_ui_turns = []
    no_ui_transcripts = iter(["Minimize window.", "I am satisfied with my care."])

    class _FakeSTT2:
        def record_vad(self, *, stop_event=None):
            return [0.1]

        def transcribe(self, audio):
            return next(no_ui_transcripts)

    run_voice_loop(
        stt=_FakeSTT2(),
        tts=_FakeTTS(),
        wake=None,
        args=parse_args(["--manual"]),
        controller=None,
        stop_event=threading.Event(),
        input_fn=lambda _: "",
        turn_fn=lambda _h, text, **kw: (no_ui_turns.append(text) or "OK"),
    )
    assert "Minimize window." in no_ui_turns


def test_voice_main_fails_fast_when_pywebview_missing_without_starting_worker(monkeypatch, capsys):
    import builtins
    import pytest
    from baymax import voice as voice_mod

    started = []

    class _FailIfStartedThread:
        def __init__(self, *args, **kwargs):
            pass

        def start(self):
            started.append(True)

    monkeypatch.setattr(voice_mod.threading, "Thread", _FailIfStartedThread)

    real_import = builtins.__import__

    def fake_import(name, *args, **kwargs):
        if name == "webview":
            raise ImportError("No module named 'webview'")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", fake_import)

    with pytest.raises(SystemExit) as exc_info:
        voice_mod.main(["--manual", "--ui", "--ui-mode", "3d"])

    assert exc_info.value.code == 1
    assert started == []
    out = capsys.readouterr().out
    assert "uv sync" in out
    assert "--ui-mode 2d" in out


def test_reply_asks_pain_scale_and_voice_loop_emits_chest_screen_for_tools_and_pain_questions():
    for prompt in (
        "On a scale of one to ten, how would you rate your pain?",
        "On a scale from one to ten, how much does it hurt?",
        "On a scale of 1-10, how bad is your headache?",
        "On a scale of one-to-ten, how severe is the pain?",
        "On a scale of 0 to 10, how would you rate your discomfort?",
        "How would you rate your back pain?",
        "How would you rate the pain right now?",
        "Please rate your pain from 1 to 10.",
        "Could you share your pain scale?",
    ):
        assert reply_asks_pain_scale(prompt) is True, prompt

    for non_prompt in (
        "Drink plenty of water and rest.",
        "Symptoms usually improve within 1 to 10 days.",
        "Rest for 1 to 10 minutes and drink water.",
        "You logged a headache with a pain scale of 3 yesterday.",
        "I could not save your pain scale right now.",
        "A pain scale helps doctors understand your discomfort.",
    ):
        assert reply_asks_pain_scale(non_prompt) is False, non_prompt

    ctrl = OverlayController(hide_delay_s=3.0, show_idle=False)
    events_seen = []
    orig_emit = ctrl.emit

    def recording_emit(ev):
        events_seen.append(ev)
        orig_emit(ev)
        ctrl.drain(now=10.0)

    ctrl.emit = recording_emit

    transcripts = iter(
        [
            "My head hurts.",
            "Log a headache pain scale 4.",
            "Calculate my BMI 65 kg 172 cm.",
            "I am satisfied with my care.",
        ]
    )

    class _FakeSTT:
        def record_vad(self, *, stop_event=None):
            return [0.1]

        def transcribe(self, audio):
            return next(transcripts)

    class _FakeTTS:
        def speak(self, text):
            pass

    def fake_turn(history, user_text, *, images=None, system_prompt="", on_tool_call=None, on_tool_result=None):
        low = user_text.lower()
        if "head hurts" in low:
            return "On a scale of one to ten, how would you rate your pain?"
        if "log a headache" in low and on_tool_result:
            on_tool_result(
                "log_health_note",
                {"note": "Headache", "pain_scale": 4},
                json.dumps({"status": "saved", "entry": {"timestamp": "2026-12-29T10:00:00+00:00", "note": "Headache", "pain_scale": 4}}),
            )
            return "I logged your headache at pain level 4."
        if "bmi" in low and on_tool_result:
            on_tool_result("calculate_bmi", {"weight_kg": 65, "height_cm": 172}, json.dumps({"bmi": 21.97, "unit": "kg/m^2"}))
            return "Your BMI is 21.97."
        return "Okay."

    run_voice_loop(
        stt=_FakeSTT(),
        tts=_FakeTTS(),
        wake=None,
        args=parse_args(["--manual", "--ui"]),
        controller=ctrl,
        stop_event=threading.Event(),
        input_fn=lambda _: "",
        turn_fn=fake_turn,
    )

    assert any(ev.chest_screen == {"mode": "pain_scale", "pain_scale": None} for ev in events_seen)
    assert any(ev.chest_screen == {"mode": "pain_scale", "pain_scale": 4} for ev in events_seen)
    assert any(ev.chest_screen == {"mode": "bmi", "bmi": 21.97, "unit": "kg/m^2"} for ev in events_seen)


def test_voice_system_prompt_is_bilingual_honest_and_gesture_aware():
    prompt_lower = VOICE_SYSTEM_PROMPT.lower()
    assert "calculate_bmi" in VOICE_SYSTEM_PROMPT
    assert "log_health_note" in VOICE_SYSTEM_PROMPT
    assert "update_health_note" in VOICE_SYSTEM_PROMPT
    assert "get_recent_health_logs" in VOICE_SYSTEM_PROMPT
    assert "inspect_camera" in VOICE_SYSTEM_PROMPT
    assert "show_chest_screen" in VOICE_SYSTEM_PROMPT
    assert "control_baymax" in VOICE_SYSTEM_PROMPT
    assert "[gesture:" in prompt_lower
    assert "indonesia" in prompt_lower or "same language" in prompt_lower
    assert "not sure" in prompt_lower or "do not know" in prompt_lower or "invent" in prompt_lower
    assert "doctor" in prompt_lower or "medical professional" in prompt_lower


def test_reply_asks_pain_scale_supports_indonesian_prompts():
    from baymax.voice import reply_asks_pain_scale

    assert (
        reply_asks_pain_scale(
            "Saya akan mencatat bahwa Anda mengalami sakit kepala ringan. "
            "Berapa skala nyeri Anda dari 0 sampai 10?"
        )
        is True
    )
    assert (
        reply_asks_pain_scale("Dari satu sampai sepuluh, seberapa parah rasa nyeri Anda saat ini?")
        is True
    )
    assert (
        reply_asks_pain_scale(
            "Saya telah mencatat sakit kepala ringan dengan skala nyeri 3. "
            "Apakah ini sesuai dengan apa yang Anda rasakan saat ini?"
        )
        is False
    )


def test_run_voice_loop_passes_extra_tools_emits_gesture_and_handles_agentic_minimize():
    ctrl = OverlayController(hide_delay_s=3.0, show_idle=False)
    events_seen = []
    spoken = []
    orig_emit = ctrl.emit

    def recording_emit(ev):
        events_seen.append(ev)
        orig_emit(ev)
        ctrl.drain(now=10.0)

    ctrl.emit = recording_emit

    long_reply = (
        "Kurang tidur membuat sistem saraf lelah dan bisa memicu pusing ringan. "
        "Cobalah cukup istirahat dan minum air, lalu konsultasikan ke dokter jika sering berulang."
    )
    transcripts = iter(
        [
            "Kenapa kepala saya pusing kalau kurang tidur? Sembunyi dulu habis jawab ya.",
            "I am satisfied with my care.",
        ]
    )

    class _FakeSTT:
        def record_vad(self, *, stop_event=None):
            return [0.1]

        def transcribe(self, audio):
            return next(transcripts)

    class _FakeTTS:
        def speak(self, text):
            spoken.append(text)

    def fake_turn(
        history,
        user_text,
        *,
        images=None,
        system_prompt="",
        extra_tools=None,
        on_tool_call=None,
        on_tool_result=None,
        on_gesture=None,
    ):
        assert extra_tools is not None
        assert "control_baymax" in extra_tools
        extra_tools["control_baymax"](action="minimize")
        if on_gesture:
            on_gesture("explain")
        return long_reply

    run_voice_loop(
        stt=_FakeSTT(),
        tts=_FakeTTS(),
        wake=None,
        args=parse_args(["--manual", "--ui"]),
        controller=ctrl,
        stop_event=threading.Event(),
        input_fn=lambda _: "",
        turn_fn=fake_turn,
    )

    speaking_ev = next(ev for ev in events_seen if ev.state is BaymaxState.SPEAKING)
    assert speaking_ev.gesture == "explain"
    # Full explanation must not be truncated at 64 chars.
    assert len(speaking_ev.subtitle) > 64
    assert speaking_ev.subtitle == long_reply
    assert any(ev.minimize_window for ev in events_seen)
    assert long_reply in spoken



