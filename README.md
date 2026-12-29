# Baymax

Local personal healthcare companion built with Python, Ollama (`medgemma2:e4b`), deterministic health tools, a CPU-based hands-free voice pipeline (`openwakeword` + Silero VAD + `faster-whisper` + `pocket-tts`), on-demand single-snapshot vision, a full-body 3D Baymax desktop window authored in Blender 5.2, and a lightweight 2D edge overlay fallback.

> **Disclaimer:** Baymax is an experimental personal assistant, not a doctor, and does not provide clinical diagnoses. Consult a qualified medical professional for serious or worsening symptoms.

## Current Capabilities

- **Phase 1 - Text CLI & Tool Calling (`baymax`)**
  - Interactive terminal chat backed by local Ollama (`medgemma2:e4b`) with optional `/think` reasoning toggle.
  - Deterministic tool registry (`src/baymax/tools.py`):
    - `calculate_bmi(weight_kg, height_cm)`
    - `log_health_note(note, pain_scale)` -> appends to local `data/health_log.jsonl`
    - `get_recent_health_logs(limit)`
- **Phase 2A - Voice Pipeline (`faster-whisper` + `pocket-tts`)**
  - Speech-to-Text (`src/baymax/stt.py`): multilingual `faster-whisper` (`small`, `int8` on CPU, `language=None` auto-detect Indonesian & English) with bilingual `initial_prompt`.
  - Text-to-Speech (`src/baymax/tts.py`): bilingual local voice cloning (auto-routes English replies to CPU `pocket-tts` + `data/voice_ref.wav` and Indonesian replies to high-fidelity GPU `Eempostor/F5-TTS-INDO-FINETUNE-V2` + `data/baymax_indo.wav` when CUDA is available, falling back cleanly on CPU-only machines).
  - Spoken response loop (`src/baymax/voice.py`): sends transcripts to the shared agentic `BaymaxSession`, strips Markdown (`clean_for_speech`), and plays audio back.
- **Phase 2B - Hands-Free Mode (`baymax-voice`)**
  - Streaming Silero VAD (`src/baymax/vad.py`): ONNX speech endpointing with pre-roll buffer, spike filtering, and automatic stop on silence (`1.2s`).
  - Wake Word (`src/baymax/wake.py`): CPU `openwakeword` listener (auto-uses local `data/hey_bay_max.onnx` if present, otherwise falls back to `hey_jarvis`; `--threshold 0.45`, `patience=2`, post-turn `1.0s` cooldown) with support for custom `.onnx` wake models.
- **Phase 3A - On-Demand Vision (`medgemma2:e4b`)**
  - In-memory Vision Pipeline (`src/baymax/vision.py`): loads local image files or captures a single webcam snapshot (10-frame exposure warmup and immediate camera release), normalizes EXIF orientation and color mode, resizes longest side to `<= 1024px`, and encodes JPEG bytes in memory without writing photos to disk.
  - Ephemeral Multimodal Brain (`src/baymax/brain.py`): sends `images` only on the active turn without retaining image bytes in multi-turn `history`, with non-diagnostic visual safety guidance.
  - CLI & Voice Triggers: `/image <path> [question]` and `/look [question]` in `baymax` CLI (`--camera`), plus explicit spoken English triggers with negation/non-visual guards and `--camera` / `--no-vision` flags in `baymax-voice`.
- **Phase 3B - 2D Floating Edge Overlay (`--ui --ui-mode 2d`)**
  - Decoupled State Layer (`src/baymax/state.py`): pure-Python `BaymaxState` (`IDLE`, `LISTENING`, `LOOKING`, `THINKING`, `SPEAKING`, `ERROR`) and thread-safe `OverlayController`.
  - Lightweight `tkinter` borderless edge badge (`src/baymax/ui.py`) with 64-bit Win32 `WS_EX_NOACTIVATE` + `WS_EX_TOOLWINDOW` and paginated Health History card.
