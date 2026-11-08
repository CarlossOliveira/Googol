# Regenerates googol_pb2.py and googol_pb2_grpc.py next to googol.proto (src/ is the import root).
# Works from any folder: it finds backend/ from this script's location.
# $env:PYTHON picks the interpreter; otherwise the first .venv found inside the repo is used.
$backend = [System.IO.Path]::GetFullPath((Join-Path $PSScriptRoot "../../../.."))

$python = $env:PYTHON
if (-not $python) {
    if ($env:OS -eq "Windows_NT") {
        $pythonInVenv = "Scripts\python.exe"
    } else {
        $pythonInVenv = "bin/python"
    }

    # The repo root is the first folder above backend/ that has a .git.
    $repoRoot = $backend
    while ($repoRoot -and -not (Test-Path (Join-Path $repoRoot ".git"))) {
        $repoRoot = Split-Path $repoRoot -Parent
    }
    if (-not $repoRoot) {
        $repoRoot = $backend
    }

    # shortcut: looks 4 levels below the repo root, deeper .venv folders are not found (use $env:PYTHON).
    $venvFolders = Get-ChildItem -Path $repoRoot -Directory -Filter ".venv" -Recurse -Depth 4 -Force -ErrorAction SilentlyContinue
    foreach ($venvFolder in $venvFolders) {
        $candidate = Join-Path $venvFolder.FullName $pythonInVenv
        if (Test-Path $candidate) {
            $python = $candidate
            break
        }
    }
    if (-not $python) {
        Write-Error "No .venv with a Python found inside $repoRoot. Create one or set `$env:PYTHON."
        exit 1
    }
}

Set-Location $backend
& $python -m grpc_tools.protoc -Iresources/src --python_out=resources/src --grpc_python_out=resources/src resources/src/stubs/proto/googol.proto
exit $LASTEXITCODE
