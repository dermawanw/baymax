from pathlib import Path
import struct
import pytest
from baymax.tts import DEFAULT_ID_CONFIG, DEFAULT_ID_VOICE, BaymaxTTS, detect_speech_language


def test_detect_speech_language_distinguishes_indonesian_and_english():
    for id_text in (
        "Halo, saya Baymax, pendamping kesehatan pribadi Anda.",
        "Kurang tidur membuat sistem saraf lelah dan bisa memicu pusing ringan. Konsultasikan ke dokter jika keluhan berlanjut.",
        "Baik, saya akan sembunyi di background sebentar.",
        "Saya tidak mengenal obat Zyloprax-900. Sebaiknya periksa ke apoteker atau dokter.",
        "Maaf, kamera sedang tidak bisa diakses saat ini.",
    ):
        assert detect_speech_language(id_text) == "id", id_text

    for en_text in (
        "Hello. I am Baymax, your personal healthcare companion.",
        "On a scale of one to ten, how would you rate your pain?",
        "Your BMI is 21.97 kilograms per square meter.",
        "Okay, I will stay in the background.",
        "Shutting down now. Take care.",
    ):
        assert detect_speech_language(en_text) == "en", en_text


def test_load_audio_prompt_tensor_reads_ieee_float32_wav(tmp_path):
    np = pytest.importorskip("numpy")
    torch = pytest.importorskip("torch")
    scipy_wav = pytest.importorskip("scipy.io.wavfile")
    from baymax.tts import load_audio_prompt_tensor

    wav_path = tmp_path / "float32_ref.wav"
    sr = 24000
    samples = np.linspace(-0.5, 0.5, sr * 2, dtype=np.float32)
    scipy_wav.write(str(wav_path), sr, samples)

    # Confirm the fixture is indeed IEEE float32 (format tag 3), which stdlib wave.open rejects.
    raw_hdr = wav_path.read_bytes()
    fmt_pos = raw_hdr.index(b"fmt ")
    w_format_tag = struct.unpack_from("<H", raw_hdr, fmt_pos + 8)[0]
    assert w_format_tag == 3

    tensor = load_audio_prompt_tensor(
        wav_path, target_sample_rate=24000, truncate=True, max_seconds=1.0
    )
    assert isinstance(tensor, torch.Tensor)
    assert tensor.ndim == 2
    assert tensor.shape[0] == 1
    assert tensor.shape[1] == sr
    assert tensor.dtype == torch.float32

    from baymax.tts import DEFAULT_ID_EOS_THRESHOLD, DEFAULT_ID_PROMPT_SECONDS

    assert DEFAULT_ID_EOS_THRESHOLD == -6.0
    assert 5.0 <= DEFAULT_ID_PROMPT_SECONDS <= 15.0


def test_baymax_tts_routes_indonesian_and_english_voices():
    played = []

    class _FakeAudio:
        def __init__(self, tag: str):
            self.tag = tag

        def numpy(self):
            return self.tag

    class _FakeModel:
        def __init__(self, tag: str, sr: int):
            self.tag = tag
            self.sample_rate = sr
            self.calls = []

        def generate_audio(self, state, text):
            self.calls.append((state, text))
            return _FakeAudio(f"{self.tag}:{text}")

    tts = BaymaxTTS.__new__(BaymaxTTS)
    tts.model = _FakeModel("en_model", 24000)
    tts.voice_state = "en_state"
    tts.sample_rate = 24000
    tts.id_model = _FakeModel("id_model", 24000)
    tts.id_voice_state = "id_state"
    tts.id_sample_rate = 24000
    tts._play_fn = lambda audio, sr: played.append((audio, sr))

    tts.speak("Hello, I am Baymax.")
    tts.speak("Halo, saya Baymax, pendamping kesehatan Anda.")

    assert tts.model.calls == [("en_state", "Hello, I am Baymax.")]
    assert tts.id_model.calls == [("id_state", "Halo, saya Baymax, pendamping kesehatan Anda.")]
    assert played == [
        ("en_model:Hello, I am Baymax.", 24000),
        ("id_model:Halo, saya Baymax, pendamping kesehatan Anda.", 24000),
    ]

    # When Indonesian model is absent, falls back cleanly to English model without error.
    tts.id_model = None
    tts.id_voice_state = None
    tts.speak("Halo, apakah kamu baik-baik saja?")
    assert len(tts.model.calls) == 2
    assert DEFAULT_ID_VOICE == Path("data/baymax_indo.wav")
    assert "anak10thn/pocket-tts-indonesian" in DEFAULT_ID_CONFIG


