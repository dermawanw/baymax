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
