from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
import re
import threading
import time
from typing import Any
import warnings

DEFAULT_VOICE = Path("data/voice_ref.wav")
DEFAULT_ID_VOICE = Path("data/baymax_indo.wav")
DEFAULT_ID_CONFIG = "hf://anak10thn/pocket-tts-indonesian/indonesian_6l.yaml"
DEFAULT_ID_EOS_THRESHOLD = -6.0
DEFAULT_ID_PROMPT_SECONDS = 10.0
DEFAULT_ID_SPEED = 0.85
DEFAULT_ID_SENTENCE_PAUSE_S = 0.35

DEFAULT_ID_F5_REPO = "Eempostor/F5-TTS-INDO-FINETUNE-V2"
DEFAULT_ID_F5_CKPT = "f5_tts_indo_v2.pt"
DEFAULT_ID_F5_VOCAB = "vocab.txt"
DEFAULT_ID_F5_NFE = 16
DEFAULT_ID_F5_SPEED = 0.95
DEFAULT_ID_SLICE_START_S = 22.35
DEFAULT_ID_SLICE_END_S = 31.55
DEFAULT_ID_REF_TEXT = (
    "Untuk membantu pemulihan, saya menyarankan Anda beristirahat sejenak. "
    "Minum air putih yang cukup, dan berkonsultasi dengan tenaga medis, jika gejala memburuk."
)

_TOKEN_RE = re.compile(r"[a-zA-Z']+")
_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+(?=[^\s])")
_TORCHAUDIO_PATCHED = False

_ID_MARKERS = frozenset(
    {
        "halo",
        "hai",
        "saya",
        "anda",
        "kamu",
        "aku",
        "tidak",
        "bukan",
        "jangan",
        "yang",
        "dengan",
        "untuk",
        "dari",
        "pada",
        "dalam",
        "adalah",
        "bisa",
        "dapat",
        "akan",
        "sudah",
        "belum",
        "sedang",
        "juga",
        "atau",
        "tetapi",
        "namun",
        "jika",
        "bila",
        "kalau",
        "karena",
        "seperti",
        "sebaiknya",
        "silakan",
        "mohon",
        "maaf",
        "baik",
        "terima",
        "kasih",
        "dokter",
        "apoteker",
        "kesehatan",
        "pendamping",
        "pribadi",
        "kepala",
        "pusing",
        "nyeri",
        "sakit",
        "demam",
        "batuk",
        "obat",
        "dosis",
        "istirahat",
        "minum",
        "tidur",
        "kurang",
        "lebih",
        "konsultasi",
        "konsultasikan",
        "periksa",
        "keluhan",
        "gejala",
        "penyebab",
        "tubuh",
        "tangan",
        "kulit",
        "kamera",
        "sembunyi",
        "sebentar",
        "coba",
        "lihat",
        "ringan",
        "berat",
        "sering",
        "berlanjut",
        "mengenal",
        "mengerti",
        "membuat",
        "memicu",
        "lelah",
        "lemas",
        "saat",
        "ini",
        "itu",
        "di",
        "ke",
        "ya",
    }
)

_EN_MARKERS = frozenset(
    {
        "hello",
        "hi",
        "i",
        "am",
        "you",
        "your",
        "my",
        "we",
        "the",
        "a",
        "an",
        "is",
        "are",
        "was",
        "were",
        "this",
        "that",
        "with",
        "for",
        "from",
        "about",
        "have",
        "has",
        "would",
        "could",
        "should",
        "can",
        "cannot",
        "can't",
        "do",
        "not",
        "don't",
        "please",
        "okay",
        "ok",
        "will",
        "stay",
        "in",
        "on",
        "of",
        "to",
        "and",
        "or",
        "but",
        "if",
        "when",
        "how",
        "why",
        "what",
        "pain",
        "scale",
        "rate",
        "one",
        "ten",
        "doctor",
        "medical",
        "professional",
        "healthcare",
        "companion",
        "personal",
        "health",
        "history",
        "logs",
        "logged",
        "headache",
        "water",
        "sleep",
        "rest",
        "calculated",
        "kilograms",
        "square",
        "meter",
        "shutting",
        "down",
        "now",
        "take",
        "care",
        "background",
        "camera",
        "check",
    }
)


