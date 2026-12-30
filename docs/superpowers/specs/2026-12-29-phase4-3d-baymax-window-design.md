# Phase 4: 3D Baymax Separate Window & Blender Asset Pipeline Design

**Date:** 2026-12-29
**Scope:** Phase 4 (Full-body 3D Baymax sculpted, rigged, and animated in Blender 5.2.1 LTS, exported to `.glb`, and rendered inside a separate native Windows desktop window via `pywebview` + offline Three.js that runs in the background while minimized and pops full screen when summoned).
**Design Read:** Reading this as a full-screen 3D desktop companion window for a personal laptop healthcare assistant, in a warm minimalist clinical-vinyl Baymax studio style, dial `1/2/2` (ENERGY 1 / RHYTHM 2 / MOTION 2).

## Intent & Why

Phase 3B gave Baymax a compact 2D Tkinter badge at the screen edge (`ui.py`). Now the user wants Baymax to feel like a real 3D companion: a separate desktop window showing a 3D Baymax created via Blender that keeps running quietly in the background when minimized, pops up full screen whenever summoned by voice (or clicked in the taskbar), and automatically minimizes again after replying so the user returns smoothly to their previous work. Reusing the decoupled pure-Python state layer (`src/baymax/state.py`) lets the new 3D window drop cleanly onto the existing voice, vision, and Health History pipeline while preserving the 2D overlay as an optional fallback.

## Goals, Non-Goals, and Anti-Goals

**Goals:**
- Build a smooth, inflatable clinical-vinyl **full-body 3D Baymax** in Blender 5.2.1 LTS via MCP (`bpy`), saved as both an editable source (`assets/baymax.blend` + reproducible `scripts/build_baymax_blender.py`) and a lightweight runtime asset (`src/baymax/web/assets/baymax.glb`) with rigged skeletal animations for all 6 states (`Idle`, `Listening`, `Looking`, `Thinking`, `Speaking`, `Error`).
- Deliver a separate native desktop window (`src/baymax/ui3d.py`) using `pywebview` (Windows 11 Edge WebView2) and 100% offline vendored Three.js (`src/baymax/web/`) with studio PBR lighting, smooth animation cross-fading, subtitles/status controls, and an on-demand Health History drawer.
- Implement full summon/minimize window lifecycle: starts minimized in the Windows taskbar by default (`--show-idle` opens it immediately and keeps it visible on `IDLE`), rises into fullscreen on wake word or taskbar click, and auto-minimizes back to the taskbar after `--hide-delay` seconds (default `3.0s`) upon returning to `IDLE` or `ERROR` (staying open while the Health History drawer is open).
- Support explicit manual and hands-free window control: on-screen `Minimize`, `Pause animation`, and `Quit` controls, `Escape` key (closes Health History first, minimizes window second), taskbar click to restore, and voice minimize phrases (e.g., `"minimize"`, `"minimize window"`, `"hide baymax"`, `"go to sleep"`).
- Pause the 3D WebGL render loop completely whenever minimized (0% GPU rendering in the background) and prefer low-power GPU (`powerPreference: "low-power"`) so hybrid laptops (AMD Radeon 890M iGPU + NVIDIA RTX 4060) keep discrete VRAM free for Ollama `medgemma2:e4b`.
- Keep `baymax-voice --ui` defaulting to the new 3D window (`--ui-mode 3d`) while retaining Phase 3B's 2D Tkinter overlay via `--ui-mode 2d`.
- Isolate `pywebview` inside a new `[dependency-groups] ui3d` in `pyproject.toml` so headless GitHub Actions CI (`uv run --no-default-groups --group dev pytest -v`) installs zero GUI/3D packages and stays 100% green.
- Provide a standalone visual preview CLI (`uv run python -m baymax.ui3d --demo`) that exercises every state, Health History view, and minimize/restore transition without Ollama or a microphone.

