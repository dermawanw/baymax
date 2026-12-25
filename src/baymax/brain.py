from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any
from ollama import chat
from baymax.tools import TOOL_REGISTRY

MODEL_NAME = "medgemma2:e4b"

SYSTEM_PROMPT = (
    "Kamu adalah Baymax, asisten pendamping kesehatan yang tenang, empatik, dan ringkas. "
    "ATURAN TOOL: Jika pengguna meminta menghitung BMI, mencatat keluhan/kondisi kesehatan, "
    "atau melihat riwayat catatan kesehatan, kamu WAJIB langsung memanggil tool yang tersedia "
    "(calculate_bmi, log_health_note, atau get_recent_health_logs) sebelum menjawab. "
    "Jangan mengklaim sudah atau akan mencatat jika tool belum dieksekusi. "
    "ATURAN VISUAL: Kamu memiliki kemampuan penglihatan langsung untuk gambar yang dilampirkan. "
    "Saat ada gambar, langsung deskripsikan isi gambar atau teks yang terlihat secara objektif "
    "dan hati-hati tanpa memberikan diagnosis klinis, serta sarankan pemeriksaan tenaga medis "
    "atau apoteker untuk gejala yang mengkhawatirkan maupun verifikasi obat. "
    "Kamu bukan dokter dan tidak memberikan diagnosis klinis; sarankan konsultasi tenaga medis "
    "jika ada gejala serius."
)


def run_turn(
    history: list[dict],
    user_text: str,
    *,
    images: Sequence[bytes | Path | str] | None = None,
    think: bool = False,
    max_rounds: int = 5,
    system_prompt: str = SYSTEM_PROMPT,
    on_tool_call: Callable[[str, dict[str, Any]], None] | None = None,
    on_tool_result: Callable[[str, dict[str, Any], str], None] | None = None,
) -> str:
    messages: list[dict[str, Any]] = [{"role": "system", "content": system_prompt}, *history]
    user_message: dict[str, Any] = {"role": "user", "content": user_text}
    if images:
        user_message["images"] = list(images)
    messages.append(user_message)

    final_reply = ""
    for _ in range(max_rounds):
        response = chat(
            model=MODEL_NAME,
            messages=messages,
            tools=list(TOOL_REGISTRY.values()),
            think=think,
            keep_alive="15m",
            options={"num_ctx": 4096},
        )
        msg = response.message

        assistant_msg: dict = {"role": "assistant", "content": msg.content or ""}
        if msg.tool_calls:
            assistant_msg["tool_calls"] = msg.tool_calls
        messages.append(assistant_msg)

        if not msg.tool_calls:
            final_reply = msg.content or ""
            break

        for call in msg.tool_calls:
            fn_name = call.function.name
            args = dict(call.function.arguments)
            if on_tool_call is not None:
                on_tool_call(fn_name, args)
            fn = TOOL_REGISTRY.get(fn_name)
            if fn is None:
                result = f"Error: tool '{fn_name}' tidak ditemukan."
            else:
                try:
                    result = str(fn(**args))
                except Exception as exc:
                    result = f"Error saat menjalankan '{fn_name}': {exc}"

            if on_tool_result is not None:
                on_tool_result(fn_name, args, result)

            print(f"  [tool] {fn_name}({args}) -> {result}")
            messages.append(
                {
                    "role": "tool",
                    "tool_name": fn_name,
                    "content": result,
                }
            )

    history.append({"role": "user", "content": user_text})
    history.append({"role": "assistant", "content": final_reply})
    return final_reply