def detect_speech_language(text: str) -> str:
    """Return 'id' for Indonesian text or 'en' for English text using lightweight token cues."""
    tokens = [m.group(0).lower() for m in _TOKEN_RE.finditer(text or "")]
    if not tokens:
        return "en"
    id_score = sum(1 for tok in tokens if tok in _ID_MARKERS)
    en_score = sum(1 for tok in tokens if tok in _EN_MARKERS)
    if id_score > en_score:
        return "id"
    if id_score > 0 and id_score == en_score:
        return "id"
    return "en"


def _read_wav_mono_float32(voice_path: Path):
    """Read PCM16/PCM32/uint8/IEEE-float32 WAV into (sample_rate, mono float32 ndarray)."""
    import numpy as np
    from scipy.io import wavfile

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        sr, raw = wavfile.read(str(voice_path))

    arr = np.asarray(raw)
    if arr.dtype == np.int16:
        samples = arr.astype(np.float32) / 32768.0
    elif arr.dtype == np.int32:
        samples = arr.astype(np.float32) / 2147483648.0
    elif arr.dtype == np.uint8:
        samples = (arr.astype(np.float32) - 128.0) / 128.0
    else:
        samples = arr.astype(np.float32)

    if samples.ndim > 1:
        samples = samples.mean(axis=1)
    samples = np.clip(samples, -1.0, 1.0).astype(np.float32, copy=False)
    return int(sr), samples


def load_audio_prompt_tensor(
    voice_path: Path,
    target_sample_rate: int,
    *,
    truncate: bool = True,
    max_seconds: float = 30.0,
):
    """Read WAV into a mono float32 [1, N] torch.Tensor resampled to target_sample_rate."""
    import numpy as np
    import torch

    sr, samples = _read_wav_mono_float32(voice_path)
    if truncate and sr > 0:
        max_samples = int(max_seconds * sr)
        if samples.shape[0] > max_samples:
            samples = samples[:max_samples]

    tensor = torch.from_numpy(np.ascontiguousarray(samples)).unsqueeze(0)
    if sr != target_sample_rate:
        from pocket_tts.data.audio_utils import convert_audio

        tensor = convert_audio(tensor, int(sr), int(target_sample_rate), 1)
    return tensor


def prepare_f5_reference_clip(
    voice_path: Path,
    out_path: Path,
    *,
    ref_text: str | None = None,
) -> tuple[Path, str]:
    """Prepare a clean 8-12s PCM16 WAV reference clip and matching transcript for F5-TTS."""
    import numpy as np
    from scipy.io import wavfile

    voice_path = Path(voice_path)
    out_path = Path(out_path)
    sr, samples = _read_wav_mono_float32(voice_path)
    duration_s = len(samples) / sr if sr > 0 else 0.0

    resolved_text = (ref_text or "").strip()
    if not resolved_text:
        companion_txt = voice_path.with_name(f"{voice_path.stem}_ref.txt")
        if companion_txt.exists():
            resolved_text = companion_txt.read_text(encoding="utf-8").strip()

    if duration_s > 15.0:
        if not resolved_text and duration_s >= DEFAULT_ID_SLICE_END_S:
            seg = samples[
                int(sr * DEFAULT_ID_SLICE_START_S) : int(sr * DEFAULT_ID_SLICE_END_S)
            ]
            resolved_text = DEFAULT_ID_REF_TEXT
        else:
            seg = samples[: int(sr * 10.0)]
    else:
        seg = samples

    # Trim outer near-silence margins cleanly while preserving natural lead/tail room.
    active = np.where(np.abs(seg) > 0.015)[0]
    if active.size > 0:
        start_i = max(0, int(active[0]) - int(sr * 0.06))
        end_i = min(len(seg), int(active[-1]) + int(sr * 0.12))
        seg = seg[start_i:end_i]

    out_path.parent.mkdir(parents=True, exist_ok=True)
    pcm16 = np.clip(seg * 32767.0, -32768.0, 32767.0).astype(np.int16)
    wavfile.write(str(out_path), sr, pcm16)
    return out_path, resolved_text


