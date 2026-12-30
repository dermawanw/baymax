from __future__ import annotations

import argparse
from collections.abc import Callable
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import sys
import threading
import time
from typing import Any
from urllib.parse import unquote, urlsplit
from baymax.state import BaymaxState, HealthLogEntry, OverlayController, UIEvent

WEB_DIR = Path(__file__).resolve().parent / "web"

_MIME_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".mjs": "application/javascript; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".glb": "model/gltf-binary",
    ".gltf": "model/gltf+json",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".ico": "image/x-icon",
}

_POLL_INTERVAL_S = 0.05
_OS_EVENT_DEBOUNCE_S = 0.25


def ensure_ui3d_available():
    """Import and return pywebview or raise an actionable RuntimeError."""
    try:
        import webview
    except ImportError as exc:
        raise RuntimeError(
            "3D Baymax window requires 'pywebview'. Run 'uv sync' to install the ui3d "
            "dependency group, or launch with '--ui-mode 2d' for the lightweight Tkinter overlay."
        ) from exc
    return webview


def compute_window_action(
    *,
    target_visible: bool,
    is_minimized: bool,
    is_fullscreen: bool,
) -> str | None:
    """Decide whether the 3D window must restore into fullscreen, minimize, or stay put."""
    if target_visible:
        if is_minimized or not is_fullscreen:
            return "restore_fullscreen"
        return None
    if not is_minimized:
        return "minimize"
    return None


def _win32_resolve_hwnd(window: Any, title: str) -> int:
    """Resolve the HWND belonging strictly to this pywebview window (never an unrelated app)."""
    native = getattr(window, "native", None)
    handle = getattr(native, "Handle", None)
    if handle is not None:
        try:
            if hasattr(handle, "ToInt64"):
                return int(handle.ToInt64())
            return int(handle)
        except Exception:
            pass

    if sys.platform != "win32":
        return 0
    try:
        import ctypes
        from ctypes import wintypes

        user32 = ctypes.WinDLL("user32", use_last_error=True)
        current_pid = os.getpid()
        found_hwnd = 0

        @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        def enum_proc(hwnd, _lparam):
            nonlocal found_hwnd
            pid = wintypes.DWORD(0)
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            if pid.value != current_pid:
                return True
            length = user32.GetWindowTextLengthW(hwnd)
            if length <= 0:
                return True
            buf = ctypes.create_unicode_buffer(length + 1)
            user32.GetWindowTextW(hwnd, buf, length + 1)
            if buf.value == title:
                found_hwnd = int(hwnd)
                return False
            return True

        user32.EnumWindows(enum_proc, 0)
        return found_hwnd
    except Exception:
        return 0


def _win32_raise_window(window: Any, title: str) -> None:
    """Bring Baymax cleanly to the front without shrinking a maximized fullscreen window."""
    hwnd = _win32_resolve_hwnd(window, title)
    if not hwnd or sys.platform != "win32":
        return
    try:
        import ctypes
        from ctypes import wintypes

        user32 = ctypes.WinDLL("user32", use_last_error=True)
        user32.IsIconic.argtypes = [wintypes.HWND]
        user32.IsIconic.restype = wintypes.BOOL
        user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
        user32.ShowWindow.restype = wintypes.BOOL
        user32.SetWindowPos.argtypes = [
            wintypes.HWND,
            wintypes.HWND,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            wintypes.UINT,
        ]
        user32.SetWindowPos.restype = wintypes.BOOL
        user32.SetForegroundWindow.argtypes = [wintypes.HWND]
        user32.SetForegroundWindow.restype = wintypes.BOOL

        sw_show = 5
        sw_restore = 9
        hwnd_topmost = -1
        hwnd_notopmost = -2
        flags = 0x0001 | 0x0002 | 0x0040  # SWP_NOSIZE | SWP_NOMOVE | SWP_SHOWWINDOW

        # Only call SW_RESTORE if currently minimized (iconic); SW_RESTORE on a maximized
        # fullscreen window un-maximizes it back to 1280x720.
        if user32.IsIconic(hwnd):
            user32.ShowWindow(hwnd, sw_restore)
        else:
            user32.ShowWindow(hwnd, sw_show)
        user32.SetWindowPos(hwnd, hwnd_topmost, 0, 0, 0, 0, flags)
        user32.SetWindowPos(hwnd, hwnd_notopmost, 0, 0, 0, 0, flags)
        user32.SetForegroundWindow(hwnd)
    except Exception:
        pass


