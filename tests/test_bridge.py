import base64
import hashlib
import json
import socket
import struct
import pytest

from baymax.bridge import (
    ANIMATION_STATES,
    CHEST_DISPLAY_MODES,
    VALID_SFX,
    BridgeEvent,
    StateBridge,
    build_bridge_payload,
)


def _ws_read_exact(sock: socket.socket, buf: bytearray, n: int) -> bytes:
    while len(buf) < n:
        chunk = sock.recv(4096)
        assert chunk
        buf.extend(chunk)
    out = bytes(buf[:n])
    del buf[:n]
    return out


def _ws_read_text_frame(sock: socket.socket, buf: bytearray) -> str:
    header = _ws_read_exact(sock, buf, 2)
    b0, b1 = header[0], header[1]
    assert (b0 & 0x0F) == 0x01  # text frame
    length = b1 & 0x7F
    if length == 126:
        length = struct.unpack("!H", _ws_read_exact(sock, buf, 2))[0]
    elif length == 127:
        length = struct.unpack("!Q", _ws_read_exact(sock, buf, 8))[0]
    data = _ws_read_exact(sock, buf, length)
    return data.decode("utf-8")


def test_bridge_constants_cover_all_10_states_5_chest_modes_and_4_sfx():
    assert ANIMATION_STATES == (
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
    assert CHEST_DISPLAY_MODES == (
        "OFF",
        "BODY_SCAN",
        "PAIN_SCALE",
        "MEDICAL_DATA",
        "MEDIA_GUIDE",
    )
    assert set(VALID_SFX) == {"vinyl_rub", "scan_chime", "ui_pop", "air_release"}


def test_build_bridge_payload_validates_schema_clamps_values_and_normalizes_aliases():
    payload = build_bridge_payload(
        state="PainScale",
        chest_screen="pain_scale",
        highlight=7,
        speech_rms=1.8,
        sfx="ui_pop",
        subtitle="On a scale of one to ten...",
    )
    assert payload["state"] == "pain_scale"
    assert payload["chest_screen"] == "PAIN_SCALE"
    assert payload["highlight"] == 7
    assert payload["speech_rms"] == 1.0
    assert payload["sfx"] == "ui_pop"
    assert payload["subtitle"] == "On a scale of one to ten..."

    # Legacy alias normalization + invalid value clamping
    legacy = build_bridge_payload(
        state="looking",
        chest_screen={"mode": "scan"},
        highlight=99,
        speech_rms=-0.5,
        sfx="unknown_sound",
    )
    assert legacy["state"] == "scanning"
    assert legacy["chest_screen"] == "BODY_SCAN"
    assert legacy["highlight"] == 10
    assert legacy["speech_rms"] == 0.0
    assert legacy["sfx"] is None

    with pytest.raises(ValueError):
        build_bridge_payload(state="dancing_wildly")


def test_state_bridge_ipc_and_live_websocket_broadcast():
    ipc_received = []
    with StateBridge(host="127.0.0.1", port=0) as bridge:
        assert bridge.ws_url.startswith("ws://127.0.0.1:")
        bridge.subscribe(ipc_received.append)

        # Open a real RFC 6455 WebSocket client over loopback
        key = base64.b64encode(b"0123456789abcdef").decode("ascii")
        expected_accept = base64.b64encode(
            hashlib.sha1((key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode("ascii")).digest()
        ).decode("ascii")

        sock = socket.create_connection(("127.0.0.1", bridge.port), timeout=2.0)
        try:
            handshake = (
                f"GET /ws HTTP/1.1\r\n"
                f"Host: 127.0.0.1:{bridge.port}\r\n"
                f"Upgrade: websocket\r\n"
                f"Connection: Upgrade\r\n"
                f"Sec-WebSocket-Key: {key}\r\n"
                f"Sec-WebSocket-Version: 13\r\n\r\n"
            ).encode("ascii")
            sock.sendall(handshake)
            buf = bytearray()
            while b"\r\n\r\n" not in buf:
                chunk = sock.recv(1024)
                assert chunk
                buf.extend(chunk)
            hdr_end = buf.index(b"\r\n\r\n") + 4
            response = bytes(buf[:hdr_end]).decode("ascii")
            del buf[:hdr_end]
            assert "101 Switching Protocols" in response
            assert f"Sec-WebSocket-Accept: {expected_accept}" in response

            # Initial snapshot is sent immediately upon connect
            first = json.loads(_ws_read_text_frame(sock, buf))
            assert first["state"] == "idle"
            assert first["chest_screen"] == "OFF"

            # Publish a pain scale event and verify both WS client & IPC receive exact schema
            sent = bridge.publish(
                BridgeEvent(
                    state="pain_scale",
                    chest_screen="PAIN_SCALE",
                    highlight=4,
                    speech_rms=0.35,
                    sfx="ui_pop",
                    subtitle="Rate your pain.",
                )
            )
            ws_msg = json.loads(_ws_read_text_frame(sock, buf))
            assert ws_msg["state"] == "pain_scale"
            assert ws_msg["chest_screen"] == "PAIN_SCALE"
            assert ws_msg["highlight"] == 4
            assert ws_msg["speech_rms"] == 0.35
            assert ws_msg["sfx"] == "ui_pop"
            assert ipc_received[-1] == sent

            # RMS streaming update preserves active state while updating speech_rms
            bridge.emit_rms(0.62)
            rms_msg = json.loads(_ws_read_text_frame(sock, buf))
            assert rms_msg["state"] == "pain_scale"
            assert rms_msg["speech_rms"] == 0.62
            assert rms_msg["sfx"] is None
        finally:
            sock.close()
