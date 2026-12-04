"""RestError: a REST call that got no answer at all (no connection, timeout, an address that is not http or https).

Layer 1 (common). An answer with an error status is not a RestError: the caller reads the status.
"""


class RestError(Exception):
    """The call failed before there was an HTTP answer."""