**Non-Goals:**
- Running Blender itself as the live runtime window (Blender is strictly for creating, rigging, animating, and exporting the 3D asset).
- Real-time audio lip-sync visemes (Baymax has no mouth), soft-body cloth/physics simulation, or a typed chat input box inside the 3D window.
- Intercepting exclusive-fullscreen DirectX/Vulkan games while minimized (standard Windows desktop and maximized/borderless apps are supported).
- Deleting Phase 3B's `src/baymax/ui.py` 2D overlay.

**Anti-Goals:**
- Rendering 3D frames continuously while the window is minimized or starving `medgemma2:e4b` of RTX 4060 VRAM.
- Loading Three.js or fonts from external CDNs at runtime (must work 100% offline).
- Trapping the user in fullscreen without immediate keyboard (`Esc`), pointer (`Minimize` / `Quit`), or voice exit paths.
- Leaving orphaned WebView2 windows, local HTTP servers, or open PortAudio microphone streams when quitting.

## Constraints & Visual Craftsmanship (`antislop` DURING)

- **Environment:** Python `>=3.12,<3.13` managed by `uv`; Windows 11 with pre-installed Microsoft Edge WebView2 Runtime; Blender 5.2.1 LTS connected via MCP; Ollama `medgemma2:e4b`.
- **Headless CI:** `.github/workflows/ci.yml` runs `uv run --no-default-groups --group dev pytest -v` on `ubuntu-latest`. Importing `baymax.state`, `baymax.ui3d`, `baymax.voice`, `baymax.stt`, and `baymax.ui` must never require `webview`, a graphical display, or an open port at import time.
- **Visual Direction & Dials (`ENERGY 1 / RHYTHM 2 / MOTION 2`):**
  - **Focal point:** Full-body 3D vinyl Baymax centered on a calm light clinical studio cyclorama. When the Health History drawer opens on the right, the camera pans smoothly to re-center Baymax in the remaining left viewport (deliberate asymmetric RHYTHM 2).
  - **Palette (neutrals + 2 core colors + 1 accent, WCAG AA >= 4.5:1):**
    - Neutrals: alabaster studio backdrop (`#F3F5F8` upper sky fading gently into `#E5EAF1` floor to separate pure vinyl-white Baymax `#FAFBFD`), `#FFFFFF` Health History panel, `#1A1D21` primary ink (16.5:1 on `#FFFFFF`), `#4A5568` secondary ink (7.1:1), `#D8DEE6` hairline border.
    - Core 1: **Calm Teal `#0F766E`** (5.4:1 on `#FFFFFF`) for `LISTENING`, `SPEAKING`, and low pain (`0-3`).
    - Core 2: **Warm Amber `#B45309`** (`#92400E` text at 6.4:1 on `#FFFFFF`, `#FEF3C7` soft fill) for `LOOKING` and moderate pain (`4-6`).
    - Accent: **Baymax Coral-Red `#D9383A`** (`#B91C1C` text at 6.1:1 on `#FFFFFF`, `#FFFFFF` on `#C53030` at 5.4:1) used deliberately for `ERROR`, high pain (`7-10`), and Baymax's small chest access-port ring.
  - **Typography:** `"Segoe UI Variable Display", "Segoe UI", system-ui, sans-serif` chosen for calm clinical readability and native Windows 11 consistency offline. Sentence case labels only; no uppercase wide-tracked labels or generic AI buzzwords.
  - **Identity Motif:** Baymax's signature two-oval-eyes-and-line motif repeated quietly in the top-left header emblem and loading/fallback graphic (no generic robot/sparkle/Lucide icon sets).
  - **Glassmorphism & Glow Discipline:** Only the single bottom status/subtitle bar uses subtle translucency (`backdrop-filter: blur(8px)`) so the studio floor remains visible beneath it; the Health History drawer and top utility controls stay clean solid surfaces with crisp borders. No glow spam on buttons or cards.
  - **Motion & Accessibility:** State-driven 3D animations cross-fade smoothly (0.35s) and support both `prefers-reduced-motion: reduce` and a visible `Pause animation` / `Resume animation` control (satisfying continuous motion pause rules). Every interactive control is a native `<button>` with `cursor: pointer`, minimum `44x44px` hit target, clear hover/active/disabled states, and visible `:focus-visible` indicator. Every data surface (3D scene and Health History drawer) handles Loading, Empty, and Error states cleanly. No em dashes anywhere in UI copy.

