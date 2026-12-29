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

    app = Baymax3DWindowApp(ctrl, raise_fn=lambda _t: None, minimize_win_fn=lambda _t: None)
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
