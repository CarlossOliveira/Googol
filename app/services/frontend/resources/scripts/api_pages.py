"""api_pages: one MkDocs page per module of the Web server, plus an index grouped by layer (run by build_docs.sh).

Each page only holds the mkdocstrings directive (``::: module``); the content comes from the module's docstrings.

Usage, from app/services/frontend/::

    python resources/scripts/api_pages.py src docs/pages/api
"""

import sys
from pathlib import Path

#: The sections of the index, in order, as (title, module prefix).
SECTIONS = [
    ("Controladores (camada 3)", "web.controllers."),
    ("Aplicação (camada 3)", "web.app"),
    ("Componentes (camada 2)", "web.components."),
    ("Tipos (camada 2)", "web.types."),
    ("Componentes genéricos (camada 1)", "web.common."),
]


def modules(src: Path) -> list[str]:
    """Return the dotted names of the modules under src/web."""
    names: list[str] = []
    for path in sorted((src / "web").rglob("*.py")):
        names.append(".".join(path.relative_to(src).with_suffix("").parts))
    return names


def write_pages(src: Path, out: Path) -> None:
    """Write one page per module and the index."""
    out.mkdir(parents=True, exist_ok=True)
    names = modules(src)
    for name in names:
        (out / (name + ".md")).write_text("# `%s`\n\n::: %s\n" % (name, name), encoding="utf-8")
    lines = [
        "# API",
        "",
        "Gerada das docstrings (padrão Google) de cada módulo. Camada 3 = controladores e `app`, camada 2 = `components` e"
        " `types`, camada 1 = `common`. O ponto de entrada (`src/webserver.py`) está em"
        " [Pontos de entrada](../entry_points.md).",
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