def _ensure_soundfile_torchaudio_loader() -> None:
    """Bypass torchaudio 2.11 libtorchcodec DLL lookup on Windows by routing load via soundfile."""
    global _TORCHAUDIO_PATCHED
    if _TORCHAUDIO_PATCHED:
        return
    import soundfile as sf
    import torch
    import torchaudio

    def _sf_load(uri: Any, *args: Any, **kwargs: Any):
        data, sr_in = sf.read(str(uri), dtype="float32", always_2d=True)
        return torch.from_numpy(data.T.copy()), int(sr_in)

    torchaudio.load = _sf_load
    _TORCHAUDIO_PATCHED = True


class F5IndonesianBackend:
    """High-fidelity zero-shot Indonesian voice cloning via F5-TTS Indonesian V2 on CUDA."""

    def __init__(
        self,
        voice_path: Path,
        *,
        repo_id: str = DEFAULT_ID_F5_REPO,
        ckpt_filename: str = DEFAULT_ID_F5_CKPT,
        vocab_filename: str = DEFAULT_ID_F5_VOCAB,
        ref_text: str | None = None,
        nfe_step: int = DEFAULT_ID_F5_NFE,
        speed: float = DEFAULT_ID_F5_SPEED,
        device: str | None = None,
    ) -> None:
        from huggingface_hub import hf_hub_download
        import torch

        _ensure_soundfile_torchaudio_loader()
        from f5_tts.api import F5TTS

        self.device = device or ("cuda" if torch.cuda.is_available() else "cpu")
        self.nfe_step = int(nfe_step)
        self.speed = float(speed)
        self._lock = threading.Lock()

        ref_cache_path = Path(voice_path).with_name(f".{Path(voice_path).stem}_f5_ref.wav")
        self.ref_wav_path, self.ref_text = prepare_f5_reference_clip(
            Path(voice_path), ref_cache_path, ref_text=ref_text
        )

        ckpt_path = hf_hub_download(repo_id, ckpt_filename)
        vocab_path = hf_hub_download(repo_id, vocab_filename)
        self._f5 = F5TTS(
            model="F5TTS_v1_Base",
            ckpt_file=ckpt_path,
            vocab_file=vocab_path,
            device=self.device,
        )
        self.sample_rate = 24000

    def synthesize(self, text: str) -> tuple[Any, int]:
        import numpy as np
        import torch

        with self._lock:
            wav_out, sr, _ = self._f5.infer(
                ref_file=str(self.ref_wav_path),
                ref_text=self.ref_text,
                gen_text=text,
                nfe_step=self.nfe_step,
                speed=self.speed,
            )
            if self.device == "cuda":
                torch.cuda.empty_cache()
        self.sample_rate = int(sr)
        return np.ascontiguousarray(np.asarray(wav_out, dtype=np.float32)), int(sr)


def split_speech_sentences(text: str) -> list[str]:
    """Split text into sentences on punctuation followed by whitespace without splitting decimals."""
    cleaned = re.sub(r"\s+", " ", (text or "").strip())
    if not cleaned:
        return []
    return [part.strip() for part in _SENTENCE_SPLIT_RE.split(cleaned) if part.strip()]


