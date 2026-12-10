#!/bin/sh
# One-time setup of a clone: app/services/backend/.venv, the requirements, the gRPC code and the git hooks.
# Usage, from anywhere:  sh app/services/backend/scripts/setup.sh        (PYTHON=... picks the interpreter used to create the venv)
# Safe to run again: it only fills in what is missing.
#   1. creates app/services/backend/.venv (Python 3.14 is what the project is written for)
#   2. installs app/services/backend/requirements.txt, requirements.dev.txt (it has grpcio-tools) and app/tooling/scripts/requirements.txt (PyYAML, read by the git hooks) in it
#   3. generates the gRPC code from app/shared/src/stubs/proto/googol.proto
#   4. points git at .githooks (skipped when this is not a git clone, e.g. the delivered ZIP)
backend=$(cd "$(dirname "$0")/.." && pwd)
root=$(cd "$backend/../../.." && pwd)
cd "$backend" || exit 1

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
if [ -x .venv/bin/python ]; then
    venv_python=.venv/bin/python
elif [ -x .venv/Scripts/python.exe ]; then
    venv_python=.venv/Scripts/python.exe
else
    echo "setup: creating app/services/backend/.venv with $python"
    if ! "$python" -m venv .venv; then
        echo "setup: could not create the venv (on Debian/Ubuntu: apt install python3-venv)" >&2
        exit 1
    fi
    if [ -x .venv/bin/python ]; then
        venv_python=.venv/bin/python
    else
        venv_python=.venv/Scripts/python.exe
    fi
fi

# the configuration (git-ignored): start from the example when there is none yet
if [ ! -f resources/googol.properties ]; then
    cp resources/googol.properties.example resources/googol.properties
    echo "setup: created resources/googol.properties from the example (edit GATEWAYS and BARRELS)"
fi

# 2. the requirements (python -m pip: the pip script of a venv can keep an old path)
echo "setup: installing the requirements"
if ! "$venv_python" -m pip install --quiet --disable-pip-version-check -r requirements.txt -r requirements.dev.txt -r "$root/app/tooling/scripts/requirements.txt"; then
    echo "setup: pip install failed" >&2
    exit 1
fi

# the shared code (app/shared/src) on the venv path, so no PYTHONPATH is needed to run the entry points
site_packages=$("$venv_python" -c "import sysconfig; print(sysconfig.get_paths()['purelib'])")
(cd ../../shared/src && pwd) > "$site_packages/googol_shared.pth"

# 3. the gRPC code (generate.sh uses PYTHON; Windows has its own script, like the git hooks)
echo "setup: generating the gRPC code"
case "$(uname -s)" in
    MINGW* | MSYS* | CYGWIN*)
        powershell.exe -NoProfile -ExecutionPolicy Bypass -File ../../shared/src/stubs/proto/generate.ps1
        ;;
    *)
        PYTHON=$venv_python sh ../../shared/src/stubs/proto/generate.sh
        ;;
esac
if [ $? -ne 0 ]; then
    echo "setup: generating the gRPC code failed" >&2
    exit 1
fi

# 4. the git hooks
if git -C "$root" rev-parse --show-toplevel >/dev/null 2>&1; then
    git -C "$root" config core.hooksPath .githooks
    chmod +x "$root"/.githooks/* "$root"/.githooks/steps/* 2>/dev/null
    echo "setup: git hooks on (core.hooksPath = .githooks)"
else
    echo "setup: not a git clone, git hooks skipped"
fi

echo "setup: done. Start the system as app/services/backend/docs/pages/installation.md says (Execução)."
