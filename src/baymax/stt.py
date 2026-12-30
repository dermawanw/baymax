import queue
import re
import threading
import time
import numpy as np
import sounddevice as sd
from faster_whisper import WhisperModel
from baymax.vad import FRAME_SAMPLES, SAMPLE_RATE, SileroVAD, SpeechEndpointDetector

INITIAL_PROMPT = (
    "Hello Baymax. Halo Baymax. Ow, ouch, aduh, sakit. "
    "Log a health note, pain scale 1 to 10, "
    "calculate my BMI, weight in kilograms, height in centimeters. "
    "Show my recent health logs, health history, close health logs, "
    "hide health history, close panel, dismiss. "
    "Buka riwayat kesehatan, histori kesehatan, segarkan riwayat, refresh histori, "
    "perbarui catatan kesehatan, catat keluhan, skala nyeri satu, dua, tiga, empat, "
    "lima, enam, tujuh, delapan, sembilan, sepuluh. "
    "Minimize window, hide Baymax, step back, sembunyi dulu. "
    "Look at this, what do you see, can you see me, look again, coba lihat ini. "
    "Kenapa penyebab ini terjadi, sakit kepala, pusing, demam, nyeri dada, sesak napas, pingsan, stroke, konsultasi dokter."
)

_MIN_AUDIO_RMS = 0.003
_MAX_NO_SPEECH_PROB = 0.55
_MIN_AVG_LOGPROB = -1.05
_MAX_COMPRESSION_RATIO = 2.4

_PHANTOM_UTTERANCE_RE = re.compile(
    r"^(?:"
    r"(?:h+m+|m+h*|u+h+|u+m+|e+h+|a+h+|o+h+)|"
    r"thank(?:s|\s+you)\s+for\s+watching|"
    r"terima\s+kasih\s+(?:telah|sudah)\s+menonton|"
    r"please\s+subscribe|subscribe|"
    r"subtitles?\s+by.*|"
    r"amara\.org"
    r")$",
    re.IGNORECASE,
)


def _is_phantom_or_filler(text: str) -> bool:
    normalized = re.sub(r"[^a-zA-Z0-9\s.]", "", (text or "").strip())
    normalized = re.sub(r"\s+", " ", normalized).strip(" .").lower()
    if not normalized:
        return True
    return bool(_PHANTOM_UTTERANCE_RE.match(normalized))


class BaymaxSTT:
    def __init__(self, model_size: str = "small", language: str | None = None) -> None:
        self.model = WhisperModel(model_size, device="cpu", compute_type="int8")
        self.language = language
        self._vad: SileroVAD | None = None

    def _get_vad(self) -> SileroVAD:
        if self._vad is None:
            self._vad = SileroVAD()
        return self._vad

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

    def record_vad(
        self,
        *,
        threshold: float = 0.5,
        min_speech_ms: int = 320,
        min_silence_ms: int = 1400,
        max_speech_ms: int = 15000,
        start_timeout_ms: int = 8000,
        stop_event: threading.Event | None = None,
    ) -> np.ndarray:
        vad = self._get_vad()
        vad.reset()
        detector = SpeechEndpointDetector(
            threshold=threshold,
            min_speech_ms=min_speech_ms,
            min_silence_ms=min_silence_ms,
            max_speech_ms=max_speech_ms,
            start_timeout_ms=start_timeout_ms,
        )
        audio_queue: queue.Queue[np.ndarray] = queue.Queue()

        def callback(indata, frames, time_info, status) -> None:
            audio_queue.put(indata[:, 0].copy())

        print("Mendengarkan... (silakan bicara, otomatis berhenti saat hening)")
        residual = np.array([], dtype=np.float32)
        stopped_early = False

        with sd.InputStream(
            samplerate=SAMPLE_RATE,
            channels=1,
            dtype="float32",
            blocksize=FRAME_SAMPLES,
            callback=callback,
        ):
            while True:
                if stop_event is not None and stop_event.is_set():
                    stopped_early = True
                    break
                try:
                    chunk = audio_queue.get(timeout=0.1)
                except queue.Empty:
                    continue
                if residual.size:
                    chunk = np.concatenate([residual, chunk])

                offset = 0
                status = "waiting"
                while offset + FRAME_SAMPLES <= chunk.size:
                    frame = chunk[offset : offset + FRAME_SAMPLES]
                    offset += FRAME_SAMPLES
                    prob = vad.probability(frame)
                    status = detector.process(frame, prob)
                    if status == "speech_start":
                        print("Merekam ucapan...")
                    elif status in {"done", "timeout"}:
                        break

                residual = chunk[offset:]
                if status in {"done", "timeout"}:
                    break

        if stopped_early:
            return np.array([], dtype=np.float32)
        frames = detector.collect()
        if not frames:
            return np.array([], dtype=np.float32)
        return np.concatenate(frames, axis=0)

    def transcribe(self, audio: np.ndarray) -> str:
        if audio.size == 0:
            return ""
        rms = float(np.sqrt(np.mean(np.square(audio.astype(np.float32, copy=False)))))
        if rms < _MIN_AUDIO_RMS:
            return ""
        segments, _ = self.model.transcribe(
            audio,
            language=self.language,
            initial_prompt=INITIAL_PROMPT,
            condition_on_previous_text=False,
            vad_filter=True,
            no_speech_threshold=0.6,
            log_prob_threshold=-1.0,
        )
        kept: list[str] = []
        for seg in segments:
            text = (getattr(seg, "text", "") or "").strip()
            if not text:
                continue
            no_speech = float(getattr(seg, "no_speech_prob", 0.0))
            avg_logprob = float(getattr(seg, "avg_logprob", 0.0))
            comp_ratio = float(getattr(seg, "compression_ratio", 1.0))
            if no_speech >= _MAX_NO_SPEECH_PROB:
                continue
            if avg_logprob <= _MIN_AVG_LOGPROB:
                continue
            if avg_logprob <= -0.85 and no_speech >= 0.35:
                continue
            if comp_ratio >= _MAX_COMPRESSION_RATIO:
                continue
            kept.append(text)

        merged = " ".join(kept).strip()
        if _is_phantom_or_filler(merged):
            return ""
        return merged


if __name__ == "__main__":
    stt = BaymaxSTT()
    input("Tekan Enter untuk mulai mendengarkan (Silero VAD)...")
    audio = stt.record_vad()
    t0 = time.perf_counter()
    text = stt.transcribe(audio)
    print(f"Transkrip ({time.perf_counter() - t0:.2f}s): {text}")