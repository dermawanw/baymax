# Baymax

Local personal healthcare companion built with Python, Ollama (`medgemma2:e4b`), deterministic health tools, a CPU-based hands-free voice pipeline (`openwakeword` + Silero VAD + `faster-whisper` + `pocket-tts`), on-demand single-snapshot vision, and a zero-dependency floating desktop overlay.

> **Disclaimer:** Baymax is an experimental personal assistant, not a doctor, and does not provide clinical diagnoses. Consult a qualified medical professional for serious or worsening symptoms.

## Current Capabilities

- **Phase 1 - Text CLI & Tool Calling (`baymax`)**
  - Interactive terminal chat backed by local Ollama (`medgemma2:e4b`) with optional `/think` reasoning toggle.
  - Deterministic tool registry (`src/baymax/tools.py`):
    - `calculate_bmi(weight_kg, height_cm)`
    - `log_health_note(note, pain_scale)` -> appends to local `data/health_log.jsonl`
    - `get_recent_health_logs(limit)`
- **Phase 2A - Voice Pipeline (`faster-whisper` + `pocket-tts`)**
  - Speech-to-Text (`src/baymax/stt.py`): `faster-whisper` (`base.en`, `int8` on CPU) with domain `initial_prompt`.
  - Text-to-Speech (`src/baymax/tts.py`): `pocket-tts` (`temp=0.9`, `truncate=True`) voice cloning from a local reference clip.
  - Spoken response loop (`src/baymax/voice.py`): sends transcripts to `brain.run_turn` with spoken-English prompt rules, strips Markdown (`clean_for_speech`), and plays audio back.
- **Phase 2B - Hands-Free Mode (`baymax-voice`)**
  - Streaming Silero VAD (`src/baymax/vad.py`): ONNX speech endpointing with pre-roll buffer, spike filtering, and automatic stop on silence (`1.2s`).
  - Wake Word (`src/baymax/wake.py`): CPU `openwakeword` listener (auto-uses local `data/hey_bay_max.onnx` if present, otherwise falls back to `hey_jarvis`; `--threshold 0.45`, `patience=2`, post-turn `1.0s` cooldown) with support for custom `.onnx` wake models.
- **Phase 3A - On-Demand Vision (`medgemma2:e4b`)**
  - In-memory Vision Pipeline (`src/baymax/vision.py`): loads local image files or captures a single webcam snapshot (10-frame exposure warmup and immediate camera release), normalizes EXIF orientation and color mode, resizes longest side to `<= 1024px`, and encodes JPEG bytes in memory without writing photos to disk.
  - Ephemeral Multimodal Brain (`src/baymax/brain.py`): sends `images` only on the active turn without retaining image bytes in multi-turn `history`, with non-diagnostic visual safety guidance.
  - CLI & Voice Triggers: `/image <path> [question]` and `/look [question]` in `baymax` CLI (`--camera`), plus explicit spoken English triggers with negation/non-visual guards and `--camera` / `--no-vision` flags in `baymax-voice`.
- **Phase 3B - Floating Edge Overlay & Health History UI (`--ui`)**
  - Decoupled State Layer (`src/baymax/state.py`): pure-Python `BaymaxState` (`IDLE`, `LISTENING`, `LOOKING`, `THINKING`, `SPEAKING`, `ERROR`) and thread-safe `OverlayController` (hidden when idle by default, visible on summon, timed hide after `IDLE`/`ERROR`).
  - Borderless Always-on-Top Overlay (`src/baymax/ui.py`): zero-dependency `tkinter` floating Baymax face with 64-bit Win32 `WS_EX_NOACTIVATE` + `WS_EX_TOOLWINDOW` so it appears at the screen edge over maximized and borderless fullscreen apps without stealing focus (Windows DirectX/Vulkan exclusive fullscreen games bypass DWM overlays).
  - On-Demand Health History Card: automatically opens beside Baymax whenever `get_recent_health_logs` runs, with paginated newest-first cards (`< Prev` / `Next >`), Loading/Empty/Error states, `x` click close, right-click `"Quit Baymax"`, and voice close commands.

## Prerequisites

