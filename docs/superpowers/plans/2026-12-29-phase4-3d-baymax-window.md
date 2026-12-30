# Phase 4: 3D Baymax Separate Window & Blender Asset Pipeline Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace the default 2D corner overlay with a full-body 3D Baymax built and rigged in Blender 5.2.1 LTS, hosted in a separate offline `pywebview` + Three.js desktop window that runs quietly in the background while minimized and pops full screen when summoned.

**Architecture:** Extend `OverlayController` in `src/baymax/state.py` with turn-scoped minimize suppression, manual taskbar restore, deferred drawer hide, and JSON snapshots. Author and export a rigged 6-clip `baymax.glb` via Blender 5.2.1 LTS MCP, serve a 100% offline Three.js PBR studio and accessible clinical-vinyl HUD (`src/baymax/web/`) over a loopback-only stdlib HTTP server inside `src/baymax/ui3d.py`, and wire `--ui-mode 3d|2d` plus voice minimize commands into `src/baymax/voice.py` and `src/baymax/stt.py`.

**Tech Stack:** Python 3.12 (`uv`), Blender 5.2.1 LTS (`bpy` via MCP, glTF 2.0 `.glb`), `pywebview>=5.3` (Windows 11 Edge WebView2), vendored Three.js ESM (`three.module.min.js` + `GLTFLoader.js`), `pytest`.

**Spec:** `docs/superpowers/specs/2026-12-29-phase4-3d-baymax-window-design.md`

## Global Constraints

- Python `>=3.12,<3.13` managed by `uv`; isolate `pywebview>=5.3` inside `[dependency-groups] ui3d` so headless CI (`uv run --no-default-groups --group dev pytest -v`) passes without `pywebview`, a display, or open ports at import time.
- 100% offline runtime: zero external CDN links or network fetches in `src/baymax/web/`; local static server binds strictly to `127.0.0.1` on an ephemeral port.
- GPU/VRAM protection: WebGL uses `powerPreference: "low-power"` (preferring iGPU Radeon 890M to keep RTX 4060 VRAM free for Ollama `medgemma2:e4b`) and pauses `requestAnimationFrame` completely whenever minimized (`0%` rendering in background).
- Backward compatibility: all 69 existing tests pass unchanged; `--ui-mode 2d` continues launching Phase 3B's `src/baymax/ui.py` overlay.
- `antislop` DURING (`ENERGY 1 / RHYTHM 2 / MOTION 2`): warm minimalist clinical-vinyl palette (`#F3F5F8`/`#E5EAF1` studio, `#FFFFFF` drawer, `#1A1D21` / `#4A5568` ink, Calm Teal `#0F766E`, Warm Amber `#B45309`/`#92400E`, Coral-Red `#D9383A`/`#B91C1C`), WCAG AA >= 4.5:1 contrast, native `<button>` controls (>= 44x44px, `cursor: pointer`, visible `:focus-visible`), `backdrop-filter` limited to the single bottom status bar, `prefers-reduced-motion` + `Pause animation` toggle, Loading/Empty/Error states for both 3D scene and Health History drawer, and zero em dashes anywhere in UI copy.

## Review Focus

- **Sleep-related health utterances vs voice minimize:** Saying `"I can't go to sleep"`, `"I want to go to sleep"`, or `"Don't minimize"` must not trigger minimize, while `"Minimize"`, `"Minimize window"`, `"Hide Baymax"`, `"Step back"`, `"Baymax go to sleep"`, and exact `"Go to sleep"` must trigger it (pinned in Task 5 `tests/test_voice.py`).
- **Path traversal & MIME safety on local asset server:** Requesting `/../pyproject.toml` or encoded `/..%2Fpyproject.toml` from `WebAssetServer` must return `403`/`404` and never leak files outside `src/baymax/web/`, while `.glb` and `.js` serve with `model/gltf-binary`, `application/javascript`, and `Cache-Control: no-store` (pinned in Task 3 `tests/test_ui3d.py`).
- **Mid-turn manual minimize & `--show-idle` suppression:** Minimizing during `THINKING` or `SPEAKING` (even with `show_idle=True`) must keep `visible=False` across remaining in-flight events and turn-ending `IDLE`, waking only on the next `summon=True` turn or manual taskbar `request_restore()` (pinned in Task 1 `tests/test_state.py`).
- **Missing `pywebview` or missing/broken 3D asset fallback:** Importing `baymax.ui3d` works without `pywebview`; running `--ui` without `pywebview` produces a clear actionable message suggesting `uv sync` or `--ui-mode 2d`; missing `.glb` or WebGL error in the frontend renders the inline Baymax SVG fallback without breaking `Minimize`, `Quit`, or Health History (pinned in Tasks 3, 4, and 5).
- **Recursive window event loops & clean shutdown:** Programmatic minimize/restore transitions must not recursively invoke `request_minimize`/`request_restore`, and `shutdown=True` or window close must stop both the polling thread and `WebAssetServer` cleanly (pinned in Task 3 `tests/test_ui3d.py`).

