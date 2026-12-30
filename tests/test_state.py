import json
from baymax.state import (
    BaymaxState,
    HealthLogEntry,
    OverlayController,
    UIEvent,
    extract_chest_screen_from_tool_result,
    parse_health_logs_tool_result,
)


def test_parse_health_logs_orders_newest_first_and_handles_empty_and_errors():
    payload = json.dumps(
        {
            "count": 2,
            "entries": [
                {"timestamp": "2026-12-24T10:00:00+00:00", "note": "Older", "pain_scale": 2},
                {"timestamp": "2026-12-25T14:00:00+00:00", "note": "Newer", "pain_scale": 15},
            ],
        }
    )
    entries, error = parse_health_logs_tool_result(payload)
    assert error is None
    assert entries == (
        HealthLogEntry("2026-12-25T14:00:00+00:00", "Newer", 10),
        HealthLogEntry("2026-12-24T10:00:00+00:00", "Older", 2),
    )

    empty_entries, empty_err = parse_health_logs_tool_result(
        json.dumps({"entries": [], "message": "Belum ada catatan kesehatan."})
    )
    assert empty_entries == ()
    assert empty_err is None

    bad_entries, bad_err = parse_health_logs_tool_result(
        "Error saat menjalankan 'get_recent_health_logs': boom"
    )
    assert bad_entries == ()
    assert bad_err is not None and "boom" in bad_err

    malformed_entries, malformed_err = parse_health_logs_tool_result("{not-json")
    assert malformed_entries == ()
    assert malformed_err is not None


def test_controller_option_a_starts_hidden_shows_on_summon_and_auto_hides():
    ctrl = OverlayController(hide_delay_s=3.0, show_idle=False)
    assert ctrl.visible is False
    assert ctrl.current_state is BaymaxState.IDLE

    ctrl.emit(UIEvent(BaymaxState.LISTENING, subtitle="Listening"))
    assert ctrl.drain(now=10.0) is True
    assert ctrl.visible is True
    assert ctrl.current_state is BaymaxState.LISTENING
    assert ctrl.hide_deadline is None

    ctrl.emit(UIEvent(BaymaxState.IDLE))
    ctrl.drain(now=15.0)
    assert ctrl.visible is True
    assert ctrl.hide_deadline == 18.0
    assert ctrl.tick(now=17.9) is False
    assert ctrl.visible is True
    assert ctrl.tick(now=18.0) is True
    assert ctrl.visible is False
    assert ctrl.hide_deadline is None


def test_controller_error_holds_for_hide_delay_then_reverts_to_idle_and_hides():
    ctrl = OverlayController(hide_delay_s=3.0, show_idle=False)
    ctrl.emit(UIEvent(BaymaxState.ERROR, subtitle="Camera unavailable"))
    ctrl.drain(now=20.0)
    assert ctrl.visible is True
    assert ctrl.current_state is BaymaxState.ERROR
    assert ctrl.hide_deadline == 23.0

    assert ctrl.tick(now=22.5) is False
    assert ctrl.current_state is BaymaxState.ERROR
    assert ctrl.tick(now=23.0) is True
    assert ctrl.current_state is BaymaxState.IDLE
    assert ctrl.visible is False


def test_controller_keeps_visible_while_health_panel_open_and_hides_on_dismiss():
    ctrl = OverlayController(hide_delay_s=3.0, show_idle=False)
    entry = HealthLogEntry("2026-12-25T14:00:00+00:00", "Mild headache", 3)

    ctrl.emit(UIEvent(BaymaxState.THINKING, health_logs_loading=True))
    ctrl.drain(now=1.0)
    assert ctrl.visible is True
    assert ctrl.health_panel_open is True
    assert ctrl.health_logs_loading is True

    ctrl.emit(UIEvent(BaymaxState.THINKING, health_logs=(entry,)))
    ctrl.drain(now=1.2)
    assert ctrl.health_panel_open is True
    assert ctrl.health_logs_loading is False
    assert ctrl.health_logs == (entry,)

    ctrl.emit(UIEvent(BaymaxState.IDLE))
    ctrl.drain(now=5.0)
    assert ctrl.visible is True
    assert ctrl.hide_deadline is None
    assert ctrl.tick(now=100.0) is False
    assert ctrl.visible is True

    ctrl.dismiss_health_panel(now=101.0)
    assert ctrl.health_panel_open is False
    assert ctrl.visible is False


