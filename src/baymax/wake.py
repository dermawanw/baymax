from pathlib import Path
import queue
import threading
import time
import warnings

SAMPLE_RATE = 16000
FRAME_SAMPLES = 1280  # 80 ms @ 16 kHz (required by openWakeWord)
CUSTOM_WAKE_MODEL_PATH = Path("data/hey_bay_max.onnx")
DEFAULT_WAKE_MODEL = "hey_jarvis"
DEFAULT_THRESHOLD = 0.45


def get_default_wake_model() -> str:
    """Return local custom wake model path if present, otherwise built-in fallback."""
    if CUSTOM_WAKE_MODEL_PATH.is_file():
        return CUSTOM_WAKE_MODEL_PATH.as_posix()
    return DEFAULT_WAKE_MODEL


class WakeWordGate:
    """Pure-Python trigger gate with consecutive-frame patience and post-turn cooldown."""

    def __init__(
        self,
        *,
        threshold: float = DEFAULT_THRESHOLD,
        patience: int = 2,
        cooldown_s: float = 1.0,
    ) -> None:
        self.threshold = threshold
        self.patience = max(1, int(patience))
        self.cooldown_s = max(0.0, float(cooldown_s))
        self._streak = 0
        self._armed_at = 0.0

    def arm(self, now: float | None = None) -> None:
        t = time.monotonic() if now is None else now
        self._streak = 0
        self._armed_at = t + self.cooldown_s

    def update(self, score: float, now: float | None = None) -> bool:
        t = time.monotonic() if now is None else now
        if t < self._armed_at:
            self._streak = 0
            return False

        if score >= self.threshold:
            self._streak += 1
            if self._streak >= self.patience:
                self._streak = 0
                return True
        else:
            self._streak = 0
        return False


def resolve_wake_model(model: str = DEFAULT_WAKE_MODEL) -> tuple[str, str]:
    """Resolve a built-in openWakeWord name or a custom .onnx file path.

    Returns:
        Tuple of (display_label, onnx_model_path).
    """
    candidate = Path(model)
    if candidate.suffix.lower() == ".onnx" or candidate.is_file():
        if not candidate.is_file():
            raise FileNotFoundError(f"Model wake word tidak ditemukan: {candidate}")
        if candidate.suffix.lower() != ".onnx":
            raise ValueError(f"Model wake word harus berformat .onnx: {candidate}")
        return candidate.stem, str(candidate.resolve())

    import openwakeword

    builtin = openwakeword.models.get(model)
    if builtin is None:
        available = ", ".join(sorted(openwakeword.models.keys()))
        raise ValueError(
            f"Wake word '{model}' tidak dikenal. Pilih salah satu ({available}) "
            "atau berikan path file .onnx kustom."
        )
    return model, builtin["model_path"]


class BaymaxWakeWord:
    """CPU openWakeWord listener supporting built-in and custom .onnx models."""

    def __init__(
        self,
        model: str = DEFAULT_WAKE_MODEL,
        *,
        threshold: float = DEFAULT_THRESHOLD,
        patience: int = 2,
        cooldown_s: float = 1.0,
    ) -> None:
        import numpy as np
        import openwakeword
        import sounddevice as sd

        self._np = np
        self._sd = sd
        self.label, self.model_path = resolve_wake_model(model)
        self.gate = WakeWordGate(
            threshold=threshold,
            patience=patience,
            cooldown_s=cooldown_s,
        )

        with warnings.catch_warnings():
            warnings.filterwarnings("ignore", message="Specified provider 'CUDAExecutionProvider'")
            self.model = openwakeword.Model(wakeword_model_paths=[self.model_path])

        self._model_key = next(iter(self.model.models.keys()))
        self._blank_features = self.model.preprocessor.feature_buffer.copy()

    def reset(self) -> None:
        self.model.reset()
        prep = self.model.preprocessor
        prep.raw_data_buffer.clear()
        prep.melspectrogram_buffer = self._np.ones((76, 32))
        prep.accumulated_samples = 0
        prep.feature_buffer = self._blank_features.copy()

    def wait_for_wake(
        self,
        *,
        cooldown_s: float | None = None,
        stop_event: threading.Event | None = None,
    ) -> tuple[str, float] | None:
        np = self._np
        sd = self._sd

        self.reset()
        if cooldown_s is not None:
            self.gate.cooldown_s = max(0.0, float(cooldown_s))
        self.gate.arm()

        audio_queue: queue.Queue = queue.Queue()

        def callback(indata, frames, time_info, status) -> None:
            audio_queue.put(indata[:, 0].copy())

        residual = np.array([], dtype=np.int16)
        with sd.InputStream(
            samplerate=SAMPLE_RATE,
            channels=1,
            dtype="int16",
            blocksize=FRAME_SAMPLES,
            callback=callback,
        ):
            while True:
                if stop_event is not None and stop_event.is_set():
                    return None
                try:
                    chunk = audio_queue.get(timeout=0.1)
                except queue.Empty:
                    continue
                if residual.size:
                    chunk = np.concatenate([residual, chunk])

                offset = 0
                while offset + FRAME_SAMPLES <= chunk.size:
                    frame = chunk[offset : offset + FRAME_SAMPLES]
                    offset += FRAME_SAMPLES
                    scores = self.model.predict(frame)
                    score = float(scores.get(self._model_key, 0.0))
                    if self.gate.update(score):
                        return self.label, score

                residual = chunk[offset:]


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Tes wake word Baymax (openWakeWord)")
    parser.add_argument(
        "--wake",
        default=None,
        help="Nama model bawaan atau path .onnx (default: data/hey_bay_max.onnx jika ada, selain itu hey_jarvis)",
    )
    parser.add_argument("--threshold", type=float, default=DEFAULT_THRESHOLD, help="Ambang skor deteksi (0-1)")
    args = parser.parse_args()

    model_target = args.wake if args.wake is not None else get_default_wake_model()
    listener = BaymaxWakeWord(model=model_target, threshold=args.threshold)
    print(f"Menunggu wake word '{listener.label}' (threshold={args.threshold})... Ctrl+C untuk keluar.")
    try:
        while True:
            label, score = listener.wait_for_wake(cooldown_s=1.0)
            print(f"[Wake] Terdeteksi '{label}' (skor={score:.2f})")
    except KeyboardInterrupt:
        print("\nListener dihentikan.")
