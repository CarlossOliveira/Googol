#!/bin/sh
# Builds the documentation site (MkDocs) from the docstrings into app/services/backend/docs/_build/site. Run from anywhere:
#   sh services/backend/resources/scripts/build_docs.sh      (CI runs it from app/services/backend/)
# Needs requirements.txt, requirements.dev.txt and docs/requirements.txt installed; PYTHON picks the interpreter (default: app/shared/.venv).
set -e
tools=$(cd "$(dirname "$0")" && pwd)
cd "$tools/../.."
PYTHON="${PYTHON:-$(cd ../../shared && pwd)/.venv/bin/python}"
export PYTHON
export NO_MKDOCS_2_WARNING=1  # Material's notice that MkDocs 1.x is unmaintained (Zensical is its successor)

../../shared/src/stubs/proto/generate.sh
rm -rf docs/_build docs/_diagrams docs/pages/api docs/pages/index.md
mkdir -p docs/_diagrams

# The root README is the home page: links to the other pages become relative, the rest point to GitHub
sed -e 's#](app/services/backend/docs/pages/#](#g' \
    -e 's#](\(app/\|\.github/\|SECURITY\.md\|LICENSE\)#](https://github.com/CarlossOliveira/Googol/blob/main/\1#g' \
    ../../../README.md > docs/pages/index.md

# The backend and the shared code (app/shared/src) are documented as one tree, so the tools below read one source root
src=docs/_build/src
mkdir -p "$src"
# without __pycache__: stale or unreadable .pyc files made cp fail and are useless to the tools
(cd src && tar -cf - --exclude=__pycache__ .) | tar -xf - -C "$src"
(cd ../../shared/src && tar -cf - --exclude=__pycache__ .) | tar -xf - -C "$src"

# The import graph, grouped by layer (deps.py: full module names), then the class diagrams (pyreverse, as Mermaid):
# every class, then one diagram per service
"$PYTHON" "$tools/deps.py" "$src" docs/_diagrams/dependencies.mmd
"$PYTHON" -c "from pylint import run_pyreverse; run_pyreverse()" -o mmd -p googol --source-roots "$src" -d docs/_diagrams \
    $(find "$src" -name '*.py' -not -path "$src/stubs/*" | sort)
rm -f docs/_diagrams/packages_googol.mmd
for service in gateway downloader barrel client common; do
    "$PYTHON" -c "from pylint import run_pyreverse; run_pyreverse()" -o mmd -p "$service" --source-roots "$src" -d docs/_diagrams \
        $(find "$src/services/$service" -name '*.py' | sort)
    rm -f "docs/_diagrams/packages_$service.mmd"
done

# One API page per module (mkdocstrings reads the docstrings), then the site; --strict fails on any warning
"$PYTHON" "$tools/api_pages.py" "$src" docs/pages/api
"$PYTHON" -m mkdocs build --strict -f mkdocs.yml
echo "docs in docs/_build/site/index.html"
