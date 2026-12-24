from baymax.voice import VOICE_SYSTEM_PROMPT, clean_for_speech, is_exit_command, parse_args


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