def _win32_minimize_window(window: Any, title: str) -> None:
    hwnd = _win32_resolve_hwnd(window, title)
    if not hwnd or sys.platform != "win32":
        return
    try:
        import ctypes
        from ctypes import wintypes

        user32 = ctypes.WinDLL("user32", use_last_error=True)
        user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
        user32.ShowWindow.restype = wintypes.BOOL
        sw_minimize = 6
        user32.ShowWindow(hwnd, sw_minimize)
    except Exception:
        pass


class WebAssetServer:
    """Loopback-only static HTTP server serving offline 3D web assets from a fixed directory."""

    def __init__(self, root_dir: Path = WEB_DIR) -> None:
        self.root_dir = Path(root_dir).resolve()
        self._server: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None
        self.port: int = 0

    def start(self) -> str:
        root_dir = self.root_dir

        class _StaticHandler(BaseHTTPRequestHandler):
            def log_message(self, format: str, *args) -> None:  # noqa: A002
                return

            def do_GET(self) -> None:  # noqa: N802
                raw_path = urlsplit(self.path).path
                decoded = unquote(raw_path)
                if "\\" in decoded or "\x00" in decoded:
                    self.send_error(HTTPStatus.FORBIDDEN, "Forbidden")
                    return

                parts = [p for p in decoded.split("/") if p]
                if any(part in {".", ".."} for part in parts):
                    self.send_error(HTTPStatus.FORBIDDEN, "Forbidden")
                    return

                rel = Path(*parts) if parts else Path("index.html")
                try:
                    candidate = (root_dir / rel).resolve()
                    candidate.relative_to(root_dir)
                except (OSError, ValueError):
                    self.send_error(HTTPStatus.FORBIDDEN, "Forbidden")
                    return

                if not candidate.is_file():
                    self.send_error(HTTPStatus.NOT_FOUND, "Not Found")
                    return

                mime = _MIME_TYPES.get(candidate.suffix.lower(), "application/octet-stream")
                data = candidate.read_bytes()
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", mime)
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.end_headers()
                self.wfile.write(data)

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), _StaticHandler)
        self.port = int(self._server.server_address[1])
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()
        return f"http://127.0.0.1:{self.port}/index.html"

    def stop(self) -> None:
        if self._server is not None:
            try:
                self._server.shutdown()
                self._server.server_close()
            finally:
                self._server = None
        if self._thread is not None:
            self._thread.join(timeout=1.0)
            self._thread = None

    def __enter__(self) -> str:
        return self.start()

    def __exit__(self, exc_type, exc, tb) -> bool:
        self.stop()
        return False


class BaymaxJsApi:
    """JS-to-Python bridge exposed inside the pywebview 3D Baymax window."""

    def __init__(
        self,
        controller: OverlayController,
        *,
        on_close: Callable[[], None] | None = None,
        on_action: Callable[[str], None] | None = None,
        on_send_message: Callable[[str], bool] | None = None,
        is_chat_busy: Callable[[], bool] | None = None,
        bridge_ws_url: str | None = None,
        lock: Any = None,
    ) -> None:
        self.controller = controller
        self.on_close = on_close
        self.on_action = on_action
        self.on_send_message = on_send_message
        self.is_chat_busy = is_chat_busy
        self.bridge_ws_url = bridge_ws_url
        self._lock = lock or threading.Lock()

    def get_initial_state(self) -> dict[str, object]:
        with self._lock:
            snap = self.controller.to_snapshot()
        snap["can_chat"] = self.on_send_message is not None
        snap["chat_busy"] = bool(self.is_chat_busy()) if self.is_chat_busy is not None else False
        if self.bridge_ws_url:
            snap["bridge_ws_url"] = self.bridge_ws_url
        return snap

    def send_message(self, text: str) -> dict[str, object]:
        cleaned = str(text or "").strip()
        if not cleaned or self.on_send_message is None:
            return {"accepted": False}
        accepted = bool(self.on_send_message(cleaned))
        if accepted and self.on_action is not None:
            self.on_action("send_message")
        return {"accepted": accepted}

    def minimize(self) -> None:
        with self._lock:
            self.controller.request_minimize()
        if self.on_action is not None:
            self.on_action("minimize")

    def close_health_panel(self) -> None:
        with self._lock:
            self.controller.dismiss_health_panel(defer_hide=True)
        if self.on_action is not None:
            self.on_action("close_health_panel")

    def quit(self) -> None:
        with self._lock:
            self.controller.request_shutdown()
        if self.on_close is not None:
            self.on_close()
        if self.on_action is not None:
            self.on_action("quit")


