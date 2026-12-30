# Phase 5: Context-Driven Brain, Dynamic Gestures, Contextual Chest Screen & Bilingual 3D Chat Design

**Date:** 2026-12-29
**Scope:** Phase 5 (Replace template animations, irrelevant thinking-time chest scans, and manual command phrase dependencies with an LLM-driven bilingual Indonesian/English healthcare companion featuring strict anti-hallucination and medical-expert referral safeguards, 5 dynamic conversational gestures, contextual backlit chest projections, and inline text chat inside the 3D window).
**Design Read:** Reading this as an interactive 3D clinical-vinyl companion window for free-form bilingual voice and text health conversations, in a warm minimalist clinical-vinyl Baymax studio style, dial `1/2/2` (ENERGY 1 / RHYTHM 2 / MOTION 2).

## Intent & Why

After Phase 4B, three usability flaws made Baymax feel robotic rather than genuinely intelligent:
1. The chest projection automatically displayed a human body scan during every `THINKING` turn and audio bars during every `LISTENING` turn, even for unrelated open-ended questions.
2. `Speaking` always looped the same greeting wave clip regardless of what Baymax was saying.
3. Voice recognition (`base.en`), prompts, and window/camera controls relied on English-only transcription and hardcoded manual phrase lists instead of letting the local LLM understand open-ended questions (such as "kenapa penyebab ini terjadi?") and user intent naturally.

The user wants Baymax to answer free-form questions naturally in Indonesian or English, match its physical body gestures and chest projection strictly to conversation context, never hallucinate uncertain facts or dosages, and never replace a doctor (always advising consultation with qualified medical professionals).

## Goals, Non-Goals, and Anti-Goals