---

### Task 1: Extend Pure-Python State Machine for 3D Window Lifecycle

**Files:**
- Modify: `src/baymax/state.py`
- Test: `tests/test_state.py`

**Interfaces:**
- Consumes: existing `BaymaxState`, `HealthLogEntry`, `UIEvent`, `OverlayController` in `src/baymax/state.py`.
- Produces:
  - `UIEvent(..., minimize_window: bool = False, summon: bool = False)`
  - `OverlayController.manual_open: bool`, `OverlayController.suppressed: bool`
  - `OverlayController.request_minimize(now: float | None = None) -> None`
  - `OverlayController.request_restore(now: float | None = None) -> None`
  - `OverlayController.dismiss_health_panel(now: float | None = None, *, defer_hide: bool = False) -> None`
  - `OverlayController.to_snapshot() -> dict[str, object]`

- [ ] **Step 1: Write failing tests in `tests/test_state.py`**

Add tests covering:
```python
def test_controller_manual_minimize_suppresses_in_flight_turn_until_next_summon_or_restore():
    ctrl = OverlayController(hide_delay_s=3.0, show_idle=True)
    ctrl.emit(UIEvent(BaymaxState.LISTENING, subtitle="Listening", summon=True))
    ctrl.drain(now=1.0)
    assert ctrl.visible is True

    ctrl.request_minimize(now=2.0)
    assert ctrl.visible is False
    assert ctrl.suppressed is True

    for state in (BaymaxState.THINKING, BaymaxState.LOOKING, BaymaxState.SPEAKING, BaymaxState.ERROR, BaymaxState.IDLE):
        ctrl.emit(UIEvent(state, subtitle=state.value))
        ctrl.drain(now=3.0)
        assert ctrl.visible is False
        assert ctrl.suppressed is True

    ctrl.emit(UIEvent(BaymaxState.LISTENING, subtitle="Listening", summon=True))
    ctrl.drain(now=10.0)
    assert ctrl.visible is True
    assert ctrl.suppressed is False


def test_controller_voice_minimize_and_manual_taskbar_restore_and_deferred_panel_dismiss():
    ctrl = OverlayController(hide_delay_s=3.0, show_idle=False)
    entry = HealthLogEntry("2026-12-29T10:00:00+00:00", "Mild fatigue", 2)

    ctrl.request_restore(now=1.0)
    assert ctrl.visible is True
    assert ctrl.manual_open is True
    assert ctrl.hide_deadline is None

    # Active voice turn clears manual_open so post-turn auto-minimize works again.
    ctrl.emit(UIEvent(BaymaxState.LISTENING, summon=True))
    ctrl.drain(now=2.0)
    assert ctrl.manual_open is False

    # Deferred health panel dismiss during IDLE schedules hide_deadline instead of instant hide.
    ctrl.emit(UIEvent(BaymaxState.THINKING, health_logs=(entry,)))
    ctrl.drain(now=3.0)
    ctrl.emit(UIEvent(BaymaxState.IDLE))
    ctrl.drain(now=4.0)
    ctrl.dismiss_health_panel(now=5.0, defer_hide=True)
    assert ctrl.health_panel_open is False
    assert ctrl.visible is True
    assert ctrl.hide_deadline == 8.0
    assert ctrl.tick(now=8.0) is True
    assert ctrl.visible is False

    # Voice minimize event hides immediately and suppresses until next summon.
    ctrl.emit(UIEvent(BaymaxState.LISTENING, summon=True))
    ctrl.drain(now=10.0)
    ctrl.emit(UIEvent(BaymaxState.IDLE, minimize_window=True))
    ctrl.drain(now=11.0)
    assert ctrl.visible is False
    assert ctrl.suppressed is True

    snap = ctrl.to_snapshot()
    assert snap["state"] == "idle"
    assert snap["visible"] is False
    assert snap["health_panel_open"] is False
    assert snap["health_logs"] == [
        {"timestamp": "2026-12-29T10:00:00+00:00", "note": "Mild fatigue", "pain_scale": 2}
    ]
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/test_state.py -v`
Expected: FAIL (`TypeError` on `UIEvent(..., summon=True)` / missing `request_minimize`).

- [ ] **Step 3: Implement state extensions in `src/baymax/state.py`**

