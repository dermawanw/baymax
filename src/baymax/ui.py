from collections.abc import Callable, Sequence
from datetime import datetime
import math
import sys
import threading
import time
from baymax.state import BaymaxState, HealthLogEntry, OverlayController, UIEvent

BADGE_WIDTH = 132
BADGE_HEIGHT = 112
CARD_WIDTH = 312
CARD_HEIGHT = 340
CARD_GAP = 12
PAGE_SIZE = 4
TRANSPARENT_KEY = "#010203"

# Warm minimalist clinical-vinyl Baymax palette (all text pairs WCAG AA >= 4.5:1)
SURFACE_BG = "#F8F9FA"
CARD_ITEM_BG = "#FFFFFF"
INK_PRIMARY = "#1A1D21"
INK_SECONDARY = "#4A5568"
BORDER_COLOR = "#D8DEE6"
HOVER_BG = "#E9EEF3"
TEAL_ACCENT = "#0F766E"
TEAL_SOFT = "#E6F4F1"
AMBER_ACCENT = "#B45309"
AMBER_TEXT = "#92400E"
AMBER_SOFT = "#FEF3C7"
CORAL_ACCENT = "#D9383A"
CORAL_TEXT = "#B91C1C"
CORAL_SOFT = "#FEE2E2"

_STATE_LABELS = {
    BaymaxState.IDLE: ("Standby", INK_SECONDARY),
    BaymaxState.LISTENING: ("Listening", TEAL_ACCENT),
    BaymaxState.LOOKING: ("Looking", AMBER_ACCENT),
    BaymaxState.THINKING: ("Thinking", INK_PRIMARY),
    BaymaxState.SPEAKING: ("Speaking", TEAL_ACCENT),
    BaymaxState.ERROR: ("Check device", CORAL_TEXT),
}


def compute_overlay_geometry(
    screen_w: int,
    screen_h: int,
    *,
    panel_open: bool,
    edge: str = "right",
    margin: int = 16,
    bottom_margin: int = 72,
) -> tuple[int, int, int, int]:
    """Return (width, height, x, y) keeping the Baymax badge anchored to the chosen corner."""
    if edge not in {"right", "left"}:
        raise ValueError(f"Unsupported edge '{edge}'. Expected 'right' or 'left'.")

    width = CARD_WIDTH + CARD_GAP + BADGE_WIDTH if panel_open else BADGE_WIDTH
    height = CARD_HEIGHT if panel_open else BADGE_HEIGHT

    if edge == "right":
        x = max(0, screen_w - width - margin)
    else:
        x = max(0, margin)
    y = max(0, screen_h - height - bottom_margin)
    return width, height, x, y


def format_log_timestamp(iso_ts: str) -> str:
    """Format an ISO timestamp into a concise local display string."""
    cleaned = iso_ts.strip()
    if not cleaned:
        return "Unknown time"
    try:
        dt = datetime.fromisoformat(cleaned)
    except ValueError:
        return cleaned
    if dt.tzinfo is not None:
        dt = dt.astimezone()
    return dt.strftime("%b %d, %H:%M")


def pain_severity_tier(pain_scale: int) -> str:
    """Classify pain scale (0-10) into 'low', 'medium', or 'high'."""
    clamped = max(0, min(10, int(pain_scale)))
    if clamped <= 3:
        return "low"
    if clamped <= 6:
        return "medium"
    return "high"


