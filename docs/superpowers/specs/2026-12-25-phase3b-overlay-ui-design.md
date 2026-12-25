# Phase 3B: Floating Baymax Edge Overlay & On-Demand Health History UI Design

**Date:** 2026-12-25
**Scope:** Phase 3B (Passive voice-driven floating Baymax edge overlay with live state animations and an on-demand Health History card, built with decoupled pure-Python state events and Python stdlib `tkinter`).
**Design Read:** Reading this as a floating desktop voice companion overlay for a personal laptop healthcare assistant, in a warm minimalist clinical-vinyl Baymax style, dial `1/1/2` (ENERGY 1 / RHYTHM 1 / MOTION 2).

## Intent & Why

Baymax already hears, sees on demand, runs deterministic health tools, and speaks back (`baymax-voice`). When used hands-free over other laptop apps (including maximized or borderless fullscreen windows), the user currently has no visual cue at the screen edge showing whether Baymax woke up, is listening, is taking a snapshot, is thinking, or is speaking, and cannot glance at their recorded health history visually. Phase 3B adds a tiny, passive, non-intrusive floating Baymax overlay at the screen edge that stays hidden while idle, appears only when summoned, and expands an on-demand Health History card when the user asks to view their health logs.

## Goals, Non-Goals, and Anti-Goals

**Goals:**
- Decouple a thread-safe, pure-Python state and event layer (`src/baymax/state.py`) from the UI renderer so `voice.py` emits state transitions without knowing about `tkinter` (making future Qt, web, or 3D/Blender renderers drop-in replacements).
- Provide a borderless, always-on-top, non-focus-stealing Baymax floating badge docked at the screen edge (`src/baymax/ui.py`) that stays completely hidden during `IDLE` (Option A), appears immediately on summon, and auto-hides after a configurable grace period (`3.0s` default) once returning to `IDLE`.
- Automatically expand a clean Health History card beside the Baymax badge whenever `get_recent_health_logs` runs during a voice turn (via optional `on_tool_call` / `on_tool_result` hooks in `src/baymax/brain.py`), with working mouse close (`x`), `Escape` dismissal when focused, clickable Prev/Next paging when entries exceed one page, and voice dismissal (e.g., `"close health logs"` / `"hide panel"`).
- Keep zero new third-party dependencies (stdlib `tkinter` + `ctypes` on Windows), zero GPU/VRAM overhead (preserving `medgemma2:e4b` at `100% GPU`), and 100% headless CI compatibility (`uv run --no-default-groups --group dev pytest -v`).

**Non-Goals:**
- Full interactive chat dashboard, manual text-input box, or manual camera button inside the overlay.
- Rendering above DirectX/Vulkan *exclusive fullscreen* games (Windows DWM architectural boundary; maximized and borderless fullscreen apps are supported).
- 3D/Blender character animation (deferred; enabled later via `state.py`).

**Anti-Goals:**
- Stealing keyboard focus or knocking maximized/borderless-fullscreen apps out of fullscreen when Baymax appears.
- Blocking or crashing headless `baymax-voice` or CI when no graphical display is available.
- Leaving `BaymaxOverlayApp` hanging invisibly after a voice exit command or failing to unwind audio streams cleanly.
- Displaying fabricated health stats, non-functional buttons, or unreadable low-contrast text.

## Constraints

