from collections import deque
import math
from typing import Any

SAMPLE_RATE = 16000
FRAME_SAMPLES = 512
FRAME_MS = 32
CONTEXT_SAMPLES = 64


class SpeechEndpointDetector:
    """Pure-Python streaming state machine for neural VAD speech endpointing."""

    def __init__(
        self,
        *,
        threshold: float = 0.5,
        neg_threshold: float | None = None,
        pre_roll_ms: int = 320,
        min_speech_ms: int = 200,
        min_silence_ms: int = 1200,
        trailing_pad_ms: int = 300,
        max_speech_ms: int = 15000,
        start_timeout_ms: int = 8000,
    ) -> None:
        self.threshold = threshold
        self.neg_threshold = (
            max(threshold - 0.15, 0.01) if neg_threshold is None else neg_threshold
        )
        self.pre_roll_frames = max(0, math.ceil(pre_roll_ms / FRAME_MS))
        self.min_speech_frames = max(1, math.ceil(min_speech_ms / FRAME_MS))
        self.min_silence_frames = max(1, math.ceil(min_silence_ms / FRAME_MS))
        self.trailing_pad_frames = max(0, math.ceil(trailing_pad_ms / FRAME_MS))
        self.max_speech_frames = max(1, math.ceil(max_speech_ms / FRAME_MS))
        self.start_timeout_frames = max(1, math.ceil(start_timeout_ms / FRAME_MS))
        self.reset()

    def reset(self) -> None:
        self._pre_roll: deque[Any] = deque(maxlen=self.pre_roll_frames)
        self._frames: list[Any] = []
        self._triggered = False
        self._wait_frames = 0
        self._speech_frames = 0
        self._silence_frames = 0
        self._recorded_frames = 0
        self._done = False

    def process(self, frame: Any, speech_prob: float) -> str:
        if self._done:
            return "done"

        if not self._triggered:
            if speech_prob >= self.threshold:
                self._triggered = True
                self._frames = [*self._pre_roll, frame]
                self._speech_frames = 1
                self._silence_frames = 0
                self._recorded_frames = 1
                return "speech_start"

            self._pre_roll.append(frame)
            self._wait_frames += 1
            if self._wait_frames >= self.start_timeout_frames:
                self._done = True
                self._frames = []
                return "timeout"
            return "waiting"

        self._frames.append(frame)
        self._recorded_frames += 1

        if speech_prob >= self.threshold:
            self._speech_frames += 1
            self._silence_frames = 0
        elif speech_prob < self.neg_threshold:
            self._silence_frames += 1
        elif self._silence_frames > 0:
            self._silence_frames += 1
        else:
            self._speech_frames += 1

        if self._recorded_frames >= self.max_speech_frames:
            self._done = True
            return "done"

        if self._silence_frames >= self.min_silence_frames:
            if self._speech_frames < self.min_speech_frames:
                # Ignore brief non-speech spike (cough/click) and keep waiting.
                self._triggered = False
                self._frames = []
                self._speech_frames = 0
                self._silence_frames = 0
                self._recorded_frames = 0
                self._pre_roll.append(frame)
                self._wait_frames += 1
                if self._wait_frames >= self.start_timeout_frames:
                    self._done = True
                    return "timeout"
                return "waiting"

            trim = max(0, self._silence_frames - self.trailing_pad_frames)
            if trim > 0:
                self._frames = self._frames[:-trim]
            self._done = True
            return "done"

        return "recording"

    def collect(self) -> list[Any]:
        return list(self._frames)


class SileroVAD:
    """Stateful streaming wrapper around faster-whisper's bundled Silero VAD ONNX model."""

    def __init__(self) -> None:
        import numpy as np
        from faster_whisper.vad import get_vad_model

        self._np = np
        self._session = get_vad_model().session
        self.reset()

    def reset(self) -> None:
        np = self._np
        self._h = np.zeros((1, 1, 128), dtype=np.float32)
        self._c = np.zeros((1, 1, 128), dtype=np.float32)
        self._context = np.zeros((1, CONTEXT_SAMPLES), dtype=np.float32)

    def probability(self, frame) -> float:
        np = self._np
        samples = np.asarray(frame, dtype=np.float32).reshape(1, FRAME_SAMPLES)
        x = np.concatenate([self._context, samples], axis=1)
        output, self._h, self._c = self._session.run(
            None,
            {"input": x, "h": self._h, "c": self._c},
        )
        self._context = samples[:, -CONTEXT_SAMPLES:]
        return float(np.squeeze(output))