- **Phase 4 & 5 - Context-Driven 3D Baymax Window, Dynamic Gestures, Contextual Chest Screen & Inline Bilingual Chat (`--ui`, default `--ui-mode 3d`, or interactive `python -m baymax.ui3d`)**
  - Blender 5.2 Rigged 3D Asset (`scripts/build_baymax_blender.py`, `assets/baymax.blend`, `src/baymax/web/assets/baymax.glb`): full-body clinical-vinyl 3D Baymax with articulated 8-finger hand rig, grounded left-right body sway (0.00 mm foot slide), 6 state clips (`Idle`, `Listening`, `Looking`, `Thinking`, `Speaking`, `Error`), 5 conversational gesture clips (`Gesture_Wave`, `Gesture_Explain`, `Gesture_Comfort`, `Gesture_Nod`, `Gesture_Curious`), and a torso-skinned curved UV screen (`ChestScreen_Mesh`).
  - Context-Driven Brain & Shared Session (`src/baymax/brain.py`, `src/baymax/session.py`): answers free-form Indonesian and English questions honestly without hallucinating facts or unknown drug dosages, always recommends consulting a doctor/pharmacist/medical professional for health topics, selects a matching body gesture per reply (playing one-shot `Gesture_Wave`/`Gesture_Nod` once instead of looping), and invokes contextual tools (`inspect_camera`, `show_chest_screen`, `control_baymax`) alongside `calculate_bmi`, `log_health_note`, and `get_recent_health_logs`.
  - Contextual Backlit Chest Projection: stays clean pure-white vinyl by default during `IDLE`, `LISTENING`, `THINKING`, and ordinary chat, lighting up only when relevant (`scan` during active camera capture, sequential 1-to-10 `pain_scale`, real `bmi`, concise `summary` cards, or device `error`).
  - Native Separate Desktop Window & Inline Chat (`src/baymax/ui3d.py`): `pywebview` (Windows Edge WebView2) serving a 100% offline Three.js PBR studio and clinical-vinyl HUD (`src/baymax/web/`) over loopback `127.0.0.1`, featuring an accessible inline "Ask Baymax" text input bar alongside voice controls, full readable reply display, paginated Health History drawer, `Pause animation`, `Minimize`, `Quit`, and 0% GPU rendering when minimized.

## Prerequisites

