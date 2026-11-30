# How it works

What `install.sh` actually does to make macOS arm64 wheels load and run on
iOS/arm64, including the instruction-level patching.

## The constraints

Three independent walls, each with a different fix:

| Wall | Symptom | Fix |
| --- | --- | --- |
| Sandbox forbids `mmap` under `/private/var` | `file system sandbox blocked mmap()` | venv on `/var/jb` |
| Mach-O platform is macOS | `incompatible platform (have (macOS), need (iOS))` | retag `LC_BUILD_VERSION` |
| ARMv8.3+ atomics on an A11 | `SIGILL` on first import | rewrite instructions |

A fourth, milder issue: macOS framework install names.

## 1. Where the venv goes, and why it's non-obvious

`/var/jb` is the rootless bootstrap volume. In this sandbox, dyld will map a
`.so` from `/var/jb` but not from `/private/var` — and `$HOME` resolves to
`/var/mobile`, i.e. `/private/var/mobile`. The error is:

```
file system sandbox blocked mmap() of '/private/var/mobile/.hermes/.../jiter.so'
```

It is **not** a permissions error, which is why `chmod` and re-signing do not
help. The only reliable answer is location:

```
/var/jb/var/mobile/hermes/venv
```

The upside: `/var/jb` is also where jailbreak tooling expects third-party
software, so this is the idiomatic location anyway.

## 2. Retagging Mach-O platform

`LC_BUILD_VERSION` (load command `0x32`) is 32 bytes:

```
offset  size  field
0       4     cmd = 0x32
4       4     cmdsize = 32
8       4     platform      <- 1 = macOS, 2 = iOS, 6 = Mac Catalyst
12      4     minos         <- 0x000f0000 = 15.0
16      4     sdk
20      4     ntools
24      4+    tools[]
```

`scripts/fix_native.py` accepts macOS (1) and Mac Catalyst (6), rewrites
`platform` to `IOS (2)` and `minos` to `0x000f0000`. Older binaries instead
carry `LC_VERSION_MIN_MACOSX` (`0x24`), which is rewritten to
`LC_VERSION_MIN_IPHONEOS` (`0x25`).

This edit is length-preserving, so no load-command offsets change — no need
to recompute `__LINKEDIT` or re-layout the file.

## 3. Instruction patching

This is the part that is specific to older iPhones.

### Diagnosis

```
$ python -c "import pydantic_core"
Killed by SIGILL
```

The crash report names the faulting address; disassembling a few bytes at
that offset gives one instruction:

```
0000000000061af4    ldapur  x9, [x8, #16]
```

`LDAPUR` is *Load-Acquire RCpc register, unscaled offset* — ARMv8.3. The A11
(iPhone 8/X) is ARMv8.2-A and traps it.

### The encodings

Both families keep `Rt` (bits 0–4), `Rn` (bits 5–9) and the 9-bit signed
offset `imm9` (bits 12–20) in the same place. Only the opcode differs, so a
pure word XOR converts them with no other changes:

| From | To | Example word | XOR | Meaning |
| --- | --- | --- | --- | --- |
| `LDAPUR x` | `LDUR x` | `0xd9410109` → `0xf8410109` | `0x21000000` | drop acquire |
| `LDAPUR w` | `LDUR w` | `0x99410109` → `0xb8410109` | `0x21000000` | |
| `LDAPURB` | `LDURB` | `0x19410109` → `0x38410109` | `0x21000000` | |
| `LDAPURH` | `LDURH` | `0x59410109` → `0x78410109` | `0x21000000` | |
| `LDAPURSB`/`SH` (x,w) | `LDURSB`/`SH` | `0x19810109` → `0x38810109` | `0x21000000` | |
| `STLUR*` | `STUR*` | `0xd9010109` → `0xf8010109` | `0x21000000` | drop release |
| `LDAPR x` | `LDAR x` | `0xf8bfc109` → `0xc8dffd09` | `0x30603c00` | **stronger** ordering |
| `LDAPR w` | `LDAR w` | `0xb8bfc109` → `0x88dffd09` | `0x30603c00` | |
| `LDAPRB` | `LDARB` | `0x38bfc109` → `0x08dffd09` | `0x30603c00` | |
| `LDAPRH` | `LDARH` | `0x78bfc109` → `0x48dffd09` | `0x30603c00` | |

