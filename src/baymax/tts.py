from __future__ import annotations

from collections.abc import Callable
import math
from pathlib import Path
import re
import threading
import time
from typing import Any
import warnings

DEFAULT_VOICE = Path("data/voice_ref.wav")
DEFAULT_ID_VOICE = Path("data/baymax_indo.wav")
DEFAULT_PIPER_VOICES_DIR = Path("data/voices")
DEFAULT_ID_CONFIG = "hf://anak10thn/pocket-tts-indonesian/indonesian_6l.yaml"
DEFAULT_ID_EOS_THRESHOLD = -6.0
DEFAULT_ID_PROMPT_SECONDS = 10.0
DEFAULT_ID_SPEED = 0.85
DEFAULT_ID_SENTENCE_PAUSE_S = 0.35

DEFAULT_ID_F5_REPO = "Eempostor/F5-TTS-INDO-FINETUNE-V2"
DEFAULT_ID_F5_CKPT = "f5_tts_indo_v2.pt"
DEFAULT_ID_F5_VOCAB = "vocab.txt"
DEFAULT_ID_F5_NFE = 32
DEFAULT_ID_F5_SPEED = 0.95
DEFAULT_ID_F5_SEED = 42
DEFAULT_ID_SLICE_START_S = 22.35
DEFAULT_ID_SLICE_END_S = 31.55
DEFAULT_ID_REF_TEXT = (
    "Untuk membantu pemulihan, saya menyarankan Anda beristirahat sejenak. "
    "Minum air putih yang cukup, dan berkonsultasi dengan tenaga medis, jika gejala memburuk."
)

_TOKEN_RE = re.compile(r"[a-zA-Z']+")
_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+(?=[^\s])")
_TORCHAUDIO_PATCHED = False

_ID_DIGITS = (
    "nol",
    "satu",
    "dua",
    "tiga",
    "empat",
    "lima",
    "enam",
    "tujuh",
    "delapan",
    "sembilan",
    "sepuluh",
    "sebelas",
)


def number_to_indonesian_words(n: int) -> str:
    """Convert an integer into natural spoken Indonesian words."""
    if n < 0:
        return f"minus {number_to_indonesian_words(-n)}"
    if n < 12:
        return _ID_DIGITS[n]
    if n < 20:
        return f"{_ID_DIGITS[n - 10]} belas"
    if n < 100:
        tens, rem = divmod(n, 10)
        return f"{_ID_DIGITS[tens]} puluh" + (f" {_ID_DIGITS[rem]}" if rem else "")
    if n < 200:
        rem = n - 100
        return "seratus" + (f" {number_to_indonesian_words(rem)}" if rem else "")
    if n < 1000:
        hundreds, rem = divmod(n, 100)
        return f"{_ID_DIGITS[hundreds]} ratus" + (
            f" {number_to_indonesian_words(rem)}" if rem else ""
        )
    if n < 2000:
        rem = n - 1000
        return "seribu" + (f" {number_to_indonesian_words(rem)}" if rem else "")
    if n < 1_000_000:
        thousands, rem = divmod(n, 1000)
        return f"{number_to_indonesian_words(thousands)} ribu" + (
            f" {number_to_indonesian_words(rem)}" if rem else ""
        )
    if n < 1_000_000_000:
        millions, rem = divmod(n, 1_000_000)
        return f"{number_to_indonesian_words(millions)} juta" + (
            f" {number_to_indonesian_words(rem)}" if rem else ""
        )
    return " ".join(_ID_DIGITS[int(ch)] for ch in str(n))


_ID_MONTHS = (
    "",
    "Januari",
    "Februari",
    "Maret",
    "April",
    "Mei",
    "Juni",
    "Juli",
    "Agustus",
    "September",
    "Oktober",
    "November",
    "Desember",
)


