import math
import threading
import wave

from baymax.sfx import (
    DEFAULT_SFX_DIR,
    SFX_NAMES,
    BaymaxSFXMixer,
    generate_all_sfx_assets,
    synthesize_sfx_pcm16,
)


def _rms_dbfs(pcm16_bytes: bytes) -> float:
    import struct

    n = len(pcm16_bytes) // 2
    if n == 0:
        return -120.0
    samples = struct.unpack(f"<{n}h", pcm16_bytes)
    mean_sq = sum((s / 32768.0) ** 2 for s in samples) / n
    rms = math.sqrt(mean_sq)
    return 20.0 * math.log10(max(rms, 1e-9))


def test_synthesize_all_4_foley_sfx_meet_design_bible_durations_and_levels(tmp_path):
    assert set(SFX_NAMES) == {"vinyl_rub", "scan_chime", "ui_pop", "air_release"}

    written = generate_all_sfx_assets(tmp_path)
    assert set(written.keys()) == set(SFX_NAMES)

    expected_durations = {
        "vinyl_rub": (0.25, 0.70),
        "scan_chime": (0.55, 1.30),
        "ui_pop": (0.08, 0.30),
        "air_release": (0.80, 1.20),  # Section 4C: 0.8-1.2s pneumatic fade-out
    }

    for name, (lo_s, hi_s) in expected_durations.items():
        wav_path = written[name]
        assert wav_path.is_file()
        with wave.open(str(wav_path), "rb") as wf:
            assert wf.getnchannels() == 1
            assert wf.getsampwidth() == 2
            assert wf.getframerate() == 24000
            dur = wf.getnframes() / wf.getframerate()
            assert lo_s <= dur <= hi_s, f"{name} duration {dur:.2f}s out of [{lo_s}, {hi_s}]"
            pcm = wf.readframes(wf.getnframes())
            dbfs = _rms_dbfs(pcm)
            assert -38.0 <= dbfs <= -10.0, f"{name} RMS {dbfs:.1f} dBFS unexpected"
            if name == "vinyl_rub":
                # Section 4C: very subtle vinyl rub around -22 dBFS
                assert -28.0 <= dbfs <= -18.0


def test_sfx_mixer_plays_non_blocking_and_maps_states_cleanly(tmp_path):
    generate_all_sfx_assets(tmp_path)
    played = []
    done_evt = threading.Event()

    def fake_play(samples, sr):
        played.append((len(samples), sr))
        done_evt.set()

    mixer = BaymaxSFXMixer(sfx_dir=tmp_path, play_fn=fake_play)
    assert mixer.play("vinyl_rub") is True
    assert done_evt.wait(timeout=2.0)
    assert len(played) == 1
    assert played[0][1] == 24000

    # Unknown SFX or disabled mixer safely returns False without raising
    assert mixer.play("unknown_sfx") is False
    muted = BaymaxSFXMixer(sfx_dir=tmp_path, enabled=False, play_fn=fake_play)
    assert muted.play("ui_pop") is False

    # State-to-SFX helper conforms to Section 4C
    assert mixer.sfx_for_state("wake") == "vinyl_rub"
    assert mixer.sfx_for_state("scanning") == "scan_chime"
    assert mixer.sfx_for_state("pain_scale") == "ui_pop"
    assert mixer.sfx_for_state("deactivating") == "air_release"
    assert mixer.sfx_for_state("idle") is None


def test_default_repo_sfx_assets_exist_and_pcm_helper_works():
    assert len(synthesize_sfx_pcm16("ui_pop")) > 0
    for name in SFX_NAMES:
        assert (DEFAULT_SFX_DIR / f"{name}.wav").is_file()


def test_vinyl_rub_and_air_release_are_smooth_tones_without_white_noise_static():
    import struct

    for name in ("vinyl_rub", "air_release"):
        pcm = synthesize_sfx_pcm16(name)
        n = len(pcm) // 2
        samples = [s / 32768.0 for s in struct.unpack(f"<{n}h", pcm)]
        sig_rms = math.sqrt(sum(s * s for s in samples) / max(1, n))
        diffs = [samples[i] - samples[i - 1] for i in range(1, n)]
        diff_rms = math.sqrt(sum(d * d for d in diffs) / max(1, len(diffs)))
        roughness_ratio = diff_rms / max(sig_rms, 1e-9)
        assert roughness_ratio < 0.20, f"{name} sounds like harsh static noise (roughness={roughness_ratio:.3f})"