**Goals:**
- **Clean chest by default, contextual projection only:** Keep Baymax's curved chest screen completely off (pure white vinyl) during `IDLE`, `LISTENING`, `THINKING`, and ordinary `SPEAKING`. Only display a projection when truly relevant: `scan` strictly during active webcam capture (`LOOKING`), `pain_scale` when logging or explicitly asking pain scale, `bmi` on real `calculate_bmi` results, `summary` (title + up to 3 short points) when the LLM explicitly requests a visual summary card, and `error` on actual device errors.
- **Conversation-driven body gestures (no repeating wave template):** Add 5 distinct gesture clips in Blender (`Gesture_Wave`, `Gesture_Explain`, `Gesture_Comfort`, `Gesture_Nod`, `Gesture_Curious`) and make base `Speaking` a calm conversational posture. Play one-shot gestures (`Gesture_Wave`, `Gesture_Nod`) once and cross-fade smoothly into calm `Speaking` instead of looping endlessly. Keep 0.00 mm lower-body foot slide across all 11 clips.
- **Honest, context-aware bilingual brain without manual phrase lock-in:** Upgrade `SYSTEM_PROMPT` and `VOICE_SYSTEM_PROMPT` on local `medgemma2:e4b` (preserving Gemma-4's default sampling at `num_ctx: 4096`) so Baymax answers open-ended questions in the user's language (Indonesian or English), honestly admits uncertainty or unfamiliar drug names without hallucinating, never diagnoses or prescribes, always recommends seeing a doctor/pharmacist/medical professional for health topics, emits one inline `[gesture:<name>]` tag (stripped cleanly before display/speech/history), and invokes contextual tools (`inspect_camera`, `show_chest_screen`, `control_baymax`) in addition to deterministic health tools (`calculate_bmi`, `log_health_note`, `get_recent_health_logs`).
- **Multilingual voice STT & inline 3D chat:** Switch default `faster-whisper` model to already-cached multilingual `"small"` (`language=None` auto-detect ID/EN) and add a sleek, accessible inline "Ask Baymax" input bar + full readable reply display inside the 3D window backed by the shared `BaymaxSession` (works both in `baymax-voice --ui` and standalone `python -m baymax.ui3d`).
- **Preserve offline & CI guarantees:** 100% offline runtime, zero new Python/JS dependencies, 0% GPU rendering when minimized, full backward compatibility for existing CLI/voice shortcut helpers and `--ui-mode 2d`, and green headless CI (`uv run --isolated --no-default-groups --group dev pytest -v`).

**Non-Goals:**
- Swapping models between `qwen3:8b` and `medgemma2:e4b` at runtime (tested empirically: swapping causes 15-20s VRAM reload on 8 GB RTX 4060, and `medgemma2:e4b` with default temperature handles Indonesian/English reasoning, anti-hallucination, vision, and tool calling in a single resident 3.7 GB GPU model).
- Downloading online Indonesian cloud TTS APIs (must remain 100% offline and local).
- Replacing or deleting Phase 3B's `--ui-mode 2d` Tkinter overlay or existing CLI `/image` and `/look` commands.

**Anti-Goals:**
- Showing a body scan diagram on Baymax's chest during general `THINKING` or casual conversation.
- Looping the greeting wave during medical explanations or empathetic responses.
- Overriding `medgemma2:e4b`'s temperature to low values (`0.2-0.7`), which empirically causes Gemma-4's Ollama tool parser to stall or drop tool calls.
- Leaking raw `[gesture:...]` tags into spoken TTS audio, UI subtitles, or persisted chat history.
- Hallucinating dosages, unfamiliar drug names, lab values, or unexecuted actions, or omitting medical-expert referral on health topics.

## Constraints

- Python `>=3.12,<3.13` (`uv`), Ollama `medgemma2:e4b` with `options={"num_ctx": 4096}` (no temperature override), Blender 5.2.1 LTS, Three.js `0.170.0` offline vendored ESM.
- `baymax.glb` `<= 5 MB`, grounded at `Y = 0`, 11 clips (`Idle`, `Listening`, `Looking`, `Thinking`, `Speaking`, `Error`, `Gesture_Wave`, `Gesture_Explain`, `Gesture_Comfort`, `Gesture_Nod`, `Gesture_Curious`), 0.00 mm lower-body displacement (`Pelvis`, `Thigh_L/R`, `Shin_L/R`, `Foot_L/R`), `ChestScreen_Mesh` with `TEXCOORD_0` UVs.
- `antislop` DURING (`ENERGY 1 / RHYTHM 2 / MOTION 2`): zero em dashes (`\u2014`), zero external URLs, single `backdrop-filter` status dock surface (no extra glassmorphic panels), native `<form>`/`<input>`/`<button>` with visible accessible label, `min-height: 44px` controls, `:focus-visible`, `cursor: pointer`/`not-allowed`, `prefers-reduced-motion` and `Pause animation` compliance.
- Headless CI (`uv run --isolated --no-default-groups --group dev pytest -v`) installs zero GUI/voice/vision packages and passes completely.

## Approaches Considered

1. **Unified single-model `medgemma2:e4b` agentic session + inline `[gesture:...]` tags + contextual tools (`inspect_camera`, `show_chest_screen`, `control_baymax`) + 5 new Blender gesture clips + multilingual Whisper `small` + inline 3D chat** *(Selected)*
   - *Pros:* Zero VRAM model-swap lag (3.7 GB resident on RTX 4060), zero extra LLM round-trip for gestures (inline tag stripped cleanly), empirically verified anti-hallucination and Indonesian/English tool calling, works identically across voice and typed 3D chat, zero new packages.
   - *Cons:* Requires stripping all `[gesture:...]` tag occurrences defensively and injecting camera snapshots as ephemeral per-turn user messages (never saved to `history`).
2. **Dual-model router (`qwen3:8b` text + `medgemma2:e4b` vision)**
   - *Pros:* Slightly larger text-only parameter count.
   - *Cons:* Empirically hallucinated on a fake drug test (`Zyloprax-900`), ignored gesture tool calls, and causes 15-20s VRAM swap latency on an 8 GB GPU whenever vision runs.
3. **Separate `set_gesture()` tool call on every turn**
   - *Pros:* Uses tool schema for gestures too.
   - *Cons:* Forces 2 LLM round-trips on every single ordinary conversation turn, doubling response latency.

## Decided Design

### 1. Brain Honesty, Medical Safety, Ephemeral Tool Images & Gesture Parsing (`src/baymax/brain.py`)
- Add `VALID_GESTURES = frozenset({"wave", "explain", "comfort", "nod", "curious", "calm"})`.
- Add `extract_gesture_and_clean_reply(raw_text: str) -> tuple[str | None, str]` to capture the first valid `[gesture:<name>]` tag (case-insensitive) and remove every `[gesture:...]` tag occurrence cleanly from the text.
- Add `@dataclass(frozen=True) class ToolResultWithImages` (`text: str`, `images: tuple[bytes, ...] = ()`) so contextual tools like `inspect_camera` can attach ephemeral JPEG snapshots directly into the active turn's `messages` without ever storing image bytes in persistent `history`.
- Extend `run_turn()` with optional `extra_tools: dict[str, Callable[..., Any]] | None = None` and `on_gesture: Callable[[str | None], None] | None = None` while preserving full backward compatibility for existing callers and tests. Keep `options={"num_ctx": 4096}` (default Gemma-4 temperature).
- Upgrade `SYSTEM_PROMPT` with clear rules for: bilingual free-form Q&A (Indonesian/English matching user language), strict anti-hallucination (admit uncertainty/unknown medications), strict non-doctor boundary + mandatory recommendation to consult a doctor/pharmacist/medical professional on health topics, contextual tool invocation, and single opening `[gesture:...]` tag.

### 2. Shared Contextual Session & State Gesture Channel (`src/baymax/state.py`, `src/baymax/session.py`)
- Add `gesture: str | None = None` to `UIEvent` and `OverlayController` (exposed in `to_snapshot()["gesture"]`, cleared automatically on `IDLE`, `ERROR`, `LISTENING`, and `request_minimize()`, ignored when `suppressed`).
- Add `sanitize_chest_screen(payload: dict[str, object] | None) -> dict[str, object] | None` in `src/baymax/state.py` validating `pain_scale`, `bmi`, `scan`, `error`, and new `summary` (`title` <= 48 chars, `points` list of 1..3 non-empty strings <= 64 chars each).
- Create `src/baymax/session.py` (`BaymaxSession` + `TurnOutcome`):
  - Serializes concurrent voice + inline-3D-chat turns via a `threading.Lock`, sharing `history`.
  - Registers the 3 contextual runtime tools (`inspect_camera`, `show_chest_screen`, `control_baymax`) alongside `TOOL_REGISTRY`.
  - `inspect_camera`: checks `vision_enabled`; emits `LOOKING` with `chest_screen={"mode": "scan"}`, captures webcam JPEG via `capture_fn`, returns `ToolResultWithImages` so `medgemma2:e4b` sees the photo in the same turn, then returns to `THINKING`.
  - `show_chest_screen`: emits `chest_screen` (`pain_scale` or `summary`) or `clear_chest_screen=True` (`none`).
  - `control_baymax`: executes `close_health_panel` immediately and records `minimize` or `shutdown` as `pending_action` to run cleanly after Baymax delivers the reply.
  - Emits `SPEAKING` with full cleaned reply, parsed `gesture`, and any active contextual `chest_screen` (without truncating to 64 chars).

### 3. Multilingual Voice STT & Agentic Voice Loop (`src/baymax/stt.py`, `src/baymax/voice.py`)
- Change `BaymaxSTT.__init__` defaults to `model_size: str = "small"` and `language: str | None = None` (auto-detect Indonesian & English, using already-cached local `Systran/faster-whisper-small`), with bilingual `INITIAL_PROMPT`.
- Upgrade `VOICE_SYSTEM_PROMPT` to bilingual free-form Q&A, anti-hallucination, medical-expert referral, single `[gesture:...]` tag, and contextual tool rules (preserving existing required keywords for tests).
- Wire `run_voice_loop` to delegate conversational turns through `BaymaxSession` (while retaining exact-phrase fast shortcuts for backward compatibility), share the same `BaymaxSession` with `Baymax3DWindowApp` when `--ui` is enabled, and display full readable replies in the 3D window.

### 4. Blender 5.2 Conversational Gesture Library (`scripts/build_baymax_blender.py`)
- Keep all 6 state clips (`Idle`, `Listening`, `Looking`, `Thinking`, `Speaking`, `Error`) where `Speaking` becomes calm natural talking motion (subtle hand emphasis + soft plush breathing, no repeating wave!).
- Add 5 distinct gesture clips (`Gesture_Wave`, `Gesture_Explain`, `Gesture_Comfort`, `Gesture_Nod`, `Gesture_Curious`) with 0.00 mm lower-body displacement (`Pelvis`, `Thigh`, `Shin`, `Foot` untouched).
- Export regenerated `assets/baymax.blend` and `src/baymax/web/assets/baymax.glb` and verify all 11 clips + grounded feet in `tests/test_baymax_asset.py`.

### 5. Contextual Chest Screen, One-Shot Gestures & Inline 3D Chat (`src/baymax/ui3d.py`, `src/baymax/web/`)
- In `src/baymax/web/app.js`:
  - Remove automatic `thinking -> scan` and `listening -> wave` fallbacks in `resolveEffectiveChestScreen()`; chest screen stays `"off"` unless explicitly provided by `snapshot.chest_screen`, `state === "looking"` (`scan`), or `state === "error"` (`error`).
  - Add backlit `summary` card rendering (`title` + up to 3 wrapped points) on `ChestScreen_Mesh`.
  - Play conversation-matched clips during `speaking` based on `snapshot.gesture`, running `Gesture_Wave` and `Gesture_Nod` as `THREE.LoopOnce` that cross-fade smoothly into calm `Speaking` when finished.
- In `src/baymax/web/{index.html,styles.css,app.js}` & `src/baymax/ui3d.py`:
  - Expose `can_chat` in `to_snapshot()` / initial config and `BaymaxJsApi.send_message(text)` wired to `BaymaxSession` (active in both `baymax-voice --ui` and interactive `python -m baymax.ui3d`, hidden in `--demo`).
  - Add a calm, accessible inline `<form>` (`Ask Baymax...` input + `Send` button, 44px controls, visible accessible label, disabled while `thinking`/`looking`/`listening`, Escape blurs input or minimizes) inside the existing bottom `.status-bar` (maintaining single `backdrop-filter` surface, full readable scrollable reply text, WCAG AA >= 4.5:1, zero em dashes).
  - Update `ui3d.py --demo` to demonstrate clean blank chest during `THINKING`, contextual gestures (`wave`, `explain`, `comfort`, `curious`), `summary` chest screen, `scan` only on `LOOKING`, `pain_scale`, and `bmi`.

## Left to the Builder

- Exact Blender joint angles and timing for the 5 gesture clips tuned visually via Blender 5.2 renders.
- Exact Canvas2D line-wrapping spacing for the `summary` backlit chest projection verified in live Edge WebView2.
