from collections.abc import Callable, Sequence
from dataclasses import dataclass
import functools
from pathlib import Path
import re
from typing import Any
from ollama import chat
from baymax.tools import TOOL_REGISTRY

MODEL_NAME = "medgemma2:e4b"

VALID_GESTURES: frozenset[str] = frozenset(
    {"wave", "explain", "comfort", "nod", "curious", "calm"}
)

_GESTURE_TAG_RE = re.compile(r"\[\s*gesture\s*:\s*([a-zA-Z0-9_-]+)\s*\]", re.IGNORECASE)


@dataclass(frozen=True)
class ToolResultWithImages:
    """Return value for tools that supply ephemeral per-turn image bytes alongside tool text."""

    text: str
    images: tuple[bytes, ...] = ()


SYSTEM_PROMPT = (
    "Kamu adalah Baymax, pendamping kesehatan yang hangat, jujur, tenang, dan empatik. "
    "ATURAN BAHASA & PERCAKAPAN BEBAS: Kamu boleh menjawab pertanyaan bebas apa pun "
    "(penyebab gejala, cara kerja tubuh, tips kesehatan harian, pertanyaan lanjutan konteks "
    "percakapan sebelumnya, maupun obrolan umum) dengan jelas dalam bahasa yang sama dengan "
    "pengguna (Indonesia atau Inggris). "
    "ATURAN KEJUJURAN & ANTI-HALUSINASI: Jangan pernah mengarang fakta, angka medis, nama obat, "
    "dosis, hasil tes, atau mengklaim sudah menjalankan aksi/pemeriksaan yang belum terjadi. "
    "Jika kamu tidak yakin atau tidak mengenal nama obat/istilah tertentu, akui terus terang "
    "bahwa kamu tidak tahu atau tidak yakin daripada menebak. "
    "ATURAN BATAS MEDIS: Kamu bukan dokter, tidak memberikan diagnosis klinis, dan tidak "
    "meresepkan dosis obat. Untuk setiap pertanyaan kesehatan, keluhan, gejala, atau obat, "
    "SELALU sarankan pengguna berkonsultasi dengan dokter, apoteker, atau tenaga medis ahli "
    "(dan segera cari pertolongan darurat bila ada tanda bahaya). "
    "ATURAN TOOL: Jika pengguna meminta menghitung BMI, mencatat keluhan/kondisi kesehatan, "
    "memperbarui atau meralat catatan/skala nyeri sebelumnya, atau membuka/menyegarkan riwayat "
    "catatan kesehatan, kamu WAJIB langsung memanggil tool yang sesuai "
    "(calculate_bmi, log_health_note, update_health_note, atau get_recent_health_logs) sebelum "
    "menjawab. Meskipun riwayat kesehatan pernah ditampilkan sebelumnya di percakapan, setiap kali "
    "pengguna meminta buka ulang, tampilkan, atau refresh riwayat kesehatan, kamu WAJIB memanggil "
    "get_recent_health_logs lagi saat ini karena tool tersebut yang menampilkan panel riwayat di "
    "layar. Jika pengguna meralat skala nyeri atau isi catatan, WAJIB panggil update_health_note "
    "terlebih dahulu. Jika tersedia tool kontekstual (inspect_camera untuk melihat/memeriksa secara "
    "visual lewat kamera, control_baymax untuk minimize/tutup panel/keluar, show_chest_screen "
    "untuk skala nyeri atau ringkasan visual singkat), panggil hanya sesuai konteks permintaan "
    "pengguna. Jangan pernah mengklaim sudah mencatat, memperbarui, atau membuka riwayat "
    "jika tool belum benar-benar dieksekusi pada giliran ini. "
    "ATURAN VISUAL: Kamu memiliki kemampuan penglihatan langsung untuk gambar yang dilampirkan. "
    "Saat ada gambar, langsung deskripsikan isi gambar atau teks yang terlihat secara objektif "
    "dan hati-hati tanpa memberikan diagnosis klinis, serta sarankan pemeriksaan tenaga medis "
    "atau apoteker untuk gejala yang mengkhawatirkan maupun verifikasi obat. "
    "ATURAN GESTUR TUBUH: Awali jawaban akhirmu tepat sekali di paling awal dengan satu tag "
    "yang cocok dengan konteks ucapan: [gesture:wave] (HANYA saat menyapa), "
    "[gesture:explain] (saat menjelaskan penyebab atau informasi), "
    "[gesture:comfort] (saat berempati atau menenangkan), "
    "[gesture:nod] (saat menyetujui atau mengonfirmasi), "
    "[gesture:curious] (saat bertanya atau meminta detail), atau "
    "[gesture:calm] (saat berbicara santai). Jangan mengulang tag di tengah atau akhir jawaban."
)


