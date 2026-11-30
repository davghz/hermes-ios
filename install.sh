#!/var/jb/usr/bin/bash
# Install Hermes Agent natively on a rootless, jailbroken iOS 15+ device.
#
# Idempotent: safe to re-run, and re-running is how you repair botched wheels.
#
#   ./install.sh              normal install
#   ./install.sh --repair     skip downloads, re-apply native fixes to the venv
#   ./install.sh --no-desktop skip installing the `hermes` launcher
#
# Environment:
#   HERMES_HOME   install root           (default /var/jb/var/mobile/hermes)
#   PYVER         Python version          (default 3.15)
#   PYTHON        interpreter to use      (default /var/jb/usr/bin/python3)
set -euo pipefail

HERMES_HOME="${HERMES_HOME:-/var/jb/var/mobile/hermes}"
PYVER="${PYVER:-3.15}"
PYTHON="${PYTHON:-/var/jb/usr/bin/python3}"
VENV="$HERMES_HOME/venv"
SP="$VENV/lib/python$PYVER/site-packages"
EXT_SUFFIX=".cpython-${PYVER//./}-arm64-iphoneos.so"
TMPDIR_HERMES="${TMPDIR_HERMES:-/var/jb/tmp/hermes-ios-build}"
REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SCRIPTS="$REPO_ROOT/scripts"

REPAIR_ONLY=0
SKIP_LAUNCHER=0
for arg in "$@"; do
    case "$arg" in
        --repair) REPAIR_ONLY=1 ;;
        --no-desktop|--no-launcher) SKIP_LAUNCHER=1 ;;
        -h|--help) sed -n '2,16p' "$0"; exit 0 ;;
        *) echo "unknown option: $arg" >&2; exit 2 ;;
    esac
done

C_RESET=$'\033[0m'; C_DIM=$'\033[2m'; C_GREEN=$'\033[32m'
C_YELLOW=$'\033[33m'; C_RED=$'\033[31m'; C_BOLD=$'\033[1m'
step() { printf '\n%s==>%s %s%s%s\n' "$C_GREEN" "$C_RESET" "$C_BOLD" "$1" "$C_RESET"; }
info() { printf '    %s%s%s\n' "$C_DIM" "$1" "$C_RESET"; }
warn() { printf '    %s! %s%s\n' "$C_YELLOW" "$1" "$C_RESET"; }
die()  { printf '\n%sERROR:%s %s\n' "$C_RED" "$C_RESET" "$1" >&2; exit 1; }

# --------------------------------------------------------------------------
step "Checking prerequisites"

[ -d /var/jb ] || die "/var/jb not found. This installer targets rootless jailbreaks.
       Rootful: see README.md#rootful-jailbreaks."

for tool in git curl ldid; do
    command -v "$tool" >/dev/null 2>&1 || die "$tool is required but not on PATH."
done

[ -x "$PYTHON" ] || die "Python not found at $PYTHON (set PYTHON=/path/to/python3)."
pyver_actual="$("$PYTHON" -c 'import sys; print(f"{sys.version_info.major}.{sys.version_info.minor}")')"
[ "$pyver_actual" = "$PYVER" ] || die "Expected Python $PYVER, found $pyver_actual at $PYTHON."

