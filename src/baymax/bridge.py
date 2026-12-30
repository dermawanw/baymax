from __future__ import annotations

import base64
from collections.abc import Callable
from dataclasses import dataclass
import hashlib
import json
import math
import socket
import struct
import threading
from typing import Any

_WS_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"

ANIMATION_STATES: tuple[str, ...] = (
    "idle",
    "wake",
    "listening",
    "scanning",
    "pain_scale",
    "speaking",
    "empathy",
    "confused",
    "low_battery",
    "deactivating",
)

CHEST_DISPLAY_MODES: tuple[str, ...] = (
    "OFF",
    "BODY_SCAN",
    "PAIN_SCALE",
    "MEDICAL_DATA",
    "MEDIA_GUIDE",
)

VALID_SFX: tuple[str, ...] = (
    "vinyl_rub",
    "scan_chime",
    "ui_pop",
    "air_release",
)

_STATE_ALIASES: dict[str, str] = {
    "idle": "idle",
    "idle/breathing": "idle",
    "breathing": "idle",
    "wake": "wake",
    "wake/attention": "wake",
    "attention": "wake",
    "listening": "listening",
    "thinking": "listening",
    "scanning": "scanning",
    "looking": "scanning",
    "painscale": "pain_scale",
    "pain_scale": "pain_scale",
    "speaking": "speaking",
    "empathy": "empathy",
    "empathy/comfort": "empathy",
    "comfort": "empathy",
    "confused": "confused",
    "confused/headtilt": "confused",
    "headtilt": "confused",
    "lowbattery": "low_battery",
    "low_battery": "low_battery",
    "error": "low_battery",
    "deactivating": "deactivating",
}

_CHEST_MODE_ALIASES: dict[str, str] = {
    "off": "OFF",
    "none": "OFF",
    "clear": "OFF",
    "body_scan": "BODY_SCAN",
    "mode_body_scan": "BODY_SCAN",
    "scan": "BODY_SCAN",
    "pain_scale": "PAIN_SCALE",
    "mode_pain_scale": "PAIN_SCALE",
    "medical_data": "MEDICAL_DATA",
    "mode_medical_data": "MEDICAL_DATA",
    "bmi": "MEDICAL_DATA",
    "summary": "MEDICAL_DATA",
    "error": "MEDICAL_DATA",
    "media_guide": "MEDIA_GUIDE",
    "mode_media_guide": "MEDIA_GUIDE",
    "guide": "MEDIA_GUIDE",
}


def normalize_animation_state(raw_state: str) -> str:
    key = str(raw_state or "").strip().lower().replace(" ", "")
    resolved = _STATE_ALIASES.get(key)
    if resolved is None:
        raise ValueError(f"Unsupported animation state: {raw_state!r}")
    return resolved


def normalize_chest_mode(raw_screen: str | dict[str, Any] | None) -> tuple[str, dict[str, Any] | None]:
    if raw_screen is None:
        return "OFF", None
    if isinstance(raw_screen, dict):
        raw_mode = str(raw_screen.get("mode") or "OFF")
        mode = _CHEST_MODE_ALIASES.get(raw_mode.strip().lower(), "OFF")
        meta = dict(raw_screen)
        meta["mode"] = mode
        return mode, meta
    mode = _CHEST_MODE_ALIASES.get(str(raw_screen).strip().lower(), "OFF")
    return mode, None


@dataclass(frozen=True)
class BridgeEvent:
    state: str = "idle"
    chest_screen: str | dict[str, Any] | None = "OFF"
    highlight: int | None = None
    speech_rms: float = 0.0
    sfx: str | None = None
    subtitle: str = ""
    meta: dict[str, Any] | None = None


