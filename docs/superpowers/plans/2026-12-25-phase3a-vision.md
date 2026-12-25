# Phase 3A: On-Demand Vision Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add on-demand single-snapshot vision (local image files and webcam capture) to Baymax using the existing Ollama `medgemma2:e4b` model across `vision.py`, `brain.py`, `cli.py`, and `voice.py` while keeping CI lightweight.

**Architecture:** A new `src/baymax/vision.py` module lazily imports Pillow and OpenCV to load local images or capture a single webcam frame, normalize orientation/color mode, resize the longest side to `<= 1024px`, and return in-memory JPEG `bytes` without touching disk. `brain.py` accepts optional `images` for the active turn only (never persisting image bytes in `history`), while `cli.py` adds `/image` and `/look` commands and `voice.py` adds explicit English phrase triggers with `--camera` and `--no-vision` flags.

**Tech Stack:** Python 3.12 (`uv`), `ollama>=0.6.5` (`medgemma2:e4b`), `pillow>=11.0.0`, `opencv-python-headless>=4.10.0`, `pytest>=9.2.0`.

**Spec:** `docs/superpowers/specs/2026-12-25-phase3a-vision-design.md`

## Global Constraints

- Python `>=3.12,<3.13`, managed by `uv`; vision dependencies live exclusively in `[dependency-groups] vision` (`opencv-python-headless>=4.10.0`, `pillow>=11.0.0`) and are added to `[tool.uv] default-groups = ["dev", "voice", "vision"]`.
- `.github/workflows/ci.yml` (`uv run --no-default-groups --group dev pytest -v`) remains unchanged; every `baymax.*` module must import cleanly without `PIL` or `cv2` installed, and CI verification must run with `uv run --isolated --no-default-groups --group dev pytest -v`.
- Images are processed strictly in memory as JPEG bytes (max longest side `1024px`, default quality `85`), never written to disk and never stored in conversation `history`.
- `brain.py` keeps `MODEL_NAME = "medgemma2:e4b"`, `keep_alive="15m"`, and `options={"num_ctx": 4096}`.
- `baymax` CLI copy and `SYSTEM_PROMPT` stay in Indonesian; `baymax-voice` spoken replies and `VOICE_SYSTEM_PROMPT` stay in concise spoken English without Markdown. Both prompts prohibit clinical diagnosis from photos.
- All commands and path parsing must work on Windows PowerShell 5.1 (preserve backslashes, support quoted paths with spaces).

## Review Focus

- **Windows backslash and quoted paths with spaces in CLI `/image`:** `/image C:\Users\Mr.R\rash.jpg apa ini?` and `/image "C:\Users\Mr.R\My Pictures\obat 1.png" ini obat apa?` must keep backslashes intact and keep quoted spaces in the path token (pinned in Task 3).
- **Image bytes leaking into multi-turn `history`:** After a vision turn, `history` must contain only text dicts with no `"images"` key so follow-up turns never resend old bytes or bloat `num_ctx: 4096` (pinned in Task 2).
- **Webcam handle leak on open/read failure:** When `cap.isOpened()` is `False`, or when `cap.read()` returns `(False, None)` or raises an exception, `cap.release()` must still execute in `finally` (pinned in Task 1).
- **Non-RGB PNG alpha channels and EXIF-rotated photos:** Encoding an `RGBA` PNG or EXIF-rotated JPEG must transpose orientation and convert to `RGB` instead of failing JPEG serialization (pinned in Task 1).
- **Voice vision false positives and camera-error / `--no-vision` fallback:** Everyday sentences (`"I see a doctor tomorrow"`, `"I feel dizzy when I look up"`, `"check my recent health logs"`) must not open the webcam; when a real vision phrase fires while `--no-vision` is set or camera capture raises `VisionError`, `voice.py` must return a clear spoken notice and skip invoking the LLM (pinned in Task 4).

---

### Task 1: Vision Dependency Group & `vision.py` Image/Webcam Pipeline

**Files:**
- Modify: `pyproject.toml`
- Create: `src/baymax/vision.py`
- Create: `tests/test_vision.py`