def test_controller_error_reverts_to_idle_even_while_health_panel_is_open():
    ctrl = OverlayController(hide_delay_s=3.0, show_idle=False)
    entry = HealthLogEntry("2026-12-25T14:00:00+00:00", "Mild headache", 2)

    ctrl.emit(UIEvent(BaymaxState.THINKING, health_logs=(entry,)))
    ctrl.drain(now=10.0)
    assert ctrl.health_panel_open is True

    ctrl.emit(UIEvent(BaymaxState.ERROR, subtitle="Ollama offline"))
    ctrl.drain(now=12.0)
    assert ctrl.current_state is BaymaxState.ERROR
    assert ctrl.hide_deadline == 15.0

    assert ctrl.tick(now=14.9) is False
    assert ctrl.current_state is BaymaxState.ERROR
    assert ctrl.tick(now=15.0) is True
    assert ctrl.current_state is BaymaxState.IDLE
    # Panel remains visible until dismissed.
    assert ctrl.visible is True
    assert ctrl.health_panel_open is True


def test_controller_show_idle_mode_and_shutdown_signal():
    ctrl = OverlayController(hide_delay_s=2.0, show_idle=True)
    assert ctrl.visible is True

    ctrl.emit(UIEvent(BaymaxState.IDLE, shutdown=True))
    ctrl.drain(now=1.0)
    assert ctrl.shutdown_requested is True

    ctrl2 = OverlayController(hide_delay_s=2.0, show_idle=False)
    ctrl2.request_shutdown()
    assert ctrl2.shutdown_requested is True


def test_controller_manual_minimize_suppresses_in_flight_turn_until_next_summon_or_restore():
    ctrl = OverlayController(hide_delay_s=3.0, show_idle=True)
    ctrl.emit(UIEvent(BaymaxState.LISTENING, subtitle="Listening", summon=True))
    ctrl.drain(now=1.0)
    assert ctrl.visible is True

    ctrl.request_minimize(now=2.0)
    assert ctrl.visible is False
    assert ctrl.suppressed is True

    for state in (
        BaymaxState.THINKING,
        BaymaxState.LOOKING,
        BaymaxState.SPEAKING,
        BaymaxState.ERROR,
        BaymaxState.IDLE,
    ):
        ctrl.emit(UIEvent(state, subtitle=state.value))
        ctrl.drain(now=3.0)
        assert ctrl.visible is False
        assert ctrl.suppressed is True

    # Waking via next summon clears suppression and restores visibility.
    ctrl.emit(UIEvent(BaymaxState.LISTENING, subtitle="Listening", summon=True))
    ctrl.drain(now=10.0)
    assert ctrl.visible is True
    assert ctrl.suppressed is False


def test_controller_voice_minimize_taskbar_restore_deferred_dismiss_and_snapshot():
    ctrl = OverlayController(hide_delay_s=3.0, show_idle=False)
    entry = HealthLogEntry("2026-12-29T10:00:00+00:00", "Mild fatigue", 2)

    ctrl.request_restore(now=1.0)
    assert ctrl.visible is True
    assert ctrl.manual_open is True
    assert ctrl.hide_deadline is None

    # Active voice turn clears manual_open so post-turn auto-minimize resumes.
    ctrl.emit(UIEvent(BaymaxState.LISTENING, summon=True))
    ctrl.drain(now=2.0)
    assert ctrl.manual_open is False

    # Deferred health panel dismiss during IDLE schedules hide_deadline instead of instant hide.
    ctrl.emit(UIEvent(BaymaxState.THINKING, health_logs=(entry,)))
    ctrl.drain(now=3.0)
    ctrl.emit(UIEvent(BaymaxState.IDLE))
    ctrl.drain(now=4.0)
    ctrl.dismiss_health_panel(now=5.0, defer_hide=True)
    assert ctrl.health_panel_open is False
    assert ctrl.visible is True
    assert ctrl.hide_deadline == 8.0
    assert ctrl.tick(now=8.0) is True
    assert ctrl.visible is False

    # Voice minimize hides immediately and suppresses until next summon.
    ctrl.emit(UIEvent(BaymaxState.LISTENING, summon=True))
    ctrl.drain(now=10.0)
    ctrl.emit(UIEvent(BaymaxState.IDLE, minimize_window=True))
    ctrl.drain(now=11.0)
    assert ctrl.visible is False
    assert ctrl.suppressed is True

    # Calling LISTENING from IDLE even without explicit summon flag wakes from suppression.
    ctrl.emit(UIEvent(BaymaxState.LISTENING, subtitle="Listening"))
    ctrl.drain(now=12.0)
    assert ctrl.visible is True
    assert ctrl.suppressed is False

    snap = ctrl.to_snapshot()
    assert snap["state"] == "listening"
    assert snap["visible"] is True
    assert snap["health_panel_open"] is False
    assert snap["health_logs"] == [
        {"timestamp": "2026-12-29T10:00:00+00:00", "note": "Mild fatigue", "pain_scale": 2}
    ]
    assert snap["shutdown_requested"] is False


