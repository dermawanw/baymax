from __future__ import annotations

from collections.abc import Callable
import math
from pathlib import Path
import random
import struct
import threading
import wave

SAMPLE_RATE = 24000
SFX_NAMES: tuple[str, ...] = ("vinyl_rub", "scan_chime", "ui_pop", "air_release")
DEFAULT_SFX_DIR = Path(__file__).resolve().parents[2] / "assets" / "sfx"

_STATE_TO_SFX: dict[str, str] = {
    "wake": "vinyl_rub",
    "scanning": "scan_chime",
    "pain_scale": "ui_pop",
    "deactivating": "air_release",
}


def _one_pole_lowpass(samples: list[float], cutoff_hz: float, sr: int = SAMPLE_RATE) -> list[float]:
    rc = 1.0 / (2.0 * math.pi * max(20.0, cutoff_hz))
    dt = 1.0 / sr
    alpha = dt / (rc + dt)
    out: list[float] = []
    y = 0.0
    for x in samples:
        y = y + alpha * (x - y)
        out.append(y)
    return out


def _normalize_rms_dbfs(samples: list[float], target_dbfs: float) -> list[float]:
    if not samples:
        return []
    rms = math.sqrt(sum(s * s for s in samples) / len(samples))
    if rms <= 1e-9:
        return list(samples)
    target_rms = 10.0 ** (target_dbfs / 20.0)
    gain = target_rms / rms
    peak = max(abs(s * gain) for s in samples)
    if peak > 0.92:
        gain *= 0.92 / peak
    return [max(-0.98, min(0.98, s * gain)) for s in samples]


def _synthesize_float_samples(name: str, sr: int = SAMPLE_RATE) -> list[float]:
    rng = random.Random(f"baymax-foley-{name}")

    if name == "vinyl_rub":
        # Clean, ultra-gentle warm two-note organic swell (zero harsh static noise), ~ -25 dBFS
        dur = 0.28
        n = int(sr * dur)
        raw: list[float] = []
        phase = 0.0
        for i in range(n):
            u = i / max(1, n - 1)
            env = math.sin(math.pi * u) ** 1.5
            freq = 293.66 + 76.33 * (0.5 - 0.5 * math.cos(math.pi * u))
            phase += 2.0 * math.pi * freq / sr
            tone = 0.84 * math.sin(phase) + 0.16 * math.sin(2.0 * phase)
            raw.append(tone * env)
        return _normalize_rms_dbfs(raw, -25.0)

    if name == "scan_chime":
        # Design Bible Section 4C: warm 3-note ascending medical sine/bell + soft low hum
        dur = 0.88
        n = int(sr * dur)
        notes = (
            (0.00, 0.36, 523.25),  # C5
            (0.18, 0.42, 659.25),  # E5
            (0.36, 0.50, 783.99),  # G5
        )
        raw = [0.0] * n
        for i in range(n):
            t = i / sr
            u = i / max(1, n - 1)
            hum_env = math.sin(math.pi * u) ** 0.8
            val = 0.16 * hum_env * math.sin(2.0 * math.pi * 130.81 * t)
            for start_t, length_t, freq in notes:
                if start_t <= t <= start_t + length_t:
                    lt = t - start_t
                    attack = min(1.0, lt / 0.018)
                    decay = math.exp(-lt * 6.5)
                    env = attack * decay
                    val += env * (
                        0.65 * math.sin(2.0 * math.pi * freq * lt)
                        + 0.18 * math.sin(2.0 * math.pi * (freq * 2.0) * lt)
                    )
            raw[i] = val
        return _normalize_rms_dbfs(raw, -18.0)

    if name == "ui_pop":
        # Design Bible Section 4C: soft organic pop (not a harsh digital beep)
        dur = 0.13
        n = int(sr * dur)
        raw = []
        phase = 0.0
        for i in range(n):
            t = i / sr
            attack = min(1.0, t / 0.006)
            decay = math.exp(-t * 36.0)
            freq = 285.0 + 215.0 * (1.0 - math.exp(-t * 42.0))
            phase += 2.0 * math.pi * freq / sr
            val = attack * decay * (0.85 * math.sin(phase) + 0.15 * math.sin(2.0 * phase))
            raw.append(val)
        return _normalize_rms_dbfs(raw, -18.0)

    if name == "air_release":
        # Gentle warm descending deactivation sigh 0.88s with smooth fade-out (zero white-noise hiss)
        dur = 0.88
        n = int(sr * dur)
        raw = []
        phase = 0.0
        for i in range(n):
            t = i / sr
            u = i / max(1, n - 1)
            rise = min(1.0, t / 0.08)
            fall = math.exp(-max(0.0, t - 0.08) * 2.8) * (1.0 - u**4)
            env = max(0.0, rise * fall)
            freq = 311.13 - 155.56 * u
            phase += 2.0 * math.pi * freq / sr
            tone = 0.86 * math.sin(phase) + 0.14 * math.sin(2.0 * phase)
            raw.append(tone * env)
        return _normalize_rms_dbfs(raw, -28.0)

    raise ValueError(f"Unknown Foley SFX name: {name!r}")


