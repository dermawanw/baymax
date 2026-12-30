# Baymax

Local bilingual (English & Indonesian) 3D Desktop Voice Companion engineered to conform to the [Baymax Master Design Bible & Technical Specification](docs/baymax_master_design_bible_technical_specification.md). Runs locally on an **NVIDIA RTX 4060 Laptop (8 GB VRAM, 32 GB RAM)** with heavy LLM and TTS fine-tuning offloaded to self-contained **Google Colab L4 (24 GB VRAM)** notebooks.

> **Medical Safety Disclaimer:** Baymax is an educational personal healthcare companion, never a licensed doctor, diagnostician, or prescriber. For any medical emergency (chest pain, severe difficulty breathing, fainting, heavy bleeding, stroke warning signs, self-harm, or pain rated 9-10), call local emergency services (`112` / `119`) or go to the nearest ER immediately.

---

## Architecture Overview

```text
Microphone
  -> wake.py   (openWakeWord: data/hey_bay_max.onnx -> WAKE + vinyl_rub SFX)
  -> stt.py    (Silero VAD + bilingual Faster-Whisper small, auto EN/ID)
  -> router.py (Pre-LLM deterministic guardrails: 112/119 Red-Flag Emergency,
                Voice Exit Lock until "I am satisfied with my care" /
                "Saya puas dengan perawatan saya", Pain Trigger "Ow"/"Aduh")
  -> rag.py    (Offline BM25 Medical RAG grounded in NLM MedlinePlus, WHO, Kemenkes RI)
  -> brain.py  (Ollama MedGemma + Section 4 persona guard + SQLite tools.py)
  -> tts.py    (Open-licensed Piper ONNX drop-ins in data/voices/ or local TTS
                + < 3 Hz low-pass RMS speech envelope)
  -> sfx.py    (Non-blocking Foley mixer: vinyl_rub, scan_chime, ui_pop, air_release)
  -> bridge.py (RFC 6455 WebSocket + IPC: 10 Animation States & 5 Chest Display Modes)
  -> ui3d.py   (Native pywebview + offline Three.js PBR studio & 1024x1024 Backlit Chest)
```

---

## Key Capabilities (Design Bible Conformance)

- **Deterministic Pre-LLM Safety & Dialog Router (`src/baymax/router.py`):**
  - **Red-Flag Emergency Classifier (EN + ID):** Bypasses the LLM immediately for chest pain, severe breathing difficulty, fainting, heavy bleeding, stroke signs, self-harm, or pain scores `9-10` with immediate `112`/`119` & nearest ER escalation plus a high-contrast visual alert on the chest screen.
  - **Voice Exit Protocol:** Refuses deactivation (*"I cannot deactivate until you say you are satisfied with your care."* / *"Saya tidak dapat dinonaktifkan sebelum Anda mengatakan bahwa Anda puas dengan perawatan Anda."*) until explicit confirmation, then transitions into `Deactivating` with `air_release` Foley SFX.
  - **Pain Trigger:** *"Ow"*, *"Ouch"*, *"Aduh"*, or acute *"Sakit"* immediately transitions `Scanning` (`BODY_SCAN` + `scan_chime`) -> `PainScale` (`PAIN_SCALE` + `ui_pop`).
- **Bilingual Persona, SQLite Health Memory & Offline Medical RAG (`src/baymax/brain.py`, `src/baymax/tools.py`, `src/baymax/rag.py`):**
  - Enforces Design Bible Section 4A rules: zero English contractions (`I am`, `I cannot`, `It is`), polite formal Indonesian (`Saya`/`Anda`), 1-3 concise declarative spoken sentences, zero emojis/bullet lists, literal calm clinical empathy.
  - Local SQLite persistence (`data/health_log.db`) storing symptom/pain notes (`log_health_note`, `update_health_note`, `get_recent_health_logs`) and BMI history (`calculate_bmi`, `get_bmi_history`), with automatic non-destructive one-time import of legacy `data/health_log.jsonl`.
  - Offline BM25 Medical RAG over curated open-licensed references (`src/baymax/knowledge/medical_guidelines.json`, optional user overrides in `data/rag_corpus/`) with strict source attribution and abstention on unrelated queries.
