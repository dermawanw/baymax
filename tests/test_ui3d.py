import builtins
import json
import urllib.error
import urllib.request
import pytest
from baymax.state import BaymaxState, HealthLogEntry, OverlayController, UIEvent
from baymax.ui3d import (
    Baymax3DWindowApp,
    BaymaxJsApi,
    WebAssetServer,
    compute_window_action,
)


def test_compute_window_action_covers_summon_minimize_and_noop_states():
    assert compute_window_action(target_visible=True, is_minimized=True, is_fullscreen=False) == "restore_fullscreen"
    assert compute_window_action(target_visible=True, is_minimized=False, is_fullscreen=False) == "restore_fullscreen"
    assert compute_window_action(target_visible=True, is_minimized=False, is_fullscreen=True) is None
    assert compute_window_action(target_visible=False, is_minimized=False, is_fullscreen=True) == "minimize"
    assert compute_window_action(target_visible=False, is_minimized=False, is_fullscreen=False) == "minimize"
    assert compute_window_action(target_visible=False, is_minimized=True, is_fullscreen=False) is None


def test_web_asset_server_serves_files_with_mime_types_and_blocks_traversal(tmp_path):
    web_root = tmp_path / "web"
    web_root.mkdir()
    (tmp_path / "secret.txt").write_text("TOP_SECRET", encoding="utf-8")
    (web_root / "index.html").write_text("<html><body>Baymax</body></html>", encoding="utf-8")
    (web_root / "app.js").write_text("console.log('ok');", encoding="utf-8")
    (web_root / "baymax.glb").write_bytes(b"glTF\x02\x00\x00\x00")

    with WebAssetServer(root_dir=web_root) as url:
        assert url.startswith("http://127.0.0.1:")
        base = url.rsplit("/", 1)[0]

        with urllib.request.urlopen(f"{base}/index.html") as resp:
            assert resp.status == 200
            assert "text/html" in resp.headers.get("Content-Type", "")
            assert resp.headers.get("Cache-Control") == "no-store"
            assert b"Baymax" in resp.read()

        with urllib.request.urlopen(f"{base}/app.js") as resp:
            assert "javascript" in resp.headers.get("Content-Type", "")

        with urllib.request.urlopen(f"{base}/baymax.glb") as resp:
            assert resp.headers.get("Content-Type", "").startswith("model/gltf-binary")
            assert resp.read().startswith(b"glTF")

        for bad_path in ("/../secret.txt", "/..%2Fsecret.txt", "/%2e%2e/secret.txt", "/missing.file"):
            with pytest.raises(urllib.error.HTTPError) as exc_info:
                urllib.request.urlopen(f"{base}{bad_path}")
            assert exc_info.value.code in {403, 404}


def test_baymax_js_api_drives_controller_and_uses_deferred_panel_dismiss():
    ctrl = OverlayController(hide_delay_s=3.0, show_idle=False)
    entry = HealthLogEntry("2026-12-29T10:00:00+00:00", "Mild headache", 3)
    ctrl.emit(UIEvent(BaymaxState.THINKING, health_logs=(entry,)))
    ctrl.drain(now=1.0)
    ctrl.emit(UIEvent(BaymaxState.IDLE))
    ctrl.drain(now=2.0)

    closed_called = []
    actions = []
    api = BaymaxJsApi(
        ctrl,
        on_close=lambda: closed_called.append(True),
        on_action=actions.append,
    )

    initial = api.get_initial_state()
    assert initial["state"] == "idle"
    assert initial["health_panel_open"] is True
    assert initial["health_logs"][0]["note"] == "Mild headache"

    api.close_health_panel()
    assert ctrl.health_panel_open is False
    assert ctrl.visible is True
    assert ctrl.hide_deadline is not None
    assert "close_health_panel" in actions

    api.minimize()
    assert ctrl.visible is False
    assert ctrl.suppressed is True
    assert "minimize" in actions

    api.quit()
    assert ctrl.shutdown_requested is True
    assert closed_called == [True]
    assert "quit" in actions


