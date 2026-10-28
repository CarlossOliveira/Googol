# Run from backend/: regenerates googol_pb2.py and googol_pb2_grpc.py next to googol.proto (src/ is the import root).
# $env:PYTHON picks the interpreter (default: the project's .venv).
$python = $env:PYTHON
if (-not $python) {
    if ($env:OS -eq "Windows_NT") {
        $python = ".venv\Scripts\python.exe"
    } else {
        $python = ".venv/bin/python"
    }
}

& $python -m grpc_tools.protoc -Isrc --python_out=src --grpc_python_out=src src/stubs/proto/googol.proto
exit $LASTEXITCODE