def test_split_speech_sentences_preserves_decimals_and_splits_cleanly():
    from baymax.tts import split_speech_sentences

    assert split_speech_sentences(
        "BMI Anda 21.97 kg/m^2. Istirahat cukup ya! Apakah ada nyeri?"
    ) == [
        "BMI Anda 21.97 kg/m^2.",
        "Istirahat cukup ya!",
        "Apakah ada nyeri?",
    ]
    assert split_speech_sentences("   ") == []
    assert split_speech_sentences("Halo Baymax") == ["Halo Baymax"]


def test_time_stretch_audio_and_indonesian_calm_pacing():
    np = pytest.importorskip("numpy")
    pytest.importorskip("av")
    from baymax.tts import DEFAULT_ID_SENTENCE_PAUSE_S, DEFAULT_ID_SPEED, time_stretch_audio

    assert 0.80 <= DEFAULT_ID_SPEED <= 0.90
    assert 0.20 <= DEFAULT_ID_SENTENCE_PAUSE_S <= 0.50

    sr = 24000
    t = np.arange(sr, dtype=np.float32) / sr
    tone = (0.3 * np.sin(2.0 * np.pi * 220.0 * t)).astype(np.float32)

    unchanged = time_stretch_audio(tone, sr, speed=1.0)
    assert len(unchanged) == len(tone)

    slower = time_stretch_audio(tone, sr, speed=DEFAULT_ID_SPEED)
    assert np.isfinite(slower).all()
    assert len(slower) > int(len(tone) * 1.10)


def test_prepare_f5_reference_clip_slices_long_float32_wav_and_preserves_short_wav(tmp_path):
    np = pytest.importorskip("numpy")
    scipy_wav = pytest.importorskip("scipy.io.wavfile")
    import wave
    from baymax.tts import DEFAULT_ID_F5_REPO, DEFAULT_ID_REF_TEXT, prepare_f5_reference_clip

    assert DEFAULT_ID_F5_REPO == "Eempostor/F5-TTS-INDO-FINETUNE-V2"
    assert "pemulihan" in DEFAULT_ID_REF_TEXT.lower()

    # Long 35s float32 WAV -> sliced cleanly to 22.35s..31.55s PCM16 WAV (~9.2s)
    sr = 24000
    long_wav = tmp_path / "baymax_indo.wav"
    long_samples = (0.2 * np.sin(2.0 * np.pi * 200.0 * np.arange(sr * 35, dtype=np.float32) / sr)).astype(
        np.float32
    )
    scipy_wav.write(str(long_wav), sr, long_samples)

    out_long = tmp_path / "ref_long.wav"
    ref_path, ref_text = prepare_f5_reference_clip(long_wav, out_long)
    assert ref_path == out_long
    assert ref_text == DEFAULT_ID_REF_TEXT
    with wave.open(str(ref_path), "rb") as wf:
        dur = wf.getnframes() / wf.getframerate()
        assert wf.getsampwidth() == 2
        assert 8.0 <= dur <= 10.5

    # Short 6s WAV with companion .txt transcript -> preserved whole and loads custom ref_text
    short_wav = tmp_path / "custom.wav"
    (tmp_path / "custom_ref.txt").write_text("Halo ini tes suara kustom.", encoding="utf-8")
    scipy_wav.write(str(short_wav), sr, long_samples[: sr * 6])

    out_short = tmp_path / "ref_short.wav"
    ref_path2, ref_text2 = prepare_f5_reference_clip(short_wav, out_short)
    assert ref_path2 == out_short
    assert ref_text2 == "Halo ini tes suara kustom."
    with wave.open(str(ref_path2), "rb") as wf:
        dur2 = wf.getnframes() / wf.getframerate()
        assert 5.5 <= dur2 <= 6.2