def create_interactive_chat_handler(
    session: Any,
    controller: OverlayController,
    *,
    speak_fn: Callable[[str], None] | None = None,
    settle_delay_s: float = 5.5,
) -> Callable[[str], bool]:
    """Build a race-free non-blocking typed-chat submit handler backed by BaymaxSession."""
    timer_lock = threading.Lock()
    settle_timer: list[threading.Timer | None] = [None]

    def _cancel_settle() -> None:
        with timer_lock:
            t = settle_timer[0]
            settle_timer[0] = None
        if t is not None:
            t.cancel()

    def _submit(user_text: str) -> bool:
        cleaned = (user_text or "").strip()
        if not cleaned:
            return False

        reserve = getattr(session, "reserve_turn", None)
        if callable(reserve):
            if not reserve():
                return False
            reserved = True
        else:
            if getattr(session, "is_busy", False):
                return False
            reserved = False

        _cancel_settle()
        # Keep window open via the thread-safe event queue (never unlocked request_restore()).
        controller.emit(
            UIEvent(
                BaymaxState.THINKING,
                subtitle="Thinking",
                clear_chest_screen=True,
                restore_manual=True,
            )
        )

        def _worker() -> None:
            try:
                outcome = session.run_user_turn(
                    cleaned,
                    speak_fn=speak_fn,
                    auto_idle=False,
                    keep_open=True,
                    _reserved=reserved,
                )
            except ConnectionError:
                controller.emit(
                    UIEvent(
                        BaymaxState.ERROR,
                        subtitle="Gagal terhubung ke Ollama. Pastikan Ollama berjalan.",
                    )
                )
                return
            except Exception as exc:
                controller.emit(
                    UIEvent(
                        BaymaxState.ERROR,
                        subtitle=f"Error: {exc}",
                    )
                )
                return

            if outcome.pending_action in {"minimize", "shutdown"} or not outcome.reply:
                return

            # Capture exact event sequence so any newer voice wake, error, or typed message cancels settle.
            expected_seq = controller.event_seq

            def _settle_to_idle() -> None:
                if getattr(session, "is_busy", False):
                    return
                controller.emit_if_unchanged(
                    expected_seq,
                    UIEvent(
                        BaymaxState.IDLE,
                        subtitle=outcome.reply,
                        clear_chest_screen=True,
                        restore_manual=True,
                    ),
                )

            with timer_lock:
                timer = threading.Timer(max(0.05, float(settle_delay_s)), _settle_to_idle)
                timer.daemon = True
                settle_timer[0] = timer
                timer.start()

        try:
            thread = threading.Thread(target=_worker, daemon=True)
            thread.start()
        except Exception:
            if reserved and callable(getattr(session, "release_reservation", None)):
                session.release_reservation()
            return False
        return True

    return _submit


