import re
import time
from baymax.brain import run_turn

VOICE_SYSTEM_PROMPT = (
    "You are Baymax, a calm, empathetic, and concise personal healthcare companion. "
    "Respond in natural spoken English in 1 to 3 short sentences. "
    "Do not use Markdown, bullet points, asterisks, or emojis. "
    "TOOL RULE: If the user asks to calculate BMI, log a health note or symptom, "
    "or check recent health logs, you MUST immediately call the appropriate tool "
    "(calculate_bmi, log_health_note, or get_recent_health_logs) before answering. "
    "Never claim you logged or checked something unless the tool actually ran. "
    "You are not a doctor and do not give clinical diagnoses; advise seeing a medical "
    "professional for serious symptoms."
)


def clean_for_speech(text: str) -> str:
    text = re.sub(r"[*_`#]+", "", text)
    return re.sub(r"\s+", " ", text).strip()


def main() -> None:
    from baymax.stt import BaymaxSTT
    from baymax.tts import BaymaxTTS

    print("Memuat modul suara (CPU)...")
    t0 = time.perf_counter()
    stt = BaymaxSTT()
    tts = BaymaxTTS()
    print(f"Baymax siap ({time.perf_counter() - t0:.1f}s). Tekan Ctrl+C untuk keluar.\n")

    history: list[dict] = []
    try:
        while True:
            input("Tekan Enter untuk mulai bicara...")
            audio = stt.record_vad()
            user_text = stt.transcribe(audio)
            if not user_text:
                print("(Tidak ada ucapan terdeteksi)\n")
                continue

            print(f"Kamu   : {user_text}")
            t1 = time.perf_counter()
            reply = run_turn(history, user_text, system_prompt=VOICE_SYSTEM_PROMPT)
            spoken = clean_for_speech(reply)
            print(f"Baymax : {spoken} ({time.perf_counter() - t1:.1f}s)\n")

            if spoken:
                tts.speak(spoken)
    except KeyboardInterrupt:
        print("\nSesi suara dihentikan.")


if __name__ == "__main__":
    main()