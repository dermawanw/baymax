from dataclasses import dataclass
from enum import Enum
import json
import math
import queue
import threading
import time


class BaymaxState(str, Enum):
    IDLE = "idle"
    WAKE = "wake"
    LISTENING = "listening"
    LOOKING = "looking"
    SCANNING = "scanning"
    PAIN_SCALE = "pain_scale"
    THINKING = "thinking"
    SPEAKING = "speaking"
    EMPATHY = "empathy"
    CONFUSED = "confused"
    LOW_BATTERY = "low_battery"
    DEACTIVATING = "deactivating"
    ERROR = "error"


@dataclass(frozen=True)
class HealthLogEntry:
    timestamp: str
    note: str
    pain_scale: int


VALID_GESTURES: frozenset[str] = frozenset(
    {"wave", "explain", "comfort", "nod", "curious", "calm"}
)


@dataclass(frozen=True)
class UIEvent:
    state: BaymaxState
    subtitle: str = ""
    health_logs: tuple[HealthLogEntry, ...] | None = None
    health_logs_loading: bool = False
    health_logs_error: str | None = None
    close_health_logs: bool = False
    shutdown: bool = False
    minimize_window: bool = False
    summon: bool = False
    chest_screen: dict[str, object] | None = None
    clear_chest_screen: bool = False
    gesture: str | None = None
    restore_manual: bool = False


def _sanitize_gesture(gesture: str | None) -> str | None:
    if not isinstance(gesture, str):
        return None
    cleaned = gesture.strip().lower()
    return cleaned if cleaned in VALID_GESTURES else None


def sanitize_chest_screen(payload: dict[str, object] | None) -> dict[str, object] | None:
    """Validate and clamp a chest projection payload so malformed data never reaches WebGL/Canvas."""
    if not isinstance(payload, dict):
        return None
    raw_mode = payload.get("mode")
    if not isinstance(raw_mode, str):
        return None
    mode_raw = raw_mode.strip()
    mode = mode_raw.lower()
    if mode in {"off"}:
        return {"mode": "OFF"}
    if mode in {"body_scan"}:
        out: dict[str, object] = {"mode": "BODY_SCAN"}
        if isinstance(payload.get("target_region"), str) and str(payload["target_region"]).strip():
            out["target_region"] = str(payload["target_region"]).strip()[:32]
        return out
    if mode in {"scan", "error", "wave"}:
        return {"mode": mode}

    if mode == "pain_scale":
        canon_key = "PAIN_SCALE" if mode_raw == "PAIN_SCALE" else "pain_scale"
        raw_pain = payload.get("pain_scale")
        if raw_pain is None:
            return {"mode": canon_key, "pain_scale": None}
        if isinstance(raw_pain, bool):
            return None
        try:
            pain_float = float(raw_pain)
        except (TypeError, ValueError):
            return None
        if not math.isfinite(pain_float):
            return None
        return {"mode": canon_key, "pain_scale": max(0, min(10, int(pain_float)))}

    if mode == "bmi":
        raw_bmi = payload.get("bmi")
        if isinstance(raw_bmi, bool):
            return None
        try:
            bmi_val = float(raw_bmi)
        except (TypeError, ValueError):
            return None
        if not math.isfinite(bmi_val) or bmi_val <= 0:
            return None
        unit = str(payload.get("unit") or "kg/m^2").strip()[:24] or "kg/m^2"
        return {"mode": "bmi", "bmi": round(bmi_val, 2), "unit": unit}

    if mode in {"summary", "medical_data"}:
        canon_key = "MEDICAL_DATA" if mode == "medical_data" else "summary"
        title = str(payload.get("title") or "").strip()[:48]
        raw_points = payload.get("points")
        points: list[str] = []
        if isinstance(raw_points, str):
            parts = [p.strip() for p in raw_points.replace("\n", "|").split("|")]
        elif isinstance(raw_points, (list, tuple)):
            parts = [str(p).strip() for p in raw_points]
        else:
            parts = []
        for item in parts:
            cleaned = item.lstrip("-*• ").strip()[:64]
            if cleaned:
                points.append(cleaned)
            if len(points) >= 3:
                break
        if not title and not points:
            return None
        res: dict[str, object] = {"mode": canon_key, "title": title or "Summary", "points": points}
        if payload.get("alert") is True:
            res["alert"] = True
        return res

    if mode == "media_guide":
        title = str(payload.get("title") or "Care Guide").strip()[:48] or "Care Guide"
        guide_id = str(payload.get("guide_id") or "breathing").strip().lower()[:32] or "breathing"
        return {"mode": "MEDIA_GUIDE", "title": title, "guide_id": guide_id}

    return None


