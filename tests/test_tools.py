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


def test_update_health_note_updates_latest_and_specific_entry_and_schema(tmp_path, monkeypatch):
    from ollama._utils import convert_function_to_tool

    log_path = tmp_path / "health_log.jsonl"
    monkeypatch.setattr(tools, "LOG_FILE", log_path)

    # Empty / missing log returns clean error
    missing = json.loads(tools.update_health_note(pain_scale=7))
    assert missing["status"] == "error"

    tools.log_health_note("Kepala agak pusing", pain_scale=3)
    tools.log_health_note("Nyeri dada", pain_scale=5)
    saved_third = json.loads(tools.log_health_note("Sakit kepala ringan", pain_scale=3))
    orig_ts = saved_third["entry"]["timestamp"]

    # Default entry_index=-1 updates the newest entry in-place and preserves note & timestamp
    updated = json.loads(tools.update_health_note(pain_scale=7))
    assert updated["status"] == "updated"
    assert updated["entry"]["note"] == "Sakit kepala ringan"
    assert updated["entry"]["pain_scale"] == 7
    assert updated["entry"]["timestamp"] == orig_ts
    assert [e["pain_scale"] for e in updated["entries"]] == [3, 5, 7]

    # Persisted on disk for subsequent get_recent_health_logs
    reloaded = json.loads(tools.get_recent_health_logs(limit=5))
    assert reloaded["entries"][-1]["pain_scale"] == 7
    assert reloaded["entries"][-1]["note"] == "Sakit kepala ringan"

    # 1-based entry_index updates the requested entry and clamps pain_scale
    updated_first = json.loads(
        tools.update_health_note(note="Pusing berat", pain_scale=15, entry_index=1)
    )
    assert updated_first["status"] == "updated"
    assert updated_first["entry"]["note"] == "Pusing berat"
    assert updated_first["entry"]["pain_scale"] == 10

    # Invalid arguments fail cleanly without corrupting the file
    assert json.loads(tools.update_health_note())["status"] == "error"
    assert json.loads(tools.update_health_note(pain_scale=4, entry_index=99))["status"] == "error"
    assert "update_health_note" in tools.TOOL_REGISTRY

    schema = convert_function_to_tool(tools.update_health_note).function.parameters
    for pname, pinfo in schema.properties.items():
        assert "," not in str(pinfo.type), f"Invalid multi-type schema for {pname}: {pinfo.type}"