import argparse
from collections.abc import Callable
import re
import time
from baymax.brain import run_turn
from baymax.vision import VisionError, capture_webcam_bytes
from baymax.wake import DEFAULT_THRESHOLD, get_default_wake_model

VOICE_SYSTEM_PROMPT = (
    "You are Baymax, a calm, empathetic, and concise personal healthcare companion. "
    "Respond in natural spoken English in 1 to 3 short sentences. "
    "You are communicating by voice: you hear the user through a microphone "
    "(transcribed speech) and reply aloud through a speaker, so do not claim "
    "you can only read typed text or cannot hear them. "
    "VISION RULE: When an image snapshot is attached to a message, you can see it; "
    "do not claim you cannot see attached images. Describe what you observe cautiously "
    "without making a clinical diagnosis, and advise seeing a medical professional "
    "for concerning symptoms or medication checks. "
    "Do not use Markdown, bullet points, asterisks, or emojis. "
    "TOOL RULE: If the user asks to calculate BMI, log a health note or symptom, "
    "or check recent health logs, you MUST immediately call the appropriate tool "
    "(calculate_bmi, log_health_note, or get_recent_health_logs) before answering. "
    "Never claim you logged or checked something unless the tool actually ran. "
    "You are not a doctor and do not give clinical diagnoses; advise seeing a medical "
    "professional for serious symptoms."
)


EXIT_PHRASES = (
    "i am satisfied with my care",
    "im satisfied with my care",
    "stop your system",
    "stop listening",
    "shut down",
    "shutdown",
    "power off",
    "exit baymax",
    "quit baymax",
    "goodbye baymax",
    "bye baymax",
)
EXACT_EXIT_COMMANDS = frozenset({"exit", "quit", "stop", "goodbye", "bye"})
EXIT_REPLY = "Shutting down now. Take care."

VISION_PHRASES = (
    "look at this",
    "look at my",
    "take a look",
    "have a look",
    "what do you see",
    "can you see this",
    "check this out",
    "scan this",
    "use your camera",
    "take a photo",
    "take a picture",
)
VISION_DISABLED_REPLY = (
    "Vision is disabled right now. Restart voice mode without the no vision option to use the camera."
)
VISION_ERROR_REPLY = (
    "I could not access the camera right now. Please check your webcam and try again."
)
_VISION_NEGATION_RE = re.compile(
    r"(?:^|\s)(?:dont|do not|never|not|stop|cant|cannot)(?:\s+\w+){0,2}\s*$"
)
_NON_VISUAL_LOOK_RE = re.compile(
    r"\b(?:look at|take a look at|have a look at)\s+"
    r"(?:my\s+|the\s+|our\s+|your\s+)?(?:recent\s+|latest\s+|previous\s+|health\s+)*"
    r"(?:logs?|notes?|history|records?|bmi|screen|phone|laptop|computer|monitor|calendar|schedule|sleep|diet)\b"
)


def _normalize_command(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9\s]", "", text.lower())).strip()


def is_exit_command(text: str) -> bool:
    normalized = _normalize_command(text)
    if not normalized:
        return False
    if normalized in EXACT_EXIT_COMMANDS:
        return True
    return any(re.search(rf"\b{re.escape(phrase)}\b", normalized) for phrase in EXIT_PHRASES)


def is_vision_command(text: str) -> bool:
    normalized = _normalize_command(text)
    if not normalized or _NON_VISUAL_LOOK_RE.search(normalized):
        return False
    for phrase in VISION_PHRASES:
        for match in re.finditer(rf"\b{re.escape(phrase)}\b", normalized):
            if not _VISION_NEGATION_RE.search(normalized[: match.start()]):
                return True
    return False


def resolve_vision_images(
    user_text: str,
    *,
    vision_enabled: bool,
    camera_index: int = 0,
    capture_fn: Callable[[int], bytes] = capture_webcam_bytes,
) -> tuple[list[bytes] | None, str | None]:
    if not is_vision_command(user_text):
        return None, None
    if not vision_enabled:
        return None, VISION_DISABLED_REPLY
    try:
        return [capture_fn(camera_index)], None
    except VisionError as exc:
        print(f"[Vision Error] {exc}")
        return None, VISION_ERROR_REPLY