def build_bridge_payload(
    *,
    state: str = "idle",
    chest_screen: str | dict[str, Any] | None = "OFF",
    highlight: int | None = None,
    speech_rms: float = 0.0,
    sfx: str | None = None,
    subtitle: str = "",
    meta: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build and validate a structured JSON event payload for WebSocket/IPC consumers."""
    norm_state = normalize_animation_state(state)
    norm_chest, chest_meta = normalize_chest_mode(chest_screen)

    norm_highlight: int | None = None
    if highlight is not None and not isinstance(highlight, bool):
        try:
            h_float = float(highlight)
            if math.isfinite(h_float):
                norm_highlight = max(1, min(10, int(h_float)))
        except (TypeError, ValueError):
            norm_highlight = None
    elif chest_meta is not None and chest_meta.get("pain_scale") is not None:
        raw_p = chest_meta.get("pain_scale")
        if not isinstance(raw_p, bool):
            try:
                p_float = float(raw_p)
                if math.isfinite(p_float) and int(p_float) >= 1:
                    norm_highlight = max(1, min(10, int(p_float)))
            except (TypeError, ValueError):
                pass

    try:
        rms_val = float(speech_rms)
        if not math.isfinite(rms_val):
            rms_val = 0.0
    except (TypeError, ValueError):
        rms_val = 0.0
    rms_clamped = round(max(0.0, min(1.0, rms_val)), 4)

    norm_sfx: str | None = None
    if isinstance(sfx, str):
        sfx_clean = sfx.strip().lower()
        if sfx_clean in VALID_SFX:
            norm_sfx = sfx_clean

    merged_meta: dict[str, Any] = {}
    if chest_meta is not None:
        merged_meta.update(chest_meta)
    if isinstance(meta, dict):
        merged_meta.update(meta)

    payload: dict[str, Any] = {
        "state": norm_state,
        "chest_screen": norm_chest,
        "highlight": norm_highlight,
        "speech_rms": rms_clamped,
        "sfx": norm_sfx,
        "subtitle": str(subtitle or ""),
    }
    if merged_meta:
        payload["meta"] = merged_meta
    return payload


def _encode_ws_text_frame(text: str) -> bytes:
    data = text.encode("utf-8")
    n = len(data)
    header = bytearray([0x81])  # FIN=1, opcode=1 (text)
    if n < 126:
        header.append(n)
    elif n < 65536:
        header.append(126)
        header.extend(struct.pack("!H", n))
    else:
        header.append(127)
        header.extend(struct.pack("!Q", n))
    return bytes(header) + data


class StateBridge:
    """Thread-safe loopback RFC 6455 WebSocket + in-process IPC state broadcaster."""

    def __init__(self, *, host: str = "127.0.0.1", port: int = 0) -> None:
        self.host = host
        self._requested_port = int(port)
        self.port: int = 0
        self._server_sock: socket.socket | None = None
        self._accept_thread: threading.Thread | None = None
        self._stop_event = threading.Event()
        self._lock = threading.Lock()
        self._clients: list[socket.socket] = []
        self._subscribers: list[Callable[[dict[str, Any]], None]] = []
        self._last_payload: dict[str, Any] = build_bridge_payload(state="idle", chest_screen="OFF")

    @property
    def ws_url(self) -> str:
        return f"ws://{self.host}:{self.port}/ws"

    @property
    def last_payload(self) -> dict[str, Any]:
        with self._lock:
            return dict(self._last_payload)

    def subscribe(self, callback: Callable[[dict[str, Any]], None]) -> None:
        with self._lock:
            if callback not in self._subscribers:
                self._subscribers.append(callback)

    def unsubscribe(self, callback: Callable[[dict[str, Any]], None]) -> None:
        with self._lock:
            self._subscribers = [cb for cb in self._subscribers if cb is not callback]

    def start(self) -> str:
        if self._server_sock is not None:
            return self.ws_url
        self._stop_event.clear()
        srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        srv.bind((self.host, self._requested_port))
        srv.listen(8)
        srv.settimeout(0.2)
        self._server_sock = srv
        self.port = int(srv.getsockname()[1])
        self._accept_thread = threading.Thread(target=self._accept_loop, daemon=True)
        self._accept_thread.start()
        return self.ws_url

    def stop(self) -> None:
        self._stop_event.set()
        srv = self._server_sock
        self._server_sock = None
        if srv is not None:
            try:
                srv.close()
            except OSError:
                pass
        with self._lock:
            clients = list(self._clients)
            self._clients.clear()
        for sock in clients:
            try:
                sock.close()
            except OSError:
                pass
        if self._accept_thread is not None:
            self._accept_thread.join(timeout=1.0)
            self._accept_thread = None

    def __enter__(self) -> StateBridge:
        self.start()
        return self

    def __exit__(self, exc_type, exc, tb) -> bool:
        self.stop()
        return False

    def _accept_loop(self) -> None:
        while not self._stop_event.is_set() and self._server_sock is not None:
            try:
                conn, _addr = self._server_sock.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            threading.Thread(target=self._handle_client_handshake, args=(conn,), daemon=True).start()

    def _handle_client_handshake(self, conn: socket.socket) -> None:
        try:
            conn.settimeout(2.0)
            raw = conn.recv(4096)
            if not raw:
                conn.close()
                return
            text = raw.decode("ascii", errors="ignore")
            ws_key = ""
            for line in text.split("\r\n"):
                if line.lower().startswith("sec-websocket-key:"):
                    ws_key = line.split(":", 1)[1].strip()
                    break
            if not ws_key:
                conn.sendall(b"HTTP/1.1 400 Bad Request\r\nConnection: close\r\n\r\n")
                conn.close()
                return

            accept = base64.b64encode(
                hashlib.sha1((ws_key + _WS_GUID).encode("ascii")).digest()
            ).decode("ascii")
            response = (
                "HTTP/1.1 101 Switching Protocols\r\n"
                "Upgrade: websocket\r\n"
                "Connection: Upgrade\r\n"
                f"Sec-WebSocket-Accept: {accept}\r\n\r\n"
            ).encode("ascii")
            conn.sendall(response)
            conn.settimeout(1.0)

            with self._lock:
                initial_frame = _encode_ws_text_frame(
                    json.dumps(self._last_payload, ensure_ascii=False)
                )
                self._clients.append(conn)
            conn.sendall(initial_frame)
        except OSError:
            try:
                conn.close()
            except OSError:
                pass

    def _broadcast_payload(self, payload: dict[str, Any]) -> None:
        frame = _encode_ws_text_frame(json.dumps(payload, ensure_ascii=False))
        dead: list[socket.socket] = []
        with self._lock:
            clients = list(self._clients)
            subscribers = list(self._subscribers)
        for sock in clients:
            try:
                sock.sendall(frame)
            except OSError:
                dead.append(sock)
        if dead:
            with self._lock:
                self._clients = [c for c in self._clients if c not in dead]
            for sock in dead:
                try:
                    sock.close()
                except OSError:
                    pass
        for cb in subscribers:
            try:
                cb(dict(payload))
            except Exception:
                pass

    def publish(self, event: BridgeEvent | dict[str, Any]) -> dict[str, Any]:
        if isinstance(event, BridgeEvent):
            payload = build_bridge_payload(
                state=event.state,
                chest_screen=event.chest_screen,
                highlight=event.highlight,
                speech_rms=event.speech_rms,
                sfx=event.sfx,
                subtitle=event.subtitle,
                meta=event.meta,
            )
        else:
            payload = build_bridge_payload(
                state=str(event.get("state", "idle")),
                chest_screen=event.get("chest_screen", "OFF"),
                highlight=event.get("highlight"),
                speech_rms=float(event.get("speech_rms", 0.0)),
                sfx=event.get("sfx"),
                subtitle=str(event.get("subtitle", "")),
                meta=event.get("meta") if isinstance(event.get("meta"), dict) else None,
            )
        with self._lock:
            self._last_payload = payload
        self._broadcast_payload(payload)
        return dict(payload)

    def emit_rms(self, speech_rms: float) -> dict[str, Any]:
        """Update speech_rms on the active state without re-triggering one-shot SFX."""
        with self._lock:
            base = dict(self._last_payload)
        payload = build_bridge_payload(
            state=base["state"],
            chest_screen=base.get("meta") or base["chest_screen"],
            highlight=base.get("highlight"),
            speech_rms=speech_rms,
            sfx=None,
            subtitle=base.get("subtitle", ""),
            meta=base.get("meta"),
        )
        with self._lock:
            self._last_payload = payload
        self._broadcast_payload(payload)
        return dict(payload)
