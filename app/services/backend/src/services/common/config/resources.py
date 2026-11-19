"""Resources: which instances exist, read from the config.

Layer 1 (common). Every instance is known by its network location (host:port), never by a name. Keys::

    GATEWAYS=host:port,...            every Gateway
    BARRELS=host:port,...             every Barrel

Every instance uses every instance of the kind it talks to. Read through Config, so a change in the file counts at
the next call, with nothing restarted.
"""


class Resources:
    """The Gateways and Barrels listed in a Config.

    Attributes:
        config (Config): Where they are read from, at every call.
    """

    def __init__(self, config):
        """Read instances from config.

        Args:
            config (Config): The configuration.
        """
        self.config = config

    def every(self, kind):
        """Return every instance of a kind.

        Args:
            kind (str): "gateways" or "barrels" (read from the key in capitals).

        Returns:
            list[str]: Their host:port, repeats dropped, in the config's order.

        Raises:
            KeyError: The kind's list is missing.
        """
        addresses = []
        for address in self.config.get_list(kind.upper()):
            if address not in addresses:
                addresses.append(address)
        return addresses
