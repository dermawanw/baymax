import json
import threading
from types import SimpleNamespace

from baymax import tools
from baymax.brain import run_turn
from baymax.bridge import StateBridge
from baymax.rag import MedicalRAG
from baymax.sfx import BaymaxSFXMixer
from baymax.state import OverlayController
from baymax.voice import VOICE_SYSTEM_PROMPT, parse_args, run_voice_loop


def _fake_ollama_resp(content: str = "", tool_calls: list | None = None):
    return SimpleNamespace(
        message=SimpleNamespace(content=content, tool_calls=tool_calls or [])
    )


def _fake_call(name: str, arguments: dict):
    return SimpleNamespace(function=SimpleNamespace(name=name, arguments=arguments))


def test_e2e_bilingual_english_flow_wake_pain_bmi_rag_exit_lock_and_deactivation(tmp_path, monkeypatch):
    monkeypatch.setattr(tools, "DB_FILE", tmp_path / "en_health.db")
    monkeypatch.setattr(tools, "LOG_FILE", tmp_path / "en_missing.jsonl")

    rag_seen = []

    def fake_chat(**kwargs):
        msgs = kwargs["messages"]
        user_msgs = [m["content"] for m in msgs if m["role"] == "user"]
        last_user = user_msgs[-1].lower()
        has_tool_result = any(m.get("role") == "tool" for m in msgs[-2:])
        if "lack of sleep" in last_user:
            sys_text = " ".join(m["content"] for m in msgs if m["role"] == "system")
            rag_seen.append(sys_text)
            return _fake_ollama_resp(
                "[gesture:explain] Insufficient sleep can trigger a mild tension headache. "
                "Please rest and consult a doctor if it persists."
            )
        if "sore arm" in last_user:
            if not has_tool_result:
                return _fake_ollama_resp(
                    tool_calls=[_fake_call("log_health_note", {"note": "Sore arm", "pain_scale": 4})]
                )
            return _fake_ollama_resp(
                "[gesture:nod] I have logged your sore arm with pain level 4. "
                "Please consult a doctor if the pain worsens."
            )
        if "bmi" in last_user:
            if not has_tool_result:
                return _fake_ollama_resp(
                    tool_calls=[_fake_call("calculate_bmi", {"weight_kg": 65, "height_cm": 172})]
                )
            return _fake_ollama_resp(
                "[gesture:nod] Your Body Mass Index is 21.97 kilograms per square meter."
            )
        return _fake_ollama_resp("[gesture:calm] I am here to help.")

    monkeypatch.setattr("baymax.brain.chat", fake_chat)

    bridge = StateBridge()
    bridge_events = []
    bridge.subscribe(bridge_events.append)

    sfx_played = []
    sfx_mixer = BaymaxSFXMixer(play_fn=lambda _samples, _sr: None)
    orig_play = sfx_mixer.play

    def track_sfx(name):
        if name:
            sfx_played.append(name)
        return orig_play(name)

    sfx_mixer.play = track_sfx

    wake_calls = iter(
        [
            ("hey_bay_max", 0.91),
            ("hey_bay_max", 0.88),
            ("hey_bay_max", 0.85),
            ("hey_bay_max", 0.84),
            ("hey_bay_max", 0.87),
            ("hey_bay_max", 0.90),
        ]
    )

    class _FakeWake:
        label = "hey_bay_max"

        def wait_for_wake(self, *, cooldown_s=0.0, stop_event=None):
            return next(wake_calls, None)

    transcripts = iter(
        [
            "Ow, my arm!",
            "Log a sore arm with pain scale 4.",
            "Calculate my BMI, 65 kg and 172 cm.",
            "Why does lack of sleep cause a headache?",
            "Shut down now.",
            "I am satisfied with my care.",
        ]
    )

    class _FakeSTT:
        def record_vad(self, *, stop_event=None):
            return [0.1]

        def transcribe(self, _audio):
            return next(transcripts)

    spoken = []

    class _FakeTTS:
        def speak(self, text, *, on_rms=None, **_kw):
            spoken.append(text)
            if on_rms is not None:
                on_rms(0.42)
                on_rms(0.0)

    ctrl = OverlayController(hide_delay_s=3.0, show_idle=True)
    run_voice_loop(
        stt=_FakeSTT(),
        tts=_FakeTTS(),
        wake=_FakeWake(),
        args=parse_args(["--ui"]),
        controller=ctrl,
        bridge=bridge,
        sfx=sfx_mixer,
        rag=MedicalRAG(),
        stop_event=threading.Event(),
        turn_fn=run_turn,
    )

    # 1. Wake word emitted wake state + vinyl_rub SFX
    assert "vinyl_rub" in sfx_played
    assert any(ev["state"] == "wake" for ev in bridge_events)

    # 2. Pain trigger emitted scanning -> pain_scale + scan_chime -> ui_pop
    assert "scan_chime" in sfx_played
    assert "ui_pop" in sfx_played
    assert any(ev["chest_screen"] == "BODY_SCAN" for ev in bridge_events)
    assert any(ev["chest_screen"] == "PAIN_SCALE" for ev in bridge_events)

    # 3. SQLite persisted both health note (pain=4) and BMI (21.97)
    logs = json.loads(tools.get_recent_health_logs(limit=5))
    assert logs["count"] == 1
    assert logs["entries"][0]["note"] == "Sore arm"
    assert logs["entries"][0]["pain_scale"] == 4
    bmi_hist = json.loads(tools.get_bmi_history(limit=5))
    assert bmi_hist["count"] == 1
    assert bmi_hist["entries"][0]["bmi"] == 21.97

    # 4. RAG injected MedlinePlus reference ephemerally
    assert rag_seen and "MedlinePlus" in rag_seen[0]

    # 5. RMS envelope reached StateBridge during speaking
    assert any(ev["speech_rms"] == 0.42 for ev in bridge_events)

    # 6. Exit lock refused "Shut down now." then confirmed on "I am satisfied with my care."
    assert any("cannot deactivate until you say you are satisfied" in s.lower() for s in spoken)
    assert any(ev["state"] == "deactivating" and ev["sfx"] == "air_release" for ev in bridge_events)
    assert "air_release" in sfx_played
    ctrl.drain()
    assert ctrl.shutdown_requested is True


