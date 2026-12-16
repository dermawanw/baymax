import json
from baymax import tools


def test_calculate_bmi_valid():
    result = json.loads(tools.calculate_bmi(65, 172))
    assert result["bmi"] == 21.97


def test_calculate_bmi_invalid():
    assert tools.calculate_bmi(0, 172).startswith("Error:")


def test_log_health_note_clamps_pain_and_writes(tmp_path, monkeypatch):
    log_path = tmp_path / "health_log.jsonl"
    monkeypatch.setattr(tools, "LOG_FILE", log_path)

    result = json.loads(tools.log_health_note("pusing ringan", pain_scale=15))
    assert result["status"] == "saved"
    assert result["entry"]["pain_scale"] == 10

    lines = log_path.read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == 1
    assert json.loads(lines[0])["note"] == "pusing ringan"