def paginate_entries(
    entries: Sequence[HealthLogEntry],
    page: int,
    page_size: int = PAGE_SIZE,
) -> tuple[tuple[HealthLogEntry, ...], int, int]:
    """Clamp page index and return (page_items, clamped_page_index, total_pages)."""
    size = max(1, int(page_size))
    total_pages = max(1, (len(entries) + size - 1) // size)
    clamped_page = max(0, min(total_pages - 1, int(page)))
    start = clamped_page * size
    end = start + size
    return tuple(entries[start:end]), clamped_page, total_pages


def _pain_colors(pain_scale: int) -> tuple[str, str]:
    tier = pain_severity_tier(pain_scale)
    if tier == "low":
        return TEAL_ACCENT, TEAL_SOFT
    if tier == "medium":
        return AMBER_TEXT, AMBER_SOFT
    return CORAL_TEXT, CORAL_SOFT


def _truncate_note(text: str, max_chars: int = 84) -> str:
    compact = " ".join(text.split())
    if len(compact) <= max_chars:
        return compact
    return compact[: max_chars - 3].rstrip() + "..."


_WIN32_USER32 = None


def _get_win32_user32():
    global _WIN32_USER32
    if sys.platform != "win32":
        return None
    if _WIN32_USER32 is not None:
        return _WIN32_USER32
    try:
        import ctypes
        from ctypes import wintypes

        user32 = ctypes.WinDLL("user32", use_last_error=True)
        user32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
        user32.GetAncestor.restype = wintypes.HWND
        user32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
        user32.GetWindowLongW.restype = wintypes.LONG
        user32.SetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.LONG]
        user32.SetWindowLongW.restype = wintypes.LONG
        user32.SetWindowPos.argtypes = [
            wintypes.HWND,
            wintypes.HWND,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            wintypes.UINT,
        ]
        user32.SetWindowPos.restype = wintypes.BOOL
        _WIN32_USER32 = user32
        return user32
    except Exception as exc:
        print(f"[UI Warning] Unable to initialize Win32 user32 bindings: {exc}")
        return None


def _resolve_win32_hwnd(root) -> int | None:
    user32 = _get_win32_user32()
    if user32 is None:
        return None
    try:
        from ctypes import wintypes

        wid = root.winfo_id()
        hwnd = user32.GetAncestor(wintypes.HWND(wid), 2)  # GA_ROOT = 2
        return int(hwnd or wid)
    except Exception as exc:
        print(f"[UI Warning] Unable to resolve Win32 HWND: {exc}")
        return None


def _apply_win32_no_activate(root) -> None:
    user32 = _get_win32_user32()
    hwnd = _resolve_win32_hwnd(root)
    if user32 is None or not hwnd:
        return
    try:
        from ctypes import wintypes

        GWL_EXSTYLE = -20
        WS_EX_NOACTIVATE = 0x08000000
        WS_EX_TOOLWINDOW = 0x00000080
        SWP_NOMOVE = 0x0002
        SWP_NOSIZE = 0x0001
        SWP_NOZORDER = 0x0004
        SWP_NOACTIVATE = 0x0010
        SWP_FRAMECHANGED = 0x0020

        hwnd_arg = wintypes.HWND(hwnd)
        style = user32.GetWindowLongW(hwnd_arg, GWL_EXSTYLE)
        new_style = style | WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW
        user32.SetWindowLongW(hwnd_arg, GWL_EXSTYLE, new_style)
        user32.SetWindowPos(
            hwnd_arg,
            wintypes.HWND(0),
            0,
            0,
            0,
            0,
            SWP_NOMOVE | SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE | SWP_FRAMECHANGED,
        )
    except Exception as exc:
        print(f"[UI Warning] Unable to apply WS_EX_NOACTIVATE: {exc}")


def _show_win32_no_activate(root, x: int, y: int, w: int, h: int) -> None:
    user32 = _get_win32_user32()
    hwnd = _resolve_win32_hwnd(root)
    if user32 is None or not hwnd:
        return
    try:
        from ctypes import wintypes

        HWND_TOPMOST = wintypes.HWND(-1)
        SWP_NOACTIVATE = 0x0010
        SWP_SHOWWINDOW = 0x0040
        user32.SetWindowPos(
            wintypes.HWND(hwnd),
            HWND_TOPMOST,
            x,
            y,
            w,
            h,
            SWP_NOACTIVATE | SWP_SHOWWINDOW,
        )
    except Exception as exc:
        print(f"[UI Warning] Unable to position topmost overlay: {exc}")