Update `UIEvent` and `OverlayController`:
- Add `minimize_window: bool = False` and `summon: bool = False` to `UIEvent`.
- Initialize `self.manual_open: bool = False` and `self.suppressed: bool = False` on `OverlayController.__init__`.
- In `_apply_event(self, event: UIEvent, now: float)`:
  - Capture `prev_state = self.current_state` before updating `self.current_state` and `self.subtitle`.
  - If `event.minimize_window`: set `self.suppressed = True`, `self.manual_open = False`, `self.health_panel_open = False`, `self.health_logs_loading = False`, `self.hide_deadline = None`, `self.visible = False`, and return.
  - Wake trigger: if `event.summon` or (`event.state is BaymaxState.LISTENING` and `prev_state is BaymaxState.IDLE`): clear `self.suppressed = False`.
  - Apply health panel flags as before (`close_health_logs`, `health_logs_loading`, `health_logs_error`, `health_logs`).
  - If `self.suppressed`: keep `self.visible = False` and `self.hide_deadline = None` (state/panel data still updates quietly in background) and return.
  - If `self.current_state in {LISTENING, LOOKING, THINKING, SPEAKING}`: set `self.manual_open = False`, `self.visible = True`, `self.hide_deadline = None`.
  - For `IDLE`: if `self.show_idle or self.manual_open or self.health_panel_open`, keep `visible = True` and `hide_deadline = None`; otherwise schedule `hide_deadline = now + self.hide_delay_s` when `self.visible` is `True`.
- Add `request_minimize(self, now: float | None = None) -> None` (sets `suppressed = True`, `manual_open = False`, `health_panel_open = False`, `health_logs_loading = False`, `hide_deadline = None`, `visible = False`).
- Add `request_restore(self, now: float | None = None) -> None` (sets `suppressed = False`, `manual_open = True`, `visible = True`, `hide_deadline = None`).
- Extend `dismiss_health_panel(self, now: float | None = None, *, defer_hide: bool = False) -> None`: when `current_state is BaymaxState.IDLE`, if `self.show_idle or self.manual_open`, keep `visible = True` and `hide_deadline = None`; else if `defer_hide`: keep `visible = True` and set `hide_deadline = t + self.hide_delay_s`; else preserve Phase 3B instant hide (`visible = False`, `hide_deadline = None`).
- In `tick(self, now: float | None = None)`: preserve `self.visible = self.show_idle or self.manual_open or self.health_panel_open` when deadline expires (unless `self.suppressed`).
- Add `to_snapshot(self) -> dict[str, object]` returning `state`, `subtitle`, `visible`, `health_panel_open`, `health_logs_loading`, `health_logs` (list of `{"timestamp", "note", "pain_scale"}`), `health_logs_error`, `shutdown_requested`.

- [ ] **Step 4: Run tests to verify all pass**

Run: `uv run pytest tests/test_state.py -v`
Expected: PASS (all existing + new state tests green).

- [ ] **Step 5: Commit**

```powershell
git add src/baymax/state.py tests/test_state.py
git commit -m "feat(state): add 3D minimize suppression, taskbar restore, and snapshots"
```

---

### Task 2: Model, Rig, Animate, and Export 3D Baymax in Blender 5.2.1 LTS

**Files:**
- Create: `scripts/build_baymax_blender.py`
- Create: `assets/baymax.blend`
- Create: `src/baymax/web/assets/baymax.glb`
- Test: `tests/test_baymax_asset.py`

**Interfaces:**
- Produces:
  - `src/baymax/web/assets/baymax.glb`: valid glTF 2.0 binary (`<= 5 MB`) with rigged full-body clinical-vinyl Baymax grounded at `Z = 0` and 6 animation clips named exactly `Idle`, `Listening`, `Looking`, `Thinking`, `Speaking`, `Error`.
  - `assets/baymax.blend` and reproducible `scripts/build_baymax_blender.py`.

- [ ] **Step 1: Write failing asset validation tests in `tests/test_baymax_asset.py`**

Write pure-Python stdlib tests (`struct` + `json`, no third-party dependencies so CI runs them too) validating `src/baymax/web/assets/baymax.glb`:
```python
import json
from pathlib import Path
import struct

GLB_PATH = Path(__file__).resolve().parents[1] / "src" / "baymax" / "web" / "assets" / "baymax.glb"
EXPECTED_CLIPS = {"Idle", "Listening", "Looking", "Thinking", "Speaking", "Error"}


def _read_glb_json(path: Path) -> dict:
    raw = path.read_bytes()
    magic, version, length = struct.unpack_from("<4sII", raw, 0)
    assert magic == b"glTF"
    assert version == 2
    assert length == len(raw)
    chunk_len, chunk_type = struct.unpack_from("<II", raw, 12)
    assert chunk_type == 0x4E4F534A  # JSON
    return json.loads(raw[20 : 20 + chunk_len].decode("utf-8"))


def test_baymax_glb_exists_within_budget_and_contains_rig_and_all_state_clips():
    assert GLB_PATH.exists(), f"Missing 3D asset: {GLB_PATH}"
    size_bytes = GLB_PATH.stat().st_size
    assert 50_000 <= size_bytes <= 5_000_000

    gltf = _read_glb_json(GLB_PATH)
    assert len(gltf.get("meshes", [])) >= 1
    assert len(gltf.get("skins", [])) >= 1

    clip_names = {anim.get("name") for anim in gltf.get("animations", [])}
    assert EXPECTED_CLIPS.issubset(clip_names)

    # Verify Baymax stands upright and grounded near Y=0 (glTF is Y-up after Blender Z-up export).
    y_mins = [
        acc["min"][1]
        for acc in gltf.get("accessors", [])
        if acc.get("type") == "VEC3" and "min" in acc and "max" in acc
    ]
    assert y_mins
    assert -0.15 <= min(y_mins) <= 0.15
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/test_baymax_asset.py -v`
Expected: FAIL (`Missing 3D asset`).

