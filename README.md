# hermes-ios

Run [Hermes Agent](https://github.com/NousResearch/hermes-agent) natively on a
jailbroken iPhone/iPad running **iOS 15 or newer** — no Linux VM, no `iSH`, no
remote host. `hermes` runs as an ordinary CLI process on the device.

Tested on an **iPhone X (iPhone10,6, A11 Bionic), iOS 15.6.1**, rootless
Dopamine jailbreak, Procursus bootstrap, Python 3.15.

```
$ hermes chat -q "reply with exactly: OK"
    OK
```

## Quick start

```bash
git clone https://github.com/<you>/hermes-ios.git
cd hermes-ios
./install.sh
```

Then fill in credentials and run:

```bash
$EDITOR /var/jb/var/mobile/hermes/.env
$EDITOR /var/jb/var/mobile/hermes/config.yaml
hermes
```

Requirements: jailbroken **rootless** iOS 15+, `git`, `curl`, `ldid`, `bash`,
a Python matching your bootstrap (default `3.15`), ~500 MB on `/var/jb`.

## Why this repo exists

`pip install hermes-agent` does not work on iOS. Four separate problems block
it, and each needs a different fix.

### 1. dyld refuses to mmap modules outside `/var/jb`

Any `.so` on the data volume fails to import, even though it is readable:

```
ImportError: dlopen(...): file system sandbox blocked mmap() of '.../module.so'
```

That is a jailbreak sandbox policy on `/private/var` (which includes `$HOME`),
not a permissions issue. The venv therefore lives at

```
/var/jb/var/mobile/hermes/venv
```

`install.sh` refuses to install elsewhere and fails fast with this reason.

### 2. No iOS wheels exist for the native dependencies

PyPI has no `ios`/`iphoneos` wheels for `jiter`, `pydantic-core`, `psutil`,
`PyYAML`, `MarkupSafe`. The **macOS arm64** wheels are binary-compatible after
retagging `LC_BUILD_VERSION` from macOS (1) to iOS (2).

pip still refuses to *install* them, because the running interpreter's tag list
(`cp315-cp315-macosx_15_0_iphone10,6`) does not include `macosx_11_0_arm64`.
`scripts/install_wheel.py` extracts the wheel directly instead, and renames
`*.cpython-315-darwin.so` to `*.cpython-315-arm64-iphoneos.so`.

That rename is not cosmetic. CPython only loads the suffixes in
`importlib.machinery.EXTENSION_SUFFIXES`, so a module left as `-darwin.so` is
invisible to the importer. For packages with a **pure-Python fallback**
(`aiohttp`, `yarl`, `multidict`, `propcache`, `charset_normalizer`) the import
still succeeds — silently slower, with no error. `fix_native.py --rename-ext`
therefore sweeps the whole site-packages tree on every run, and `smoke.sh`
asserts that the accelerators actually load rather than trusting the import of
the parent package.

### 3. The Rust wheels use ARMv8.3+ instructions the A11 cannot execute

This is the failure that takes the longest to diagnose, because the symptom is
just `Killed by SIGILL` with no Python traceback:

```
$ python -c "import pydantic_core"
Killed by SIGILL
```

Disassembling the faulting instruction gives `LDAPUR` (load-acquire RCpc,
unscaled) — ARMv8.3. The A11 in the iPhone 8/X is ARMv8.2-A:

```
$ sysctl -n hw.optional.arm.FEAT_LRCPC
0
```

`scripts/fix_native.py` rewrites them to ARMv8.2 equivalents *in place*, since
the register and offset fields are identical:

| Unsupported | Replacement | Effect |
| --- | --- | --- |
| `LDAPUR*` | `LDUR*` | drops acquire ordering |
| `STLUR*` | `STUR*` | drops release ordering |
| `LDAPR*` | `LDAR*` | *stronger* ordering — always safe |

On A12+ devices the check reads `FEAT_LRCPC` and skips the patch, because the
native instructions are faster there. See
[docs/HOW-IT-WORKS.md](docs/HOW-IT-WORKS.md#instruction-patching) for the
encodings and the safety argument.

### 4. macOS-only framework paths

`psutil` links `.../CoreFoundation.framework/Versions/A/CoreFoundation`, which
does not exist on iOS. The fixer rewrites it to
`.../CoreFoundation.framework/CoreFoundation` in place.

## Configuration

No credentials are in this repo, and the installer only writes templates.

Hermes supports any OpenAI-compatible endpoint. One naming rule matters
enormously and is the cause of most "my key is definitely right" 401s:

> For `provider: custom`, Hermes derives the env var name from the **hostname**
> and **ignores `OPENAI_API_KEY`** for non-OpenAI hosts.

| base_url host | variable to set |
| --- | --- |
| `api.deploy.com` | `DEPLOY_API_KEY` |
| `api.deepseek.com` | `DEEPSEEK_API_KEY` |
| `api.groq.com` | `GROQ_API_KEY` |
| `api.openai.com` | `OPENAI_API_KEY` |
| `localhost` / IP | none (auth skipped) |

So `/var/jb/var/mobile/hermes/.env` looks like:

```ini
OPENAI_BASE_URL=https://api.deploy.com/api/v1
OPENAI_API_KEY=<key>
DEPLOY_API_KEY=<key>
```

and `config.yaml`:

```yaml
model:
  default: deepseek-ai/deepseek-v4.1-flash-1017
  provider: custom
  base_url: https://api.deploy.com/api/v1
  context_length: 1000000
custom_providers:
  - name: deploy
    base_url: https://api.deploy.com/api/v1
    key_env: DEPLOY_API_KEY
    model: deepseek-ai/deepseek-v4.1-flash-1017
    api_mode: chat_completions
```

`install.sh` checks for exactly this mismatch and warns before you hit it.

## What the installer does

1. Verifies `/var/jb`, Python, `ldid`, and free space; warns on A11-family CPUs.
2. Creates the venv on `/var/jb` (requirement #1).
3. Installs the pure-Python dependency set with `--no-deps` (pip cannot resolve
   native deps here without a Rust toolchain).
4. Downloads **macOS arm64** wheels for the five native dependencies.
5. Extracts them into `site-packages` and renames extension suffixes.
6. Retags Mach-O to iOS, rewrites ARMv8.3+ instructions when the CPU lacks
   RCpc, fixes macOS dylib paths, and re-signs every binary with `ldid`.
7. Installs `hermes-agent` from its sdist (extracted with Python, since this
   bootstrap has no `gzip` binary).
8. Re-runs the native fixer, then verifies ten modules import.
9. Installs a `hermes` launcher in `~/.local/bin`.
10. Writes `.env`/`config.yaml` templates and validates the credential naming.

## Layout

```
install.sh                 idempotent installer
scripts/
  install_wheel.py         extract a wheel, bypassing pip's tag check
  fix_native.py            platform retag + ARMv8.2 patch + dylib paths + sign
  smoke.sh                 14-check post-install verification
docs/
  HOW-IT-WORKS.md          the Mach-O surgery, with encodings
  TROUBLESHOOTING.md       every error we hit, verbatim, and its fix
```

## Verify

```bash
./install.sh --repair          # re-apply native fixes; no-op if healthy
./scripts/smoke.sh             # layout, imports, tags, creds, live request
hermes chat -q "reply with exactly: READY"
hermes chat -q "Run uname -m with your terminal tool" --toolsets terminal
```

`scripts/smoke.sh` prints `14 passed, 0 failed` on a healthy install.

## Upgrading Hermes

```bash
export HERMES_HOME=/var/jb/var/mobile/hermes
"$HERMES_HOME/venv/bin/pip" install --upgrade --no-deps hermes-agent
"$HERMES_HOME/venv/bin/python" "$OLDPWD/scripts/fix_native.py" \
    "$HERMES_HOME/venv/lib/python3.15/site-packages"
./scripts/smoke.sh
```

Any upgrade that replaces `.so` files needs the fixer re-run. It is idempotent.

## Using another Python

`PYVER=3.14 PYTHON=/var/jb/usr/bin/python3.14 ./install.sh`. The native wheel
step passes `--python-version`; versions differ only in that flag and the
extension suffix. If PyPI has no macOS arm64 wheel for a dependency on that
version, the install stops at the wheel download with a clear error.

## Rootful jailbreaks

Replace `/var/jb` with `/` (`HERMES_HOME=/var/mobile/hermes`). The mmap rule is
about the sandbox, and rootful setups usually allow `$HOME`; keeping one layout
is simpler, so the scripts still work.

### 5. The TUI renders for 80 columns inside a ~50-column phone screen

This one is not a packaging problem and does not fail loudly — it just looks
broken.

Before a prompt_toolkit `Application` is running, `get_app()` returns a
**`DummyApplication`** whose output is hardcoded to `80x24`. Hermes asked it
for the terminal width and believed the answer. On a 393pt-wide iPhone
(~50 visible columns) that meant:

| Symptom | Cause |
| --- | --- |
| Section rules run past the right edge | rule drawn for 80 cols |
| Prose wraps mid-word at ~44 chars | Rich given width 80, wrapped by the real 50 |
| Prompt repeats itself (`❯ ❯ ❯`) | input area sized for 80, redrawn in 50 |

`os.get_terminal_size()` returns the truth (`48`, `57`, …) and `0` when the pty
has not been resized yet, so `scripts/fix_tui_width.py` makes Hermes distrust
`DummyApplication`, prefer the kernel, and fall back to a 50-column assumption
rather than 80. It patches three places — `_get_tui_terminal_width`,
`ChatConsole.print` (Rich width), and the banner's logo threshold — and is
idempotent, so re-running after an upgrade is safe.

Verified with a real terminal emulator (`pyte`) at 41, 44, 46, 48, 50 and 57
columns: zero rows overflow at any width.

## Known limitations
- **A11 and older** need the instruction patch (automatic).
- **Browser tools** need Chromium; **computer-use** needs cua-driver. Neither
  ships for iOS. Core agent, terminal, file, and web tools are unaffected.
- **Voice** (`faster-whisper`, `onnxruntime`) has no iOS wheels; stay on the
  base install.
- **`psutil`** works, but its macOS-sensor extras return nothing.
- The native dependency set is pinned. A future Python release with no matching
  macOS wheels will need new pins.

## Credits and licence

Hermes Agent is MIT-licensed, by
[Nous Research](https://github.com/NousResearch/hermes-agent). This repository
contains only installer and patch tooling, no Hermes source. MIT. Jailbreaking
has warranty implications; use at your own risk.