**Interfaces:**
- Consumes: none (stdlib + lazy-imported `PIL.Image`, `PIL.ImageOps`, `cv2`)
- Produces:
  - `VisionError(RuntimeError)`
  - `DEFAULT_MAX_DIMENSION = 1024`, `DEFAULT_JPEG_QUALITY = 85`, `DEFAULT_WARMUP_FRAMES = 5`
  - `SUPPORTED_IMAGE_EXTENSIONS = frozenset({".jpg", ".jpeg", ".png", ".webp", ".bmp"})`
  - `compute_resized_dimensions(width: int, height: int, max_dim: int = DEFAULT_MAX_DIMENSION) -> tuple[int, int]`
  - `encode_pil_image_to_jpeg(image: Any, *, max_dim: int = DEFAULT_MAX_DIMENSION, quality: int = DEFAULT_JPEG_QUALITY) -> bytes`
  - `load_image_bytes(path: str | Path, *, max_dim: int = DEFAULT_MAX_DIMENSION, quality: int = DEFAULT_JPEG_QUALITY) -> bytes`
  - `capture_webcam_bytes(camera_index: int = 0, *, warmup_frames: int = DEFAULT_WARMUP_FRAMES, max_dim: int = DEFAULT_MAX_DIMENSION, quality: int = DEFAULT_JPEG_QUALITY, capture_factory: Callable[[int], Any] | None = None, encode_frame: Callable[[Any, int, int], bytes] | None = None) -> bytes`

- [ ] **Step 1: Add `[dependency-groups] vision` to `pyproject.toml` and sync locally**

Add `vision = ["opencv-python-headless>=4.10.0", "pillow>=11.0.0"]` under `[dependency-groups]` and set `default-groups = ["dev", "voice", "vision"]` under `[tool.uv]`. Run `uv sync` so local tests can exercise real Pillow/OpenCV while CI remains isolated.

- [ ] **Step 2: Write failing tests in `tests/test_vision.py`**

