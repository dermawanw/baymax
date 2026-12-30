import json
import sqlite3
from baymax import tools


def test_calculate_bmi_valid_and_persists_to_sqlite(tmp_path, monkeypatch):
    db_path = tmp_path / "health_log.db"
    monkeypatch.setattr(tools, "DB_FILE", db_path)
    monkeypatch.setattr(tools, "LOG_FILE", tmp_path / "missing.jsonl")

    result = json.loads(tools.calculate_bmi(65, 172))
    assert result["bmi"] == 21.97
    assert result["unit"] == "kg/m^2"
    assert db_path.exists()

    history = json.loads(tools.get_bmi_history(limit=5))
    assert history["count"] == 1
    assert history["entries"][0]["bmi"] == 21.97
    assert history["entries"][0]["weight_kg"] == 65.0
    assert history["entries"][0]["height_cm"] == 172.0


def test_calculate_bmi_invalid(tmp_path, monkeypatch):
    monkeypatch.setattr(tools, "DB_FILE", tmp_path / "health_log.db")
    assert tools.calculate_bmi(0, 172).startswith("Error:")


def test_log_health_note_clamps_pain_and_writes_sqlite(tmp_path, monkeypatch):
    db_path = tmp_path / "health_log.db"
    monkeypatch.setattr(tools, "DB_FILE", db_path)
    monkeypatch.setattr(tools, "LOG_FILE", tmp_path / "health_log.jsonl")

    result = json.loads(tools.log_health_note("pusing ringan", pain_scale=15))
    assert result["status"] == "saved"
    assert result["entry"]["pain_scale"] == 10

    with sqlite3.connect(db_path) as conn:
        rows = conn.execute("SELECT note, pain_scale FROM health_logs").fetchall()
    assert rows == [("pusing ringan", 10)]


def test_sqlite_non_destructive_import_from_legacy_jsonl(tmp_path, monkeypatch):
    legacy_jsonl = tmp_path / "health_log.jsonl"
    legacy_entries = [
        {"timestamp": "2026-12-16T16:02:23+00:00", "note": "Kepala agak pusing", "pain_scale": 3},
        {"timestamp": "2026-12-26T06:42:38+00:00", "note": "Nyeri bahu", "pain_scale": 5},
    ]
    legacy_jsonl.write_text(
        "\n".join(json.dumps(item) for item in legacy_entries) + "\n",
        encoding="utf-8",
    )
    db_path = tmp_path / "health_log.db"
    monkeypatch.setattr(tools, "LOG_FILE", legacy_jsonl)
    monkeypatch.setattr(tools, "DB_FILE", db_path)

    loaded = json.loads(tools.get_recent_health_logs(limit=10))
    assert loaded["count"] == 2
    assert [e["note"] for e in loaded["entries"]] == ["Kepala agak pusing", "Nyeri bahu"]
    # Legacy JSONL file MUST NOT be deleted or modified
    assert legacy_jsonl.exists()
    assert len(legacy_jsonl.read_text(encoding="utf-8").splitlines()) == 2
    assert "get_bmi_history" in tools.TOOL_REGISTRY
    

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


def test_tool_docstrings_are_english_neutral_to_prevent_bilingual_code_switching():
    for name, fn in tools.TOOL_REGISTRY.items():
        doc = (fn.__doc__ or "").strip()
        assert doc, f"Missing docstring on {name}"
        first_line = doc.splitlines()[0].lower()
        assert not any(
            id_word in first_line for id_word in ("hitung ", "catat ", "perbarui ", "ambil ")
        ), f"Indonesian-only tool docstring on {name} causes EN->ID code-switching: {first_line!r}"


def test_delete_health_note_and_custom_note_date_support(tmp_path, monkeypatch):
    from ollama._utils import convert_function_to_tool

    db_path = tmp_path / "health_log.db"
    monkeypatch.setattr(tools, "DB_FILE", db_path)
    monkeypatch.setattr(tools, "LOG_FILE", tmp_path / "missing.jsonl")

    # Deleting from empty DB returns clean error
    empty_del = json.loads(tools.delete_health_note())
    assert empty_del["status"] == "error"

    # Log with custom date ("3 Januari" / ISO "2027-01-03")
    saved1 = json.loads(tools.log_health_note("Kontrol rutin dokter", pain_scale=0, note_date="3 Januari 2027"))
    assert saved1["status"] == "saved"
    assert saved1["entry"]["timestamp"].startswith("2027-01-03")

    saved2 = json.loads(tools.log_health_note("Sering makan manis", pain_scale=0))
    assert saved2["status"] == "saved"

    # Update date on an existing entry
    updated = json.loads(tools.update_health_note(note_date="2027-01-05", entry_index=-1))
    assert updated["status"] == "updated"
    assert updated["entry"]["timestamp"].startswith("2027-01-05")
    assert updated["entry"]["note"] == "Sering makan manis"

    # Delete latest entry (-1)
    deleted = json.loads(tools.delete_health_note(entry_index=-1))
    assert deleted["status"] == "deleted"
    assert deleted["deleted_entry"]["note"] == "Sering makan manis"
    assert len(deleted["entries"]) == 1
    assert deleted["entries"][0]["note"] == "Kontrol rutin dokter"

    # Persisted deletion check + schema validity
    remaining = json.loads(tools.get_recent_health_logs(limit=10))
    assert remaining["count"] == 1
    assert "delete_health_note" in tools.TOOL_REGISTRY

    for fn in (tools.log_health_note, tools.update_health_note, tools.delete_health_note):
        schema = convert_function_to_tool(fn).function.parameters
        for pname, pinfo in schema.properties.items():
            assert "," not in str(pinfo.type), f"Invalid multi-type schema for {fn.__name__}.{pname}: {pinfo.type}"
