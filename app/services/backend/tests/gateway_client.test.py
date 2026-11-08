"""Tests of GatewayClient: the client's failover between Gateways, with retries (enunciado 5.1)."""

import itertools
import unittest
from unittest import mock

import grpc


import helpers
from services.client.components.gateway_client import GatewayClient

#: Rounds a GatewayClient makes when it is not told otherwise.
ROUNDS = 3
UNAVAILABLE = grpc.StatusCode.UNAVAILABLE


class FakeStream:
    """A server-streaming call: some messages, then maybe an error.

    Attributes:
        messages (list[str]): What it streams.
        error (grpc.RpcError | None): Raised after the messages, if set.
    """

    def __init__(self, messages, error):
        """Keep what to stream.

        Args:
            messages (list[str]): What it streams.
            error (grpc.RpcError | None): Raised after the messages, if set.
        """
        self.messages = messages
        self.error = error

    def __iter__(self):
        """Stream the messages, then fail if told to.

        Yields:
            str: Each message.

        Raises:
            grpc.RpcError: The error, if one was given.
        """
        yield from self.messages
        if self.error is not None:
            raise self.error

    def cancel(self):
        """Do nothing (there is no network call to cancel)."""


class FakeGateway:
    """A GatewayStub that answers from a script.

    Attributes:
        outcomes (list[object]): What each Search does, in order: an exception is raised, anything else returned. The
            last one repeats.
        streams (list[tuple[list[str], grpc.RpcError | None]]): What each WatchStats call streams, in order.
        calls (int): How many Search calls were made.
    """

    def __init__(self, outcomes=("ok",), streams=()):
        """Keep the script.

        Args:
            outcomes (Iterable[object]): What each Search does.
            streams (Iterable[tuple]): What each WatchStats streams.
        """
        self.outcomes = list(outcomes)
        self.streams = list(streams)
        self.calls = 0

    def Search(self, request, timeout=None):
        """Do the next scripted outcome.

        Args:
            request (object): Ignored.
            timeout (float | None): Ignored.

        Returns:
            object: The outcome, if it is not an exception.

        Raises:
            grpc.RpcError: If the outcome is an exception.
        """
        self.calls += 1
        if len(self.outcomes) > 1:
            outcome = self.outcomes.pop(0)
        else:
            outcome = self.outcomes[0]
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    def WatchStats(self, request):
        """Start the next scripted stream.

        Args:
            request (object): Ignored.

        Returns:
            FakeStream: The stream.
        """
        messages, error = self.streams.pop(0)
        return FakeStream(messages, error)