def extract_chest_screen_from_tool_result(
    fn_name: str,
    raw_result: str,
) -> dict[str, object] | None:
    """Parse deterministic health tool JSON into a Baymax chest projection payload."""
    if fn_name not in {"log_health_note", "update_health_note", "calculate_bmi"}:
        return None
    try:
        payload = json.loads(raw_result)
    except (TypeError, json.JSONDecodeError):
        return None
    if not isinstance(payload, dict):
        return None

    if fn_name in {"log_health_note", "update_health_note"}:
        expected_status = "saved" if fn_name == "log_health_note" else "updated"
        entry = payload.get("entry")
        if payload.get("status") != expected_status or not isinstance(entry, dict):
            return None
        if "pain_scale" not in entry:
            return None
        raw_pain = entry["pain_scale"]
        if isinstance(raw_pain, bool):
            return None
        try:
            pain_float = float(raw_pain)
        except (TypeError, ValueError):
            return None
        if not math.isfinite(pain_float):
            return None
        pain = max(0, min(10, int(pain_float)))
        return {"mode": "pain_scale", "pain_scale": pain}

    if fn_name == "calculate_bmi":
        raw_bmi = payload.get("bmi")
        if isinstance(raw_bmi, bool):
            return None
        try:
            bmi_val = float(raw_bmi)
        except (TypeError, ValueError):
            return None
        if not math.isfinite(bmi_val) or bmi_val <= 0:
            return None
        unit = str(payload.get("unit") or "kg/m^2")
        return {"mode": "bmi", "bmi": round(bmi_val, 2), "unit": unit}

    return None


def parse_health_logs_tool_result(
    raw_result: str,
) -> tuple[tuple[HealthLogEntry, ...], str | None]:
    """Parse JSON returned by get_recent_health_logs into newest-first HealthLogEntry items."""
    try:
        payload = json.loads(raw_result)
    except (TypeError, json.JSONDecodeError):
        message = raw_result.strip() if isinstance(raw_result, str) else ""
        return (), message or "Unable to read health logs."

    if not isinstance(payload, dict) or not isinstance(payload.get("entries"), list):
        return (), "Unexpected health log format."

    parsed: list[HealthLogEntry] = []
    for item in payload["entries"]:
        if not isinstance(item, dict):
            continue
        raw_pain = item.get("pain_scale", 0)
        try:
            pain = max(0, min(10, int(raw_pain)))
        except (TypeError, ValueError):
            pain = 0
        parsed.append(
            HealthLogEntry(
                timestamp=str(item.get("timestamp", "")),
                note=str(item.get("note", "")),
                pain_scale=pain,
            )
        )

    parsed.reverse()
    return tuple(parsed), None