## Approaches Considered

*(Running live Blender as the runtime window was rejected upfront: high memory/GPU overhead ~1-2 GB, slow show/hide latency, and unsuitable for a clean voice companion UI.)*

1. **Native Desktop Window with `pywebview` (Windows Edge WebView2) + offline Three.js + Blender `.glb`** *(Selected)*
   - *Pros:* Tiny Python dependency (`pywebview` isolated in `ui3d` dependency group), leverages Windows 11's pre-installed Edge WebView2, crisp PBR soft-vinyl lighting and smooth `AnimationMixer` cross-fades, clean HTML/CSS Health History drawer with full keyboard/WCAG accessibility, 0% GPU when minimized, and automatic iGPU preference (`low-power`) preserving RTX 4060 VRAM for Ollama.
   - *Cons:* Introduces a small self-contained local HTML/CSS/JS frontend bundle (`src/baymax/web/`) alongside Python.
2. **Pure Python Qt Desktop App with `PySide6` (Qt Quick 3D / `QWebEngineView`) + Blender `.glb`**
   - *Pros:* Mature native Qt windowing and tray APIs.
   - *Cons:* Heavy ~200-350 MB dependency footprint, slower startup, and either requires extra `.glb` asset conversion (Qt Quick 3D) or embeds a redundant Chromium runtime (`QWebEngineView`).
3. **Pure Python OpenGL Engine (`Panda3D` + `panda3d-gltf`) + Blender `.glb`**
   - *Pros:* 100% Python runtime without HTML/JS.
   - *Cons:* `DirectGUI` is rigid and dated for responsive typography/paginated Health History cards, larger package (~100 MB), and OpenGL contexts on hybrid laptops commonly wake the discrete RTX 4060 GPU.

## Decided Design

### 1. Blender 3D Baymax Asset Pipeline (`scripts/build_baymax_blender.py`, `assets/baymax.blend`, `src/baymax/web/assets/baymax.glb`)
- Created live in **Blender 5.2.1 LTS** via MCP (`execute_blender_code`) and visually inspected from front, three-quarter, side, and close-up angles using `look`.
- **Mesh & Proportions:** Smooth Subdivision-smoothed full-body inflatable Baymax silhouette grounded cleanly at `Z = 0`:
  - Pillowy oval head with recessed dark obsidian eyes connected by a crisp dark line (`Eye_L`, `Eye_R`, `Eye_Bridge`) rigged so eyes can blink smoothly.
  - Classic pear-shaped inflatable torso with soft broad lower belly, gentle shoulder slope, subtle vinyl seam grooves, and a recessed circular chest access port with a thin Coral-Red accent ring.
  - Rounded articulated inflatable upper arms, forearms, and soft 4-fingered mittens; short sturdy rounded legs and feet planted flat at `Z = 0`.
  - Runtime polygon budget targeted at ~12,000-25,000 triangles so the exported `.glb` stays compact (~0.5-2.0 MB) and loads almost instantaneously.
- **Materials:** Principled BSDF soft matte-satin vinyl white (`#F7F8FA`, subtle clearcoat/sheen roughness ~0.35), dark glossy obsidian eyes (`#15181C`, roughness ~0.12), soft cool-grey seam shading, and subtle Coral-Red (`#D9383A`) chest port detail.
- **Armature & 6 State Animation Clips (exported as NLA tracks in `baymax.glb`):**
  - Bones: `Root`, `Pelvis`, `Spine`, `Chest`, `Neck`, `Head`, `Shoulder_L/R`, `UpperArm_L/R`, `Forearm_L/R`, `Hand_L/R`, `Thigh_L/R`, `Shin_L/R`, `Foot_L/R`, plus eye-blink control (`EyeBlink_L/R` or shape key).
  - Clips:
    - `Idle`: slow calm inflatable breathing and occasional gentle blink.
    - `Listening`: attentive slight forward lean, gentle head tilt, slightly open arms.
    - `Looking`: upright attentive stance with slow left-right head scan.
    - `Thinking`: calm head tilt with subtle thoughtful arm/hand posture and gentle sway.
    - `Speaking`: warm friendly Baymax greeting/explanatory hand gesture with steady breath and blink.
    - `Error`: gentle empathetic head shake and slightly lowered shoulders.
