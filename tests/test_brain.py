from types import SimpleNamespace
from baymax import brain


def _fake_response(content: str = "", tool_calls: list | None = None):
    return SimpleNamespace(
        message=SimpleNamespace(content=content, tool_calls=tool_calls or [])
    )


def _fake_tool_call(name: str, arguments: dict):
    return SimpleNamespace(function=SimpleNamespace(name=name, arguments=arguments))


def test_run_turn_plain_reply(monkeypatch):
    monkeypatch.setattr(brain, "chat", lambda **_: _fake_response("Halo, saya Baymax."))

    history: list[dict] = []
    reply = brain.run_turn(history, "Halo")

    assert reply == "Halo, saya Baymax."
    assert history == [
        {"role": "user", "content": "Halo"},
        {"role": "assistant", "content": "Halo, saya Baymax."},
    ]


def test_run_turn_executes_tool_and_returns_final_reply(monkeypatch):
    captured_messages = []
    responses = iter(
        [
            _fake_response(
                tool_calls=[
                    _fake_tool_call("calculate_bmi", {"weight_kg": 65, "height_cm": 172})
                ]
            ),
            _fake_response("BMI Anda adalah 21.97 kg/m²."),
        ]
    )

    def fake_chat(**kwargs):
        captured_messages.append(list(kwargs["messages"]))
        return next(responses)

    monkeypatch.setattr(brain, "chat", fake_chat)

    history: list[dict] = []
    reply = brain.run_turn(history, "Hitung BMI saya 65 kg 172 cm")

    assert reply == "BMI Anda adalah 21.97 kg/m²."
    assert len(captured_messages) == 2
    tool_msg = captured_messages[1][-1]
    assert tool_msg["role"] == "tool"
    assert tool_msg["tool_name"] == "calculate_bmi"
    assert "21.97" in tool_msg["content"]
    assert len(history) == 2


def test_run_turn_handles_unknown_tool(monkeypatch):
    captured_messages = []
    responses = iter(
        [
            _fake_response(tool_calls=[_fake_tool_call("nonexistent_tool", {})]),
            _fake_response("Maaf, alat tersebut tidak tersedia."),
        ]
    )

    def fake_chat(**kwargs):
        captured_messages.append(list(kwargs["messages"]))
        return next(responses)

    monkeypatch.setattr(brain, "chat", fake_chat)

    history: list[dict] = []
    reply = brain.run_turn(history, "Jalankan alat aneh")

    assert reply == "Maaf, alat tersebut tidak tersedia."
    tool_msg = captured_messages[1][-1]
    assert tool_msg["role"] == "tool"
    assert "tidak ditemukan" in tool_msg["content"]


def test_run_turn_uses_custom_system_prompt(monkeypatch):
    captured = []

    def fake_chat(**kwargs):
        captured.append(list(kwargs["messages"]))
        return _fake_response("Hello.")

    monkeypatch.setattr(brain, "chat", fake_chat)

    history: list[dict] = []
    reply = brain.run_turn(history, "Hi", system_prompt="Custom voice prompt")

    assert reply == "Hello."
    assert captured[0][0] == {"role": "system", "content": "Custom voice prompt"}