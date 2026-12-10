"""split_config_flag: take the optional ``--config <file>`` flag out of a command line.

Layer 1 (common). Every entry point (Gateway, Barrel, Downloader, client, Web server) accepts the flag, so they all
split it the same way.
"""

from pathlib import Path

#: The flag that names the configuration file.
FLAG = "--config"


def split_config_flag(arguments: list[str], default: Path) -> tuple[Path, list[str]]:
    """Return the configuration file and the arguments left once the flag is removed.

    Accepts ``--config FILE`` and ``--config=FILE``, anywhere in the list. The last one wins. A relative FILE is
    relative to the current directory.

    Returns:
        tuple[Path, list[str]]: the file named by the flag, or ``default`` if there is none, and the other arguments
        in their order.

    Raises:
        SystemExit: the flag has no file after it.
    """
    path = default
    rest: list[str] = []
    index = 0
    while index < len(arguments):
        argument = arguments[index]
        value: str | None = None
        if argument == FLAG:
            if index + 1 < len(arguments):
                value = arguments[index + 1]
            index += 2
        elif argument.startswith(FLAG + "="):
            value = argument[len(FLAG) + 1 :]
            index += 1
        else:
            rest.append(argument)
            index += 1
            continue
        if not value:
            raise SystemExit(FLAG + " needs a file path")
        path = Path(value)
    return path, rest