def test_sync_cycle_and_debounce_prevent_recursive_os_event_loops():
    ctrl = OverlayController(hide_delay_s=3.0, show_idle=False)
    calls = []

    class _FakeWindow:
        def evaluate_js(self, script: str):
            calls.append(("js", script))
            return True

        def restore(self):
            calls.append(("restore", None))
            # Simulate OS echoing restored callback during programmatic restore.
            app._handle_os_restored()

        def minimize(self):
            calls.append(("minimize", None))
            # Simulate OS echoing minimized callback during programmatic minimize.
            app._handle_os_minimized()

        def toggle_fullscreen(self):
            calls.append(("toggle_fullscreen", None))

        def destroy(self):
            calls.append(("destroy", None))

    app = Baymax3DWindowApp(ctrl, raise_fn=lambda _w, _t: None, minimize_win_fn=lambda _w, _t: None)
    win = _FakeWindow()
    # Initial state: minimized & hidden.
    app._is_minimized = True
    app._is_fullscreen = False

    # Summon -> restores fullscreen, unpauses renderer, pushes snapshot, does NOT set manual_open.
    ctrl.emit(UIEvent(BaymaxState.LISTENING, subtitle="Listening", summon=True))
    app._sync_once(win, now=10.0)
    assert app._is_minimized is False
    assert app._is_fullscreen is True
    assert ctrl.manual_open is False
    assert any(kind == "restore" for kind, _ in calls)
    assert any(kind == "js" and "setPaused(false)" in arg for kind, arg in calls)
    assert any(kind == "js" and "applyState(" in arg for kind, arg in calls)

    # Second identical sync does not spam duplicate JS state pushes.
    prev_len = len(calls)
    app._sync_once(win, now=10.1)
    assert len(calls) == prev_len

    # Voice minimize -> pauses renderer, exits fullscreen, minimizes, does NOT bounce.
    ctrl.emit(UIEvent(BaymaxState.IDLE, minimize_window=True))
    app._sync_once(win, now=11.0)
    assert app._is_minimized is True
    assert app._is_fullscreen is False
    assert any(kind == "js" and "setPaused(true)" in arg for kind, arg in calls)
    assert any(kind == "minimize" for kind, _ in calls)

    # Shutdown destroys window cleanly.
    ctrl.emit(UIEvent(BaymaxState.IDLE, shutdown=True))
    app._sync_once(win, now=12.0)
    assert any(kind == "destroy" for kind, _ in calls)


def test_import_and_missing_pywebview_error_message(monkeypatch):
    ctrl = OverlayController(hide_delay_s=3.0, show_idle=False)
    app = Baymax3DWindowApp(ctrl)

    real_import = builtins.__import__

    def fake_import(name, *args, **kwargs):
        if name == "webview":
            raise ImportError("No module named 'webview'")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", fake_import)
    with pytest.raises(RuntimeError) as exc_info:
        app.run()
    msg = str(exc_info.value)
    assert "uv sync" in msg
    assert "--ui-mode 2d" in msg


def test_web_bundle_files_exist_and_contain_zero_external_urls_or_em_dashes():
    from baymax.ui3d import WEB_DIR

    required = [
        WEB_DIR / "index.html",
        WEB_DIR / "styles.css",
        WEB_DIR / "app.js",
        WEB_DIR / "vendor" / "three.module.min.js",
        WEB_DIR / "vendor" / "GLTFLoader.js",
        WEB_DIR / "vendor" / "LICENSE",
        WEB_DIR / "assets" / "baymax.glb",
    ]
    for path in required:
        assert path.is_file(), f"Missing web asset: {path}"
        assert path.stat().st_size > 0

    for rel in ("index.html", "styles.css", "app.js"):
        text = (WEB_DIR / rel).read_text(encoding="utf-8")
        assert "http://" not in text and "https://" not in text, f"External URL found in {rel}"
        assert "\u2014" not in text, f"Em dash found in {rel}"


