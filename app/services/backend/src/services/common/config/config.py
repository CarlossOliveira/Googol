"""Config: the googol.properties file, re-read whenever it changes on disk.

Layer 1 (common): knows nothing about URLs, Gateways or Barrels. Every process reads its configuration through one
Config, so an instance added to (or moved in) the file is used at the next call, with nothing restarted.

A file may include another with ``include=<path>`` (relative to the file that has the line). The lines after an include
override what it gave, so a service's file can take the shared file and then change what differs on its machine. A
change in any file of the chain is seen by the next call too.
"""

import os
import threading
from pathlib import Path

#: The key that includes another file instead of setting a value.
INCLUDE = "include"


class Config:
    """A .properties file: ``key=value`` lines, ``#`` or ``!`` starting a comment line, ``include=<path>`` lines.

    get() always answers from the files as they are now: it compares each file's modification time with the one it
    read last and reads them all again when one differs. Thread-safe.
    """

    def __init__(self, path: str | Path) -> None:
        """Prepare to read path; nothing is read until the first get()."""
        self.path = path
        self.lock = threading.Lock()
        #: The modification time (ns) of every file read last, the included ones too.
        self.mtimes: dict[Path, int] = {}
        self.values: dict[str, str] = {}

    def has(self, key: str) -> bool:
        """Tell whether the file has a key right now.

        Returns:
            bool: True if the key is in the file.
        """
        try:
            self.get(key)
            return True
        except KeyError:
            return False

    def get(self, key: str) -> str:
        """Return the current value of a key, reading the files again first if one changed.

        If a file is missing for a moment (an editor replacing it while saving), the last version read is used.

        Raises:
            KeyError: The files do not have the key.
            OSError: The files were never read and cannot be read now.
            ValueError: The files include each other in a circle.
        """
        with self.lock:
            try:
                if self._changed():
                    self.values, self.mtimes = self._load()
            except OSError:
                if not self.values:
                    raise  # never read: there is no config at all
                # being replaced right now (an editor saving it): keep the last version until the next call
            return self.values[key]

    def get_list(self, key: str) -> list[str]:
        """Return a comma-separated value as a list, e.g. host:port addresses.

        Raises:
            KeyError: The file does not have the key.
        """
        items = []
        for item in self.get(key).split(","):
            if item.strip():
                items.append(item.strip())
        return items

    def _changed(self) -> bool:
        """Tell whether a file must be read again: nothing was read yet, or a file's time is not the one read.

        Raises:
            OSError: A file that was read cannot be looked at now.
        """
        if not self.mtimes:
            return True
        for path, mtime in self.mtimes.items():
            if os.stat(path).st_mtime_ns != mtime:
                return True
        return False

    def _load(self) -> tuple[dict[str, str], dict[Path, int]]:
        """Read the file and what it includes. Call with lock held.

        Returns:
            tuple[dict[str, str], dict[Path, int]]: The values, and the modification time of every file read.

        Raises:
            OSError: A file cannot be read.
            ValueError: The files include each other in a circle.
        """
        values: dict[str, str] = {}
        mtimes: dict[Path, int] = {}
        self._read_file(Path(self.path).resolve(), values, mtimes, [])
        return values, mtimes

    def _read_file(self, path: Path, values: dict[str, str], mtimes: dict[Path, int], chain: list[Path]) -> None:
        """Add the lines of one file to values, following its includes where they are.

        Args:
            path (pathlib.Path): The file, resolved.
            values (dict[str, str]): Where the values go; a later line replaces an earlier one.
            mtimes (dict[pathlib.Path, int]): Where the file's modification time goes (taken before reading it).
            chain (list[pathlib.Path]): The files that include this one, to catch a circle.
        """
        if path in chain:
            raise ValueError("config files include each other in a circle: %s" % path)
        mtimes[path] = os.stat(path).st_mtime_ns
        with open(path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith(("#", "!")):
                    key, _, value = line.partition("=")
                    if key.strip() == INCLUDE:
                        self._read_file((path.parent / value.strip()).resolve(), values, mtimes, [*chain, path])
                    else:
                        values[key.strip()] = value.strip()
