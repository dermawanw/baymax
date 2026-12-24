from baymax.voice import VOICE_SYSTEM_PROMPT, clean_for_speech


def test_clean_for_speech_strips_markdown_and_normalizes_whitespace():
    raw = "## Summary\n**Hello** _there_, check `BMI`!\n\n  Take   a breath."
    assert clean_for_speech(raw) == "Summary Hello there, check BMI! Take a breath."


def test_clean_for_speech_handles_empty_or_symbols_only():
    assert clean_for_speech("  ***   ") == ""


def test_voice_system_prompt_mentions_tools():
    assert "calculate_bmi" in VOICE_SYSTEM_PROMPT
    assert "log_health_note" in VOICE_SYSTEM_PROMPT
    assert "get_recent_health_logs" in VOICE_SYSTEM_PROMPT