def _spell_decimal_id(int_part: str, frac_part: str) -> str:
    whole = number_to_indonesian_words(int(int_part))
    frac = " ".join(_ID_DIGITS[int(d)] for d in frac_part)
    return f"{whole} koma {frac}"


def _spell_number_or_decimal_id(token: str) -> str:
    if "," in token:
        whole, frac = token.split(",", 1)
        return _spell_decimal_id(whole, frac)
    if "." in token:
        whole, frac = token.split(".", 1)
        return _spell_decimal_id(whole, frac)
    return number_to_indonesian_words(int(token))


_ID_ACRONYM_EXPANSIONS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\bBMI\b"), "be em i"),
    (re.compile(r"\bIMT\b"), "i em te"),
    (re.compile(r"\bIGD\b"), "instalasi gawat darurat"),
    (re.compile(r"\bUGD\b"), "unit gawat darurat"),
    (re.compile(r"\bWHO\b"), "we ha o"),
    (re.compile(r"\bOTC\b"), "obat bebas"),
    (re.compile(r"\bBPJS\b"), "be pe je es"),
)


def _spell_date_id(day: int, month: int, year: int) -> str | None:
    if not (1 <= month <= 12 and 1 <= day <= 31):
        return None
    return (
        f"{number_to_indonesian_words(day)} "
        f"{_ID_MONTHS[month]} "
        f"{number_to_indonesian_words(year)}"
    )


def _spell_time_id(match: re.Match[str]) -> str:
    hh = int(match.group(1))
    mm = int(match.group(2))
    if not (0 <= hh <= 23 and 0 <= mm <= 59):
        return match.group(0)
    hour_words = number_to_indonesian_words(hh)
    if mm == 0:
        return hour_words
    if mm < 10:
        return f"{hour_words} lewat {number_to_indonesian_words(mm)}"
    return f"{hour_words} {number_to_indonesian_words(mm)}"


