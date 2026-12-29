from datetime import datetime, timezone
import json
from pathlib import Path

LOG_FILE = Path("data/health_log.jsonl")


def calculate_bmi(weight_kg: float, height_cm: float) -> str:
    """Hitung Body Mass Index (BMI) secara deterministik.

    Args:
        weight_kg: Berat badan dalam kilogram.
        height_cm: Tinggi badan dalam sentimeter.
    """
    if weight_kg <= 0 or height_cm <= 0:
        return "Error: berat dan tinggi badan harus lebih dari 0."
    height_m = height_cm / 100.0
    bmi = round(weight_kg / (height_m**2), 2)
    return json.dumps({"bmi": bmi, "unit": "kg/m^2"})


def _read_health_entries() -> list[dict]:
    if not LOG_FILE.exists():
        return []
    lines = [
        line for line in LOG_FILE.read_text(encoding="utf-8").splitlines() if line.strip()
    ]
    return [json.loads(line) for line in lines]


def _write_health_entries(entries: list[dict]) -> None:
    LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = LOG_FILE.with_suffix(".jsonl.tmp")
    content = "".join(json.dumps(item, ensure_ascii=False) + "\n" for item in entries)
    tmp_path.write_text(content, encoding="utf-8")
    tmp_path.replace(LOG_FILE)


def log_health_note(note: str, pain_scale: int = 0) -> str:
    """Catat keluhan atau kondisi kesehatan harian pengguna ke log lokal.

    Args:
        note: Deskripsi singkat gejala atau catatan kesehatan.
        pain_scale: Skala nyeri dari 0 (tidak nyeri) sampai 10 (sangat nyeri).
    """
    pain_scale = max(0, min(10, int(pain_scale)))
    LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
    entry = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "note": note,
        "pain_scale": pain_scale,
    }
    with LOG_FILE.open("a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")
    recent = _read_health_entries()[-20:]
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

    entries = _read_health_entries()
    if not entries:
        return json.dumps(
            {"status": "error", "message": "Belum ada catatan kesehatan untuk diperbarui."},
            ensure_ascii=False,
        )

    idx = int(entry_index)
    if idx < 0:
        resolved = len(entries) + idx
    elif idx >= 1:
        resolved = idx - 1
    else:
        resolved = -1

    if not (0 <= resolved < len(entries)):
        return json.dumps(
            {
                "status": "error",
                "message": f"Indeks catatan {entry_index} tidak ditemukan (total {len(entries)} entri).",
            },
            ensure_ascii=False,
        )

    target = dict(entries[resolved])
    if pain_scale is not None:
        target["pain_scale"] = max(0, min(10, int(pain_scale)))
    if cleaned_note:
        target["note"] = cleaned_note
    entries[resolved] = target
    _write_health_entries(entries)

    return json.dumps(
        {"status": "updated", "entry": target, "entries": entries[-20:]},
        ensure_ascii=False,
    )


def get_recent_health_logs(limit: int = 5) -> str:
    """Ambil sejumlah catatan kesehatan terbaru dari log lokal.

    Args:
        limit: Jumlah maksimal catatan terbaru yang diambil (1 sampai 20).
    """
    limit = max(1, min(20, int(limit)))
    entries = _read_health_entries()
    if not entries:
        return json.dumps({"entries": [], "message": "Belum ada catatan kesehatan."})

    recent = entries[-limit:]
    return json.dumps({"count": len(recent), "entries": recent}, ensure_ascii=False)


TOOL_REGISTRY = {
    "calculate_bmi": calculate_bmi,
    "log_health_note": log_health_note,
    "update_health_note": update_health_note,
    "get_recent_health_logs": get_recent_health_logs,
}