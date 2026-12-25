import pytest
from baymax.state import BaymaxState, HealthLogEntry, OverlayController, UIEvent
from baymax.ui import (
    BADGE_HEIGHT,
    BADGE_WIDTH,
    BaymaxOverlayApp,
    CARD_GAP,
    CARD_HEIGHT,
    CARD_WIDTH,
    compute_overlay_geometry,
    format_log_timestamp,
    paginate_entries,
    pain_severity_tier,
)


def test_compute_overlay_geometry_anchors_bottom_corner_and_clamps_small_screens():
    w, h, x, y = compute_overlay_geometry(1920, 1080, panel_open=False, edge="right")
    assert (w, h) == (BADGE_WIDTH, BADGE_HEIGHT)
    assert x == 1920 - BADGE_WIDTH - 16
    assert y == 1080 - BADGE_HEIGHT - 72

    exp_w, exp_h, exp_x, exp_y = compute_overlay_geometry(
        1920, 1080, panel_open=True, edge="right"
    )
    assert (exp_w, exp_h) == (CARD_WIDTH + CARD_GAP + BADGE_WIDTH, CARD_HEIGHT)
    # Right edge and bottom edge stay anchored to the exact same corner.
    assert exp_x + exp_w == x + w
    assert exp_y + exp_h == y + h

    lw, lh, lx, ly = compute_overlay_geometry(1920, 1080, panel_open=False, edge="left")
    lexp_w, lexp_h, lexp_x, lexp_y = compute_overlay_geometry(
        1920, 1080, panel_open=True, edge="left"
    )
    assert lx == 16
    assert lexp_x == lx
    assert lexp_y + lexp_h == ly + lh

    # Small screen clamping never yields negative coordinates.
    _, _, sx, sy = compute_overlay_geometry(400, 300, panel_open=True, edge="right")
    assert sx >= 0
    assert sy >= 0

    with pytest.raises(ValueError):
        compute_overlay_geometry(1920, 1080, panel_open=False, edge="top")


def test_pain_severity_tier_and_timestamp_formatting():
    assert pain_severity_tier(0) == "low"
    assert pain_severity_tier(3) == "low"
    assert pain_severity_tier(4) == "medium"
    assert pain_severity_tier(6) == "medium"
    assert pain_severity_tier(7) == "high"
    assert pain_severity_tier(10) == "high"

    formatted = format_log_timestamp("2026-12-25T07:30:00+00:00")
    assert len(formatted) >= 10
    assert ":" in formatted
    assert format_log_timestamp("not-a-timestamp") == "not-a-timestamp"
    assert format_log_timestamp("") == "Unknown time"


def test_paginate_entries_clamps_pages_and_slices_exact_chunks():
    entries = tuple(
        HealthLogEntry(f"2026-12-25T10:0{i}:00+00:00", f"Note {i}", i % 10) for i in range(9)
    )
    items0, page0, total0 = paginate_entries(entries, page=-5, page_size=4)
    assert (page0, total0) == (0, 3)
    assert [e.note for e in items0] == ["Note 0", "Note 1", "Note 2", "Note 3"]

    items2, page2, total2 = paginate_entries(entries, page=99, page_size=4)
    assert (page2, total2) == (2, 3)
    assert [e.note for e in items2] == ["Note 8"]

    empty_items, empty_page, empty_total = paginate_entries((), page=0, page_size=4)
    assert (empty_items, empty_page, empty_total) == ((), 0, 1)


def test_overlay_app_renders_all_health_card_states_and_keeps_pagination_footer_visible():
    tk = pytest.importorskip("tkinter")
    try:
        probe = tk.Tk()
        probe.withdraw()
        probe.destroy()
    except tk.TclError:
        pytest.skip("Tk display not available in headless environment")

    ctrl = OverlayController(hide_delay_s=2.0, show_idle=True)
    app = BaymaxOverlayApp(ctrl, edge="right", poll_ms=25)
    app._tk = tk
    root = tk.Tk()
    app._root = root
    root.withdraw()
    canvas = tk.Canvas(root, width=CARD_WIDTH + CARD_GAP + BADGE_WIDTH, height=CARD_HEIGHT)
    canvas.pack()
    app._canvas = canvas
    app._card_frame = tk.Frame(canvas)

    try:
        # 1. Loading state
        ctrl.emit(UIEvent(BaymaxState.THINKING, health_logs_loading=True))
        ctrl.drain(now=1.0)
        app._render_health_card()

        # 2. Empty state (previously crashed with TclError on tuple pady)
        ctrl.emit(UIEvent(BaymaxState.SPEAKING, health_logs=()))
        ctrl.drain(now=2.0)
        app._render_health_card()

        # 3. Error state (previously crashed with TclError on tuple pady)
        ctrl.emit(UIEvent(BaymaxState.ERROR, health_logs_error="Malformed log file"))
        ctrl.drain(now=3.0)
        app._render_health_card()

        # 4. Populated multi-page state with wrapped notes: footer must fit inside CARD_HEIGHT - 8
        wrapped_entries = tuple(
            HealthLogEntry(
                f"2026-12-25T10:0{i}:00+00:00",
                f"Persistent throbbing headache behind left eye after staring at screen entry {i}",
                (i * 2) % 11,
            )
            for i in range(6)
        )
        ctrl.emit(UIEvent(BaymaxState.SPEAKING, health_logs=wrapped_entries))
        ctrl.drain(now=4.0)
        app._current_page = 0
        app._render_health_card()
        app._card_frame.configure(width=CARD_WIDTH - 8, height=CARD_HEIGHT - 8)
        app._card_frame.pack_propagate(False)
        app._card_frame.place(x=0, y=0, width=CARD_WIDTH - 8, height=CARD_HEIGHT - 8)
        root.update_idletasks()

        # Verify footer pagination widget sits fully within CARD_HEIGHT - 8 and paging works.
        buttons = []
        stack = list(app._card_frame.winfo_children())
        while stack:
            widget = stack.pop()
            if isinstance(widget, tk.Button):
                buttons.append(widget)
            stack.extend(widget.winfo_children())

        next_btn = next(b for b in buttons if b.cget("text") == "Next >")
        footer = next_btn.master
        assert footer.winfo_height() > 0
        assert footer.winfo_y() + footer.winfo_height() <= CARD_HEIGHT - 8

        next_btn.invoke()
        assert app._current_page == 1
    finally:
        root.destroy()