class OverlayController:
    """Thread-safe pure-Python state machine bridging voice loop events to a UI renderer."""

    def __init__(self, *, hide_delay_s: float = 3.0, show_idle: bool = False) -> None:
        self.hide_delay_s = max(0.0, float(hide_delay_s))
        self.show_idle = bool(show_idle)
        self._events: queue.Queue[UIEvent] = queue.Queue()
        self._seq_lock = threading.Lock()
        self._event_seq: int = 0

        self.current_state: BaymaxState = BaymaxState.IDLE
        self.subtitle: str = ""
        self.visible: bool = self.show_idle
        self.manual_open: bool = False
        self.suppressed: bool = False
        self.health_panel_open: bool = False
        self.health_logs_loading: bool = False
        self.health_logs: tuple[HealthLogEntry, ...] = ()
        self.health_logs_error: str | None = None
        self.chest_screen: dict[str, object] | None = None
        self.gesture: str | None = None
        self.hide_deadline: float | None = None
        self.shutdown_requested: bool = False

    @property
    def event_seq(self) -> int:
        with self._seq_lock:
            return self._event_seq

    def emit(self, event: UIEvent) -> None:
        with self._seq_lock:
            self._event_seq += 1
            self._events.put(event)

    def emit_if_unchanged(self, expected_seq: int, event: UIEvent) -> bool:
        """Atomically emit event only if no newer events/state requests arrived since expected_seq."""
        with self._seq_lock:
            if self._event_seq != expected_seq:
                return False
            self._event_seq += 1
            self._events.put(event)
            return True

    def request_shutdown(self) -> None:
        with self._seq_lock:
            self._event_seq += 1
        self.shutdown_requested = True

    def request_minimize(self, now: float | None = None) -> None:
        _ = now
        with self._seq_lock:
            self._event_seq += 1
        self.suppressed = True
        self.manual_open = False
        self.health_panel_open = False
        self.health_logs_loading = False
        self.chest_screen = None
        self.gesture = None
        self.hide_deadline = None
        self.visible = False

    def request_restore(self, now: float | None = None) -> None:
        _ = now
        with self._seq_lock:
            self._event_seq += 1
        self.suppressed = False
        self.manual_open = True
        self.visible = True
        self.hide_deadline = None

    def to_snapshot(self) -> dict[str, object]:
        return {
            "state": self.current_state.value,
            "subtitle": self.subtitle,
            "visible": self.visible,
            "health_panel_open": self.health_panel_open,
            "health_logs_loading": self.health_logs_loading,
            "health_logs": [
                {
                    "timestamp": item.timestamp,
                    "note": item.note,
                    "pain_scale": item.pain_scale,
                }
                for item in self.health_logs
            ],
            "health_logs_error": self.health_logs_error,
            "chest_screen": dict(self.chest_screen) if self.chest_screen is not None else None,
            "gesture": self.gesture,
            "shutdown_requested": self.shutdown_requested,
        }

    def _apply_event(self, event: UIEvent, now: float) -> None:
        prev_state = self.current_state
        self.current_state = event.state
        self.subtitle = event.subtitle
        if event.shutdown:
            self.shutdown_requested = True

        if event.minimize_window:
            self.request_minimize(now)
            return

        if event.restore_manual:
            self.suppressed = False
            self.manual_open = True
        elif event.summon or (
            event.state is BaymaxState.LISTENING and prev_state is BaymaxState.IDLE
        ):
            self.suppressed = False

        if event.clear_chest_screen or (
            event.state in {BaymaxState.IDLE, BaymaxState.ERROR} and event.chest_screen is None
        ):
            self.chest_screen = None
        elif event.chest_screen is not None and not self.suppressed:
            sanitized = sanitize_chest_screen(event.chest_screen)
            if sanitized is not None:
                self.chest_screen = sanitized

        if event.state in {BaymaxState.IDLE, BaymaxState.LISTENING, BaymaxState.ERROR} or self.suppressed:
            self.gesture = None
        elif event.state is BaymaxState.SPEAKING:
            self.gesture = _sanitize_gesture(event.gesture)
        elif event.gesture is not None:
            self.gesture = _sanitize_gesture(event.gesture)

        if event.close_health_logs:
            self.health_panel_open = False
            self.health_logs_loading = False
        elif event.health_logs_loading:
            if not self.suppressed:
                self.health_panel_open = True
            self.health_logs_loading = True
            self.health_logs_error = None
        elif event.health_logs_error is not None:
            if not self.suppressed:
                self.health_panel_open = True
            self.health_logs_loading = False
            self.health_logs_error = event.health_logs_error
        elif event.health_logs is not None:
            if not self.suppressed:
                self.health_panel_open = True
            self.health_logs_loading = False
            self.health_logs_error = None
            self.health_logs = tuple(event.health_logs)

        if self.suppressed:
            self.visible = False
            self.hide_deadline = None
            return

        if not event.restore_manual and self.current_state in {
            BaymaxState.WAKE,
            BaymaxState.LISTENING,
            BaymaxState.LOOKING,
            BaymaxState.SCANNING,
            BaymaxState.PAIN_SCALE,
            BaymaxState.THINKING,
            BaymaxState.SPEAKING,
            BaymaxState.EMPATHY,
            BaymaxState.CONFUSED,
            BaymaxState.DEACTIVATING,
        }:
            self.manual_open = False

        if self.current_state is BaymaxState.ERROR:
            self.visible = True
            self.hide_deadline = now + self.hide_delay_s
        elif self.health_panel_open:
            self.visible = True
            self.hide_deadline = None
        elif self.current_state is BaymaxState.IDLE:
            if self.show_idle or self.manual_open:
                self.visible = True
                self.hide_deadline = None
            elif self.visible:
                self.hide_deadline = now + self.hide_delay_s
            else:
                self.hide_deadline = None
        else:
            self.visible = True
            self.hide_deadline = None

    def drain(self, now: float | None = None) -> bool:
        t = time.monotonic() if now is None else now
        changed = False
        while True:
            try:
                event = self._events.get_nowait()
            except queue.Empty:
                break
            self._apply_event(event, t)
            changed = True
        return changed

    def tick(self, now: float | None = None) -> bool:
        if self.hide_deadline is None:
            return False
        t = time.monotonic() if now is None else now
        if t < self.hide_deadline:
            return False

        self.hide_deadline = None
        if self.current_state is BaymaxState.ERROR:
            self.current_state = BaymaxState.IDLE
            self.subtitle = ""
            self.chest_screen = None
            self.gesture = None
        if self.suppressed:
            self.visible = False
        else:
            self.visible = self.show_idle or self.manual_open or self.health_panel_open
        return True

    def dismiss_health_panel(
        self,
        now: float | None = None,
        *,
        defer_hide: bool = False,
    ) -> None:
        t = time.monotonic() if now is None else now
        self.health_panel_open = False
        self.health_logs_loading = False
        if self.suppressed:
            self.visible = False
            self.hide_deadline = None
            return
        if self.current_state is BaymaxState.IDLE:
            if self.show_idle or self.manual_open:
                self.hide_deadline = None
                self.visible = True
            elif defer_hide:
                self.visible = True
                self.hide_deadline = t + self.hide_delay_s
            else:
                self.hide_deadline = None
                self.visible = False
        elif self.current_state is BaymaxState.ERROR and self.hide_deadline is None:
            self.hide_deadline = t + self.hide_delay_s