def extract_gesture_and_clean_reply(raw_text: str) -> tuple[str | None, str]:
    """Extract the first valid [gesture:...] tag and strip all gesture tags cleanly."""
    if not raw_text:
        return None, ""

    chosen: str | None = None
    for match in _GESTURE_TAG_RE.finditer(raw_text):
        candidate = match.group(1).strip().lower()
        if chosen is None and candidate in VALID_GESTURES:
            chosen = candidate

    cleaned = _GESTURE_TAG_RE.sub("", raw_text)
    # Collapse excess spaces on each line without erasing paragraph line breaks.
    lines = [re.sub(r"[ \t]{2,}", " ", line).strip() for line in cleaned.splitlines()]
    cleaned = re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()
    return chosen, cleaned


def run_turn(
    history: list[dict],
    user_text: str,
    *,
    images: Sequence[bytes | Path | str] | None = None,
    think: bool = False,
    max_rounds: int = 5,
    system_prompt: str = SYSTEM_PROMPT,
    extra_tools: dict[str, Callable[..., Any]] | None = None,
    on_tool_call: Callable[[str, dict[str, Any]], None] | None = None,
    on_tool_result: Callable[[str, dict[str, Any], str], None] | None = None,
    on_gesture: Callable[[str | None], None] | None = None,
) -> str:
    messages: list[dict[str, Any]] = [{"role": "system", "content": system_prompt}, *history]
    user_message: dict[str, Any] = {"role": "user", "content": user_text}
    if images:
        user_message["images"] = list(images)
    messages.append(user_message)

    active_tools: dict[str, Callable[..., Any]] = dict(TOOL_REGISTRY)
    if extra_tools:
        for tool_name, tool_fn in extra_tools.items():
            if getattr(tool_fn, "__name__", None) != tool_name:
                @functools.wraps(tool_fn)
                def _aliased(*args, _fn=tool_fn, **kwargs):
                    return _fn(*args, **kwargs)

                _aliased.__name__ = tool_name
                active_tools[tool_name] = _aliased
            else:
                active_tools[tool_name] = tool_fn

    final_reply = ""
    for _ in range(max_rounds):
        response = chat(
            model=MODEL_NAME,
            messages=messages,
            tools=list(active_tools.values()),
            think=think,
            keep_alive="15m",
            options={"num_ctx": 4096},
        )
        msg = response.message

        assistant_msg: dict[str, Any] = {"role": "assistant", "content": msg.content or ""}
        if msg.tool_calls:
            assistant_msg["tool_calls"] = msg.tool_calls
        messages.append(assistant_msg)

        if not msg.tool_calls:
            final_reply = msg.content or ""
            break

        pending_images: list[bytes] = []
        for call in msg.tool_calls:
            fn_name = call.function.name
            args = dict(call.function.arguments)
            if on_tool_call is not None:
                on_tool_call(fn_name, args)
            fn = active_tools.get(fn_name)
            if fn is None:
                result_text = f"Error: tool '{fn_name}' tidak ditemukan."
            else:
                try:
                    raw_out = fn(**args)
                    if isinstance(raw_out, ToolResultWithImages):
                        result_text = raw_out.text
                        pending_images.extend(raw_out.images)
                    else:
                        result_text = str(raw_out)
                except Exception as exc:
                    result_text = f"Error saat menjalankan '{fn_name}': {exc}"

            if on_tool_result is not None:
                on_tool_result(fn_name, args, result_text)

            print(f"  [tool] {fn_name}({args}) -> {result_text}")
            messages.append(
                {
                    "role": "tool",
                    "tool_name": fn_name,
                    "content": result_text,
                }
            )

        if pending_images:
            messages.append(
                {
                    "role": "user",
                    "content": (
                        "[Live camera snapshot attached. Describe what you observe objectively "
                        "and cautiously without clinical diagnosis, and advise consulting a medical professional.]"
                    ),
                    "images": pending_images,
                }
            )

    gesture, clean_reply = extract_gesture_and_clean_reply(final_reply)
    if on_gesture is not None:
        on_gesture(gesture)

    history.append({"role": "user", "content": user_text})
    history.append({"role": "assistant", "content": clean_reply})
    return clean_reply