- [ ] **Step 3: Write `scripts/build_baymax_blender.py` and run it in Blender 5.2.1 LTS via MCP**

Author a clean, self-contained `bpy` script that:
- Clears the default Blender scene cleanly.
- Models an iconic, smooth, inflatable clinical-vinyl full-body Baymax (height ~2.0m, feet grounded at `Z = 0`):
  - Rounded oblong head with subtle pillowy fullness, recessed glossy obsidian eyes (`Eye_L`, `Eye_R`) connected by a crisp horizontal dark eye-bridge bar (`Eye_Bridge`), plus eye-blink scale animation support.
  - Iconic pear-shaped inflatable torso (broad soft belly, gentle upper chest taper, subtle vinyl seam contours) with recessed circular chest access port and subtle Coral-Red (`#D9383A`) inner ring detail.
  - Smooth inflatable shoulders, upper arms, forearms, and rounded 4-fingered mittens; short sturdy rounded thighs, shins, and rounded flat-bottom feet grounded at `Z = 0`.
  - Principled BSDF materials looked up strictly by node type (`n.type == "BSDF_PRINCIPLED"`): soft satin vinyl white (`#F7F8FA`, roughness `0.34`, coat weight `0.25`, coat roughness `0.30`), obsidian glossy eyes (`#14171C`, roughness `0.12`), muted cool-grey port/seam trim (`#D2D8E0`), and Coral-Red port ring (`#D9383A`).
- Builds a clean Armature (`Root`, `Pelvis`, `Spine`, `Chest`, `Neck`, `Head`, `EyeBlink_L`, `EyeBlink_R`, `Shoulder_L/R`, `UpperArm_L/R`, `Forearm_L/R`, `Hand_L/R`, `Thigh_L/R`, `Shin_L/R`, `Foot_L/R`), binds meshes with clean bone weights (rigid bone parenting or clean vertex-group weights so inflatable limbs deform smoothly without pinching), and creates 6 seamless looping actions pushed to NLA tracks:
  - `Idle` (calm slow breathing + occasional eye blink, ~3.2s loop)
  - `Listening` (attentive slight forward lean + slight head tilt + soft open palms, ~2.4s loop)
  - `Looking` (upright posture + slow horizontal head scan left-to-right, ~2.8s loop)
  - `Thinking` (gentle head tilt + calm chin/forearm lift + subtle sway, ~3.0s loop)
  - `Speaking` (warm friendly welcoming arm gesture + steady breath + soft blinks, ~2.6s loop)
  - `Error` (empathetic gentle head shake + slightly lowered shoulders, ~2.4s loop)
- Saves `C:\Users\Mr.R\baymax\assets\baymax.blend` and exports `C:\Users\Mr.R\baymax\src\baymax\web\assets\baymax.glb` via `bpy.ops.export_scene.gltf(export_format='GLB', export_animations=True, export_nla_strips=True, export_apply=False, export_materials='EXPORT')`.
- Run the script via Blender MCP `execute_blender_code`, inspect the rendered character from front, three-quarter, side, and close-up angles via Blender MCP `look`, and refine proportions/materials/seams until Baymax looks unmistakably charming and clinical-vinyl!

- [ ] **Step 4: Run asset validation test to verify it passes**

Run: `uv run pytest tests/test_baymax_asset.py -v`
Expected: PASS (valid glTF 2.0 binary, within size budget, armature + meshes present, all 6 exact clip names exported, grounded at Y=0).

- [ ] **Step 5: Commit**

```powershell
git add scripts/build_baymax_blender.py assets/baymax.blend src/baymax/web/assets/baymax.glb tests/test_baymax_asset.py
git commit -m "feat(assets): build rigged 3D Baymax model and 6 state animations in Blender"
```

---

### Task 3: Add `ui3d` Dependency Group & Native `pywebview` Window Host (`src/baymax/ui3d.py`)

**Files:**
- Modify: `pyproject.toml`
- Create: `src/baymax/ui3d.py`
- Test: `tests/test_ui3d.py`