mkdir -p "$HERMES_HOME"
# The venv must live on /var/jb: dyld cannot mmap .so files from /private/var.
case "$VENV" in
    /var/jb/*) : ;;
    *) die "HERMES_HOME must be under /var/jb (got $HERMES_HOME).
       dyld cannot load extension modules from /private/var on this sandbox." ;;
esac

avail_kb=$(df -k "$HERMES_HOME" | awk 'NR==2 {print $4}')
if [ "${avail_kb:-0}" -lt 500000 ]; then
    warn "only $((avail_kb / 1024)) MB free on this volume; ~500 MB recommended"
fi

info "python   $PYTHON ($pyver_actual)"
info "hermes   $HERMES_HOME"
info "cpu      $(uname -m) / $(sysctl -n hw.machine 2>/dev/null || echo unknown)"

if [ "$(sysctl -n hw.optional.arm.FEAT_LRCPC 2>/dev/null || echo 0)" = "0" ]; then
    info "atomics  ARMv8.3 RCpc absent (A11-class); native modules will be patched"
else
    info "atomics  RCpc present; native modules left as built"
fi

# --------------------------------------------------------------------------
step "Creating virtual environment"
if [ ! -x "$VENV/bin/python" ]; then
    "$PYTHON" -m venv "$VENV"
    info "created $VENV"
else
    info "reusing $VENV"
fi
PIP="$VENV/bin/pip"
PY="$VENV/bin/python"

# --------------------------------------------------------------------------
if [ "$REPAIR_ONLY" -eq 0 ]; then

step "Installing build helpers"
"$PIP" install --quiet --upgrade pip setuptools wheel

step "Installing pure-Python dependencies"
# Exact pins mirror hermes-agent 0.15.2's dependency set. pydantic is newer
# than Hermes pins: 2.13.4 requires pydantic-core 2.46.4, which has no cp315
# wheel, so we pair 2.14.4 with pydantic-core 2.50.5.
PURE_DEPS=(
    "openai==2.24.0" "python-dotenv==1.2.2" "fire==0.7.1" "httpx[socks]==0.28.1"
    "rich==14.3.3" "tenacity==9.1.4" "ruamel.yaml==0.18.17" "requests==2.33.0"
    "jinja2==3.1.6" "pydantic==2.14.4" "prompt_toolkit==3.0.52" "croniter==6.0.0"
    "PyJWT[crypto]==2.12.1" "wcwidth" "charset-normalizer" "urllib3" "tqdm"
    "tzdata" "python-dateutil" "pytz" "termcolor" "anyio" "certifi" "httpcore"
    "idna" "socksio" "distro" "typing_extensions" "typing-inspection"
    "annotated-types" "markdown-it-py" "pygments" "mdurl" "sniffio" "h11"
)
"$PIP" install --quiet --no-deps "${PURE_DEPS[@]}"
info "installed ${#PURE_DEPS[@]} packages"

step "Downloading macOS arm64 wheels for native dependencies"
rm -rf "$TMPDIR_HERMES"
mkdir -p "$TMPDIR_HERMES"
NATIVE_WHEELS=(
    "pydantic_core==2.50.5"
    "jiter==0.19.0"
    "psutil==7.2.2"
    "markupsafe==3.0.4"
    "pyyaml==6.0.4"
)
"$PIP" download --quiet --no-deps --only-binary=:all: \
    --platform macosx_11_0_arm64 --python-version 315 \
    -d "$TMPDIR_HERMES" "${NATIVE_WHEELS[@]}"
info "downloaded $(ls "$TMPDIR_HERMES"/*.whl | wc -l | tr -d ' ') wheel(s)"

step "Installing native dependencies (extraction, then Mach-O fixes)"
for wheel in "$TMPDIR_HERMES"/*.whl; do
    info "$(basename "$wheel")"
    "$PY" "$SCRIPTS/install_wheel.py" "$wheel" --target "$SP" --rename-ext "$EXT_SUFFIX"
done

step "Patching native modules for iOS"
"$PY" "$SCRIPTS/fix_native.py" "$SP" --rename-ext "$EXT_SUFFIX"

step "Installing hermes-agent"
BUILD_DIR="$TMPDIR_HERMES/src"
mkdir -p "$BUILD_DIR"
"$PIP" download --quiet --no-deps --no-binary=:all: -d "$BUILD_DIR" "hermes-agent==0.15.2"
tarball=$(ls "$BUILD_DIR"/hermes_agent-*.tar.gz | head -1)
# Extraction via Python: this bootstrap ships no gzip binary for tar.
"$PY" -c 'import sys, tarfile; tarfile.open(sys.argv[1]).extractall(sys.argv[2])' \
    "$tarball" "$BUILD_DIR"
SRC_DIR=$(ls -d "$BUILD_DIR"/hermes_agent-* | grep -v '\.tar\.gz$' | head -1)
( cd "$SRC_DIR" && "$PIP" install --quiet --no-deps --no-build-isolation . )

step "Re-applying native fixes after hermes-agent install"
"$PY" "$SCRIPTS/fix_native.py" "$SP" --rename-ext "$EXT_SUFFIX"

step "Fixing TUI rendering for narrow mobile terminals"
"$PY" "$SCRIPTS/fix_tui_width.py" --site-packages "$SP"

fi  # REPAIR_ONLY

# --------------------------------------------------------------------------
# Always patch: this is the whole point of --repair, and it is a no-op when
# everything is already iOS-tagged and patched.
step "Patching native modules for iOS"
[ -d "$SP" ] || die "no site-packages at $SP — run without --repair first"
"$PY" "$SCRIPTS/fix_native.py" "$SP" --rename-ext "$EXT_SUFFIX"

step "Fixing TUI rendering for narrow mobile terminals"
"$PY" "$SCRIPTS/fix_tui_width.py" --site-packages "$SP"

# --------------------------------------------------------------------------
step "Verifying"
"$PY" - <<'PYEOF'
import importlib, sys
mods = ["openai", "httpx", "pydantic", "pydantic_core", "jiter", "psutil",
        "yaml", "markupsafe", "rich", "prompt_toolkit"]
bad = []
for name in mods:
    try:
        importlib.import_module(name)
    except Exception as exc:  # noqa: BLE001
        bad.append((name, f"{type(exc).__name__}: {exc}"))
if bad:
    for name, err in bad:
        print(f"  FAIL {name}: {err}")
    sys.exit(1)
print(f"  {len(mods)} native/critical modules imported cleanly")
PYEOF

# --------------------------------------------------------------------------
if [ "$SKIP_LAUNCHER" -eq 0 ]; then
step "Installing launcher"
LAUNCH_DIR="$HOME/.local/bin"
LAUNCH_FILE="$LAUNCH_DIR/hermes"
mkdir -p "$LAUNCH_DIR"
# Don't let a throwaway HERMES_HOME repoint an existing launcher at a test
# tree, but do replace a launcher whose target no longer exists.
launcher_stale=0
if [ -f "$LAUNCH_FILE" ]; then
    existing_target=$(sed -n 's/^exec "\([^"]*\)".*/\1/p' "$LAUNCH_FILE" | head -1)
    if [ -n "$existing_target" ] && [ ! -x "$existing_target" ]; then
        launcher_stale=1
    fi