- Python `>=3.12,<3.13`, managed by `uv`; zero new packages added to `pyproject.toml`.
- Windows `tkinter` 8.6 must run `mainloop()` on the **main thread**; the voice loop runs on a background daemon thread when `--ui` is enabled.
- Windows no-focus floating window uses `overrideredirect(True)`, `-topmost`, chroma-key `-transparentcolor` (`#010203`), and Win32 extended styles `WS_EX_NOACTIVATE` (`0x08000000`) + `WS_EX_TOOLWINDOW` (`0x00000080`) applied strictly at all times via `ctypes` (safely skipped on non-Windows platforms).
- CI runs `uv run --no-default-groups --group dev pytest -v` on headless `ubuntu-latest`; importing `baymax.state`, `baymax.ui`, `baymax.brain`, `baymax.voice`, `baymax.wake`, and `baymax.stt` must never require an X11 display or launch Tk.
- Visual craftsmanship (`antislop` DURING):
  - Palette (neutrals + 2 core colors + 1 accent): vinyl-white surface `#F8F9FA`, charcoal ink `#1A1D21` (16.5:1 on `#F8F9FA`), secondary slate `#4A5568` (7.1:1), hairline border `#D8DEE6`; core Calm Teal `#0F766E` (5.4:1) for active voice states and low pain (`0-3`), Warm Amber `#B45309` (5.0:1) for `LOOKING` and moderate pain (`4-6`), and deliberate accent Baymax Coral-Red `#D9383A` (with `#C53030` text on `#F8F9FA` at 5.4:1 and `#FFFFFF` on `#C53030` at 5.4:1) for `ERROR` and high pain (`7-10`). All text meets WCAG AA >= 4.5:1.
  - Pain scale badges always pair color with explicit text (e.g., `"Pain 4/10"`), never color alone.
  - Health History card explicitly handles Empty (`"No health logs recorded yet."`), Loading (`"Loading health history..."`), and Error states.
  - No em dashes in UI copy; every clickable control has real behavior and `hand2` pointer cursor.

## Approaches Considered

1. **Native Borderless Overlay with `tkinter` (Python stdlib) + Win32 `WS_EX_NOACTIVATE` + decoupled `state.py`** *(Selected)*
   - *Pros:* Zero extra dependencies, zero GPU/VRAM usage, instant startup (<0.1s), true rounded floating Baymax silhouette at the screen edge that does not steal focus from fullscreen apps, clean path to swap renderer later.
   - *Cons:* 2D canvas vector rendering only (minimalist Baymax vinyl aesthetic rather than CSS/Qt shaders).
2. **Native Overlay with `PySide6` (Qt) or `pywebview` (WebView2)**
   - *Pros:* Richer CSS/Qt visual effects and shadows.
   - *Cons:* Adds ~150-300 MB heavy GUI runtime dependency and extra event-loop complexity for a compact passive companion overlay.
3. **Browser-based Web App (`FastAPI` / `Streamlit`)**
   - *Rejected:* A browser tab cannot float borderless on top of other fullscreen applications or pop in/out at the screen edge on wake word.

## Decided Design

### 1. Decoupled State & Event Layer (`src/baymax/state.py`)
- `BaymaxState(str, Enum)`: `IDLE`, `LISTENING`, `LOOKING`, `THINKING`, `SPEAKING`, `ERROR`.
- `HealthLogEntry(timestamp: str, note: str, pain_scale: int)` (frozen dataclass).
- `UIEvent(state, subtitle="", health_logs=None, health_logs_loading=False, health_logs_error=None, close_health_logs=False, shutdown=False)` (frozen dataclass).
- `OverlayController(hide_delay_s: float = 3.0, show_idle: bool = False)`:
  - Thread-safe event queue (`emit(...)` from worker thread; `drain(now)` on UI thread).
  - Pure-Python state machine managing `current_state`, `subtitle`, `visible`, `health_panel_open`, `health_logs_loading`, `health_logs`, `health_logs_error`, `hide_deadline`, and `shutdown_requested`.
  - **Option A visibility rule (default `show_idle=False`):** starts hidden (`visible=False`). Active states (`LISTENING`, `LOOKING`, `THINKING`, `SPEAKING`) or opening the Health History card (`health_logs_loading=True`, `health_logs is not None`, or `health_logs_error is not None`) make `visible=True` and clear `hide_deadline`.
  - **Timed hide on `IDLE` and `ERROR` *(builder-check call)*:** returning to `IDLE` schedules `hide_deadline = now + hide_delay_s` when `health_panel_open` is `False`; entering `ERROR` makes `visible=True` and also schedules `hide_deadline = now + hide_delay_s` so the Coral-Red `ERROR` badge stays visible briefly instead of being overwritten immediately or stuck forever. Once `tick(now)` passes `hide_deadline`, `ERROR` reverts to `IDLE` and `visible` flips to `False` (unless `show_idle=True` or `health_panel_open=True`).
  - **Health panel dismissal:** `dismiss_health_panel(now)` sets `health_panel_open=False`, clears `health_logs_loading`, and if `current_state == IDLE` immediately sets `visible = show_idle`.
  - **Shutdown propagation *(builder-check call)*:** emitting an event with `shutdown=True` (from voice exit commands or loop termination) sets `shutdown_requested=True` so `BaymaxOverlayApp` cleanly exits `mainloop()` instead of hanging invisibly.
  - `parse_health_logs_tool_result(raw_result: str) -> tuple[tuple[HealthLogEntry, ...], str | None]`: parses JSON returned by `get_recent_health_logs`, orders newest first, and returns `((), error_message)` if JSON is malformed or represents a tool error string.

