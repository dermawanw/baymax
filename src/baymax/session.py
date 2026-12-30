from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
import inspect
import json
import re
import threading
import time
from typing import Any
from baymax.brain import SYSTEM_PROMPT, ToolResultWithImages, run_turn
from baymax.bridge import BridgeEvent, StateBridge
from baymax.rag import MedicalRAG
from baymax.router import RouteKind, classify_user_utterance, detect_utterance_language
from baymax.state import (
    BaymaxState,
    OverlayController,
    UIEvent,
    extract_chest_screen_from_tool_result,
    parse_health_logs_tool_result,
    sanitize_chest_screen,
)
from baymax.vision import VisionError, capture_webcam_bytes

_VALID_WINDOW_ACTIONS = frozenset({"minimize", "close_health_panel", "shutdown"})


@dataclass(frozen=True)
class TurnOutcome:
    """Result of one conversational turn executed through BaymaxSession."""

    reply: str
    gesture: str | None = None
    pending_action: str | None = None
    chest_screen: dict[str, object] | None = None


def _clean_for_tts(text: str) -> str:
    cleaned = re.sub(r"[*_`#]+", "", text)
    return re.sub(r"\s+", " ", cleaned).strip()


def _supports_kwarg(fn: Callable[..., Any], kwarg: str) -> bool:
    try:
        sig = inspect.signature(fn)
    except (TypeError, ValueError):
        return False
    for param in sig.parameters.values():
        if param.kind == inspect.Parameter.VAR_KEYWORD:
            return True
        if param.name == kwarg:
            return True
    return False


