# Version pins

`install.sh` pins every dependency. Two rules govern the pins:

1. **Pure-Python packages** are pinned to versions that exist as
   `py3-none-any` wheels, so no build backend is needed.
2. **Native packages** must have a **macOS arm64 wheel** for the target
   Python's ABI tag. The installer retags and patches that wheel.

## Native (macOS arm64 wheels, retagged for iOS)

| Package | Version | Wheel tag |
| --- | --- | --- |
| pydantic-core | 2.50.5 | `cp315-cp315-macosx_11_0_arm64` |
| jiter | 0.19.0 | `cp315-cp315-macosx_11_0_arm64` |
| psutil | 7.2.2 | `cp36-abi3-macosx_11_0_arm64` |
| MarkupSafe | 3.0.4 | `cp315-cp315-macosx_11_0_arm64` |
| PyYAML | 6.0.4 | `cp315-cp315-macosx_11_0_arm64` |

All five are verified to import after `fix_native.py`.

### pydantic pairing

`hermes-agent==0.15.2` pins `pydantic==2.13.4`, which requires
`pydantic-core==2.46.4`. PyPI has **no cp315 wheel** for 2.46.4 (the 2.46.x
line predates cp315), so the installer pairs:

```
pydantic 2.14.4  +  pydantic-core 2.50.5
```

These are mutually compatible and both ship cp315 macOS arm64 wheels. Hermes
reports the pin mismatch via `pip check`, but the code path is unaffected.

## Pure Python (installed with `--no-deps`)

openai 2.24.0, python-dotenv 1.2.2, fire 0.7.1, httpx[socks] 0.28.1,
rich 14.3.3, tenacity 9.1.4, ruamel.yaml 0.18.17, requests 2.33.0,
jinja2 3.1.6, prompt_toolkit 3.0.52, croniter 6.0.0, PyJWT[crypto] 2.12.1.

Transitive requirements installed unpinned: wcwidth, charset-normalizer,
urllib3, tqdm, tzdata, python-dateutil, pytz, termcolor, anyio, certifi,
httpcore, idna, socksio, distro, typing_extensions, typing-inspection,
annotated-types, markdown-it-py, pygments, mdurl, sniffio, h11.

## Why `--no-deps` everywhere

With no iOS wheel, pip falls back to a source build. This bootstrap has no
Rust toolchain and no `gzip`, so every native dependency dies with
`metadata-generation-failed`. Installing with `--no-deps` and handling native
packages explicitly is the only route that works.

## Updating pins

To move to a new Hermes release:

1. Read its `pyproject.toml` dependency list.
2. For each native dependency, confirm a macOS arm64 wheel exists for cp315:
   ```bash
   pip download --no-deps --only-binary=:all: \
       --platform macosx_11_0_arm64 --python-version 315 \
       -d /tmp/check 'pydantic_core==X.Y.Z'
   ```
   `--python-version` must stay 315: this is the Bootstrap Python's ABI, not
   the device's iOS version.
3. Update `NATIVE_WHEELS` and `PURE_DEPS` in `install.sh`.
4. Run `./install.sh` into a scratch `HERMES_HOME` and finish with
   `scripts/smoke.sh`.
