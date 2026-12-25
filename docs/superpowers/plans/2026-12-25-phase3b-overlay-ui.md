# Phase 3B: Floating Baymax Edge Overlay & On-Demand Health History UI Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a passive, voice-driven floating Baymax edge overlay with live state animations and an on-demand paginated Health History card on top of `baymax-voice`, backed by a decoupled pure-Python state layer and zero new dependencies.

**Architecture:** `src/baymax/state.py` defines the pure-Python `BaymaxState` enum, `UIEvent`, health-log parser, and thread-safe `OverlayController` state machine (Option A: hidden when idle, visible on summon, timed hide on `IDLE`/`ERROR`, pinned open while Health History is displayed). `brain.py` adds optional `on_tool_call` / `on_tool_result` hooks, `wake.py` and `stt.py` accept optional `stop_event` for clean PortAudio shutdown, `src/baymax/ui.py` renders the borderless always-on-top no-activate Tkinter overlay + paginated Health History card, and `src/baymax/voice.py` drives the loop on a daemon worker thread when `--ui` is active.

**Tech Stack:** Python 3.12 (`uv`), Python stdlib (`tkinter` 8.6, `ctypes` Win32 styles, `threading`, `queue`, `dataclasses`, `enum`, `datetime`), `pytest>=9.2.0`. Zero new entries in `pyproject.toml`.

**Spec:** `docs/superpowers/specs/2026-12-25-phase3b-overlay-ui-design.md`

## Global Constraints

- Python `>=3.12,<3.13`, managed by `uv`; zero new third-party dependencies added to `pyproject.toml`.
- `.github/workflows/ci.yml` (`uv run --no-default-groups --group dev pytest -v`) remains unchanged; every `baymax.*` module must import cleanly on headless Linux without X11 or Tk initialization, and CI verification runs via `uv run --isolated --no-default-groups --group dev pytest -v`.
- Windows `tkinter` runs `mainloop()` on the main thread while `run_voice_loop` runs on a background daemon thread when `--ui` is enabled.
- Windows overlay strictly applies `overrideredirect(True)`, `-topmost`, chroma-key `-transparentcolor` (`#010203`), and Win32 `WS_EX_NOACTIVATE` (`0x08000000`) + `WS_EX_TOOLWINDOW` (`0x00000080`) at all times so it never steals fullscreen focus.
- Visual craftsmanship (`antislop` DURING, dial `1/1/2`): palette limited to `#F8F9FA`, `#1A1D21`, `#4A5568`, `#D8DEE6`, `#0F766E`, `#B45309`, `#D9383A`/`#C53030`; all text meets WCAG AA >= 4.5:1; pain badges always include text (`"Pain X/10"`), never color alone; Health History supports Empty, Loading, and Error states; no em dashes in UI copy; every button works and uses `hand2` pointer cursor.

## Review Focus

- **`ERROR` state overwritten by loop-top `IDLE` or stuck permanently on screen:** emitting `ERROR` (camera error or Ollama `ConnectionError`) must stay visible for `hide_delay_s` and auto-revert to `IDLE` + hidden on `tick(now)`, and the voice loop must not emit an immediate `IDLE` at the start of the next iteration while `ERROR` is holding (pinned in Task 1 & Task 4).
- **Health History panel visibility and voice/mouse dismissal:** returning to `IDLE` while `health_panel_open` is `True` must keep the overlay visible; `dismiss_health_panel(now)` while `IDLE` must hide immediately (when `show_idle=False`); `is_close_panel_command()` must avoid casual false positives like `"close my eyes"` and only fire when the panel is open (pinned in Task 1 & Task 4).
- **Malformed/empty health log tool payloads and pagination bounds:** `parse_health_logs_tool_result` must handle empty entries, invalid JSON, tool error strings, and out-of-range pain scales safely; `paginate_entries` must clamp negative or out-of-range pages cleanly (pinned in Task 1 & Task 3).
- **Cooperative audio stream shutdown and overlay `mainloop()` exit on voice quit:** `wait_for_wake(stop_event=...)` and `record_vad(stop_event=...)` must return promptly when `stop_event` is set, and voice exit commands must emit `shutdown=True` so the Tk loop terminates instead of hanging (pinned in Task 2 & Task 4).
- **Headless CI import safety and overlay geometry clamping on small screens:** importing `baymax.ui` must never create a Tk root; `compute_overlay_geometry` must clamp coordinates `>= 0` on small screens (`640x480`) and anchor the Baymax badge consistently on both `"right"` and `"left"` edges when the Health History card opens (pinned in Task 3).

---

### Task 1: Decoupled State Machine & Health Log Parser (`src/baymax/state.py`)

**Files:**
- Create: `src/baymax/state.py`
- Create: `tests/test_state.py`