def normalize_indonesian_for_tts(text: str) -> str:
    """Expand numbers, dates, times, ranges, decimals, and clinical units into spoken Indonesian words."""
    out = re.sub(r"\s+", " ", (text or "").strip())
    if not out:
        return ""

    # ISO dates (2026-12-17) and DD/MM/YYYY dates (17/12/2026) before range/fraction rules.
    out = re.sub(
        r"\b(\d{4})-(\d{1,2})-(\d{1,2})\b",
        lambda m: _spell_date_id(int(m.group(3)), int(m.group(2)), int(m.group(1))) or m.group(0),
        out,
    )
    out = re.sub(
        r"\b(\d{1,2})/(\d{1,2})/(\d{4})\b",
        lambda m: _spell_date_id(int(m.group(1)), int(m.group(2)), int(m.group(3))) or m.group(0),
        out,
    )

    # Numbered list markers ("tercatat: 1. ...", ". 2. ...", or leading "1. ") must NOT end a
    # sentence with "satu."/"dua." because sentence splitting would strand them at the previous
    # batch's tail. Convert them into smooth "Nomor satu, ..." item leads.
    out = re.sub(
        r":\s*(\d{1,2})\.\s+(?=[A-Za-z0-9])",
        lambda m: f". Nomor {number_to_indonesian_words(int(m.group(1)))}, ",
        out,
    )
    out = re.sub(
        r"(?:^|(?<=[.!?]\s))(\d{1,2})\.\s+(?=[A-Za-z0-9])",
        lambda m: f"Nomor {number_to_indonesian_words(int(m.group(1)))}, ",
        out,
    )

    # Remove redundant acronym parenthetical after full Indonesian phrase (e.g. "Indeks Massa Tubuh (BMI)").
    out = re.sub(
        r"\b(Indeks Massa Tubuh)\s*\(\s*(?:BMI|IMT)\s*\)",
        r"\1",
        out,
        flags=re.IGNORECASE,
    )

    # 24-hour clock times (08:30, 14:00) before colon replacement.
    out = re.sub(r"\b(\d{1,2}):(\d{2})\b", _spell_time_id, out)

    # Emergency hotlines (112/119) read digit-by-digit instead of fractions or hundreds.
    out = re.sub(r"\b112\s*/\s*119\b", "satu satu dua atau satu satu sembilan", out)
    out = re.sub(r"\b119\s*/\s*112\b", "satu satu sembilan atau satu satu dua", out)
    out = re.sub(r"\b112\b", "satu satu dua", out)
    out = re.sub(r"\b119\b", "satu satu sembilan", out)

    # Common health/clinical units before number expansion so durations stay accurate in F5-TTS.
    out = re.sub(r"\bkg\s*/\s*m(?:\^2|²)", "kilogram per meter persegi", out, flags=re.IGNORECASE)
    out = re.sub(r"°\s*c\b", " derajat Celsius", out, flags=re.IGNORECASE)
    out = re.sub(r"(?<=\d)\s*%", " persen", out)
    out = re.sub(r"(?<=\d)\s*kg\b", " kilogram", out, flags=re.IGNORECASE)
    out = re.sub(r"(?<=\d)\s*cm\b", " sentimeter", out, flags=re.IGNORECASE)
    out = re.sub(r"(?<=\d)\s*mg\b", " miligram", out, flags=re.IGNORECASE)
    out = re.sub(r"(?<=\d)\s*ml\b", " mililiter", out, flags=re.IGNORECASE)

    # Hyphenated alphanumeric codes (e.g. "Zyloprax-900") -> spaced so F5-TTS pronounces both cleanly.
    out = re.sub(r"(?<=[A-Za-z])-(\d+)\b", r" \1", out)

    # Numeric or decimal ranges such as "18,5 - 24,9" or "1-10" BEFORE single-decimal expansion.
    out = re.sub(
        r"\b(\d+(?:[.,]\d+)?)\s*[-\u2013\u2014]\s*(\d+(?:[.,]\d+)?)\b",
        lambda m: f"{_spell_number_or_decimal_id(m.group(1))} sampai {_spell_number_or_decimal_id(m.group(2))}",
        out,
    )
    out = re.sub(
        r"\b(\d+)\s*/\s*(\d+)\b",
        lambda m: f"{number_to_indonesian_words(int(m.group(1)))} dari {number_to_indonesian_words(int(m.group(2)))}",
        out,
    )

    # Decimals (21.97 or 38,5)
    out = re.sub(
        r"\b(\d+)[.,](\d+)\b",
        lambda m: _spell_decimal_id(m.group(1), m.group(2)),
        out,
    )

    # Remaining integers (dates, years, pain scales, counts)
    out = re.sub(
        r"\b(\d+)\b",
        lambda m: number_to_indonesian_words(int(m.group(1))),
        out,
    )

    # Slash-separated words (e.g. "dokter/apoteker") -> natural spoken Indonesian "atau".
    out = re.sub(r"\b([A-Za-z]{2,})\s*/\s*([A-Za-z]{2,})\b", r"\1 atau \2", out)

    # Expand uppercase medical acronyms into crisp Indonesian phonetic syllables.
    for pattern, spoken_form in _ID_ACRONYM_EXPANSIONS:
        out = pattern.sub(spoken_form, out)

    # Replace colons/semicolons/parentheses with natural comma pauses for smoother F5-TTS prosody.
    out = out.replace(":", ",").replace(";", ",")
    out = re.sub(r"[()]", " ", out)
    out = re.sub(r"\s+([.,!?])", r"\1", out)
    out = re.sub(r"\s+", " ", out).strip()
    return out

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