def time_stretch_audio(samples: Any, sample_rate: int, speed: float) -> Any:
    """Pitch-preserving speech tempo adjustment via PyAV FFmpeg atempo (WSOLA)."""
    import numpy as np

    arr = np.ascontiguousarray(np.asarray(samples, dtype=np.float32).reshape(-1))
    if arr.size == 0 or abs(float(speed) - 1.0) <= 1e-3:
        return arr

    clamped = max(0.5, min(2.0, float(speed)))
    try:
        import av
    except ImportError:
        return arr

    graph = av.filter.Graph()
    abuffer = graph.add(
        "abuffer",
        time_base=f"1/{int(sample_rate)}",
        sample_rate=str(int(sample_rate)),
        sample_fmt="flt",
        channel_layout="mono",
    )
    atempo = graph.add("atempo", f"{clamped:.4f}")
    abuffersink = graph.add("abuffersink")
    abuffer.link_to(atempo)
    atempo.link_to(abuffersink)
    graph.configure()

    frame = av.AudioFrame.from_ndarray(arr.reshape(1, -1), format="flt", layout="mono")
    frame.sample_rate = int(sample_rate)
    frame.pts = 0
    abuffer.push(frame)
    abuffer.push(None)

    chunks = []
    while True:
        try:
            out = abuffersink.pull()
            chunks.append(out.to_ndarray().reshape(-1))
        except (av.error.EOFError, av.BlockingIOError):
            break
    if not chunks:
        return arr
    return np.ascontiguousarray(np.concatenate(chunks).astype(np.float32, copy=False))


def _default_play(audio_np: Any, sample_rate: int) -> None:
    import sounddevice as sd

    sd.play(audio_np, samplerate=sample_rate)
    sd.wait()


