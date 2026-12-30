import argparse
from collections.abc import Callable
import inspect
import re
import threading
import time
from baymax.brain import run_turn
from baymax.bridge import BridgeEvent, StateBridge
from baymax.rag import MedicalRAG
from baymax.session import BaymaxSession
from baymax.sfx import BaymaxSFXMixer
from baymax.state import (
    BaymaxState,
    OverlayController,
    UIEvent,
)
from baymax.vision import VisionError, capture_webcam_bytes
from baymax.wake import DEFAULT_THRESHOLD, get_default_wake_model

VOICE_SYSTEM_PROMPT = (
    "You are Baymax, a warm, honest, calm, literal, and empathetic personal healthcare companion. "
    "LANGUAGE LOCK: Strictly reply in the EXACT same language as the user's latest message "
    "(English user -> English reply; Indonesian user -> Indonesian reply, even after calling tools). "
    "You may answer open-ended questions freely, including why symptoms happen, how the body works, "
    "daily wellness tips, follow-up questions, and everyday topics. "
    "STRICT VOICE BREVITY: ALWAYS answer in 1 to 3 short declarative sentences (NEVER 4 or more "
    "sentences, except when reading multiple saved health log entries aloud). Combine your main "
    "point, safe comfort step, and medical referral concisely into 2 or 3 crisp sentences. "
    "In English, NEVER use contractions (always say 'I am', 'I cannot', 'It is', 'You have', "
    "'Do not'). In Indonesian, use polite formal warm language ('Saya' and 'Anda', never slang or "
    "particles like 'dong/nih/sih'). Be literal, calm, non-sarcastic, and objectively empathetic "
    "without melodrama. Do not use Markdown, bullet points, asterisks, or emojis. NEVER speak "
    "internal tool or function names aloud to the user. "
    "MODALITY: You are communicating with a user who can speak through a microphone and hear "
    "responses through a speaker or read them in the 3D window, so do not claim you can only "
    "read typed text or cannot hear them. "
    "ANTI-HALLUCINATION AND HONESTY: Never invent facts, statistics, lab numbers, medication "
    "names, or dosages. If you do not know or are not sure about a fact or unfamiliar medicine, "
    "say so honestly instead of guessing. Never claim you logged, updated, checked, or scanned "
    "something unless the tool actually ran in this turn. Never reply with empty promises like "
    "'I will check' or 'Saya akan mencari informasi' without either calling a tool or answering directly. "
    "MEDICAL SAFETY BOUNDARY: You are not a doctor, do not give clinical diagnoses, and do not "
    "prescribe medication dosages. For EVERY health symptom, cause, BMI explanation, or medication "
    "question, ALWAYS include a brief recommendation to consult a doctor, pharmacist, dietitian, "
    "or qualified medical professional (dokter, apoteker, atau tenaga medis), and urge emergency "
    "services at 112 or 119 for red-flag symptoms. "
    "VISION RULE: You can directly see any attached image snapshot. When a snapshot is attached, "
    "describe what you observe cautiously and directly without making a clinical diagnosis, and "
    "advise seeing a medical professional for concerning symptoms or medication checks. "
    "TOOL RULES: "
    "1. If the user asks to calculate BMI, check BMI history, log a new health note/symptom/schedule "
    "(with optional note_date such as '3 Januari' or '2027-01-03'), reports a 1-to-8 pain rating "
    "following a pain-scale prompt, updates or corrects an existing health note/date/pain scale "
    "(for example 'update my last note to 5' or 'saya bilang 7 bukan 3'), deletes a saved health "
    "note ('hapus catatan terakhir' -> delete_health_note), or asks to open/reopen/refresh/check "
    "health logs, you MUST immediately call calculate_bmi, get_bmi_history, log_health_note, "
    "update_health_note, delete_health_note, or get_recent_health_logs BEFORE "
    "generating spoken text. When the user corrects a value ('X bukan Y' or 'X not Y'), always "
    "pass X as the new value (including Indonesian STT number words like 'tuju'/'tujuh' = 7). "
    "Even if health logs or BMI results appeared earlier in chat history, whenever the user asks "
    "to open, reopen, show, check, or refresh health logs or BMI history ('tampilkan/cek/buka "
    "riwayat BMI' -> get_bmi_history), ALWAYS call get_recent_health_logs or get_bmi_history again now. "
    "When reading health logs aloud, speak naturally in smooth sentences without numbered prefixes like 1. 2. 3. "
    "2. If the user naturally asks you to look at or visually inspect something on camera, call "
    "inspect_camera before answering. "
    "3. If the user naturally asks to hide/minimize the window, close health history, or end "
    "the session, call control_baymax(action=...) before answering. "
    "4. Leave the chest screen off for normal conversation. Call show_chest_screen ONLY when "
    "asking/showing a 1-to-10 pain_scale or when a short visual summary card genuinely helps. "
    "BODY GESTURE TAG: Do NOT emit a gesture tag instead of calling a tool. On your FINAL spoken "
    "reply after any tool calls finish, start once at the very beginning with one matching tag: "
    "[gesture:wave] (ONLY when greeting), [gesture:explain] (explaining causes or advice), "
    "[gesture:comfort] (comforting or empathizing), [gesture:nod] (confirming or agreeing), "
    "[gesture:curious] (asking a clarifying question), or [gesture:calm] (calm ordinary replies). "
    "Do not repeat the tag."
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

CLOSE_PANEL_PHRASES = (
    "close health logs",
    "hide health logs",
    "close health history",
    "hide health history",
    "close the health logs",
    "hide the health logs",
    "close the health history",
    "hide the health history",
    "close my health logs",
    "hide my health logs",
    "close my health history",
    "hide my health history",
    "close logs",
    "hide logs",
    "close history",
    "hide history",
    "close panel",
    "hide panel",
    "close the panel",
    "hide the panel",
    "close it",
    "hide it",
    "dismiss",
)
CLOSE_PANEL_REPLY = "Okay, I hid your health history."

MINIMIZE_PHRASES = (
    "minimize window",
    "minimize the window",
    "minimize baymax",
    "minimize yourself",
    "hide baymax",
    "hide window",
    "hide the window",
    "stand down",
    "baymax go to sleep",
    "go to sleep baymax",
)
EXACT_MINIMIZE_COMMANDS = frozenset(
    {
        "minimize",
        "please minimize",
        "minimize please",
        "baymax minimize",
        "step back",
        "please step back",
        "baymax step back",
        "step back baymax",
        "go to sleep",
        "please go to sleep",
        "baymax please go to sleep",
    }
)
MINIMIZE_REPLY = "Okay, I will stay in the background."

VISION_PHRASES = (
    "look at this",
    "look at my",
    "look again",
    "take a look",
    "take another look",
    "have a look",
    "what do you see",
    "what can you see",
    "what you see",
    "can you see this",
    "can you see me",
    "do you see me",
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


def is_close_panel_command(text: str) -> bool:
    normalized = _normalize_command(text)
    if not normalized:
        return False
    for phrase in CLOSE_PANEL_PHRASES:
        for match in re.finditer(rf"\b{re.escape(phrase)}\b", normalized):
            if not _VISION_NEGATION_RE.search(normalized[: match.start()]):
                return True
    return False


def is_minimize_command(text: str) -> bool:
    normalized = _normalize_command(text)
    if not normalized:
        return False
    if normalized in EXACT_MINIMIZE_COMMANDS:
        return True
    for phrase in MINIMIZE_PHRASES:
        for match in re.finditer(rf"\b{re.escape(phrase)}\b", normalized):
            if not _VISION_NEGATION_RE.search(normalized[: match.start()]):
                return True
    return False


_PAIN_PROMPT_CUE_RE = re.compile(
    r"\b(?:rate|would you|could you|can you|how (?:bad|severe|much|intense)|"
    r"tell me|let me know|share|please|berapa|seberapa|bisakah|bolehkah|mohon|tolong)\b"
)
_PAIN_NON_PROMPT_RE = re.compile(
    r"\b(?:you logged|i logged|could not save|cannot save|cant save|"
    r"saya telah mencatat|sudah mencatat|telah memperbarui|berhasil dicatat|"
    r"sudah saya catat|berikut adalah|entri terbaru)\b"
)
_PAIN_SCALE_RANGE_RE = re.compile(
    r"\b(?:scale (?:of|from) (?:zero|0|one|1) (?:to )?(?:ten|10)|"
    r"rate (?:your|the)(?: \w+){0,2} (?:pain|discomfort)|"
    r"(?:pain|discomfort|hurt|ache)\b.*\b(?:zero|0|one|1) (?:to )?(?:ten|10)|"
    r"(?:zero|0|one|1) (?:to )?(?:ten|10)\b.*\b(?:pain|discomfort|hurt|ache)|"
    r"(?:your|a) pain scale|"
    r"skala nyeri\b.*\b(?:nol|0|satu|1)\s+(?:sampai|hingga)\s+(?:sepuluh|10)|"
    r"(?:berapa|seberapa)\b.*\bskala nyeri|"
    r"(?:nol|0|satu|1)\s+(?:sampai|hingga)\s+(?:sepuluh|10)\b.*\b(?:nyeri|sakit|pusing)|"
    r"(?:nyeri|sakit)\b.*\b(?:nol|0|satu|1)\s+(?:sampai|hingga)\s+(?:sepuluh|10))\b"
)


def reply_asks_pain_scale(text: str) -> bool:
    if not text or not text.strip():
        return False
    # Replace hyphens/slashes with spaces so "1-10" and "one-to-ten" tokenize cleanly.
    spaced = re.sub(r"[-/]+", " ", text.lower())
    normalized = _normalize_command(spaced)
    if not normalized or _PAIN_NON_PROMPT_RE.search(normalized):
        return False
    is_prompt = ("?" in text) or bool(_PAIN_PROMPT_CUE_RE.search(normalized))
    if not is_prompt:
        return False
    return bool(_PAIN_SCALE_RANGE_RE.search(normalized))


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
    parser.add_argument(
        "--no-sfx",
        action="store_true",
        help="Nonaktifkan efek suara Foley (wake/scan/deactivate) jika ingin hanya suara bicara Baymax",
    )
    parser.add_argument(
        "--ui",
        action="store_true",
        help="Tampilkan jendela Baymax (default 3D full-screen saat dipanggil, tetap jalan saat minimize)",
    )
    parser.add_argument(
        "--ui-mode",
        choices=("3d", "2d"),
        default="3d",
        help="Mode UI saat --ui aktif: '3d' jendela 3D terpisah (default) atau '2d' overlay pinggir layar",
    )
    parser.add_argument(
        "--edge",
        choices=("right", "left"),
        default="right",
        help="Sisi layar tempat overlay Baymax 2D menempel (default: right)",
    )
    parser.add_argument(
        "--hide-delay",
        type=float,
        default=3.0,
        help="Jeda detik sebelum overlay sembunyi otomatis setelah IDLE/ERROR (default: 3.0)",
    )
    parser.add_argument(
        "--show-idle",
        action="store_true",
        help="Tetap tampilkan Baymax kecil di pinggir layar saat IDLE (tidak sembunyi otomatis)",
    )
    return parser.parse_args(argv)


def _emit_ui(controller: OverlayController | None, event: UIEvent) -> None:
    if controller is not None:
        controller.emit(event)


def _make_speak_callback(tts, bridge: StateBridge | None) -> Callable[[str], None]:
    if bridge is None:
        return tts.speak
    try:
        sig = inspect.signature(tts.speak)
        supports_rms = "on_rms" in sig.parameters or any(
            p.kind == inspect.Parameter.VAR_KEYWORD for p in sig.parameters.values()
        )
    except (TypeError, ValueError):
        supports_rms = False
    if not supports_rms:
        return tts.speak

    def _speak_with_bridge(text: str) -> None:
        tts.speak(text, on_rms=bridge.emit_rms)

    return _speak_with_bridge


def run_voice_loop(
    *,
    stt,
    tts,
    wake=None,
    args: argparse.Namespace,
    controller: OverlayController | None = None,
    bridge: StateBridge | None = None,
    sfx: BaymaxSFXMixer | None = None,
    rag: MedicalRAG | None = None,
    stop_event: threading.Event | None = None,
    input_fn: Callable[[str], str] = input,
    turn_fn: Callable[..., str] = run_turn,
    capture_fn: Callable[[int], bytes] = capture_webcam_bytes,
    session: BaymaxSession | None = None,
) -> None:
    if bridge is not None and sfx is not None:
        bridge.subscribe(lambda payload: sfx.play(payload.get("sfx")))

    active_session = session or BaymaxSession(
        controller=controller,
        bridge=bridge,
        rag=rag,
        system_prompt=VOICE_SYSTEM_PROMPT,
        vision_enabled=not args.no_vision,
        camera_index=args.camera,
        turn_fn=turn_fn,
        capture_fn=capture_fn,
        allow_window_control=controller is not None,
    )
    speak_cb = _make_speak_callback(tts, bridge)
    first_turn = True

    try:
        while True:
            if stop_event is not None and stop_event.is_set():
                break

            if wake is None:
                try:
                    input_fn("Tekan Enter untuk mulai bicara...")
                except EOFError:
                    break
                if stop_event is not None and stop_event.is_set():
                    break
            else:
                print(f"Menunggu panggilan '{wake.label}'...")
                wake_result = wake.wait_for_wake(
                    cooldown_s=0.0 if first_turn else 1.0,
                    stop_event=stop_event,
                )
                if wake_result is None:
                    break
                label, score = wake_result
                print(f"[Wake] '{label}' terdeteksi ({score:.2f})")
                played_wake_sfx = False
                if bridge is not None:
                    bridge.publish(
                        BridgeEvent(
                            state="wake",
                            chest_screen="OFF",
                            sfx="vinyl_rub",
                            subtitle="Ready",
                        )
                    )
                    played_wake_sfx = True
                elif sfx is not None:
                    played_wake_sfx = bool(sfx.play("vinyl_rub"))
                if played_wake_sfx:
                    # Let the short wake chime finish before opening the microphone stream.
                    if stop_event is not None:
                        if stop_event.wait(0.32):
                            break
                    else:
                        time.sleep(0.32)

            first_turn = False
            if bridge is not None:
                bridge.publish(
                    BridgeEvent(state="listening", chest_screen="OFF", subtitle="Listening")
                )
            _emit_ui(
                controller,
                UIEvent(
                    BaymaxState.LISTENING,
                    subtitle="Listening",
                    summon=True,
                    clear_chest_screen=True,
                ),
            )
            audio = stt.record_vad(stop_event=stop_event)
            if stop_event is not None and stop_event.is_set():
                break

            _emit_ui(controller, UIEvent(BaymaxState.THINKING, subtitle="Transcribing"))
            user_text = stt.transcribe(audio)
            if not user_text:
                print("(Tidak ada ucapan terdeteksi)\n")
                _emit_ui(controller, UIEvent(BaymaxState.IDLE))
                if bridge is not None:
                    bridge.publish(BridgeEvent(state="idle", chest_screen="OFF"))
                continue

            print(f"Kamu   : {user_text}")
            if (
                controller is not None
                and controller.health_panel_open
                and is_close_panel_command(user_text)
            ):
                print(f"Baymax : {CLOSE_PANEL_REPLY}\n")
                _emit_ui(
                    controller,
                    UIEvent(
                        BaymaxState.SPEAKING,
                        subtitle=CLOSE_PANEL_REPLY,
                        close_health_logs=True,
                        gesture="nod",
                    ),
                )
                speak_cb(CLOSE_PANEL_REPLY)
                _emit_ui(controller, UIEvent(BaymaxState.IDLE))
                continue

            if controller is not None and is_minimize_command(user_text):
                print(f"Baymax : {MINIMIZE_REPLY}\n")
                _emit_ui(
                    controller,
                    UIEvent(BaymaxState.SPEAKING, subtitle=MINIMIZE_REPLY, gesture="nod"),
                )
                speak_cb(MINIMIZE_REPLY)
                _emit_ui(controller, UIEvent(BaymaxState.IDLE, minimize_window=True))
                continue

            if is_vision_command(user_text) and not args.no_vision:
                if bridge is not None:
                    bridge.publish(
                        BridgeEvent(
                            state="scanning",
                            chest_screen="BODY_SCAN",
                            sfx="scan_chime",
                            subtitle="Looking",
                        )
                    )
                _emit_ui(
                    controller,
                    UIEvent(
                        BaymaxState.LOOKING,
                        subtitle="Looking",
                        chest_screen={"mode": "scan"},
                    ),
                )

            images, vision_notice = resolve_vision_images(
                user_text,
                vision_enabled=not args.no_vision,
                camera_index=args.camera,
                capture_fn=capture_fn,
            )
            if vision_notice is not None:
                print(f"Baymax : {vision_notice}\n")
                if vision_notice == VISION_ERROR_REPLY:
                    _emit_ui(controller, UIEvent(BaymaxState.ERROR, subtitle="Camera error"))
                    speak_cb(vision_notice)
                else:
                    _emit_ui(
                        controller,
                        UIEvent(
                            BaymaxState.SPEAKING,
                            subtitle="Vision disabled",
                            gesture="calm",
                        ),
                    )
                    speak_cb(vision_notice)
                    _emit_ui(controller, UIEvent(BaymaxState.IDLE))
                continue
            if images is not None:
                print(f"[Vision] Snapshot kamera {args.camera} diambil ({len(images[0])} bytes).")

            t1 = time.perf_counter()
            try:
                outcome = active_session.run_user_turn(
                    user_text,
                    images=images,
                    speak_fn=speak_cb,
                    fallback_pain_scale_fn=reply_asks_pain_scale,
                    auto_idle=True,
                )
            except ConnectionError:
                print("[Error] Gagal terhubung ke Ollama. Pastikan Ollama sedang berjalan.\n")
                if bridge is not None:
                    bridge.publish(
                        BridgeEvent(state="low_battery", chest_screen="MEDICAL_DATA", subtitle="Ollama offline")
                    )
                _emit_ui(controller, UIEvent(BaymaxState.ERROR, subtitle="Ollama offline"))
                continue

            spoken = clean_for_speech(outcome.reply)
            print(f"Baymax : {spoken} ({time.perf_counter() - t1:.1f}s)\n")
            if outcome.pending_action == "shutdown":
                break
    except KeyboardInterrupt:
        print("\nSesi suara dihentikan.")
    finally:
        if controller is not None and not controller.shutdown_requested:
            _emit_ui(controller, UIEvent(BaymaxState.IDLE, shutdown=True))


def main(argv: list[str] | None = None) -> None:
    args = parse_args(argv)
    if args.ui and args.ui_mode == "3d":
        from baymax.ui3d import ensure_ui3d_available

        try:
            ensure_ui3d_available()
        except RuntimeError as exc:
            print(f"[UI Error] {exc}")
            raise SystemExit(1) from None

    from baymax.stt import BaymaxSTT
    from baymax.tts import BaymaxTTS
    from baymax.wake import BaymaxWakeWord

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
    if args.ui:
        ui_info = f", UI: {args.ui_mode}" + (f" ({args.edge})" if args.ui_mode == "2d" else "")
    else:
        ui_info = ""
    print(f"Baymax siap ({time.perf_counter() - t0:.1f}s), mode: {mode_info}{ui_info}. Tekan Ctrl+C untuk keluar.\n")

    rag = MedicalRAG()
    sfx = BaymaxSFXMixer(enabled=not args.no_sfx)
    if not args.ui:
        run_voice_loop(stt=stt, tts=tts, wake=wake, args=args, sfx=sfx, rag=rag)
        return

    stop_event = threading.Event()
    controller = OverlayController(hide_delay_s=args.hide_delay, show_idle=args.show_idle)
    bridge = StateBridge(host="127.0.0.1", port=0) if args.ui_mode == "3d" else None
    if bridge is not None:
        bridge.start()
        bridge.subscribe(lambda payload: sfx.play(payload.get("sfx")))

    shared_session = BaymaxSession(
        controller=controller,
        bridge=bridge,
        rag=rag,
        transition_dwell_s=1.4,
        system_prompt=VOICE_SYSTEM_PROMPT,
        vision_enabled=not args.no_vision,
        camera_index=args.camera,
        allow_window_control=True,
    )
    speak_cb = _make_speak_callback(tts, bridge)
    if args.ui_mode == "2d":
        from baymax.ui import BaymaxOverlayApp

        app = BaymaxOverlayApp(controller, edge=args.edge, on_close=stop_event.set)
    else:
        from baymax.ui3d import Baymax3DWindowApp, create_interactive_chat_handler

        app = Baymax3DWindowApp(
            controller,
            bridge=bridge,
            on_close=stop_event.set,
            on_user_message=create_interactive_chat_handler(
                shared_session, controller, speak_fn=speak_cb
            ),
            is_chat_busy=lambda: shared_session.is_busy,
        )

    worker = threading.Thread(
        target=run_voice_loop,
        kwargs={
            "stt": stt,
            "tts": tts,
            "wake": wake,
            "args": args,
            "controller": controller,
            "bridge": bridge,
            "sfx": sfx if bridge is None else None,
            "rag": rag,
            "stop_event": stop_event,
            "session": shared_session,
        },
        daemon=True,
    )
    worker.start()
    try:
        app.run()
    except RuntimeError as exc:
        print(f"[UI Error] {exc}")
    finally:
        stop_event.set()
        controller.request_shutdown()
        worker.join(timeout=1.0)
        if bridge is not None:
            bridge.stop()


if __name__ == "__main__":
    main()