def test_baymax_tts_routes_indonesian_to_f5_backend_with_terminal_punctuation():
    played = []
    f5_calls = []

    class _FakeF5Backend:
        sample_rate = 24000

        def synthesize(self, text: str):
            f5_calls.append(text)
            return f"f5:{text}", 24000

    class _FakeEnAudio:
        def __init__(self, tag: str):
            self.tag = tag

        def numpy(self):
            return self.tag

    class _FakeEnModel:
        def __init__(self):
            self.calls = []

        def generate_audio(self, state, text):
            self.calls.append((state, text))
            return _FakeEnAudio(f"en:{text}")

    tts = BaymaxTTS.__new__(BaymaxTTS)
    tts.model = _FakeEnModel()
    tts.voice_state = "en_state"
    tts.sample_rate = 24000
    tts.id_f5 = _FakeF5Backend()
    tts.id_model = None
    tts.id_voice_state = None
    tts.id_sample_rate = 24000
    tts._play_fn = lambda audio, sr: played.append((audio, sr))

    assert tts.has_indonesian is True
    assert tts.id_backend_name == "f5-tts"

    tts.speak("Halo, saya Baymax, pendamping kesehatan pribadi Anda")
    tts.speak("Hello. I am Baymax.")

    assert f5_calls == ["Halo, saya Baymax, pendamping kesehatan pribadi Anda."]
    assert tts.model.calls == [("en_state", "Hello. I am Baymax.")]
    assert played == [
        ("f5:Halo, saya Baymax, pendamping kesehatan pribadi Anda.", 24000),
        ("en:Hello. I am Baymax.", 24000),
    ]


def test_number_to_indonesian_words_covers_dates_scales_and_years():
    from baymax.tts import number_to_indonesian_words

    assert number_to_indonesian_words(0) == "nol"
    assert number_to_indonesian_words(3) == "tiga"
    assert number_to_indonesian_words(10) == "sepuluh"
    assert number_to_indonesian_words(11) == "sebelas"
    assert number_to_indonesian_words(16) == "enam belas"
    assert number_to_indonesian_words(17) == "tujuh belas"
    assert number_to_indonesian_words(26) == "dua puluh enam"
    assert number_to_indonesian_words(100) == "seratus"
    assert number_to_indonesian_words(172) == "seratus tujuh puluh dua"
    assert number_to_indonesian_words(1000) == "seribu"
    assert number_to_indonesian_words(2026) == "dua ribu dua puluh enam"


def test_normalize_indonesian_for_tts_expands_dates_scales_decimals_and_units():
    from baymax.tts import normalize_indonesian_for_tts

    sample = (
        "Catatan kesehatan terbaru Anda adalah sebagai berikut: "
        "pada tanggal 16 Desember skala nyeri 3. "
        "Selanjutnya, pada tanggal 17 Desember, skala nyeri 3. "
        "Paling akhir, pada 26 Desember, nyeri dada dengan skala nyeri 5."
    )
    out = normalize_indonesian_for_tts(sample)
    assert "enam belas Desember" in out
    assert "tujuh belas Desember" in out
    assert "dua puluh enam Desember" in out
    assert "skala nyeri tiga" in out
    assert "skala nyeri lima" in out
    assert ":" not in out
    assert not any(ch.isdigit() for ch in out)

    bmi_out = normalize_indonesian_for_tts("BMI Anda 21.97 kg/m^2 dari 65 kg dan 172 cm, suhu 38,5°C, skala 1-10 atau 3/10 (98%).")
    assert "dua puluh satu koma sembilan tujuh kilogram per meter persegi" in bmi_out
    assert "enam puluh lima kilogram" in bmi_out
    assert "seratus tujuh puluh dua sentimeter" in bmi_out
    assert "tiga puluh delapan koma lima derajat Celsius" in bmi_out
    assert "satu sampai sepuluh" in bmi_out
    assert "tiga dari sepuluh" in bmi_out
    assert "sembilan puluh delapan persen" in bmi_out
    assert not any(ch.isdigit() for ch in bmi_out)

    iso_out = normalize_indonesian_for_tts(
        "Catatan pada 2026-12-17 pukul 08:30 dan 17/12/2026 pukul 14:00."
    )
    assert "tujuh belas Desember dua ribu dua puluh enam" in iso_out
    assert "pukul delapan tiga puluh" in iso_out
    assert "pukul empat belas" in iso_out
    assert "sampai" not in iso_out
    assert "dari" not in iso_out
    assert not any(ch.isdigit() for ch in iso_out)