class GatewayClientTest(unittest.TestCase):
    """GatewayClient tries the Gateways in order and retries rounds with growing pauses."""

    def setUp(self):
        """Patch the pauses so the tests do not wait."""
        patcher = mock.patch("services.client.components.gateway_client.time.sleep")
        self.sleep = patcher.start()
        self.addCleanup(patcher.stop)
        self.addresses = []

    def gateways(self):
        """Return the client's Gateways right now.

        Returns:
            list[str]: Their host:port.
        """
        return list(self.addresses)

    def client(self, gateways):
        """Build a client whose Gateways are fakes.

        Args:
            gateways (dict[str, FakeGateway]): host:port and fake, in the client's order.

        Returns:
            GatewayClient: The client.
        """
        self.addresses = list(gateways)
        client = GatewayClient(self.gateways, 1)
        client.stubs = helpers.FakeStubs(gateways)
        return client

    def test_first_gateway_answers(self):
        """When the first Gateway answers, the others are not bothered."""
        first, second = FakeGateway(["one"]), FakeGateway(["two"])
        self.assertEqual(self.client({"a:1": first, "b:2": second}).call("Search", None), "one")
        self.assertEqual(second.calls, 0)

    def test_next_gateway_when_one_is_down(self):
        """A Gateway that is down, too slow, full or without Barrels is skipped."""
        for status in (UNAVAILABLE, grpc.StatusCode.DEADLINE_EXCEEDED, grpc.StatusCode.RESOURCE_EXHAUSTED):
            broken, good = FakeGateway([helpers.FakeRpcError(status)]), FakeGateway(["two"])
            self.assertEqual(self.client({"a:1": broken, "b:2": good}).call("Search", None), "two", status)
            self.assertEqual(broken.calls, 1)

    def test_other_errors_are_not_retried(self):
        """An error that is not 'down' (a bad request) is shown at once, without trying the next Gateway."""
        bad, good = FakeGateway([helpers.FakeRpcError(grpc.StatusCode.INVALID_ARGUMENT)]), FakeGateway(["two"])
        with self.assertRaises(grpc.RpcError) as error:
            self.client({"a:1": bad, "b:2": good}).call("Search", None)
        self.assertEqual(error.exception.code(), grpc.StatusCode.INVALID_ARGUMENT)
        self.assertEqual(good.calls, 0)

    def test_every_gateway_is_tried_in_every_round_with_growing_pauses(self):
        """With all Gateways down: ROUNDS rounds over all of them, pausing 1 s then 2 s, then the error is raised."""
        a = FakeGateway([helpers.FakeRpcError(UNAVAILABLE)])
        b = FakeGateway([helpers.FakeRpcError(UNAVAILABLE)])
        with self.assertRaises(grpc.RpcError) as error:
            self.client({"a:1": a, "b:2": b}).call("Search", None)
        self.assertEqual(error.exception.code(), UNAVAILABLE)
        self.assertEqual((a.calls, b.calls), (ROUNDS, ROUNDS))
        self.assertEqual([c.args[0] for c in self.sleep.call_args_list], [1, 2])

    def test_pauses_double_up_to_the_maximum(self):
        """With 6 rounds and a 5 s maximum the pauses are 1, 2, 4, 5, 5: they double, then stay at the maximum."""
        down = FakeGateway([helpers.FakeRpcError(UNAVAILABLE)])
        self.addresses = ["a:1"]
        client = GatewayClient(self.gateways, 1, rounds=6, pause_max=5)
        client.stubs = helpers.FakeStubs({"a:1": down})
        with self.assertRaises(grpc.RpcError):
            client.call("Search", None)
        self.assertEqual([c.args[0] for c in self.sleep.call_args_list], [1, 2, 4, 5, 5])

    def test_number_of_rounds_is_a_setting(self):
        """With rounds=1 every Gateway is tried once and the error comes at once, with no pause."""
        a = FakeGateway([helpers.FakeRpcError(UNAVAILABLE)])
        self.addresses = ["a:1"]
        client = GatewayClient(self.gateways, 1, rounds=1)
        client.stubs = helpers.FakeStubs({"a:1": a})
        with self.assertRaises(grpc.RpcError):
            client.call("Search", None)
        self.assertEqual(a.calls, 1)
        self.assertEqual(self.sleep.call_args_list, [])

    def test_gateway_that_recovers_in_a_later_round(self):
        """A Gateway that was restarting answers in the next round: the user never sees the failure."""
        flaky = FakeGateway([helpers.FakeRpcError(UNAVAILABLE), "back"])
        self.assertEqual(self.client({"a:1": flaky}).call("Search", None), "back")
        self.assertEqual(flaky.calls, 2)

    def test_no_gateway_in_the_config(self):
        """Without any Gateway the error says so."""
        with self.assertRaises(RuntimeError):
            self.client({}).call("Search", None)

    def test_gateways_are_read_at_every_call(self):
        """A Gateway added to the config is used by the next call, with nothing restarted."""
        first, added = FakeGateway([helpers.FakeRpcError(UNAVAILABLE)]), FakeGateway(["added"])
        client = self.client({"a:1": first})
        client.stubs = helpers.FakeStubs({"a:1": first, "b:2": added})
        self.addresses = ["a:1", "b:2"]
        self.assertEqual(client.call("Search", None), "added")

    def test_watch_moves_to_the_next_gateway_when_the_stream_breaks(self):
        """A Gateway dying mid stream is not noticed: the stream goes on from the next one."""
        first = FakeGateway(streams=[(["m1"], helpers.FakeRpcError(UNAVAILABLE))])
        second = FakeGateway(streams=[(["m2", "m3"], None)])
        stream = self.client({"a:1": first, "b:2": second}).watch("WatchStats", None)
        self.assertEqual(list(itertools.islice(stream, 3)), ["m1", "m2", "m3"])
        stream.close()

    def test_watch_gives_up_after_the_rounds(self):
        """If no Gateway streams anything for ROUNDS rounds, the last error is raised."""
        down = FakeGateway(streams=[([], helpers.FakeRpcError(UNAVAILABLE))] * ROUNDS)
        with self.assertRaises(grpc.RpcError):
            list(self.client({"a:1": down}).watch("WatchStats", None))

    def test_watch_pauses_restart_after_a_message(self):
        """The pauses of watch double while nothing streams, and start again from 1 s once a message has arrived."""
        script = [([], helpers.FakeRpcError(UNAVAILABLE))] * 2
        script += [(["m"], helpers.FakeRpcError(UNAVAILABLE))]
        script += [([], helpers.FakeRpcError(UNAVAILABLE))] * ROUNDS
        down = FakeGateway(streams=script)
        with self.assertRaises(grpc.RpcError):
            list(self.client({"a:1": down}).watch("WatchStats", None))
        self.assertEqual([c.args[0] for c in self.sleep.call_args_list], [1, 2, 1, 1, 2])

    def test_watch_with_no_gateway(self):
        """Without any Gateway the error says so."""
        with self.assertRaises(RuntimeError):
            list(self.client({}).watch("WatchStats", None))


if __name__ == "__main__":
    unittest.main()
