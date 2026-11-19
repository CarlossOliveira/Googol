"""api_pages: one MkDocs page per backend module, plus an index grouped by layer (run by build_docs.sh).

Each page only holds the mkdocstrings directive (``::: module``); the content comes from the module's docstrings.

Usage, from app/services/backend/::

    python resources/scripts/api_pages.py src docs/pages/api
"""

import sys
from pathlib import Path

#: The sections of the index, in order, as (title, module prefix or "" for the entry points).
SECTIONS = [
    ("Gateway", "services.gateway."),
    ("Downloader", "services.downloader."),
    ("Barrel", "services.barrel."),
    ("Cliente", "services.client."),
    ("Componentes genéricos (camada 1)", "services.common."),
]


def modules(src):
    """Return the dotted names of the modules under src/services.

    Args:
        src (pathlib.Path): The import root (backend/src).

    Returns:
        list[str]: Sorted, e.g. "services.gateway.gateway".
    """
    names = []
    for path in sorted((src / "services").rglob("*.py")):
        names.append(".".join(path.relative_to(src).with_suffix("").parts))
    return names


def write_pages(src, out):
    """Write one page per module and the index.

    Args:
        src (pathlib.Path): The import root (backend/src).
        out (pathlib.Path): Folder of the API pages (created if missing).
    """
    out.mkdir(parents=True, exist_ok=True)
    names = modules(src)
    for name in names:
        (out / (name + ".md")).write_text("# `%s`\n\n::: %s\n" % (name, name), encoding="utf-8")
    lines = [
        "# API",
        "",
        "Gerada das docstrings (padrão Google) de cada módulo. Camada 3 = ligação, camada 2 = `components`, camada 1 ="
        " `common`. Os pontos de entrada (`src/*.py`) estão em [Pontos de entrada](../entry_points.md).",
    ]
    for title, prefix in SECTIONS:
        lines.append("")
        lines.append("## " + title)
        lines.append("")
        for name in names:
            if name.startswith(prefix):
                lines.append("- [`%s`](%s.md)" % (name, name))
    (out / "index.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


if __name__ == "__main__":
    write_pages(Path(sys.argv[1]), Path(sys.argv[2]))
