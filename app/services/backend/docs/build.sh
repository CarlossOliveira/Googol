#!/bin/sh
# Builds the documentation site (MkDocs) from the docstrings into docs/_build/site. Run from app/services/backend/ (CI does the same).
# Needs requirements.txt and docs/requirements.txt installed; PYTHON picks the interpreter (default: .venv's).
set -e
PYTHON="${PYTHON:-.venv/bin/python}"
export PYTHON
export NO_MKDOCS_2_WARNING=1  # Material's notice that MkDocs 1.x is unmaintained (Zensical is its successor)

./resources/src/stubs/proto/generate.sh
rm -rf docs/_build docs/_diagrams docs/pages/api
mkdir -p docs/_diagrams

# The import graph, grouped by layer (deps.py: full module names), then the class diagrams (pyreverse, as Mermaid):
# every class, then one diagram per service
"$PYTHON" docs/deps.py resources/src docs/_diagrams/dependencies.mmd
"$PYTHON" -c "from pylint import run_pyreverse; run_pyreverse()" -o mmd -p googol --source-roots resources/src -d docs/_diagrams \
    $(find resources/src -name '*.py' -not -path 'resources/src/stubs/*' | sort)
rm -f docs/_diagrams/packages_googol.mmd
for service in gateway downloader barrel client common; do
    "$PYTHON" -c "from pylint import run_pyreverse; run_pyreverse()" -o mmd -p "$service" --source-roots resources/src -d docs/_diagrams \
        $(find "resources/src/services/$service" -name '*.py' | sort)
    rm -f "docs/_diagrams/packages_$service.mmd"
done

# One API page per module (mkdocstrings reads the docstrings), then the site; --strict fails on any warning
"$PYTHON" docs/api_pages.py resources/src docs/pages/api
"$PYTHON" -m mkdocs build --strict -f mkdocs.yml
echo "docs in docs/_build/site/index.html"
