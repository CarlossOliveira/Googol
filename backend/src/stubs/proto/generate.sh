#!/bin/sh
# Run from backend/: regenerates googol_pb2.py and googol_pb2_grpc.py next to googol.proto (src/ is the import root).
# PYTHON picks the interpreter (default: the project's .venv).
"${PYTHON:-.venv/bin/python}" -m grpc_tools.protoc -Isrc --python_out=src --grpc_python_out=src src/stubs/proto/googol.proto