**Interfaces:**
- Consumes: Python stdlib only (`dataclasses`, `enum`, `json`, `queue`, `time`)
- Produces:
  - `BaymaxState(str, Enum)`: `IDLE`, `LISTENING`, `LOOKING`, `THINKING`, `SPEAKING`, `ERROR`
  - `HealthLogEntry(timestamp: str, note: str, pain_scale: int)` (frozen dataclass)
  - `UIEvent(state: BaymaxState, subtitle: str = "", health_logs: tuple[HealthLogEntry, ...] | None = None, health_logs_loading: bool = False, health_logs_error: str | None = None, close_health_logs: bool = False, shutdown: bool = False)` (frozen dataclass)
  - `parse_health_logs_tool_result(raw_result: str) -> tuple[tuple[HealthLogEntry, ...], str | None]`
  - `OverlayController(hide_delay_s: float = 3.0, show_idle: bool = False)` with methods `emit(event)`, `drain(now=None) -> bool`, `tick(now=None) -> bool`, `dismiss_health_panel(now=None) -> None`, `request_shutdown() -> None` and attributes `current_state`, `subtitle`, `visible`, `health_panel_open`, `health_logs_loading`, `health_logs`, `health_logs_error`, `hide_deadline`, `shutdown_requested`, `hide_delay_s`, `show_idle`

- [ ] **Step 1: Write failing tests in `tests/test_state.py`**

```python
import json
from baymax.state import (
    BaymaxState,
    HealthLogEntry,
    OverlayController,
    UIEvent,
    parse_health_logs_tool_result,
)


def test_parse_health_logs_orders_newest_first_and_handles_empty_and_errors():
    payload = json.dumps(
        {
            "count": 2,
            "entries": [
                {"timestamp": "2026-12-24T10:00:00+00:00", "note": "Older", "pain_scale": 2},
                {"timestamp": "2026-12-25T14:00:00+00:00", "note": "Newer", "pain_scale": 15},
            ],
        }
    )
    entries, error = parse_health_logs_tool_result(payload)
    assert error is None
    assert entries == (
        HealthLogEntry("2026-12-25T14:00:00+00:00", "Newer", 10),
        HealthLogEntry("2026-12-24T10:00:00+00:00", "Older", 2),
    )

    empty_entries, empty_err = parse_health_logs_tool_result(
        json.dumps({"entries": [], "message": "Belum ada catatan kesehatan."})
    )
    assert empty_entries == ()
    assert empty_err is None

    bad_entries, bad_err = parse_health_logs_tool_result("Error saat menjalankan 'get_recent_health_logs': boom")
    assert bad_entries == ()
    assert bad_err is not None and "boom" in bad_err

    malformed_entries, malformed_err = parse_health_logs_tool_result("{not-json")
    assert malformed_entries == ()
    assert malformed_err is not None


def test_controller_option_a_starts_hidden_shows_on_summon_and_auto_hides():
    ctrl = OverlayController(hide_delay_s=3.0, show_idle=False)
    assert ctrl.visible is False
    assert ctrl.current_state is BaymaxState.IDLE

    ctrl.emit(UIEvent(BaymaxState.LISTENING, subtitle="Listening"))
    assert ctrl.drain(now=10.0) is True
    assert ctrl.visible is True
    assert ctrl.current_state is BaymaxState.LISTENING
    assert ctrl.hide_deadline is None

    ctrl.emit(UIEvent(BaymaxState.IDLE))
    ctrl.drain(now=15.0)
    assert ctrl.visible is True
    assert ctrl.hide_deadline == 18.0
    assert ctrl.tick(now=17.9) is False
    assert ctrl.visible is True
    assert ctrl.tick(now=18.0) is True
    assert ctrl.visible is False
    assert ctrl.hide_deadline is None


def test_controller_error_holds_for_hide_delay_then_reverts_to_idle_and_hides():
    ctrl = OverlayController(hide_delay_s=3.0, show_idle=False)
    ctrl.emit(UIEvent(BaymaxState.ERROR, subtitle="Camera unavailable"))
    ctrl.drain(now=20.0)
    assert ctrl.visible is True
    assert ctrl.current_state is BaymaxState.ERROR
    assert ctrl.hide_deadline == 23.0

    assert ctrl.tick(now=22.5) is False
    assert ctrl.current_state is BaymaxState.ERROR
    assert ctrl.tick(now=23.0) is True
    assert ctrl.current_state is BaymaxState.IDLE
    assert ctrl.visible is False


def test_controller_keeps_visible_while_health_panel_open_and_hides_on_dismiss():
    ctrl = OverlayController(hide_delay_s=3.0, show_idle=False)
    entry = HealthLogEntry("2026-12-25T14:00:00+00:00", "Mild headache", 3)

    ctrl.emit(UIEvent(BaymaxState.THINKING, health_logs_loading=True))
    ctrl.drain(now=1.0)
    assert ctrl.visible is True
    assert ctrl.health_panel_open is True
    assert ctrl.health_logs_loading is True

    ctrl.emit(UIEvent(BaymaxState.THINKING, health_logs=(entry,)))
    ctrl.drain(now=1.2)
    assert ctrl.health_panel_open is True
    assert ctrl.health_logs_loading is False
    assert ctrl.health_logs == (entry,)

    ctrl.emit(UIEvent(BaymaxState.IDLE))
    ctrl.drain(now=5.0)
    assert ctrl.visible is True
    assert ctrl.hide_deadline is None
    assert ctrl.tick(now=100.0) is False
    assert ctrl.visible is True

    ctrl.dismiss_health_panel(now=101.0)
    assert ctrl.health_panel_open is False
    assert ctrl.visible is False


def test_controller_show_idle_mode_and_shutdown_signal():
    ctrl = OverlayController(hide_delay_s=2.0, show_idle=True)
    assert ctrl.visible is True

    ctrl.emit(UIEvent(BaymaxState.IDLE, shutdown=True))
    ctrl.drain(now=1.0)
    assert ctrl.shutdown_requested is True

    ctrl2 = OverlayController(hide_delay_s=2.0, show_idle=False)
    ctrl2.request_shutdown()
    assert ctrl2.shutdown_requested is True
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/test_state.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'baymax.state'`

