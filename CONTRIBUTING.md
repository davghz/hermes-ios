# Contributing / testing

## Test matrix

Changes to `scripts/fix_native.py` affect binary code generation. Test on the
oldest CPU you can reach.

| Device class | SoC | `FEAT_LRCPC` | Patch path exercised |
| --- | --- | --- | --- |
| iPhone 8 / X | A11 | 0 | instruction patching **required** |
| iPhone XS / 11 | A12/A13 | 1 | platform retag only |
| Apple silicon Mac (simulator-ish sanity) | — | 1 | retag only |

Report the device, `uname -a`, and `sysctl -n hw.optional.arm.FEAT_LRCPC`.

## Verifying a patch change

`fix_native.py` must be **byte-exact reproducible**. Check it against a known
good install:

```bash
# 1. fetch pristine wheels
mkdir -p /tmp/verify && cd /tmp/verify
pip download --no-deps --only-binary=:all: \
    --platform macosx_11_0_arm64 --python-version 315 \
    -d . 'jiter==0.19.0' 'pydantic_core==2.50.5'

# 2. extract and fix
python -c "import zipfile,glob;[zipfile.ZipFile(w).extractall('x') for w in glob.glob('*.whl')]"
python /path/to/scripts/fix_native.py x --force --verbose

# 3. compare with a working install
shasum -a 256 x/jiter/jiter.cpython-315-darwin.so \
  "$HERMES_HOME/venv/lib/python3.15/site-packages/jiter/jiter.cpython-315-darwin.so"
```

The two digests must match. If they do not, the instruction tables or masks in
`fix_native.py` changed behaviour — treat that as a breaking change and re-test
on an A11.

## Verifying a mask change

The tables key on a representative encoding plus a mask. To confirm a mask is
right, assemble variants that differ only in `Rt`, `Rn`, and `imm9`:

```asm
ldapur x9, [x8, #16]      ; 0xd9410109
ldapur x3, [x20, #-8]     ; 0xd95f8283
ldapur w5, [x2, #255]     ; 0x994ff045
```

All must match the same mask (`0xFFE00C00`) and map to their `LDUR` forms.
A mask that is too tight misses real instructions; too loose corrupts unrelated
ones. The full-install fixer reports `instructions=1320` — that count is a
useful regression signal.

## Style

- Python: standard library only, no new runtime dependencies in `scripts/`.
- Shell: `bash`, `set -euo pipefail`, no external tools beyond `git`, `curl`,
  `ldid`, `sysctl`, `awk`, `sed`.
- Every error message should name the fix, not just the failure.

## Never commit

- `.env`, `config.yaml`, or anything holding an API key
- Built wheels (`*.whl`) or sdists (`*.tar.gz`)
- A venv
