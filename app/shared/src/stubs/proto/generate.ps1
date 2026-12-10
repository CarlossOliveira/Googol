# Regenerates googol_pb2.py and googol_pb2_grpc.py next to googol.proto (src/ is the import root).
# Works from any folder: it finds app/shared/ from this script's location.
# $env:PYTHON picks the interpreter; otherwise the first .venv found inside the repo is used.
$shared = [System.IO.Path]::GetFullPath((Join-Path $PSScriptRoot "../../.."))

$python = $env:PYTHON
if (-not $python) {
    if ($env:OS -eq "Windows_NT") {
        $pythonInVenv = "Scripts\python.exe"
    } else {
        $pythonInVenv = "bin/python"
    }

    # The repo root is the first folder above shared/ that has a .git.
    $repoRoot = $shared
    while ($repoRoot -and -not (Test-Path (Join-Path $repoRoot ".git"))) {
        $repoRoot = Split-Path $repoRoot -Parent
    }
    if (-not $repoRoot) {
        $repoRoot = $shared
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

# a relative $env:PYTHON is relative to where the caller is, so fix it before the Set-Location
if (Test-Path $python) {
    $python = (Resolve-Path $python).Path
}

Set-Location $shared
& $python -m grpc_tools.protoc -Isrc --python_out=src --pyi_out=src --grpc_python_out=src src/stubs/proto/googol.proto
exit $LASTEXITCODE
