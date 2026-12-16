from baymax.brain import run_turn


def main() -> None:
    history: list[dict] = []
    think = False
    print("Baymax Fase 1 siap. Ketik '/think' untuk toggle penalaran, 'exit' untuk keluar.\n")

    try:
        while True:
            user_text = input("Kamu: ").strip()
            if not user_text:
                continue
            if user_text.lower() in {"exit", "quit"}:
                break
            if user_text.lower() == "/think":
                think = not think
                print(f"[Mode thinking: {'ON' if think else 'OFF'}]\n")
                continue

            reply = run_turn(history, user_text, think=think)
            print(f"Baymax: {reply}\n")
    except (KeyboardInterrupt, EOFError):
        print("\nKeluar dari Baymax.")


if __name__ == "__main__":
    main()