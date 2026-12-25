from collections.abc import Callable
from io import BytesIO
from pathlib import Path
from typing import Any

DEFAULT_MAX_DIMENSION = 1024
DEFAULT_JPEG_QUALITY = 85
DEFAULT_WARMUP_FRAMES = 10
SUPPORTED_IMAGE_EXTENSIONS = frozenset({".jpg", ".jpeg", ".png", ".webp", ".bmp"})


class VisionError(RuntimeError):
    """Raised when vision dependencies, image decoding, or webcam capture fail."""


def compute_resized_dimensions(
    width: int,
    height: int,
    max_dim: int = DEFAULT_MAX_DIMENSION,
) -> tuple[int, int]:
    """Scale (width, height) proportionally so longest side <= max_dim without upscaling."""
    if width <= 0 or height <= 0 or max_dim <= 0:
        raise ValueError("width, height, dan max_dim harus lebih besar dari 0.")
    longest = max(width, height)
    if longest <= max_dim:
        return width, height
    scale = max_dim / longest
    if width >= height:
        return max_dim, max(1, round(height * scale))
    return max(1, round(width * scale)), max_dim


def _import_pillow():
    try:
        from PIL import Image, ImageOps, UnidentifiedImageError
    except ImportError as exc:
        raise VisionError(
            "Dependensi vision (Pillow) belum terpasang. Jalankan 'uv sync --group vision'."
        ) from exc
    return Image, ImageOps, UnidentifiedImageError


def encode_pil_image_to_jpeg(
    image: Any,
    *,
    max_dim: int = DEFAULT_MAX_DIMENSION,
    quality: int = DEFAULT_JPEG_QUALITY,
) -> bytes:
    """Normalize orientation/color mode, resize if needed, and encode a PIL image to JPEG bytes."""
    Image, ImageOps, _ = _import_pillow()

    img = ImageOps.exif_transpose(image)
    has_alpha = img.mode in {"RGBA", "LA"} or (
        img.mode == "P" and "transparency" in img.info
    )
    if has_alpha:
        rgba = img.convert("RGBA")
        background = Image.new("RGB", rgba.size, (255, 255, 255))
        background.paste(rgba, mask=rgba.getchannel("A"))
        img = background
    elif img.mode != "RGB":
        img = img.convert("RGB")

    target_size = compute_resized_dimensions(img.width, img.height, max_dim=max_dim)
    if target_size != img.size:
        img = img.resize(target_size, Image.Resampling.LANCZOS)

    buffer = BytesIO()
    img.save(buffer, format="JPEG", quality=quality)
    return buffer.getvalue()


def load_image_bytes(
    path: str | Path,
    *,
    max_dim: int = DEFAULT_MAX_DIMENSION,
    quality: int = DEFAULT_JPEG_QUALITY,
) -> bytes:
    """Load a local image file and return resized in-memory JPEG bytes."""
    candidate = Path(path)
    if not candidate.is_file():
        raise FileNotFoundError(f"File gambar tidak ditemukan: {candidate}")
    if candidate.suffix.lower() not in SUPPORTED_IMAGE_EXTENSIONS:
        supported = ", ".join(sorted(SUPPORTED_IMAGE_EXTENSIONS))
        raise ValueError(
            f"Format gambar tidak didukung '{candidate.suffix}'. Gunakan salah satu: {supported}"
        )

    Image, _, UnidentifiedImageError = _import_pillow()
    try:
        with Image.open(candidate) as img:
            return encode_pil_image_to_jpeg(img, max_dim=max_dim, quality=quality)
    except (UnidentifiedImageError, OSError) as exc:
        raise VisionError(f"Gagal membaca file gambar '{candidate}': {exc}") from exc


def _encode_bgr_frame(frame: Any, max_dim: int, quality: int) -> bytes:
    Image, _, _ = _import_pillow()
    rgb_frame = frame[:, :, ::-1]
    img = Image.fromarray(rgb_frame)
    return encode_pil_image_to_jpeg(img, max_dim=max_dim, quality=quality)


def capture_webcam_bytes(
    camera_index: int = 0,
    *,
    warmup_frames: int = DEFAULT_WARMUP_FRAMES,
    max_dim: int = DEFAULT_MAX_DIMENSION,
    quality: int = DEFAULT_JPEG_QUALITY,
    capture_factory: Callable[[int], Any] | None = None,
    encode_frame: Callable[[Any, int, int], bytes] | None = None,
) -> bytes:
    """Capture a single webcam snapshot into in-memory JPEG bytes and immediately release camera."""
    if capture_factory is None:
        try:
            import cv2
        except ImportError as exc:
            raise VisionError(
                "Dependensi vision (opencv-python-headless) belum terpasang. "
                "Jalankan 'uv sync --group vision'."
            ) from exc
        capture_factory = cv2.VideoCapture

    encoder = _encode_bgr_frame if encode_frame is None else encode_frame

    try:
        cap = capture_factory(camera_index)
    except Exception as exc:
        raise VisionError(f"Gagal membuka kamera {camera_index}: {exc}") from exc

    if cap is None:
        raise VisionError(f"Gagal membuka kamera {camera_index}.")

    try:
        if not cap.isOpened():
            raise VisionError(
                f"Kamera {camera_index} tidak dapat dibuka. Pastikan webcam tersedia dan tidak sedang dipakai."
            )

        for _ in range(max(0, int(warmup_frames))):
            cap.read()

        ok, frame = cap.read()
        if not ok or frame is None:
            raise VisionError(f"Gagal mengambil gambar dari kamera {camera_index}.")

        return encoder(frame, max_dim, quality)
    except VisionError:
        raise
    except Exception as exc:
        raise VisionError(f"Terjadi kesalahan saat menangkap gambar dari kamera {camera_index}: {exc}") from exc
    finally:
        cap.release()


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Tes modul vision Baymax (in-memory JPEG)")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--file", help="Path file gambar lokal untuk diuji")
    group.add_argument("--camera", type=int, default=0, help="Indeks kamera webcam (default: 0)")
    args = parser.parse_args()

    if args.file:
        data = load_image_bytes(args.file)
        print(f"[Vision] File '{args.file}' berhasil di-encode ({len(data)} bytes JPEG di memori).")
    else:
        data = capture_webcam_bytes(args.camera)
        print(f"[Vision] Snapshot kamera {args.camera} berhasil diambil ({len(data)} bytes JPEG di memori).")