**Interfaces:**
- Consumes: `BaymaxState`, `HealthLogEntry`, `OverlayController`, `UIEvent` from `baymax.state`.
- Produces:
  - `WEB_DIR: Path` (`src/baymax/web`)
  - `compute_window_action(*, target_visible: bool, is_minimized: bool, is_fullscreen: bool) -> str | None` (`"restore_fullscreen"`, `"minimize"`, or `None`)
  - `WebAssetServer(root_dir: Path = WEB_DIR)` with `.start() -> str` (returns `http://127.0.0.1:<port>/index.html`), `.stop() -> None`, context manager support
  - `BaymaxJsApi(controller: OverlayController, *, on_close: Callable[[], None] | None = None, on_action: Callable[[str], None] | None = None)` with `minimize()`, `quit()`, `close_health_panel()`, `get_initial_state()`
  - `Baymax3DWindowApp(controller: OverlayController, *, on_close: Callable[[], None] | None = None, asset_dir: Path = WEB_DIR)` with `.run() -> None`
  - CLI entrypoint `python -m baymax.ui3d --demo [--stay-open] [--hide-delay 3.0]`

- [ ] **Step 1: Add `ui3d` dependency group to `pyproject.toml` and sync locally**

Update `pyproject.toml`:
- Add under `[dependency-groups]`:
  ```toml
  ui3d = [
      "pywebview>=5.3",
  ]
  ```
- Update `[tool.uv]`:
  ```toml
  default-groups = ["dev", "voice", "vision", "ui3d"]
  ```
Run: `uv sync`
Verify CI isolation still works: `uv run --isolated --no-default-groups --group dev pytest -q`

- [ ] **Step 2: Write failing tests in `tests/test_ui3d.py`**

Add headless tests covering:
- `test_compute_window_action_covers_summon_minimize_and_noop_states`:
  - `(target_visible=True, is_minimized=True, is_fullscreen=False) -> "restore_fullscreen"`
  - `(target_visible=True, is_minimized=False, is_fullscreen=False) -> "restore_fullscreen"`
  - `(target_visible=True, is_minimized=False, is_fullscreen=True) -> None`
  - `(target_visible=False, is_minimized=False, is_fullscreen=True) -> "minimize"`
  - `(target_visible=False, is_minimized=False, is_fullscreen=False) -> "minimize"`
  - `(target_visible=False, is_minimized=True, is_fullscreen=False) -> None`
- `test_web_asset_server_serves_files_with_mime_types_and_blocks_traversal(tmp_path)`:
  - Serves `index.html` (`text/html`), `app.js` (`application/javascript`), `baymax.glb` (`model/gltf-binary`) with `Cache-Control: no-store`.
  - Rejects `/../secret.txt` and `/..%2Fsecret.txt` with HTTP `403` or `404` and never returns outside file contents.
  - Binds strictly to `127.0.0.1` and shuts down cleanly.
- `test_baymax_js_api_drives_controller_and_uses_deferred_panel_dismiss`:
  - `api.get_initial_state()` matches `controller.to_snapshot()`.
  - `api.close_health_panel()` calls `dismiss_health_panel(defer_hide=True)` (keeps `visible=True` with `hide_deadline` set on `IDLE`).
  - `api.minimize()` calls `request_minimize()` (`visible=False`, `suppressed=True`).
  - `api.quit()` calls `request_shutdown()` and invokes `on_close`.
- `test_sync_cycle_and_debounce_prevent_recursive_os_event_loops`:
  - Exercises `Baymax3DWindowApp._sync_once` with a fake window stub to verify state snapshots push only on change, `minimize()` / `restore_fullscreen()` fire once with programmatic guard active (ignoring echoed OS `minimized`/`restored` callbacks), `setPaused(true)` runs before minimizing and `setPaused(false)` runs on restore, and `shutdown_requested=True` destroys the window cleanly.
- `test_import_and_missing_pywebview_error_message(monkeypatch)`:
  - Verifies importing `baymax.ui3d` succeeds when `webview` is unavailable and calling `Baymax3DWindowApp(ctrl).run()` raises `RuntimeError` mentioning both `uv sync` and `--ui-mode 2d`.

- [ ] **Step 3: Run tests to verify they fail**

Run: `uv run pytest tests/test_ui3d.py -v`
Expected: FAIL (`ModuleNotFoundError: No module named 'baymax.ui3d'`).

- [ ] **Step 4: Implement `src/baymax/ui3d.py`**

