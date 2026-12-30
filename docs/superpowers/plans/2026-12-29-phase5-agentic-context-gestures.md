# Phase 5: Context-Driven Brain, Dynamic Gestures, Contextual Chest Screen & Bilingual 3D Chat Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Upgrade Baymax from template animations, irrelevant thinking-time chest scans, and manual English-only phrase lists into an honest, context-aware bilingual (Indonesian/English) 3D companion with LLM-driven gestures, contextual chest projections, multilingual voice STT, and inline 3D window chat.

**Architecture:** A single resident local `medgemma2:e4b` brain (`src/baymax/brain.py`) emits a single stripped `[gesture:<name>]` tag alongside free-form honest answers and invokes contextual runtime tools (`inspect_camera`, `show_chest_screen`, `control_baymax`) orchestrated by a shared thread-safe `BaymaxSession` (`src/baymax/session.py`). Both `baymax-voice` (upgraded to multilingual Whisper `small`) and the native 3D window (`src/baymax/ui3d.py` + `src/baymax/web/`) share that session, driving 5 new Blender gesture clips (`Gesture_Wave`, `Gesture_Explain`, `Gesture_Comfort`, `Gesture_Nod`, `Gesture_Curious`) and keeping Baymax's chest clean pure-white vinyl except when genuinely projecting `scan`, `pain_scale`, `bmi`, `summary`, or `error`.

**Tech Stack:** Python `>=3.12,<3.13` (`uv`), Ollama (`medgemma2:e4b`), `faster-whisper` (`small`), Blender 5.2.1 LTS (`bpy`), `pywebview` (Edge WebView2), offline vendored Three.js `0.170.0`, `pytest`.

