#!/bin/sh
# Builds the Web server documentation site (MkDocs) from the docstrings into app/services/frontend/docs/_build/site.
# Run from anywhere:  sh app/services/frontend/resources/scripts/build_docs.sh
# Needs the backend's gRPC code (app/services/backend/scripts/setup.sh) and, installed in the same environment, the
# backend's requirements.txt and requirements.dev.txt, the frontend's requirements.txt and docs/requirements.txt.
# PYTHON picks the interpreter (default: the backend's .venv).
set -e
tools=$(cd "$(dirname "$0")" && pwd)
cd "$tools/../.."
PYTHON="${PYTHON:-$(cd ../backend && pwd)/.venv/bin/python}"
export NO_MKDOCS_2_WARNING=1  # Material's notice that MkDocs 1.x is unmaintained (Zensical is its successor)

if [ ! -f ../../shared/src/stubs/proto/googol_pb2.py ]; then
    echo "gRPC code missing: run app/services/backend/scripts/setup.sh first" >&2
    exit 1
fi
rm -rf docs/_build docs/_diagrams docs/pages/api
mkdir -p docs/_diagrams

# The import graph, grouped by layer, then the class diagram (pyreverse, as Mermaid)
"$PYTHON" "$tools/deps.py" src docs/_diagrams/dependencies.mmd
"$PYTHON" -c "from pylint import run_pyreverse; run_pyreverse()" -o mmd -p web \
    --source-roots src:../../shared/src:../backend/src -d docs/_diagrams $(find src/web -name '*.py' | sort)
rm -f docs/_diagrams/packages_web.mmd

# One API page per module (mkdocstrings reads the docstrings), then the site; --strict fails on any warning
"$PYTHON" "$tools/api_pages.py" src docs/pages/api
"$PYTHON" -m mkdocs build --strict -f mkdocs.yml
echo "docs in docs/_build/site/index.html"
