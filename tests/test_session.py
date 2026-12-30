import json
import threading
from baymax.brain import ToolResultWithImages
from baymax.session import BaymaxSession
from baymax.state import BaymaxState, OverlayController
from baymax.vision import VisionError


def test_session_agentic_inspect_camera_and_summary_screen_and_gesture():
    ctrl = OverlayController(hide_delay_s=3.0, show_idle=True)
    events = []
    orig_emit = ctrl.emit

    def record_emit(ev):
        events.append(ev)
        orig_emit(ev)
        ctrl.drain(now=10.0)

    ctrl.emit = record_emit

    captured_cameras = []

    def fake_capture(cam_idx: int) -> bytes:
        captured_cameras.append(cam_idx)
        return b"\xff\xd8live-frame"

    def fake_turn(
        history,
        user_text,
        *,
        images=None,
        system_prompt="",
        extra_tools=None,
        on_tool_call=None,
        on_tool_result=None,
        on_gesture=None,
    ):
        assert extra_tools is not None
        cam_out = extra_tools["inspect_camera"](reason="check redness on hand")
        assert isinstance(cam_out, ToolResultWithImages)
        assert cam_out.images == (b"\xff\xd8live-frame",)

        screen_out = extra_tools["show_chest_screen"](
            mode="summary",
            title="Langkah Awal",
            points="Kompres dingin|Hindari menggaruk|Periksa ke dokter",
        )
        assert "summary" in screen_out

        if on_gesture:
            on_gesture("explain")
        return "Terlihat kemerahan ringan. Kompres dingin dan konsultasikan ke dokter bila memburuk."

    spoken = []
    session = BaymaxSession(
        controller=ctrl,
        camera_index=1,
        vision_enabled=True,
        turn_fn=fake_turn,
        capture_fn=fake_capture,
    )
    outcome = session.run_user_turn("Coba cek tangan saya yang merah", speak_fn=spoken.append)

    assert captured_cameras == [1]
    assert outcome.gesture == "explain"
    assert outcome.pending_action is None
    assert "konsultasikan ke dokter" in outcome.reply
    assert spoken == [outcome.reply]
    assert any(
        ev.state is BaymaxState.LOOKING and ev.chest_screen == {"mode": "scan"}
        for ev in events
    )
    speaking_events = [ev for ev in events if ev.state is BaymaxState.SPEAKING]
    assert len(speaking_events) == 1
    assert speaking_events[0].gesture == "explain"
    assert speaking_events[0].subtitle == outcome.reply
    assert speaking_events[0].chest_screen == {
        "mode": "summary",
        "title": "Langkah Awal",
        "points": ["Kompres dingin", "Hindari menggaruk", "Periksa ke dokter"],
    }
    assert events[-1].state is BaymaxState.IDLE


def test_session_handles_camera_disabled_or_error_and_control_baymax_actions():
    ctrl = OverlayController(hide_delay_s=3.0, show_idle=True)
    events = []
    orig_emit = ctrl.emit

    def record_emit(ev):
        events.append(ev)
        orig_emit(ev)
        ctrl.drain(now=10.0)

    ctrl.emit = record_emit

    # 1. Camera error returns graceful text to LLM without crashing
    def fail_camera(_cam_idx: int) -> bytes:
        raise VisionError("camera unplugged")

    def fake_turn_cam_error(history, user_text, *, extra_tools=None, on_gesture=None, **kwargs):
        res = extra_tools["inspect_camera"](reason="check skin")
        assert isinstance(res, str) and "camera" in res.lower()
        if on_gesture:
            on_gesture("comfort")
        return "Maaf, kamera sedang tidak bisa diakses. Silakan periksa ke dokter jika khawatir."

    session = BaymaxSession(
        controller=ctrl,
        vision_enabled=True,
        turn_fn=fake_turn_cam_error,
        capture_fn=fail_camera,
    )
    out1 = session.run_user_turn("Lihat tangan saya")
    assert out1.gesture == "comfort"
    assert "kamera" in out1.reply.lower()

    # 2. Vision disabled also returns clear message without calling capture_fn
    called = []
    session_novis = BaymaxSession(
        controller=ctrl,
        vision_enabled=False,
        turn_fn=lambda h, t, *, extra_tools=None, **kw: (
            extra_tools["inspect_camera"](reason="check") and "Kamera nonaktif."
        ),
        capture_fn=lambda idx: called.append(idx) or b"",
    )
    out2 = session_novis.run_user_turn("Lihat ini")
    assert called == []
    assert "nonaktif" in out2.reply.lower()

    # 3. control_baymax("close_health_panel") closes immediately; minimize/shutdown execute after reply
    ctrl.emit(UIEvent_health_open := _make_health_event())
    assert ctrl.health_panel_open is True

    def fake_turn_controls(history, user_text, *, extra_tools=None, on_gesture=None, **kwargs):
        extra_tools["control_baymax"](action="close_health_panel")
        extra_tools["control_baymax"](action="minimize")
        if on_gesture:
            on_gesture("nod")
        return "Baik, saya sembunyi di background."

    spoken = []
    session_ctrl = BaymaxSession(controller=ctrl, turn_fn=fake_turn_controls)
    out3 = session_ctrl.run_user_turn("Tutup riwayat lalu sembunyi dulu", speak_fn=spoken.append)
    assert out3.pending_action == "minimize"
    assert any(ev.close_health_logs for ev in events)
    assert spoken == ["Baik, saya sembunyi di background."]
    assert any(ev.minimize_window for ev in events)
    speak_idx = max(i for i, ev in enumerate(events) if ev.state is BaymaxState.SPEAKING)
    min_idx = max(i for i, ev in enumerate(events) if ev.minimize_window)
    assert min_idx > speak_idx


