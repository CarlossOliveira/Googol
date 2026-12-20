"""Reader of automation.config.yml, the one file that turns git hooks and CI workflows on and off.

Usage:
    python app/tooling/scripts/automation_config.py get <dotted.path>    print one value (true/false for a switch)
    python app/tooling/scripts/automation_config.py github <workflow>    print the enabled= and jobs= lines for $GITHUB_OUTPUT
    python app/tooling/scripts/automation_config.py check                validate the file and print nothing

Nothing has a default: an invalid file is an error (exit 1), so a typo can never leave something that looks off
while it is on.
"""

import json
import re
import sys
from pathlib import Path

import yaml

#: The file this script reads, at the repository root.
CONFIG_PATH = Path(__file__).resolve().parents[3] / "automation.config.yml"

#: What the validated file holds: blocks of blocks, switches (bool) and texts (str).
type Block = dict[str, Block | bool | str]

#: A schema: a dict is a block whose keys must be exactly these; a type is a value of that type.
type Shape = dict[str, Shape | type]

#: The schema.
SHAPE: Shape = {
    "hooks": {
        "regenerateStubs": {
            "enabled": bool,
            "config": {
                "proto": str,
                "generateSh": str,
                "generatePs1": str,
            },
        },
    },
    "workflows": {
        "CI": {
            "enabled": bool,
            "jobs": {
                "lint": {"enabled": bool},
                "types": {"enabled": bool},
                "tests": {"enabled": bool},
                "frontend": {"enabled": bool},
            },
        },
        "PR": {
            "enabled": bool,
            "jobs": {
                "issue-link": {"enabled": bool},
            },
        },
        "docs": {
            "enabled": bool,
            "jobs": {
                "build": {"enabled": bool},
                "deploy": {"enabled": bool},
            },
        },
    },
}

BOOL_TAG = "tag:yaml.org,2002:bool"


class ConfigError(Exception):
    """The configuration file is missing, unreadable or does not match SHAPE."""


class StrictLoader(yaml.SafeLoader):
    """YAML loader where only true and false are booleans (plain PyYAML also reads yes, no, on and off)."""


def _restrict_booleans() -> None:
    """Replace the loader's boolean rule by one that only accepts true and false."""
    kept_rules: dict[str, list[tuple[str, re.Pattern[str]]]] = {}
    for first_char, rules in yaml.SafeLoader.yaml_implicit_resolvers.items():
        kept_rules[first_char] = []
        for tag, pattern in rules:
            if tag != BOOL_TAG:
                kept_rules[first_char].append((tag, pattern))
    StrictLoader.yaml_implicit_resolvers = kept_rules
    StrictLoader.add_implicit_resolver(BOOL_TAG, re.compile(r"^(?:true|false)$"), list("tf"))


_restrict_booleans()


def _join(where: str, key: object) -> str:
    """Return the dotted path of a key inside the block at `where`."""
    if where == "":
        return str(key)
    return where + "." + str(key)


def validate(value: object, shape: Shape | type, where: str = "") -> None:
    """Check that `value` matches `shape`, raising ConfigError at the first difference.

    Args:
        value (object): What the YAML file holds at this point.
        shape (dict | type): A block (exact keys) or the type of a value.
        where (str): Dotted path of this point, for the error message.

    Raises:
        ConfigError: A key is missing or unknown, or a value has the wrong type.
    """
    if isinstance(shape, dict):
        if not isinstance(value, dict):
            raise ConfigError(f"{where or 'root'}: expected a block")
        for key in value:
            if key not in shape:
                raise ConfigError(f"{_join(where, key)}: unknown key")
        for key in shape:
            if key not in value:
                raise ConfigError(f"{_join(where, key)}: missing key")
            validate(value[key], shape[key], _join(where, key))
        return
    if type(value) is not shape:
        raise ConfigError(f"{where}: expected {shape.__name__}, got {value!r}")


def load(path: Path = CONFIG_PATH) -> Block:
    """Read and validate the configuration file.

    Args:
        path (Path): The YAML file.

    Returns:
        dict: The validated configuration.

    Raises:
        ConfigError: The file cannot be read, is not valid YAML or does not match SHAPE.
    """
    try:
        text = Path(path).read_text(encoding="utf-8")
        loaded: object = yaml.load(text, Loader=StrictLoader)
    except (OSError, yaml.YAMLError) as error:
        raise ConfigError(str(error)) from error
    validate(loaded, SHAPE)
    if not isinstance(loaded, dict):  # validate has checked it; this tells the type checker
        raise ConfigError("root: expected a block")
    return loaded


def get_value(config: Block, dotted_path: str) -> str:
    """Return one value as text, the way a shell script wants it.

    Args:
        config (dict): The validated configuration.
        dotted_path (str): For example ``hooks.regenerateStubs.enabled``.

    Returns:
        str: ``true``/``false`` for a switch, the text for a string.

    Raises:
        ConfigError: The path does not exist or points to a whole block.
    """
    value: Block | bool | str = config
    for key in dotted_path.split("."):
        if not isinstance(value, dict) or key not in value:
            raise ConfigError(f"{dotted_path}: no such key")
        value = value[key]
    if isinstance(value, dict):
        raise ConfigError(f"{dotted_path}: is a block, not a value")
    if isinstance(value, bool):
        return json.dumps(value)
    return value


def _block(value: Block | bool | str, where: str) -> Block:
    """Return `value` as a block, or raise ConfigError if it is a switch or a text."""
    if not isinstance(value, dict):
        raise ConfigError(f"{where}: expected a block")
    return value


def github_outputs(config: Block, workflow: str) -> list[str]:
    """Return the lines a workflow's ``config`` job appends to $GITHUB_OUTPUT.

    Args:
        config (dict): The validated configuration.
        workflow (str): The workflow's key under ``workflows``.

    Returns:
        list[str]: ``enabled=true|false`` and ``jobs={"<id>": true|false, ...}`` (JSON on one line).

    Raises:
        ConfigError: There is no such workflow in the file.
    """
    workflows = _block(config["workflows"], "workflows")
    if workflow not in workflows:
        raise ConfigError(f"workflows.{workflow}: no such workflow")
    block = _block(workflows[workflow], "workflows." + workflow)
    jobs: dict[str, bool | str | Block] = {}
    for job_id, job in _block(block["jobs"], "jobs").items():
        jobs[job_id] = _block(job, job_id)["enabled"]
    return [
        "enabled=" + json.dumps(block["enabled"]),
        "jobs=" + json.dumps(jobs, separators=(",", ":")),
    ]


def main(argv: list[str]) -> int:
    """Run one command.

    Args:
        argv (list[str]): The command line, program name first.

    Returns:
        int: Exit code: 0 ok, 1 invalid configuration, 2 wrong usage.
    """
    command = ""
    if len(argv) > 1:
        command = argv[1]
    try:
        config = load()
        if command == "get" and len(argv) == 3:
            print(get_value(config, argv[2]))
        elif command == "github" and len(argv) == 3:
            for line in github_outputs(config, argv[2]):
                print(line)
        elif command == "check" and len(argv) == 2:
            pass
        else:
            print(__doc__, file=sys.stderr)
            return 2
    except ConfigError as error:
        print(f"automation.config.yml: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
