"""Resources: which instances each instance uses, read from the config.

Layer 1 (common). Every instance is known by its network location (host:port), never by a name. Keys::

    GATEWAYS=host:port,...            every instance of a kind (the key is the kind in capitals)
    BARRELS=host:port,...
    pool.<name>=host:port,...         a pool: a named group of instances
    <host:port>.<kind>=item,...       optional assignment: the instances of that kind the instance at host:port
                                      uses; each item is a host:port or a pool. Without one it uses every one.

Read through Config, so a change in the file counts at the next call, with nothing restarted.
"""


class Resources:
    """Instances, pools and assignments of a Config.

    Attributes:
        config (Config): Where they are read from, at every call.
    """

    def __init__(self, config):
        """Read instances from config.

        Args:
            config (Config): The configuration.
        """
        self.config = config

    def of(self, address, kind):
        """Return the instances of a kind that one instance uses.

        Args:
            address (str): host:port of the instance asking.
            kind (str): "gateways" or "barrels".

        Returns:
            list[str]: The host:port of its assignment (``<address>.<kind>``), or of every instance of the kind if it
            has none.

        Raises:
            KeyError: The kind's list (e.g. BARRELS) or a pool used in the assignment is missing.
        """
        key = address + "." + kind
        if self.config.has(key):
            return self._expand(self.config.get_list(key))
        return self.every(kind)

    def every(self, kind):
        """Return every instance of a kind.

        Args:
            kind (str): "gateways" or "barrels" (read from the key in capitals).

        Returns:
            list[str]: Their host:port.

        Raises:
            KeyError: The kind's list is missing.
        """
        return self._expand(self.config.get_list(kind.upper()))

    def _expand(self, items):
        """Replace pools by their members.

        Args:
            items (list[str]): host:port items and ``pool.<name>`` items.

        Returns:
            list[str]: host:port addresses, repeats dropped, order kept.

        Raises:
            KeyError: A pool is not defined.
        """
        addresses = []
        for item in items:
            if item.startswith("pool."):
                members = self.config.get_list(item)
            else:
                members = [item]
            for address in members:
                if address not in addresses:
                    addresses.append(address)
        return addresses