def _make_health_event():
    from baymax.state import HealthLogEntry, UIEvent

    return UIEvent(
        BaymaxState.THINKING,
        health_logs=(HealthLogEntry("2026-12-29T10:00:00+00:00", "Pusing", 3),),
    )


def test_session_serializes_turns_and_ignores_blank_messages():
    ctrl = OverlayController(hide_delay_s=3.0, show_idle=True)
    calls = []
    entered = threading.Event()
    release = threading.Event()

    def slow_turn(history, user_text, **kwargs):
        calls.append(user_text)
        entered.set()
        release.wait(timeout=2.0)
        return "Selesai."

    session = BaymaxSession(controller=ctrl, turn_fn=slow_turn)
    blank = session.run_user_turn("   ")
    assert blank.reply == ""
    assert calls == []
    assert session.is_busy is False

    worker = threading.Thread(target=session.run_user_turn, args=("Halo",))
    worker.start()
    assert entered.wait(timeout=1.0)
    assert session.is_busy is True
    release.set()
    worker.join(timeout=2.0)
    assert session.is_busy is False
    assert calls == ["Halo"]


def test_session_atomic_reserve_blocks_concurrent_duplicate_turns():
    ctrl = OverlayController(hide_delay_s=3.0, show_idle=True)
    session = BaymaxSession(controller=ctrl, turn_fn=lambda h, t, **kw: "OK")

    assert session.reserve_turn() is True
    assert session.is_busy is True
    # Second concurrent reservation fails atomically without waiting.
    assert session.reserve_turn() is False

    outcome = session.run_user_turn("Halo", _reserved=True)
    assert outcome.reply == "OK"
    assert session.is_busy is False
    # After completion, new turn can reserve again.
    assert session.reserve_turn() is True
    session.release_reservation()
    assert session.is_busy is False


def test_session_show_chest_screen_allowlist_and_ollama_tool_schemas():
    from ollama._utils import convert_function_to_tool

    ctrl = OverlayController(hide_delay_s=3.0, show_idle=True)
    captured_tools = {}

    def fake_turn(history, user_text, *, extra_tools=None, **kwargs):
        captured_tools.update(extra_tools or {})
        for forbidden_mode in ("scan", "error", "wave"):
            res = json.loads(extra_tools["show_chest_screen"](mode=forbidden_mode))
            assert res["status"] == "ignored", forbidden_mode
        return "Done."

    session = BaymaxSession(controller=ctrl, turn_fn=fake_turn)
    session.run_user_turn("Tes schema")
    assert ctrl.to_snapshot()["chest_screen"] is None

    screen_schema = convert_function_to_tool(captured_tools["show_chest_screen"]).function.parameters
    assert screen_schema.required == ["mode"]
    for pname, pinfo in screen_schema.properties.items():
        assert "," not in str(pinfo.type), f"Invalid multi-type schema for {pname}: {pinfo.type}"

    cam_schema = convert_function_to_tool(captured_tools["inspect_camera"]).function.parameters
    assert not cam_schema.required


