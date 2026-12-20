#!/bin/sh
# Run every tests/*.test.py and the tests of the shared code (app/shared/tests) and of the tooling (app/tooling/tests), one process each, and fail if any fails.
# Usage, from anywhere:  sh services/backend/tests/run_all.sh        (PYTHON=... picks the interpreter, default app/shared/.venv)
cd "$(dirname "$0")/.." || exit 1
python="${PYTHON:-$(cd ../../shared && pwd)/.venv/bin/python}"
# the backend's src/ and tests/, then the shared code and its tests (`import helpers`, `import shared_helpers`)
export PYTHONPATH=src:tests:../../shared/src:../../shared/tests  # run one alone with this PYTHONPATH and python <file>
failed=0
for test in tests/*.test.py ../../shared/tests/*.test.py ../../tooling/tests/*.test.py; do
    echo "== $test"
    "$python" "$test" || failed=1
done
if [ "$failed" -eq 0 ]; then
    echo "ALL TESTS PASSED"
else
    echo "SOME TESTS FAILED"
fi
exit "$failed"