Implement cleanly with lazy `webview` import:
- `WEB_DIR = Path(__file__).resolve().parent / "web"`
- `compute_window_action(*, target_visible: bool, is_minimized: bool, is_fullscreen: bool) -> str | None`
- `WebAssetServer`: `ThreadingHTTPServer(("127.0.0.1", 0), handler)` serving resolved paths verified via `resolved.relative_to(root_dir)` (blocking any traversal with `403`, missing files with `404`), explicit MIME map including `.glb -> model/gltf-binary`, `.js -> application/javascript`, `.css -> text/css`, `.html -> text/html`, `.svg -> image/svg+xml`, plus `Cache-Control: no-store`.
- Win32 foreground-raise & minimize helper (`_win32_raise_window(title)` / `_win32_minimize_window(title)` using `ctypes` `FindWindowW`, `ShowWindow`, momentary `HWND_TOPMOST`/`HWND_NOTOPMOST` + `SetForegroundWindow` best-effort, no-op on non-Windows).
- `BaymaxJsApi` exposing `minimize()`, `quit()`, `close_health_panel()`, `get_initial_state()`.
- `Baymax3DWindowApp`:
  - Lazy-imports `webview`; raises a clear `RuntimeError` mentioning `uv sync` or `--ui-mode 2d` if `webview` is unavailable.
  - Starts `WebAssetServer`, creates `webview.create_window("Baymax", url, js_api=api, width=1280, height=720, background_color="#F3F5F8")`.
  - Attaches `events.loaded`, `events.minimized`, `events.restored`, `events.closing` with a short programmatic transition lock/timestamp guard so programmatic `minimize`/`restore` never triggers recursive `request_minimize`/`request_restore`.
  - Runs 50ms sync worker thread (`_poll_loop`) that calls `_sync_once(window)`: drains/ticks controller, pushes changed JSON snapshot via `window.evaluate_js(...)`, toggles render pause (`window.baymaxUI.setPaused(...)`), performs `restore_fullscreen` or `minimize` via `compute_window_action`, and destroys window on `shutdown_requested`.
  - Always stops polling thread, stops `WebAssetServer`, and invokes `on_close()` in `finally`.
- `run_demo(argv: list[str] | None = None)` supporting `--demo`, `--stay-open`, `--hide-delay` cycling through all 6 states, Health History Loading -> 6 sample entries -> Empty -> `ERROR` -> `IDLE`.

- [ ] **Step 5: Run tests to verify they pass**

Run: `uv run pytest tests/test_ui3d.py -v`
Expected: PASS.

- [ ] **Step 6: Commit**

```powershell
git add pyproject.toml uv.lock src/baymax/ui3d.py tests/test_ui3d.py
git commit -m "feat(ui3d): add pywebview 3D window host and loopback offline asset server"
```

---

### Task 4: Vendor Three.js & Build Offline 3D Studio + Clinical-Vinyl HUD (`src/baymax/web/`)

**Files:**
- Create: `src/baymax/web/vendor/three.module.min.js`
- Create: `src/baymax/web/vendor/GLTFLoader.js`
- Create: `src/baymax/web/vendor/LICENSE`
- Create: `src/baymax/web/index.html`
- Create: `src/baymax/web/styles.css`
- Create: `src/baymax/web/app.js`
- Test: `tests/test_ui3d.py`

**Interfaces:**
- Consumes:
  - `src/baymax/web/assets/baymax.glb` (from Task 2)
  - `window.pywebview.api.{minimize, quit, close_health_panel, get_initial_state}` (from Task 3)
  - Snapshot dict from `OverlayController.to_snapshot()` (from Task 1)
- Produces:
  - `window.baymaxUI = { applyState(snapshot), setPaused(paused) }`

- [ ] **Step 1: Write failing static contract & `antislop` tests in `tests/test_ui3d.py`**

Add tests validating the offline web bundle:
- `test_web_bundle_files_exist_and_contain_zero_external_urls_or_em_dashes`:
  - Checks `index.html`, `styles.css`, `app.js`, `vendor/three.module.min.js`, `vendor/GLTFLoader.js`, `vendor/LICENSE` exist.
  - Checks zero `http://` or `https://` links inside `index.html`, `styles.css`, and `app.js` (100% offline!).
  - Checks zero em dash (`\u2014`) characters in `index.html`, `styles.css`, and `app.js` (R-02).
- `test_web_bundle_meets_accessibility_offline_gpu_and_clip_contracts`:
  - `index.html` has `<html lang="en">`, `<title>`, `<header`, `<main`, `<aside`, `<h1>`, native `<button` controls with accessible labels, and zero `user-scalable=no`.
  - `styles.css` includes `:focus-visible`, `cursor: pointer`, `prefers-reduced-motion`, and limits `backdrop-filter` to <= 1 rule (R-10).
  - `app.js` sets `powerPreference: "low-power"`, defines `window.baymaxUI`, handles all 6 clip names (`Idle`, `Listening`, `Looking`, `Thinking`, `Speaking`, `Error`), handles `Escape` (drawer first, minimize second), and handles Loading / Empty / Error + fallback states.

