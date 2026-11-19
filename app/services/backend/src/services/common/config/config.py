"""Config: the googol.properties file, re-read whenever it changes on disk.

Layer 1 (common): knows nothing about URLs, Gateways or Barrels. Every process reads its configuration through one
Config, so an instance added to (or moved in) the file is used at the next call, with nothing restarted.
"""

import os
import threading


class Config:
    """A .properties file: ``key=value`` lines, ``#`` or ``!`` starting a comment line.

    get() always answers from the file as it is now: it compares the file's modification time with the one it read
    last and reads it again when they differ. Thread-safe.

    Attributes:
        path (str | pathlib.Path): The file.
        lock (threading.Lock): Guards mtime and values.
        mtime (int | None): Modification time (ns) of the version in values; None before the first read.
        values (dict[str, str]): The keys and values of that version.
    """

    def __init__(self, path):
        """Prepare to read path; nothing is read until the first get().

        Args:
            path (str | pathlib.Path): The .properties file.
        """
        self.path = path
        self.lock = threading.Lock()
        self.mtime = None
        self.values = {}

    def has(self, key):
        """Tell whether the file has a key right now.

        Args:
            key (str): The key.

        Returns:
            bool: True if the key is in the file.
        """
        try:
            self.get(key)
            return True
        except KeyError:
            return False

    def get(self, key):
        """Return the current value of a key, reading the file again first if it changed.

        If the file is missing for a moment (an editor replacing it while saving), the last version read is used.

        Args:
            key (str): The key.

        Returns:
            str: Its value, without surrounding spaces.

        Raises:
            KeyError: The file does not have the key.
            OSError: The file was never read and cannot be read now.
        """
        with self.lock:
            try:
                mtime = os.stat(self.path).st_mtime_ns
                if mtime != self.mtime:
                    self.values = self._read()
                    self.mtime = mtime
            except OSError:
                if not self.values:
                    raise  # never read: there is no config at all
                # being replaced right now (an editor saving it): keep the last version until the next call
            return self.values[key]

    def get_list(self, key):
        """Return a comma-separated value as a list, e.g. host:port addresses.

        Args:
            key (str): The key.

        Returns:
            list[str]: The items, stripped, empty ones dropped.

        Raises:
            KeyError: The file does not have the key.
        """
        items = []
        for item in self.get(key).split(","):
            if item.strip():
                items.append(item.strip())
        return items

    def _read(self):
        """Read the whole file. Call with lock held.

        Returns:
            dict[str, str]: Every key and value; comment and empty lines skipped.

        Raises:
            OSError: The file cannot be read.
        """
        values = {}
        with open(self.path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith(("#", "!")):
                    key, _, value = line.partition("=")
                    values[key.strip()] = value.strip()
        return values