def test_controller_suppressed_health_tool_does_not_leak_panel_into_next_turn_and_clears_manual_open():
    ctrl = OverlayController(hide_delay_s=3.0, show_idle=False)
    entry = HealthLogEntry("2026-12-29T10:00:00+00:00", "Mild fatigue", 2)

    # User minimizes mid-turn while get_recent_health_logs is still running.
    ctrl.emit(UIEvent(BaymaxState.LISTENING, summon=True))
    ctrl.drain(now=1.0)
    ctrl.request_minimize(now=2.0)

    ctrl.emit(UIEvent(BaymaxState.THINKING, health_logs_loading=True))
    ctrl.drain(now=2.5)
    ctrl.emit(UIEvent(BaymaxState.THINKING, health_logs=(entry,)))
    ctrl.drain(now=3.0)
    assert ctrl.visible is False
    assert ctrl.health_panel_open is False

    # Next unrelated turn wakes without stale drawer popping open.
    ctrl.emit(UIEvent(BaymaxState.LISTENING, subtitle="Listening", summon=True))
    ctrl.drain(now=10.0)
    assert ctrl.visible is True
    assert ctrl.health_panel_open is False

    # Active voice turn while health_panel_open is True must still clear manual_open.
    ctrl.request_restore(now=15.0)
    assert ctrl.manual_open is True
    ctrl.emit(UIEvent(BaymaxState.THINKING, health_logs=(entry,)))
    ctrl.drain(now=16.0)
    assert ctrl.health_panel_open is True
    assert ctrl.manual_open is False
    ctrl.emit(UIEvent(BaymaxState.IDLE))
    ctrl.drain(now=17.0)
    ctrl.dismiss_health_panel(now=18.0, defer_hide=True)
    assert ctrl.hide_deadline == 21.0


def test_extract_chest_screen_from_tool_result_and_controller_lifecycle():
    pain_payload = json.dumps(
        {
            "status": "saved",
            "entry": {
                "timestamp": "2026-12-29T10:00:00+00:00",
                "note": "Headache",
                "pain_scale": 6,
            },
        }
    )
    assert extract_chest_screen_from_tool_result("log_health_note", pain_payload) == {
        "mode": "pain_scale",
        "pain_scale": 6,
    }

    bmi_payload = json.dumps({"bmi": 21.97, "unit": "kg/m^2"})
    assert extract_chest_screen_from_tool_result("calculate_bmi", bmi_payload) == {
        "mode": "bmi",
        "bmi": 21.97,
        "unit": "kg/m^2",
    }

    assert extract_chest_screen_from_tool_result("calculate_bmi", "Error: berat dan tinggi harus > 0") is None
    assert extract_chest_screen_from_tool_result("get_recent_health_logs", "{}") is None
    assert extract_chest_screen_from_tool_result("log_health_note", "{bad-json") is None

    ctrl = OverlayController(hide_delay_s=3.0, show_idle=False)
    ctrl.emit(UIEvent(BaymaxState.LISTENING, summon=True))
    ctrl.drain(now=1.0)
    assert ctrl.to_snapshot()["chest_screen"] is None

    ctrl.emit(UIEvent(BaymaxState.THINKING, chest_screen={"mode": "pain_scale", "pain_scale": 4}))
    ctrl.drain(now=2.0)
    assert ctrl.to_snapshot()["chest_screen"] == {"mode": "pain_scale", "pain_scale": 4}

    # Stays active while Baymax speaks the result.
    ctrl.emit(UIEvent(BaymaxState.SPEAKING, subtitle="Logged your headache."))
    ctrl.drain(now=3.0)
    assert ctrl.to_snapshot()["chest_screen"] == {"mode": "pain_scale", "pain_scale": 4}

    # Returning to IDLE clears the transient chest screen.
    ctrl.emit(UIEvent(BaymaxState.IDLE))
    ctrl.drain(now=4.0)
    assert ctrl.to_snapshot()["chest_screen"] is None

    # Explicit minimize also clears chest screen.
    ctrl.emit(UIEvent(BaymaxState.SPEAKING, chest_screen={"mode": "bmi", "bmi": 22.0, "unit": "kg/m^2"}))
    ctrl.drain(now=5.0)
    ctrl.request_minimize(now=6.0)
    assert ctrl.to_snapshot()["chest_screen"] is None


