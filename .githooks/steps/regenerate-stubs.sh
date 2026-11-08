#!/bin/sh
# Regenerates the gRPC code when the .proto changed between two revisions.
# Usage: regenerate-stubs.sh <old> <new>   (the two revisions to compare)
# Run straight from the git hooks (post-commit, post-merge, post-rewrite). The switch (hooks.regenerateStubs.enabled)
# and the paths (hooks.regenerateStubs.config) come from automation.config.yml; SKIP_GITHOOKS=1 skips it once.
# Reading automation.config.yml needs PyYAML: the first time it is missing, this installs app/tooling/scripts/requirements.txt.
# An invalid automation.config.yml (or a failed install) aborts here; a git hook after the fact never undoes the git
# command that triggered it.
cd "$(git rev-parse --show-toplevel)" || exit 0

if [ -n "$SKIP_GITHOOKS" ]; then
    exit 0
fi

# The interpreter that reads automation.config.yml: PYTHON, else the project's venv, else the one on the PATH.
python=$PYTHON
if [ -z "$python" ]; then
    for candidate in app/services/backend/.venv/bin/python app/services/backend/.venv/Scripts/python.exe; do
        if [ -x "$candidate" ]; then
            python=$candidate
            break
        fi
    done
fi
if [ -z "$python" ]; then
    if command -v python3 >/dev/null 2>&1; then
        python=python3
    else
        python=python
    fi
fi

# PyYAML reads automation.config.yml. Missing: install it (and whatever else scripts/ needs) with that interpreter.
if ! "$python" -c "import yaml" >/dev/null 2>&1; then
    echo "githook: PyYAML missing, installing app/tooling/scripts/requirements.txt with $python"
    if ! "$python" -m pip install --quiet --disable-pip-version-check -r app/tooling/scripts/requirements.txt; then
        # A Python from Homebrew (macOS) or a distro refuses a global pip install (PEP 668): use the project's venv.
        echo "githook: install failed. Create app/services/backend/.venv (see the README) and run: app/services/backend/.venv/bin/python -m pip install -r app/tooling/scripts/requirements.txt, or set PYTHON" >&2
        exit 1
    fi
fi

get() {
    "$python" app/tooling/scripts/automation_config.py get "hooks.regenerateStubs.$1"
}
enabled=$(get enabled) || exit 1
if [ "$enabled" != "true" ]; then
    exit 0
fi
proto=$(get config.proto) || exit 1
generate_sh=$(get config.generateSh) || exit 1
generate_ps1=$(get config.generatePs1) || exit 1

changed=$(git diff --name-only "$1" "$2" -- "$proto" 2>/dev/null)
if [ -z "$changed" ]; then
    echo "githook: $proto unchanged, nothing to regenerate"
    exit 0
fi

echo "githook: $proto changed, regenerating the gRPC code"
case "$(uname -s)" in
    MINGW* | MSYS* | CYGWIN*)
        powershell.exe -NoProfile -ExecutionPolicy Bypass -File "$generate_ps1"
        ;;
    *)
        sh "$generate_sh"
        ;;
esac
if [ $? -ne 0 ]; then
    echo "githook: generate failed, run $generate_sh (or $generate_ps1) by hand" >&2
else
    echo "githook: gRPC code regenerated"
fi
exit 0