```python
from io import BytesIO
import pytest
from baymax.vision import (
    DEFAULT_MAX_DIMENSION,
    VisionError,
    capture_webcam_bytes,
    compute_resized_dimensions,
    load_image_bytes,
)


def test_compute_resized_dimensions_scales_and_never_upscales():
    assert compute_resized_dimensions(800, 600, max_dim=1024) == (800, 600)
    assert compute_resized_dimensions(2048, 1024, max_dim=1024) == (1024, 512)
    assert compute_resized_dimensions(500, 2000, max_dim=1000) == (250, 1000)
    assert compute_resized_dimensions(10000, 1, max_dim=100) == (100, 1)
    with pytest.raises(ValueError):
        compute_resized_dimensions(0, 100)
    with pytest.raises(ValueError):
        compute_resized_dimensions(100, 100, max_dim=0)


def test_load_image_bytes_validates_missing_and_unsupported_files(tmp_path):
    with pytest.raises(FileNotFoundError):
        load_image_bytes(tmp_path / "missing.jpg")

    txt_file = tmp_path / "notes.txt"
    txt_file.write_text("not an image", encoding="utf-8")
    with pytest.raises(ValueError):
        load_image_bytes(txt_file)


def test_load_image_bytes_resizes_rgba_and_applies_exif_orientation(tmp_path):
    Image = pytest.importorskip("PIL.Image")

    rgba_path = tmp_path / "alpha.png"
    Image.new("RGBA", (2000, 1000), (255, 0, 0, 128)).save(rgba_path, format="PNG")
    jpeg_bytes = load_image_bytes(rgba_path, max_dim=512)
    assert jpeg_bytes.startswith(b"\xff\xd8")
    with Image.open(BytesIO(jpeg_bytes)) as decoded:
        assert decoded.format == "JPEG"
        assert decoded.mode == "RGB"
        assert decoded.size == (512, 256)

    # EXIF orientation 6 rotates 90 deg CW: stored 400x200 becomes 200x400.
    exif_path = tmp_path / "rotated.jpg"
    raw_img = Image.new("RGB", (400, 200), (10, 20, 30))
    exif = raw_img.getexif()
    exif[274] = 6
    raw_img.save(exif_path, format="JPEG", exif=exif)
    rotated_bytes = load_image_bytes(exif_path, max_dim=DEFAULT_MAX_DIMENSION)
    with Image.open(BytesIO(rotated_bytes)) as decoded:
        assert decoded.size == (200, 400)


def test_load_image_bytes_raises_vision_error_on_corrupt_file(tmp_path):
    pytest.importorskip("PIL.Image")
    bad_file = tmp_path / "corrupt.jpg"
    bad_file.write_bytes(b"not-valid-jpeg-bytes")
    with pytest.raises(VisionError):
        load_image_bytes(bad_file)


class _FakeCapture:
    def __init__(self, *, opened=True, frames=None, raise_on_read=False):
        self._opened = opened
        self._frames = list(frames or [])
        self._raise_on_read = raise_on_read
        self.read_count = 0
        self.released = False

    def isOpened(self):
        return self._opened

    def read(self):
        self.read_count += 1
        if self._raise_on_read:
            raise RuntimeError("driver error")
        if self._frames:
            return self._frames.pop(0)
        return False, None

    def release(self):
        self.released = True


def test_capture_webcam_bytes_discards_warmup_and_releases_camera():
    cap = _FakeCapture(
        opened=True,
        frames=[(True, "warm1"), (True, "warm2"), (True, "final_frame")],
    )
    seen = []

    def fake_encode(frame, max_dim, quality):
        seen.append((frame, max_dim, quality))
        return b"\xff\xd8fake-jpeg"

    result = capture_webcam_bytes(
        camera_index=1,
        warmup_frames=2,
        max_dim=512,
        quality=80,
        capture_factory=lambda idx: cap if idx == 1 else None,
        encode_frame=fake_encode,
    )
    assert result == b"\xff\xd8fake-jpeg"
    assert cap.read_count == 3
    assert seen == [("final_frame", 512, 80)]
    assert cap.released is True


def test_capture_webcam_bytes_always_releases_on_open_or_read_failure():
    closed_cap = _FakeCapture(opened=False)
    with pytest.raises(VisionError):
        capture_webcam_bytes(capture_factory=lambda _: closed_cap)
    assert closed_cap.released is True

    failed_read_cap = _FakeCapture(opened=True, frames=[(False, None)])
    with pytest.raises(VisionError):
        capture_webcam_bytes(warmup_frames=0, capture_factory=lambda _: failed_read_cap)
    assert failed_read_cap.released is True

    crashing_cap = _FakeCapture(opened=True, raise_on_read=True)
    with pytest.raises(VisionError):
        capture_webcam_bytes(warmup_frames=0, capture_factory=lambda _: crashing_cap)
    assert crashing_cap.released is True
```

- [ ] **Step 3: Run tests to verify they fail**

Run: `uv run pytest tests/test_vision.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'baymax.vision'`

- [ ] **Step 4: Implement `src/baymax/vision.py`**

Implement the exact constants, `VisionError`, and functions listed in **Interfaces**:
- Lazy-import `PIL.Image`/`PIL.ImageOps` and `cv2` inside functions; translate `ImportError` into `VisionError` mentioning `uv sync --group vision`.
- In `encode_pil_image_to_jpeg`: run `ImageOps.exif_transpose(image)`. If mode has alpha (`RGBA`, `LA`, or `P` with transparency), composite onto an RGB white background; otherwise convert non-`RGB` modes with `.convert("RGB")`. Resize with `Image.Resampling.LANCZOS` only when `compute_resized_dimensions` differs from current size. Save as `"JPEG"` with `quality=quality` into `io.BytesIO()`.
- In `load_image_bytes`: validate `candidate.is_file()` (`FileNotFoundError`) and `candidate.suffix.lower() in SUPPORTED_IMAGE_EXTENSIONS` (`ValueError`) before importing Pillow so path validation works even without Pillow. Catch Pillow open/decode errors (`UnidentifiedImageError`, `OSError`) and raise `VisionError`.
- In `capture_webcam_bytes`: open via `capture_factory(camera_index)` (default `cv2.VideoCapture(camera_index)`), wrap everything in `try ... finally: cap.release()`. Raise `VisionError` if `not cap.isOpened()`, discard `max(0, int(warmup_frames))` reads, capture 1 frame, convert BGR to RGB (`frame[:, :, ::-1]`) -> `Image.fromarray(...)` -> `encode_pil_image_to_jpeg(...)` (or call `encode_frame` when injected). Wrap capture exceptions in `VisionError`.
- Add `if __name__ == "__main__":` CLI smoke runner supporting `--file <path>` or `--camera <int>` that prints the encoded byte count without writing any file to disk.

