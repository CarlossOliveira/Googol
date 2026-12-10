"""resolve_address: turn the address given at start-up into the one the config names.

Layer 1 (common). An instance is known by the exact text of its ``host:port`` in the config. A bare port means "every
interface": it takes the listed address with that port whose host is this machine.
"""

import socket


def is_local_host(host: str) -> bool:
    """Tell whether ``host`` names this machine: it resolves to an address that can be bound here."""
    try:
        infos = socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)
    except OSError:
        return False
    for family, kind, protocol, _name, sockaddr in infos:
        probe = socket.socket(family, kind, protocol)
        try:
            probe.bind((sockaddr[0], 0))
            return True
        except OSError:
            pass
        finally:
            probe.close()
    return False


def resolve_address(argument: str, listed: list[str]) -> str:
    """Return the address of an instance, given its command-line argument and the listed addresses.

    Args:
        argument (str): ``host:port``, or only a port (``8000`` or ``:8000``).
        listed (list[str]): Every ``host:port`` of the kind in the config.

    Returns:
        ``argument`` if it has a host. For a bare port, the only listed address with that port and a local host;
        ``argument`` unchanged if there is none or more than one (the caller says it is not listed).
    """
    host, _, port = argument.rpartition(":")
    if host != "":
        return argument
    matches: list[str] = []
    for address in listed:
        listed_host, _, listed_port = address.rpartition(":")
        if listed_port == port and is_local_host(listed_host):
            matches.append(address)
    if len(matches) == 1:
        return matches[0]
    return argument