- Reproducible generation script saved in `scripts/build_baymax_blender.py`, editable Blender file saved in `assets/baymax.blend`, and runtime GLB exported to `src/baymax/web/assets/baymax.glb`.

### 2. Pure-Python State Machine Updates (`src/baymax/state.py`)
- Preserves 100% compatibility with existing Phase 3B tests and `ui.py`.
- Extend `UIEvent` with optional fields (default `False`):
  - `minimize_window: bool = False`
  - `summon: bool = False` *(builder-check call: explicitly marks the start of a new user turn in `voice.py` so a turn-minimized window wakes cleanly on the next wake word without yanking fullscreen back mid-turn)*
- Extend `OverlayController`:
  - Track `manual_open: bool = False` so when a user manually clicks the minimized taskbar icon during `IDLE`, Baymax stays visible instead of immediately re-minimizing, until the user minimizes manually or a voice interaction completes and transitions back to `IDLE`.
  - Track `suppressed: bool = False` *(builder-check call: turn-scoped UI suppression)*. When the user minimizes manually (`request_minimize()`) or by voice (`minimize_window=True`) while a turn is active, Baymax keeps processing and speaking quietly in the background while keeping `visible = False` for all remaining in-flight events (`THINKING`, `LOOKING`, `SPEAKING`, `ERROR`, and turn-ending `IDLE`, even under `--show-idle`). Suppression clears only when a new summon arrives (`event.summon is True`, or `BaymaxState.LISTENING` arriving from `IDLE`) or the user clicks the taskbar icon (`request_restore()`).
  - When `UIEvent(..., minimize_window=True)` is applied: sets `suppressed = True`, clears `manual_open`, closes `health_panel_open`, clears `hide_deadline`, and immediately sets `visible = False`.
  - Add `request_minimize(now=None)`: same immediate minimize + suppression semantics when triggered from UI `Minimize` button, `Esc`, or OS minimize event.
  - Add `request_restore(now=None)`: called when user restores window manually from taskbar; clears `suppressed`, sets `visible = True`, `manual_open = True`, and clears `hide_deadline`.
  - Extend `dismiss_health_panel(now=None, *, defer_hide: bool = False)` *(builder-check call)*: keeps default `defer_hide=False` (100% backward compatible with `ui.py` and existing `test_state.py`), while the 3D window passes `defer_hide=True` so closing the Health History drawer during `IDLE` smoothly pans Baymax back to center and starts the `hide_delay_s` countdown before auto-minimizing (pressing `Esc` a second time calls `request_minimize()` to minimize immediately; if `manual_open` is `True`, the window stays open until minimized).
  - Any non-suppressed active voice state (`LISTENING`, `LOOKING`, `THINKING`, `SPEAKING`) clears `manual_open`, sets `visible = True`, and clears `hide_deadline` so normal post-turn auto-minimize runs after `IDLE`.
  - Add `to_snapshot() -> dict` returning JSON-serializable state (`state`, `subtitle`, `visible`, `health_panel_open`, `health_logs_loading`, `health_logs` as list of dicts, `health_logs_error`, `shutdown_requested`).

