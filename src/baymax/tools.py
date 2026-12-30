from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import sqlite3

DEFAULT_LOG_FILE = Path("data/health_log.jsonl")
DEFAULT_DB_FILE = Path("data/health_log.db")

LOG_FILE = DEFAULT_LOG_FILE
DB_FILE = DEFAULT_DB_FILE


def _resolve_db_path() -> Path:
    """Resolve active SQLite database path while preserving test monkeypatches on LOG_FILE."""
    db_path = Path(DB_FILE)
    log_path = Path(LOG_FILE)
    if db_path != DEFAULT_DB_FILE:
        return db_path
    if log_path != DEFAULT_LOG_FILE:
        return log_path.with_suffix(".db")
    return DEFAULT_DB_FILE


@contextmanager
def _connect_db():
    db_path = _resolve_db_path()
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    try:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS health_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp TEXT NOT NULL,
                note TEXT NOT NULL,
                pain_scale INTEGER NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS bmi_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp TEXT NOT NULL,
                weight_kg REAL NOT NULL,
                height_cm REAL NOT NULL,
                bmi REAL NOT NULL,
                unit TEXT NOT NULL,
                category TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS meta (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            )
            """
        )
        _maybe_import_legacy_jsonl(conn)
        conn.commit()
        yield conn
    finally:
        conn.close()


def _maybe_import_legacy_jsonl(conn: sqlite3.Connection) -> None:
    """Non-destructively import legacy JSONL logs once if SQLite health_logs is empty."""
    migrated = conn.execute(
        "SELECT value FROM meta WHERE key = 'migrated_from_jsonl'"
    ).fetchone()
    if migrated is not None:
        return

    count_row = conn.execute("SELECT COUNT(*) AS cnt FROM health_logs").fetchone()
    if count_row is not None and int(count_row["cnt"]) > 0:
        conn.execute(
            "INSERT OR REPLACE INTO meta (key, value) VALUES ('migrated_from_jsonl', 'skipped_non_empty')"
        )
        return

    legacy_path = Path(LOG_FILE)
    if not legacy_path.exists():
        return

    imported = 0
    for raw_line in legacy_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line:
            continue
        try:
            item = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(item, dict):
            continue
        ts = str(item.get("timestamp") or datetime.now(timezone.utc).isoformat())
        note = str(item.get("note") or "").strip()
        try:
            pain = max(0, min(10, int(item.get("pain_scale", 0))))
        except (TypeError, ValueError):
            pain = 0
        conn.execute(
            "INSERT INTO health_logs (timestamp, note, pain_scale) VALUES (?, ?, ?)",
            (ts, note, pain),
        )
        imported += 1

    conn.execute(
        "INSERT OR REPLACE INTO meta (key, value) VALUES ('migrated_from_jsonl', ?)",
        (f"{legacy_path}:{imported}",),
    )


def _bmi_category(bmi: float) -> str:
    if bmi < 18.5:
        return "underweight"
    if bmi < 25.0:
        return "normal"
    if bmi < 30.0:
        return "overweight"
    return "obese"


def _fetch_health_rows(conn: sqlite3.Connection) -> list[dict]:
    rows = conn.execute(
        "SELECT id, timestamp, note, pain_scale FROM health_logs ORDER BY id ASC"
    ).fetchall()
    return [
        {
            "id": int(r["id"]),
            "timestamp": str(r["timestamp"]),
            "note": str(r["note"]),
            "pain_scale": int(r["pain_scale"]),
        }
        for r in rows
    ]


def _public_entry(row: dict) -> dict:
    return {
        "timestamp": row["timestamp"],
        "note": row["note"],
        "pain_scale": row["pain_scale"],
    }


def calculate_bmi(weight_kg: float, height_cm: float) -> str:
    """Calculate Body Mass Index (BMI) deterministically and save it to local SQLite.

    Args:
        weight_kg: Body weight in kilograms.
        height_cm: Height in centimeters.
    """
    if weight_kg <= 0 or height_cm <= 0:
        return "Error: weight_kg and height_cm must be greater than 0."
    height_m = height_cm / 100.0
    bmi = round(weight_kg / (height_m**2), 2)
    category = _bmi_category(bmi)
    timestamp = datetime.now(timezone.utc).isoformat()
    with _connect_db() as conn:
        conn.execute(
            """
            INSERT INTO bmi_logs (timestamp, weight_kg, height_cm, bmi, unit, category)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (timestamp, float(weight_kg), float(height_cm), bmi, "kg/m^2", category),
        )
        conn.commit()
    return json.dumps(
        {
            "bmi": bmi,
            "unit": "kg/m^2",
            "category": category,
            "timestamp": timestamp,
        },
        ensure_ascii=False,
    )


