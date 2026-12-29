# Phase 4B: Articulated Finger/Sway Animations & Backlit Chest Screen Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Upgrade Baymax's 3D Blender rig and all 6 state animations with individual finger articulation, wrist/palm turns, and gentle left-right body sway, and add a curved internal backlit chest projection screen (`ChestScreen_Mesh`) driven by live state and deterministic health tools.

**Architecture:** Add 8 finger bones and a UV-mapped, torso-skinned `ChestScreen_Mesh` in `scripts/build_baymax_blender.py` exported into `baymax.glb`. Extend `src/baymax/state.py` and `src/baymax/voice.py` with a pure-Python `chest_screen` event payload populated from `log_health_note`, `calculate_bmi`, and pain-scale questions, and render the soft-feathered warm-white backlit views (`scan`, `pain_scale`, `bmi`, `wave`, `error`) onto `ChestScreen_Mesh` via a dynamic `512x512` `CanvasTexture` in `src/baymax/web/app.js`.

**Tech Stack:** Python 3.12 (`uv`), Blender 5.2.1 LTS (`bpy`), Three.js `0.170.0` (vendored offline ESM), `pywebview`, `pytest`.

**Spec:** `docs/superpowers/specs/2026-12-29-phase4b-animations-chest-screen-design.md`

## Global Constraints

- Zero new third-party Python or JS dependencies; 100% offline runtime; headless CI (`uv run --no-default-groups --group dev pytest -v`) remains green.
- `baymax.glb` remains `<= 5 MB`, grounded at `Y = 0` in glTF space, containing all 6 clips (`Idle`, `Listening`, `Looking`, `Thinking`, `Speaking`, `Error`), all 8 finger joints, and `ChestScreen_Mesh` with `TEXCOORD_0` UVs.
- Real data only on the chest screen (C-5 / R-17); zero em dashes (R-02); respects `Pause animation` and `prefers-reduced-motion` (R-39).

---

### Task 1: Upgrade Blender Rig (8 Finger Bones), Curved `ChestScreen_Mesh`, and Sway/Finger Animations

**Files:**
- Modify: `scripts/build_baymax_blender.py`, `tests/test_baymax_asset.py`
- Regenerate: `assets/baymax.blend`, `src/baymax/web/assets/baymax.glb`

- [ ] **Step 1:** Add failing assertions in `tests/test_baymax_asset.py` verifying 8 finger joints (`Thumb_L/R`, `Index_L/R`, `Middle_L/R`, `Ring_L/R`) and `ChestScreen_Mesh` with `TEXCOORD_0` UVs exist in `baymax.glb`.
- [ ] **Step 2:** Run `uv run pytest tests/test_baymax_asset.py -v` and confirm RED.
- [ ] **Step 3:** Implement finger bones, knuckle-to-tip finger weights, torso-conforming UV-mapped `ChestScreen_Mesh` (skinned with matching `Pelvis`/`Spine`/`Chest` weights), and re-choreographed left-right sway + full arm-to-finger animations across all 6 clips in `scripts/build_baymax_blender.py`; rebuild via Blender 5.2 CLI and visually inspect rendered pose frames.
- [ ] **Step 4:** Verify `uv run pytest tests/test_baymax_asset.py -v` passes and commit.

### Task 2: Wire `chest_screen` Payload in State Machine & Voice Tools

**Files:**
- Modify: `src/baymax/state.py`, `src/baymax/voice.py`, `tests/test_state.py`, `tests/test_voice.py`

- [ ] **Step 1:** Add failing tests in `tests/test_state.py` (`extract_chest_screen_from_tool_result`, `UIEvent.chest_screen`, `to_snapshot()["chest_screen"]`, clear on `IDLE` / `request_minimize`) and `tests/test_voice.py` (`reply_asks_pain_scale`, `run_voice_loop` emitting `pain_scale` on `log_health_note` and pain questions, and `bmi` on `calculate_bmi`).
- [ ] **Step 2:** Run `uv run pytest tests/test_state.py tests/test_voice.py -v` and confirm RED.
- [ ] **Step 3:** Implement `chest_screen` support in `src/baymax/state.py` and tool/reply hooks in `src/baymax/voice.py`.
- [ ] **Step 4:** Verify `uv run pytest tests/test_state.py tests/test_voice.py -v` passes and commit.

### Task 3: Render Soft-Feathered Backlit Chest Screen in Three.js, Smooth Camera Push-In, & Demo

**Files:**
- Modify: `src/baymax/web/app.js`, `src/baymax/ui3d.py`, `tests/test_ui3d.py`, `README.md`

- [ ] **Step 1:** Add failing tests in `tests/test_ui3d.py` asserting `app.js` binds `ChestScreen_Mesh`, uses `CanvasTexture`, supports all chest screen modes (`scan`, `pain_scale`, `bmi`, `wave`, `error`), has zero external URLs / zero em dashes, and `ui3d.py` demo emits `pain_scale` and `bmi` chest screens.
- [ ] **Step 2:** Run `uv run pytest tests/test_ui3d.py -v` and confirm RED.
- [ ] **Step 3:** Implement curved backlit `CanvasTexture` renderer (matching both reference screenshots: vertical human silhouette scan + horizontal 2x5 expressive 1-to-10 Pain Scale chart + BMI + voice wave + error), smooth opacity fade, gentle camera push-in, updated `--demo`, and `README.md` docs.
- [ ] **Step 4:** Verify full local suite, CI-isolated suite, and live Windows 11 Edge WebView2 verification (rendering `scan` and `pain_scale` live on Baymax's chest with 0 JS errors), then commit.
