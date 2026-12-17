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
    

def test_get_recent_health_logs_when_missing(tmp_path, monkeypatch):
    monkeypatch.setattr(tools, "LOG_FILE", tmp_path / "missing.jsonl")
    result = json.loads(tools.get_recent_health_logs())
    assert result["entries"] == []


def test_get_recent_health_logs_respects_limit(tmp_path, monkeypatch):
    log_path = tmp_path / "health_log.jsonl"
    monkeypatch.setattr(tools, "LOG_FILE", log_path)

    for i in range(4):
        tools.log_health_note(f"keluhan {i}", pain_scale=i)

    result = json.loads(tools.get_recent_health_logs(limit=2))
    assert result["count"] == 2
    assert [e["note"] for e in result["entries"]] == ["keluhan 2", "keluhan 3"]