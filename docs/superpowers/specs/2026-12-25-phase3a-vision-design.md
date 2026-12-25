# Phase 3A: On-Demand Vision Design

**Date:** 2026-12-25  
**Scope:** Phase 3A (On-Demand Vision for `medgemma2:e4b` across `vision.py`, `brain.py`, `cli.py`, `voice.py`, and optional `vision` dependencies). Phase 3B (visual state UI) is explicitly deferred as a separate subsequent project.

## Intent & Why

Baymax currently supports text chat with health tools (Phase 1) and hands-free spoken interaction (Phase 2). The local Ollama model `medgemma2:e4b` (`gemma4`, 7.5B Q4_K_M) already bundles a `clip` vision projector (`478.09M`), so Baymax can see images when needed without downloading a second model or changing stacks. On-demand single snapshots avoid continuous video processing overhead on a laptop GPU while keeping camera usage explicit and private.

## Goals, Non-Goals, and Anti-Goals

**Goals:**
- Capture or load a single image on demand, resize/encode it to in-memory JPEG bytes (longest side `<= 1024px`), and pass it to `medgemma2:e4b` via Ollama `chat()`.
- Support both local image files (fast deterministic testing and CLI usage) and single-frame webcam snapshots (CLI `/look` and explicit English voice triggers in `baymax-voice`).
- Keep GitHub Actions CI lightweight (`uv run --no-default-groups --group dev pytest -v`) without downloading OpenCV or Pillow.
- Enforce cautious medical boundaries (describe cautiously, never diagnose from photos) and memory-only photo handling (never write camera snapshots to disk, never persist raw image bytes in multi-turn `history`).

**Non-Goals:**
- Continuous webcam streaming, video recording, or background frame polling.
- Visual state UI / 2D-3D avatar rendering (deferred to Phase 3B).
- Saving captured photos to `data/` or attaching photos to `health_log.jsonl`.

**Anti-Goals:**
- Turning on the webcam silently without an explicit user trigger or leaving the camera handle open after an error.
- Retaining raw image bytes inside `history` across subsequent text turns (bloats `num_ctx: 4096`, increases latency, retains photos in memory).
- Letting `baymax-voice` hallucinate visual observations when `--no-vision` is active or webcam capture fails.

## Constraints

- Python `>=3.12,<3.13`, managed by `uv`.
- Existing Ollama model `medgemma2:e4b`, `ollama>=0.6.5`, `options={"num_ctx": 4096}`, `keep_alive="15m"`.
- CI runs `uv run --no-default-groups --group dev pytest -v` on `ubuntu-latest` with only core (`ollama`) + `dev` (`pytest`) installed; all modules must import cleanly without `PIL` or `cv2` installed.
- `baymax` CLI operates in Indonesian; `baymax-voice` operates in English (`faster-whisper` `base.en` + `pocket-tts` English voice cloning).
- Windows compatibility required (including backslash file paths and quoted paths with spaces in CLI `/image`).

## Approaches Considered

1. **Local image files only first (`pillow` only, `vision.py` + `brain.py` + `cli.py`)**
   - *Pros:* Fastest way to verify `medgemma2:e4b` vision behavior with minimal dependencies.
   - *Cons:* Leaves webcam capture and `baymax-voice` integration unfinished in a second design cycle.
2. **Complete Phase 3A package (local file + webcam snapshot + CLI & voice triggers, built/verified incrementally from file loader to webcam)** *(Selected)*
   - *Pros:* Shares one in-memory resize/encode pipeline across local files and webcam snapshots, delivers complete Phase 3A end-to-end while still verifying local files first.
   - *Cons:* Adds `opencv-python-headless` to the local `vision` dependency group upfront (mitigated by isolating it from CI via `[dependency-groups] vision`).
3. **Always-on webcam background worker capturing latest frame continuously**
   - *Rejected:* Violates laptop GPU/battery, privacy, and explicit on-demand constraints.

## Decided Design