def clean_for_speech(text: str) -> str:
    text = re.sub(r"[*_`#]+", "", text)
    return re.sub(r"\s+", " ", text).strip()


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Baymax voice assistant loop")
    parser.add_argument(
        "--wake",
        default=None,
        help=(
            "Nama model openWakeWord bawaan atau path file .onnx kustom "
            "(default: data/hey_bay_max.onnx jika ada, selain itu hey_jarvis)"
        ),
    )
    parser.add_argument(
        "--threshold",
        type=float,
        default=DEFAULT_THRESHOLD,
        help=f"Ambang skor wake word 0-1 (default: {DEFAULT_THRESHOLD})",
    )
    parser.add_argument(
        "--manual",
        action="store_true",
        help="Gunakan Enter untuk mulai bicara (tanpa wake word), tetap dengan Silero VAD auto-stop",
    )
    parser.add_argument(
        "--camera",
        type=int,
        default=0,
        help="Indeks kamera webcam untuk snapshot vision on-demand (default: 0)",
    )
    parser.add_argument(
        "--no-vision",
        action="store_true",
        help="Nonaktifkan pengambilan snapshot kamera on-demand pada mode suara",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> None:
    from baymax.stt import BaymaxSTT
    from baymax.tts import BaymaxTTS
    from baymax.wake import BaymaxWakeWord

    args = parse_args(argv)
    wake_model = args.wake if args.wake is not None else get_default_wake_model()

    print("Memuat modul suara (CPU)...")
    t0 = time.perf_counter()
    stt = BaymaxSTT()
    tts = BaymaxTTS()
    wake = (
        None
        if args.manual
        else BaymaxWakeWord(model=wake_model, threshold=args.threshold)
    )
    mode_info = "manual (Enter + VAD)" if wake is None else f"wake word '{wake.label}'"
    print(f"Baymax siap ({time.perf_counter() - t0:.1f}s) — mode: {mode_info}. Tekan Ctrl+C untuk keluar.\n")

    history: list[dict] = []
    first_turn = True
    try:
        while True:
            if wake is None:
                input("Tekan Enter untuk mulai bicara...")
            else:
                print(f"Menunggu panggilan '{wake.label}'...")
                label, score = wake.wait_for_wake(cooldown_s=0.0 if first_turn else 1.0)
                print(f"[Wake] '{label}' terdeteksi ({score:.2f})")

            first_turn = False
            audio = stt.record_vad()
            user_text = stt.transcribe(audio)
            if not user_text:
                print("(Tidak ada ucapan terdeteksi)\n")
                continue

            print(f"Kamu   : {user_text}")
            if is_exit_command(user_text):
                print(f"Baymax : {EXIT_REPLY}\n")
                tts.speak(EXIT_REPLY)
                break

            images, vision_notice = resolve_vision_images(
                user_text,
                vision_enabled=not args.no_vision,
                camera_index=args.camera,
            )
            if vision_notice is not None:
                print(f"Baymax : {vision_notice}\n")
                tts.speak(vision_notice)
                continue
            if images is not None:
                print(f"[Vision] Snapshot kamera {args.camera} diambil ({len(images[0])} bytes).")

            t1 = time.perf_counter()
            try:
                reply = run_turn(
                    history,
                    user_text,
                    images=images,
                    system_prompt=VOICE_SYSTEM_PROMPT,
                )
            except ConnectionError:
                print("[Error] Gagal terhubung ke Ollama. Pastikan Ollama sedang berjalan.\n")
                continue

            spoken = clean_for_speech(reply)
            print(f"Baymax : {spoken} ({time.perf_counter() - t1:.1f}s)\n")

            if spoken:
                tts.speak(spoken)
    except KeyboardInterrupt:
        print("\nSesi suara dihentikan.")


if __name__ == "__main__":
    main()
