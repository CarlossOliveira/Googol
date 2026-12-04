#!/bin/sh
# Create the frontend .venv, install its requirements and make sure the backend's gRPC code exists.
# Usage, from anywhere:  sh app/services/frontend/scripts/setup.sh   (PYTHON=... picks the interpreter, default python3)
set -e
cd "$(dirname "$0")/.."
"${PYTHON:-python3}" -m venv .venv
.venv/bin/python -m pip install -r requirements.txt -r requirements.dev.txt
if [ ! -f ../backend/src/stubs/proto/googol_pb2.py ]; then
    echo "gRPC code missing: run app/services/backend/scripts/setup.sh first" >&2
    exit 1
fi
if [ ! -f resources/googol.properties ]; then
    cp resources/googol.properties.example resources/googol.properties
fi