- [ ] **Step 3: Implement `src/baymax/state.py`**

Implement the exact classes, methods, and parser listed in **Interfaces**:
- `parse_health_logs_tool_result(raw_result: str)`: attempt `json.loads(raw_result)`; if decoding fails or payload is not a dict with a list `"entries"`, return `((), raw_result.strip() or "Unable to read health logs.")`. Convert each valid dict item into `HealthLogEntry(timestamp=str(item.get("timestamp", "")), note=str(item.get("note", "")), pain_scale=max(0, min(10, int(item.get("pain_scale", 0)))))` (safe fallback on non-int `pain_scale`), reverse to newest-first order, and return `(tuple(entries), None)`.
- `OverlayController`: store incoming events in `queue.Queue[UIEvent]`. In `drain(now)`: pop all queued events in order and apply them; return `True` if any event was applied. Applying an event updates `current_state`, `subtitle`, `shutdown_requested` (monotonic: stays `True` once set), and health panel state (`close_health_logs=True` closes panel; `health_logs_loading=True` opens panel in loading mode and clears `health_logs_error`; `health_logs_error is not None` opens panel in error mode and clears loading; `health_logs is not None` opens panel with those entries and clears loading/error). Visibility and `hide_deadline` follow Option A (`visible=True` on active states, `ERROR`, or `health_panel_open=True`; schedule `hide_deadline = t + hide_delay_s` on `IDLE` or `ERROR` when `not health_panel_open and not show_idle`; clear `hide_deadline` otherwise). In `tick(now)`: if `hide_deadline is not None and t >= hide_deadline`, clear `hide_deadline`, reset `ERROR` to `IDLE`, set `visible = show_idle or health_panel_open`, and return `True`.

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/test_state.py -v`
Expected: 5 passed.

- [ ] **Step 5: Commit Task 1**

```powershell
git add src/baymax/state.py tests/test_state.py
git commit -m "feat(state): add decoupled overlay state machine and health log parser"
```

---

### Task 2: Brain Tool Lifecycle Hooks & Cooperative Audio Shutdown (`brain.py`, `wake.py`, `stt.py`)

**Files:**
- Modify: `src/baymax/brain.py`
- Modify: `src/baymax/wake.py`
- Modify: `src/baymax/stt.py`
- Modify: `tests/test_brain.py`
- Modify: `tests/test_wake.py`
- Create: `tests/test_stt.py`

**Interfaces:**
- Consumes: Python stdlib `threading.Event`, `queue.Empty`
- Produces:
  - `brain.run_turn(history, user_text, *, images=None, think=False, max_rounds=5, system_prompt=SYSTEM_PROMPT, on_tool_call: Callable[[str, dict[str, Any]], None] | None = None, on_tool_result: Callable[[str, dict[str, Any], str], None] | None = None) -> str`
  - `BaymaxWakeWord.wait_for_wake(self, *, cooldown_s: float | None = None, stop_event: threading.Event | None = None) -> tuple[str, float] | None`
  - `BaymaxSTT.record_vad(self, *, threshold=0.5, min_silence_ms=1200, max_speech_ms=15000, start_timeout_ms=8000, stop_event: threading.Event | None = None) -> np.ndarray`

- [ ] **Step 1: Write failing tests in `tests/test_brain.py`, `tests/test_wake.py`, and `tests/test_stt.py`**

In `tests/test_brain.py`, add:
```python
def test_run_turn_invokes_on_tool_call_and_on_tool_result_in_order(monkeypatch):
    events = []
    responses = iter(
        [
            _fake_response(
                tool_calls=[_fake_tool_call("calculate_bmi", {"weight_kg": 70, "height_cm": 175})]
            ),
            _fake_response("BMI Anda 22.86."),
        ]
    )
    monkeypatch.setattr(brain, "chat", lambda **_: next(responses))

    reply = brain.run_turn(
        [],
        "Hitung BMI",
        on_tool_call=lambda name, args: events.append(("call", name, args)),
        on_tool_result=lambda name, args, result: events.append(("result", name, args, result)),
    )

    assert "22.86" in reply
    assert len(events) == 2
    assert events[0] == ("call", "calculate_bmi", {"weight_kg": 70, "height_cm": 175})
    assert events[1][0] == "result"
    assert events[1][1] == "calculate_bmi"
    assert "22.86" in events[1][3]