def test_session_inspect_camera_clears_scan_screen_on_unexpected_exception():
    ctrl = OverlayController(hide_delay_s=3.0, show_idle=True)
    events = []
    orig_emit = ctrl.emit

    def record_emit(ev):
        events.append(ev)
        orig_emit(ev)
        ctrl.drain(now=10.0)

    ctrl.emit = record_emit

    def crashing_camera(_idx: int) -> bytes:
        raise RuntimeError("USB driver fault")

    def fake_turn(history, user_text, *, extra_tools=None, **kwargs):
        try:
            extra_tools["inspect_camera"](reason="check rash")
        except RuntimeError:
            pass
        return "Maaf, kamera bermasalah."

    session = BaymaxSession(
        controller=ctrl,
        vision_enabled=True,
        turn_fn=fake_turn,
        capture_fn=crashing_camera,
    )
    session.run_user_turn("Lihat ini")
    look_idx = next(i for i, ev in enumerate(events) if ev.state is BaymaxState.LOOKING)
    assert any(
        ev.state is BaymaxState.THINKING and ev.clear_chest_screen
        for ev in events[look_idx + 1 :]
    )


def test_session_refreshes_open_health_panel_when_update_health_note_runs():
    ctrl = OverlayController(hide_delay_s=3.0, show_idle=True)
    orig_emit = ctrl.emit

    def auto_drain_emit(ev):
        orig_emit(ev)
        ctrl.drain(now=10.0)

    ctrl.emit = auto_drain_emit

    # Open the health panel with initial entry at pain_scale=3
    ctrl.emit(_make_health_event())
    assert ctrl.health_panel_open is True
    assert ctrl.health_logs[0].pain_scale == 3

    updated_payload = json.dumps(
        {
            "status": "updated",
            "entry": {
                "timestamp": "2026-12-29T10:00:00+00:00",
                "note": "Pusing",
                "pain_scale": 7,
            },
            "entries": [
                {
                    "timestamp": "2026-12-29T10:00:00+00:00",
                    "note": "Pusing",
                    "pain_scale": 7,
                }
            ],
        }
    )

    def fake_turn(history, user_text, *, on_tool_result=None, on_gesture=None, **kwargs):
        if on_tool_result:
            on_tool_result("update_health_note", {"pain_scale": 7}, updated_payload)
        if on_gesture:
            on_gesture("nod")
        return "Skala nyeri sudah diperbarui menjadi tujuh."

    session = BaymaxSession(controller=ctrl, turn_fn=fake_turn)
    outcome = session.run_user_turn("Saya bilang 7 bukan 3")

    assert outcome.chest_screen == {"mode": "pain_scale", "pain_scale": 7}
    assert ctrl.health_panel_open is True
    assert ctrl.health_logs[0].pain_scale == 7

    # When health panel is closed, update_health_note must NOT force-open the drawer.
    ctrl.dismiss_health_panel(now=12.0)
    assert ctrl.health_panel_open is False
    session.run_user_turn("Perbarui lagi jadi 7")
    assert ctrl.health_panel_open is False


def test_session_router_bypasses_llm_for_emergency_exit_lock_and_pain_trigger_and_emits_bridge():
    from baymax.bridge import StateBridge
    from baymax.rag import MedicalRAG

    ctrl = OverlayController(hide_delay_s=3.0, show_idle=True)
    bridge = StateBridge()
    bridge_events = []
    bridge.subscribe(bridge_events.append)

    llm_calls = []

    def fail_if_called(history, user_text, **kwargs):
        llm_calls.append(user_text)
        return "LLM reply"

    spoken = []
    session = BaymaxSession(
        controller=ctrl,
        bridge=bridge,
        rag=MedicalRAG(),
        turn_fn=fail_if_called,
    )

    # 1. Red-flag emergency bypasses LLM completely and emits alert chest screen
    out_em = session.run_user_turn("Saya nyeri dada hebat dan sesak napas.", speak_fn=spoken.append)
    assert llm_calls == []
    assert "112" in out_em.reply and "119" in out_em.reply
    assert any(
        ev["chest_screen"] == "MEDICAL_DATA" and ev.get("meta", {}).get("alert") is True
        for ev in bridge_events
    )

    # 2. Pain trigger ("Aduh") bypasses LLM, emits scanning -> pain_scale to bridge
    bridge_events.clear()
    out_pain = session.run_user_turn("Aduh!", speak_fn=spoken.append)
    assert llm_calls == []
    assert "skala satu sampai sepuluh" in out_pain.reply.lower()
    states = [ev["state"] for ev in bridge_events]
    assert "scanning" in states and "pain_scale" in states
    assert states.index("scanning") < states.index("pain_scale")

    # 3. Answering "10" right after pain scale triggers emergency bypass
    out_10 = session.run_user_turn("10", speak_fn=spoken.append)
    assert llm_calls == []
    assert "112" in out_10.reply

    # 4. Deactivation request without care satisfaction is locked (refused)
    out_lock = session.run_user_turn("Shut down now.", speak_fn=spoken.append)
    assert llm_calls == []
    assert out_lock.pending_action is None
    assert "satisfied with your care" in out_lock.reply.lower()

    # 5. Confirmed satisfaction triggers Deactivating + air_release + shutdown
    bridge_events.clear()
    out_bye = session.run_user_turn("I am satisfied with my care.", speak_fn=spoken.append)
    assert llm_calls == []
    assert out_bye.pending_action == "shutdown"
    assert any(ev["state"] == "deactivating" and ev["sfx"] == "air_release" for ev in bridge_events)