- **10-State 3D Kinesics & 1024x1024 Backlit Chest Display (`scripts/build_baymax_blender.py`, `src/baymax/web/`, `src/baymax/bridge.py`):**
  - Blender 5.2 rigged full-body 3D Baymax (`MAT_Baymax_Vinyl <= 0.88` + Fresnel rim darkening against `#F4F6F9`), 8 articulated finger bones, `0.00 mm` lower-body foot slide, vertical eye-scale blink (`scale Y -> 0.05`), and `< 3 Hz` low-pass RMS procedural head nods during `Speaking`.
  - All **10 Canon Animation States**: `Idle`, `Wake`, `Listening`, `Scanning`, `PainScale`, `Speaking`, `Empathy`, `Confused`, `LowBattery`, `Deactivating`.
  - Offscreen `1024x1024` HTML5 `<canvas>` bound as `THREE.CanvasTexture` with warm cream `#FFF9EE` feathered emission mask supporting all **5 Canon Chest Display Modes**: `OFF`, `BODY_SCAN`, `PAIN_SCALE` (2x5 color-coded 1-10 faces with active highlight), `MEDICAL_DATA`, and `MEDIA_GUIDE`.
- **Foley SFX & Open-Licensed Local TTS (`src/baymax/sfx.py`, `src/baymax/tts.py`):**
  - Royalty-free procedural Foley WAV assets in `assets/sfx/` (`vinyl_rub.wav`, `scan_chime.wav`, `ui_pop.wav`, `air_release.wav`).
  - Automatic discovery of open-licensed Piper VITS `.onnx` + `.onnx.json` drop-in voices placed under `data/voices/` (CPU 0 MB VRAM), alongside local bilingual TTS normalization and `< 3 Hz` RMS envelope streaming.

---

## Local Setup & Usage

