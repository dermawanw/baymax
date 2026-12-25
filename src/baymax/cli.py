import argparse
from baymax.brain import run_turn
from baymax.vision import VisionError, capture_webcam_bytes, load_image_bytes

DEFAULT_IMAGE_PROMPT = "Jelaskan apa yang terlihat pada gambar ini secara singkat dan hati-hati."
DEFAULT_LOOK_PROMPT = "Jelaskan apa yang terlihat di depan kamera secara singkat dan hati-hati."


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Baymax text CLI with optional on-demand vision")
    parser.add_argument(
        "--camera",
        type=int,
        default=0,
        help="Indeks kamera webcam untuk perintah /look (default: 0)",
    )
    return parser.parse_args(argv)


def parse_cli_command(raw: str) -> tuple[str, str | None, str]:
    text = raw.strip()
    lower = text.lower()
    if lower in {"exit", "quit"}:
        return "exit", None, ""
    if lower == "/think":
        return "think", None, ""
    if lower == "/look" or (lower.startswith("/look") and text[5:6].isspace()):
        prompt = text[5:].strip() or DEFAULT_LOOK_PROMPT
        return "look", None, prompt
    if lower == "/image" or (lower.startswith("/image") and text[6:7].isspace()):
        rest = text[6:].strip()
        if not rest:
            raise ValueError("Format: /image <path> [pertanyaan]")
        if rest[0] in {'"', "'"}:
            quote = rest[0]
            closing = rest.find(quote, 1)
            if closing == -1:
                raise ValueError("Tanda kutip pada path gambar belum ditutup.")
            path = rest[1:closing]
            prompt = rest[closing + 1 :].strip()
            if not path.strip():
                raise ValueError("Format: /image <path> [pertanyaan]")
        else:
            parts = rest.split(None, 1)
            path = parts[0]
            prompt = parts[1].strip() if len(parts) > 1 else ""
        return "image", path, prompt or DEFAULT_IMAGE_PROMPT
    return "chat", None, text


def main(argv: list[str] | None = None) -> None:
    args = parse_args(argv)
    history: list[dict] = []
    think = False
    print(
        "Baymax siap. Perintah: '/image <path> [pertanyaan]', '/look [pertanyaan]', "
        "'/think', atau 'exit' untuk keluar.\n"
    )

    try:
        while True:
            user_text = input("Kamu: ").strip()
            if not user_text:
                continue

            try:
                kind, image_path, prompt = parse_cli_command(user_text)
                if kind == "exit":
                    break
                if kind == "think":
                    think = not think
                    print(f"[Mode thinking: {'ON' if think else 'OFF'}]\n")
                    continue

                images: list[bytes] | None = None
                if kind == "image":
                    assert image_path is not None
                    images = [load_image_bytes(image_path)]
                elif kind == "look":
                    print(f"[Vision] Mengambil snapshot dari kamera {args.camera}...")
                    images = [capture_webcam_bytes(args.camera)]
            except (FileNotFoundError, ValueError, VisionError) as exc:
                print(f"[Error] {exc}\n")
                continue

            reply = run_turn(history, prompt, think=think, images=images)
            print(f"Baymax: {reply}\n")
    except (KeyboardInterrupt, EOFError):
        print("\nKeluar dari Baymax.")


if __name__ == "__main__":
    main()
