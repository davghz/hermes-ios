#!/var/jb/usr/bin/python3
"""Replace the U+276F prompt glyph with ASCII for terminals that mis-measure it.

The t3rm terminal on iOS renders `❯` (U+276F) with a wider glyph than
prompt_toolkit assumes (1 cell), so every repaint lands at the wrong column and
the prompt smears: `❯ ❯ ❯ what'❯ what❯ wha_`. Replacing it with `>` keeps the
prompt to a single cell the terminal actually honours.

Implemented as a user skin rather than a code patch, so it survives a Hermes
upgrade and is reversible in config.yaml.

Idempotent.
"""
from __future__ import annotations

import argparse
import os
import re
import sys
from pathlib import Path

DEFAULT_HOME = "/var/jb/var/mobile/hermes"

SKIN = """name: iphone
description: iPhone-safe skin — ASCII prompt for terminals with unreliable glyph metrics
branding:
  prompt_symbol: ">"
"""


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--hermes-home", default=os.environ.get("HERMES_HOME", DEFAULT_HOME))
    args = ap.parse_args()
    home = Path(args.hermes_home)

    skins = home / "skins"
    skins.mkdir(parents=True, exist_ok=True)
    skin_path = skins / "iphone.yaml"
    if skin_path.exists() and "prompt_symbol" in skin_path.read_text():
        print(f"  = skin already present: {skin_path}")
    else:
        skin_path.write_text(SKIN, encoding="utf-8")
        print(f"  + wrote {skin_path}")

    cfg_path = home / "config.yaml"
    if not cfg_path.exists():
        print(f"  ! no config at {cfg_path}")
        return 1
    text = cfg_path.read_text(encoding="utf-8")
    if re.search(r"(?m)^  skin: iphone$", text):
        print("  = config already selects the iphone skin")
        return 0
    new = re.sub(r"(?m)^  skin: .*$", "  skin: iphone", text, count=1)
    if new == text:
        print("  ! no display.skin line found in config")
        return 1
    cfg_path.write_text(new, encoding="utf-8")
    print("  + config.yaml: display.skin -> iphone")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
