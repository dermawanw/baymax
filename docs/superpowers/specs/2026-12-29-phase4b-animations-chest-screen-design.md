# Phase 4B: Articulated Finger/Sway Animations & Backlit Chest Screen Design

**Date:** 2026-12-29
**Scope:** Phase 4B (Enhance 3D Baymax animations with individual finger articulation, wrist/palm turns, and gentle left-right body sway, and add Baymax's signature curved internal backlit chest projection screen displaying Body Scan, 1-to-10 Pain Scale, BMI, and voice indicators).
**Design Read:** Reading this as an in-character 3D backlit chest projection and expressive body animation upgrade inside Baymax's full-screen clinical-vinyl studio window, dial `1/2/2` (ENERGY 1 / RHYTHM 2 / MOTION 2).

## Intent & Why

Phase 4 established the reference-matched 3D Baymax model and separate fullscreen/minimizable desktop window. Now the user wants Baymax to feel noticeably more alive and authentic to *Big Hero 6*: full arm motion flowing smoothly through the wrist, palm, and all four fingers, a gentle left-right marshmallow body sway instead of a stiff lower body, and Baymax's iconic warm-white backlit projection screen glowing directly through his curved white vinyl chest/belly (body silhouette scan and 1-to-10 Pain Scale chart).

## Goals, Non-Goals, and Anti-Goals

**Goals:**
- Upgrade `BaymaxArmature` in `scripts/build_baymax_blender.py` with 8 articulated finger bones (`Thumb_L/R`, `Index_L/R`, `Middle_L/R`, `Ring_L/R`) smoothly weighted at the knuckles, plus pelvis/spine/chest/leg gentle left-right weight-shift sway while keeping feet grounded at `Z = 0`.
- Re-choreograph all 6 looping clips (`Idle`, `Listening`, `Looking`, `Thinking`, `Speaking`, `Error`) so arms articulate from shoulder to forearm pronation/palm turn to individual fingers, paired with gentle left-right body sway and natural blinks.
- Add a conforming curved UV-mapped mesh (`ChestScreen_Mesh`) skinned with identical `Pelvis`/`Spine`/`Chest` weights to `Torso` in `baymax.glb`, driven in Three.js (`src/baymax/web/app.js`) by a dynamic `512x512` `CanvasTexture` with soft-feathered warm-white backlit edges (invisible when off, smoothly fading in when active).
- Support 5 live chest screen views backed by real Baymax state and deterministic tools:
  - `scan`: vertical backlit glow + crisp human silhouette body scan + gentle animated scan sweep (`LOOKING` / `THINKING`, matching reference `Screenshot 2026-12-29 225218.png`).
  - `pain_scale`: horizontal backlit glow + exact 2x5 expressive face 1-to-10 Pain Scale chart (`1-5` yellow, `6-8` amber-orange, `9-10` distressed red, matching reference `Screenshot 2026-12-29 225228.png`), highlighting the logged pain level when `log_health_note` runs or appearing automatically when Baymax asks the user to rate their pain.
  - `bmi`: vertical backlit glow + body silhouette + real calculated BMI value when `calculate_bmi` runs (never fabricated numbers).
  - `wave`: gentle backlit voice listening arcs during `LISTENING`.
  - `error`: calm backlit diagnostic alert icon during `ERROR`.
- Gently push the 3D camera ~12% closer toward Baymax's torso when a diagnostic chest screen (`scan`, `pain_scale`, `bmi`) is active and the right-side Health History drawer is closed (snapping cleanly when reduced motion or `Pause animation` is active).
- Preserve 100% offline runtime, zero new Python/JS dependencies, 0% GPU rendering when minimized, and full headless CI pass.

**Non-Goals:**
- Interactive clicking directly on the 3D chest screen (voice-driven visual display; Health History drawer remains the interactive clickable panel).
- External PNG/video textures or third-party shader plugins.
- Breaking existing `UIEvent` / `OverlayController` or Phase 3B 2D overlay (`--ui-mode 2d`) compatibility.

**Anti-Goals:**
- Drawing a hard-edged black rectangle or flat 2D floating card over Baymax's chest instead of a soft-feathered curved internal backlit projection.
- Z-fighting or clipping between `ChestScreen_Mesh` and `Torso` during breathing or body sway.
- Displaying fabricated BMI or pain scores on the chest screen (only real tool results or unhighlighted scale chart when asking for pain).
- Foot sliding or floating above/below `Z = 0` during left-right body sway.

## Constraints

- Same Python `>=3.12,<3.13` (`uv`), Blender 5.2.1 LTS, Three.js `0.170.0` offline vendored ESM, and headless CI constraints as Phase 4.
- `baymax.glb` remains `<= 5 MB` with exact 6 clip names (`Idle`, `Listening`, `Looking`, `Thinking`, `Speaking`, `Error`), grounded at `Y = 0` in glTF space, and contains `ChestScreen_Mesh` with clean `TEXCOORD_0` UVs.
- `antislop` DURING (`ENERGY 1 / RHYTHM 2 / MOTION 2`): zero em dashes, zero external URLs, real data only (C-5 / R-17), continuous motion respects `prefers-reduced-motion` and `Pause animation` (R-39).

## Approaches Considered

1. **Curved UV-mapped `ChestScreen_Mesh` in `baymax.glb` (skinned to torso) + Three.js dynamic `CanvasTexture` + full finger-rigged & swaying Blender animations** *(Selected)*
   - *Pros:* Conforms naturally to Baymax's curved belly and sways/breathes 1:1 with the torso, crisp procedural vector graphics supporting live tool numbers (BMI / highlighted pain score), zero new dependencies, clean offline maintainability.
   - *Cons:* Requires exact surface normal offset (~4mm) + `polygonOffset` + matching vertex weights to prevent z-fighting (handled deterministically from `_sample_torso_surface`).
2. **Custom GLSL shader (`onBeforeCompile`) on `Vinyl_White` torso material**
   - *Pros:* No extra mesh.
   - *Cons:* Fragile against Three.js internal shader chunks and complex to keep locked to skinned bone deformation.
3. **Flat 2D HTML/CSS overlay floating in front of the 3D canvas**
   - *Pros:* Simplest to style.
   - *Cons:* Looks flat and disconnected from Baymax's 3D curved torso and body sway.

## Decided Design

### 1. Blender Rig, Curved Screen Mesh, & Animations (`scripts/build_baymax_blender.py`)
- Add 8 articulated finger bones (`Thumb_L/R`, `Index_L/R`, `Middle_L/R`, `Ring_L/R`) parented to `Hand_L/R` with smooth knuckle-to-tip weights so fingers splay open, curl gently, and wave cleanly without tearing.
- Add `ChestScreen_Mesh`: a `24 x 20` curved surface patch sampled directly from `_sample_torso_surface` across front-center torso (`z = 0.72..1.34`, front arc `+-0.52 rad`, offset `+0.004m` outward along surface normal, clearing the circular left-chest port at `z = 1.415`), with clean `0..1` UVs and identical `Pelvis`/`Spine`/`Chest` skin weights to `Torso`, bound to `BaymaxArmature`.
- Re-choreograph all 6 looping actions (`Idle`, `Listening`, `Looking`, `Thinking`, `Speaking`, `Error`) with:
  - Gentle left-right `Pelvis` weight shift + opposing `Spine`/`Chest` counter-sway + delayed `Head` follow-through + subtle `Thigh`/`Shin` knee/hip compensation keeping feet planted at `Z = 0`.
  - Full-arm expressive articulation from `Shoulder` -> `UpperArm` -> `Forearm` twist (turning palm toward viewer) -> `Hand` wrist wave -> individual finger splay/curl/ripple across `Idle`, `Listening`, `Looking`, `Thinking`, `Speaking`, and `Error`.
- Verify `tests/test_baymax_asset.py` checks `ChestScreen_Mesh` presence + `TEXCOORD_0` UVs + all 8 finger joints in `baymax.glb`.

### 2. State & Tool Event Payload (`src/baymax/state.py`, `src/baymax/voice.py`)
- Add optional `chest_screen: dict[str, object] | None = None` and `clear_chest_screen: bool = False` to `UIEvent`; expose `OverlayController.chest_screen` in `to_snapshot()["chest_screen"]`.
- Preserve existing behavior for callers that omit `chest_screen`; returning to `IDLE` automatically clears any transient tool screen (`chest_screen = None`).
- Add pure-Python helper `extract_chest_screen_from_tool_result(fn_name: str, raw_result: str) -> dict[str, object] | None` in `src/baymax/state.py`:
  - `log_health_note` with saved entry -> `{"mode": "pain_scale", "pain_scale": <int 0..10>}`.
  - `calculate_bmi` with valid `bmi` -> `{"mode": "bmi", "bmi": <float>, "unit": "kg/m^2"}`.
  - Invalid/error tool results -> `None` (never displays fabricated numbers).
- Add pure-Python helper `reply_asks_pain_scale(text: str) -> bool` in `src/baymax/voice.py` (matches `"scale of one to ten"`, `"scale of 1 to 10"`, `"rate your pain"`, `"pain scale"`) so when Baymax asks the user to rate their pain aloud, his chest lights up the unhighlighted 1-to-10 Pain Scale chart (`{"mode": "pain_scale", "pain_scale": None}`).
- Wire `voice.py` `_on_tool_result` for `log_health_note` and `calculate_bmi` to emit `chest_screen`, and keep it visible throughout `SPEAKING` until the turn ends in `IDLE`.

### 3. Three.js Backlit Chest Projection & Smooth Camera (`src/baymax/web/app.js`, `src/baymax/ui3d.py`)
- Locate `ChestScreen_Mesh` when `baymax.glb` loads; bind a dynamic `512x512` `CanvasTexture` on a transparent `MeshBasicMaterial` (`depthWrite: false`, `polygonOffset: true`, `toneMapped: false`) that fades opacity smoothly (`0 <-> 1`).
- Resolve effective screen mode: explicit `snapshot.chest_screen` takes priority; otherwise default `listening -> wave`, `looking -> scan`, `thinking -> scan`, `error -> error`, `idle -> off`, `speaking -> off` (or keep active tool screen).
- Render crisp procedural Canvas2D visuals with warm-white soft-feathered backlit glow matching both reference screenshots:
  - `scan`: vertical backlit glow + crisp human silhouette outline + gentle animated scan sweep line.
  - `pain_scale`: horizontal backlit glow + exact 2x5 expressive face 1-to-10 chart (`1-5` yellow, `6-8` orange, `9-10` red with teardrop & scrunched eyes) + subtle highlight ring on logged `pain_scale` (when `1..10`).
  - `bmi`: vertical backlit glow + body silhouette + real calculated BMI value (`BMI XX.X kg/m^2`).
  - `wave`: calm backlit acoustic pulse rings.
  - `error`: subtle clinical alert emblem.
- Smoothly nudge camera ~12% closer toward Baymax's chest when `scan`/`pain_scale`/`bmi` is active and the Health History drawer is closed; respect `Pause animation` and `prefers-reduced-motion` (freeze scan sweep and snap framing).
- Update `src/baymax/ui3d.py` `--demo` sequence to showcase `scan`, `pain_scale` (highlighted `pain_scale=4`), and `bmi` (`bmi=21.97`) alongside the upgraded finger/sway animations.

## Left to the Builder

- Exact Blender finger joint coordinates, keyframe timing curves, and `ChestScreen_Mesh` arc width tuned visually via Blender + Three.js renders.
- Exact Canvas2D vector coordinates for the human silhouette and 10 pain-scale face expressions matching the two reference screenshots.
