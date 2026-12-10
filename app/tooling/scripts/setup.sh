#!/bin/sh
# One-time setup of a clone: the single venv (app/shared/.venv) for the backend and the Web server, their requirements,
# the gRPC code, the local configuration and the git hooks.
# Usage, from anywhere:  sh app/tooling/scripts/setup.sh        (PYTHON=... picks the interpreter used to create the venv)
# Safe to run again: it only fills in what is missing.
#   1. creates app/shared/.venv (Python 3.14 is what the project is written for)
#   2. installs the requirements of the backend, the Web server and app/tooling/scripts in it
#   3. puts app/shared/src and app/services/backend/src on the venv path (googol.pth), so no PYTHONPATH is needed
#   4. generates the gRPC code from app/shared/src/stubs/proto/googol.proto
#   5. copies each googol.properties.example that has no googol.properties yet
#   6. points git at .githooks (skipped when this is not a git clone, e.g. the delivered ZIP)
root=$(cd "$(dirname "$0")/../../.." && pwd)
app="$root/app"
cd "$app/shared" || exit 1

# The interpreter that creates the venv: PYTHON, else the first 3.14 on the PATH, else any Python (with a warning).
python=$PYTHON
if [ -z "$python" ]; then
    fallback=
    for candidate in python3.14 python3 python; do
        if command -v "$candidate" >/dev/null 2>&1; then
            if "$candidate" -c 'import sys; sys.exit(sys.version_info < (3, 14))'; then
                python=$candidate
                break
            fi
            if [ -z "$fallback" ]; then
                fallback=$candidate
            fi
        fi
    done
    if [ -z "$python" ] && [ -n "$fallback" ]; then
        python=$fallback
        echo "setup: warning: no Python 3.14 found, using $python ($("$python" --version 2>&1)); set PYTHON to change it" >&2
    fi
fi
if [ -z "$python" ]; then
    echo "setup: no Python found. Install Python 3.14, or set PYTHON." >&2
    exit 1
fi

# 1. the venv
if [ ! -x .venv/bin/python ] && [ ! -x .venv/Scripts/python.exe ]; then
    echo "setup: creating app/shared/.venv with $python"
    if ! "$python" -m venv .venv; then
        echo "setup: could not create the venv (on Debian/Ubuntu: apt install python3-venv)" >&2
        exit 1
    fi
fi
if [ -x .venv/bin/python ]; then
    venv_python="$app/shared/.venv/bin/python"
else
    venv_python="$app/shared/.venv/Scripts/python.exe"
fi

# 2. the requirements (python -m pip: the pip script of a venv can keep an old path). The frontend's dev file includes the backend's.
echo "setup: installing the requirements"
if ! "$venv_python" -m pip install --quiet --disable-pip-version-check \
    -r "$app/services/backend/requirements.txt" -r "$app/services/backend/requirements.dev.txt" \
    -r "$app/services/frontend/requirements.txt" -r "$app/services/frontend/requirements.dev.txt" \
    -r "$app/tooling/scripts/requirements.txt"; then
    echo "setup: pip install failed" >&2
    exit 1
fi

# 3. the import roots that are not the script's own folder
site_packages=$("$venv_python" -c "import sysconfig; print(sysconfig.get_paths()['purelib'])")
printf '%s\n%s\n' "$app/shared/src" "$app/services/backend/src" > "$site_packages/googol.pth"
rm -f "$site_packages/googol_shared.pth"

# 4. the gRPC code (generate.sh uses PYTHON; Windows has its own script, like the git hooks)
echo "setup: generating the gRPC code"
case "$(uname -s)" in
    MINGW* | MSYS* | CYGWIN*)
        powershell.exe -NoProfile -ExecutionPolicy Bypass -File "$app/shared/src/stubs/proto/generate.ps1"
        ;;
    *)
        PYTHON=$venv_python sh "$app/shared/src/stubs/proto/generate.sh"
        ;;
esac
if [ $? -ne 0 ]; then
    echo "setup: generating the gRPC code failed" >&2
    exit 1
fi

# 5. the configuration (git-ignored): start from the example when there is none yet
for service in backend frontend; do
    resources="$app/services/$service/resources"
    if [ ! -f "$resources/googol.properties" ]; then
        cp "$resources/googol.properties.example" "$resources/googol.properties"
        echo "setup: created app/services/$service/resources/googol.properties from the example (edit GATEWAYS and BARRELS)"
    fi
done

# 6. the git hooks
if git -C "$root" rev-parse --show-toplevel >/dev/null 2>&1; then
    git -C "$root" config core.hooksPath .githooks
    chmod +x "$root"/.githooks/* "$root"/.githooks/steps/* 2>/dev/null
    echo "setup: git hooks on (core.hooksPath = .githooks)"
else
    echo "setup: not a git clone, git hooks skipped"
fi

echo "setup: done. Start the system as app/services/backend/docs/pages/installation.md says (Execução)."
