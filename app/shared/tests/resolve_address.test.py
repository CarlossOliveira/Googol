"""Tests of resolve_address: a bare port at start-up means every interface and takes the listed local address."""

import unittest

from services.common.rpc.resolve_address import resolve_address


class ResolveAddressTest(unittest.TestCase):
    """resolve_address leaves full addresses alone and completes a bare port from the list."""

    def test_keeps_an_address_with_host(self) -> None:
        """An address with a host is returned as given, listed or not."""
        self.assertEqual(resolve_address("localhost:8000", ["localhost:8001"]), "localhost:8000")

    def test_bare_port_takes_the_listed_local_address(self) -> None:
        """8000 and :8000 become the listed local address with that port."""
        listed = ["localhost:8001", "localhost:8000"]
        self.assertEqual(resolve_address("8000", listed), "localhost:8000")
        self.assertEqual(resolve_address(":8001", listed), "localhost:8001")

    def test_ignores_other_machines(self) -> None:
        """A listed address on another machine (a TEST-NET-1 address here) is not this one."""
        self.assertEqual(resolve_address("8000", ["192.0.2.1:8000", "127.0.0.1:8000"]), "127.0.0.1:8000")
        self.assertEqual(resolve_address("8000", ["192.0.2.1:8000"]), "8000")

    def test_unlisted_or_ambiguous_port_stays_as_given(self) -> None:
        """No match, or two local matches, return the argument so the caller can report it."""
        self.assertEqual(resolve_address("9999", ["localhost:8000"]), "9999")
        self.assertEqual(resolve_address("8000", ["localhost:8000", "127.0.0.1:8000"]), "8000")


if __name__ == "__main__":
    unittest.main()