### 3. Native 3D Window Host (`src/baymax/ui3d.py`)
- Lazy-imports `webview` (`pywebview`) inside runtime startup so unit tests and headless CI import `baymax.ui3d` cleanly without `pywebview`.
- **Offline Local Static Asset Server (`_WebAssetServer`):**
  - Uses stdlib `http.server.ThreadingHTTPServer` bound strictly to `("127.0.0.1", 0)` serving only `src/baymax/web/` with explicit MIME types (`.glb`, `.js`, `.css`, `.html`, `.svg`) and `Cache-Control: no-store`. Runs on a daemon thread and shuts down cleanly in `finally`.
- **Pure-Python Window Action Planner (`compute_window_action`):**
  - Deterministic helper computing `"restore_fullscreen"`, `"minimize"`, or `None` from `(target_visible, is_minimized, is_fullscreen)` so window transition logic is thoroughly unit-tested headlessly.
- **Window Lifecycle & Windows Foreground-Raise Reliability:**
  - Startup: creates `pywebview` window titled `"Baymax"` pointing at `http://127.0.0.1:<port>/index.html` with `js_api`. Starts minimized in taskbar when `controller.show_idle` is `False`, or fullscreen when `controller.show_idle` is `True`.
  - **On Summon (`visible` becomes `True`):**
    1. Restores the window from minimized (`window.restore()`), switches to fullscreen if not already fullscreen, and applies a safe Windows `ctypes` raise helper (`ShowWindow(SW_RESTORE)` + momentary `HWND_TOPMOST` / `HWND_NOTOPMOST` + `SetForegroundWindow` best-effort) so wake word brings Baymax cleanly to the front without staying permanently stuck above other apps if the user switches away.
    2. Unpauses the Three.js render loop and pushes the latest state snapshot.
  - **On Auto-Minimize or Manual Minimize (`visible` becomes `False`):**
    1. Pauses the Three.js render loop (`0%` WebGL rendering while minimized).
    2. Exits fullscreen if needed and minimizes to the Windows taskbar (`window.minimize()`), keeping the voice/wake loop alive on its background thread.
  - **User OS Events (`minimized`, `restored`, `closing`):**
    - Taskbar click restore calls `controller.request_restore()`, enters fullscreen, and resumes 3D rendering.
    - OS minimize calls `controller.request_minimize()` and pauses 3D rendering.
    - Closing the window or clicking `Quit` triggers `on_close()` (`stop_event.set()`), requests shutdown, stops the asset server, and exits cleanly.
- **Standalone Demo CLI:** `uv run python -m baymax.ui3d --demo` (plus `--stay-open` flag for inspecting Baymax continuously and `--hide-delay` option).

### 4. Offline Three.js 3D Studio & HUD (`src/baymax/web/`)
- Files:
  - `src/baymax/web/index.html`
  - `src/baymax/web/styles.css`
  - `src/baymax/web/app.js`
  - `src/baymax/web/vendor/three.module.min.js` and `src/baymax/web/vendor/GLTFLoader.js` (vendored official Three.js ESM, MIT license, zero network calls)
  - `src/baymax/web/assets/baymax.glb`
- **3D Scene (`app.js`):**
  - `THREE.WebGLRenderer({ antialias: true, powerPreference: "low-power" })` with sRGB output, ACES filmic tone mapping, and device pixel ratio capped at `Math.min(window.devicePixelRatio, 2)` for crisp edges without excessive fill-rate.
  - Procedural studio environment lighting (`PMREMGenerator` + `RoomEnvironment` or procedural softbox hemisphere/directional 3-point rig) and soft contact shadow + subtle floor state ring beneath Baymax's feet (Calm Teal on `LISTENING`/`SPEAKING`, Warm Amber sweep on `LOOKING`, Coral-Red pulse on `ERROR`).
  - Responsive camera framing that keeps full-body Baymax nicely proportioned across laptop screens (16:9, 16:10, ultrawide, and resized windows) and smoothly shifts framing left when the right-side Health History drawer opens.
  - Smooth `AnimationMixer` cross-fading (`0.35s`) between the 6 Blender clips; stops `requestAnimationFrame` completely when minimized or when `Pause animation` / `prefers-reduced-motion` is active (rendering one static frame on resize/state change).
  - Resilient Loading & Fallback states: shows a clean Baymax emblem + `"Loading 3D Baymax..."` while fetching `.glb`; if WebGL or `.glb` fails, renders an inline SVG Baymax figure with a clear diagnostic message while keeping subtitles, controls, and Health History fully functional.