class Baymax3DWindowApp:
    """Native desktop window hosting the offline 3D Baymax WebView2 scene."""

    def __init__(
        self,
        controller: OverlayController,
        *,
        title: str = "Baymax",
        on_close: Callable[[], None] | None = None,
        on_user_message: Callable[[str], bool] | None = None,
        is_chat_busy: Callable[[], bool] | None = None,
        bridge: Any | None = None,
        asset_dir: Path = WEB_DIR,
        raise_fn: Callable[[Any, str], None] = _win32_raise_window,
        minimize_win_fn: Callable[[Any, str], None] = _win32_minimize_window,
    ) -> None:
        self.controller = controller
        self.title = title
        self.on_close = on_close
        self.on_user_message = on_user_message
        self.is_chat_busy = is_chat_busy
        self.bridge = bridge
        self.asset_dir = Path(asset_dir)
        self._raise_fn = raise_fn
        self._minimize_win_fn = minimize_win_fn

        self._lock = threading.Lock()
        self._stop_poll = threading.Event()
        self._loaded = threading.Event()
        self._is_minimized: bool = not controller.show_idle
        self._is_fullscreen: bool = bool(controller.show_idle)
        self._programmatic_depth: int = 0
        self._ignore_os_events_until: float = 0.0
        self._last_snapshot: dict[str, object] | None = None
        self._last_paused: bool | None = None
        self._destroyed: bool = False

    def _begin_programmatic(self) -> None:
        self._programmatic_depth += 1
        self._ignore_os_events_until = time.monotonic() + _OS_EVENT_DEBOUNCE_S

    def _end_programmatic(self) -> None:
        self._programmatic_depth = max(0, self._programmatic_depth - 1)
        self._ignore_os_events_until = time.monotonic() + _OS_EVENT_DEBOUNCE_S

    def _in_programmatic_transition(self) -> bool:
        return self._programmatic_depth > 0 or time.monotonic() < self._ignore_os_events_until

    def _read_native_fullscreen(self, window: Any) -> bool:
        native = getattr(window, "native", None)
        if native is not None and hasattr(native, "is_fullscreen"):
            return bool(native.is_fullscreen)
        return self._is_fullscreen

    def _handle_os_minimized(self) -> None:
        if self._in_programmatic_transition():
            return
        with self._lock:
            self._is_minimized = True
            self.controller.request_minimize()

    def _handle_os_restored(self) -> None:
        if self._in_programmatic_transition():
            return
        with self._lock:
            self._is_minimized = False
            self.controller.request_restore()

    def _handle_os_maximized(self) -> None:
        """WinForms emits 'maximized' (not 'restored') when restoring an OS-minimized fullscreen window."""
        if self._in_programmatic_transition():
            return
        with self._lock:
            if self._is_minimized:
                self._is_minimized = False
                self.controller.request_restore()

    def _handle_os_closing(self) -> None:
        self._stop_poll.set()
        with self._lock:
            self.controller.request_shutdown()
        if self.on_close is not None:
            self.on_close()

    def _safe_eval_js(self, window: Any, script: str) -> Any:
        try:
            return window.evaluate_js(script)
        except Exception:
            return None

    def _set_renderer_paused(self, window: Any, paused: bool) -> None:
        if self._last_paused is paused:
            return
        flag = "true" if paused else "false"
        ok = self._safe_eval_js(
            window,
            f"(window.baymaxUI ? (window.baymaxUI.setPaused({flag}), true) : false)",
        )
        if ok:
            self._last_paused = paused

    def _sync_once(self, window: Any, now: float | None = None) -> bool:
        """Process queued controller state and synchronize window + JS scene once.

        Returns False once shutdown has been executed.
        """
        with self._lock:
            self.controller.drain(now=now)
            self.controller.tick(now=now)
            shutdown = self.controller.shutdown_requested
            target_visible = self.controller.visible
            snapshot = self.controller.to_snapshot()
            snapshot["can_chat"] = self.on_user_message is not None
            snapshot["chat_busy"] = (
                bool(self.is_chat_busy()) if self.is_chat_busy is not None else False
            )
            if self.bridge is not None and getattr(self.bridge, "port", 0):
                snapshot["bridge_ws_url"] = self.bridge.ws_url
            self._is_fullscreen = self._read_native_fullscreen(window)
            action = compute_window_action(
                target_visible=target_visible,
                is_minimized=self._is_minimized,
                is_fullscreen=self._is_fullscreen,
            )

        if shutdown:
            if not self._destroyed:
                self._destroyed = True
                try:
                    window.destroy()
                except Exception:
                    pass
            return False

        if action == "restore_fullscreen":
            self._begin_programmatic()
            try:
                was_minimized = self._is_minimized
                if was_minimized:
                    window.restore()
                # Raise/restore BEFORE toggle_fullscreen so SW_RESTORE never un-maximizes fullscreen.
                self._raise_fn(window, self.title)
                if not self._read_native_fullscreen(window):
                    window.toggle_fullscreen()
                with self._lock:
                    self._is_minimized = False
                    self._is_fullscreen = True
            finally:
                self._end_programmatic()
        elif action == "minimize":
            self._set_renderer_paused(window, True)
            self._begin_programmatic()
            try:
                if self._read_native_fullscreen(window):
                    window.toggle_fullscreen()
                window.minimize()
                self._minimize_win_fn(window, self.title)
                with self._lock:
                    self._is_minimized = True
                    self._is_fullscreen = False
            finally:
                self._end_programmatic()

        # Always keep renderer pause state synchronized (including OS-initiated Win+D minimize).
        desired_paused = (not target_visible) or self._is_minimized
        self._set_renderer_paused(window, desired_paused)

        if snapshot != self._last_snapshot:
            payload = json.dumps(snapshot, ensure_ascii=False)
            ok = self._safe_eval_js(
                window,
                f"(window.baymaxUI ? (window.baymaxUI.applyState({payload}), true) : false)",
            )
            if ok:
                self._last_snapshot = snapshot

        return True

    def _poll_loop(self, window: Any) -> None:
        self._loaded.wait(timeout=5.0)
        if not self.controller.show_idle:
            self._set_renderer_paused(window, True)
        while not self._stop_poll.is_set():
            if not self._sync_once(window):
                break
            self._stop_poll.wait(_POLL_INTERVAL_S)

    def run(self) -> None:
        webview = ensure_ui3d_available()

        bridge_url = (
            self.bridge.ws_url
            if self.bridge is not None and getattr(self.bridge, "port", 0)
            else None
        )
        api = BaymaxJsApi(
            self.controller,
            on_close=self.on_close,
            on_send_message=self.on_user_message,
            is_chat_busy=self.is_chat_busy,
            bridge_ws_url=bridge_url,
            lock=self._lock,
        )
        server = WebAssetServer(self.asset_dir)
        url = server.start()
        if bridge_url:
            url = f"{url}?ws={bridge_url}"
        try:
            window = webview.create_window(
                self.title,
                url=url,
                js_api=api,
                width=1280,
                height=720,
                fullscreen=bool(self.controller.show_idle),
                minimized=not self.controller.show_idle,
                background_color="#F4F6F9",
            )
            window.events.loaded += lambda: self._loaded.set()
            window.events.minimized += self._handle_os_minimized
            window.events.restored += self._handle_os_restored
            if hasattr(window.events, "maximized"):
                window.events.maximized += self._handle_os_maximized
            window.events.closing += self._handle_os_closing

            webview.start(self._poll_loop, window, gui="edgechromium" if sys.platform == "win32" else None)
        finally:
            self._stop_poll.set()
            server.stop()
            if self.on_close is not None:
                self.on_close()


