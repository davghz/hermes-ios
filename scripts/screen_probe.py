#!/var/jb/usr/bin/python3
"""Render Hermes' TUI through a real terminal emulator and report overflow.

Requires pyte:  "$HERMES_HOME/venv/bin/pip" install pyte

Usage:  python scripts/screen_probe.py [COLS] [ROWS] [SETTLE_SECONDS]

Stripping ANSI from a prompt_toolkit app destroys cursor addressing and
produces bogus "wrapped" lines. pyte models the screen the way the phone's
terminal actually does, so what it shows is what a user would see.
"""
import fcntl
import os
import pty
import select
import struct
import sys
import termios
import time

COLS = int(sys.argv[1]) if len(sys.argv) > 1 else 48
ROWS = int(sys.argv[2]) if len(sys.argv) > 2 else 40
SETTLE = float(sys.argv[3]) if len(sys.argv) > 3 else 12.0

sys.path.insert(0, "/var/jb/var/mobile/hermes/venv/lib/python3.15/site-packages")
import pyte  # noqa: E402

screen = pyte.Screen(COLS, ROWS)
stream = pyte.Stream(screen)

pid, fd = pty.fork()
if pid == 0:
    os.environ.update({
        "TERM": "xterm-256color",
        "HOME": "/var/mobile",
        "HERMES_HOME": os.environ.get("HERMES_HOME", "/var/jb/var/mobile/hermes"),
        "PATH": "/var/mobile/.local/bin:/var/jb/usr/bin",
    })
    os.execvpe(
        "/var/jb/usr/bin/bash",
        ["bash", "-lc",
         "exec /var/jb/var/mobile/hermes/venv/bin/hermes"],
        os.environ,
    )

fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", ROWS, COLS, 0, 0))

sent_setup = False
deadline = time.time() + SETTLE
while time.time() < deadline:
    r, _, _ = select.select([fd], [], [], 0.3)
    if not r:
        continue
    try:
        data = os.read(fd, 65536)
    except OSError:
        break
    if not data:
        break
    stream.feed(data.decode("utf-8", "replace"))
    if not sent_setup and "Install now?" in "".join(screen.display):
        os.write(fd, b"n\n")
        sent_setup = True

try:
    os.kill(pid, 9)
except OSError:
    pass

print(f"=== pyte screen after {SETTLE:.0f}s at {COLS}x{ROWS}")
overflow = 0
for row in screen.display:
    if row.strip():
        if len(row.rstrip()) > COLS:
            overflow += 1
        print(f"|{row.rstrip()}")
print(f"=== rows wider than {COLS}: {overflow}")
