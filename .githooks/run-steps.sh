#!/bin/sh
# Orchestrator of the git hooks: the override, the switches in automation.config.yml and the order of the steps.
# Usage: run-steps.sh <old> <new>   (the two revisions the steps compare)
# Each step lives in its own file in steps/ and reads its own config. SKIP_GITHOOKS=1 skips everything once.
# Needs PyYAML (pip install -r scripts/requirements.txt). An invalid automation.config.yml aborts here.
cd "$(git rev-parse --show-toplevel)" || exit 0

if [ -n "$SKIP_GITHOOKS" ]; then
    exit 0
fi

# The interpreter that reads automation.config.yml: PYTHON, else the project's venv, else the one on the PATH.
python=$PYTHON
if [ -z "$python" ]; then
    for candidate in backend/.venv/bin/python backend/.venv/Scripts/python.exe; do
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
export GITHOOKS_PYTHON=$python

enabled=$("$python" scripts/automation_config.py get hooks.regenerateStubs.enabled) || exit 1
if [ "$enabled" = "true" ]; then
    "$(dirname "$0")/steps/regenerate-stubs.sh" "$1" "$2"
fi