def _draw_rounded_rect(
    canvas,
    x1: int,
    y1: int,
    x2: int,
    y2: int,
    radius: int,
    *,
    fill: str,
    outline: str,
    width: int = 1,
    tags: str = "",
) -> None:
    r = max(2, min(radius, (x2 - x1) // 2, (y2 - y1) // 2))
    # Fill using crisp ovals and rectangles (no polygon smoothing artifacts).
    canvas.create_rectangle(x1 + r, y1, x2 - r, y2, fill=fill, outline="", tags=tags)
    canvas.create_rectangle(x1, y1 + r, x2, y2 - r, fill=fill, outline="", tags=tags)
    canvas.create_oval(x1, y1, x1 + 2 * r, y1 + 2 * r, fill=fill, outline="", tags=tags)
    canvas.create_oval(x2 - 2 * r, y1, x2, y1 + 2 * r, fill=fill, outline="", tags=tags)
    canvas.create_oval(x1, y2 - 2 * r, x1 + 2 * r, y2, fill=fill, outline="", tags=tags)
    canvas.create_oval(x2 - 2 * r, y2 - 2 * r, x2, y2, fill=fill, outline="", tags=tags)

    if outline and width > 0:
        canvas.create_arc(
            x1, y1, x1 + 2 * r, y1 + 2 * r, start=90, extent=90, style="arc", outline=outline, width=width, tags=tags
        )
        canvas.create_arc(
            x2 - 2 * r, y1, x2, y1 + 2 * r, start=0, extent=90, style="arc", outline=outline, width=width, tags=tags
        )
        canvas.create_arc(
            x1, y2 - 2 * r, x1 + 2 * r, y2, start=180, extent=90, style="arc", outline=outline, width=width, tags=tags
        )
        canvas.create_arc(
            x2 - 2 * r, y2 - 2 * r, x2, y2, start=270, extent=90, style="arc", outline=outline, width=width, tags=tags
        )
        canvas.create_line(x1 + r, y1, x2 - r, y1, fill=outline, width=width, tags=tags)
        canvas.create_line(x1 + r, y2, x2 - r, y2, fill=outline, width=width, tags=tags)
        canvas.create_line(x1, y1 + r, x1, y2 - r, fill=outline, width=width, tags=tags)
        canvas.create_line(x2, y1 + r, x2, y2 - r, fill=outline, width=width, tags=tags)


class BaymaxOverlayApp:
    """Borderless, always-on-top, no-focus Tkinter overlay with Baymax face and Health History card."""

    def __init__(
        self,
        controller: OverlayController,
        *,
        edge: str = "right",
        on_close: Callable[[], None] | None = None,
        poll_ms: int = 50,
    ) -> None:
        if edge not in {"right", "left"}:
            raise ValueError(f"Unsupported edge '{edge}'. Expected 'right' or 'left'.")
        self.controller = controller
        self.edge = edge
        self.on_close = on_close
        self.poll_ms = max(20, int(poll_ms))

        self._tk = None
        self._root = None
        self._canvas = None
        self._card_frame = None
        self._card_window_id = None
        self._menu = None
        self._closed = False
        self._is_shown = False
        self._last_panel_open: bool | None = None
        self._last_card_signature: tuple | None = None
        self._current_page = 0
        self._anim_tick = 0
        self._font_family = "Segoe UI" if sys.platform == "win32" else "TkDefaultFont"

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        self.controller.request_shutdown()
        if self.on_close is not None:
            try:
                self.on_close()
            except Exception:
                pass
        if self._root is not None:
            try:
                self._root.quit()
                self._root.destroy()
            except Exception:
                pass

    def _dismiss_health_panel(self, _event=None) -> None:
        if not self.controller.health_panel_open:
            return
        self.controller.dismiss_health_panel()
        self._current_page = 0
        self._last_card_signature = None
        self._sync_window(force_redraw=True)

    def _change_page(self, delta: int) -> None:
        self._current_page += delta
        self._last_card_signature = None
        self._render_health_card()

    def _show_context_menu(self, event) -> None:
        if self._menu is None:
            return
        try:
            self._menu.tk_popup(event.x_root, event.y_root)
        finally:
            self._menu.grab_release()

    def _apply_geometry(self, panel_open: bool) -> tuple[int, int, int, int]:
        root = self._root
        screen_w = root.winfo_screenwidth()
        screen_h = root.winfo_screenheight()
        w, h, x, y = compute_overlay_geometry(
            screen_w, screen_h, panel_open=panel_open, edge=self.edge
        )
        root.geometry(f"{w}x{h}+{x}+{y}")
        self._canvas.configure(width=w, height=h)
        return w, h, x, y

    def _draw_badge(self, bx: int, by: int) -> None:
        canvas = self._canvas
        state = self.controller.current_state
        t = self._anim_tick * (self.poll_ms / 1000.0)

        border_color = BORDER_COLOR
        border_width = 1
        if state is BaymaxState.LISTENING:
            border_color = TEAL_ACCENT
            border_width = 2 + (1 if math.sin(t * 5.0) > 0.2 else 0)
        elif state is BaymaxState.LOOKING:
            border_color = AMBER_ACCENT
            border_width = 2
        elif state is BaymaxState.ERROR:
            border_color = CORAL_ACCENT
            border_width = 2

        _draw_rounded_rect(
            canvas,
            bx + 2,
            by + 2,
            bx + BADGE_WIDTH - 2,
            by + BADGE_HEIGHT - 2,
            24,
            fill=SURFACE_BG,
            outline=border_color,
            width=border_width,
            tags="badge",
        )

        # Iconic Baymax face motif: two dark ovals joined by a horizontal line.
        cx = bx + BADGE_WIDTH // 2
        cy = by + 42
        eye_dx = 0
        if state is BaymaxState.THINKING:
            eye_dx = round(4 * math.sin(t * 3.5))

        blinking = state is BaymaxState.IDLE and (self._anim_tick % 70) in {0, 1, 2}
        if blinking:
            canvas.create_line(
                cx - 26 + eye_dx, cy, cx + 26 + eye_dx, cy, fill=INK_PRIMARY, width=2, tags="badge"
            )
        else:
            r = 8 if state is not BaymaxState.LISTENING else 9
            canvas.create_oval(
                cx - 26 + eye_dx,
                cy - r,
                cx - 26 + 2 * r + eye_dx,
                cy + r,
                fill=INK_PRIMARY,
                outline="",
                tags="badge",
            )
            canvas.create_oval(
                cx + 26 - 2 * r + eye_dx,
                cy - r,
                cx + 26 + eye_dx,
                cy + r,
                fill=INK_PRIMARY,
                outline="",
                tags="badge",
            )
            canvas.create_line(
                cx - 26 + 2 * r + eye_dx,
                cy,
                cx + 26 - 2 * r + eye_dx,
                cy,
                fill=INK_PRIMARY,
                width=2,
                tags="badge",
            )

        # Purposeful state micro-motion (MOTION 2).
        if state is BaymaxState.LOOKING:
            # Subtle Warm Amber focus brackets around the face.
            for dx_dir, dy_dir in ((-1, -1), (1, -1), (-1, 1), (1, 1)):
                px = cx + dx_dir * 42
                py = cy + dy_dir * 22
                canvas.create_line(
                    px, py, px - dx_dir * 9, py, fill=AMBER_ACCENT, width=2, tags="badge"
                )
                canvas.create_line(
                    px, py, px, py - dy_dir * 9, fill=AMBER_ACCENT, width=2, tags="badge"
                )
        elif state is BaymaxState.SPEAKING:
            # 5 calm rhythmic voice bars below eyes.
            base_y = by + 68
            for i in range(5):
                bar_x = cx - 20 + i * 10
                bar_h = 3 + round(4 * (0.5 + 0.5 * math.sin(t * 9.0 + i * 0.9)))
                canvas.create_line(
                    bar_x, base_y - bar_h, bar_x, base_y + bar_h, fill=TEAL_ACCENT, width=3, tags="badge"
                )
        elif state is BaymaxState.THINKING:
            dot_y = by + 68
            active = (self._anim_tick // 5) % 3
            for i in range(3):
                dot_x = cx - 12 + i * 12
                fill = TEAL_ACCENT if i == active else BORDER_COLOR
                canvas.create_oval(
                    dot_x - 3, dot_y - 3, dot_x + 3, dot_y + 3, fill=fill, outline="", tags="badge"
                )
        elif state is BaymaxState.ERROR:
            canvas.create_oval(
                cx - 4, by + 64, cx + 4, by + 72, fill=CORAL_ACCENT, outline="", tags="badge"
            )

        default_label, label_color = _STATE_LABELS[state]
        label = default_label
        if state is BaymaxState.ERROR and self.controller.subtitle:
            label = _truncate_note(self.controller.subtitle, max_chars=16)

        canvas.create_text(
            cx,
            by + 91,
            text=label,
            fill=label_color,
            font=(self._font_family, 9, "bold"),
            tags="badge",
        )

    def _render_health_card(self) -> None:
        tk = self._tk
        frame = self._card_frame
        if frame is None:
            return

        for child in frame.winfo_children():
            child.destroy()

        # Header row
        header = tk.Frame(frame, bg=SURFACE_BG)
        header.pack(fill="x", padx=14, pady=(12, 6))

        count_suffix = ""
        if not self.controller.health_logs_loading and self.controller.health_logs_error is None:
            count_suffix = f" ({len(self.controller.health_logs)})"

        tk.Label(
            header,
            text=f"Health History{count_suffix}",
            bg=SURFACE_BG,
            fg=INK_PRIMARY,
            font=(self._font_family, 10, "bold"),
        ).pack(side="left")

        close_btn = tk.Button(
            header,
            text="x",
            command=self._dismiss_health_panel,
            bg=SURFACE_BG,
            fg=INK_PRIMARY,
            activebackground=HOVER_BG,
            activeforeground=INK_PRIMARY,
            relief="flat",
            bd=0,
            padx=7,
            pady=1,
            cursor="hand2",
            font=(self._font_family, 9, "bold"),
        )
        close_btn.bind("<Enter>", lambda _e: close_btn.configure(bg=HOVER_BG))
        close_btn.bind("<Leave>", lambda _e: close_btn.configure(bg=SURFACE_BG))
        close_btn.pack(side="right")

        tk.Frame(frame, bg=BORDER_COLOR, height=1).pack(fill="x", padx=14, pady=(0, 6))

        if self.controller.health_logs_loading:
            body = tk.Frame(frame, bg=SURFACE_BG)
            body.pack(fill="both", expand=True, padx=14)
            tk.Label(
                body,
                text="Loading health history...",
                bg=SURFACE_BG,
                fg=INK_SECONDARY,
                font=(self._font_family, 9),
            ).pack(anchor="center", pady=28)
            return

        if self.controller.health_logs_error is not None:
            body = tk.Frame(frame, bg=SURFACE_BG)
            body.pack(fill="both", expand=True, padx=14)
            tk.Label(
                body,
                text="Could not load health history.",
                bg=SURFACE_BG,
                fg=CORAL_TEXT,
                font=(self._font_family, 9, "bold"),
            ).pack(anchor="w", pady=(16, 4))
            tk.Label(
                body,
                text=_truncate_note(self.controller.health_logs_error, max_chars=140),
                bg=SURFACE_BG,
                fg=INK_SECONDARY,
                font=(self._font_family, 8),
                wraplength=CARD_WIDTH - 36,
                justify="left",
            ).pack(anchor="w")
            return

        entries = self.controller.health_logs
        if not entries:
            body = tk.Frame(frame, bg=SURFACE_BG)
            body.pack(fill="both", expand=True, padx=14)
            tk.Label(
                body,
                text="No health logs recorded yet.",
                bg=SURFACE_BG,
                fg=INK_PRIMARY,
                font=(self._font_family, 9, "bold"),
            ).pack(anchor="center", pady=(20, 4))
            tk.Label(
                body,
                text="Say 'log a health note' anytime to add one.",
                bg=SURFACE_BG,
                fg=INK_SECONDARY,
                font=(self._font_family, 8),
                wraplength=CARD_WIDTH - 36,
            ).pack(anchor="center")
            return

        page_items, clamped_page, total_pages = paginate_entries(
            entries, self._current_page, page_size=PAGE_SIZE
        )
        self._current_page = clamped_page

        # Pack pagination footer with side="bottom" BEFORE body so it is never clipped.
        if total_pages > 1:
            footer = tk.Frame(frame, bg=SURFACE_BG)
            footer.pack(side="bottom", fill="x", padx=14, pady=(2, 8))

            can_prev = clamped_page > 0
            can_next = clamped_page < total_pages - 1

            prev_btn = tk.Button(
                footer,
                text="< Prev",
                command=(lambda: self._change_page(-1)) if can_prev else None,
                state="normal" if can_prev else "disabled",
                bg=SURFACE_BG,
                fg=INK_PRIMARY,
                disabledforeground=BORDER_COLOR,
                activebackground=HOVER_BG,
                relief="flat",
                bd=0,
                padx=6,
                cursor="hand2" if can_prev else "arrow",
                font=(self._font_family, 8, "bold"),
            )
            prev_btn.pack(side="left")

            tk.Label(
                footer,
                text=f"Page {clamped_page + 1} of {total_pages}",
                bg=SURFACE_BG,
                fg=INK_SECONDARY,
                font=(self._font_family, 8),
            ).pack(side="left", expand=True)

            next_btn = tk.Button(
                footer,
                text="Next >",
                command=(lambda: self._change_page(1)) if can_next else None,
                state="normal" if can_next else "disabled",
                bg=SURFACE_BG,
                fg=INK_PRIMARY,
                disabledforeground=BORDER_COLOR,
                activebackground=HOVER_BG,
                relief="flat",
                bd=0,
                padx=6,
                cursor="hand2" if can_next else "arrow",
                font=(self._font_family, 8, "bold"),
            )
            next_btn.pack(side="right")

        body = tk.Frame(frame, bg=SURFACE_BG)
        body.pack(fill="both", expand=True, padx=14)

        for entry in page_items:
            row = tk.Frame(
                body,
                bg=CARD_ITEM_BG,
                highlightbackground=BORDER_COLOR,
                highlightthickness=1,
            )
            row.pack(fill="x", pady=(0, 4))

            top = tk.Frame(row, bg=CARD_ITEM_BG)
            top.pack(fill="x", padx=8, pady=(3, 1))

            tk.Label(
                top,
                text=format_log_timestamp(entry.timestamp),
                bg=CARD_ITEM_BG,
                fg=INK_SECONDARY,
                font=(self._font_family, 8),
            ).pack(side="left")

            pain_fg, pain_bg = _pain_colors(entry.pain_scale)
            tk.Label(
                top,
                text=f"Pain {entry.pain_scale}/10",
                bg=pain_bg,
                fg=pain_fg,
                font=(self._font_family, 8, "bold"),
                padx=6,
                pady=0,
            ).pack(side="right")

            tk.Label(
                row,
                text=_truncate_note(entry.note, max_chars=56),
                bg=CARD_ITEM_BG,
                fg=INK_PRIMARY,
                font=(self._font_family, 8),
                wraplength=CARD_WIDTH - 48,
                justify="left",
                anchor="w",
            ).pack(fill="x", padx=8, pady=(0, 3))

    def _sync_window(self, *, force_redraw: bool = False) -> None:
        root = self._root
        canvas = self._canvas
        if root is None or canvas is None:
            return

        if not self.controller.visible:
            if self._is_shown:
                root.withdraw()
                self._is_shown = False
            return

        panel_open = self.controller.health_panel_open
        panel_toggled = panel_open != self._last_panel_open
        if panel_toggled or not self._is_shown or force_redraw:
            w, h, x, y = self._apply_geometry(panel_open)
            self._last_panel_open = panel_open
            if not self._is_shown:
                root.deiconify()
                root.attributes("-topmost", True)
                _apply_win32_no_activate(root)
                _show_win32_no_activate(root, x, y, w, h)
                self._is_shown = True
            elif sys.platform == "win32":
                _show_win32_no_activate(root, x, y, w, h)

        if panel_open:
            if self.edge == "right":
                card_x = 0
                badge_x = CARD_WIDTH + CARD_GAP
            else:
                badge_x = 0
                card_x = BADGE_WIDTH + CARD_GAP
            badge_y = CARD_HEIGHT - BADGE_HEIGHT

            if panel_toggled or self._card_window_id is None or force_redraw:
                canvas.delete("card")
                _draw_rounded_rect(
                    canvas,
                    card_x + 1,
                    1,
                    card_x + CARD_WIDTH - 1,
                    CARD_HEIGHT - 1,
                    16,
                    fill=SURFACE_BG,
                    outline=BORDER_COLOR,
                    width=1,
                    tags="card",
                )
                self._card_window_id = canvas.create_window(
                    card_x + 4,
                    4,
                    anchor="nw",
                    width=CARD_WIDTH - 8,
                    height=CARD_HEIGHT - 8,
                    window=self._card_frame,
                    tags="card",
                )

            card_sig = (
                self.controller.health_logs_loading,
                self.controller.health_logs_error,
                self.controller.health_logs,
            )
            if card_sig != self._last_card_signature:
                self._current_page = 0
                self._last_card_signature = card_sig
                self._render_health_card()
        else:
            badge_x = 0
            badge_y = 0
            if self._card_window_id is not None or panel_toggled:
                canvas.delete("card")
                self._card_window_id = None

        canvas.delete("badge")
        self._draw_badge(badge_x, badge_y)

    def _poll(self) -> None:
        if self._closed or self._root is None:
            return
        self.controller.drain()
        self.controller.tick()
        if self.controller.shutdown_requested:
            self.close()
            return

        self._anim_tick += 1
        self._sync_window()
        self._root.after(self.poll_ms, self._poll)

    def run(self) -> None:
        import tkinter as tk

        self._tk = tk
        root = tk.Tk()
        self._root = root
        root.overrideredirect(True)
        root.attributes("-topmost", True)
        root.configure(bg=TRANSPARENT_KEY)
        if sys.platform == "win32":
            try:
                root.attributes("-transparentcolor", TRANSPARENT_KEY)
            except Exception:
                pass

        canvas = tk.Canvas(
            root,
            bg=TRANSPARENT_KEY,
            highlightthickness=0,
            bd=0,
        )
        canvas.pack(fill="both", expand=True)
        self._canvas = canvas
        self._card_frame = tk.Frame(canvas, bg=SURFACE_BG)

        menu = tk.Menu(root, tearoff=0)
        menu.add_command(label="Quit Baymax", command=self.close)
        self._menu = menu
        canvas.bind("<Button-3>", self._show_context_menu)
        root.bind("<Escape>", self._dismiss_health_panel)
        root.protocol("WM_DELETE_WINDOW", self.close)

        root.update_idletasks()
        _apply_win32_no_activate(root)
        if not self.controller.visible:
            root.withdraw()
            self._is_shown = False
        else:
            self._sync_window(force_redraw=True)

        root.after(self.poll_ms, self._poll)
        try:
            root.mainloop()
        except KeyboardInterrupt:
            self.close()


def _run_demo(*, edge: str = "right", show_idle: bool = False) -> None:
    controller = OverlayController(hide_delay_s=2.0, show_idle=show_idle)
    stop = threading.Event()

    sample_entries = (
        HealthLogEntry("2026-12-25T14:40:00+00:00", "Mild headache after long screen time", 3),
        HealthLogEntry("2026-12-24T21:15:00+00:00", "Neck stiffness in the evening", 5),
        HealthLogEntry("2026-12-23T08:05:00+00:00", "Sharp migraine on left temple", 8),
        HealthLogEntry("2026-12-22T19:30:00+00:00", "Feeling rested after hydration", 1),
        HealthLogEntry("2026-12-21T11:20:00+00:00", "Mild sore throat in the morning", 4),
    )

    def sequence() -> None:
        steps = [
            (0.4, UIEvent(BaymaxState.LISTENING, subtitle="Listening")),
            (1.6, UIEvent(BaymaxState.LOOKING, subtitle="Looking")),
            (1.4, UIEvent(BaymaxState.THINKING, subtitle="Thinking")),
            (1.2, UIEvent(BaymaxState.THINKING, subtitle="Loading", health_logs_loading=True)),
            (1.2, UIEvent(BaymaxState.SPEAKING, subtitle="Showing history", health_logs=sample_entries)),
            (3.5, UIEvent(BaymaxState.SPEAKING, subtitle="Empty state", health_logs=())),
            (2.0, UIEvent(BaymaxState.ERROR, subtitle="Log error", health_logs_error="Unable to read health log.")),
            (2.0, UIEvent(BaymaxState.IDLE, close_health_logs=True)),
            (2.6, UIEvent(BaymaxState.ERROR, subtitle="Camera busy")),
            (2.6, UIEvent(BaymaxState.IDLE, shutdown=True)),
        ]
        for delay, event in steps:
            if stop.wait(delay):
                return
            controller.emit(event)

    worker = threading.Thread(target=sequence, daemon=True)
    worker.start()

    app = BaymaxOverlayApp(controller, edge=edge, on_close=stop.set)
    app.run()


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Preview Baymax floating edge overlay UI")
    parser.add_argument("--demo", action="store_true", help="Run scripted preview of all overlay states")
    parser.add_argument("--edge", choices=("right", "left"), default="right", help="Dock edge")
    parser.add_argument("--show-idle", action="store_true", help="Keep badge visible while idle")
    cli_args = parser.parse_args()

    if cli_args.demo:
        _run_demo(edge=cli_args.edge, show_idle=cli_args.show_idle)
    else:
        print("Use --demo to preview all Baymax overlay states.")