def _batch_f5_sentences(text: str, *, max_chars: int = 190, min_chars: int = 45) -> list[str]:
    """Group sentences cleanly for F5-TTS, merging tiny <min_chars chunks to prevent ref_text echo."""
    sentences = split_speech_sentences(text) or ([text.strip()] if (text or "").strip() else [])
    batches: list[str] = []
    current = ""
    for sent in sentences:
        if not current:
            current = sent
        elif len(current) < min_chars or len(current) + 1 + len(sent) <= max_chars:
            current = f"{current} {sent}"
        else:
            batches.append(current)
            current = sent
    if current:
        if batches and len(current) < min_chars:
            batches[-1] = f"{batches[-1]} {current}"
        else:
            batches.append(current)
    return batches


def _compute_f5_batch_speed(text: str, base_speed: float = DEFAULT_ID_F5_SPEED) -> float:
    """Keep long chunks at base_speed (avoiding ref_text echo) while giving short chunks extra room."""
    base = float(base_speed)
    n = len((text or "").strip())
    if n >= 120:
        return round(base, 3)
    min_speed = max(0.76, base - 0.16)
    ratio = max(0.0, min(1.0, (n - 40) / 80.0))
    return round(min_speed + (base - min_speed) * ratio, 3)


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
        seed: int | None = DEFAULT_ID_F5_SEED,
        device: str | None = None,
    ) -> None:
        from huggingface_hub import hf_hub_download
        import torch

        _ensure_soundfile_torchaudio_loader()
        from f5_tts.api import F5TTS

        self.device = device or ("cuda" if torch.cuda.is_available() else "cpu")
        self.nfe_step = int(nfe_step)
        self.speed = float(speed)
        self.seed = seed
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

        batches = _batch_f5_sentences(text)
        if not batches:
            return np.zeros(0, dtype=np.float32), self.sample_rate

        parts: list[Any] = []
        out_sr = self.sample_rate
        with self._lock:
            for idx, batch in enumerate(batches):
                gen_chunk = batch if batch[-1] in ".!?" else f"{batch}."
                batch_speed = _compute_f5_batch_speed(gen_chunk, self.speed)
                wav_out, sr, _ = self._f5.infer(
                    ref_file=str(self.ref_wav_path),
                    ref_text=self.ref_text,
                    gen_text=gen_chunk,
                    nfe_step=self.nfe_step,
                    speed=batch_speed,
                    cfg_strength=2.0,
                    sway_sampling_coef=-1.0,
                    cross_fade_duration=0.15,
                    seed=self.seed,
                )
                out_sr = int(sr)
                if idx > 0:
                    parts.append(np.zeros(int(out_sr * 0.22), dtype=np.float32))
                parts.append(np.asarray(wav_out, dtype=np.float32).reshape(-1))
            if self.device == "cuda":
                torch.cuda.empty_cache()

        self.sample_rate = out_sr
        combined = np.concatenate(parts) if len(parts) > 1 else parts[0]
        return np.ascontiguousarray(combined.astype(np.float32, copy=False)), out_sr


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


def compute_lowpass_rms_envelope(
    samples: Any,
    sample_rate: int,
    *,
    cutoff_hz: float = 2.5,
    frame_hz: float = 20.0,
) -> list[float]:
    """Extract a < 3 Hz low-pass filtered RMS speech envelope in [0.0, 1.0] for procedural head nods."""
    sr = max(1, int(sample_rate))
    hop = max(1, int(round(sr / max(1.0, float(frame_hz)))))
    try:
        total = len(samples)
    except TypeError:
        return []
    if total == 0:
        return []

    # Strictly clamp cutoff below 3 Hz per Design Bible Section 2B
    fc = max(0.5, min(2.9, float(cutoff_hz)))
    dt = hop / sr
    alpha = 1.0 - math.exp(-2.0 * math.pi * fc * dt)

    envelope: list[float] = []
    smoothed = 0.0

    # Fast vectorized path when samples is a NumPy ndarray; pure-Python fallback for headless CI lists.
    if hasattr(samples, "shape") and hasattr(samples, "dtype"):
        try:
            import numpy as np

            arr = np.asarray(samples, dtype=np.float32).reshape(-1)
            n_frames = (arr.size + hop - 1) // hop
            padded = np.zeros(n_frames * hop, dtype=np.float32)
            padded[: arr.size] = arr
            frames = padded.reshape(n_frames, hop)
            rms_vals = np.sqrt(np.mean(frames * frames, axis=1))
            for rms in rms_vals:
                norm = min(1.0, float(rms) * 3.0)
                smoothed += (norm - smoothed) * alpha
                envelope.append(round(max(0.0, min(1.0, smoothed)), 4))
            return envelope
        except Exception:
            pass

    for start in range(0, total, hop):
        end = min(total, start + hop)
        chunk = samples[start:end]
        n = end - start
        if n <= 0:
            continue
        mean_sq = sum(float(v) * float(v) for v in chunk) / n
        rms = math.sqrt(max(0.0, mean_sq))
        # Scale natural speech RMS (~0.05..0.30) cleanly into [0.0, 1.0]
        norm = min(1.0, rms * 3.0)
        smoothed += (norm - smoothed) * alpha
        envelope.append(round(max(0.0, min(1.0, smoothed)), 4))
    return envelope


