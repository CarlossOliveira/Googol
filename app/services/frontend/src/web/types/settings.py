"""Settings: the values of googol.properties that the Web server reads when it starts.

Layer 2 (type). Every value is in the file (nothing has a default here); a missing key is a ``KeyError`` at start-up.
"""

from dataclasses import dataclass

from services.common.config.config import Config


@dataclass(frozen=True)
class Settings:
    """The limits and timeouts of the Web server."""

    gateway_timeout: float
    gateway_rounds: int
    gateway_pause_max: float
    reconnect_backoff: float
    page_size: int
    max_query_length: int
    max_url_length: int
    max_page: int
    stats_retry: float
    ws_max_clients: int
    max_body_bytes: int
    session_ttl: float
    session_max: int

    @classmethod
    def from_config(cls, config: Config) -> "Settings":
        """Read every setting from config.

        Raises:
            KeyError: A key is missing from the file.
            ValueError: A value is not a number.
        """
        return cls(
            gateway_timeout=float(config.get("GATEWAY_TIMEOUT")),
            gateway_rounds=int(config.get("GATEWAY_ROUNDS")),
            gateway_pause_max=float(config.get("GATEWAY_PAUSE_MAX")),
            reconnect_backoff=float(config.get("RECONNECT_BACKOFF")),
            page_size=int(config.get("PAGE_SIZE")),
            max_query_length=int(config.get("MAX_QUERY_LENGTH")),
            max_url_length=int(config.get("MAX_URL_LENGTH")),
            max_page=int(config.get("MAX_PAGE")),
            stats_retry=float(config.get("STATS_RETRY")),
            ws_max_clients=int(config.get("WS_MAX_CLIENTS")),
            max_body_bytes=int(config.get("MAX_BODY_BYTES")),
            session_ttl=float(config.get("SESSION_TTL")),
            session_max=int(config.get("SESSION_MAX")),
        )
