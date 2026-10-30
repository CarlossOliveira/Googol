#!/bin/sh
# Regenerates the gRPC code when the .proto changed between two revisions.
# Usage: regenerate-stubs.sh <old> <new>
# Called by run-steps.sh, which has already checked the switch. Paths come from hooks.regenerateStubs.config in
# automation.config.yml. Never fails the git command that triggered it.
cd "$(git rev-parse --show-toplevel)" || exit 0

get() {
    "$GITHOOKS_PYTHON" scripts/automation_config.py get "hooks.regenerateStubs.config.$1"
}
proto=$(get proto) || exit 1
generate_sh=$(get generateSh) || exit 1
generate_ps1=$(get generatePs1) || exit 1

changed=$(git diff --name-only "$1" "$2" -- "$proto" 2>/dev/null)
if [ -z "$changed" ]; then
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
fi
exit 0