def synthesize_sfx_pcm16(name: str, sr: int = SAMPLE_RATE) -> bytes:
    """Synthesize a clean royalty-free Foley SFX clip as mono 16-bit PCM bytes."""
    floats = _synthesize_float_samples(name, sr=sr)
    packed = [max(-32767, min(32767, int(round(s * 32767.0)))) for s in floats]
    return struct.pack(f"<{len(packed)}h", *packed)


def generate_all_sfx_assets(output_dir: Path = DEFAULT_SFX_DIR) -> dict[str, Path]:
    """Generate all 4 canon Baymax Foley WAV files deterministically."""
    out_dir = Path(output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    written: dict[str, Path] = {}
    for name in SFX_NAMES:
        pcm = synthesize_sfx_pcm16(name, sr=SAMPLE_RATE)
        target = out_dir / f"{name}.wav"
        with wave.open(str(target), "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(SAMPLE_RATE)
            wf.writeframes(pcm)
        written[name] = target
    return written


def _load_wav_floats(path: Path) -> tuple[list[float], int]:
    with wave.open(str(path), "rb") as wf:
        sr = wf.getframerate()
        n_frames = wf.getnframes()
        raw = wf.readframes(n_frames)
    n_samples = len(raw) // 2
    ints = struct.unpack(f"<{n_samples}h", raw)
    return [s / 32768.0 for s in ints], int(sr)


def _default_play_samples(samples: list[float], sample_rate: int) -> None:
    try:
        import numpy as np
        import sounddevice as sd
    except ImportError:
        return
    try:
        arr = np.asarray(samples, dtype=np.float32).copy()
        if arr.size == 0:
            return
        fade = min(int(sample_rate * 0.006), arr.size // 4)
        if fade > 1:
            ramp = np.linspace(0.0, 1.0, fade, dtype=np.float32)
            arr[:fade] *= ramp
            arr[-fade:] *= ramp[::-1]
        with sd.OutputStream(samplerate=sample_rate, channels=1, dtype="float32") as stream:
            stream.write(arr.reshape(-1, 1))
    except Exception:
        return


class BaymaxSFXMixer:
    """Non-blocking local Foley SFX player synced to Baymax animation state transitions."""

    def __init__(
        self,
        *,
        sfx_dir: Path = DEFAULT_SFX_DIR,
        enabled: bool = True,
        play_fn: Callable[[list[float], int], None] = _default_play_samples,
    ) -> None:
        self.sfx_dir = Path(sfx_dir)
        self.enabled = bool(enabled)
        self._play_fn = play_fn
        self._cache: dict[str, tuple[list[float], int]] = {}
        self._lock = threading.Lock()

    def sfx_for_state(self, state_name: str) -> str | None:
        return _STATE_TO_SFX.get(str(state_name or "").strip().lower())

    def _get_clip(self, name: str) -> tuple[list[float], int]:
        with self._lock:
            cached = self._cache.get(name)
        if cached is not None:
            return cached

        wav_path = self.sfx_dir / f"{name}.wav"
        if wav_path.is_file():
            clip = _load_wav_floats(wav_path)
        else:
            clip = (_synthesize_float_samples(name, sr=SAMPLE_RATE), SAMPLE_RATE)

        with self._lock:
            self._cache[name] = clip
        return clip

    def play(self, name: str | None) -> bool:
        """Play a named Foley SFX clip asynchronously without blocking speech or UI."""
        if not self.enabled or not name:
            return False
        key = str(name).strip().lower()
        if key not in SFX_NAMES:
            return False
        samples, sr = self._get_clip(key)

        def _worker() -> None:
            try:
                self._play_fn(samples, sr)
            except Exception:
                pass

        threading.Thread(target=_worker, daemon=True).start()
        return True
