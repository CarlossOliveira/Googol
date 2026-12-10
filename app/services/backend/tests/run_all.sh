#!/bin/sh
# Run every tests/*.test.py, one process each, and fail if any fails.
# Usage, from anywhere:  sh app/services/backend/tests/run_all.sh        (PYTHON=... picks the interpreter, default app/services/backend/.venv)
cd "$(dirname "$0")/.." || exit 1
python="${PYTHON:-.venv/bin/python}"
export PYTHONPATH=src:../../shared/src  # the tests import from src/ and the shared code (run one alone with: PYTHONPATH=src:../../shared/src python tests/<name>.test.py)
failed=0
for test in tests/*.test.py; do
    echo "== $test"
    "$python" "$test" || failed=1
done
if [ "$failed" -eq 0 ]; then
    echo "ALL TESTS PASSED"
else
    echo "SOME TESTS FAILED"
fi
exit "$failed"
