"""Generate deterministic royalty-free Foley SFX WAV files for Baymax."""

from pathlib import Path
from baymax.sfx import DEFAULT_SFX_DIR, generate_all_sfx_assets


def main() -> None:
    written = generate_all_sfx_assets(DEFAULT_SFX_DIR)
    for name, path in written.items():
        print(f"Generated {name}: {Path(path)}")


if __name__ == "__main__":
    main()