- [ ] **Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/test_ui3d.py -v`
Expected: FAIL (missing web bundle files).

- [ ] **Step 3: Vendor Three.js ESM files (`three@0.170.0` MIT)**

Download official Three.js `0.170.0` ESM `three.module.min.js`, `GLTFLoader.js` (rewriting its bare `'three'` import to `'./three.module.min.js'` so zero importmap complexity is required, or pairing with an inline `<script type="importmap">`), and `LICENSE` into `src/baymax/web/vendor/`. Verify zero external network requests.

- [ ] **Step 4: Build `src/baymax/web/index.html`, `styles.css`, and `app.js`**

Follow `antislop` DURING (`ENERGY 1 / RHYTHM 2 / MOTION 2`) strictly:
- **`index.html`:**
  - Clean semantic document (`<html lang="en">`, `<title>Baymax</title>`, responsive viewport without zoom lock).
  - `<header>`: left Baymax two-dot-and-line SVG emblem (`aria-hidden="true"`) + `<h1>Baymax</h1>`; right utility controls (native `<button>` >= 44x44px): `Pause animation` (`aria-pressed="false"`), `Minimize`, `Quit`.
  - `<main>`: full-viewport `<canvas id="baymax-canvas" aria-label="3D Baymax companion">` + resilient Loading overlay (`"Loading 3D Baymax..."`) + Error/WebGL fallback inline SVG Baymax with clear status message + bottom-center translucent status/subtitle bar (`role="status" aria-live="polite"`, the ONLY element with `backdrop-filter: blur(8px)`) showing state dot, state label, and spoken subtitle.
  - `<aside id="health-drawer" aria-label="Health History" hidden>`: solid `#FFFFFF` right-side panel (`380px` desktop, responsive overlay on narrow viewports) with heading `"Health History (<N>)"`, close `<button aria-label="Close health history">`, explicit Loading (`"Loading health history..."`), Empty (`"No health logs recorded yet."`), and Error views, newest-first paginated cards (`4` per page) with working `< Prev` / `Next >` `<button>`s, local formatted timestamps, wrapped notes, and text+color pain indicators (`"Pain X/10"`).
- **`styles.css`:**
  - Exact clinical-vinyl palette (`#F3F5F8` -> `#E5EAF1`, `#FFFFFF`, `#1A1D21`, `#4A5568`, `#D8DEE6`, `#0F766E`, `#92400E`/`#B45309`, `#B91C1C`/`#D9383A`), WCAG AA >= 4.5:1 everywhere, native Windows humanist sans stack, visible `:focus-visible` ring, distinct hover/active/disabled states, `prefers-reduced-motion: reduce`, responsive layout at narrow window widths, zero em dashes.
- **`app.js`:**
  - Three.js `WebGLRenderer({ canvas, antialias: true, powerPreference: "low-power" })`, ACES filmic tone mapping, `SRGBColorSpace`, capped DPR (`Math.min(devicePixelRatio, 2)`).
  - Procedural soft studio lighting (warm-white key light, cool-alabaster fill light, gentle rim light, hemisphere bounce) + soft ground contact shadow disc + subtle state-colored studio floor ring (Teal breathing ring on `LISTENING`/`SPEAKING`, Warm Amber rotating scan ring on `LOOKING`, Coral ring on `ERROR`).
  - Loads `./assets/baymax.glb` with `GLTFLoader`, computes bounding box to frame full-body Baymax cleanly at any aspect ratio, shifts camera look-at smoothly left when the Health History drawer opens (`RHYTHM 2`), and cross-fades `AnimationMixer` clips (`0.35s`) for `Idle`, `Listening`, `Looking`, `Thinking`, `Speaking`, `Error`.
  - Stops `requestAnimationFrame` completely when `setPaused(true)` (minimized) or when `Pause animation` / `prefers-reduced-motion` is active, rendering a single fresh frame whenever state or window size changes.
  - Wires `Minimize`, `Quit`, `Pause animation`, drawer `Close`, `< Prev`, `Next >`, and `Escape` (closes drawer first if open, otherwise minimizes).
  - Exposes `window.baymaxUI = { applyState, setPaused }` and pulls initial state from `window.pywebview.api.get_initial_state()` on `pywebviewready`.

- [ ] **Step 5: Run tests & visually verify live 3D window with `--demo`**

Run automated tests: `uv run pytest tests/test_ui3d.py -v`
Run interactive visual verification: `uv run python -m baymax.ui3d --demo --stay-open`
Verify: 3D Baymax loads smoothly, all 6 animations cross-fade cleanly, Health History drawer opens/pages/closes smoothly, `Pause animation`, `Esc`, `Minimize`, taskbar restore, and `Quit` all work with zero console errors!

- [ ] **Step 6: Commit**

```powershell
git add src/baymax/web/ tests/test_ui3d.py
git commit -m "feat(web): add offline Three.js PBR studio and clinical-vinyl HUD for 3D Baymax"
```

---

### Task 5: Wire 3D Window, Voice Minimize Commands, STT Prompt, and Docs (`src/baymax/voice.py`, `src/baymax/stt.py`, `README.md`)

**Files:**
- Modify: `src/baymax/voice.py`
- Modify: `src/baymax/stt.py`
- Modify: `README.md`
- Test: `tests/test_voice.py`, `tests/test_stt.py`

**Interfaces:**
- Consumes: `Baymax3DWindowApp` (`baymax.ui3d`), `BaymaxOverlayApp` (`baymax.ui`), `UIEvent(..., summon=True, minimize_window=True)` (`baymax.state`).
- Produces:
  - `parse_args(argv)` flag `--ui-mode` (`choices=("3d", "2d")`, default `"3d"`).
  - `MINIMIZE_PHRASES`, `EXACT_MINIMIZE_COMMANDS`, `MINIMIZE_REPLY`, `is_minimize_command(text: str) -> bool`.
  - Updated `INITIAL_PROMPT` in `src/baymax/stt.py`.