def test_f5_batch_sentences_merges_short_lead_and_tail_sentences():
    from baymax.tts import _batch_f5_sentences

    batches = _batch_f5_sentences(
        "Tentu, saya ulangi lagi. "
        "Catatan kesehatan terbaru Anda adalah sebagai berikut, pada tanggal enam belas Desember skala nyeri tiga. "
        "Selanjutnya, pada tanggal tujuh belas Desember, sakit kepala skala nyeri tiga. "
        "Baik."
    )
    assert len(batches) == 2
    assert batches[0].startswith("Tentu, saya ulangi lagi. Catatan kesehatan")
    assert batches[-1].endswith("Baik.")
    assert all(len(chunk) >= 45 for chunk in batches)


def test_normalize_indonesian_for_tts_keeps_numbered_list_markers_attached_to_items():
    from baymax.tts import _batch_f5_sentences, normalize_indonesian_for_tts

    raw = (
        "Saya telah menyegarkan riwayat kesehatan Anda. "
        "Berikut adalah empat entri terbaru yang tercatat: "
        "1. 16 Desember 2026: Kepala agak pusing dengan skala nyeri 3. "
        "2. 17 Desember 2026: Head pain dengan skala nyeri 3. "
        "3. 26 Desember 2026: Chest pain reported dengan skala nyeri 5. "
        "4. 29 Desember 2026: Sakit kepala ringan dengan skala nyeri 3."
    )
    normalized = normalize_indonesian_for_tts(raw)
    assert "Nomor satu, enam belas Desember" in normalized
    assert "Nomor dua, tujuh belas Desember" in normalized
    assert "Nomor tiga, dua puluh enam Desember" in normalized
    assert "Nomor empat, dua puluh sembilan Desember" in normalized
    assert "tercatat, satu." not in normalized
    assert "skala nyeri tiga. dua." not in normalized
    assert "skala nyeri tiga. tiga." not in normalized
    assert "skala nyeri lima. empat." not in normalized

    batches = _batch_f5_sentences(normalized)
    for batch in batches:
        assert not batch.endswith(" satu.")
        assert not batch.endswith(" dua.")
        assert not batch.endswith(" empat.")
        assert not batch.endswith(" tiga. tiga.")


def test_baymax_tts_normalizes_indonesian_numbers_before_f5_synthesis():
    f5_calls = []

    class _FakeF5:
        sample_rate = 24000

        def synthesize(self, text: str):
            f5_calls.append(text)
            return text, 24000

    tts = BaymaxTTS.__new__(BaymaxTTS)
    tts.model = None
    tts.voice_state = None
    tts.sample_rate = 24000
    tts.id_f5 = _FakeF5()
    tts.id_model = None
    tts.id_voice_state = None
    tts.id_sample_rate = 24000
    tts._play_fn = lambda _a, _sr: None

    tts.speak("Pada tanggal 17 Desember skala nyeri Anda 5.")
    assert f5_calls == ["Pada tanggal tujuh belas Desember skala nyeri Anda lima."]