```

In `tests/test_wake.py`, add:
```python
import threading


def test_wait_for_wake_returns_none_and_closes_stream_when_stop_event_set():
    np = pytest.importorskip("numpy")
    closed = []

    class _DummyStream:
        def __init__(self, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            closed.append(True)
            return False

    class _DummySD:
        InputStream = _DummyStream

    listener = wake.BaymaxWakeWord.__new__(wake.BaymaxWakeWord)
    listener._np = np
    listener._sd = _DummySD()
    listener.label = "hey_bay_max"
    listener.gate = WakeWordGate(threshold=0.5, patience=1, cooldown_s=0.0)
    listener.reset = lambda: None

    stop = threading.Event()
    stop.set()
    assert listener.wait_for_wake(stop_event=stop) is None
    assert closed == [True]
```

Create `tests/test_stt.py`:
```python
import threading
import pytest


def test_record_vad_returns_empty_array_and_closes_stream_when_stop_event_set():
    np = pytest.importorskip("numpy")
    from baymax import stt as stt_mod

    closed = []

    class _DummyStream:
        def __init__(self, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            closed.append(True)
            return False

    class _DummyVAD:
        def reset(self):
            pass

        def probability(self, frame):
            return 0.0

    instance = stt_mod.BaymaxSTT.__new__(stt_mod.BaymaxSTT)
    instance._vad = _DummyVAD()

    orig_sd = stt_mod.sd
    try:
        stt_mod.sd = type("_SD", (), {"InputStream": _DummyStream})()
        stop = threading.Event()
        stop.set()
        audio = instance.record_vad(stop_event=stop)
    finally:
        stt_mod.sd = orig_sd

    assert isinstance(audio, np.ndarray)
    assert audio.size == 0
    assert closed == [True]
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/test_brain.py tests/test_wake.py tests/test_stt.py -v`
Expected: FAIL with `TypeError` for unexpected keyword arguments `on_tool_call` / `stop_event`.

- [ ] **Step 3: Implement hooks in `src/baymax/brain.py` and `stop_event` in `src/baymax/wake.py` and `src/baymax/stt.py`**

- In `src/baymax/brain.py`: add optional `on_tool_call` and `on_tool_result` keyword parameters to `run_turn()`. Call `on_tool_call(fn_name, args)` before running the tool function (after resolving `fn_name` and `args`) and call `on_tool_result(fn_name, args, result)` after obtaining `result`.
- In `src/baymax/wake.py`: add `stop_event: threading.Event | None = None` to `BaymaxWakeWord.wait_for_wake()`. Inside the `InputStream` loop, check `if stop_event is not None and stop_event.is_set(): return None` and use `audio_queue.get(timeout=0.1)` catching `queue.Empty` to re-check `stop_event`.
- In `src/baymax/stt.py`: add `stop_event: threading.Event | None = None` to `BaymaxSTT.record_vad()`. Inside the `InputStream` loop, check `if stop_event is not None and stop_event.is_set(): break` and use `audio_queue.get(timeout=0.1)` catching `queue.Empty` to re-check `stop_event`; if stopped early before `detector` completes, return `np.array([], dtype=np.float32)`.

- [ ] **Step 4: Run tests locally and in isolated CI**

Run: `uv run pytest tests/test_brain.py tests/test_wake.py tests/test_stt.py -v`
Expected: All pass.

Run: `uv run --isolated --no-default-groups --group dev pytest -v`
Expected: Pure-Python tests pass; numpy/PIL tests skip cleanly via `importorskip`; zero failures.

- [ ] **Step 5: Commit Task 2**

```powershell
git add src/baymax/brain.py src/baymax/wake.py src/baymax/stt.py tests/test_brain.py tests/test_wake.py tests/test_stt.py
git commit -m "feat(core): add brain tool lifecycle hooks and cooperative audio stop_event"
```

---

### Task 3: Floating Baymax Edge Overlay & Paginated Health History Card (`src/baymax/ui.py`)

**Files:**
- Create: `src/baymax/ui.py`
- Create: `tests/test_ui.py`

**Interfaces:**
- Consumes: `BaymaxState`, `HealthLogEntry`, `OverlayController`, `UIEvent` from `baymax.state`
- Produces:
  - Constants: `BADGE_WIDTH = 132`, `BADGE_HEIGHT = 112`, `CARD_WIDTH = 312`, `CARD_HEIGHT = 340`, `CARD_GAP = 12`, `TRANSPARENT_KEY = "#010203"`, `PAGE_SIZE = 4`
  - `compute_overlay_geometry(screen_w: int, screen_h: int, *, panel_open: bool, edge: str = "right", margin: int = 16, bottom_margin: int = 72) -> tuple[int, int, int, int]`
  - `format_log_timestamp(iso_ts: str) -> str`
  - `pain_severity_tier(pain_scale: int) -> str`
  - `paginate_entries(entries: Sequence[HealthLogEntry], page: int, page_size: int = PAGE_SIZE) -> tuple[tuple[HealthLogEntry, ...], int, int]`
  - `BaymaxOverlayApp(controller: OverlayController, *, edge: str = "right", on_close: Callable[[], None] | None = None, poll_ms: int = 50)` with `.run()` and `.close()`
  - `python -m baymax.ui --demo` standalone visual preview

- [ ] **Step 1: Write failing tests in `tests/test_ui.py`**

```python
import pytest
from baymax.state import HealthLogEntry
from baymax.ui import (
    BADGE_HEIGHT,
    BADGE_WIDTH,
    CARD_GAP,
    CARD_HEIGHT,
    CARD_WIDTH,
    compute_overlay_geometry,
    format_log_timestamp,
    paginate_entries,
    pain_severity_tier,
)


def test_compute_overlay_geometry_anchors_bottom_corner_and_clamps_small_screens():
    w, h, x, y = compute_overlay_geometry(1920, 1080, panel_open=False, edge="right")
    assert (w, h) == (BADGE_WIDTH, BADGE_HEIGHT)
    assert x == 1920 - BADGE_WIDTH - 16
    assert y == 1080 - BADGE_HEIGHT - 72

    exp_w, exp_h, exp_x, exp_y = compute_overlay_geometry(1920, 1080, panel_open=True, edge="right")
    assert (exp_w, exp_h) == (CARD_WIDTH + CARD_GAP + BADGE_WIDTH, CARD_HEIGHT)
    # Right edge and bottom edge stay anchored to the exact same corner.
    assert exp_x + exp_w == x + w
    assert exp_y + exp_h == y + h

    lw, lh, lx, ly = compute_overlay_geometry(1920, 1080, panel_open=False, edge="left")
    lexp_w, lexp_h, lexp_x, lexp_y = compute_overlay_geometry(1920, 1080, panel_open=True, edge="left")
    assert lx == 16
    assert lexp_x == lx
    assert lexp_y + lexp_h == ly + lh

    # Small screen clamping never yields negative coordinates.
    _, _, sx, sy = compute_overlay_geometry(400, 300, panel_open=True, edge="right")
    assert sx >= 0
    assert sy >= 0

    with pytest.raises(ValueError):
        compute_overlay_geometry(1920, 1080, panel_open=False, edge="top")


def test_pain_severity_tier_and_timestamp_formatting():
    assert pain_severity_tier(0) == "low"
    assert pain_severity_tier(3) == "low"
    assert pain_severity_tier(4) == "medium"
    assert pain_severity_tier(6) == "medium"
    assert pain_severity_tier(7) == "high"
    assert pain_severity_tier(10) == "high"

    formatted = format_log_timestamp("2026-12-25T07:30:00+00:00")
    assert len(formatted) >= 10
    assert ":" in formatted
    assert format_log_timestamp("not-a-timestamp") == "not-a-timestamp"
    assert format_log_timestamp("") == "Unknown time"


def test_paginate_entries_clamps_pages_and_slices_exact_chunks():
    entries = tuple(
        HealthLogEntry(f"2026-12-25T10:0{i}:00+00:00", f"Note {i}", i % 10) for i in range(9)
    )
    items0, page0, total0 = paginate_entries(entries, page=-5, page_size=4)
    assert (page0, total0) == (0, 3)
    assert [e.note for e in items0] == ["Note 0", "Note 1", "Note 2", "Note 3"]

    items2, page2, total2 = paginate_entries(entries, page=99, page_size=4)
    assert (page2, total2) == (2, 3)
    assert [e.note for e in items2] == ["Note 8"]

    empty_items, empty_page, empty_total = paginate_entries((), page=0, page_size=4)
    assert (empty_items, empty_page, empty_total) == ((), 0, 1)
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/test_ui.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'baymax.ui'`

- [ ] **Step 3: Implement `src/baymax/ui.py`**

Implement the exact constants, pure-Python helpers, `BaymaxOverlayApp`, and `--demo` CLI listed in **Interfaces** and the design spec:
- Top-level imports must be stdlib-only without importing `tkinter` until `BaymaxOverlayApp.run()` executes.
- `compute_overlay_geometry`: validate `edge in {"right", "left"}` (`ValueError` otherwise). Width is `BADGE_WIDTH` when collapsed or `CARD_WIDTH + CARD_GAP + BADGE_WIDTH` when expanded; height is `BADGE_HEIGHT` when collapsed or `CARD_HEIGHT` when expanded. Compute `x = max(0, screen_w - width - margin)` for `"right"` and `x = max(0, margin)` for `"left"`; compute `y = max(0, screen_h - height - bottom_margin)`.
- `format_log_timestamp`: parse ISO string via `datetime.fromisoformat(iso_ts)`, convert aware timestamps to local timezone (`astimezone()`), format as `dt.strftime("%b %d, %H:%M")`; return `"Unknown time"` if blank or the original stripped string on `ValueError`.
- `pain_severity_tier`: clamp `0..10`, return `"low"` (`<= 3`), `"medium"` (`<= 6`), `"high"` (`>= 7`).
- `paginate_entries`: guard `page_size = max(1, int(page_size))`, compute `total_pages = max(1, (len(entries) + page_size - 1) // page_size)`, clamp `page = max(0, min(total_pages - 1, int(page)))`, return `(tuple(entries[start:end]), page, total_pages)`.
- `_apply_win32_no_activate(root)`: on `sys.platform == "win32"`, resolve top-level HWND via `user32.GetAncestor(root.winfo_id(), 2)` (fallback `root.winfo_id()`), OR `WS_EX_NOACTIVATE (0x08000000) | WS_EX_TOOLWINDOW (0x00000080)` into `GWL_EXSTYLE (-20)` using `GetWindowLongW`/`SetWindowLongW`, and call `SetWindowPos` with `SWP_NOMOVE | SWP_NOSIZE | SWP_NOZORDER | SWP_FRAMECHANGED | SWP_NOACTIVATE`. Guard cleanly with `try/except`.
- `BaymaxOverlayApp`:
  - Uses exact spec palette (`#F8F9FA`, `#1A1D21`, `#4A5568`, `#D8DEE6`, `#0F766E`, `#B45309`, `#D9383A`, `#C53030`) and Segoe UI / sans-serif typography, zero em dashes, explicit WCAG AA contrast >= 4.5:1.
  - Draws rounded Baymax badge (two dark oval eyes + crisp bridge line + state indicator + purposeful `MOTION 2` animation per state: blink in `IDLE`, pulsing teal ring in `LISTENING`, amber corner focus brackets in `LOOKING`, calm eye sway + dots in `THINKING`, rhythmic teal voice bars in `SPEAKING`, coral-red dot in `ERROR`).
  - Draws on-demand `312 x 340` Health History card beside the badge (left of badge when `edge="right"`, right of badge when `edge="left"`) with header `"Health History (<N>)"`, clickable `x` close button (`hand2` cursor + hover state + `<Escape>` binding), explicit Loading (`"Loading health history..."`), Empty (`"No health logs recorded yet."`), and Error states, newest-first log items (4 per page) with text+color `"Pain X/10"` pill, and clickable `< Prev` / `Next >` buttons when `total_pages > 1`.
  - Right-clicking the Baymax badge opens a minimal `"Quit Baymax"` popup menu triggering `close()`.
  - 50ms `root.after` poll loop drains `controller`, runs `controller.tick()`, updates window visibility (`withdraw()` / `deiconify()` without stealing focus) and geometry when `panel_open` toggles, redraws active animation frames, and exits cleanly when `controller.shutdown_requested` becomes `True`.
- `if __name__ == "__main__":` supports `--demo` (cycles `LISTENING` -> `LOOKING` -> `THINKING` -> Loading -> Health History 2 pages -> Empty -> `ERROR` -> `IDLE` auto-hide), `--edge`, and `--show-idle`.

- [ ] **Step 4: Run tests locally and in isolated CI**

Run: `uv run pytest tests/test_ui.py -v`
Expected: 3 passed.

Run: `uv run --isolated --no-default-groups --group dev pytest -v`
Expected: All pure-Python tests pass; zero failures.

- [ ] **Step 5: Commit Task 3**

```powershell
git add src/baymax/ui.py tests/test_ui.py
git commit -m "feat(ui): add borderless floating Baymax edge overlay and paginated health history card"
```

---

### Task 4: Voice Loop Overlay Integration, Voice Panel Dismissal & README (`voice.py`, `README.md`)

**Files:**
- Modify: `src/baymax/voice.py`
- Modify: `tests/test_voice.py`
- Modify: `README.md`

**Interfaces:**
- Consumes:
  - `BaymaxState`, `OverlayController`, `UIEvent`, `parse_health_logs_tool_result` from `baymax.state`
  - `BaymaxOverlayApp` from `baymax.ui` (lazy-imported only when `args.ui` is True)
  - `run_turn(..., on_tool_call=..., on_tool_result=...)` from `baymax.brain`
  - `wait_for_wake(..., stop_event=...)` from `baymax.wake`
  - `record_vad(..., stop_event=...)` from `baymax.stt`
- Produces:
  - `CLOSE_PANEL_PHRASES: tuple[str, ...]`, `CLOSE_PANEL_REPLY: str`
  - `is_close_panel_command(text: str) -> bool`
  - Updated `parse_args(argv)` with `--ui`, `--edge` (`right` | `left`, default `right`), `--hide-delay` (`float`, default `3.0`), `--show-idle`
  - `run_voice_loop(*, stt, tts, wake=None, args, controller: OverlayController | None = None, stop_event: threading.Event | None = None, input_fn=input, turn_fn=run_turn, capture_fn=capture_webcam_bytes) -> None`

- [ ] **Step 1: Write failing tests in `tests/test_voice.py`**

```python
import json
import threading
from baymax.state import BaymaxState, OverlayController
from baymax.voice import (
    CLOSE_PANEL_REPLY,
    EXIT_REPLY,
    is_close_panel_command,
    parse_args,
    run_voice_loop,
)


def test_is_close_panel_command_matches_explicit_phrases_and_avoids_false_positives():
    assert is_close_panel_command("Close health logs.") is True
    assert is_close_panel_command("Please hide my health history.") is True
    assert is_close_panel_command("Hide the panel.") is True
    assert is_close_panel_command("Close panel") is True

    assert is_close_panel_command("") is False
    assert is_close_panel_command("I feel dizzy when I close my eyes.") is False
    assert is_close_panel_command("Show my health logs.") is False


def test_voice_parse_args_ui_flags():
    defaults = parse_args([])
    assert defaults.ui is False
    assert defaults.edge == "right"
    assert defaults.hide_delay == 3.0
    assert defaults.show_idle is False

    custom = parse_args(["--ui", "--edge", "left", "--hide-delay", "5.5", "--show-idle"])
    assert custom.ui is True
    assert custom.edge == "left"
    assert custom.hide_delay == 5.5
    assert custom.show_idle is True


def test_run_voice_loop_emits_states_opens_and_closes_health_panel_and_exits():
    ctrl = OverlayController(hide_delay_s=3.0, show_idle=False)
    spoken = []
    states_seen = []

    orig_emit = ctrl.emit

    def recording_emit(event):
        states_seen.append(event)
        orig_emit(event)
        ctrl.drain(now=10.0)

    ctrl.emit = recording_emit

    transcripts = iter([
        "Show my recent health logs.",
        "Close health logs.",
        "Stop your system.",
    ])

    class _FakeSTT:
        def record_vad(self, *, stop_event=None):
            return [0.1]

        def transcribe(self, audio):
            return next(transcripts)

    class _FakeTTS:
        def speak(self, text):
            spoken.append(text)

    def fake_turn(history, user_text, *, images=None, system_prompt="", on_tool_call=None, on_tool_result=None):
        if on_tool_call:
            on_tool_call("get_recent_health_logs", {"limit": 5})
        if on_tool_result:
            on_tool_result(
                "get_recent_health_logs",
                {"limit": 5},
                json.dumps(
                    {
                        "count": 1,
                        "entries": [
                            {
                                "timestamp": "2026-12-25T14:00:00+00:00",
                                "note": "Mild headache",
                                "pain_scale": 2,
                            }
                        ],
                    }
                ),
            )
        return "You logged a mild headache with pain level 2."

    args = parse_args(["--manual", "--ui"])
    run_voice_loop(
        stt=_FakeSTT(),
        tts=_FakeTTS(),
        wake=None,
        args=args,
        controller=ctrl,
        stop_event=threading.Event(),
        input_fn=lambda _: "",
        turn_fn=fake_turn,
    )

    assert any(ev.health_logs_loading for ev in states_seen)
    assert any(ev.health_logs and ev.health_logs[0].note == "Mild headache" for ev in states_seen)
    assert any(ev.close_health_logs for ev in states_seen)
    assert states_seen[-1].shutdown is True
    assert ctrl.shutdown_requested is True
    assert CLOSE_PANEL_REPLY in spoken
    assert EXIT_REPLY in spoken


def test_run_voice_loop_preserves_error_state_without_immediate_idle_overwrite():
    ctrl = OverlayController(hide_delay_s=3.0, show_idle=False)
    states_seen = []

    orig_emit = ctrl.emit

    def recording_emit(event):
        states_seen.append(event)
        orig_emit(event)
        ctrl.drain(now=10.0)

    ctrl.emit = recording_emit

    transcripts = iter(["Hello Baymax", "Stop your system"])

    class _FakeSTT:
        def record_vad(self, *, stop_event=None):
            return [0.1]

        def transcribe(self, audio):
            return next(transcripts)

    class _FakeTTS:
        def speak(self, text):
            pass

    def failing_turn(*args, **kwargs):
        raise ConnectionError("Ollama offline")

    args = parse_args(["--manual", "--ui"])
    run_voice_loop(
        stt=_FakeSTT(),
        tts=_FakeTTS(),
        wake=None,
        args=args,
        controller=ctrl,
        stop_event=threading.Event(),
        input_fn=lambda _: "",
        turn_fn=failing_turn,
    )

    error_idx = next(i for i, ev in enumerate(states_seen) if ev.state is BaymaxState.ERROR)
    # Next event after ConnectionError must be the next LISTENING turn, NOT an immediate IDLE overwrite.
    assert states_seen[error_idx + 1].state is BaymaxState.LISTENING
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/test_voice.py -v`
Expected: FAIL with `ImportError: cannot import name 'CLOSE_PANEL_REPLY' from 'baymax.voice'`

- [ ] **Step 3: Update `src/baymax/voice.py` and `README.md`**

In `src/baymax/voice.py`:
- Add `CLOSE_PANEL_PHRASES = ("close health logs", "hide health logs", "close health history", "hide health history", "close my health logs", "hide my health logs", "close my health history", "hide my health history", "close panel", "hide panel", "close the panel", "hide the panel")`, `CLOSE_PANEL_REPLY = "Okay, I hid your health history."`, and `is_close_panel_command(text: str) -> bool` using `_normalize_command` + word-boundary regex.
- Add `--ui`, `--edge` (`choices=("right", "left")`, `default="right"`), `--hide-delay` (`type=float`, `default=3.0`), and `--show-idle` (`action="store_true"`) to `parse_args(argv)`.
- Extract `run_voice_loop(...)` accepting `stt`, `tts`, `wake`, `args`, `controller=None`, `stop_event=None`, `input_fn=input`, `turn_fn=run_turn`, `capture_fn=capture_webcam_bytes`:
  - Track `hold_error = False`. At the start of each iteration, stop if `stop_event and stop_event.is_set()`; emit `IDLE` only when `controller is not None and not hold_error and not first_turn` (and initially emit nothing in Option A so Baymax starts hidden). Reset `hold_error = False` once a new wake/input starts.
  - When `wake is not None`, call `wake.wait_for_wake(cooldown_s=..., stop_event=stop_event)`; if it returns `None`, break cleanly.
  - Emit `LISTENING` before `stt.record_vad(stop_event=stop_event)`; if `stop_event` was set, break cleanly.
  - Emit `THINKING` before `stt.transcribe(audio)`. If `not user_text`, emit `IDLE` and `continue`.
  - If `is_exit_command(user_text)`: emit `SPEAKING`, speak `EXIT_REPLY`, emit `UIEvent(BaymaxState.IDLE, shutdown=True)`, and break.
  - If `controller is not None and controller.health_panel_open and is_close_panel_command(user_text)`: emit `UIEvent(BaymaxState.SPEAKING, subtitle="Closing health history", close_health_logs=True)`, speak `CLOSE_PANEL_REPLY`, emit `IDLE`, and `continue`.
  - If `is_vision_command(user_text)` and `not args.no_vision`: emit `LOOKING` right before calling `resolve_vision_images(..., capture_fn=capture_fn)`. If `vision_notice` is returned: emit `ERROR` (when `vision_notice == VISION_ERROR_REPLY`, setting `hold_error = True`) or `SPEAKING` (when disabled), speak `vision_notice`, and `continue`.
  - Emit `THINKING` before calling `turn_fn(history, user_text, images=images, system_prompt=VOICE_SYSTEM_PROMPT, on_tool_call=..., on_tool_result=...)`:
    - `on_tool_call`: if `name == "get_recent_health_logs"`, emit `UIEvent(BaymaxState.THINKING, subtitle="Loading health history...", health_logs_loading=True)`.
    - `on_tool_result`: if `name == "get_recent_health_logs"`, parse via `parse_health_logs_tool_result(result)` and emit `UIEvent(BaymaxState.THINKING, health_logs=entries if err is None else None, health_logs_error=err)`.
  - On `ConnectionError`: print error message, emit `UIEvent(BaymaxState.ERROR, subtitle="Ollama offline")`, set `hold_error = True`, and `continue`.
  - Before `tts.speak(spoken)`: emit `SPEAKING` with concise subtitle; after speaking, emit `IDLE`.
  - In `finally`: if `controller is not None`, emit `UIEvent(BaymaxState.IDLE, shutdown=True)` so the overlay always exits when the worker finishes.
- In `main(argv)`: if `not args.ui`, call `run_voice_loop(...)` synchronously as before. If `args.ui`, create `stop_event = threading.Event()` and `controller = OverlayController(hide_delay_s=args.hide_delay, show_idle=args.show_idle)`, start `run_voice_loop` in a daemon `threading.Thread`, and run `BaymaxOverlayApp(controller, edge=args.edge, on_close=stop_event.set).run()` on the main thread (handling `KeyboardInterrupt` by setting `stop_event` and calling `controller.request_shutdown()`).

In `README.md`:
- Document **Phase 3B - Floating Edge Overlay & Health History UI** (`src/baymax/state.py`, `src/baymax/ui.py`, `--ui`, `--edge`, `--hide-delay`, `--show-idle`, `uv run python -m baymax.ui --demo`, voice close commands, Windows fullscreen note, and updated project tree).

- [ ] **Step 4: Run full test suite (local and isolated CI)**

Run: `uv run pytest -v`
Expected: All tests across all test modules PASS.

Run: `uv run --isolated --no-default-groups --group dev pytest -v`
Expected: All CI tests PASS (optional-group tests skip cleanly via `importorskip`, zero failures).

- [ ] **Step 5: Commit Task 4**

```powershell
git add src/baymax/voice.py tests/test_voice.py README.md
git commit -m "feat(voice): wire floating overlay state loop, health history panel, and Phase 3B docs"
```