- **HUD & Health History Drawer (`index.html`, `styles.css`):**
  - `<header>`: top-left Baymax two-dot emblem + `<h1>Baymax</h1>`; top-right native `<button>` controls: `Pause animation` / `Resume animation`, `Minimize`, `Quit`.
  - `<main>`: full-bleed 3D canvas stage + centered bottom translucent status/subtitle bar (`aria-live="polite"`) displaying current state dot + label + concise spoken subtitle.
  - `<aside>` (on-demand right-side Health History drawer, `380px` wide on desktop / responsive overlay on narrow viewports): header `"Health History (<N>)"`, close `<button>`, explicit Loading (`"Loading health history..."`), Empty (`"No health logs recorded yet."`), and Error views, newest-first paginated cards (`4` per page) with working `< Prev` / `Next >` buttons, local readable timestamps, wrapped notes, and text+color pain badges (`"Pain X/10"`).
  - Keyboard: `Escape` closes the Health History drawer if open, otherwise minimizes the window; full `Tab` traversal with visible `:focus-visible` outlines.

### 5. Voice & STT Integration (`src/baymax/voice.py`, `src/baymax/stt.py`, `pyproject.toml`)
- `src/baymax/voice.py`:
  - Add `--ui-mode` (`choices=("3d", "2d")`, default `"3d"`) to `parse_args(argv)`.
  - Emit `UIEvent(BaymaxState.LISTENING, subtitle="Listening", summon=True)` at the start of every wake-word or manual turn so any prior turn-scoped minimize suppression clears on the next summon.
  - Add `MINIMIZE_PHRASES` and `is_minimize_command(text: str) -> bool` with negation guard (matching `"minimize"`, `"minimize window"`, `"minimize baymax"`, `"hide baymax"`, `"hide window"`, `"go to sleep"`, `"step back"`).
  - When `controller is not None` and `is_minimize_command(user_text)` matches: speak concise confirmation (`"Okay, I will stay in the background."`), then emit `UIEvent(BaymaxState.IDLE, minimize_window=True)` so the window minimizes cleanly after Baymax finishes speaking while the wake-word loop keeps running.
  - Keep `baymax-voice` (without `--ui`) untouched, and `--ui --ui-mode 2d` launching Phase 3B's `BaymaxOverlayApp`.
  - When `--ui` (3D mode) launches: start `run_voice_loop` on a background daemon thread with shared `stop_event` and run `Baymax3DWindowApp.run()` on the main thread (with graceful error if `pywebview` is not installed).
- `src/baymax/stt.py`:
  - Expand `INITIAL_PROMPT` with minimize vocabulary (`"minimize window, hide baymax, go to sleep"`).
- `pyproject.toml`:
  - Add `[dependency-groups] ui3d = ["pywebview>=5.3"]` and include `"ui3d"` in `[tool.uv] default-groups = ["dev", "voice", "vision", "ui3d"]`.

## Left to the Builder

- Exact Blender `bpy` vertex/subdivision parameters, bone coordinates, and keyframe curves inside `scripts/build_baymax_blender.py` (iterated visually via Blender `look`).
- Exact Win32 HWND discovery for `pywebview`'s WinForms window handle and small debounce timing to avoid recursive `minimized`/`restored` event loops.
- Exact CSS spacing scale and responsive breakpoints inside `src/baymax/web/styles.css` (adhering to the `antislop` Delivery Gate and WCAG AA >= 4.5:1 contrast).
- `README.md` updates documenting Phase 4 (`--ui`, `--ui-mode 3d|2d`, voice minimize commands, Blender asset regeneration, and `python -m baymax.ui3d --demo`).
