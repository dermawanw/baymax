import pytest
from baymax import cli
from baymax.vision import VisionError


def test_parse_cli_command_handles_windows_paths_and_quoted_spaces():
    assert cli.parse_cli_command(r"/image C:\Users\Mr.R\rash.jpg apa ini?") == (
        "image",
        r"C:\Users\Mr.R\rash.jpg",
        "apa ini?",
    )
    assert cli.parse_cli_command(
        r'/image "C:\Users\Mr.R\My Pictures\obat 1.png" ini obat apa?'
    ) == (
        "image",
        r"C:\Users\Mr.R\My Pictures\obat 1.png",
        "ini obat apa?",
    )
    assert cli.parse_cli_command("/image photo.jpg") == (
        "image",
        "photo.jpg",
        cli.DEFAULT_IMAGE_PROMPT,
    )
    with pytest.raises(ValueError):
        cli.parse_cli_command("/image")


def test_parse_cli_command_handles_look_think_exit_and_chat():
    assert cli.parse_cli_command("/look") == ("look", None, cli.DEFAULT_LOOK_PROMPT)
    assert cli.parse_cli_command("/look cek ruam ini") == ("look", None, "cek ruam ini")
    assert cli.parse_cli_command("/think") == ("think", None, "")
    assert cli.parse_cli_command("exit") == ("exit", None, "")
    assert cli.parse_cli_command("Halo Baymax") == ("chat", None, "Halo Baymax")


def test_cli_parse_args_camera_default_and_override():
    assert cli.parse_args([]).camera == 0
    assert cli.parse_args(["--camera", "2"]).camera == 2


def test_cli_main_sends_images_and_recovers_from_vision_errors(monkeypatch, capsys):
    inputs = iter([
        "/image sample.jpg cek ini",
        "/look lihat tangan saya",
        "/look gagal kamera",
        "exit",
    ])
    monkeypatch.setattr("builtins.input", lambda _: next(inputs))
    monkeypatch.setattr(cli, "load_image_bytes", lambda path: b"img:" + str(path).encode())

    cam_calls = []

    def fake_capture(camera_index=0):
        cam_calls.append(camera_index)
        if len(cam_calls) == 1:
            return b"cam-bytes"
        raise VisionError("kamera tidak tersedia")

    monkeypatch.setattr(cli, "capture_webcam_bytes", fake_capture)

    turns = []

    def fake_run_turn(history, user_text, *, think=False, images=None):
        turns.append((user_text, images, think))
        return "Siap."

    monkeypatch.setattr(cli, "run_turn", fake_run_turn)

    cli.main(["--camera", "1"])

    assert cam_calls == [1, 1]
    assert turns == [
        ("cek ini", [b"img:sample.jpg"], False),
        ("lihat tangan saya", [b"cam-bytes"], False),
    ]
    assert "kamera tidak tersedia" in capsys.readouterr().out


def test_parse_cli_command_edge_cases_quotes_and_prefixes():
    assert cli.parse_cli_command(r"/image 'C:\My Pics\a.jpg' cek ini") == (
        "image",
        r"C:\My Pics\a.jpg",
        "cek ini",
    )
    assert cli.parse_cli_command("/images foo.jpg") == ("chat", None, "/images foo.jpg")
    assert cli.parse_cli_command("/looking around") == ("chat", None, "/looking around")

    for bad_cmd in ['/image "C:\\unclosed.jpg', '/image ""', '/image "   "']:
        with pytest.raises(ValueError):
            cli.parse_cli_command(bad_cmd)


def test_cli_main_recovers_from_file_not_found_and_value_error(monkeypatch, capsys):
    inputs = iter([
        "/image",
        "/image missing.jpg cek",
        "Halo",
        "exit",
    ])
    monkeypatch.setattr("builtins.input", lambda _: next(inputs))

    def missing_loader(path):
        raise FileNotFoundError(f"File gambar tidak ditemukan: {path}")

    monkeypatch.setattr(cli, "load_image_bytes", missing_loader)

    turns = []

    def fake_run_turn(history, user_text, *, think=False, images=None):
        turns.append((user_text, images))
        return "Halo juga."

    monkeypatch.setattr(cli, "run_turn", fake_run_turn)

    cli.main([])

    assert turns == [("Halo", None)]
    out = capsys.readouterr().out
    assert "Format: /image" in out
    assert "missing.jpg" in out
