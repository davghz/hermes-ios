#!/var/jb/usr/bin/python3
"""Fix Hermes' TUI rendering in narrow mobile terminals.

Hermes measures the terminal before a real prompt_toolkit Application exists.
``prompt_toolkit.application.get_app()`` returns a **DummyApplication** in that
state, and its output is hardcoded to 80x24 — it is not the real terminal.
On an iPhone the viewport is ~50 columns, so Hermes rendered an 80-column UI
inside a 50-column window:

  - banners and section rules overflow the right edge
  - prose wraps mid-word ("image_gen, kanban, memory," at column 44)
  - the prompt area redraws over itself, showing a repeated glyph ("❯ ❯ ❯")

``os.get_terminal_size()`` reports the truth (and 0 when the pty has not been
resized yet), so the fix is to distrust DummyApplication, prefer the kernel,
and assume a narrow viewport when even the kernel has no answer.

This script is idempotent and safe to re-run after a Hermes upgrade.

Usage:
    python scripts/fix_tui_width.py [--site-packages PATH]
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

DEFAULT_SP = "/var/jb/var/mobile/hermes/venv/lib/python3.15/site-packages"

# --- 1. cli.py: _get_tui_terminal_width ------------------------------------
OLD_WIDTH = '''        try:
            from prompt_toolkit.application import get_app
            return get_app().output.get_size().columns
        except Exception:
            return shutil.get_terminal_size(default).columns'''

NEW_WIDTH = '''        width = 0
        try:
            from prompt_toolkit.application import get_app
            from prompt_toolkit.application.dummy import DummyApplication
            app = get_app()
            # Outside a running Application, prompt_toolkit returns a
            # DummyApplication whose output is a hardcoded 80x24 — not the
            # real terminal. Trusting it is how a ~50-column phone viewport
            # gets rendered for 80 columns.
            if not isinstance(app, DummyApplication):
                width = app.output.get_size().columns
        except Exception:
            pass
        if not width or width < 20:
            try:
                width = os.get_terminal_size().columns
            except (OSError, ValueError):
                width = 0
        if not width or width < 20:
            # Assume a narrow mobile viewport: 50 cols matches an ~11pt
            # monospace grid on a 393pt-wide iPhone. Content that fits 50 also
            # fits any wider terminal with room to spare.
            width = 50
        return width'''

# --- 2. cli.py: ChatConsole.print ------------------------------------------
OLD_CONSOLE = '''        self._inner.width = shutil.get_terminal_size((80, 24)).columns'''

NEW_CONSOLE = '''        # Guard against a terminal reporting an unset/zero width, which would
        # otherwise let Rich fall back to 80 columns inside a ~50-column
        # mobile viewport and overflow every panel.
        try:
            cols = shutil.get_terminal_size((80, 24)).columns
        except Exception:
            cols = 0
        self._inner.width = cols if cols and cols >= 20 else 50'''

# --- 3. banner.py: logo threshold ------------------------------------------
OLD_BANNER = '''    term_width = shutil.get_terminal_size().columns
    if term_width >= 95:'''

NEW_BANNER = '''    term_width = shutil.get_terminal_size().columns
    # A terminal that reports an unset width makes shutil fall back to 80,
    # which overflows narrow mobile viewports (the logo alone is ~60 cols).
    if not term_width or term_width < 20:
        term_width = 50
    if term_width >= 95:'''


def patch(path: Path, old: str, new: str, label: str) -> bool:
    if not path.exists():
        print(f"  ! missing {path}")
        return False
    text = path.read_text(encoding="utf-8")
    if new in text:
        print(f"  = {label}: already patched")
        return False
    if old not in text:
        print(f"  ! {label}: anchor not found (Hermes version changed?)")
        return False
    path.write_text(text.replace(old, new, 1), encoding="utf-8")
    print(f"  + {label}")
    return True


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--site-packages", default=DEFAULT_SP)
    args = ap.parse_args()
    sp = Path(args.site_packages)

    print(f"Patching TUI width handling in {sp}")
    changed = False
    changed |= patch(sp / "cli.py", OLD_WIDTH, NEW_WIDTH, "cli.py: _get_tui_terminal_width")
    changed |= patch(sp / "cli.py", OLD_CONSOLE, NEW_CONSOLE, "cli.py: ChatConsole.print")
    changed |= patch(sp / "hermes_cli" / "banner.py", OLD_BANNER, NEW_BANNER,
                     "banner.py: narrow-viewport logo threshold")

    # Sanity check: the module must still parse.
    import ast
    for rel in ("cli.py", "hermes_cli/banner.py"):
        try:
            ast.parse((sp / rel).read_text(encoding="utf-8"))
        except SyntaxError as exc:
            print(f"  ! {rel} no longer parses: {exc}")
            return 1

    print("Done." if not changed else "Patched. Restart Hermes for the change to take effect.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
