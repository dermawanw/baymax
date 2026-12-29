from __future__ import annotations

import argparse
from collections.abc import Callable
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import sys
import threading
import time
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


def _win32_find_hwnd(title: str) -> int:
    if sys.platform != "win32":
        return 0
    try:
        import ctypes
        from ctypes import wintypes

        user32 = ctypes.WinDLL("user32", use_last_error=True)
        user32.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
        user32.FindWindowW.restype = wintypes.HWND
        return int(user32.FindWindowW(None, title) or 0)
    except Exception:
        return 0


def _win32_raise_window(title: str) -> None:
    """Bring a restored Baymax window cleanly to the front on Windows without sticking topmost."""
    hwnd = _win32_find_hwnd(title)
    if not hwnd:
        return
    try:
        import ctypes
        from ctypes import wintypes

        user32 = ctypes.WinDLL("user32", use_last_error=True)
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

        sw_restore = 9
        hwnd_topmost = -1
        hwnd_notopmost = -2
        flags = 0x0001 | 0x0002 | 0x0040  # SWP_NOSIZE | SWP_NOMOVE | SWP_SHOWWINDOW

        user32.ShowWindow(hwnd, sw_restore)
        user32.SetWindowPos(hwnd, hwnd_topmost, 0, 0, 0, 0, flags)
        user32.SetWindowPos(hwnd, hwnd_notopmost, 0, 0, 0, 0, flags)
        user32.SetForegroundWindow(hwnd)
    except Exception:
        pass


def _win32_minimize_window(title: str) -> None:
    hwnd = _win32_find_hwnd(title)
    if not hwnd:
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
                if "\\" in decoded:
                    self.send_error(HTTPStatus.FORBIDDEN, "Forbidden")
                    return

                parts = [p for p in decoded.split("/") if p]
                if any(part in {".", ".."} for part in parts):
                    self.send_error(HTTPStatus.FORBIDDEN, "Forbidden")
                    return

                rel = Path(*parts) if parts else Path("index.html")
                candidate = (root_dir / rel).resolve()
                try:
                    candidate.relative_to(root_dir)
                except ValueError:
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
        lock: threading.Lock | None = None,
    ) -> None:
        self.controller = controller
        self.on_close = on_close
        self.on_action = on_action
        self._lock = lock or threading.Lock()

    def get_initial_state(self) -> dict[str, object]:
        with self._lock:
            return self.controller.to_snapshot()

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


class Baymax3DWindowApp:
    """Native desktop window hosting the offline 3D Baymax WebView2 scene."""

    def __init__(
        self,
        controller: OverlayController,
        *,
        title: str = "Baymax",
        on_close: Callable[[], None] | None = None,
        asset_dir: Path = WEB_DIR,
        raise_fn: Callable[[str], None] = _win32_raise_window,
        minimize_win_fn: Callable[[str], None] = _win32_minimize_window,
    ) -> None:
        self.controller = controller
        self.title = title
        self.on_close = on_close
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

    def _handle_os_minimized(self) -> None:
        if self._in_programmatic_transition():
            return
        with self._lock:
            self._is_minimized = True
            self._is_fullscreen = False
            self.controller.request_minimize()

    def _handle_os_restored(self) -> None:
        if self._in_programmatic_transition():
            return
        with self._lock:
            self._is_minimized = False
            self.controller.request_restore()

    def _handle_os_closing(self) -> None:
        self._stop_poll.set()
        with self._lock:
            self.controller.request_shutdown()
        if self.on_close is not None:
            self.on_close()

    def _safe_eval_js(self, window, script: str) -> None:
        try:
            window.evaluate_js(script)
        except Exception:
            pass

    def _set_renderer_paused(self, window, paused: bool) -> None:
        if self._last_paused is paused:
            return
        flag = "true" if paused else "false"
        self._safe_eval_js(window, f"window.baymaxUI && window.baymaxUI.setPaused({flag})")
        self._last_paused = paused

    def _sync_once(self, window, now: float | None = None) -> bool:
        """Process queued controller state and synchronize window + JS scene once.

        Returns False once shutdown has been executed.
        """
        with self._lock:
            self.controller.drain(now=now)
            self.controller.tick(now=now)
            shutdown = self.controller.shutdown_requested
            target_visible = self.controller.visible
            snapshot = self.controller.to_snapshot()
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
                if self._is_minimized:
                    window.restore()
                if not self._is_fullscreen:
                    window.toggle_fullscreen()
                self._raise_fn(self.title)
                with self._lock:
                    self._is_minimized = False
                    self._is_fullscreen = True
            finally:
                self._end_programmatic()
            self._set_renderer_paused(window, False)
        elif action == "minimize":
            self._set_renderer_paused(window, True)
            self._begin_programmatic()
            try:
                if self._is_fullscreen:
                    window.toggle_fullscreen()
                window.minimize()
                self._minimize_win_fn(self.title)
                with self._lock:
                    self._is_minimized = True
                    self._is_fullscreen = False
            finally:
                self._end_programmatic()

        if snapshot != self._last_snapshot:
            payload = json.dumps(snapshot, ensure_ascii=False)
            self._safe_eval_js(window, f"window.baymaxUI && window.baymaxUI.applyState({payload})")
            self._last_snapshot = snapshot

        return True

    def _poll_loop(self, window) -> None:
        # Wait briefly for web page DOM/JS initialization before pushing snapshots.
        self._loaded.wait(timeout=5.0)
        if not self.controller.show_idle:
            self._set_renderer_paused(window, True)
        while not self._stop_poll.is_set():
            if not self._sync_once(window):
                break
            self._stop_poll.wait(_POLL_INTERVAL_S)

    def run(self) -> None:
        try:
            import webview
        except ImportError as exc:
            raise RuntimeError(
                "3D Baymax window requires 'pywebview'. Run 'uv sync' to install the ui3d "
                "dependency group, or launch with '--ui-mode 2d' for the lightweight Tkinter overlay."
            ) from exc

        api = BaymaxJsApi(self.controller, on_close=self.on_close, lock=self._lock)
        server = WebAssetServer(self.asset_dir)
        url = server.start()
        try:
            window = webview.create_window(
                self.title,
                url=url,
                js_api=api,
                width=1280,
                height=720,
                fullscreen=bool(self.controller.show_idle),
                minimized=not self.controller.show_idle,
                background_color="#F3F5F8",
            )
            window.events.loaded += lambda: self._loaded.set()
            window.events.minimized += self._handle_os_minimized
            window.events.restored += self._handle_os_restored
            window.events.closing += self._handle_os_closing

            webview.start(self._poll_loop, window, gui="edgechromium" if sys.platform == "win32" else None)
        finally:
            self._stop_poll.set()
            server.stop()
            if self.on_close is not None:
                self.on_close()