def _build_demo_steps() -> list[tuple[float, UIEvent]]:
    sample_entries = (
        HealthLogEntry("2026-12-29T18:10:00+00:00", "Mild tension headache after long coding session.", 3),
        HealthLogEntry("2026-12-28T21:30:00+00:00", "Right shoulder soreness after workout.", 5),
        HealthLogEntry("2026-12-27T09:15:00+00:00", "Sharp lower back pain when bending down.", 7),
        HealthLogEntry("2026-12-26T14:40:00+00:00", "Light fatigue, hydrated and rested.", 1),
        HealthLogEntry("2026-12-25T20:05:00+00:00", "Dry cough in the evening.", 2),
        HealthLogEntry("2026-12-24T08:00:00+00:00", "Morning check-in, feeling well rested.", 0),
    )
    return [
        (0.8, UIEvent(BaymaxState.LISTENING, subtitle="Listening for your voice...", summon=True)),
        (
            2.2,
            UIEvent(
                BaymaxState.THINKING,
                subtitle="Thinking quietly (chest stays clear during normal questions)...",
                clear_chest_screen=True,
            ),
        ),
        (
            3.2,
            UIEvent(
                BaymaxState.SPEAKING,
                subtitle="Hello. I am Baymax, your personal healthcare companion.",
                gesture="wave",
                clear_chest_screen=True,
            ),
        ),
        (2.6, UIEvent(BaymaxState.LOOKING, subtitle="Scanning... please stay still.")),
        (
            3.6,
            UIEvent(
                BaymaxState.SPEAKING,
                subtitle=(
                    "Kurang tidur dapat membuat sistem saraf lelah dan memicu sakit kepala ringan. "
                    "Istirahat cukup dan konsultasikan ke dokter jika keluhan sering berulang."
                ),
                gesture="explain",
                chest_screen={
                    "mode": "summary",
                    "title": "Pusing Saat Kurang Tidur",
                    "points": [
                        "Kelelahan sistem saraf dan dehidrasi ringan",
                        "Cukup istirahat dan minum air putih",
                        "Konsultasikan ke dokter jika berlanjut",
                    ],
                },
            ),
        ),
        (
            3.2,
            UIEvent(
                BaymaxState.SPEAKING,
                subtitle="Saya mengerti rasa pusing ini tidak nyaman. Mari istirahat sebentar.",
                gesture="comfort",
                clear_chest_screen=True,
            ),
        ),
        (
            3.2,
            UIEvent(
                BaymaxState.SPEAKING,
                subtitle="On a scale of one to ten, how would you rate your pain?",
                gesture="curious",
                chest_screen={"mode": "pain_scale", "pain_scale": 4},
            ),
        ),
        (
            3.2,
            UIEvent(
                BaymaxState.SPEAKING,
                subtitle="Your calculated BMI is 21.97 kilograms per square meter.",
                gesture="nod",
                chest_screen={"mode": "bmi", "bmi": 21.97, "unit": "kg/m^2"},
            ),
        ),
        (
            2.4,
            UIEvent(
                BaymaxState.THINKING,
                subtitle="Loading health history...",
                health_logs_loading=True,
                clear_chest_screen=True,
            ),
        ),
        (
            1.6,
            UIEvent(
                BaymaxState.SPEAKING,
                subtitle="Here are your 6 most recent health notes.",
                gesture="calm",
                health_logs=sample_entries,
            ),
        ),
        (4.5, UIEvent(BaymaxState.IDLE, subtitle="Health history stays open until dismissed.")),
        (
            2.4,
            UIEvent(
                BaymaxState.SPEAKING,
                subtitle="Showing empty health history state.",
                gesture="calm",
                health_logs=(),
            ),
        ),
        (2.4, UIEvent(BaymaxState.ERROR, subtitle="Camera unavailable right now.", close_health_logs=True)),
        (3.0, UIEvent(BaymaxState.IDLE, subtitle="Returning to standby.")),
    ]