fi

if [ -f "$LAUNCH_FILE" ] && ! grep -q "$VENV/bin/hermes" "$LAUNCH_FILE" 2>/dev/null && [ "$launcher_stale" -eq 0 ]; then
    warn "$LAUNCH_FILE already points elsewhere; leaving it alone"
    warn "  (remove it, or re-run, to install a launcher for $VENV)"
else
    if [ "$launcher_stale" -eq 1 ]; then
        warn "replacing stale launcher (target no longer exists)"
    fi
    cat > "$LAUNCH_FILE" <<LAUNCHER
#!/var/jb/usr/bin/bash
# Hermes Agent launcher (generated by hermes-ios install.sh)
set -e
export HERMES_HOME="\${HERMES_HOME:-$HERMES_HOME}"
cd "\${HERMES_CWD:-\$HOME}"
exec "$VENV/bin/hermes" "\$@"
LAUNCHER
    chmod +x "$LAUNCH_FILE"
    info "$LAUNCH_FILE"
fi
case ":$PATH:" in
    *":$LAUNCH_DIR:"*) : ;;
    *) warn "$LAUNCH_DIR is not on PATH; add it to ~/.zshrc" ;;
esac
fi

# --------------------------------------------------------------------------
step "Configuration"
ENV_FILE="$HERMES_HOME/.env"
CFG_FILE="$HERMES_HOME/config.yaml"
if [ ! -f "$ENV_FILE" ]; then
    cat > "$ENV_FILE" <<'ENVEOF'
# Hermes credentials. Keep this file at mode 0600.
#
# IMPORTANT — variable naming:
# For a non-OpenAI host Hermes ignores OPENAI_API_KEY and looks for
# "<VENDOR>_API_KEY", derived from the hostname's registrable label.
#   api.example.com  -> EXAMPLE_API_KEY
#   api.deploy.com   -> DEPLOY_API_KEY
# Set BOTH names when in doubt; see docs/TROUBLESHOOTING.md#401.
OPENAI_BASE_URL=https://your-endpoint.example.com/v1
OPENAI_API_KEY=replace-me
EXAMPLE_API_KEY=replace-me
ENVEOF
    chmod 600 "$ENV_FILE"
    info "wrote template $ENV_FILE — edit it before first use"
else
    info "keeping existing $ENV_FILE"
fi
if [ ! -f "$CFG_FILE" ]; then
    cat > "$CFG_FILE" <<'CFGEOF'
# Hermes model configuration. Any OpenAI-compatible endpoint works.
#
# key_env names the variable Hermes should read. Prefer the vendor-derived
# name (<VENDOR>_API_KEY) over OPENAI_API_KEY for non-OpenAI hosts.
model:
  default: your-model-id
  provider: custom
  base_url: https://your-endpoint.example.com/v1
  context_length: 128000
