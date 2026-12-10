#!/bin/sh
# Run every tests/*.test.py and the tests of the shared code (app/shared/tests), one process each, then the JavaScript tests (tests/js, Node 20+), and fail if any fails.
# Usage, from anywhere:  sh services/frontend/tests/run_all.sh   (PYTHON=... picks the interpreter, default app/shared/.venv)
cd "$(dirname "$0")/.." || exit 1
python="${PYTHON:-$(cd ../../shared && pwd)/.venv/bin/python}"
# the frontend's src/ and tests/, then the backend's (its common pieces and its test helpers: Barrels, Web server)
export PYTHONPATH=src:tests:../../shared/src:../../shared/tests:../backend/src:../backend/tests
failed=0
for test in tests/*.test.py ../../shared/tests/*.test.py; do
    echo "== $test"
    "$python" "$test" || failed=1
done
echo "== tests/js (node --test)"
node --test tests/js/*.test.mjs || failed=1
if [ "$failed" -eq 0 ]; then
    echo "ALL TESTS PASSED"
else
    echo "SOME TESTS FAILED"
fi
exit "$failed"