- **Dependency Group (`pyproject.toml`):**
  - Add `[dependency-groups] vision = ["opencv-python-headless>=4.10.0", "pillow>=11.0.0"]`.
  - Include `"vision"` in `[tool.uv] default-groups = ["dev", "voice", "vision"]`.
  - Keep `.github/workflows/ci.yml` unchanged (`--no-default-groups --group dev`).

- **Vision Module (`src/baymax/vision.py`):**
  - Lazy-import `PIL` and `cv2` inside functions; raise `VisionError(RuntimeError)` with an actionable message if missing or if image/camera I/O fails.
  - Pure-Python dimension calculator `compute_resized_dimensions(width, height, max_dim=1024)` (never upscales, preserves aspect ratio, minimum side `1`).
  - `encode_pil_image_to_jpeg(image, *, max_dim=1024, quality=85) -> bytes`: applies EXIF orientation transpose, converts non-RGB modes (e.g., RGBA/palette) safely to RGB, resizes with `LANCZOS` if larger than `max_dim`, encodes JPEG into `io.BytesIO` (never touches disk).
  - `load_image_bytes(path, *, max_dim=1024, quality=85) -> bytes`: validates file exists and supported extension (`.jpg`, `.jpeg`, `.png`, `.webp`, `.bmp`), returns in-memory JPEG bytes.
  - `capture_webcam_bytes(camera_index=0, *, warmup_frames=5, max_dim=1024, quality=85) -> bytes`: opens camera, checks `isOpened()`, discards `warmup_frames` reads, captures 1 frame, converts BGR→RGB, encodes to JPEG bytes, and **always** calls `release()` in `finally`.
  - Standalone `python -m baymax.vision` smoke test (`--file <path>` or `--camera <index>`) printing encoded byte size without saving to disk.

- **Brain (`src/baymax/brain.py`):**
  - Extend `run_turn(..., images: Sequence[bytes | Path | str] | None = None)`.
  - Attach `"images": list(images)` only to the current turn's user message sent to `ollama.chat()` when `images` is non-empty.
  - Append only `{"role": "user", "content": user_text}` (without `"images"`) and assistant reply to `history`.
  - Update `SYSTEM_PROMPT` with Indonesian guidance for cautious visual observation without clinical diagnosis.

- **Text CLI (`src/baymax/cli.py`):**
  - Add `parse_args(argv)` supporting `--camera <index>` (default `0`).
  - Add `/image <path> [pertanyaan]` (supporting Windows backslashes and quoted paths with spaces) and `/look [pertanyaan]` (single webcam snapshot) with sensible Indonesian default prompts when `[pertanyaan]` is omitted.
  - Catch `FileNotFoundError`, `ValueError`, and `VisionError` cleanly without terminating the CLI loop.

- **Voice Loop (`src/baymax/voice.py`):**
  - Update `VOICE_SYSTEM_PROMPT` to acknowledge on-demand visual snapshots and prohibit clinical diagnosis from images.
  - Add `is_vision_command(text: str) -> bool` using normalized word-boundary phrase matching (e.g., `"look at this"`, `"look at my"`, `"take a look"`, `"have a look"`, `"what do you see"`, `"can you see this"`, `"check this out"`, `"scan this"`, `"use your camera"`, `"take a photo"`, `"take a picture"`), evaluated after `is_exit_command()`.
  - Add `--camera <index>` (default `0`) and `--no-vision` flags to `parse_args(argv)`.
  - When a vision phrase triggers: if `--no-vision` is active, speak a short notice and skip calling the LLM; otherwise capture 1 snapshot via `capture_webcam_bytes(args.camera)`, pass `images=[jpeg_bytes]` to `run_turn()`, and on `VisionError` speak a concise camera error notice without crashing or invoking the LLM.

## Left to the Builder

- Exact error copy phrasing (Indonesian in `cli.py` / `vision.py`, concise natural spoken English in `voice.py`), helper factoring for testability, and `README.md` documentation updates.