class BaymaxSession:
    """Thread-safe shared agentic brain session connecting voice, vision, and the 3D window."""

    def __init__(
        self,
        *,
        controller: OverlayController | None = None,
        bridge: StateBridge | None = None,
        rag: MedicalRAG | None = None,
        use_router: bool = True,
        transition_dwell_s: float = 0.0,
        system_prompt: str = SYSTEM_PROMPT,
        vision_enabled: bool = True,
        camera_index: int = 0,
        turn_fn: Callable[..., str] = run_turn,
        capture_fn: Callable[[int], bytes] = capture_webcam_bytes,
        allow_window_control: bool = True,
        history: list[dict[str, Any]] | None = None,
    ) -> None:
        self.controller = controller
        self.bridge = bridge
        self.rag = rag
        self.use_router = bool(use_router)
        self.transition_dwell_s = max(0.0, float(transition_dwell_s))
        self.system_prompt = system_prompt
        self.vision_enabled = bool(vision_enabled)
        self.camera_index = int(camera_index)
        self.turn_fn = turn_fn
        self.capture_fn = capture_fn
        self.allow_window_control = bool(allow_window_control)
        self.history: list[dict[str, Any]] = history if history is not None else []

        self._lock = threading.Lock()
        self._busy_lock = threading.Lock()
        self._busy = False
        self._awaiting_pain_scale = False
        self._awaiting_exit_confirmation = False
        self._last_language = "en"

    def _publish_bridge(
        self,
        *,
        state: str,
        chest_screen: str | dict[str, Any] | None = "OFF",
        highlight: int | None = None,
        speech_rms: float = 0.0,
        sfx: str | None = None,
        subtitle: str = "",
    ) -> None:
        if self.bridge is not None:
            self.bridge.publish(
                BridgeEvent(
                    state=state,
                    chest_screen=chest_screen,
                    highlight=highlight,
                    speech_rms=speech_rms,
                    sfx=sfx,
                    subtitle=subtitle,
                )
            )

    @property
    def is_busy(self) -> bool:
        with self._busy_lock:
            return self._busy

    def reserve_turn(self) -> bool:
        """Atomically reserve exclusive turn execution before spawning an async worker."""
        with self._busy_lock:
            if self._busy:
                return False
            self._busy = True
            return True

    def release_reservation(self) -> None:
        with self._busy_lock:
            self._busy = False

    def _emit(self, event: UIEvent) -> None:
        if self.controller is not None:
            self.controller.emit(event)

    def run_user_turn(
        self,
        user_text: str,
        *,
        images: Sequence[bytes] | None = None,
        speak_fn: Callable[[str], None] | None = None,
        fallback_pain_scale_fn: Callable[[str], bool] | None = None,
        auto_idle: bool = True,
        keep_open: bool = False,
        _reserved: bool = False,
    ) -> TurnOutcome:
        cleaned_input = (user_text or "").strip()
        if not cleaned_input:
            if _reserved:
                self.release_reservation()
            return TurnOutcome(reply="")

        try:
            with self._lock:
                with self._busy_lock:
                    self._busy = True
                return self._run_turn_locked(
                    cleaned_input,
                    images=images,
                    speak_fn=speak_fn,
                    fallback_pain_scale_fn=fallback_pain_scale_fn,
                    auto_idle=auto_idle,
                    keep_open=keep_open,
                )
        finally:
            self.release_reservation()

    def _run_turn_locked(
        self,
        user_text: str,
        *,
        images: Sequence[bytes] | None,
        speak_fn: Callable[[str], None] | None,
        fallback_pain_scale_fn: Callable[[str], bool] | None,
        auto_idle: bool,
        keep_open: bool = False,
    ) -> TurnOutcome:
        if self.use_router and not images:
            decision = classify_user_utterance(
                user_text,
                awaiting_pain_scale=self._awaiting_pain_scale,
                awaiting_exit_confirmation=self._awaiting_exit_confirmation,
            )
            if decision.language in {"en", "id"}:
                self._last_language = decision.language
            if decision.bypass_llm:
                return self._execute_routed_decision(
                    user_text,
                    decision=decision,
                    speak_fn=speak_fn,
                    auto_idle=auto_idle,
                    keep_open=keep_open,
                )

        turn_lang = detect_utterance_language(user_text, default=self._last_language)
        self._last_language = turn_lang
        was_awaiting_pain = self._awaiting_pain_scale
        self._awaiting_pain_scale = False
        self._awaiting_exit_confirmation = False
        if turn_lang == "id":
            lang_directive = (
                "ACTIVE RESPONSE LANGUAGE: Bahasa Indonesia ONLY (formal Saya/Anda). "
                "Even if tool schemas or tool JSON results are in English, your final spoken reply MUST be written strictly in Bahasa Indonesia."
            )
        else:
            lang_directive = (
                "ACTIVE RESPONSE LANGUAGE: English ONLY (zero contractions). "
                "Your final spoken reply MUST be written strictly in English."
            )
        effective_system_prompt = f"{self.system_prompt}\n\n{lang_directive}"
        if was_awaiting_pain:
            effective_system_prompt = (
                f"{effective_system_prompt}\n\n"
                "PAIN SCALE FOLLOW-UP: You just asked the user to rate their pain from 1 to 10. "
                "If the user replies with a numeric pain rating (1 to 8), you MUST immediately call "
                "log_health_note(note=<brief symptom from the prior turn>, pain_scale=<number>) "
                "before replying. Do not merely promise to log it; invoke log_health_note now."
            )
        active_screen: list[dict[str, object] | None] = [None]
        active_gesture: list[str | None] = [None]
        pending_action: list[str | None] = [None]
        screen_explicitly_set = [False]

        def inspect_camera(reason: str | None = None) -> ToolResultWithImages | str:
            """Capture a live webcam snapshot right now when the user asks Baymax to look at or visually inspect something."""
            if not self.vision_enabled:
                return "Camera vision is currently disabled by user settings."
            self._emit(
                UIEvent(
                    BaymaxState.LOOKING,
                    subtitle="Looking...",
                    chest_screen={"mode": "scan"},
                    restore_manual=keep_open,
                )
            )
            try:
                jpeg_bytes = self.capture_fn(self.camera_index)
            except VisionError as exc:
                return f"Unable to access camera right now: {exc}"
            finally:
                self._emit(
                    UIEvent(
                        BaymaxState.THINKING,
                        subtitle="Thinking",
                        clear_chest_screen=True,
                        restore_manual=keep_open,
                    )
                )

            return ToolResultWithImages(
                text=f"Camera snapshot captured ({reason or 'visual check'}). Describe objectively without diagnosing.",
                images=(jpeg_bytes,),
            )

        def show_chest_screen(
            mode: str,
            title: str | None = None,
            points: str | None = None,
            pain_scale: int | None = None,
        ) -> str:
            """Show or hide a visual projection on Baymax's chest ONLY when helpful: 'pain_scale', 'summary' (up to 3 short points separated by '|'), or 'none'."""
            normalized_mode = str(mode or "").strip().lower()
            if normalized_mode in {"none", "off", "clear"}:
                active_screen[0] = None
                screen_explicitly_set[0] = True
                self._emit(
                    UIEvent(
                        BaymaxState.THINKING,
                        subtitle="Thinking",
                        clear_chest_screen=True,
                        restore_manual=keep_open,
                    )
                )
                return json.dumps({"status": "cleared", "mode": "none"})

            if normalized_mode not in {"pain_scale", "summary"}:
                return json.dumps({"status": "ignored", "reason": "unsupported chest screen mode"})

            candidate: dict[str, object] = {"mode": normalized_mode}
            if normalized_mode == "pain_scale":
                if pain_scale is None or (
                    isinstance(pain_scale, int) and not isinstance(pain_scale, bool) and pain_scale == 0
                ):
                    candidate["pain_scale"] = None
                else:
                    candidate["pain_scale"] = pain_scale
            elif normalized_mode == "summary":
                candidate["title"] = title or ""
                candidate["points"] = points if points is not None else ""

            sanitized = sanitize_chest_screen(candidate)
            if sanitized is None:
                return json.dumps({"status": "ignored", "reason": "invalid chest screen payload"})

            active_screen[0] = sanitized
            screen_explicitly_set[0] = True
            self._emit(
                UIEvent(
                    BaymaxState.THINKING,
                    subtitle="Thinking",
                    chest_screen=sanitized,
                    restore_manual=keep_open,
                )
            )
            return json.dumps({"status": "shown", "screen": sanitized}, ensure_ascii=False)

        def control_baymax(action: str) -> str:
            """Control the Baymax window when the user asks naturally: 'minimize', 'close_health_panel', or 'shutdown'."""
            normalized = str(action or "").strip().lower()
            if normalized not in _VALID_WINDOW_ACTIONS:
                return json.dumps({"status": "error", "message": f"Unknown action: {action}"})
            if normalized == "close_health_panel":
                self._emit(
                    UIEvent(
                        BaymaxState.THINKING,
                        subtitle="Thinking",
                        close_health_logs=True,
                    )
                )
                return json.dumps({"status": "closed", "action": "close_health_panel"})
            pending_action[0] = normalized
            return json.dumps({"status": "scheduled", "action": normalized})

        def _on_tool_call(fn_name: str, _tool_args: dict[str, Any]) -> None:
            if fn_name == "get_recent_health_logs":
                self._emit(
                    UIEvent(
                        BaymaxState.THINKING,
                        subtitle="Loading health history...",
                        health_logs_loading=True,
                    )
                )

        def _on_tool_result(fn_name: str, _tool_args: dict[str, Any], result: str) -> None:
            if fn_name == "get_recent_health_logs":
                entries, error = parse_health_logs_tool_result(result)
                self._emit(
                    UIEvent(
                        BaymaxState.THINKING,
                        subtitle="Thinking",
                        health_logs=entries if error is None else None,
                        health_logs_error=error,
                    )
                )
                return
            screen = extract_chest_screen_from_tool_result(fn_name, result)
            refreshed_logs = None
            if (
                fn_name in {"log_health_note", "update_health_note", "delete_health_note"}
                and self.controller is not None
                and self.controller.health_panel_open
            ):
                entries, error = parse_health_logs_tool_result(result)
                if error is None:
                    refreshed_logs = entries
            if screen is not None or refreshed_logs is not None:
                if screen is not None:
                    active_screen[0] = screen
                    screen_explicitly_set[0] = True
                self._emit(
                    UIEvent(
                        BaymaxState.THINKING,
                        subtitle="Thinking",
                        chest_screen=screen,
                        health_logs=refreshed_logs,
                    )
                )

        def _on_gesture(gesture: str | None) -> None:
            active_gesture[0] = gesture

        extra_tools: dict[str, Callable[..., Any]] = {
            "inspect_camera": inspect_camera,
            "show_chest_screen": show_chest_screen,
        }
        if self.controller is not None and self.allow_window_control:
            extra_tools["control_baymax"] = control_baymax

        self._emit(
            UIEvent(
                BaymaxState.THINKING,
                subtitle="Thinking",
                clear_chest_screen=True,
                restore_manual=keep_open,
            )
        )

        turn_kwargs: dict[str, Any] = {
            "images": images,
            "system_prompt": effective_system_prompt,
            "on_tool_call": _on_tool_call if self.controller is not None else None,
            "on_tool_result": _on_tool_result if self.controller is not None else None,
        }
        if _supports_kwarg(self.turn_fn, "extra_tools"):
            turn_kwargs["extra_tools"] = extra_tools
        if _supports_kwarg(self.turn_fn, "on_gesture"):
            turn_kwargs["on_gesture"] = _on_gesture
        if self.rag is not None and _supports_kwarg(self.turn_fn, "rag"):
            turn_kwargs["rag"] = self.rag

        reply = self.turn_fn(self.history, user_text, **turn_kwargs)
        cleaned_reply = (reply or "").strip()

        if (
            not screen_explicitly_set[0]
            and active_screen[0] is None
            and fallback_pain_scale_fn is not None
            and cleaned_reply
            and fallback_pain_scale_fn(cleaned_reply)
        ):
            active_screen[0] = {"mode": "pain_scale", "pain_scale": None}

        if (
            isinstance(active_screen[0], dict)
            and str(active_screen[0].get("mode", "")).lower() == "pain_scale"
            and active_screen[0].get("pain_scale") is None
        ):
            self._awaiting_pain_scale = True

        if cleaned_reply:
            bridge_state = "speaking"
            ui_speak_state = BaymaxState.SPEAKING
            if active_gesture[0] == "comfort":
                bridge_state = "empathy"
                ui_speak_state = BaymaxState.EMPATHY
            elif (
                isinstance(active_screen[0], dict)
                and str(active_screen[0].get("mode", "")).lower() == "pain_scale"
            ):
                bridge_state = "pain_scale"
                ui_speak_state = BaymaxState.PAIN_SCALE
            self._publish_bridge(
                state=bridge_state,
                chest_screen=active_screen[0] or "OFF",
                subtitle=cleaned_reply,
                sfx="ui_pop" if bridge_state == "pain_scale" else None,
            )
            self._emit(
                UIEvent(
                    ui_speak_state,
                    subtitle=cleaned_reply,
                    chest_screen=active_screen[0],
                    gesture=active_gesture[0],
                    restore_manual=keep_open,
                )
            )
            if speak_fn is not None:
                if bridge_state == "pain_scale" and self.transition_dwell_s > 0.0:
                    time.sleep(min(0.20, self.transition_dwell_s))
                spoken = _clean_for_tts(cleaned_reply)
                if spoken:
                    speak_fn(spoken)

        if pending_action[0] == "minimize":
            self._publish_bridge(state="idle", chest_screen="OFF")
            self._emit(UIEvent(BaymaxState.IDLE, minimize_window=True))
        elif pending_action[0] == "shutdown":
            self._publish_bridge(state="deactivating", chest_screen="OFF", sfx="air_release")
            self._emit(UIEvent(BaymaxState.DEACTIVATING, subtitle=cleaned_reply, clear_chest_screen=True))
            if self.transition_dwell_s > 0.0:
                time.sleep(self.transition_dwell_s)
            self._emit(UIEvent(BaymaxState.IDLE, shutdown=True))
        elif auto_idle:
            self._publish_bridge(state="idle", chest_screen="OFF", subtitle=cleaned_reply)
            self._emit(UIEvent(BaymaxState.IDLE, subtitle=cleaned_reply))

        return TurnOutcome(
            reply=cleaned_reply,
            gesture=active_gesture[0],
            pending_action=pending_action[0],
            chest_screen=active_screen[0],
        )

    def _execute_routed_decision(
        self,
        user_text: str,
        *,
        decision: Any,
        speak_fn: Callable[[str], None] | None,
        auto_idle: bool,
        keep_open: bool,
    ) -> TurnOutcome:
        if decision.pre_state is not None:
            self._publish_bridge(
                state=decision.pre_state,
                chest_screen=decision.pre_chest_screen or "BODY_SCAN",
                sfx=decision.pre_sfx,
                subtitle="Scanning...",
            )
            self._emit(
                UIEvent(
                    BaymaxState.SCANNING,
                    subtitle="Scanning...",
                    chest_screen=decision.pre_chest_screen or {"mode": "BODY_SCAN"},
                    restore_manual=keep_open,
                )
            )
            if self.transition_dwell_s > 0.0:
                time.sleep(self.transition_dwell_s)

        self._awaiting_pain_scale = decision.kind is RouteKind.PAIN_TRIGGER
        self._awaiting_exit_confirmation = decision.kind is RouteKind.EXIT_LOCKED
        gesture = "comfort" if decision.kind is RouteKind.EMERGENCY else "curious"
        if decision.kind is RouteKind.EXIT_LOCKED:
            gesture = "calm"
        elif decision.kind is RouteKind.EXIT_CONFIRMED:
            gesture = "nod"

        if decision.kind is RouteKind.EXIT_CONFIRMED:
            # Section 4C: speak closing reply FIRST, THEN play Deactivating + air_release SFX!
            self._publish_bridge(
                state="speaking",
                chest_screen="OFF",
                sfx=None,
                subtitle=decision.reply,
            )
            self._emit(
                UIEvent(
                    BaymaxState.SPEAKING,
                    subtitle=decision.reply,
                    clear_chest_screen=True,
                    gesture=gesture,
                    restore_manual=keep_open,
                )
            )
            if speak_fn is not None and decision.reply:
                spoken = _clean_for_tts(decision.reply)
                if spoken:
                    speak_fn(spoken)

            self._publish_bridge(
                state="deactivating",
                chest_screen="OFF",
                sfx=decision.sfx or "air_release",
                subtitle=decision.reply,
            )
            self._emit(
                UIEvent(
                    BaymaxState.DEACTIVATING,
                    subtitle=decision.reply,
                    clear_chest_screen=True,
                    restore_manual=keep_open,
                )
            )
            if self.transition_dwell_s > 0.0:
                time.sleep(self.transition_dwell_s)
        else:
            target_state = decision.target_state or "speaking"
            ui_state = (
                BaymaxState.PAIN_SCALE
                if decision.kind is RouteKind.PAIN_TRIGGER
                else BaymaxState.SPEAKING
            )
            self._publish_bridge(
                state=target_state,
                chest_screen=decision.chest_screen or "OFF",
                sfx=decision.sfx,
                subtitle=decision.reply,
            )
            self._emit(
                UIEvent(
                    ui_state,
                    subtitle=decision.reply,
                    chest_screen=decision.chest_screen,
                    gesture=gesture,
                    restore_manual=keep_open,
                )
            )
            if decision.sfx and self.transition_dwell_s > 0.0:
                # Let short ui_pop/scan_chime breathe cleanly before PortAudio TTS stream starts
                time.sleep(min(0.25 if decision.sfx == "ui_pop" else 0.95, self.transition_dwell_s))
            if speak_fn is not None and decision.reply:
                spoken = _clean_for_tts(decision.reply)
                if spoken:
                    speak_fn(spoken)

        self.history.append({"role": "user", "content": user_text})
        self.history.append({"role": "assistant", "content": decision.reply})

        pending_action = "shutdown" if decision.should_deactivate else None
        if decision.should_deactivate:
            self._emit(UIEvent(BaymaxState.IDLE, shutdown=True))
        elif auto_idle:
            if decision.kind is RouteKind.PAIN_TRIGGER:
                self._emit(
                    UIEvent(
                        BaymaxState.IDLE,
                        subtitle=decision.reply,
                        chest_screen=decision.chest_screen,
                    )
                )
            else:
                self._publish_bridge(
                    state="idle",
                    chest_screen=decision.chest_screen if decision.kind is RouteKind.EMERGENCY else "OFF",
                    subtitle=decision.reply,
                )
                self._emit(
                    UIEvent(
                        BaymaxState.IDLE,
                        subtitle=decision.reply,
                        chest_screen=decision.chest_screen if decision.kind is RouteKind.EMERGENCY else None,
                    )
                )

        return TurnOutcome(
            reply=decision.reply,
            gesture=gesture,
            pending_action=pending_action,
            chest_screen=decision.chest_screen,
        )