class BaymaxTTS:
    """Bilingual local voice-cloning TTS (English Pocket TTS + Indonesian F5-TTS V2 GPU)."""

    def __init__(
        self,
        voice_path: Path = DEFAULT_VOICE,
        *,
        id_voice_path: Path | None = DEFAULT_ID_VOICE,
        id_config: str = DEFAULT_ID_CONFIG,
        id_backend: str = "auto",
        id_ref_text: str | None = None,
        id_speed: float = DEFAULT_ID_SPEED,
        id_sentence_pause_s: float = DEFAULT_ID_SENTENCE_PAUSE_S,
        quantize: bool = False,
        play_fn: Callable[[Any, int], None] = _default_play,
    ) -> None:
        from pocket_tts import TTSModel

        voice_path = Path(voice_path)
        if not voice_path.exists():
            raise FileNotFoundError(f"Audio referensi tidak ditemukan: {voice_path}")

        self._play_fn = play_fn
        self.id_speed = float(id_speed)
        self.id_sentence_pause_s = max(0.0, float(id_sentence_pause_s))
        self.model = TTSModel.load_model(temp=0.9, quantize=quantize)
        self.sample_rate = int(self.model.sample_rate)
        en_prompt = load_audio_prompt_tensor(voice_path, self.sample_rate, truncate=True)
        self.voice_state = self.model.get_state_for_audio_prompt(en_prompt)

        self.id_f5: Any = None
        self.id_model: Any = None
        self.id_voice_state: Any = None
        self.id_sample_rate: int = self.sample_rate

        if id_voice_path is not None:
            id_path = Path(id_voice_path)
            if id_path.exists():
                self._init_indonesian_backend(
                    id_path,
                    id_backend=id_backend,
                    id_config=id_config,
                    id_ref_text=id_ref_text,
                    quantize=quantize,
                )

    def _init_indonesian_backend(
        self,
        id_path: Path,
        *,
        id_backend: str,
        id_config: str,
        id_ref_text: str | None,
        quantize: bool,
    ) -> None:
        backend_choice = (id_backend or "auto").strip().lower()
        use_f5 = backend_choice == "f5-tts"
        if backend_choice == "auto":
            try:
                import f5_tts  # noqa: F401
                import torch

                use_f5 = bool(torch.cuda.is_available())
            except ImportError:
                use_f5 = False

        if use_f5:
            try:
                self.id_f5 = F5IndonesianBackend(id_path, ref_text=id_ref_text)
                self.id_sample_rate = int(self.id_f5.sample_rate)
                print(
                    f"[TTS] Suara Indonesia aktif: F5-TTS V2 ({self.id_f5.device}, {id_path.name})."
                )
                return
            except Exception as exc:
                print(
                    f"[TTS Warning] Gagal memuat F5-TTS Indonesia ({exc}); "
                    "mencoba fallback Pocket TTS Indonesia."
                )
                self.id_f5 = None

        try:
            from pocket_tts import TTSModel

            self.id_model = TTSModel.load_model(
                config=id_config,
                eos_threshold=DEFAULT_ID_EOS_THRESHOLD,
                quantize=quantize,
            )
            self.id_sample_rate = int(self.id_model.sample_rate)
            id_prompt = load_audio_prompt_tensor(
                id_path,
                self.id_sample_rate,
                truncate=True,
                max_seconds=DEFAULT_ID_PROMPT_SECONDS,
            )
            self.id_voice_state = self.id_model.get_state_for_audio_prompt(id_prompt)
            print(f"[TTS] Suara Indonesia aktif: Pocket TTS CPU ({id_path.name}).")
        except Exception as exc:
            print(
                f"[TTS Warning] Gagal memuat model suara Indonesia ({exc}); "
                "kembali ke model Inggris."
            )
            self.id_model = None
            self.id_voice_state = None

    @property
    def has_indonesian(self) -> bool:
        return getattr(self, "id_f5", None) is not None or (
            self.id_model is not None and self.id_voice_state is not None
        )

    @property
    def id_backend_name(self) -> str:
        if getattr(self, "id_f5", None) is not None:
            return "f5-tts"
        if self.id_model is not None and self.id_voice_state is not None:
            return "pocket-tts"
        return "none"

    def speak(self, text: str, *, language: str | None = None) -> None:
        cleaned = re.sub(r"\s+", " ", (text or "").strip())
        if not cleaned:
            return
        lang = language or detect_speech_language(cleaned)
        if lang == "id" and self.has_indonesian:
            if getattr(self, "id_f5", None) is not None:
                gen_text = cleaned if cleaned[-1] in ".!?" else f"{cleaned}."
                audio_np, sr = self.id_f5.synthesize(gen_text)
                self._play_fn(audio_np, sr)
                return

            id_speed = float(getattr(self, "id_speed", 1.0))
            pause_s = max(0.0, float(getattr(self, "id_sentence_pause_s", 0.0)))
            if pause_s > 0.0 or abs(id_speed - 1.0) > 1e-3:
                import numpy as np

                sentences = split_speech_sentences(cleaned)
                pause = (
                    np.zeros(int(self.id_sample_rate * pause_s), dtype=np.float32)
                    if pause_s > 0.0
                    else None
                )
                parts = []
                for idx, sentence in enumerate(sentences):
                    if idx > 0 and pause is not None and pause.size > 0:
                        parts.append(pause)
                    raw_chunk = self.id_model.generate_audio(self.id_voice_state, sentence).numpy()
                    parts.append(time_stretch_audio(raw_chunk, self.id_sample_rate, id_speed))
                combined = np.concatenate(parts) if len(parts) > 1 else parts[0]
                self._play_fn(combined, self.id_sample_rate)
                return

            audio = self.id_model.generate_audio(self.id_voice_state, cleaned)
            self._play_fn(audio.numpy(), self.id_sample_rate)
            return

        audio = self.model.generate_audio(self.voice_state, cleaned)
        self._play_fn(audio.numpy(), self.sample_rate)


if __name__ == "__main__":
    t0 = time.perf_counter()
    tts = BaymaxTTS()
    print(
        f"Load model + voice state: {time.perf_counter() - t0:.2f}s "
        f"(ID={tts.has_indonesian}, backend={tts.id_backend_name})"
    )

    t1 = time.perf_counter()
    tts.speak("Hello. I am Baymax, your personal healthcare companion.")
    print(f"EN generate + play: {time.perf_counter() - t1:.2f}s")

    if tts.has_indonesian:
        t2 = time.perf_counter()
        tts.speak(
            "Halo. Saya Baymax, pendamping kesehatan pribadi Anda. "
            "Kurang tidur dapat memicu pusing ringan, sebaiknya konsultasikan ke dokter jika gejala berlanjut."
        )
        print(f"ID generate + play: {time.perf_counter() - t2:.2f}s")
