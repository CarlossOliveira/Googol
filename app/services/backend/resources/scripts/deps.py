"""deps: the import graph of the backend as a Mermaid flowchart, grouped by layer (run by build_docs.sh).

Reads the imports of every module under src/ (except the generated stubs) and draws one arrow per import, with full
module names (src/barrel.py and services/barrel/barrel.py are different modules), the layers as boxes and the
third-party libraries the backend depends on.

Usage, from app/services/backend/::

    python resources/scripts/deps.py src docs/_diagrams/dependencies.mmd
"""

import ast
import sys
from pathlib import Path

#: Third-party top-level packages shown in the graph (the standard library is left out), with their label.
EXTERNAL = {
    "grpc": "grpc",
    "google": "google.protobuf",
    "ZODB": "ZODB",
    "BTrees": "BTrees",
    "transaction": "transaction",
    "bs4": "BeautifulSoup (bs4)",
}
#: The groups, left to right (higher layers first), as (id, label).
GROUPS = [
    ("entry", "Pontos de entrada (src/*.py)"),
    ("layer3", "Camada 3 · ligação"),
    ("layer2", "Camada 2 · components"),
    ("layer1", "Camada 1 · common"),
    ("stubs", "Contrato gRPC (gerado)"),
    ("external", "Bibliotecas externas"),
]


def module_name(path: Path, src: Path) -> str:
    """Return the dotted name of a module."""
    return ".".join(path.relative_to(src).with_suffix("").parts)


def group_of(name: str) -> str:
    """Return the group a module belongs to."""
    if name.startswith("services.common."):
        return "layer1"
    if ".components." in name or ".types." in name:
        return "layer2"
    if name.startswith("services."):
        return "layer3"
    if name.startswith("stubs."):
        return "stubs"
    return "entry"


def imports_of(path: Path) -> list[str]:
    """Return what a module imports that matters for the graph.

    Returns:
        list[str]: Dotted names of the backend modules it imports, plus the labels of the third-party
        libraries (EXTERNAL) it imports; no repeats.
    """
    found: list[str] = []
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        names: list[str] = []
        if isinstance(node, ast.ImportFrom) and node.module:
            names.append(node.module)
        if isinstance(node, ast.Import):
            for alias in node.names:
                names.append(alias.name)
        for name in names:
            top = name.split(".")[0]
            if top in ("services", "stubs"):
                target = name
            elif top in EXTERNAL:
                target = EXTERNAL[top]
            else:
                continue
            if target not in found:
                found.append(target)
    return found


def node_id(name: str) -> str:
    """Return a Mermaid-safe id for a name.

    Returns:
        str: The name with every non-alphanumeric character replaced by "_".
    """
    safe = ""
    for character in name:
        if character.isalnum():
            safe += character
        else:
            safe += "_"
    return "n_" + safe


def graph(src: Path) -> str:
    """Build the Mermaid flowchart of the backend under src."""
    edges: list[tuple[str, str]] = []
    members: dict[str, list[str]] = {}
    for group, _ in GROUPS:
        members[group] = []
    for path in sorted(src.rglob("*.py")):
        name = module_name(path, src)
        if name.startswith("stubs."):
            continue  # generated code: shown as one box, the imports into it
        if name not in members[group_of(name)]:  # may already be there as the target of an earlier import
            members[group_of(name)].append(name)
        for target in imports_of(path):
            edges.append((name, target))
            if target in EXTERNAL.values():
                group = "external"
            else:
                group = group_of(target)
            if target not in members[group]:
                members[group].append(target)
    lines = ["flowchart LR"]  # layers left to right, each one a column: the arrows go right, never left
    for group, label in GROUPS:
        if not members[group]:
            continue
        lines.append('  subgraph %s["%s"]' % (group, label))
        lines.append("    direction TB")
        for name in members[group]:
            lines.append('    %s["%s"]' % (node_id(name), name))
        lines.append("  end")
    for source, target in edges:
        lines.append("  %s --> %s" % (node_id(source), node_id(target)))
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    Path(sys.argv[2]).write_text(graph(Path(sys.argv[1])), encoding="utf-8")