def test_compute_lowpass_rms_envelope_and_piper_voice_discovery(tmp_path):
    import math
    from baymax.tts import compute_lowpass_rms_envelope, discover_piper_voice_models

    sr = 24000
    # Silence -> near zero RMS
    silent = [0.0] * (sr // 2)
    env_silent = compute_lowpass_rms_envelope(silent, sr, cutoff_hz=2.5, frame_hz=20.0)
    assert len(env_silent) >= 8
    assert max(env_silent) <= 0.01

    # Speech-level sine burst -> smooth bounded [0, 1] envelope rising above 0.2
    burst = [0.45 * math.sin(2.0 * math.pi * 130.0 * i / sr) for i in range(sr)]
    env_burst = compute_lowpass_rms_envelope(burst, sr, cutoff_hz=2.5, frame_hz=20.0)
    assert len(env_burst) >= 18
    assert all(0.0 <= v <= 1.0 for v in env_burst)
    assert max(env_burst) >= 0.25

    # Discover open-licensed drop-in Piper ONNX voices under data/voices/
    voices_dir = tmp_path / "voices"
    voices_dir.mkdir()
    for stem in ("en_US-baymax-calm", "id_ID-baymax-calm"):
        (voices_dir / f"{stem}.onnx").write_bytes(b"fake-onnx")
        (voices_dir / f"{stem}.onnx.json").write_text("{}", encoding="utf-8")

    found = discover_piper_voice_models(voices_dir)
    assert found["en"] == voices_dir / "en_US-baymax-calm.onnx"
    assert found["id"] == voices_dir / "id_ID-baymax-calm.onnx"


def test_normalize_indonesian_for_tts_handles_decimal_ranges_emergency_numbers_and_acronyms():
    from baymax.tts import normalize_indonesian_for_tts

    bmi_range = normalize_indonesian_for_tts(
        "Indeks Massa Tubuh (BMI) Anda adalah 22,86 kg/m^2, yang termasuk dalam rentang normal (18,5 - 24,9 kg/m^2)."
    )
    assert "Indeks Massa Tubuh Anda" in bmi_range
    assert "BMI" not in bmi_range
    assert "delapan belas koma lima sampai dua puluh empat koma sembilan kilogram per meter persegi" in bmi_range
    assert "delapan belas,lima" not in bmi_range
    assert " ." not in bmi_range
    assert not any(ch.isdigit() for ch in bmi_range)

    emergency = normalize_indonesian_for_tts(
        "Mohon segera hubungi layanan darurat 112/119, atau segera menuju IGD rumah sakit terdekat."
    )
    assert "satu satu dua atau satu satu sembilan" in emergency
    assert "seratus dua belas" not in emergency
    assert "seratus sembilan belas" not in emergency
    assert "instalasi gawat darurat" in emergency
    assert "IGD" not in emergency

    standalone_em = normalize_indonesian_for_tts(
        "Segera hubungi 112 atau 119 dan periksa ke dokter/apoteker atau UGD. Menurut WHO, hindari obat OTC."
    )
    assert "satu satu dua atau satu satu sembilan" in standalone_em
    assert "dokter atau apoteker" in standalone_em
    assert "unit gawat darurat" in standalone_em
    assert "we ha o" in standalone_em
    assert "obat bebas" in standalone_em

    drug_code = normalize_indonesian_for_tts(
        "Saya tidak yakin dengan obat Zyloprax-900. Kategori BMI dan IMT bukan diagnosis."
    )
    assert "Zyloprax sembilan ratus" in drug_code
    assert "be em i" in drug_code
    assert "i em te" in drug_code


def test_f5_indonesian_defaults_and_short_chunk_speed_prevent_rushed_or_clipped_speech():
    from baymax.tts import (
        DEFAULT_ID_F5_NFE,
        DEFAULT_ID_F5_SEED,
        DEFAULT_ID_F5_SPEED,
        _compute_f5_batch_speed,
    )

    assert DEFAULT_ID_F5_NFE >= 32
    assert DEFAULT_ID_F5_SPEED == 0.95
    assert isinstance(DEFAULT_ID_F5_SEED, int)

    short_speed = _compute_f5_batch_speed(
        "Halo. Saya adalah Baymax, pendamping kesehatan virtual Anda.",
        DEFAULT_ID_F5_SPEED,
    )
    long_speed = _compute_f5_batch_speed(
        "Demam ringan dan badan lemas sering merupakan respons alami tubuh terhadap infeksi ringan. "
        "Anda dapat beristirahat cukup, minum air putih, dan berkonsultasi dengan dokter jika keluhan berlanjut.",
        DEFAULT_ID_F5_SPEED,
    )
    # Short chunks get extra frame headroom to prevent clipped endings; long chunks stay at base_speed (0.95) to avoid ref_text echo.
    assert 0.78 <= short_speed <= 0.86
    assert long_speed == DEFAULT_ID_F5_SPEED