### Prerequisites
- Python `3.12` and [`uv`](https://docs.astral.sh/uv/)
- [Ollama](https://ollama.com/) running locally with `medgemma2:e4b` (or your fine-tuned `baymax-medgemma` via `BAYMAX_OLLAMA_MODEL`)
- Windows 10/11 Edge WebView2 Runtime for native 3D desktop window (`--ui`)
- Optional: Blender 5.2+ if editing `scripts/build_baymax_blender.py`

### Install & Run

```powershell
uv sync
```

Run hands-free voice mode with the 3D window (starts minimized, opens fullscreen on `"Hey Baymax"`):

```powershell
uv run baymax-voice --ui
```

Useful modes & flags:

```powershell
uv run baymax-voice --ui --show-idle            # Keep 3D window visible during standby
uv run baymax-voice --manual --ui               # Enter-to-talk with Silero VAD auto-stop
uv run baymax-voice --ui --ui-mode 2d           # Legacy 2D Tkinter edge overlay
uv run python -m baymax.ui3d                    # Standalone interactive 3D bilingual chat
uv run python -m baymax.ui3d --speak            # Standalone 3D chat with spoken replies
uv run python -m baymax.ui3d --demo --stay-open # Visual preview of states & chest screens
uv run baymax                                   # Text CLI (/image, /look, /think)
```

---

## Google Colab L4 Training Workflow (Offloaded from Local 8 GB GPU)

Never run LLM or TTS fine-tuning locally on the RTX 4060 Laptop (8 GB VRAM). Use the curated dataset pipeline and Colab L4 (24 GB VRAM) notebooks instead:

### 1. Build & Validate Bilingual Training Datasets

```powershell
# Offline dry-run validation (generates data/datasets/train.jsonl, val.jsonl, DATASET_CARD.md)
uv run python scripts/build_datasets.py --dry-run --max-samples 60

# Full Hugging Face curation (run in Colab or with `datasets` installed; opt-in NC via --include-nc)
python scripts/build_datasets.py --output-dir data/datasets --max-samples 2000
```

### 2. Fine-Tune MedGemma on Colab L4 -> Deploy GGUF `Q4_K_M` Locally
1. Open [notebooks/train_baymax_medgemma_l4.ipynb](notebooks/train_baymax_medgemma_l4.ipynb) in Google Colab on an **L4 GPU (24 GB VRAM)** runtime.
2. Add your Hugging Face token (with HAI-DEF terms accepted for `google/medgemma-2-E4B-it`) to Colab Secrets as `HF_TOKEN`.
3. Run all cells to fine-tune with 4-bit QLoRA (`bf16`), run automated persona/zero-contraction/red-flag evals, export `baymax-medgemma-q4_k_m.gguf` + `Modelfile.baymax`.
4. Download both files locally and register with Ollama:

```powershell
ollama create baymax-medgemma -f Modelfile.baymax
$env:BAYMAX_OLLAMA_MODEL = "baymax-medgemma"
uv run baymax-voice --ui
```

### 3. Fine-Tune Open-Licensed Bilingual Piper TTS on Colab L4 -> Drop into `data/voices/`
1. Open [notebooks/train_baymax_tts_l4.ipynb](notebooks/train_baymax_tts_l4.ipynb) in Google Colab on an **L4 GPU (24 GB VRAM)** runtime.
2. The notebook uses strictly open-licensed speech corpora (`parler-tts/libritts_r_filtered` `cc-by-4.0`, `google/fleurs` `id_id` `cc-by-4.0`, `rhasspy/piper-checkpoints` `MIT`) acoustically filtered to `110-145 Hz` calm baritone-tenor speakers (zero copyrighted actor voice cloning).
3. Download the exported `.onnx` + `.onnx.json` artifacts and drop them into `data/voices/`:
   - `data/voices/en_US-baymax-calm.onnx` and `data/voices/en_US-baymax-calm.onnx.json`
   - `data/voices/id_ID-baymax-calm.onnx` and `data/voices/id_ID-baymax-calm.onnx.json`

---

## Testing & Verification

Run the full unit and end-to-end bilingual test suite:

```powershell
uv run pytest -v
```

Simulate the lightweight headless CI environment (no PyTorch / audio / WebView2 packages):

```powershell
uv run --isolated --no-default-groups --group dev pytest -v
```

Regenerate 3D GLB assets or Foley SFX WAVs deterministically:

```powershell
blender --background --python scripts/build_baymax_blender.py
uv run python scripts/generate_sfx_assets.py
```

---

## Project Structure

```text
assets/
├── baymax.blend                              # Blender 5.2 rigged 3D Baymax source
└── sfx/                                      # Royalty-free Foley WAVs (vinyl_rub, scan_chime, ui_pop, air_release)
docs/
└── baymax_master_design_bible_technical_specification.md
notebooks/
├── train_baymax_medgemma_l4.ipynb            # Colab L4 QLoRA -> GGUF Q4_K_M + Modelfile.baymax
└── train_baymax_tts_l4.ipynb                 # Colab L4 open-licensed EN+ID Piper VITS -> ONNX
scripts/
├── build_baymax_blender.py                   # Blender 5.2 rig, 10-state clips & GLB export
├── build_datasets.py                         # Bilingual dataset curation, validation & DATASET_CARD.md
└── generate_sfx_assets.py                    # Deterministic Foley WAV generator
src/baymax/
├── brain.py                                  # Ollama chat loop, Section 4 persona guard & RAG injection
├── bridge.py                                 # Pure-Python RFC 6455 WebSocket + IPC 10-state bridge
├── cli.py                                    # Text CLI (/image, /look, /think)
├── knowledge/medical_guidelines.json         # Offline grounded bilingual medical RAG corpus
├── rag.py                                    # Offline BM25 Medical RAG with strict attribution
├── router.py                                 # Deterministic pre-LLM emergency, exit lock & pain router
├── session.py                                # Thread-safe session wiring router, RAG, tools & bridge
├── sfx.py                                    # Non-blocking Foley SFX player
├── state.py                                  # 10-state controller & 5-mode chest sanitizer
├── stt.py                                    # Silero VAD + bilingual Faster-Whisper STT
├── tools.py                                  # Local SQLite health logs, BMI history & JSONL migration
├── tts.py                                    # Piper ONNX discovery, local TTS & <3 Hz RMS envelope
├── ui.py                                     # Legacy 2D Tkinter edge overlay
├── ui3d.py                                   # Native pywebview 3D window host & asset server
├── vad.py                                    # Streaming Silero VAD ONNX wrapper
├── vision.py                                 # In-memory webcam snapshot & image preprocessing
├── voice.py                                  # Full end-to-end hands-free bilingual voice loop
├── wake.py                                   # openWakeWord listener (hey_bay_max.onnx)
└── web/                                      # Offline Three.js PBR studio, 1024px chest & baymax.glb
```
