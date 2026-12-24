# Baymax

Local personal healthcare companion built with Python, Ollama (`medgemma2:e4b`), deterministic health tools, and a CPU-based hands-free voice pipeline (`openwakeword` + Silero VAD + `faster-whisper` + `pocket-tts`).

> **Disclaimer:** Baymax is an experimental personal assistant, not a doctor, and does not provide clinical diagnoses. Consult a qualified medical professional for serious or worsening symptoms.

## Current Capabilities

- **Phase 1 — Text CLI & Tool Calling (`baymax`)**
  - Interactive terminal chat backed by local Ollama (`medgemma2:e4b`) with optional `/think` reasoning toggle.
  - Deterministic tool registry (`src/baymax/tools.py`):
    - `calculate_bmi(weight_kg, height_cm)`
    - `log_health_note(note, pain_scale)` → appends to local `data/health_log.jsonl`
    - `get_recent_health_logs(limit)`
- **Phase 2A — Voice Pipeline (`faster-whisper` + `pocket-tts`)**
  - Speech-to-Text (`src/baymax/stt.py`): `faster-whisper` (`base.en`, `int8` on CPU) with domain `initial_prompt`.
  - Text-to-Speech (`src/baymax/tts.py`): `pocket-tts` (`temp=0.9`, `truncate=True`) voice cloning from a local reference clip.
  - Spoken response loop (`src/baymax/voice.py`): sends transcripts to `brain.run_turn` with spoken-English prompt rules, strips Markdown (`clean_for_speech`), and plays audio back.
- **Phase 2B — Hands-Free Mode (`baymax-voice`)**
  - Streaming Silero VAD (`src/baymax/vad.py`): ONNX speech endpointing with pre-roll buffer, spike filtering, and automatic stop on silence (`1.2s`).
  - Wake Word (`src/baymax/wake.py`): CPU `openwakeword` listener (auto-uses local `data/hey_bay_max.onnx` if present, otherwise falls back to `hey_jarvis`; `--threshold 0.45`, `patience=2`, post-turn `1.0s` cooldown) with support for custom `.onnx` wake models.

## Prerequisites

- Python `3.12` and [`uv`](https://docs.astral.sh/uv/)
- [Ollama](https://ollama.com/) running locally with `medgemma2:e4b` available
- For voice mode: a working microphone/speaker and a short WAV reference clip saved at `data/voice_ref.wav` (`data/` is gitignored)

## Setup & Usage

Install all dependencies (core + dev + voice):

```bash
uv sync
```

Run text CLI mode:

```bash
uv run baymax
```

Run hands-free voice mode (auto-uses `data/hey_bay_max.onnx` if present, otherwise falls back to `hey_jarvis`, threshold `0.45`):

```bash
uv run baymax-voice
```

Optional flags for voice mode:

```bash
uv run baymax-voice --wake data/hey_bay_max.onnx --threshold 0.5
uv run baymax-voice --manual  # Enter to start speaking, Silero VAD auto-stop
```

Test individual audio modules:

```bash
uv run python -m baymax.wake
uv run python -m baymax.stt
uv run python -m baymax.tts
```

## Testing & CI

Run unit tests locally:

```bash
uv run pytest -v
```

Voice packages (`faster-whisper`, `openwakeword`, `pocket-tts`, `sounddevice`) live under the `voice` dependency group so GitHub Actions stays lightweight without downloading PyTorch/PortAudio:

```bash
uv run --no-default-groups --group dev pytest -v
```

## Project Structure

```text
src/baymax/
├── brain.py   # Ollama chat loop + tool dispatch
├── cli.py     # Phase 1 text CLI
├── tools.py   # Deterministic BMI & local JSONL health log tools
├── vad.py     # Streaming Silero VAD ONNX wrapper & endpoint state machine
├── wake.py    # openWakeWord listener & trigger/cooldown gate
├── stt.py     # Microphone capture (VAD & PTT) + faster-whisper STT
├── tts.py     # Pocket TTS voice cloning + sounddevice playback
└── voice.py   # Hands-free & manual end-to-end voice loop
tests/
├── test_brain.py
├── test_tools.py
├── test_vad.py
├── test_voice.py
└── test_wake.py
```
