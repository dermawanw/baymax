from ollama import chat
from baymax.tools import TOOL_REGISTRY

MODEL_NAME = "medgemma2:e4b"

SYSTEM_PROMPT = (
    "Kamu adalah Baymax, asisten pendamping kesehatan yang tenang, empatik, dan ringkas. "
    "ATURAN TOOL: Jika pengguna meminta menghitung BMI, mencatat keluhan/kondisi kesehatan, "
    "atau melihat riwayat catatan kesehatan, kamu WAJIB langsung memanggil tool yang tersedia "
    "(calculate_bmi, log_health_note, atau get_recent_health_logs) sebelum menjawab. "
    "Jangan mengklaim sudah atau akan mencatat jika tool belum dieksekusi. "
    "Kamu bukan dokter dan tidak memberikan diagnosis klinis; sarankan konsultasi tenaga medis "
    "jika ada gejala serius."
)


def run_turn(
    history: list[dict],
    user_text: str,
    *,
    think: bool = False,
    max_rounds: int = 5,
    system_prompt: str = SYSTEM_PROMPT,
) -> str:
    messages = [{"role": "system", "content": system_prompt}, *history]
    messages.append({"role": "user", "content": user_text})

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
            fn = TOOL_REGISTRY.get(fn_name)
            if fn is None:
                result = f"Error: tool '{fn_name}' tidak ditemukan."
            else:
                try:
                    result = str(fn(**args))
                except Exception as exc:
                    result = f"Error saat menjalankan '{fn_name}': {exc}"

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