### 2. Tool Call & Result Hooks (`src/baymax/brain.py`)
- Add optional keyword parameters to `run_turn()`:
  - `on_tool_call: Callable[[str, dict[str, Any]], None] | None = None` *(builder-check call: enables real live Loading state before tool execution)*
  - `on_tool_result: Callable[[str, dict[str, Any], str], None] | None = None`
- Invoke `on_tool_call(fn_name, args)` right before executing each tool and `on_tool_result(fn_name, args, result)` right after. Existing callers remain unchanged.

### 3. Cooperative Audio Shutdown (`src/baymax/wake.py`, `src/baymax/stt.py`) *(builder-check call)*
- Add optional `stop_event: threading.Event | None = None` to `BaymaxWakeWord.wait_for_wake()` and `BaymaxSTT.record_vad()`.
- Poll `audio_queue.get(timeout=0.1)` and check `stop_event.is_set()` so exiting via overlay quit or `Ctrl+C` unwinds `sounddevice.InputStream` cleanly instead of leaking open PortAudio streams. When stopped early, `wait_for_wake()` returns `None` and `record_vad()` returns an empty `float32` array.

### 4. Floating Baymax Overlay (`src/baymax/ui.py`)
- Pure-Python geometry helper `compute_overlay_geometry(screen_w, screen_h, *, panel_open: bool, edge: str = "right", margin: int = 16, bottom_margin: int = 72) -> tuple[int, int, int, int]` returning `(width, height, x, y)`:
  - Compact edge badge (`panel_open=False`): `132 x 112 px` docked at bottom-right (or bottom-left when `edge="left"`), above the taskbar.
  - Expanded view (`panel_open=True`): `456 x 340 px` (Health History card `312 x 340 px` beside the `132 x 112 px` Baymax badge anchored to the same screen corner so the badge never jumps).
- Pure-Python helpers:
  - `format_log_timestamp(iso_ts: str) -> str` (formats ISO timestamp into concise local readable date/time, falling back safely on unparseable strings).
  - `pain_severity_tier(pain_scale: int) -> str` (`"low"` for 0-3, `"medium"` for 4-6, `"high"` for 7-10).
  - `paginate_entries(entries: Sequence[HealthLogEntry], page: int, page_size: int = 4) -> tuple[tuple[HealthLogEntry, ...], int, int]` *(builder-check call: provides reliable Prev/Next mouse-clickable paging inside the fixed `312 x 340 px` card without relying on Windows `<MouseWheel>` focus, which `WS_EX_NOACTIVATE` intentionally avoids)*.