- Python `3.12` and [`uv`](https://docs.astral.sh/uv/)
- [Ollama](https://ollama.com/) running locally with `medgemma2:e4b` available
- For voice mode: a working microphone/speaker and a short WAV reference clip saved at `data/voice_ref.wav` (`data/` is gitignored)
- For vision mode (optional): a local webcam (or local `.jpg`/`.png`/`.webp`/`.bmp` files for CLI `/image`)
- For floating overlay mode (optional): Python `tkinter` (bundled with standard Python 3.12 on Windows)

## Setup & Usage

Install all dependencies (core + dev + voice + vision):

```bash
uv sync
```

Run text CLI mode (supports `/image <path> [question]`, `/look [question]`, `/think`, `exit`):

```bash
uv run baymax
uv run baymax --camera 0
```

Run hands-free voice mode (auto-uses `data/hey_bay_max.onnx` if present, otherwise falls back to `hey_jarvis`, threshold `0.45`):

```bash
uv run baymax-voice
uv run baymax-voice --ui  # With floating edge overlay + on-demand Health History card
```

Optional flags for voice mode:

```bash
uv run baymax-voice --wake data/hey_bay_max.onnx --threshold 0.5
uv run baymax-voice --manual  # Enter to start speaking, Silero VAD auto-stop
uv run baymax-voice --camera 0
uv run baymax-voice --no-vision
uv run baymax-voice --ui --edge left --hide-delay 4.0
uv run baymax-voice --ui --show-idle  # Keep Baymax badge visible during IDLE
```

### Voice Commands Quick Reference (`baymax-voice`)

| Action | Example Spoken Phrases |
| --- | --- |
| On-demand webcam snapshot | *"Look at this"*, *"What do you see?"*, *"Can you see me?"*, *"Look again"*, *"Take a look at my wrist"* |
| Open Health History card (`--ui`) | *"Show my recent health logs"*, *"Check my health history"* |
| Close Health History card (`--ui`) | *"Close it"*, *"Dismiss"*, *"Close health logs"*, *"Hide health history"*, *"Close panel"* |
| Log or calculate health data | *"Log a health note: mild headache, pain scale 3"*, *"Calculate my BMI, 65 kg, 172 cm"* |
| Exit session | *"I am satisfied with my care"*, *"Stop your system"*, *"Shut down"*, *"Goodbye Baymax"* |

Test individual audio, vision, and overlay UI modules:

```bash
uv run python -m baymax.wake
uv run python -m baymax.stt
uv run python -m baymax.tts
uv run python -m baymax.vision --file path/to/image.jpg
uv run python -m baymax.vision --camera 0
uv run python -m baymax.ui --demo
```

## Testing & CI

Run the full unit test suite locally:

```bash
uv run pytest -v
```

Voice (`faster-whisper`, `openwakeword`, `pocket-tts`, `sounddevice`) and vision (`pillow`, `opencv-python-headless`) packages live under separate dependency groups so GitHub Actions stays lightweight without downloading PyTorch/PortAudio/OpenCV. Simulate the exact CI environment locally without modifying your `.venv`:

```bash
uv run --isolated --no-default-groups --group dev pytest -v
```

## Project Structure

```text
src/baymax/
├── brain.py   # Ollama chat loop + tool dispatch/hooks + per-turn vision images
├── cli.py     # Text CLI with /image, /look, and /think commands
├── state.py   # Pure-Python Baymax state machine & health log event parser
├── tools.py   # Deterministic BMI & local JSONL health log tools
├── ui.py      # Borderless always-on-top Tkinter Baymax face & Health History card
├── vision.py  # In-memory image resize/encode & on-demand webcam snapshot
├── vad.py     # Streaming Silero VAD ONNX wrapper & endpoint state machine
├── wake.py    # openWakeWord listener & trigger/cooldown gate
├── stt.py     # Microphone capture (VAD & PTT) + faster-whisper STT
├── tts.py     # Pocket TTS voice cloning + sounddevice playback
└── voice.py   # Hands-free & manual voice loop with vision and overlay integration
tests/
├── test_brain.py
├── test_cli.py
├── test_state.py
├── test_stt.py
├── test_tools.py
├── test_ui.py
├── test_vad.py
├── test_vision.py
├── test_voice.py
└── test_wake.py
```