def test_web_bundle_meets_accessibility_offline_gpu_and_clip_contracts():
    import re
    from baymax.ui3d import WEB_DIR

    html = (WEB_DIR / "index.html").read_text(encoding="utf-8")
    css = (WEB_DIR / "styles.css").read_text(encoding="utf-8")
    js = (WEB_DIR / "app.js").read_text(encoding="utf-8")

    # Semantic HTML5 landmarks and no zoom lock
    for marker in ('<html lang="en">', "<title>", "<header", "<main", "<aside", "<h1", "<button"):
        assert marker in html
    assert "user-scalable=no" not in html.lower()
    assert "maximum-scale=1" not in html.lower()

    # Accessibility & antislop CSS discipline (R-10 <= 1-2 backdrop-filter elements, R-32, R-39)
    assert ":focus-visible" in css
    assert "cursor: pointer" in css
    assert "prefers-reduced-motion" in css
    backdrop_matches = re.findall(r"(?<!-)\bbackdrop-filter\s*:", css)
    assert len(backdrop_matches) <= 2

    # Low-power GPU, bridge API, all 10 canon + 6 legacy state clips, 1024px chest, #F4F6F9 bg
    assert '"low-power"' in js or "'low-power'" in js
    assert "window.baymaxUI" in js
    for clip in (
        "Idle",
        "Wake",
        "Listening",
        "Scanning",
        "PainScale",
        "Speaking",
        "Empathy",
        "Confused",
        "LowBattery",
        "Deactivating",
        "Looking",
        "Thinking",
        "Error",
    ):
        assert clip in js, f"Missing clip mapping for {clip}"
    assert "CHEST_TEX_SIZE = 1024" in js
    assert "0xf4f6f9" in js.lower() or "#f4f6f9" in css.lower()
    assert "BODY_SCAN" in js and "PAIN_SCALE" in js and "MEDICAL_DATA" in js and "MEDIA_GUIDE" in js
    assert "WebSocket" in js
    assert "Escape" in js
    assert "No health logs recorded yet." in html
    assert "Loading health history..." in html
    assert "Loading 3D Baymax..." in html


def test_os_minimize_pauses_renderer_preserves_fullscreen_sync_and_handles_maximized_restore():
    ctrl = OverlayController(hide_delay_s=3.0, show_idle=True)
    calls = []

    class _FakeNative:
        is_fullscreen = True
        Handle = 12345

    class _FakeWindow:
        native = _FakeNative()

        def evaluate_js(self, script: str):
            calls.append(("js", script))
            return True

        def restore(self):
            calls.append(("restore", None))

        def minimize(self):
            calls.append(("minimize", None))

        def toggle_fullscreen(self):
            self.native.is_fullscreen = not self.native.is_fullscreen
            calls.append(("toggle_fullscreen", self.native.is_fullscreen))

        def destroy(self):
            calls.append(("destroy", None))

    raise_order = []

    def fake_raise(win, title):
        raise_order.append(("raise", win.native.is_fullscreen))

    app = Baymax3DWindowApp(ctrl, raise_fn=fake_raise, minimize_win_fn=lambda _w, _t: None)
    win = _FakeWindow()
    app._is_minimized = False
    app._is_fullscreen = True

    # Simulate user pressing Win+D / OS minimizing a fullscreen window.
    app._handle_os_minimized()
    app._sync_once(win, now=5.0)
    assert ctrl.visible is False
    assert any(k == "js" and "setPaused(true)" in s for k, s in calls)

    # Simulate user clicking taskbar icon (WinForms fires maximized when restoring from maximized fullscreen).
    calls.clear()
    app._handle_os_maximized()
    app._sync_once(win, now=6.0)
    assert ctrl.visible is True
    assert ctrl.manual_open is True
    assert win.native.is_fullscreen is True
    # Must NOT have toggled fullscreen OFF!
    assert not any(k == "toggle_fullscreen" and v is False for k, v in calls)
    assert any(k == "js" and "setPaused(false)" in s for k, s in calls)


