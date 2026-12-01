#!/var/jb/usr/bin/python3
"""Stop Hermes from restarting a turn that already exhausted its budget.

The bug: when a turn ends because it hit the iteration cap, and a user message
was queued (an interrupt or /steer), the CLI re-queues that message as a
brand-new turn. A new turn gets a fresh iteration budget, so the whole 90-call
run starts again. On a task that cannot succeed this loops until the user kills
the process.

Observed on this device: three consecutive `max_iterations_reached(90/90)`
turns, 431 API calls, five hours, and a TUI too saturated to accept input.

The fix: if the turn ended by exhausting its budget, do not auto-continue.
Notify the user, keep their message queued for an explicit Enter, and let them
decide.

Idempotent and safe to re-run after a Hermes upgrade.

Usage:
    python fix_loop_guard.py [--site-packages PATH]
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

DEFAULT_SP = "/var/jb/var/mobile/hermes/venv/lib/python3.15/site-packages"

OLD = '''            # Re-queue the interrupt message (and any that arrived while we were
            # processing the first) as the next prompt for process_loop.
            # Only reached when busy_input_mode == "interrupt" (the default).
            # In "queue" mode Enter routes directly to _pending_input so this
            # block is never hit.
            if pending_message and hasattr(self, '_pending_input'):
                all_parts = [pending_message]
                while not self._interrupt_queue.empty():
                    try:
                        extra = self._interrupt_queue.get_nowait()
                        if extra:
                            all_parts.append(extra)
                    except queue.Empty:
                        break
                combined = "\\n".join(all_parts)
                n = len(all_parts)
                preview = combined[:50] + ("..." if len(combined) > 50 else "")
                if n > 1:
                    print(f"\\n⚡ Sending {n} messages after interrupt: '{preview}'")
                else:
                    print(f"\\n⚡ Sending after interrupt: '{preview}'")
                self._pending_input.put(combined)'''

NEW = '''            # Re-queue the interrupt message (and any that arrived while we were
            # processing the first) as the next prompt for process_loop.
            # Only reached when busy_input_mode == "interrupt" (the default).
            # In "queue" mode Enter routes directly to _pending_input so this
            # block is never hit.
            #
            # Guard against the runaway loop: a /steer or interrupt that arrived
            # while the turn was already doomed gets re-queued as a fresh user
            # turn, which resets the iteration budget to full and starts a new
            # 90-call run. Observed as three consecutive
            # max_iterations_reached(90/90) turns and 431 API calls over five
            # hours on a task that could not succeed. If the run ended by
            # exhausting its budget, do NOT auto-continue; the user decides.
            _budget_exhausted = (
                isinstance(result, dict)
                and not result.get("completed")
                and not result.get("interrupted")
                and str(result.get("turn_exit_reason", "")).startswith("max_iterations_reached")
            )
            if pending_message and hasattr(self, '_pending_input'):
                if _budget_exhausted:
                    _dropped = [pending_message]
                    while not self._interrupt_queue.empty():
                        try:
                            _extra = self._interrupt_queue.get_nowait()
                            if _extra:
                                _dropped.append(_extra)
                        except queue.Empty:
                            break
                    _cprint(
                        f"\\n{_DIM}⚠ Iteration budget was exhausted, so "
                        f"{len(_dropped)} queued message(s) were not auto-sent."
                        f"\\n  Your input was kept — press Enter to send it, or "
                        f"run /reset to start clean.{_RST}"
                    )
                    self._pending_input.put("\\n".join(_dropped))
                else:
                    all_parts = [pending_message]
                    while not self._interrupt_queue.empty():
                        try:
                            extra = self._interrupt_queue.get_nowait()
                            if extra:
                                all_parts.append(extra)
                        except queue.Empty:
                            break
                    combined = "\\n".join(all_parts)
                    n = len(all_parts)
                    preview = combined[:50] + ("..." if len(combined) > 50 else "")
                    if n > 1:
                        print(f"\\n⚡ Sending {n} messages after interrupt: '{preview}'")
                    else:
                        print(f"\\n⚡ Sending after interrupt: '{preview}'")
                    self._pending_input.put(combined)'''


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--site-packages", default=DEFAULT_SP)
    args = parser.parse_args()

    path = Path(args.site_packages) / "cli.py"
    print(f"Patching loop guard in {path}")
    if not path.exists():
        print(f"  ! missing {path}")
        return 1

    text = path.read_text(encoding="utf-8")
    if NEW in text:
        print("  = loop guard: already patched")
        return 0
    if OLD not in text:
        print("  ! anchor not found (Hermes version changed?)")
        return 1

    path.write_text(text.replace(OLD, NEW, 1), encoding="utf-8")
    print("  + loop guard applied")

    import ast
    try:
        ast.parse(path.read_text(encoding="utf-8"))
    except SyntaxError as exc:
        print(f"  ! cli.py no longer parses: {exc}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
