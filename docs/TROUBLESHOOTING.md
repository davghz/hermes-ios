# Troubleshooting

Every failure below was hit for real while getting Hermes running on an
iPhone X (iOS 15.6.1). The error text is quoted so this page is searchable.

---

## `file system sandbox blocked mmap() of '.../module.so'`

```
ImportError: dlopen(/var/mobile/.hermes/venv/.../yaml/_yaml.so, 0x0002):
  tried: '...' (file system sandbox blocked mmap() of '...')
```

**Cause.** dyld cannot map extension modules that live on the data volume
(`/private/var`, which includes `$HOME`). This is a jailbreak sandbox policy.

**Fix.** Put the venv on `/var/jb`:

```bash
export HERMES_HOME=/var/jb/var/mobile/hermes
```

`install.sh` refuses to install anywhere else for this reason. Note that
`wmemset`-style "permissions" answers from search engines do not apply — the
file is readable, it simply cannot be `mmap`ed.

---

## `incompatible platform (have (macOS), need (iOS))`

```
ImportError: dlopen(...jiter.cpython-315-arm64-iphoneos.so, 0x0002):
  mach-o file (...), but incompatible platform (have (macOS), need (iOS))
```

**Cause.** macOS wheels are tagged `LC_BUILD_VERSION platform 1` (macOS).
iOS requires `platform 2`.

**Fix.** `scripts/fix_native.py` rewrites it (and raises `minos` to 15.0).
Re-run:

```bash
"$HERMES_HOME/venv/bin/python" scripts/fix_native.py \
    "$HERMES_HOME/venv/lib/python3.15/site-packages"
```

---

## `Killed by SIGILL` / `Illegal instruction: 4` on import

This is the interesting one, and the reason this repo exists.

```
$ python -c "import pydantic_core"
Killed by SIGILL
```

and in `~/Library/Logs/CrashReporter/python3.15-*.ips`:

```
"exception": {"type": "EXC_BAD_INSTRUCTION", "signal": "SIGILL"}
... jiter.cpython-315-arm64-iphoneos.so ... __pyo3_module_exec
```

**Cause.** The Rust wheels target a newer ARM baseline. Decoding the
faulting instruction (`0xd9410109`) gives:

```
ldapur x9, [x8, #16]     ; ARMv8.3-RCpc, load-acquire unscaled
```

The A11 in the iPhone 8/X is ARMv8.2-A. It reports:

```
$ sysctl -n hw.optional.arm.FEAT_LRCPC
0
$ sysctl -n hw.optional.arm.FEAT_LRCPC2
0
```

so the CPU has no RCpc atomics at all and traps on first execution.