def test_restore_fullscreen_raises_before_toggle_and_retries_js_until_baymax_ui_ready():
    ctrl = OverlayController(hide_delay_s=3.0, show_idle=False)
    order = []
    js_ready = {"ready": False}

    class _FakeNative:
        is_fullscreen = False
        Handle = 9999

    class _FakeWindow:
        native = _FakeNative()

        def evaluate_js(self, script: str):
            order.append(("js", script, js_ready["ready"]))
            return js_ready["ready"]

        def restore(self):
            order.append(("restore",))

        def toggle_fullscreen(self):
            self.native.is_fullscreen = not self.native.is_fullscreen
            order.append(("toggle_fullscreen", self.native.is_fullscreen))

        def minimize(self):
            order.append(("minimize",))

        def destroy(self):
            order.append(("destroy",))

    app = Baymax3DWindowApp(
        ctrl,
        raise_fn=lambda _w, _t: order.append(("raise",)),
        minimize_win_fn=lambda _w, _t: None,
    )
    win = _FakeWindow()
    app._is_minimized = True
    app._is_fullscreen = False

    # Cold start: window.baymaxUI not attached yet -> evaluate_js returns False -> must NOT cache!
    ctrl.emit(UIEvent(BaymaxState.LISTENING, subtitle="Listening", summon=True))
    app._sync_once(win, now=1.0)
    assert app._last_snapshot is None
    assert app._last_paused is None

    # Raise must happen before toggle_fullscreen (or never shrink maximized fullscreen).
    raise_idx = next(i for i, item in enumerate(order) if item == ("raise",))
    fs_idx = next(i for i, item in enumerate(order) if item == ("toggle_fullscreen", True))
    assert raise_idx < fs_idx

    # Once JS becomes ready, next tick retries and caches snapshot + unpaused state.
    js_ready["ready"] = True
    app._sync_once(win, now=1.1)
    assert app._last_snapshot is not None
    assert app._last_paused is False


def test_web_app_binds_curved_chest_screen_and_supports_all_backlit_modes():
    from baymax.ui3d import WEB_DIR, _build_demo_steps

    js = (WEB_DIR / "app.js").read_text(encoding="utf-8")
    assert "ChestScreen_Mesh" in js
    assert "CanvasTexture" in js
    for mode in ("pain_scale", "scan", "bmi", "wave", "error"):
        assert mode in js

    steps = _build_demo_steps()
    screens = [ev.chest_screen for _, ev in steps if ev.chest_screen is not None]
    assert any(s.get("mode") == "pain_scale" for s in screens)
    assert any(s.get("mode") == "bmi" for s in screens)

    # Defensive guards verified: minimized 0% GPU render guard, positive finite BMI check, and framing snap on pause.
    assert "if (uiState.windowPaused || !renderer" in js
    assert 'typeof screenCfg.bmi === "number"' in js
    assert "updateFraming(true);" in js


def test_baymax_js_api_send_message_validates_empty_and_dispatches_callback():
    ctrl = OverlayController(hide_delay_s=3.0, show_idle=True)

    api_readonly = BaymaxJsApi(ctrl)
    assert api_readonly.get_initial_state()["can_chat"] is False
    assert api_readonly.send_message("Halo") == {"accepted": False}

    received = []

    def handle_msg(text: str) -> bool:
        received.append(text)
        return True

    api_chat = BaymaxJsApi(ctrl, on_send_message=handle_msg)
    assert api_chat.get_initial_state()["can_chat"] is True
    assert api_chat.send_message("   ") == {"accepted": False}
    assert received == []
    assert api_chat.send_message("Kenapa kepala bisa pusing?") == {"accepted": True}
    assert received == ["Kenapa kepala bisa pusing?"]


