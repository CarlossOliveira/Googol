#!/bin/sh
# Regenerates googol_pb2.py and googol_pb2_grpc.py next to googol.proto (src/ is the import root).
# Works from any folder: it finds app/shared/ from this script's location.
# PYTHON picks the interpreter; otherwise the first .venv found inside the repo is used.
shared=$(cd "$(dirname "$0")/../../.." && pwd)

python=$PYTHON
if [ -z "$python" ]; then
    # The repo root is the first folder above shared/ that has a .git.
    repo_root=$shared
    while [ ! -e "$repo_root/.git" ] && [ "$repo_root" != "/" ]; do
        repo_root=$(dirname "$repo_root")
    done
    if [ ! -e "$repo_root/.git" ]; then
        repo_root=$shared
    fi

    # ponytail: looks 4 levels below the repo root, deeper .venv folders are not found (use PYTHON).
    python=$(find "$repo_root" -maxdepth 6 -path "*/.venv/bin/python" 2>/dev/null | head -n 1)
    if [ -z "$python" ]; then
        echo "No .venv with a Python found inside $repo_root. Create one or set PYTHON." >&2
        exit 1
    fi
fi

# a relative PYTHON (like .venv/bin/python) is relative to where the caller is, so fix it before the cd
case "$python" in
    */*) python=$(cd "$(dirname "$python")" && pwd)/$(basename "$python") ;;
esac

cd "$shared" || exit 1
"$python" -m grpc_tools.protoc -Isrc --python_out=src --pyi_out=src --grpc_python_out=src src/stubs/proto/googol.proto