def _run_demo_sequence(
    controller: OverlayController,
    stop_event: threading.Event,
    *,
    stay_open: bool,
) -> None:
    for delay, event in _build_demo_steps():
        if stop_event.wait(delay):
            return
        controller.emit(event)

    if stay_open:
        while not stop_event.wait(0.5):
            pass


def parse_demo_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Preview the 3D Baymax desktop window")
    parser.add_argument(
        "--demo",
        action="store_true",
        help="Cycle through all Baymax 3D states and Health History views",
    )
    parser.add_argument(
        "--stay-open",
        action="store_true",
        help="Keep the 3D Baymax window visible during IDLE instead of auto-minimizing",
    )
    parser.add_argument(
        "--hide-delay",
        type=float,
        default=3.0,
        help="Seconds before auto-minimizing after returning to IDLE (default: 3.0)",
    )
    parser.add_argument(
        "--speak",
        action="store_true",
        help="Read replies aloud in standalone 3D chat mode using BaymaxTTS (EN + ID)",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> None:
    args = parse_demo_args(argv)
    show_idle = bool(args.stay_open or not args.demo)
    controller = OverlayController(hide_delay_s=args.hide_delay, show_idle=show_idle)
    stop_event = threading.Event()
    on_user_message: Callable[[str], bool] | None = None
    is_chat_busy: Callable[[], bool] | None = None

    bridge = None
    if args.demo:
        worker = threading.Thread(
            target=_run_demo_sequence,
            args=(controller, stop_event),
            kwargs={"stay_open": args.stay_open},
            daemon=True,
        )
        worker.start()
    else:
        from baymax.bridge import StateBridge
        from baymax.rag import MedicalRAG
        from baymax.session import BaymaxSession
        from baymax.sfx import BaymaxSFXMixer

        bridge = StateBridge(host="127.0.0.1", port=0)
        bridge.start()
        sfx = BaymaxSFXMixer()
        bridge.subscribe(lambda payload: sfx.play(payload.get("sfx")))

        speak_fn = None
        if args.speak:
            from baymax.tts import BaymaxTTS

            tts = BaymaxTTS()
            speak_fn = lambda text: tts.speak(text, on_rms=bridge.emit_rms)

        session = BaymaxSession(
            controller=controller,
            bridge=bridge,
            rag=MedicalRAG(),
            transition_dwell_s=1.4,
            vision_enabled=True,
        )
        on_user_message = create_interactive_chat_handler(
            session, controller, speak_fn=speak_fn
        )
        is_chat_busy = lambda: session.is_busy

    app = Baymax3DWindowApp(
        controller,
        bridge=bridge,
        on_close=stop_event.set,
        on_user_message=on_user_message,
        is_chat_busy=is_chat_busy,
    )
    try:
        app.run()
    finally:
        stop_event.set()
        if bridge is not None:
            bridge.stop()


if __name__ == "__main__":
    main()
