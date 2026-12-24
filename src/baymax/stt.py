import time
import numpy as np
import sounddevice as sd
from faster_whisper import WhisperModel

SAMPLE_RATE = 16000
INITIAL_PROMPT = (
    "Hello Baymax. Log a health note, pain scale 1 to 10, "
    "calculate my BMI, weight in kilograms, height in centimeters."
)


class BaymaxSTT:
    def __init__(self, model_size: str = "base.en") -> None:
        self.model = WhisperModel(model_size, device="cpu", compute_type="int8")

    def record_push_to_talk(self) -> np.ndarray:
        chunks: list[np.ndarray] = []

        def callback(indata, frames, time_info, status) -> None:
            chunks.append(indata.copy())

        input("Tekan Enter untuk mulai bicara...")
        with sd.InputStream(
            samplerate=SAMPLE_RATE, channels=1, dtype="float32", callback=callback
        ):
            input("Merekam... tekan Enter lagi untuk berhenti.")

        if not chunks:
            return np.array([], dtype=np.float32)
        return np.concatenate(chunks, axis=0).reshape(-1)

    def transcribe(self, audio: np.ndarray) -> str:
        if audio.size == 0:
            return ""
        segments, _ = self.model.transcribe(
            audio,
            language="en",
            initial_prompt=INITIAL_PROMPT,
        )
        return " ".join(seg.text.strip() for seg in segments).strip()


if __name__ == "__main__":
    stt = BaymaxSTT()
    audio = stt.record_push_to_talk()
    t0 = time.perf_counter()
    text = stt.transcribe(audio)
    print(f"Transkrip ({time.perf_counter() - t0:.2f}s): {text}")