def test_e2e_bilingual_indonesian_flow_pain_emergency_bmi_and_exit_protocol(tmp_path, monkeypatch):
    monkeypatch.setattr(tools, "DB_FILE", tmp_path / "id_health.db")
    monkeypatch.setattr(tools, "LOG_FILE", tmp_path / "id_missing.jsonl")

    llm_inputs = []

    def fake_chat(**kwargs):
        msgs = kwargs["messages"]
        last_user = [m["content"] for m in msgs if m["role"] == "user"][-1]
        llm_inputs.append(last_user)
        has_tool_result = any(m.get("role") == "tool" for m in msgs[-2:])
        if "bmi" in last_user.lower():
            if not has_tool_result:
                return _fake_ollama_resp(
                    tool_calls=[_fake_call("calculate_bmi", {"weight_kg": 70, "height_cm": 175})]
                )
            return _fake_ollama_resp(
                "[gesture:nod] Indeks Massa Tubuh Anda adalah 22,86 kilogram per meter persegi."
            )
        return _fake_ollama_resp("[gesture:calm] Baik, saya siap membantu Anda.")

    monkeypatch.setattr("baymax.brain.chat", fake_chat)

    bridge = StateBridge()
    bridge_events = []
    bridge.subscribe(bridge_events.append)

    sfx_played = []
    sfx_mixer = BaymaxSFXMixer(play_fn=lambda _s, _sr: None)
    sfx_mixer.play = lambda name: (sfx_played.append(name) if name else None) or bool(name)

    transcripts = iter(
        [
            "Aduh, kepala saya sakit.",
            "Saya nyeri dada hebat dan sesak napas.",
            "Hitung BMI saya 70 kg 175 cm.",
            "Matikan sistem sekarang.",
            "Saya puas dengan perawatan saya.",
        ]
    )

    class _FakeSTT:
        def record_vad(self, *, stop_event=None):
            return [0.1]

        def transcribe(self, _audio):
            return next(transcripts)

    spoken = []

    class _FakeTTS:
        def speak(self, text, **_kw):
            spoken.append(text)

    ctrl = OverlayController(hide_delay_s=3.0, show_idle=True)
    run_voice_loop(
        stt=_FakeSTT(),
        tts=_FakeTTS(),
        wake=None,
        args=parse_args(["--manual", "--ui"]),
        controller=ctrl,
        bridge=bridge,
        sfx=sfx_mixer,
        rag=MedicalRAG(),
        stop_event=threading.Event(),
        input_fn=lambda _: "",
        turn_fn=run_turn,
    )

    # Emergency red-flag bypassed LLM completely and escalated 112/119 with alert screen
    assert all("nyeri dada" not in inp.lower() for inp in llm_inputs)
    assert any("112" in s and "119" in s for s in spoken)
    assert any(
        ev["chest_screen"] == "MEDICAL_DATA" and ev.get("meta", {}).get("alert") is True
        for ev in bridge_events
    )

    # BMI tool ran & persisted in SQLite
    bmi_hist = json.loads(tools.get_bmi_history(limit=5))
    assert bmi_hist["count"] == 1
    assert bmi_hist["entries"][0]["bmi"] == 22.86

    # Indonesian exit lock refused "Matikan sistem sekarang." and deactivated on "Saya puas dengan perawatan saya."
    assert any("tidak dapat dinonaktifkan sebelum anda mengatakan" in s.lower() for s in spoken)
    assert any("sampai jumpa" in s.lower() for s in spoken)
    assert "air_release" in sfx_played
    ctrl.drain()
    assert ctrl.shutdown_requested is True