- [ ] **Step 1: Write failing tests in `tests/test_voice.py` and `tests/test_stt.py`**

In `tests/test_voice.py`:
- `test_voice_parse_args_ui_mode_defaults_to_3d_and_accepts_2d`:
  - `parse_args([]).ui_mode == "3d"`
  - `parse_args(["--ui", "--ui-mode", "2d"]).ui_mode == "2d"`
  - `parse_args(["--ui", "--ui-mode", "3d"]).ui_mode == "3d"`
- `test_is_minimize_command_matches_explicit_phrases_and_avoids_health_false_positives`:
  - Positive: `"Minimize."`, `"Minimize window"`, `"Please minimize Baymax."`, `"Hide Baymax."`, `"Hide the window."`, `"Step back."`, `"Baymax go to sleep."`, `"Go to sleep."`, `"Please go to sleep."`.
  - Negative: `""`, `"Don't minimize."`, `"Do not hide Baymax."`, `"I can't go to sleep."`, `"I want to go to sleep."`, `"Help me go to sleep."`, `"I have trouble going to sleep."`.
- `test_run_voice_loop_emits_summon_and_handles_voice_minimize_command`:
  - Emits `UIEvent(BaymaxState.LISTENING, subtitle="Listening", summon=True)` at turn start.
  - On `"Minimize window."` while `controller` is present: speaks `MINIMIZE_REPLY`, emits `UIEvent(BaymaxState.IDLE, minimize_window=True)` AFTER speaking, keeps loop running for next turn, and does NOT call `turn_fn`.
  - When `controller is None`: `"Minimize window."` is NOT intercepted (goes to `turn_fn`).

In `tests/test_stt.py`:
- Extend `test_initial_prompt_includes_voice_vision_and_health_panel_phrases` to also assert `"minimize"` and `"hide baymax"` appear in `INITIAL_PROMPT.lower()`.

- [ ] **Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/test_voice.py tests/test_stt.py -v`
Expected: FAIL (`is_minimize_command` not defined, missing `ui_mode`).

- [ ] **Step 3: Implement updates in `src/baymax/voice.py`, `src/baymax/stt.py`, and `README.md`**

- `src/baymax/voice.py`:
  - Add `MINIMIZE_PHRASES` (`"minimize"`, `"minimize window"`, `"minimize the window"`, `"minimize baymax"`, `"minimize yourself"`, `"hide baymax"`, `"hide window"`, `"hide the window"`, `"step back"`, `"stand down"`, `"baymax go to sleep"`, `"go to sleep baymax"`), `EXACT_MINIMIZE_COMMANDS` (`frozenset({"go to sleep", "please go to sleep"})`), and `MINIMIZE_REPLY = "Okay, I will stay in the background."`.
  - Implement `is_minimize_command(text: str) -> bool` using `_normalize_command`, checking exact matches first and phrase matches with `_VISION_NEGATION_RE` guard.
  - Add `--ui-mode` (`choices=("3d", "2d")`, default `"3d"`) to `parse_args`.
  - In `run_voice_loop`:
    - Emit `UIEvent(BaymaxState.LISTENING, subtitle="Listening", summon=True)` right when listening starts.
    - After `is_exit_command` and `is_close_panel_command`, when `controller is not None and is_minimize_command(user_text)`: print & emit `SPEAKING`, call `tts.speak(MINIMIZE_REPLY)`, then emit `UIEvent(BaymaxState.IDLE, minimize_window=True)` and `continue`.
  - In `main`:
    - When `args.ui` and `args.ui_mode == "3d"`: import `Baymax3DWindowApp` from `baymax.ui3d`, instantiate `app = Baymax3DWindowApp(controller, on_close=stop_event.set)` (catching `RuntimeError` cleanly if `pywebview` is missing), start worker thread, run `app.run()`.
    - When `args.ui` and `args.ui_mode == "2d"`: keep Phase 3B `BaymaxOverlayApp` path intact.
- `src/baymax/stt.py`:
  - Add `"Minimize window, hide Baymax, step back."` to `INITIAL_PROMPT`.
- `README.md`:
  - Document Phase 4 (3D Baymax separate window, Blender asset pipeline, `--ui` / `--ui-mode 3d|2d`, voice minimize commands, `uv run python -m baymax.ui3d --demo`, updated project structure).

- [ ] **Step 4: Run full verification suite (local + simulated CI)**

Run:
```powershell
uv run pytest -v
uv run --isolated --no-default-groups --group dev pytest -v
```
Expected: ALL tests PASS in both local full environment and CI-isolated dev-only environment!

- [ ] **Step 5: Commit**

```powershell
git add src/baymax/voice.py src/baymax/stt.py README.md tests/test_voice.py tests/test_stt.py
git commit -m "feat(voice): wire 3D Baymax window default, voice minimize commands, and Phase 4 docs"
```
