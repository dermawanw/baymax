from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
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


def _connect_db() -> sqlite3.Connection:
    db_path = _resolve_db_path()
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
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
    return conn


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
    """Hitung Body Mass Index (BMI) secara deterministik dan simpan ke SQLite lokal.

    Args:
        weight_kg: Berat badan dalam kilogram.
        height_cm: Tinggi badan dalam sentimeter.
    """
    if weight_kg <= 0 or height_cm <= 0:
        return "Error: berat dan tinggi badan harus lebih dari 0."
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
    """Ambil riwayat perhitungan BMI terbaru dari database SQLite lokal.

    Args:
        limit: Jumlah maksimal catatan BMI terbaru yang diambil (1 sampai 20).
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
        return json.dumps({"count": 0, "entries": [], "message": "Belum ada riwayat BMI."}, ensure_ascii=False)
    return json.dumps({"count": len(entries), "entries": entries}, ensure_ascii=False)


def log_health_note(note: str, pain_scale: int = 0) -> str:
    """Catat keluhan atau kondisi kesehatan harian pengguna ke SQLite lokal.

    Args:
        note: Deskripsi singkat gejala atau catatan kesehatan.
        pain_scale: Skala nyeri dari 0 (tidak nyeri) sampai 10 (sangat nyeri).
    """
    pain_scale = max(0, min(10, int(pain_scale)))
    entry = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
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
) -> str:
    """Perbarui catatan kesehatan yang sudah tersimpan (default entri terbaru).

    Args:
        pain_scale: Skala nyeri baru dari 0 sampai 10 (kosongkan jika tidak diubah).
        note: Deskripsi keluhan baru (kosongkan jika tidak diubah).
        entry_index: Indeks entri (-1 untuk terbaru, -2 sebelum terbaru, atau 1..N dari yang terlama).
    """
    cleaned_note = note.strip() if isinstance(note, str) else ""
    if pain_scale is None and not cleaned_note:
        return json.dumps(
            {"status": "error", "message": "Berikan minimal skala nyeri atau catatan baru."},
            ensure_ascii=False,
        )

    with _connect_db() as conn:
        rows = _fetch_health_rows(conn)
        if not rows:
            return json.dumps(
                {"status": "error", "message": "Belum ada catatan kesehatan untuk diperbarui."},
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

        conn.execute(
            "UPDATE health_logs SET note = ?, pain_scale = ? WHERE id = ?",
            (target["note"], target["pain_scale"], target["id"]),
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


def get_recent_health_logs(limit: int = 5) -> str:
    """Ambil sejumlah catatan kesehatan terbaru dari database SQLite lokal.

    Args:
        limit: Jumlah maksimal catatan terbaru yang diambil (1 sampai 20).
    """
    limit = max(1, min(20, int(limit)))
    with _connect_db() as conn:
        rows = _fetch_health_rows(conn)
    if not rows:
        return json.dumps({"entries": [], "message": "Belum ada catatan kesehatan."})

    recent = [_public_entry(r) for r in rows[-limit:]]
    return json.dumps({"count": len(recent), "entries": recent}, ensure_ascii=False)


TOOL_REGISTRY = {
    "calculate_bmi": calculate_bmi,
    "get_bmi_history": get_bmi_history,
    "log_health_note": log_health_note,
    "update_health_note": update_health_note,
    "get_recent_health_logs": get_recent_health_logs,
}