def test_chest_screen_rejects_non_finite_and_bool_and_clears_on_suppressed_or_error_tick():
    assert extract_chest_screen_from_tool_result("calculate_bmi", '{"bmi": NaN}') is None
    assert extract_chest_screen_from_tool_result("calculate_bmi", '{"bmi": Infinity}') is None
    assert extract_chest_screen_from_tool_result("calculate_bmi", '{"bmi": "NaN"}') is None
    assert extract_chest_screen_from_tool_result("calculate_bmi", '{"bmi": true}') is None
    assert extract_chest_screen_from_tool_result(
        "log_health_note", '{"status": "saved", "entry": {"pain_scale": true}}'
    ) is None
    assert extract_chest_screen_from_tool_result(
        "log_health_note", '{"status": "saved", "entry": {"note": "missing pain"}}'
    ) is None
    assert extract_chest_screen_from_tool_result(
        "update_health_note",
        '{"status": "updated", "entry": {"note": "Sakit kepala ringan", "pain_scale": 7}}',
    ) == {"mode": "pain_scale", "pain_scale": 7}

    # Suppressed mid-turn tool result must NOT populate chest_screen.
    ctrl = OverlayController(hide_delay_s=3.0, show_idle=True)
    ctrl.emit(UIEvent(BaymaxState.LISTENING, summon=True))
    ctrl.drain(now=1.0)
    ctrl.request_minimize(now=2.0)
    ctrl.emit(UIEvent(BaymaxState.THINKING, chest_screen={"mode": "bmi", "bmi": 22.0, "unit": "kg/m^2"}))
    ctrl.drain(now=3.0)
    assert ctrl.to_snapshot()["chest_screen"] is None

    # ERROR without explicit chest_screen clears prior tool screen; tick() ERROR -> IDLE keeps it cleared.
    ctrl.emit(UIEvent(BaymaxState.LISTENING, summon=True))
    ctrl.drain(now=4.0)
    ctrl.emit(UIEvent(BaymaxState.THINKING, chest_screen={"mode": "pain_scale", "pain_scale": 5}))
    ctrl.drain(now=5.0)
    assert ctrl.to_snapshot()["chest_screen"] is not None
    ctrl.emit(UIEvent(BaymaxState.ERROR, subtitle="Ollama offline"))
    ctrl.drain(now=6.0)
    assert ctrl.to_snapshot()["chest_screen"] is None

    # Even if an ERROR event carried a screen, tick() reverting ERROR -> IDLE clears it.
    ctrl.emit(UIEvent(BaymaxState.ERROR, subtitle="Error", chest_screen={"mode": "error"}))
    ctrl.drain(now=7.0)
    assert ctrl.tick(now=10.0) is True
    assert ctrl.current_state is BaymaxState.IDLE
    assert ctrl.to_snapshot()["chest_screen"] is None