def discover_piper_voice_models(
    voices_dir: Path = DEFAULT_PIPER_VOICES_DIR,
) -> dict[str, Path]:
    """Discover optional open-licensed Piper ONNX voice drop-ins under data/voices/."""
    vdir = Path(voices_dir)
    if not vdir.is_dir():
        return {}
    found: dict[str, Path] = {}
    candidates = sorted(vdir.glob("*.onnx"))
    for lang, preferred, prefix in (
        ("en", "en_US-baymax-calm.onnx", "en_"),
        ("id", "id_ID-baymax-calm.onnx", "id_"),
    ):
        exact = vdir / preferred
        if exact.is_file() and exact.with_suffix(".onnx.json").is_file():
            found[lang] = exact
            continue
        for cand in candidates:
            if cand.name.lower().startswith(prefix) and cand.with_suffix(".onnx.json").is_file():
                found[lang] = cand
                break
    return found


class PiperOnnxBackend:
    """Fast CPU-only local Piper VITS ONNX backend for open-licensed Baymax voices."""

    def __init__(self, model_path: Path) -> None:
        from piper.voice import PiperVoice

        self.model_path = Path(model_path)
        self._voice = PiperVoice.load(str(self.model_path))
        self.sample_rate = int(getattr(self._voice.config, "sample_rate", 22050))

    def synthesize(self, text: str) -> tuple[Any, int]:
        import numpy as np

        chunks = []
        for chunk in self._voice.synthesize(text):
            arr = getattr(chunk, "audio_float_array", None)
            if arr is not None:
                chunks.append(np.asarray(arr, dtype=np.float32).reshape(-1))
            else:
                pcm = getattr(chunk, "audio_int16_bytes", b"")
                if pcm:
                    chunks.append(np.frombuffer(pcm, dtype=np.int16).astype(np.float32) / 32768.0)
        if not chunks:
            return np.zeros(0, dtype=np.float32), self.sample_rate
        combined = np.concatenate(chunks) if len(chunks) > 1 else chunks[0]
        return np.ascontiguousarray(combined.astype(np.float32, copy=False)), self.sample_rate


