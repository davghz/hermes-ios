#!/var/jb/usr/bin/python3
"""Drive a multi-turn Hermes session in a pty and count prompts rendered.

The bug in the screenshots: the prompt accumulates — one, then three, then
nine — as turns go by. A correct TUI repaints in place, so the final screen
must contain the prompt exactly once.
"""
import fcntl
import os
import pty
import select
import struct
import sys
import termios
import time

COLS = 54
ROWS = 40
HOME = os.environ.get("HERMES_HOME", "/var/jb/var/mobile/hermes")

sys.path.insert(0, f"{HOME}/venv/lib/python3.15/site-packages")
import pyte  # noqa: E402

screen = pyte.Screen(COLS, ROWS)
stream = pyte.Stream(screen)

pid, fd = pty.fork()
if pid == 0:
    os.environ.update({
        "TERM": "xterm-256color",
        "HOME": "/var/mobile",
        "HERMES_HOME": HOME,
        "PATH": "/var/mobile/.local/bin:/var/jb/usr/local/bin:/var/jb/usr/bin",
    })
    os.execvpe("/var/jb/usr/bin/bash",
               ["bash", "-lc", "exec /var/jb/var/mobile/hermes/venv/bin/hermes"],
               os.environ)

fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", ROWS, COLS, 0, 0))


def pump(seconds: float) -> None:
    end = time.time() + seconds
    while time.time() < end:
        r, _, _ = select.select([fd], [], [], 0.3)
        if not r:
            continue
        try:
            chunk = os.read(fd, 65536)
        except OSError:
            return
        if not chunk:
            return
        stream.feed(chunk.decode("utf-8", "replace"))


def prompt_count() -> int:
    # Count rows whose visible content is only the prompt, not stray > chars.
    # "gt;" appears in Hermes' own output text, so match the prompt cell pattern.
    return sum(1 for row in screen.display
               if row.strip() in (">", "> ", "❯", "❯ "))


pump(18)                       # let it boot to the prompt
print(f"after boot:      {prompt_count()} prompt glyph(s)")

for turn in range(1, 4):
    os.write(fd, b"say hi\n")
    pump(16)
    print(f"after turn {turn}:    {prompt_count()} prompt glyph(s)")

print("--- rows containing > ---")
for i, row in enumerate(screen.display):
    if ">" in row:
        print(f"  [{i:2d}] {row.rstrip()!r}")

try:
    os.kill(pid, 9)
except OSError:
    pass