def test_web_app_keeps_chest_blank_on_thinking_supports_summary_gestures_and_inline_chat():
    import re
    from baymax.ui3d import WEB_DIR, _build_demo_steps

    html = (WEB_DIR / "index.html").read_text(encoding="utf-8")
    css = (WEB_DIR / "styles.css").read_text(encoding="utf-8")
    js = (WEB_DIR / "app.js").read_text(encoding="utf-8")

    # Chest screen must NOT auto-activate scan during thinking or wave during listening.
    assert 'uiState.state === "looking" || uiState.state === "thinking"' not in js
    assert 'if (uiState.state === "listening") {\n    return { mode: "wave" };' not in js

    # Supports contextual summary/MEDICAL_DATA card, all 5 conversational gestures, one-shot transitions, and inline chat bridge.
    assert 'low === "summary"' in js or 'mode === "summary"' in js
    assert 'mode === "MEDICAL_DATA"' in js
    for clip in (
        "Gesture_Wave",
        "Gesture_Explain",
        "Gesture_Comfort",
        "Gesture_Nod",
        "Gesture_Curious",
    ):
        assert clip in js
    assert "THREE.LoopOnce" in js
    assert "send_message" in js

    # Accessible native inline chat form with antislop compliance (no em dashes, <=2 backdrop-filter, 44px controls).
    assert '<form class="chat-form" id="chat-form"' in html
    assert '<label for="chat-input"' in html
    assert '<input' in html and 'id="chat-input"' in html
    assert 'type="submit"' in html
    assert "\u2014" not in html and "\u2014" not in css and "\u2014" not in js
    assert len(re.findall(r"(?<!-)\bbackdrop-filter\s*:", css)) <= 2

    # Demo steps showcase contextual gestures and summary card alongside clean thinking.
    steps = _build_demo_steps()
    gestures = {ev.gesture for _, ev in steps if ev.gesture is not None}
    assert {"wave", "explain", "comfort"}.issubset(gestures)
    screens = [ev.chest_screen for _, ev in steps if ev.chest_screen is not None]
    assert any(s.get("mode") == "summary" for s in screens)


def test_interactive_chat_handler_settle_timer_never_overwrites_newer_voice_turn_or_races():
    import threading
    import time
    from baymax.session import BaymaxSession
    from baymax.ui3d import create_interactive_chat_handler

    ctrl = OverlayController(hide_delay_s=3.0, show_idle=False)
    entered = threading.Event()
    release = threading.Event()
    restore_calls = []

    orig_restore = ctrl.request_restore

    def fail_unlocked_restore(*args, **kwargs):
        restore_calls.append(True)
        return orig_restore(*args, **kwargs)

    ctrl.request_restore = fail_unlocked_restore

    def fake_turn(history, user_text, **kwargs):
        entered.set()
        release.wait(timeout=2.0)
        return "Jawaban selesai."

    session = BaymaxSession(controller=ctrl, turn_fn=fake_turn)
    submit = create_interactive_chat_handler(session, ctrl, settle_delay_s=0.12)

    # First submit reserves atomically; immediate duplicate submit MUST be rejected.
    assert submit("Pertanyaan pertama") is True
    assert submit("Pertanyaan duplikat") is False
    # Must restore via thread-safe event queue (not unlocked direct request_restore()).
    assert restore_calls == []

    assert entered.wait(timeout=1.0)
    ctrl.drain(now=1.0)
    assert ctrl.visible is True
    assert ctrl.manual_open is True

    release.set()
    # Wait briefly for worker to emit SPEAKING and schedule settle timer.
    deadline = time.monotonic() + 1.5
    while time.monotonic() < deadline:
        ctrl.drain(now=2.0)
        if ctrl.current_state is BaymaxState.SPEAKING:
            break
        time.sleep(0.01)
    assert ctrl.current_state is BaymaxState.SPEAKING

    # Voice wake word fires LISTENING before settle_delay_s expires!
    ctrl.emit(UIEvent(BaymaxState.LISTENING, subtitle="Listening", summon=True, clear_chest_screen=True))
    ctrl.drain(now=2.05)
    assert ctrl.current_state is BaymaxState.LISTENING

    # Wait past settle_delay_s (0.12s): timer MUST NOT overwrite LISTENING with stale IDLE!
    time.sleep(0.25)
    ctrl.drain(now=2.30)
    assert ctrl.current_state is BaymaxState.LISTENING
    assert ctrl.subtitle == "Listening"


def test_web_app_clamps_one_shot_gestures_and_guards_inflight_chat_submit():
    from baymax.ui3d import WEB_DIR

    js = (WEB_DIR / "app.js").read_text(encoding="utf-8")
    assert "nextAction.clampWhenFinished = true;" in js
    assert "chatSubmitInFlight" in js
    assert "chat_busy" in js