- Python `3.12` and [`uv`](https://docs.astral.sh/uv/)
- [Ollama](https://ollama.com/) running locally with `medgemma2:e4b` available
- For voice mode: a working microphone/speaker and a short WAV reference clip saved at `data/voice_ref.wav` (`data/` is gitignored)
- For vision mode (optional): a local webcam (or local `.jpg`/`.png`/`.webp`/`.bmp` files for CLI `/image`)
- For 3D window mode (default `--ui`): Windows 10/11 with Microsoft Edge WebView2 Runtime (pre-installed on Windows 11) and `ui3d` dependencies (`uv sync`)
- For editing/regenerating the 3D model (optional): Blender 5.2+ (`scripts/build_baymax_blender.py`)

## Setup & Usage

Install all dependencies (core + dev + voice + vision + ui3d):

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
uv run baymax-voice --ui  # 3D Baymax separate window (starts minimized, fullscreen on wake word)
```

Optional flags for voice mode:

```bash
uv run baymax-voice --ui --show-idle            # Open 3D window immediately and stay visible during IDLE
uv run baymax-voice --ui --hide-delay 5.0       # Auto-minimize 5 seconds after returning to IDLE
uv run baymax-voice --ui --ui-mode 2d --edge right  # Use legacy 2D Tkinter edge overlay
uv run baymax-voice --wake data/hey_bay_max.onnx --threshold 0.5
uv run baymax-voice --manual                    # Enter to start speaking, Silero VAD auto-stop
uv run baymax-voice --camera 0
uv run baymax-voice --no-vision
```

### Voice Commands Quick Reference (`baymax-voice`)

| Action | Example Spoken Phrases |
| --- | --- |
| On-demand webcam snapshot | *"Look at this"*, *"What do you see?"*, *"Can you see me?"*, *"Look again"*, *"Take a look at my wrist"* |
| Open Health History panel (`--ui`) | *"Show my recent health logs"*, *"Check my health history"* |
| Close Health History panel (`--ui`) | *"Close it"*, *"Dismiss"*, *"Close health logs"*, *"Hide health history"*, *"Close panel"* |
| Minimize Baymax to background (`--ui`) | *"Minimize"*, *"Minimize window"*, *"Hide Baymax"*, *"Step back"*, *"Baymax go to sleep"* |
| Log or calculate health data | *"Log a health note: mild headache, pain scale 3"*, *"Calculate my BMI, 65 kg, 172 cm"* |
| Exit session | *"I am satisfied with my care"*, *"Stop your system"*, *"Shut down"*, *"Goodbye Baymax"* |

Preview individual audio, vision, 2D overlay, and 3D window modules:

```bash
uv run python -m baymax.wake
uv run python -m baymax.stt
uv run python -m baymax.tts
uv run python -m baymax.vision --file path/to/image.jpg
uv run python -m baymax.vision --camera 0
uv run python -m baymax.ui --demo
uv run python -m baymax.ui3d                     # Interactive 3D Baymax window with live bilingual chat
uv run python -m baymax.ui3d --speak             # Interactive 3D Baymax chat with bilingual voice playback
uv run python -m baymax.ui3d --demo --stay-open  # Non-interactive demo of all gestures and chest screens
```

Regenerate `assets/baymax.blend` and `src/baymax/web/assets/baymax.glb` from Blender:

```bash
blender --background --python scripts/build_baymax_blender.py
```

## Testing & CI

Run the full unit test suite locally:

```bash
uv run pytest -v
```

Voice (`faster-whisper`, `openwakeword`, `pocket-tts`, `sounddevice`), vision (`pillow`, `opencv-python-headless`), and 3D UI (`pywebview`) packages live under separate dependency groups so GitHub Actions stays lightweight without downloading PyTorch/PortAudio/OpenCV/WebView bindings. Simulate the exact CI environment locally without modifying your `.venv`:

```bash
uv run --isolated --no-default-groups --group dev pytest -v
```

## Project Structure

```text
assets/
└── baymax.blend                  # Editable Blender 5.2 rigged 3D Baymax source
scripts/
└── build_baymax_blender.py       # Reproducible Blender bpy build & GLB export script
src/baymax/
├── brain.py                      # Ollama chat loop + honesty/safety prompt + gesture parser + tool dispatch
├── cli.py                        # Text CLI with /image, /look, and /think commands
├── session.py                    # Shared thread-safe agentic session (camera, chest screen, window tools)
├── state.py                      # Pure-Python Baymax state machine, gesture channel & chest sanitizer
├── tools.py                      # Deterministic BMI & local JSONL health log tools
├── ui.py                         # Legacy 2D borderless Tkinter Baymax edge overlay (--ui-mode 2d)
├── ui3d.py                       # Native pywebview 3D window host & loopback offline asset server
├── web/                          # 100% offline Three.js PBR studio, HUD, vendored ESM & baymax.glb
├── vision.py                     # In-memory image resize/encode & on-demand webcam snapshot
├── vad.py                        # Streaming Silero VAD ONNX wrapper & endpoint state machine
├── wake.py                       # openWakeWord listener & trigger/cooldown gate
├── stt.py                        # Microphone capture (VAD & PTT) + faster-whisper STT
├── tts.py                        # Pocket TTS voice cloning + sounddevice playback
└── voice.py                      # Hands-free & manual voice loop with vision and 3D/2D UI integration
tests/
├── test_baymax_asset.py
├── test_brain.py
├── test_cli.py
├── test_state.py
├── test_stt.py
├── test_tools.py
├── test_ui.py
├── test_ui3d.py
├── test_vad.py
├── test_vision.py
├── test_voice.py
└── test_wake.py
```