custom_providers:
  - name: my-endpoint
    base_url: https://your-endpoint.example.com/v1
    key_env: EXAMPLE_API_KEY
    model: your-model-id
    api_mode: chat_completions
CFGEOF
    chmod 600 "$CFG_FILE"
    info "wrote template $CFG_FILE"
else
    info "keeping existing $CFG_FILE"
fi

# --------------------------------------------------------------------------
step "Credential check"
ENV_FILE="$ENV_FILE" CFG_FILE="$CFG_FILE" "$PY" - <<'PYEOF'
"""Catch the two setup mistakes that surface as an opaque HTTP 401."""
import os
import sys
from urllib.parse import urlparse

env_path = os.environ["ENV_FILE"]
cfg_path = os.environ["CFG_FILE"]


def read_env(path):
    values = {}
    try:
        with open(path) as handle:
            for line in handle:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                name, _, value = line.partition("=")
                values[name.strip()] = value.strip()
    except OSError:
        pass
    return values


def derived_key_name(base_url):
    """Mirror hermes_cli/runtime_provider._host_derived_api_key."""
    parsed = urlparse(base_url)
    host = parsed.hostname or ""
    labels = [lbl for lbl in host.split(".") if lbl]
    while labels and labels[0] in ("api", "www"):
        labels.pop(0)
    if len(labels) < 2:
        return None
    vendor = labels[-2]
    if any(ch.isdigit() for ch in vendor):
        return None
    sanitized = "".join(ch if ch.isalnum() else "_" for ch in vendor).upper()
    if not sanitized or not sanitized[0].isalpha():
        return None
    if sanitized in ("OPENAI", "OPENROUTER", "OLLAMA"):
        return None
    return f"{sanitized}_API_KEY"


env = read_env(env_path)

# The endpoint may be configured in .env or only in config.yaml; check both.
cfg = {}
if os.path.exists(cfg_path):
    try:
        import yaml
        with open(cfg_path) as handle:
            cfg = yaml.safe_load(handle) or {}
    except Exception as exc:  # noqa: BLE001
        print(f"  ! could not parse {cfg_path}: {exc}")

model_cfg = cfg.get("model") or {}
base = env.get("OPENAI_BASE_URL") or str(model_cfg.get("base_url") or "")
host = urlparse(base).hostname or ""
expected = derived_key_name(base) or "OPENAI_API_KEY"

problems = []
looks_template = any("replace-me" in v for v in env.values()) or "your-endpoint" in base
if looks_template:
    print("  credentials still hold template values; edit "
          f"{env_path} and {cfg_path} before running hermes.")
else:
    if base and expected not in env:
        problems.append(
            f"host {host!r} needs {expected} in {env_path} "
            f"(OPENAI_API_KEY is ignored for non-OpenAI hosts)"
        )
    elif base and not env.get(expected):
        problems.append(f"{expected} is empty in {env_path}")

if cfg:
    if model_cfg.get("default") in (None, "", "your-model-id"):
        problems.append(f"model.default is unset in {cfg_path}")
    for entry in cfg.get("custom_providers") or []:
        if not isinstance(entry, dict):
            continue
        key_env = entry.get("key_env") or entry.get("api_key_env")
        if key_env and key_env not in env:
            problems.append(
                f"custom_providers[{entry.get('name')}] needs {key_env} in {env_path}"
            )
        if not entry.get("base_url"):
            problems.append(f"custom_providers[{entry.get('name')}] has no base_url")

for problem in problems:
    print(f"  ! {problem}")
if problems:
    sys.exit(1)
print("  credentials look consistent")
PYEOF
CRED_OK=$?


# --------------------------------------------------------------------------
step "Smoke test"
"$VENV/bin/hermes" --version

if [ "$CRED_OK" -ne 0 ]; then
    warn "configuration incomplete — see the credential check above"
    warn "hermes itself is installed; fix credentials and run 'hermes' any time"
fi

cat <<DONE

${C_GREEN}${C_BOLD}Hermes is installed.${C_RESET}

  Configure credentials:  \$EDITOR $ENV_FILE
                          \$EDITOR $CFG_FILE
  Then run:               hermes

  If ~/.local/bin is not on PATH:
      echo 'export PATH="\$HOME/.local/bin:\$PATH"' >> ~/.zshrc

  Re-run this script any time to repair native modules:  $0 --repair
DONE