- [ ] **Step 5: Run tests in both full local and isolated CI environments**

Run: `uv run pytest tests/test_vision.py -v`
Expected: 6 passed.

Run: `uv run --isolated --no-default-groups --group dev pytest -v`
Expected: All pure-Python tests pass; Pillow-dependent tests skip cleanly via `importorskip`; zero failures.

- [ ] **Step 6: Commit Task 1**

```powershell
git add pyproject.toml uv.lock src/baymax/vision.py tests/test_vision.py
git commit -m "feat(vision): add in-memory image loader, webcam snapshot, and vision dependency group"
```

---

### Task 2: Multimodal `run_turn()` & Vision Prompt Rules in `brain.py`

**Files:**
- Modify: `src/baymax/brain.py`
- Modify: `tests/test_brain.py`

**Interfaces:**
- Consumes: `ollama.chat`
- Produces: `run_turn(history: list[dict], user_text: str, *, images: Sequence[bytes | Path | str] | None = None, think: bool = False, max_rounds: int = 5, system_prompt: str = SYSTEM_PROMPT) -> str`

- [ ] **Step 1: Write failing tests in `tests/test_brain.py`**

```python
def test_run_turn_passes_images_only_for_current_turn_and_excludes_from_history(monkeypatch):
    captured_messages = []

    def fake_chat(**kwargs):
        captured_messages.append([dict(m) for m in kwargs["messages"]])
        return _fake_response("Terlihat kemerahan ringan. Sebaiknya periksa ke dokter.")

    monkeypatch.setattr(brain, "chat", fake_chat)

    history: list[dict] = []
    reply1 = brain.run_turn(history, "Lihat ini", images=[b"\xff\xd8fake"])
    assert "kemerahan" in reply1
    assert captured_messages[0][-1] == {
        "role": "user",
        "content": "Lihat ini",
        "images": [b"\xff\xd8fake"],
    }
    assert history == [
        {"role": "user", "content": "Lihat ini"},
        {"role": "assistant", "content": reply1},
    ]
    assert "images" not in history[0]

    brain.run_turn(history, "Apakah berbahaya?")
    assert all("images" not in msg for msg in captured_messages[1])


def test_run_turn_omits_images_key_when_none_or_empty(monkeypatch):
    captured = []

    def fake_chat(**kwargs):
        captured.append([dict(m) for m in kwargs["messages"]])
        return _fake_response("OK")

    monkeypatch.setattr(brain, "chat", fake_chat)

    brain.run_turn([], "Halo", images=None)
    brain.run_turn([], "Halo lagi", images=[])
    assert "images" not in captured[0][-1]
    assert "images" not in captured[1][-1]


def test_system_prompt_includes_visual_safety_boundary():
    prompt_lower = brain.SYSTEM_PROMPT.lower()
    assert "gambar" in prompt_lower
    assert "diagnosis" in prompt_lower
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/test_brain.py -v`
Expected: FAIL with `TypeError: run_turn() got an unexpected keyword argument 'images'`

- [ ] **Step 3: Update `src/baymax/brain.py`**

