#!/bin/sh
# Regenerates googol_pb2.py and googol_pb2_grpc.py next to googol.proto (src/ is the import root).
# Works from any folder: it finds backend/ from this script's location.
# PYTHON picks the interpreter; otherwise the first .venv found inside the repo is used.
backend=$(cd "$(dirname "$0")/../../../.." && pwd)

python=$PYTHON
if [ -z "$python" ]; then
    # The repo root is the first folder above backend/ that has a .git.
    repo_root=$backend
    while [ ! -e "$repo_root/.git" ] && [ "$repo_root" != "/" ]; do
        repo_root=$(dirname "$repo_root")
    done
    if [ ! -e "$repo_root/.git" ]; then
        repo_root=$backend
    fi

    # shortcut: looks 4 levels below the repo root, deeper .venv folders are not found (use PYTHON).
    python=$(find "$repo_root" -maxdepth 6 -path "*/.venv/bin/python" 2>/dev/null | head -n 1)
    if [ -z "$python" ]; then
        echo "No .venv with a Python found inside $repo_root. Create one or set PYTHON." >&2
        exit 1
    fi
fi

cd "$backend" || exit 1
"$python" -m grpc_tools.protoc -Iresources/src --python_out=resources/src --grpc_python_out=resources/src resources/src/stubs/proto/googol.proto