def test_gesture_and_summary_chest_screen_sanitization_and_lifecycle():
    from baymax.state import sanitize_chest_screen

    assert sanitize_chest_screen(
        {
            "mode": "summary",
            "title": "Penyebab Pusing Kurang Tidur",
            "points": ["Kelelahan saraf", "Dehidrasi ringan", "Periksa ke dokter bila berlanjut"],
        }
    ) == {
        "mode": "summary",
        "title": "Penyebab Pusing Kurang Tidur",
        "points": ["Kelelahan saraf", "Dehidrasi ringan", "Periksa ke dokter bila berlanjut"],
    }
    assert sanitize_chest_screen({"mode": "summary", "title": "", "points": []}) is None
    assert sanitize_chest_screen({"mode": "bogus_mode"}) is None
    assert sanitize_chest_screen({"mode": "pain_scale", "pain_scale": True}) is None
    assert sanitize_chest_screen({"mode": "pain_scale", "pain_scale": float("nan")}) is None
    assert sanitize_chest_screen({"mode": "pain_scale", "pain_scale": None}) == {
        "mode": "pain_scale",
        "pain_scale": None,
    }
    long_summary = sanitize_chest_screen(
        {
            "mode": "summary",
            "title": "A" * 80,
            "points": ["B" * 90, "C", "D", "E-dropped"],
        }
    )
    assert long_summary is not None
    assert len(long_summary["title"]) <= 48
    assert len(long_summary["points"]) == 3
    assert len(long_summary["points"][0]) <= 64

    ctrl = OverlayController(hide_delay_s=3.0, show_idle=True)
    assert ctrl.to_snapshot()["gesture"] is None

    ctrl.emit(UIEvent(BaymaxState.SPEAKING, subtitle="Halo!", gesture="wave"))
    ctrl.drain(now=1.0)
    assert ctrl.to_snapshot()["gesture"] == "wave"

    # Invalid gesture is ignored cleanly.
    ctrl.emit(UIEvent(BaymaxState.SPEAKING, subtitle="Halo!", gesture="moonwalk"))
    ctrl.drain(now=2.0)
    assert ctrl.to_snapshot()["gesture"] is None

    # Returning to IDLE, LISTENING, ERROR, or minimize clears gesture.
    ctrl.emit(UIEvent(BaymaxState.SPEAKING, subtitle="Explaining", gesture="explain"))
    ctrl.drain(now=3.0)
    assert ctrl.to_snapshot()["gesture"] == "explain"
    ctrl.emit(UIEvent(BaymaxState.IDLE))
    ctrl.drain(now=4.0)
    assert ctrl.to_snapshot()["gesture"] is None

    # Suppressed controller must not leak gesture into next turn.
    ctrl.request_minimize(now=5.0)
    ctrl.emit(UIEvent(BaymaxState.SPEAKING, subtitle="Hidden", gesture="comfort"))
    ctrl.drain(now=6.0)
    assert ctrl.to_snapshot()["gesture"] is None


def test_state_supports_all_10_canon_states_and_5_canon_chest_modes():
    from baymax.state import sanitize_chest_screen

    for member in (
        BaymaxState.IDLE,
        BaymaxState.WAKE,
        BaymaxState.LISTENING,
        BaymaxState.SCANNING,
        BaymaxState.PAIN_SCALE,
        BaymaxState.SPEAKING,
        BaymaxState.EMPATHY,
        BaymaxState.CONFUSED,
        BaymaxState.LOW_BATTERY,
        BaymaxState.DEACTIVATING,
    ):
        assert isinstance(member.value, str)

    assert sanitize_chest_screen({"mode": "BODY_SCAN"}) == {"mode": "BODY_SCAN"}
    assert sanitize_chest_screen({"mode": "PAIN_SCALE", "pain_scale": 6}) == {
        "mode": "PAIN_SCALE",
        "pain_scale": 6,
    }
    assert sanitize_chest_screen(
        {
            "mode": "MEDICAL_DATA",
            "alert": True,
            "title": "DARURAT MEDIS",
            "points": ["Hubungi 112 atau 119"],
        }
    ) == {
        "mode": "MEDICAL_DATA",
        "alert": True,
        "title": "DARURAT MEDIS",
        "points": ["Hubungi 112 atau 119"],
    }
    assert sanitize_chest_screen(
        {"mode": "MEDIA_GUIDE", "title": "Latihan Napas", "guide_id": "breathing"}
    ) == {
        "mode": "MEDIA_GUIDE",
        "title": "Latihan Napas",
        "guide_id": "breathing",
    }