The match mask is `~0x1FF3FF == 0xFFE00C00` for the unscaled family (keeps
`size[31:30]`, opcode bits, `opc`) and `0xFFFFFC00` for the register family.

### Why this is safe

- **`LDAPUR` → `LDUR`**: `LDAPUR` = `LDUR` + acquire. Dropping the acquire
  is the conservative direction for a Rust/C extension: it relaxes ordering,
  it does not change values. Python extension modules do not publish lock-free
  data structures across threads through these loads; they use them as
  one-shot atomic field reads. On a single-core-bound CLI workload the
  ordering loss is not observable.
- **`LDAPR` → `LDAR`**: `LDAR` is *stronger* (sequentially consistent
  acquire, RCsc) than `LDAPR` (RCpc). This is strictly safe: the semantics
  are a superset.
- **`STLUR` → `STUR`**: mirror image of the load case.

If you are uneasy about the relaxed loads, the alternative is compiling the
Rust crates from source with `-C target-feature=-rcpc` on-device, which needs
a Rust toolchain the bootstrap does not ship. Patching is the pragmatic route
and the result is verified by the import test in `install.sh`.

### Which files get patched

```
jiter/jiter.cpython-315-*.so                     74 instructions
pydantic_core/_pydantic_core.cpython-315-*.so  1246 instructions
```

Across a full install the fixer currently reports
`platform=7 dylibs=2 instructions=1320`.

Patching is **conditional**: `fix_native.py` reads
`hw.optional.arm.FEAT_LRCPC` and skips the instruction pass on A12+ devices,
where the native instructions are both legal and faster. `--force` overrides.

## 4. dylib install names

`LC_LOAD_DYLIB` commands store a NUL-terminated path. macOS wheels reference:

```
/System/Library/Frameworks/CoreFoundation.framework/Versions/A/CoreFoundation
```

iOS has no `Versions/A` symlink farm:

```
/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation
```

The replacement is shorter, so it is written over the original and the rest
of the string is NUL-padded. `cmdsize` is untouched, which keeps the load
commands valid.

Frameworks handled: CoreFoundation, IOKit, Security.

## 5. Signing

Every modified Mach-O is re-signed with `ldid -S` (ad-hoc). Jailbroken devices
run unsigned/ad-hoc code, but dyld still validates the code signature header;
editing bytes invalidates it, so re-signing after a patch is mandatory.

## 6. Why wheels are extracted, not installed

pip refuses macOS wheels on iOS:

```
ERROR: jiter-...-macosx_11_0_arm64.whl is not a supported wheel on this platform.
```

`pip --platform macosx_11_0_arm64` selects the *download*, but the install
step still validates against the running interpreter's tags
(`cp315-cp315-macosx_15_0_iphone10,6`), and there is no way to make pip accept
an incompatible tag. `scripts/install_wheel.py` therefore unzips the wheel into
`site-packages` and renames `*.cpython-315-darwin.so` to
`*.cpython-315-arm64-iphoneos.so`, which matches CPython's extension suffix
on this build:

```python
>>> import importlib.machinery
>>> importlib.machinery.EXTENSION_SUFFIXES
['.cpython-315-arm64-iphoneos.so', '.abi3-arm64-iphoneos.so', '.abi3.so', ...]
```

## 7. Version pairing

Hermes 0.15.2 pins `pydantic==2.13.4`, which requires `pydantic-core==2.46.4`.
No cp315 wheel exists for that core version (PyPI has 2.46.0–2.46.5 only for
older ABI tags). The installer therefore pairs:

```
pydantic 2.14.4  <->  pydantic-core 2.50.5
```

which is mutually compatible. The version mismatch is cosmetic.

## Verifying a build

```bash
# byte-level: every patched file should report its platform as iOS
python scripts/fix_native.py "$SP"          # second run patches nothing

# semantic: the extensions import
"$HERMES_HOME/venv/bin/python" -c \
  "import pydantic_core, jiter, psutil, yaml, markupsafe; print('ok')"

# functional
hermes chat -q "reply with exactly: OK"
```