- Update `SYSTEM_PROMPT` to add an Indonesian visual rule: when an image is attached, describe visible details cautiously without making a clinical diagnosis, never claim unable to see the attached image, and advise consulting a medical professional for concerning symptoms or medication checks.
- Update `run_turn` signature to add `images: Sequence[bytes | Path | str] | None = None`.
- Build `user_message: dict[str, Any] = {"role": "user", "content": user_text}`; attach `user_message["images"] = list(images)` only when `images` is truthy.
- Keep `history.append({"role": "user", "content": user_text})` unchanged so raw image bytes are never persisted in `history`.

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/test_brain.py -v`
Expected: All `test_brain.py` tests pass.

- [ ] **Step 5: Commit Task 2**

```powershell
git add src/baymax/brain.py tests/test_brain.py
git commit -m "feat(brain): support ephemeral per-turn images in run_turn"
```

---

### Task 3: Text CLI `/image` and `/look` Commands in `cli.py`

**Files:**
- Modify: `src/baymax/cli.py`
- Create: `tests/test_cli.py`

**Interfaces:**
- Consumes:
  - `baymax.brain.run_turn(history, user_text, *, images=None, think=False, ...)`
  - `baymax.vision.load_image_bytes(path)`
  - `baymax.vision.capture_webcam_bytes(camera_index=0)`
  - `baymax.vision.VisionError`
- Produces:
  - `DEFAULT_IMAGE_PROMPT: str`
  - `DEFAULT_LOOK_PROMPT: str`
  - `parse_args(argv: list[str] | None = None) -> argparse.Namespace` (`--camera`, `int`, default `0`)
  - `parse_cli_command(raw: str) -> tuple[str, str | None, str]` (kinds: `"image"`, `"look"`, `"think"`, `"exit"`, `"chat"`)
  - `main(argv: list[str] | None = None) -> None`

- [ ] **Step 1: Write failing tests in `tests/test_cli.py`**

```python
import pytest
from baymax import cli
from baymax.vision import VisionError


def test_parse_cli_command_handles_windows_paths_and_quoted_spaces():
    assert cli.parse_cli_command(r"/image C:\Users\Mr.R\rash.jpg apa ini?") == (
        "image",
        r"C:\Users\Mr.R\rash.jpg",
        "apa ini?",
    )
    assert cli.parse_cli_command(
        r'/image "C:\Users\Mr.R\My Pictures\obat 1.png" ini obat apa?'
    ) == (
        "image",
        r"C:\Users\Mr.R\My Pictures\obat 1.png",
        "ini obat apa?",
    )
    assert cli.parse_cli_command("/image photo.jpg") == (
        "image",
        "photo.jpg",
        cli.DEFAULT_IMAGE_PROMPT,
    )
    with pytest.raises(ValueError):
        cli.parse_cli_command("/image")


def test_parse_cli_command_handles_look_think_exit_and_chat():
    assert cli.parse_cli_command("/look") == ("look", None, cli.DEFAULT_LOOK_PROMPT)
    assert cli.parse_cli_command("/look cek ruam ini") == ("look", None, "cek ruam ini")
    assert cli.parse_cli_command("/think") == ("think", None, "")
    assert cli.parse_cli_command("exit") == ("exit", None, "")
    assert cli.parse_cli_command("Halo Baymax") == ("chat", None, "Halo Baymax")


def test_cli_parse_args_camera_default_and_override():
    assert cli.parse_args([]).camera == 0
    assert cli.parse_args(["--camera", "2"]).camera == 2


def test_cli_main_sends_images_and_recovers_from_vision_errors(monkeypatch, capsys):
    inputs = iter([
        "/image sample.jpg cek ini",
        "/look lihat tangan saya",
        "/look gagal kamera",
        "exit",
    ])
    monkeypatch.setattr("builtins.input", lambda _: next(inputs))
    monkeypatch.setattr(cli, "load_image_bytes", lambda path: b"img:" + str(path).encode())

    cam_calls = []

    def fake_capture(camera_index=0):
        cam_calls.append(camera_index)
        if len(cam_calls) == 1:
            return b"cam-bytes"
        raise VisionError("kamera tidak tersedia")

    monkeypatch.setattr(cli, "capture_webcam_bytes", fake_capture)

    turns = []

    def fake_run_turn(history, user_text, *, think=False, images=None):
        turns.append((user_text, images, think))
        return "Siap."

    monkeypatch.setattr(cli, "run_turn", fake_run_turn)

    cli.main(["--camera", "1"])

    assert cam_calls == [1, 1]
    assert turns == [
        ("cek ini", [b"img:sample.jpg"], False),
        ("lihat tangan saya", [b"cam-bytes"], False),
    ]
    assert "kamera tidak tersedia" in capsys.readouterr().out
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/test_cli.py -v`
Expected: FAIL with `AttributeError: module 'baymax.cli' has no attribute 'parse_cli_command'`

- [ ] **Step 3: Implement `/image`, `/look`, `parse_cli_command`, and `parse_args` in `src/baymax/cli.py`**

- Define `DEFAULT_IMAGE_PROMPT = "Jelaskan apa yang terlihat pada gambar ini secara singkat dan hati-hati."` and `DEFAULT_LOOK_PROMPT = "Jelaskan apa yang terlihat di depan kamera secara singkat dan hati-hati."`.
- Implement `parse_args(argv: list[str] | None = None) -> argparse.Namespace` with `--camera` (`type=int`, `default=0`).
- Implement `parse_cli_command(raw: str) -> tuple[str, str | None, str]`:
  - For `/image`, strip the `/image` prefix and extract the first token without destroying Windows backslashes: if the remainder starts with `"` or `'`, take everything up to the matching closing quote as the path (raising `ValueError` on unclosed quotes) and the rest stripped as the prompt; otherwise split on the first whitespace. Raise `ValueError` if no path is provided. Fall back to `DEFAULT_IMAGE_PROMPT` when prompt is empty.
  - For `/look`, strip the `/look` prefix; use `DEFAULT_LOOK_PROMPT` if remainder is empty.
