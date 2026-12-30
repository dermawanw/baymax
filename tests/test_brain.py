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


def test_run_turn_executes_tool_and_returns_final_reply(tmp_path, monkeypatch):
    from baymax import tools

    monkeypatch.setattr(tools, "DB_FILE", tmp_path / "health_log.db")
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


def test_run_turn_passes_images_only_for_current_turn_and_excludes_from_history(monkeypatch):
    captured_messages = []

    def fake_chat(**kwargs):
        captured_messages.append([dict(m) for m in kwargs["messages"]])
        return _fake_response("Terlihat kemerahan ringan. Sebaiknya periksa ke dokter.")

    monkeypatch.setattr(brain, "chat", fake_chat)

    history: list[dict] = []
    reply1 = brain.run_turn(history, "Lihat ini", images=[b"\xff\xd8fake"])
    assert "kemerahan" in reply1
    assert captured_messages[0][-1] == {
        "role": "user",
        "content": "Lihat ini",
        "images": [b"\xff\xd8fake"],
    }
    assert history == [
        {"role": "user", "content": "Lihat ini"},
        {"role": "assistant", "content": reply1},
    ]
    assert "images" not in history[0]

    brain.run_turn(history, "Apakah berbahaya?")
    assert all("images" not in msg for msg in captured_messages[1])


def test_run_turn_omits_images_key_when_none_or_empty(monkeypatch):
    captured = []

    def fake_chat(**kwargs):
        captured.append([dict(m) for m in kwargs["messages"]])
        return _fake_response("OK")

    monkeypatch.setattr(brain, "chat", fake_chat)

    brain.run_turn([], "Halo", images=None)
    brain.run_turn([], "Halo lagi", images=[])
    assert "images" not in captured[0][-1]
    assert "images" not in captured[1][-1]


def test_system_prompt_includes_visual_safety_boundary():
    prompt_lower = brain.SYSTEM_PROMPT.lower()
    assert "gambar" in prompt_lower
    assert "diagnosis" in prompt_lower
    assert "tidak bisa melihat gambar" not in prompt_lower


def test_run_turn_with_images_and_tool_call_keeps_images_in_turn_only(monkeypatch):
    captured_messages = []
    responses = iter(
        [
            _fake_response(
                tool_calls=[
                    _fake_tool_call("log_health_note", {"note": "ruam ringan di lengan", "pain_scale": 2})
                ]
            ),
            _fake_response("Catatan keluhan sudah disimpan. Sebaiknya periksa ke dokter."),
        ]
    )

    def fake_chat(**kwargs):
        captured_messages.append([dict(m) for m in kwargs["messages"]])
        return next(responses)

    monkeypatch.setattr(brain, "chat", fake_chat)
    monkeypatch.setitem(brain.TOOL_REGISTRY, "log_health_note", lambda **kwargs: '{"status": "saved"}')

    history: list[dict] = []
    reply = brain.run_turn(history, "Catat ruam di foto ini", images=[b"\xff\xd8rash"])

    assert "disimpan" in reply
    assert len(captured_messages) == 2
    assert captured_messages[0][1]["images"] == [b"\xff\xd8rash"]
    assert captured_messages[1][1]["images"] == [b"\xff\xd8rash"]
    assert "images" not in history[0]


def test_run_turn_invokes_on_tool_call_and_on_tool_result_in_order(tmp_path, monkeypatch):
    from baymax import tools

    monkeypatch.setattr(tools, "DB_FILE", tmp_path / "health_log.db")
    events = []
    responses = iter(
        [
            _fake_response(
                tool_calls=[
                    _fake_tool_call("calculate_bmi", {"weight_kg": 70, "height_cm": 175})
                ]
            ),
            _fake_response("BMI Anda 22.86."),
        ]
    )
    monkeypatch.setattr(brain, "chat", lambda **_: next(responses))

    reply = brain.run_turn(
        [],
        "Hitung BMI",
        on_tool_call=lambda name, args: events.append(("call", name, args)),
        on_tool_result=lambda name, args, result: events.append(("result", name, args, result)),
    )

    assert "22.86" in reply
    assert len(events) == 2
    assert events[0] == ("call", "calculate_bmi", {"weight_kg": 70, "height_cm": 175})
    assert events[1][0] == "result"
    assert events[1][1] == "calculate_bmi"
    assert "22.86" in events[1][3]


def test_extract_gesture_and_clean_reply_strips_all_tags_and_validates_name():
    assert brain.extract_gesture_and_clean_reply(
        "[gesture:explain] Kepala pusing saat kurang tidur.\n\n[gesture:calm] Istirahat ya."
    ) == ("explain", "Kepala pusing saat kurang tidur.\n\nIstirahat ya.")
    assert brain.extract_gesture_and_clean_reply("[GESTURE:Wave] Halo Baymax!") == (
        "wave",
        "Halo Baymax!",
    )
    assert brain.extract_gesture_and_clean_reply("[gesture:dance] Halo!") == (None, "Halo!")
    assert brain.extract_gesture_and_clean_reply("Halo tanpa tag.") == (None, "Halo tanpa tag.")


