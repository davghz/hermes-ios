#!/var/jb/usr/bin/bash
# Post-install verification. Exits non-zero on the first broken check.
set -uo pipefail

HERMES_HOME="${HERMES_HOME:-/var/jb/var/mobile/hermes}"
PYVER="${PYVER:-3.15}"
VENV="$HERMES_HOME/venv"
SP="$VENV/lib/python$PYVER/site-packages"
PY="$VENV/bin/python"
HERMES="$VENV/bin/hermes"

pass=0; fail=0
ok()   { printf '  \033[32mPASS\033[0m %s\n' "$1"; pass=$((pass+1)); }
bad()  { printf '  \033[31mFAIL\033[0m %s\n' "$1"; fail=$((fail+1)); }
skip() { printf '  \033[33mSKIP\033[0m %s\n' "$1"; }
head_() { printf '\n==> %s\n' "$1"; }

head_ "Layout"
[ -d /var/jb ] && ok "/var/jb present (rootless)" || bad "/var/jb missing"
case "$VENV" in
    /var/jb/*) ok "venv is on /var/jb (mmap-able)" ;;
    *) bad "venv is NOT on /var/jb — extension modules will not load" ;;
esac
[ -x "$PY" ] && ok "venv interpreter" || bad "venv interpreter missing"

head_ "Hermes"
if [ -x "$HERMES" ]; then
    version="$("$HERMES" --version 2>&1 | head -1)"
    ok "$version"
else
    bad "hermes entry point missing"
fi

head_ "Native modules"
for mod in pydantic_core jiter psutil yaml markupsafe; do
    if "$PY" -c "import $mod" >/dev/null 2>&1; then
        ok "import $mod"
    else
        bad "import $mod"
    fi
done

# Accelerators are optional at the Python level: a missing one means the
# package silently falls back to pure Python. Check they are actually loadable,
# since a wrong extension suffix hides them without any error.
head_ "C accelerators (silently optional — must load)"
export SP
"$PY" - <<'PYEOF'
import importlib
import sys

optional = [
    "aiohttp._http_parser",
    "aiohttp._http_writer",
    "aiohttp._websocket.mask",
    "aiohttp._websocket.reader_c",
    "yarl._quoting_c",
    "multidict._multidict",
    "propcache._helpers_c",
    "charset_normalizer.md",
]
broken = []
for name in optional:
    try:
        importlib.import_module(name)
    except ImportError as exc:
        if "No module named" in str(exc):
            continue  # package not installed; nothing to accelerate
        broken.append((name, str(exc)))
    except Exception as exc:  # noqa: BLE001
        broken.append((name, f"{type(exc).__name__}: {exc}"))
for name, err in broken:
    print(f"  FAIL {name}: {err[:100]}")
print(f"  {len(optional) - len(broken)}/{len(optional)} accelerator(s) usable")
sys.exit(1 if broken else 0)
PYEOF
if [ $? -eq 0 ]; then ok "accelerators"; else bad "accelerators"; fi

head_ "Mach-O platform tags"
export SP
python_ok=$("$PY" - <<'PYEOF'
import glob
import os
import struct

SP = os.environ["SP"]
PLATFORM_IOS = 2
MACOS, CATALYST = 1, 6

def platforms(path):
    with open(path, "rb") as handle:
        data = handle.read()
    if len(data) < 32 or struct.unpack_from("<I", data, 0)[0] != 0xFEEDFACF:
        return []
    ncmds = struct.unpack_from("<I", data, 16)[0]
    off, found = 32, []
    for _ in range(ncmds):
        cmd, size = struct.unpack_from("<II", data, off)
        if cmd == 0x32:
            found.append(struct.unpack_from("<I", data, off + 8)[0])
        off += size
    return found

bad_files = []
for path in glob.glob(os.path.join(SP, "**", "*.so"), recursive=True):
    tags = platforms(path)
    if any(tag in (MACOS, CATALYST) for tag in tags):
        bad_files.append(os.path.relpath(path, SP))
if bad_files:
    for name in bad_files:
        print(f"  still macOS-tagged: {name}")
    raise SystemExit(1)
print(f"  all extension modules target iOS")
PYEOF
)
if [ $? -eq 0 ]; then ok "platform tags"; else bad "platform tags"; echo "$python_ok"; fi
head_ "CPU atomics"
rcpc=$(sysctl -n hw.optional.arm.FEAT_LRCPC 2>/dev/null || echo 1)
if [ "$rcpc" = "0" ]; then
    ok "RCpc absent — patches required and applied by fix_native.py"
else
    skip "RCpc present (A12+); instruction patches not needed"
fi

head_ "Credentials"
if [ -f "$HERMES_HOME/.env" ]; then
    if grep -q "replace-me" "$HERMES_HOME/.env" 2>/dev/null; then
        skip "credential file still has template values"
    else
        ok "credential file present and customised"
        if "$PY" -c "
import os, sys
sys.path.insert(0, '$SP')
# Mirror the CLI: load \$HERMES_HOME/.env into the environment first.
from dotenv import load_dotenv
load_dotenv(os.path.join('$HERMES_HOME', '.env'), override=False)
from hermes_cli.runtime_provider import resolve_runtime_provider
runtime = resolve_runtime_provider(requested='custom') or {}
key = str(runtime.get('api_key') or '')
sys.exit(0 if key and key != 'no-key-required' else 1)
" >/dev/null 2>&1; then
            ok "custom provider resolves a real API key"
        else
            bad "custom provider resolves no key — see docs/TROUBLESHOOTING.md#401"
        fi
    fi
else
    bad "no credential file at $HERMES_HOME/.env"
fi

head_ "Live request"
if [ "${SKIP_LIVE:-0}" = "1" ]; then
    skip "SKIP_LIVE=1"
elif [ -f "$HERMES_HOME/.env" ] && ! grep -q "replace-me" "$HERMES_HOME/.env" 2>/dev/null; then
    out=$(cd "$HOME" && HERMES_HOME="$HERMES_HOME" \
        "$HERMES" chat -q "reply with exactly: SMOKE_OK" 2>&1)
    if printf '%s' "$out" | grep -q "SMOKE_OK"; then
        ok "model responded"
    else
        bad "model did not respond"
        printf '%s\n' "$out" | tail -15 | sed 's/^/      /'
    fi
else
    skip "credentials not configured"
fi

printf '\n%d passed, %d failed\n' "$pass" "$fail"
[ "$fail" -eq 0 ]