- Update `main(argv: list[str] | None = None)` to use `parse_args(argv)` and `parse_cli_command(user_text)`, catch `(FileNotFoundError, ValueError, VisionError)` with an informative Indonesian message without exiting the loop, and pass `images=[jpeg_bytes]` to `run_turn()`. Update startup banner to mention `/image`, `/look`, `/think`, and `exit`.

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/test_cli.py -v`
Expected: 4 passed.

- [ ] **Step 5: Commit Task 3**

```powershell
git add src/baymax/cli.py tests/test_cli.py
git commit -m "feat(cli): add /image and /look commands with Windows path support"
```

---

### Task 4: Voice On-Demand Vision Trigger, Flags & README Documentation

**Files:**
- Modify: `src/baymax/voice.py`
- Modify: `tests/test_voice.py`
- Modify: `README.md`

**Interfaces:**
- Consumes:
  - `baymax.brain.run_turn(history, user_text, *, images=None, system_prompt=...)`
  - `baymax.vision.capture_webcam_bytes(camera_index=0)`
  - `baymax.vision.VisionError`
- Produces:
  - `VISION_PHRASES: tuple[str, ...]`
  - `VISION_DISABLED_REPLY: str`
  - `VISION_ERROR_REPLY: str`
  - `is_vision_command(text: str) -> bool`
  - `resolve_vision_images(user_text: str, *, vision_enabled: bool, camera_index: int = 0, capture_fn: Callable[[int], bytes] = capture_webcam_bytes) -> tuple[list[bytes] | None, str | None]`
  - Updated `parse_args(argv)` with `--camera` (`int`, default `0`) and `--no-vision` (`bool`, default `False`)

- [ ] **Step 1: Write failing tests in `tests/test_voice.py`**

```python
from baymax.vision import VisionError
from baymax.voice import (
    VISION_DISABLED_REPLY,
    VISION_ERROR_REPLY,
    VOICE_SYSTEM_PROMPT,
    is_vision_command,
    parse_args,
    resolve_vision_images,
)


def test_is_vision_command_matches_explicit_vision_phrases():
    assert is_vision_command("Baymax, look at this rash.") is True
    assert is_vision_command("Can you take a look at my wrist?") is True
    assert is_vision_command("What do you see here?") is True
    assert is_vision_command("Can you see this medicine bottle?") is True
    assert is_vision_command("Please use your camera.") is True
    assert is_vision_command("Take a photo of this.") is True


def test_is_vision_command_avoids_casual_speech_false_positives():
    assert is_vision_command("") is False
    assert is_vision_command("I see a doctor tomorrow.") is False
    assert is_vision_command("I feel dizzy when I look up.") is False
    assert is_vision_command("Check my recent health logs.") is False
    assert is_vision_command("I looked tired today.") is False


def test_voice_parse_args_camera_and_no_vision_flags():
    defaults = parse_args([])
    assert defaults.camera == 0
    assert defaults.no_vision is False

    custom = parse_args(["--camera", "2", "--no-vision"])
    assert custom.camera == 2
    assert custom.no_vision is True