**Fix.** Patch to ARMv8.2 equivalents (see
[HOW-IT-WORKS.md](HOW-IT-WORKS.md#instruction-patching)):

```bash
"$HERMES_HOME/venv/bin/python" scripts/fix_native.py --force \
    "$HERMES_HOME/venv/lib/python3.15/site-packages"
```

`--force` is only needed on A12+ devices; on an A11 the automatic check
already applies the patch. **This must be re-run after any package upgrade**
that replaces `.so` files.

Quick check for a device's capability:

```bash
sysctl -n hw.optional.arm.FEAT_LRCPC   # 0 = patch needed
```

---

## `Library not loaded: .../CoreFoundation.framework/Versions/A/CoreFoundation`

```
ImportError: dlopen(.../psutil/_psutil_osx.abi3.so, 0x0002):
  Library not loaded: '/System/Library/Frameworks/CoreFoundation.framework/Versions/A/CoreFoundation'
```

**Cause.** macOS framework bundles have a `Versions/A/` directory; iOS does
not. `psutil` (and anything else linking CoreFoundation or IOKit) records the
macOS install name.

**Fix.** Rewritten in place by `fix_native.py`:

```
.../CoreFoundation.framework/Versions/A/CoreFoundation
  -> .../CoreFoundation.framework/CoreFoundation
```

---

## `HTTP 401: Invalid or expired token` — the env-var trap

This one looks like a bad key but usually isn't. Reproduce it without Hermes:

```bash
curl -sS https://api.example.com/v1/models \
  -H "Authorization: Bearer $THE_KEY"
```

If that returns `200`, the key is fine and the problem is variable naming.

**Cause.** For `provider: custom`, Hermes resolves credentials by
**deriving an env var name from the hostname** and ignores `OPENAI_API_KEY`
for non-OpenAI hosts. From `hermes_cli/runtime_provider.py`:

```python
vendor = labels[-2]                    # api.deploy.com -> "deploy"
env_name = f"{vendor.upper()}_API_KEY" # DEPLOY_API_KEY
```

So with `base_url: https://api.deploy.com/api/v1` you must set
**`DEPLOY_API_KEY`**. Setting only `OPENAI_API_KEY` silently yields
`no-key-required`, which the endpoint rejects as `Invalid or expired token`.

The mapping:

| base_url host | variable Hermes reads |
| --- | --- |
| `api.deploy.com` | `DEPLOY_API_KEY` |
| `api.deepseek.com` | `DEEPSEEK_API_KEY` |
| `api.groq.com` | `GROQ_API_KEY` |
| `api.openai.com` | `OPENAI_API_KEY` |
| `localhost` / IP | `no-key-required` (no auth) |

**Fix.** In `$HERMES_HOME/.env`, set the derived name (setting both is
harmless and the safest default):

```ini
OPENAI_BASE_URL=https://api.deploy.com/api/v1
OPENAI_API_KEY=<key>
DEPLOY_API_KEY=<key>
```

and point `custom_providers[].key_env` at it:

```yaml
custom_providers:
  - name: deploy
    key_env: DEPLOY_API_KEY
```

`install.sh` now checks for exactly this mismatch and warns before you hit it.

---

## UI renders for 80 columns in a ~50-column phone screen

Symptoms, cosmetic but unusable on a phone:

```
|──────────────────────────────────────────────────────   (rule runs past the edge)
|toolsets: browser, clarify, code_execution,              (wraps mid-word at ~44)
|> > >                                                    (prompt repeats itself)
```

**Cause.** Before a prompt_toolkit `Application` is running, `get_app()`
returns a `DummyApplication` whose output is hardcoded to `80x24`. Hermes used
that as the terminal width, but the real viewport is ~50 columns.

**Diagnose** (inside a narrow pty):

```bash
python -c "import os; print(os.get_terminal_size())"     # the truth: 48, 57, ...
python -c "
from prompt_toolkit.application import get_app
print(get_app().output.get_size())"                      # the lie: 80x24
```

**Fix.**

```bash
"$HERMES_HOME/venv/bin/python" scripts/fix_tui_width.py \
    --site-packages "$HERMES_HOME/venv/lib/python3.15/site-packages"
```

Restart Hermes. Idempotent; prints `already patched` on re-run. It patches
`_get_tui_terminal_width`, `ChatConsole.print` (the Rich width) and the banner
logo threshold.

**Verify** with a real terminal emulator, not by stripping ANSI — stripping
destroys prompt_toolkit's cursor addressing and invents wrapping that the
terminal never shows. `scripts/screen_probe.py N 40` uses `pyte` and reports
overflow rows directly.

---

## `No module named 'aiohttp._http_parser'` (silent accelerator loss)

```
>>> import aiohttp._http_parser as m
ModuleNotFoundError: No module named 'aiohttp._http_parser'.
  Although a module with this name was found for a different Python version
  (_http_parser.cpython-315-darwin.so).
```

**Cause.** CPython resolves extension modules only by the suffixes in
`importlib.machinery.EXTENSION_SUFFIXES`. On this build that list is
`.cpython-315-arm64-iphoneos.so`, `.abi3-arm64-iphoneos.so`, `.abi3.so`, …
A file named `*.cpython-315-darwin.so` is **not** in it, so it is never loaded.

The trap is that this fails *silently* for packages with a pure-Python
fallback (`aiohttp`, `yarl`, `multidict`, `propcache`, `charset_normalizer`).
`import aiohttp` succeeds and simply runs slower; only importing the
submodule explicitly reveals it.

**Fix.** Rename every extension to the iOS suffix — `fix_native.py` does this
across the whole tree:

```bash
"$HERMES_HOME/venv/bin/python" scripts/fix_native.py \
    "$HERMES_HOME/venv/lib/python3.15/site-packages" \
    --rename-ext .cpython-315-arm64-iphoneos.so
```

`install.sh` passes `--rename-ext` on every fixer invocation, and
`scripts/smoke.sh` has a "C accelerators" check that imports the submodules
directly instead of trusting the parent package import.

---

## `ModuleNotFoundError: No module named 'wcwidth'` (or `tqdm`, `urllib3`)

**Cause.** Hermes is installed with `--no-deps` (necessary here, since pip
would try to build Rust sources), so its transitive requirements are not
pulled automatically.

**Fix.** Install the missing pure-Python package normally:

```bash
"$HERMES_HOME/venv/bin/pip" install wcwidth
```

---

## `tar (child): gzip: Cannot exec: No such file or directory`

**Cause.** The Procursus bootstrap does not ship a `gzip` binary, so
`tar -xzf` fails on the Hermes sdist.

**Fix.** Handled in `install.sh` by extracting with Python:

```bash
python -c 'import sys, tarfile; tarfile.open(sys.argv[1]).extractall(sys.argv[2])' \
    hermes_agent-0.15.2.tar.gz .
```

---

## `error: metadata-generation-failed` / `× jiter`

```
Preparing metadata (pyproject.toml) ... error
× Encountered error while generating package metadata.
╰─> jiter
```

**Cause.** With no iOS wheel available, pip falls back to building from
source, and this bootstrap has no Rust toolchain (and `gzip`). Every Rust or
C dependency fails this way.

**Fix.** Do not let pip resolve native deps at all:

```bash
pip install --no-deps <pure-python packages>
```

then install the native ones by extracting **macOS arm64** wheels and running
`scripts/fix_native.py`. That is what `install.sh` does.

---

## `error: backend-unavailable ... No module named 'setuptools'`

**Cause.** The venv has no build backend, and `install.sh` installs Hermes
with `--no-build-isolation`.

**Fix.**

```bash
"$HERMES_HOME/venv/bin/pip" install setuptools wheel
```

`install.sh` installs them in its "build helpers" step.

---

## `hermes: command not found`

The launcher is at `~/.local/bin/hermes`. Add it to your shell:

```bash
echo 'export PATH="$HOME/.local/bin:$PATH"' >> ~/.zshrc
```

or call it directly:

```bash
/var/jb/var/mobile/hermes/venv/bin/hermes --version
```

---

## Diagnosing from scratch

```bash
export HERMES_HOME=/var/jb/var/mobile/hermes
SP="$HERMES_HOME/venv/lib/python3.15/site-packages"

# 1. Do the extensions load at all?
"$HERMES_HOME/venv/bin/python" -c \
  "import pydantic_core, jiter, psutil, yaml; print('native ok')"

# 2. What platform did a binary end up with?
#    (uses the on-device LLVM toolchain if present)
otool -l "$SP/jiter/jiter.cpython-315-arm64-iphoneos.so" | grep -A3 LC_BUILD_VERSION

# 3. Does the device support the atomics the wheels were built with?
sysctl -n hw.optional.arm.FEAT_LRCPC

# 4. Is the key the one you think it is?
"$HERMES_HOME/venv/bin/python" -c \
  "import sys; sys.path.insert(0, '$SP'); \
   from hermes_cli.config import get_env_value; \
   print(len(get_env_value('OPENAI_API_KEY') or ''))"

# 5. What does Hermes actually resolve for the custom provider?
"$HERMES_HOME/venv/bin/python" -c \
  "import sys; sys.path.insert(0, '$SP'); \
   from hermes_cli.runtime_provider import resolve_runtime_provider as r; \
   print({k: v for k, v in r(requested='custom').items() if k != 'api_key'})"

# 6. Hermes' own logs
tail -50 "$HERMES_HOME/logs/agent.log"
tail -20 "$HERMES_HOME/logs/errors.log"
```