def _run_demo_sequence(
    controller: OverlayController,
    stop_event: threading.Event,
    *,
    stay_open: bool,
) -> None:
    sample_entries = (
        HealthLogEntry("2026-12-29T18:10:00+00:00", "Mild tension headache after long coding session.", 3),
        HealthLogEntry("2026-12-28T21:30:00+00:00", "Right shoulder soreness after workout.", 5),
        HealthLogEntry("2026-12-27T09:15:00+00:00", "Sharp lower back pain when bending down.", 7),
        HealthLogEntry("2026-12-26T14:40:00+00:00", "Light fatigue, hydrated and rested.", 1),
        HealthLogEntry("2026-12-25T20:05:00+00:00", "Dry cough in the evening.", 2),
        HealthLogEntry("2026-12-24T08:00:00+00:00", "Morning check-in, feeling well rested.", 0),
    )
    steps: list[tuple[float, UIEvent]] = [
        (0.8, UIEvent(BaymaxState.LISTENING, subtitle="Listening for your voice...", summon=True)),
        (2.8, UIEvent(BaymaxState.LOOKING, subtitle="Looking through your camera...")),
        (2.8, UIEvent(BaymaxState.THINKING, subtitle="Thinking about your symptoms...")),
        (2.8, UIEvent(BaymaxState.SPEAKING, subtitle="Hello. I am Baymax, your personal healthcare companion.")),
        (
            3.2,
            UIEvent(
                BaymaxState.THINKING,
                subtitle="Loading health history...",
                health_logs_loading=True,
            ),
        ),
        (
            1.6,
            UIEvent(
                BaymaxState.SPEAKING,
                subtitle="Here are your 6 most recent health notes.",
                health_logs=sample_entries,
            ),
        ),
        (5.5, UIEvent(BaymaxState.IDLE, subtitle="Health history stays open until dismissed.")),
        (3.0, UIEvent(BaymaxState.SPEAKING, subtitle="Showing empty health history state.", health_logs=())),
        (2.4, UIEvent(BaymaxState.ERROR, subtitle="Camera unavailable right now.", close_health_logs=True)),
        (3.2, UIEvent(BaymaxState.IDLE, subtitle="Returning to standby.")),
    ]

    for delay, event in steps:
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
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> None:
    args = parse_demo_args(argv)
    show_idle = bool(args.stay_open or not args.demo)
    controller = OverlayController(hide_delay_s=args.hide_delay, show_idle=show_idle)
    stop_event = threading.Event()

    if args.demo:
        worker = threading.Thread(
            target=_run_demo_sequence,
            args=(controller, stop_event),
            kwargs={"stay_open": args.stay_open},
            daemon=True,
        )
        worker.start()

    app = Baymax3DWindowApp(controller, on_close=stop_event.set)
    try:
        app.run()
    finally:
        stop_event.set()


if __name__ == "__main__":
    main()