def test_session_exit_confirmed_plays_air_release_after_goodbye_tts_and_keeps_states_in_sync():
    from baymax.bridge import StateBridge

    ctrl = OverlayController(hide_delay_s=3.0, show_idle=True)
    ui_events = []
    orig_emit = ctrl.emit

    def record_ui(ev):
        ui_events.append(ev)
        orig_emit(ev)
        ctrl.drain(now=10.0)

    ctrl.emit = record_ui

    bridge = StateBridge()
    timeline = []
    bridge.subscribe(lambda ev: timeline.append(("bridge", ev["state"], ev["sfx"])))

    session = BaymaxSession(
        controller=ctrl,
        bridge=bridge,
        transition_dwell_s=0.01,
        turn_fn=lambda *a, **kw: "unused",
    )

    # Pain trigger must emit BaymaxState.PAIN_SCALE to controller too (no SPEAKING overwrite fight)
    session.run_user_turn("Aduh!", speak_fn=lambda txt: timeline.append(("tts", txt, None)))
    assert any(ev.state is BaymaxState.PAIN_SCALE for ev in ui_events)

    # Confirmed deactivation must speak goodbye FIRST, then trigger deactivating + air_release AFTER TTS
    timeline.clear()
    session.run_user_turn(
        "I am satisfied with my care.",
        speak_fn=lambda txt: timeline.append(("tts", txt, None)),
    )
    tts_idx = next(i for i, item in enumerate(timeline) if item[0] == "tts")
    deact_idx = next(
        i for i, item in enumerate(timeline) if item[0] == "bridge" and item[1] == "deactivating" and item[2] == "air_release"
    )
    assert deact_idx > tts_idx, f"air_release fired before goodbye TTS finished: {timeline}"


def test_session_injects_pain_scale_followup_instruction_only_on_next_turn():
    captured_prompts: list[str] = []

    def fake_turn(history, user_text, *, system_prompt="", **kwargs):
        captured_prompts.append(system_prompt)
        return "I have logged your knee pain at level 6."

    session = BaymaxSession(turn_fn=fake_turn)
    out1 = session.run_user_turn("Ow, my knee!")
    assert "one to ten" in out1.reply.lower()
    assert captured_prompts == []

    # Turn 2 immediately after pain trigger must carry explicit log_health_note follow-up hint
    session.run_user_turn("It is about 6.")
    assert len(captured_prompts) == 1
    assert "log_health_note" in captured_prompts[0]
    assert "pain_scale" in captured_prompts[0]
    assert "PAIN SCALE FOLLOW-UP" in captured_prompts[0]

    # Turn 3 must NOT leak the ephemeral pain follow-up instruction
    session.run_user_turn("Thank you.")
    assert len(captured_prompts) == 2
    assert "PAIN SCALE FOLLOW-UP" not in captured_prompts[1]


def test_session_accepts_short_satisfaction_immediately_after_exit_lock():
    llm_calls: list[str] = []

    def fail_if_called(history, user_text, **kwargs):
        llm_calls.append(user_text)
        return "LLM reply"

    session = BaymaxSession(turn_fn=fail_if_called)
    out1 = session.run_user_turn("Stop your system.")
    assert out1.pending_action is None
    assert "satisfied with your care" in out1.reply.lower()

    out2 = session.run_user_turn("Saya sangat puas.")
    assert out2.pending_action == "shutdown"
    assert llm_calls == []



def test_session_injects_active_response_language_lock_per_turn():
    captured_prompts: list[str] = []

    def fake_turn(history, user_text, *, system_prompt="", **kwargs):
        captured_prompts.append(system_prompt)
        return "OK"

    session = BaymaxSession(turn_fn=fake_turn)
    session.run_user_turn("Hitung BMI saya dengan berat 70 kg dan tinggi 175 cm.")
    assert "ACTIVE RESPONSE LANGUAGE: Bahasa Indonesia" in captured_prompts[0]

    session.run_user_turn("Show my recent health logs please.")
    assert "ACTIVE RESPONSE LANGUAGE: English" in captured_prompts[1]
    assert "Bahasa Indonesia" not in captured_prompts[1].split("ACTIVE RESPONSE LANGUAGE:")[-1]