- `BaymaxOverlayApp(controller, *, edge="right", on_close=None)`:
  - Lazy-imports `tkinter`; builds borderless `-topmost` canvas window with transparent chroma key `#010203` on Windows and applies `WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW` strictly at all times *(builder-check call: never steals fullscreen focus; mouse clicks on `x`, Prev/Next, and badge right-click still work natively on Windows, while `<Escape>` works when focused)*.
  - Right-clicking the Baymax badge opens a minimal `"Quit Baymax"` action to trigger `on_close` cleanly alongside voice exit commands and terminal `Ctrl+C` *(builder-check call)*.
  - Draws the iconic Baymax face (vinyl-white rounded silhouette, two dark oval eyes connected by a crisp line) plus purposeful per-state motion (`MOTION 2`, 50ms poll loop via `root.after`):
    - `IDLE`: gentle occasional blink during the grace window before `root.withdraw()`.
    - `LISTENING`: Calm Teal ring pulse + `"Listening"`.
    - `LOOKING`: Warm Amber corner focus brackets + `"Looking"`.
    - `THINKING`: calm horizontal eye sway + subtle dots + `"Thinking"`.
    - `SPEAKING`: Calm Teal rhythmic waveform bars + `"Speaking"`.
    - `ERROR`: Baymax Coral-Red dot + concise status text.
  - On-demand Health History card shows header `"Health History (<N>)"`, functional close button `x` (pointer cursor + hover state + `Escape` binding), newest-first log cards (4 per page with clickable `< Prev` / `Next >` controls when >4 entries), formatted date/time, wrapped note text, and text+color pain indicator (`"Pain X/10"`), plus explicit Empty, Loading, and Error states.
- Standalone preview CLI: `uv run python -m baymax.ui --demo` cycles through `LISTENING`, `LOOKING`, `THINKING`, `SPEAKING`, Loading -> expanded Health History card (with sample entries across 2 pages), Empty state, `ERROR`, and auto-hide `IDLE` so the user can visually verify every state without Ollama or a microphone.

### 5. Voice Integration (`src/baymax/voice.py`)
- Add CLI flags to `parse_args(argv)`:
  - `--ui`: enable the floating Baymax edge overlay.
  - `--edge` (`right` | `left`, default `right`).
  - `--hide-delay` (`float`, default `3.0`).
  - `--show-idle`: keep compact Baymax badge visible during `IDLE` instead of hiding.
- Add `CLOSE_PANEL_PHRASES` and `is_close_panel_command(text: str) -> bool` (e.g., `"close health logs"`, `"hide health logs"`, `"close health history"`, `"hide health history"`, `"close panel"`, `"hide panel"`) checked after `is_exit_command()` when `controller is not None and controller.health_panel_open` so hands-free users can dismiss the card by voice.
- Factor loop into testable `run_voice_loop(...)` emitting `BaymaxState` transitions (`IDLE`, `LISTENING`, `LOOKING`, `THINKING`, `SPEAKING`, `ERROR`), avoiding an immediate `IDLE` overwrite after `ERROR` so the error badge holds for `hide_delay_s`, and wiring `on_tool_call` / `on_tool_result` for `get_recent_health_logs`. On exit command or loop completion, emits `shutdown=True` to close the overlay cleanly.
- When `--ui` is off: runs synchronously on the main thread identically to Phase 3A.
- When `--ui` is on: runs `run_voice_loop` on a background daemon thread with a shared `stop_event` and runs `BaymaxOverlayApp.run()` on the main thread; closing the overlay, voice exit, or `Ctrl+C` shuts down cleanly.

## Left to the Builder

- Exact Canvas pixel coordinates for the Baymax face, focus brackets, and waveform bars within the `132 x 112` badge and `312 x 340` Health History card.
- Exact wording of the brief spoken reply when closing the Health History card by voice (concise plain English without Markdown).
- `README.md` documentation updates covering Phase 3B flags (`--ui`, `--edge`, `--hide-delay`, `--show-idle`) and `python -m baymax.ui --demo`.
