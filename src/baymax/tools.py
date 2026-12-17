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
    return json.dumps({"status": "saved", "entry": entry})

def get_recent_health_logs(limit: int = 5) -> str:
    """Ambil sejumlah catatan kesehatan terbaru dari log lokal.

    Args:
        limit: Jumlah maksimal catatan terbaru yang diambil (1 sampai 20).
    """
    limit = max(1, min(20, int(limit)))
    if not LOG_FILE.exists():
        return json.dumps({"entries": [], "message": "Belum ada catatan kesehatan."})

    lines = [
        line for line in LOG_FILE.read_text(encoding="utf-8").splitlines() if line.strip()
    ]
    recent = [json.loads(line) for line in lines[-limit:]]
    return json.dumps({"count": len(recent), "entries": recent}, ensure_ascii=False)


TOOL_REGISTRY = {
    "calculate_bmi": calculate_bmi,
    "log_health_note": log_health_note,
    "get_recent_health_logs": get_recent_health_logs,
}