def _default_play(audio_np: Any, sample_rate: int) -> None:
    import numpy as np
    import sounddevice as sd

    arr = np.asarray(audio_np, dtype=np.float32).reshape(-1).copy()
    if arr.size == 0:
        return
    fade = min(int(sample_rate * 0.005), arr.size // 4)
    if fade > 1:
        ramp = np.linspace(0.0, 1.0, fade, dtype=np.float32)
        arr[:fade] *= ramp
        arr[-fade:] *= ramp[::-1]
    sd.play(arr, samplerate=sample_rate)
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
        self.piper_voices: dict[str, Any] = {}

        # Prefer open-licensed Piper ONNX drop-ins in data/voices/ if present and piper-tts installed.
        for lang_key, onnx_path in discover_piper_voice_models().items():
            try:
                self.piper_voices[lang_key] = PiperOnnxBackend(onnx_path)
                print(f"[TTS] Piper ONNX ({lang_key}) aktif: {onnx_path.name}")
            except Exception:
                pass

        if id_voice_path is not None and "id" not in self.piper_voices:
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
        piper_map = getattr(self, "piper_voices", None) or {}
        return (
            "id" in piper_map
            or getattr(self, "id_f5", None) is not None
            or (self.id_model is not None and self.id_voice_state is not None)
        )

    @property
    def id_backend_name(self) -> str:
        piper_map = getattr(self, "piper_voices", None) or {}
        if "id" in piper_map:
            return "piper-onnx"
        if getattr(self, "id_f5", None) is not None:
            return "f5-tts"
        if self.id_model is not None and self.id_voice_state is not None:
            return "pocket-tts"
        return "none"

    def _play_with_rms(
        self,
        audio_np: Any,
        sample_rate: int,
        on_rms: Callable[[float], None] | None = None,
    ) -> None:
        if on_rms is None:
            self._play_fn(audio_np, sample_rate)
            return

        stop_env = threading.Event()
        envelope = compute_lowpass_rms_envelope(audio_np, sample_rate, cutoff_hz=2.5, frame_hz=20.0)

        def _stream_env() -> None:
            for val in envelope:
                if stop_env.is_set():
                    break
                try:
                    on_rms(val)
                except Exception:
                    break
                if stop_env.wait(0.05):
                    break

        env_thread = threading.Thread(target=_stream_env, daemon=True)
        env_thread.start()
        try:
            self._play_fn(audio_np, sample_rate)
        finally:
            stop_env.set()
            env_thread.join(timeout=0.3)
            try:
                on_rms(0.0)
            except Exception:
                pass

    def speak(
        self,
        text: str,
        *,
        language: str | None = None,
        on_rms: Callable[[float], None] | None = None,
    ) -> None:
        cleaned = re.sub(r"\s+", " ", (text or "").strip())
        if not cleaned:
            return
        lang = language or detect_speech_language(cleaned)
        piper_map = getattr(self, "piper_voices", None) or {}
        if lang == "id" and self.has_indonesian:
            normalized_id = normalize_indonesian_for_tts(cleaned)
            if not normalized_id:
                return
            if "id" in piper_map:
                audio_np, sr = piper_map["id"].synthesize(normalized_id)
                self._play_with_rms(audio_np, sr, on_rms=on_rms)
                return
            if getattr(self, "id_f5", None) is not None:
                gen_text = normalized_id if normalized_id[-1] in ".!?" else f"{normalized_id}."
                audio_np, sr = self.id_f5.synthesize(gen_text)
                self._play_with_rms(audio_np, sr, on_rms=on_rms)
                return

            id_speed = float(getattr(self, "id_speed", 1.0))
            pause_s = max(0.0, float(getattr(self, "id_sentence_pause_s", 0.0)))
            if pause_s > 0.0 or abs(id_speed - 1.0) > 1e-3:
                import numpy as np

                sentences = split_speech_sentences(normalized_id)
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
                self._play_with_rms(combined, self.id_sample_rate, on_rms=on_rms)
                return

            audio = self.id_model.generate_audio(self.id_voice_state, normalized_id)
            self._play_with_rms(audio.numpy(), self.id_sample_rate, on_rms=on_rms)
            return

        if "en" in piper_map:
            audio_np, sr = piper_map["en"].synthesize(cleaned)
            self._play_with_rms(audio_np, sr, on_rms=on_rms)
            return

        audio = self.model.generate_audio(self.voice_state, cleaned)
        self._play_with_rms(audio.numpy(), self.sample_rate, on_rms=on_rms)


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