def test_run_turn_supports_extra_tools_with_ephemeral_images_and_strips_gestures(monkeypatch):
    captured_calls = []
    responses = iter(
        [
            _fake_response(
                tool_calls=[_fake_tool_call("inspect_camera", {"reason": "check red skin"})]
            ),
            _fake_response(
                "[gesture:explain] Terlihat kemerahan ringan. Sebaiknya periksa ke dokter. [gesture:calm]"
            ),
        ]
    )

    def fake_chat(**kwargs):
        captured_calls.append(
            {
                "messages": [dict(m) for m in kwargs["messages"]],
                "options": dict(kwargs.get("options", {})),
                "tool_names": [fn.__name__ for fn in kwargs.get("tools", [])],
            }
        )
        return next(responses)

    monkeypatch.setattr(brain, "chat", fake_chat)

    def fake_camera(reason: str = ""):
        return brain.ToolResultWithImages("Snapshot captured.", (b"\xff\xd8snap",))

    gestures_seen = []
    tool_results_seen = []
    history: list[dict] = []
    reply = brain.run_turn(
        history,
        "Coba lihat tanganku yang merah ini",
        extra_tools={"inspect_camera": fake_camera},
        on_tool_result=lambda name, args, res: tool_results_seen.append((name, res)),
        on_gesture=gestures_seen.append,
    )

    assert reply == "Terlihat kemerahan ringan. Sebaiknya periksa ke dokter."
    assert gestures_seen == ["explain"]
    assert tool_results_seen == [("inspect_camera", "Snapshot captured.")]
    assert "inspect_camera" in captured_calls[0]["tool_names"]
    assert "inspect_camera" not in brain.TOOL_REGISTRY
    # Preserve Gemma-4 default sampling (no low-temperature override that stalls tool parsing).
    assert captured_calls[0]["options"] == {"num_ctx": 4096}
    # Round 2 carries the ephemeral snapshot image, but persistent history never stores bytes or tags.
    assert any(m.get("images") == [b"\xff\xd8snap"] for m in captured_calls[1]["messages"])
    assert history == [
        {"role": "user", "content": "Coba lihat tanganku yang merah ini"},
        {"role": "assistant", "content": "Terlihat kemerahan ringan. Sebaiknya periksa ke dokter."},
    ]
    assert all("images" not in msg for msg in history)


def test_system_prompt_enforces_honesty_free_qa_and_expert_referral():
    prompt_lower = brain.SYSTEM_PROMPT.lower()
    assert "tidak yakin" in prompt_lower or "tidak tahu" in prompt_lower
    assert "mengarang" in prompt_lower or "halusinasi" in prompt_lower
    assert "dokter" in prompt_lower or "tenaga medis" in prompt_lower
    assert "[gesture:" in prompt_lower
    assert "calculate_bmi" in brain.SYSTEM_PROMPT
    assert "log_health_note" in brain.SYSTEM_PROMPT
    assert "get_recent_health_logs" in brain.SYSTEM_PROMPT
    assert "kontraksi" in prompt_lower or "i am" in prompt_lower
    assert "emoji" in prompt_lower


def test_enforce_baymax_speech_style_expands_en_contractions_and_strips_emojis():
    out_en = brain.enforce_baymax_speech_style(
        "I'm Baymax 😊. I can't diagnose you, so it's best you don't ignore symptoms.",
        language="en",
    )
    assert "I am Baymax" in out_en
    assert "cannot" in out_en
    assert "it is" in out_en
    assert "do not" in out_en
    assert "😊" not in out_en
    assert "'" not in out_en

    out_id = brain.enforce_baymax_speech_style(
        "- Minum air putih cukup 💧\n- Istirahat sejenak.",
        language="id",
    )
    assert "💧" not in out_id
    assert not out_id.startswith("-")


def test_run_turn_injects_grounded_rag_context_ephemerally(monkeypatch):
    from baymax.rag import MedicalRAG

    captured = []

    def fake_chat(**kwargs):
        captured.append([dict(m) for m in kwargs["messages"]])
        return _fake_response("[gesture:explain] I am unable to diagnose, please rest and consult a doctor.")

    monkeypatch.setattr(brain, "chat", fake_chat)

    history: list[dict] = []
    rag = MedicalRAG()
    reply = brain.run_turn(history, "Why do I get a tension headache from lack of sleep?", rag=rag)
    assert "doctor" in reply.lower()
    # RAG reference must be merged into single primary system message (Gemma-4 template safe)
    system_msgs = [m for m in captured[0] if m["role"] == "system"]
    assert len(system_msgs) == 1
    assert "MedlinePlus" in system_msgs[0]["content"]
    # RAG reference must stay ephemeral and never pollute persistent chat history
    assert len(history) == 2
    assert all("MedlinePlus" not in m["content"] for m in history)