def get_bmi_history(limit: int = 5) -> str:
    """Retrieve recent BMI calculation history from local SQLite.

    Args:
        limit: Maximum number of recent BMI entries to return (1 to 20).
    """
    limit = max(1, min(20, int(limit)))
    with _connect_db() as conn:
        rows = conn.execute(
            """
            SELECT timestamp, weight_kg, height_cm, bmi, unit, category
            FROM bmi_logs
            ORDER BY id DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
    entries = [
        {
            "timestamp": str(r["timestamp"]),
            "weight_kg": float(r["weight_kg"]),
            "height_cm": float(r["height_cm"]),
            "bmi": float(r["bmi"]),
            "unit": str(r["unit"]),
            "category": str(r["category"]),
        }
        for r in reversed(rows)
    ]
    if not entries:
        return json.dumps({"count": 0, "entries": [], "message": "No BMI history recorded yet."}, ensure_ascii=False)
    return json.dumps({"count": len(entries), "entries": entries}, ensure_ascii=False)


_MONTH_MAP: dict[str, int] = {
    "jan": 1,
    "januari": 1,
    "january": 1,
    "feb": 2,
    "februari": 2,
    "february": 2,
    "mar": 3,
    "maret": 3,
    "march": 3,
    "apr": 4,
    "april": 4,
    "mei": 5,
    "may": 5,
    "jun": 6,
    "juni": 6,
    "june": 6,
    "jul": 7,
    "juli": 7,
    "july": 7,
    "agu": 8,
    "ags": 8,
    "agustus": 8,
    "aug": 8,
    "august": 8,
    "sep": 9,
    "sept": 9,
    "september": 9,
    "okt": 10,
    "oktober": 10,
    "oct": 10,
    "october": 10,
    "nov": 11,
    "november": 11,
    "des": 12,
    "desember": 12,
    "dec": 12,
    "december": 12,
}


def _normalize_note_date(note_date: str | None) -> str | None:
    """Parse an optional ISO or natural Indonesian/English date string into UTC ISO timestamp."""
    raw = (note_date or "").strip()
    if not raw:
        return None

    iso_match = re.match(r"^(\d{4})-(\d{1,2})-(\d{1,2})(?:[T\s].*)?$", raw)
    if iso_match:
        try:
            dt = datetime(
                int(iso_match.group(1)),
                int(iso_match.group(2)),
                int(iso_match.group(3)),
                tzinfo=timezone.utc,
            )
            return dt.isoformat()
        except ValueError:
            return None

    slash_match = re.match(r"^(\d{1,2})/(\d{1,2})/(\d{4})$", raw)
    if slash_match:
        try:
            dt = datetime(
                int(slash_match.group(3)),
                int(slash_match.group(2)),
                int(slash_match.group(1)),
                tzinfo=timezone.utc,
            )
            return dt.isoformat()
        except ValueError:
            return None

    now = datetime.now(timezone.utc)
    # Day Month [Year], e.g. "3 Januari" or "3 Januari 2027"
    dmy = re.match(r"^(\d{1,2})\s+([A-Za-z]+)(?:\s+(\d{4}))?$", raw)
    if dmy:
        month = _MONTH_MAP.get(dmy.group(2).lower())
        if month is not None:
            day = int(dmy.group(1))
            year = int(dmy.group(3)) if dmy.group(3) else now.year
            try:
                dt = datetime(year, month, day, tzinfo=timezone.utc)
                if dmy.group(3) is None and (now - dt).days > 7:
                    dt = datetime(year + 1, month, day, tzinfo=timezone.utc)
                return dt.isoformat()
            except ValueError:
                return None

    # Month Day[, Year], e.g. "January 3" or "January 3, 2027"
    mdy = re.match(r"^([A-Za-z]+)\s+(\d{1,2})(?:,?\s+(\d{4}))?$", raw)
    if mdy:
        month = _MONTH_MAP.get(mdy.group(1).lower())
        if month is not None:
            day = int(mdy.group(2))
            year = int(mdy.group(3)) if mdy.group(3) else now.year
            try:
                dt = datetime(year, month, day, tzinfo=timezone.utc)
                if mdy.group(3) is None and (now - dt).days > 7:
                    dt = datetime(year + 1, month, day, tzinfo=timezone.utc)
                return dt.isoformat()
            except ValueError:
                return None

    return None


def log_health_note(note: str, pain_scale: int = 0, note_date: str | None = None) -> str:
    """Save a daily health symptom, pain rating, schedule, or wellness note to local SQLite.

    Args:
        note: Brief description of the symptom, health note, or scheduled reminder.
        pain_scale: Pain score from 0 (no pain) to 10 (severe pain).
        note_date: Optional custom date or schedule date (e.g. '2027-01-03' or '3 Januari').
    """
    pain_scale = max(0, min(10, int(pain_scale)))
    timestamp = _normalize_note_date(note_date) or datetime.now(timezone.utc).isoformat()
    entry = {
        "timestamp": timestamp,
        "note": note,
        "pain_scale": pain_scale,
    }
    with _connect_db() as conn:
        conn.execute(
            "INSERT INTO health_logs (timestamp, note, pain_scale) VALUES (?, ?, ?)",
            (entry["timestamp"], entry["note"], entry["pain_scale"]),
        )
        conn.commit()
        recent = [_public_entry(r) for r in _fetch_health_rows(conn)[-20:]]
    return json.dumps({"status": "saved", "entry": entry, "entries": recent}, ensure_ascii=False)


def update_health_note(
    pain_scale: int | None = None,
    note: str | None = None,
    entry_index: int = -1,
    note_date: str | None = None,
) -> str:
    """Update an existing saved health note in local SQLite (defaults to the most recent entry).

    Args:
        pain_scale: Updated pain score from 0 to 10 (omit if unchanged).
        note: Updated symptom description (omit if unchanged).
        entry_index: Entry index (-1 for latest, -2 for second latest, or 1..N from oldest).
        note_date: Updated date or schedule date (e.g. '2027-01-03' or '3 Januari'; omit if unchanged).
    """
    cleaned_note = note.strip() if isinstance(note, str) else ""
    parsed_date = _normalize_note_date(note_date)
    if pain_scale is None and not cleaned_note and parsed_date is None:
        return json.dumps(
            {"status": "error", "message": "Provide at least a new pain_scale, note, or note_date."},
            ensure_ascii=False,
        )

    with _connect_db() as conn:
        rows = _fetch_health_rows(conn)
        if not rows:
            return json.dumps(
                {"status": "error", "message": "No health notes exist yet to update."},
                ensure_ascii=False,
            )

        idx = int(entry_index)
        if idx < 0:
            resolved = len(rows) + idx
        elif idx >= 1:
            resolved = idx - 1
        else:
            resolved = -1

        if not (0 <= resolved < len(rows)):
            return json.dumps(
                {
                    "status": "error",
                    "message": f"Indeks catatan {entry_index} tidak ditemukan (total {len(rows)} entri).",
                },
                ensure_ascii=False,
            )

        target = dict(rows[resolved])
        if pain_scale is not None:
            target["pain_scale"] = max(0, min(10, int(pain_scale)))
        if cleaned_note:
            target["note"] = cleaned_note
        if parsed_date is not None:
            target["timestamp"] = parsed_date

        conn.execute(
            "UPDATE health_logs SET timestamp = ?, note = ?, pain_scale = ? WHERE id = ?",
            (target["timestamp"], target["note"], target["pain_scale"], target["id"]),
        )
        conn.commit()
        updated_rows = _fetch_health_rows(conn)

    return json.dumps(
        {
            "status": "updated",
            "entry": _public_entry(target),
            "entries": [_public_entry(r) for r in updated_rows[-20:]],
        },
        ensure_ascii=False,
    )


def delete_health_note(entry_index: int = -1) -> str:
    """Delete an existing saved health note from local SQLite (defaults to the most recent entry).

    Args:
        entry_index: Entry index to delete (-1 for latest, -2 for second latest, or 1..N from oldest).
    """
    with _connect_db() as conn:
        rows = _fetch_health_rows(conn)
        if not rows:
            return json.dumps(
                {"status": "error", "message": "No health notes exist yet to delete."},
                ensure_ascii=False,
            )

        idx = int(entry_index)
        if idx < 0:
            resolved = len(rows) + idx
        elif idx >= 1:
            resolved = idx - 1
        else:
            resolved = -1

        if not (0 <= resolved < len(rows)):
            return json.dumps(
                {
                    "status": "error",
                    "message": f"Indeks catatan {entry_index} tidak ditemukan (total {len(rows)} entri).",
                },
                ensure_ascii=False,
            )

        target = dict(rows[resolved])
        conn.execute("DELETE FROM health_logs WHERE id = ?", (target["id"],))
        conn.commit()
        remaining = _fetch_health_rows(conn)

    return json.dumps(
        {
            "status": "deleted",
            "deleted_entry": _public_entry(target),
            "entries": [_public_entry(r) for r in remaining[-20:]],
        },
        ensure_ascii=False,
    )


def get_recent_health_logs(limit: int = 5) -> str:
    """Retrieve recent saved health notes from local SQLite and open/refresh the health history panel.

    Args:
        limit: Maximum number of recent health log entries to return (1 to 20).
    """
    limit = max(1, min(20, int(limit)))
    with _connect_db() as conn:
        rows = _fetch_health_rows(conn)
    if not rows:
        return json.dumps({"entries": [], "message": "No health logs recorded yet."})

    recent = [_public_entry(r) for r in rows[-limit:]]
    return json.dumps({"count": len(recent), "entries": recent}, ensure_ascii=False)


TOOL_REGISTRY = {
    "calculate_bmi": calculate_bmi,
    "get_bmi_history": get_bmi_history,
    "log_health_note": log_health_note,
    "update_health_note": update_health_note,
    "delete_health_note": delete_health_note,
    "get_recent_health_logs": get_recent_health_logs,
}