**Spec:** [2026-12-29-phase5-agentic-context-gestures-design.md](file:///C:/Users/Mr.R/baymax/docs/superpowers/specs/2026-12-29-phase5-agentic-context-gestures-design.md)

## Global Constraints

- Python `>=3.12,<3.13` managed by `uv`; zero new Python or JS dependencies; 100% offline runtime.
- `medgemma2:e4b` MUST use `options={"num_ctx": 4096}` without a low-temperature override so Gemma-4's Ollama tool parser remains reliable.
- Strict anti-hallucination and medical safety boundary: never invent facts/dosages/unfamiliar drug names, never diagnose clinically, and always advise consulting a doctor, pharmacist, or qualified medical professional for health questions.
- Headless CI (`uv run --isolated --no-default-groups --group dev pytest -v`) must remain 100% green without `pywebview`, `faster-whisper`, `pillow`, or `opencv`.
- `baymax.glb` `<= 5 MB`, grounded at `Y = 0`, 11 clips (`Idle`, `Listening`, `Looking`, `Thinking`, `Speaking`, `Error`, `Gesture_Wave`, `Gesture_Explain`, `Gesture_Comfort`, `Gesture_Nod`, `Gesture_Curious`), 0.00 mm lower-body displacement (`Pelvis`, `Thigh_L/R`, `Shin_L/R`, `Foot_L/R`), `ChestScreen_Mesh` with `TEXCOORD_0` UVs.
- `antislop` DURING (`ENERGY 1 / RHYTHM 2 / MOTION 2`): zero em dashes (`\u2014`), zero external URLs, at most 1-2 `backdrop-filter` elements, native `<form>`/`<input>`/`<button>`, `min-height: 44px`, `:focus-visible`, `cursor: pointer`/`not-allowed`, `prefers-reduced-motion` and `Pause animation` support.

## Review Focus

- **Repeated or misplaced `[gesture:...]` tags in LLM output:** Models occasionally emit `[gesture:curious]` at the start AND `[gesture:calm]` at the end or unknown `[gesture:dance]` tags; parser must pick the first valid gesture and strip ALL `[gesture:...]` tokens so raw tags never leak to TTS, UI, or `history`. (Pinned in Task 1)
- **Camera snapshot bytes leaking into multi-turn `history` or crashing when camera is disabled/missing:** Agentic `inspect_camera` must inject captured JPEG bytes only into the active turn's `messages` (never `history`) and gracefully report disabled/failed cameras back to the model without crashing the session. (Pinned in Task 1 & Task 2)
- **Race between inline 3D chat submission and active voice turn or empty/whitespace messages:** `BaymaxJsApi.send_message()` must ignore blank strings, reject overlapping submits cleanly while busy (`session.is_busy`), run turns off the UI thread, and serialize `history` access with a lock. (Pinned in Task 2 & Task 5)
- **Irrelevant or malformed `show_chest_screen` payloads from the LLM:** Invalid modes, empty `summary` points, non-finite/bool `pain_scale`, or huge text strings must be sanitized/clamped or rejected cleanly to `None` rather than breaking Canvas2D or triggering re-render loops; `THINKING` and `LISTENING` must keep the chest blank by default. (Pinned in Task 2 & Task 5)
- **Repeated wave animation or stuck `gesture` across turns:** One-shot gestures (`wave`, `nod`) must not loop indefinitely during long explanations, and `OverlayController` must clear `gesture` on `IDLE`/`LISTENING`/`ERROR`/`request_minimize()` and ignore updates while `suppressed`. (Pinned in Task 2 & Task 5)

---

### Task 1: Honest Bilingual Brain, Gesture Tag Parser & Ephemeral Tool Image Support

**Files:**
- Modify: `src/baymax/brain.py`
- Test: `tests/test_brain.py`

**Interfaces:**
- Produces in `src/baymax/brain.py`:
  - `VALID_GESTURES: frozenset[str] = frozenset({"wave", "explain", "comfort", "nod", "curious", "calm"})`
  - `@dataclass(frozen=True) class ToolResultWithImages: text: str; images: tuple[bytes, ...] = ()`
  - `extract_gesture_and_clean_reply(raw_text: str) -> tuple[str | None, str]`
  - `run_turn(history, user_text, *, images=None, think=False, max_rounds=5, system_prompt=SYSTEM_PROMPT, extra_tools=None, on_tool_call=None, on_tool_result=None, on_gesture=None) -> str`

- [ ] **Step 1: Write failing tests in `tests/test_brain.py`**

Add tests:
- `test_extract_gesture_and_clean_reply_strips_all_tags_and_validates_name`: asserts `"[gesture:explain] Kepala pusing... [gesture:calm]"` -> `("explain", "Kepala pusing...")`, `"[GESTURE:Wave] Halo!"` -> `("wave", "Halo!")`, `"[gesture:unknown] Halo"` -> `(None, "Halo")`, plain text -> `(None, "Halo")`.
- `test_run_turn_supports_extra_tools_with_ephemeral_images_and_strips_gestures`: registers an `extra_tools={"inspect_camera": ...}` returning `ToolResultWithImages("Snapshot captured.", (b"\xff\xd8snap",))`, asserts round 2 `messages` contains a user message with `"images": [b"\xff\xd8snap"]`, asserts `history` stores zero image bytes and zero `[gesture:...]` tags, asserts `on_gesture` receives `"explain"`, and asserts `options == {"num_ctx": 4096}` (no `temperature` override).
- `test_system_prompt_enforces_honesty_free_qa_and_expert_referral`: asserts `brain.SYSTEM_PROMPT` mentions anti-hallucination / admitting uncertainty, free-form questions, medical professional consultation, and `[gesture:`.

- [ ] **Step 2: Run targeted tests to verify RED**

Run: `uv run pytest tests/test_brain.py -v`
Expected: FAIL (`ImportError` / missing `extract_gesture_and_clean_reply` and `ToolResultWithImages`).

- [ ] **Step 3: Implement `VALID_GESTURES`, `ToolResultWithImages`, `extract_gesture_and_clean_reply`, updated `SYSTEM_PROMPT`, and `extra_tools`/`on_gesture` handling in `src/baymax/brain.py`**

- Compile `_GESTURE_TAG_RE = re.compile(r"\[\s*gesture\s*:\s*([a-zA-Z0-9_-]+)\s*\]", re.IGNORECASE)`.
- In `extract_gesture_and_clean_reply`, scan all matches, pick first lowercased name in `VALID_GESTURES`, strip all matches, normalize residual spaces around line breaks without mangling paragraphs.
- In `run_turn`: merge `active_tools = {**TOOL_REGISTRY, **(extra_tools or {})}` without mutating `TOOL_REGISTRY`. Pass `tools=list(active_tools.values())` and `options={"num_ctx": 4096}` to `chat(...)`. When a tool returns `ToolResultWithImages`, feed `result.text` into the `tool` message, pass `result.text` to `on_tool_result`, and if `result.images` is non-empty append an ephemeral `{"role": "user", "content": "[Live camera snapshot attached. Describe cautiously without clinical diagnosis.]", "images": list(result.images)}` to `messages` (never `history`). Before returning and before appending to `history`, run `gesture, clean_reply = extract_gesture_and_clean_reply(final_reply)` and call `on_gesture(gesture)` if set.
- Update `SYSTEM_PROMPT` with bilingual Indonesian/English open-ended Q&A, strict anti-hallucination (admit when uncertain or drug is unfamiliar), non-doctor medical-expert referral, contextual tools, and single opening `[gesture:...]` tag rule while preserving existing test markers (`gambar`, `diagnosis`, `calculate_bmi`, `log_health_note`, `get_recent_health_logs`).

- [ ] **Step 4: Run tests to verify GREEN**

Run: `uv run pytest tests/test_brain.py -v`
Expected: All tests in `tests/test_brain.py` PASS.

- [ ] **Step 5: Commit**

```powershell
git add src/baymax/brain.py tests/test_brain.py
git commit -m "feat(phase5): add honest bilingual prompt, gesture parser, and ephemeral camera tool support"
```

---

### Task 2: Gesture State Channel, Chest Screen Sanitizer & Shared `BaymaxSession`

**Files:**
- Modify: `src/baymax/state.py`
- Create: `src/baymax/session.py`
- Test: `tests/test_state.py`, `tests/test_session.py`

**Interfaces:**
- Consumes: `VALID_GESTURES`, `ToolResultWithImages`, `run_turn` from `src/baymax/brain.py`; `VisionError`, `capture_webcam_bytes` from `src/baymax/vision.py`.
- Produces in `src/baymax/state.py`:
  - `UIEvent.gesture: str | None = None`
  - `OverlayController.gesture: str | None` and `to_snapshot()["gesture"]`
  - `sanitize_chest_screen(payload: dict[str, object] | None) -> dict[str, object] | None` (validates `pain_scale`, `bmi`, `scan`, `error`, and `summary` with clamped `title` <= 48 chars and 1..3 `points` <= 64 chars each)
- Produces in `src/baymax/session.py`:
  - `@dataclass(frozen=True) class TurnOutcome: reply: str; gesture: str | None; pending_action: str | None; chest_screen: dict[str, object] | None`
  - `class BaymaxSession`:
    - `__init__(self, *, controller=None, system_prompt=SYSTEM_PROMPT, vision_enabled=True, camera_index=0, turn_fn=run_turn, capture_fn=capture_webcam_bytes, allow_window_control=True)`
    - `is_busy: bool` property
    - `run_user_turn(self, user_text: str, *, images=None, speak_fn=None, auto_idle=True) -> TurnOutcome`

- [ ] **Step 1: Write failing tests in `tests/test_state.py` and `tests/test_session.py`**

In `tests/test_state.py`:
- `test_gesture_and_summary_chest_screen_sanitization_and_lifecycle`: verifies `sanitize_chest_screen` accepts valid `summary` (`title`, 1..3 `points` clamped), rejects empty `summary` or unknown modes or bool/NaN `pain_scale`; verifies `OverlayController` exposes `gesture` on `SPEAKING`, clears it on `IDLE`/`LISTENING`/`ERROR`/`request_minimize()`, and ignores `gesture` when `suppressed`.

In `tests/test_session.py`:
- `test_session_agentic_inspect_camera_and_summary_screen_and_gesture`: simulates LLM invoking `inspect_camera`, `show_chest_screen(mode="summary", ...)`, and returning `[gesture:explain] ...`; verifies `LOOKING` + `scan` chest screen emitted during capture, JPEG bytes passed into `ToolResultWithImages`, `summary` chest screen emitted, `SPEAKING` emitted with full reply + `gesture="explain"`, and clean `IDLE` afterward.
- `test_session_handles_camera_disabled_or_error_and_control_baymax_actions`: verifies `inspect_camera` returns graceful text without crashing when `vision_enabled=False` or `capture_fn` raises `VisionError`; verifies `control_baymax("close_health_panel")` closes panel immediately; verifies `control_baymax("minimize")` and `control_baymax("shutdown")` emit reply first and return `pending_action` / trigger minimize or shutdown after `speak_fn`.
- `test_session_serializes_turns_and_ignores_blank_messages`: verifies blank input returns empty `TurnOutcome` without calling `turn_fn`, and `is_busy` reflects lock state cleanly.

- [ ] **Step 2: Run targeted tests to verify RED**

Run: `uv run pytest tests/test_state.py tests/test_session.py -v`
Expected: FAIL (`sanitize_chest_screen` and `baymax.session` not defined).

- [ ] **Step 3: Implement `gesture` & `sanitize_chest_screen` in `src/baymax/state.py` and `BaymaxSession` in `src/baymax/session.py`**

- In `state.py`: keep `extract_chest_screen_from_tool_result` passing through `sanitize_chest_screen`; store `self.gesture` on `OverlayController` (sanitized against `{"wave", "explain", "comfort", "nod", "curious", "calm"}`, cleared on `IDLE`, `LISTENING`, `ERROR`, and `request_minimize()`, ignored when `suppressed`).
- In `session.py`: build per-turn closures for `inspect_camera`, `show_chest_screen`, and (when `controller is not None and allow_window_control`) `control_baymax`. Reuse `parse_health_logs_tool_result` and `extract_chest_screen_from_tool_result` inside `_on_tool_call` / `_on_tool_result` so `calculate_bmi`, `log_health_note`, and `get_recent_health_logs` work identically for voice AND typed 3D chat. Strip Markdown cleanly via a small helper only when passing text to `speak_fn`, while keeping full readable text in `subtitle` (never truncating at 64 chars!).

- [ ] **Step 4: Run tests to verify GREEN**

Run: `uv run pytest tests/test_state.py tests/test_session.py -v`
Expected: All tests PASS.

- [ ] **Step 5: Commit**

```powershell
git add src/baymax/state.py src/baymax/session.py tests/test_state.py tests/test_session.py
git commit -m "feat(phase5): add gesture state channel, chest screen sanitizer, and shared BaymaxSession"
```

---

### Task 3: Multilingual Whisper STT & Agentic Voice Loop Integration

**Files:**
- Modify: `src/baymax/stt.py`
- Modify: `src/baymax/voice.py`
- Test: `tests/test_stt.py`, `tests/test_voice.py`

**Interfaces:**
- Consumes: `BaymaxSession`, `TurnOutcome` from `src/baymax/session.py`; `Baymax3DWindowApp(..., on_user_message=...)` (wired cleanly in Task 5; pass `session` cleanly).
- Produces:
  - `BaymaxSTT(model_size: str = "small", language: str | None = None)` in `src/baymax/stt.py`
  - Updated bilingual `VOICE_SYSTEM_PROMPT` and `run_voice_loop(..., session: BaymaxSession | None = None)` in `src/baymax/voice.py`

- [ ] **Step 1: Write failing tests in `tests/test_stt.py` and `tests/test_voice.py`**

In `tests/test_stt.py`:
- `test_stt_defaults_to_multilingual_small_model_and_auto_language`: inspects `BaymaxSTT.__init__` signature defaults (`model_size == "small"`, `language is None`) and verifies `transcribe()` passes `language=None` by default to `model.transcribe(...)` with bilingual `INITIAL_PROMPT`.

In `tests/test_voice.py`:
- `test_voice_system_prompt_is_bilingual_honest_and_gesture_aware`: asserts `VOICE_SYSTEM_PROMPT` includes anti-hallucination guidance, medical-professional referral, open-ended bilingual instruction, `[gesture:`, `inspect_camera`, `show_chest_screen`, `control_baymax` (while keeping existing `calculate_bmi`, `log_health_note`, `get_recent_health_logs`, `microphone`, `speaker`, `snapshot`, `diagnos`).
- `test_run_voice_loop_passes_extra_tools_emits_gesture_and_handles_agentic_minimize`: uses a fake `turn_fn` that inspects `extra_tools`, invokes `control_baymax("minimize")` + `on_gesture("explain")`, and returns a long (>100 char) Indonesian explanation; asserts `SPEAKING` event carries `gesture="explain"` and full untruncated `subtitle` (>64 chars), and `minimize_window=True` is emitted after `tts.speak(...)`.

- [ ] **Step 2: Run targeted tests to verify RED**

Run: `uv run pytest tests/test_stt.py tests/test_voice.py -v`
Expected: FAIL on new tests.

- [ ] **Step 3: Update `src/baymax/stt.py` and `src/baymax/voice.py`**

- In `stt.py`: set `def __init__(self, model_size: str = "small", language: str | None = None) -> None`, store `self.language = language`, pass `language=self.language` in `transcribe()`, and expand `INITIAL_PROMPT` with Indonesian & English health/command vocabulary while preserving every existing English phrase tested by `test_initial_prompt_includes_voice_vision_and_health_panel_phrases`.
- In `voice.py`: update `VOICE_SYSTEM_PROMPT` (bilingual, open-ended, honest/anti-hallucination, always advise consulting doctor/pharmacist/medical expert, single `[gesture:...]` tag, contextual tools). Refactor `run_voice_loop` to instantiate/use `BaymaxSession` (passing `turn_fn`, `capture_fn`, `controller`, `vision_enabled=not args.no_vision`, `camera_index=args.camera`, `system_prompt=VOICE_SYSTEM_PROMPT`) while keeping exact fast-path shortcuts (`is_exit_command`, `is_close_panel_command`, `is_minimize_command`, `is_vision_command`, `reply_asks_pain_scale`) intact for zero-latency obvious commands and full backward compatibility with all existing tests. Remove the `spoken[:64]` truncation so full replies appear in the 3D HUD.
- Note: accept `session` parameter cleanly so `voice.main()` creates ONE shared `BaymaxSession` for both voice loop and 3D window inline chat (wired in Task 5).

- [ ] **Step 4: Run tests to verify GREEN**

Run: `uv run pytest tests/test_stt.py tests/test_voice.py -v`
Expected: All tests PASS.

- [ ] **Step 5: Commit**

```powershell
git add src/baymax/stt.py src/baymax/voice.py tests/test_stt.py tests/test_voice.py
git commit -m "feat(phase5): upgrade STT to multilingual small and wire agentic session into voice loop"
```

---

### Task 4: Conversational Gesture Clips in Blender 5.2 (`build_baymax_blender.py` & `baymax.glb`)

**Files:**
- Modify: `scripts/build_baymax_blender.py`
- Regenerate: `assets/baymax.blend`, `src/baymax/web/assets/baymax.glb`
- Test: `tests/test_baymax_asset.py`

**Interfaces:**
- Produces in `src/baymax/web/assets/baymax.glb`:
  - 6 base clips (`Idle`, `Listening`, `Looking`, `Thinking`, `Speaking` as calm conversational talking, `Error`)
  - 5 conversational gesture clips (`Gesture_Wave`, `Gesture_Explain`, `Gesture_Comfort`, `Gesture_Nod`, `Gesture_Curious`)
  - 0.00 mm lower-body displacement across all 11 clips

- [ ] **Step 1: Write failing test in `tests/test_baymax_asset.py`**

Add `EXPECTED_GESTURE_CLIPS = {"Gesture_Wave", "Gesture_Explain", "Gesture_Comfort", "Gesture_Nod", "Gesture_Curious"}` and assert `EXPECTED_GESTURE_CLIPS.issubset(clip_names)` in `test_baymax_glb_exists_within_budget_and_contains_rig_and_all_state_clips`.

- [ ] **Step 2: Run asset test to verify RED**

Run: `uv run pytest tests/test_baymax_asset.py -v`
Expected: FAIL (`EXPECTED_GESTURE_CLIPS` not present in current `baymax.glb`).

- [ ] **Step 3: Update `build_animations()` in `scripts/build_baymax_blender.py` and regenerate assets in Blender 5.2**

- Change `Speaking` (120f/4.0s) into calm natural talking motion (gentle plush sway, soft breathing, subtle open-hand talking emphasis at waist/lower-chest height, ZERO repeated greeting wave!).
- Move the verified iconic *Big Hero 6* 00:19-00:24 single right-arm greeting wave into `Gesture_Wave` (105f/3.5s: smooth rise -> polite wave -> calm return to resting side, ideal for `THREE.LoopOnce`).
- Add `Gesture_Explain` (120f/4.0s): both forearms lifted gently outward at mid-torso with open welcoming palms and alternating soft finger articulation while torso sways gently (clear chest center for any optional summary card).
- Add `Gesture_Comfort` (120f/4.0s): warm empathetic slight forward lean (`Spine`/`Chest`), gentle reassuring head tilt, soft low comforting open hands, slow gentle nod and calm blink.
- Add `Gesture_Nod` (72f/2.4s): two clear, gentle affirming head nods with calm shoulder/hand settle (ideal for `THREE.LoopOnce`).
- Add `Gesture_Curious` (120f/4.0s): inquisitive 00:06 head tilt (`Head` rolled gently right then slightly forward/left), slight right forearm lift with gently spread fingers, soft plush sway.
- Run Blender 5.2 headless to regenerate `assets/baymax.blend` and `src/baymax/web/assets/baymax.glb`, remove any `assets/baymax.blend1`, render poses of `Gesture_Explain`, `Gesture_Comfort`, `Gesture_Curious`, `Gesture_Wave`, and visually inspect every PNG with `read_file`.

- [ ] **Step 4: Run asset test to verify GREEN**

Run: `uv run pytest tests/test_baymax_asset.py -v`
Expected: All 3 tests PASS (all 11 clips exist, grounded at `Y=0`, 0.00 mm lower-body displacement, GLB `<= 5 MB`).

- [ ] **Step 5: Commit**

```powershell
git add scripts/build_baymax_blender.py assets/baymax.blend src/baymax/web/assets/baymax.glb tests/test_baymax_asset.py
git commit -m "feat(phase5): add 5 conversational Baymax gesture clips and calm Speaking motion"
```

---

### Task 5: Contextual Chest Screen, One-Shot Gesture Mixer & Inline 3D Window Chat

**Files:**
- Modify: `src/baymax/ui3d.py`
- Modify: `src/baymax/voice.py` (pass shared `BaymaxSession` chat handler into `Baymax3DWindowApp`)
- Modify: `src/baymax/web/index.html`
- Modify: `src/baymax/web/styles.css`
- Modify: `src/baymax/web/app.js`
- Test: `tests/test_ui3d.py`

**Interfaces:**
- Consumes: `OverlayController.to_snapshot()["gesture"]`, `sanitize_chest_screen`, `BaymaxSession.run_user_turn`
- Produces:
  - `BaymaxJsApi(..., on_send_message: Callable[[str], bool] | None = None)` with `send_message(text: str) -> dict[str, object]` and `get_initial_state()` including `"can_chat": bool`
  - `Baymax3DWindowApp(..., on_user_message: Callable[[str], None] | None = None)`
  - Standalone `python -m baymax.ui3d` (without `--demo`) automatically creates a local `BaymaxSession` so users can immediately chat in Indonesian/English inside the 3D window!
  - `src/baymax/web/app.js`: clean blank chest during `thinking` and `listening`; `summary` chest screen renderer; gesture clip dispatcher with `THREE.LoopOnce` -> `Speaking` cross-fade for `wave` and `nod`; accessible inline chat form inside `.status-bar`.

- [ ] **Step 1: Write failing tests in `tests/test_ui3d.py`**

Add tests:
- `test_baymax_js_api_send_message_validates_empty_and_dispatches_callback`: asserts `api.get_initial_state()["can_chat"]` is `False` when `on_send_message=None` and `True` when provided; asserts blank/whitespace `send_message("   ")` returns `{"accepted": False}` without invoking callback; asserts valid message dispatches callback and returns `{"accepted": True}`.
- `test_web_app_keeps_chest_blank_on_thinking_supports_summary_gestures_and_inline_chat`: asserts `app.js` does NOT map `thinking` to `"scan"` or `listening` to `"wave"`; asserts `app.js` handles `"summary"`, all 5 gesture clip names (`Gesture_Wave`, `Gesture_Explain`, `Gesture_Comfort`, `Gesture_Nod`, `Gesture_Curious`), `THREE.LoopOnce`, and `send_message`; asserts `index.html` contains a native `<form>` + `<label>` + `<input>` + `<button type="submit">` for inline chat, zero em dashes, zero external URLs; asserts `styles.css` still has `<= 2` `backdrop-filter` declarations and `min-height: 44px` on interactive controls; asserts `_build_demo_steps()` showcases `gesture="wave"`, `gesture="explain"`, `gesture="comfort"`, and `mode="summary"`.

- [ ] **Step 2: Run targeted tests to verify RED**

Run: `uv run pytest tests/test_ui3d.py -v`
Expected: FAIL on new tests.

- [ ] **Step 3: Implement contextual chest screen, gesture mixer, and inline 3D chat across `ui3d.py`, `voice.py`, and `src/baymax/web/`**

- In `src/baymax/web/app.js`:
  - Fix `resolveEffectiveChestScreen()`: ONLY return explicit `uiState.chest_screen` (when `mode !== "off"`), or `{ mode: "scan" }` strictly when `uiState.state === "looking"`, or `{ mode: "error" }` when `uiState.state === "error"`; otherwise `{ mode: "off" }`!
  - Add `summary` backlit card rendering (`drawBacklitGlow` + wrapped `title` + up to 3 clean bullet lines in `#1A1D21` / `#0F766E` accent bar) and focus camera gently on `summary` too.
  - Add `GESTURE_CLIPS = { wave: "Gesture_Wave", explain: "Gesture_Explain", comfort: "Gesture_Comfort", nod: "Gesture_Nod", curious: "Gesture_Curious", calm: "Speaking" }` and `ONE_SHOT_GESTURES = new Set(["wave", "nod"])`.
  - When `uiState.state === "speaking"`, play the clip mapped from `uiState.gesture || "calm"`. If one-shot (`wave`/`nod`), set `action.setLoop(THREE.LoopOnce, 1); action.clampWhenFinished = false;` and attach a `mixer.addEventListener("finished", ...)` handler that smoothly cross-fades (`0.35s`) into calm `Speaking` (if still `speaking`) or `Idle`! Track turn gesture resets cleanly so a new `speaking` turn can trigger the same gesture fresh.
  - Wire inline `#chat-form` / `#chat-input` / `#chat-submit`: show only when `can_chat` is true; disable input/submit while `state` is `listening`, `looking`, or `thinking`; call `window.pywebview.api.send_message(text)` on submit and clear input cleanly; on `Escape`, blur focused `#chat-input` first before closing drawer or minimizing.
- In `src/baymax/web/index.html` & `styles.css`:
  - Expand `.subtitle-text` inside `.status-bar` to hold full readable multi-sentence replies (`max-height: 120px; overflow-y: auto; text-align: left` when long, centered when short) without clipping medical explanations.
  - Add accessible inline `<form id="chat-form" class="chat-form" hidden>` with visually accessible `<label for="chat-input">` (`class="sr-only"`), `<input id="chat-input" type="text" ... autocomplete="off">`, and `<button id="chat-submit" type="submit" class="chat-submit-btn">Send</button>` inside `.status-bar` (single `backdrop-filter` surface, `min-height: 44px`, `:focus-visible`, `cursor: pointer`/`not-allowed`, WCAG AA contrast >= 4.5:1, zero em dashes).
- In `src/baymax/ui3d.py` & `src/baymax/voice.py`:
  - Wire `BaymaxJsApi.send_message(text)` -> `on_send_message` -> background worker thread calling `session.run_user_turn(text, speak_fn=...)` (in `voice.py` when `--ui` is used, sharing `tts.speak`? Note: for typed chat inside `voice.py --ui`, keep typed chat responsive by running `session.run_user_turn(text, auto_idle=False)` or staying visible cleanly so user can read the answer without window vanishing immediately — let's keep `auto_idle=True` with `manual_open` or normal `hide_delay`, actually if the user typed in the 3D window, setting `controller.request_restore()` before running keeps the window open cleanly so they can read the full answer and ask follow-ups without it auto-minimizing on them mid-reading! That's awesome UX!).
  - In `ui3d.main()` (interactive mode without `--demo`), wire a live `BaymaxSession(controller=controller, show_idle=True)` so `uv run python -m baymax.ui3d` launches an interactive 3D Baymax you can immediately talk to by typing in Indonesian or English!
  - Update `_build_demo_steps()` to show clean blank chest during `THINKING`, contextual gestures (`wave`, `explain`, `comfort`, `curious`), `summary` chest screen, `scan` during `LOOKING`, `pain_scale`, and `bmi`.

- [ ] **Step 4: Run tests to verify GREEN**

Run: `uv run pytest tests/test_ui3d.py tests/test_voice.py tests/test_state.py -v`
Expected: All tests PASS.

- [ ] **Step 5: Commit**

```powershell
git add src/baymax/ui3d.py src/baymax/voice.py src/baymax/web/index.html src/baymax/web/styles.css src/baymax/web/app.js tests/test_ui3d.py
git commit -m "feat(phase5): make chest screen contextual, wire dynamic gestures, and add inline 3D chat"
```

---

### Task 6: Live Visual Verification, Documentation Update & Whole-Branch Review

**Files:**
- Modify: `README.md`

**Interfaces:**
- Consumes: Complete Phase 5 stack (`brain.py`, `session.py`, `state.py`, `stt.py`, `voice.py`, `ui3d.py`, `baymax.glb`, `src/baymax/web/*`).

- [ ] **Step 1: Update `README.md` to document Phase 5 capabilities**

Document bilingual free-form Q&A, anti-hallucination and medical-expert referral policy, conversational gesture clips, contextual backlit chest screens (clean by default, `scan`/`pain_scale`/`bmi`/`summary`), multilingual `faster-whisper` (`small`), and inline 3D chat (`uv run python -m baymax.ui3d`). Zero em dashes.

- [ ] **Step 2: Run live Edge WebView2 visual verification**

Capture and inspect with `read_file`:
1. `THINKING` state -> verify Baymax's chest is **100% pure-white vinyl** (NO body scan!).
2. `SPEAKING` with `gesture="explain"` + `summary` chest screen -> verify open-palm explain pose + crisp backlit summary card + full readable reply + visible inline chat input.
3. `SPEAKING` with `gesture="comfort"` + no chest screen -> verify empathetic posture + clean white chest.
4. `LOOKING` -> verify `scan` chest screen appears ONLY during actual scan.
5. Verify interactive click/submit of `#chat-input` + `Pause animation` + `js_errors == []`.

- [ ] **Step 3: Run full and CI-isolated test suites**

Run: `uv run pytest -v`
Expected: 100% PASS, 0 failures.

Run: `uv run --isolated --no-default-groups --group dev pytest -v`
Expected: 100% PASS (with optional dependency tests skipped cleanly), 0 failures.

- [ ] **Step 4: Commit `README.md` and run Whole-Branch Code Review**

```powershell
git add README.md
git commit -m "docs(phase5): document contextual brain, dynamic gestures, and inline 3D chat"
```

Dispatch fresh `research` subagent for whole-branch review across `8d8c06c..HEAD` checking spec adherence, Review Focus items, and `antislop` Delivery Gate; fix any Critical/Important findings via TDD in one pass, re-verify full + isolated suites, and finish via `finishing-a-development-branch`.
