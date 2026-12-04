"""GatewayApi: what the Web server asks of the Gateways, with their errors turned into ApiError.

Layer 2 (component). The failover between Gateways, the rounds and the pauses are the GatewayClient's; this only
translates what comes out: a gRPC status becomes an HTTP status, a code and a message in Portuguese.
"""

import logging

import grpc

from services.client.components.gateway_client import GatewayClient
from stubs.proto import googol_pb2
from web.types.api_error import ApiError

log = logging.getLogger(__name__)

#: How the Gateway's refusal starts while the Barrels are catching up with each other (``Gateway.RECOVERING``).
RECOVERING_PREFIX = "system recovering"


class GatewayApi:
    """The Gateway calls of the Web server."""

    def __init__(self, client: GatewayClient) -> None:
        """Use client to reach the Gateways."""
        self.client = client

    def index_url(self, url: str) -> None:
        """Ask the Gateways to queue a URL for indexing.

        Raises:
            ApiError: 400 the Gateway refuses the URL, 409 it already knows it, 429 its queue is full, 503 no
                Gateway answered, 504 too slow.
        """
        try:
            self.client.call("IndexUrl", googol_pb2.UrlRequest(url=url))
        except (grpc.RpcError, RuntimeError) as error:
            raise self.translate(error) from error

    @staticmethod
    def translate(error: Exception) -> ApiError:
        """Turn a failed Gateway call into the error to answer the browser.

        Args:
            error (Exception): A gRPC error, or the RuntimeError of a config with no Gateway.
        """
        if not isinstance(error, grpc.RpcError):
            return ApiError(503, "unavailable", "Serviço indisponível: não há nenhuma Gateway configurada.")
        status = error.code()
        details = error.details() or ""
        if status == grpc.StatusCode.ALREADY_EXISTS:
            return ApiError(409, "already_known", "Este URL já é conhecido.")
        if status == grpc.StatusCode.INVALID_ARGUMENT:
            return ApiError(400, "invalid_request", "O pedido não foi aceite: %s." % details)
        if status == grpc.StatusCode.RESOURCE_EXHAUSTED:
            return ApiError(429, "queue_full", "A fila está cheia. Tente mais tarde.")
        if status == grpc.StatusCode.DEADLINE_EXCEEDED:
            return ApiError(504, "timeout", "O sistema demorou demasiado a responder.")
        if status == grpc.StatusCode.UNAVAILABLE:
            if details.startswith(RECOVERING_PREFIX):
                return ApiError(503, "recovering", "O sistema está a recuperar: os Barrels estão a sincronizar.")
            if details == "no active barrels":
                return ApiError(503, "no_barrels", "Não há Barrels ativos.")
            return ApiError(503, "unavailable", "Serviço indisponível. Tente daqui a pouco.")
        log.warning("unexpected gateway status", extra={"status": status.name, "error": details})
        return ApiError(502, "gateway_error", "A Gateway respondeu com um erro inesperado.")