def test_voice_system_prompt_acknowledges_vision_and_safety_boundary():
    prompt_lower = VOICE_SYSTEM_PROMPT.lower()
    assert "image" in prompt_lower or "snapshot" in prompt_lower
    assert "diagnos" in prompt_lower


def test_resolve_vision_images_handles_normal_disabled_and_camera_error():
    called = []

    def ok_capture(camera_index):
        called.append(camera_index)
        return b"\xff\xd8snap"

    assert resolve_vision_images("My head hurts", vision_enabled=True, capture_fn=ok_capture) == (None, None)
    assert called == []

    assert resolve_vision_images("Look at this", vision_enabled=False, capture_fn=ok_capture) == (
        None,
        VISION_DISABLED_REPLY,
    )
    assert called == []

    assert resolve_vision_images(
        "Look at this", vision_enabled=True, camera_index=2, capture_fn=ok_capture
    ) == ([b"\xff\xd8snap"], None)
    assert called == [2]

    def fail_capture(_camera_index):
        raise VisionError("no webcam")

    assert resolve_vision_images(
        "What do you see?", vision_enabled=True, capture_fn=fail_capture
    ) == (None, VISION_ERROR_REPLY)
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/test_voice.py -v`
Expected: FAIL with `ImportError: cannot import name 'is_vision_command' from 'baymax.voice'`

- [ ] **Step 3: Update `src/baymax/voice.py` and `README.md`**

In `src/baymax/voice.py`:
- Update `VOICE_SYSTEM_PROMPT` to state that when an image snapshot is attached, Baymax can see it and must describe observations cautiously without giving a clinical diagnosis.
- Add `VISION_PHRASES = ("look at this", "look at my", "take a look", "have a look", "what do you see", "can you see this", "check this out", "scan this", "use your camera", "take a photo", "take a picture")`, `VISION_DISABLED_REPLY = "Vision is disabled right now. Restart voice mode without the no vision option to use the camera."`, and `VISION_ERROR_REPLY = "I could not access the camera right now. Please check your webcam and try again."`.
- Add `is_vision_command(text: str) -> bool` using the same normalized word-boundary regex approach as `is_exit_command` (share a small `_normalize_command(text: str) -> str` helper).
- Add `resolve_vision_images(user_text: str, *, vision_enabled: bool, camera_index: int = 0, capture_fn: Callable[[int], bytes] = capture_webcam_bytes) -> tuple[list[bytes] | None, str | None]`: if `not is_vision_command(user_text)`, return `(None, None)`; if `not vision_enabled`, return `(None, VISION_DISABLED_REPLY)`; otherwise call `capture_fn(camera_index)` and return `([data], None)` or catch `VisionError` and return `(None, VISION_ERROR_REPLY)`.
- Add `--camera` (`int`, default `0`) and `--no-vision` (`action="store_true"`) to `parse_args(argv)`.
- In `main(argv)`: after `is_exit_command(user_text)` check, call `images, vision_notice = resolve_vision_images(user_text, vision_enabled=not args.no_vision, camera_index=args.camera)`. When `vision_notice` is not `None`, print and speak `vision_notice` and `continue` (do not call `run_turn`). Otherwise pass `images=images` to `run_turn(...)`.

In `README.md`:
- Add a **Phase 3A — On-Demand Vision** section documenting `src/baymax/vision.py`, `/image` and `/look` CLI commands, spoken English vision triggers in `baymax-voice`, `--camera` / `--no-vision` flags, `uv run python -m baymax.vision`, the `vision` dependency group, and updated project tree.

- [ ] **Step 4: Run full test suite (local and isolated CI)**

Run: `uv run pytest -v`
Expected: All tests across `test_brain.py`, `test_cli.py`, `test_tools.py`, `test_vad.py`, `test_vision.py`, `test_voice.py`, and `test_wake.py` PASS.

Run: `uv run --isolated --no-default-groups --group dev pytest -v`
Expected: All CI tests PASS (Pillow-only tests skip cleanly via `importorskip`, zero failures).

- [ ] **Step 5: Commit Task 4**

```powershell
git add src/baymax/voice.py tests/test_voice.py README.md
git commit -m "feat(voice): add on-demand vision triggers, camera flags, and Phase 3A docs"
```
