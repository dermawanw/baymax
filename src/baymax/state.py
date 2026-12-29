from dataclasses import dataclass
from enum import Enum
import json
import queue
import time


class BaymaxState(str, Enum):
    IDLE = "idle"
    LISTENING = "listening"
    LOOKING = "looking"
    THINKING = "thinking"
    SPEAKING = "speaking"
    ERROR = "error"


@dataclass(frozen=True)
class HealthLogEntry:
    timestamp: str
    note: str
    pain_scale: int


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

        self.current_state: BaymaxState = BaymaxState.IDLE
        self.subtitle: str = ""
        self.visible: bool = self.show_idle
        self.manual_open: bool = False
        self.suppressed: bool = False
        self.health_panel_open: bool = False
        self.health_logs_loading: bool = False
        self.health_logs: tuple[HealthLogEntry, ...] = ()
        self.health_logs_error: str | None = None
        self.hide_deadline: float | None = None
        self.shutdown_requested: bool = False

    def emit(self, event: UIEvent) -> None:
        self._events.put(event)

    def request_shutdown(self) -> None:
        self.shutdown_requested = True

    def request_minimize(self, now: float | None = None) -> None:
        _ = now
        self.suppressed = True
        self.manual_open = False
        self.health_panel_open = False
        self.health_logs_loading = False
        self.hide_deadline = None
        self.visible = False

    def request_restore(self, now: float | None = None) -> None:
        _ = now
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

        if event.summon or (
            event.state is BaymaxState.LISTENING and prev_state is BaymaxState.IDLE
        ):
            self.suppressed = False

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

        if self.current_state in {
            BaymaxState.LISTENING,
            BaymaxState.LOOKING,
            BaymaxState.THINKING,
            BaymaxState.SPEAKING,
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
