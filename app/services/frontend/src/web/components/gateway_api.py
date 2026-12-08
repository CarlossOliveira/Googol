"""GatewayApi: what the Web server asks of the Gateways, with their errors turned into ApiError.

Layer 2 (component). The failover between Gateways, the rounds and the pauses are the GatewayClient's; this only
translates what comes out: a gRPC status becomes an HTTP status, a code and a message in Portuguese.
"""

import logging
from collections.abc import Generator

import grpc
from google.protobuf import empty_pb2

from services.client.components.gateway_client import GatewayClient
from stubs.proto import googol_pb2
from web.types.api_error import ApiError
from web.types.search_page import Result, SearchPage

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
            ApiError: 400 the Gateway refuses the URL, 409 it already knows it, 503 its queue is full or no
                Gateway answered, 504 too slow.
        """
        try:
            self.client.call("IndexUrl", googol_pb2.UrlRequest(url=url))
        except (grpc.RpcError, RuntimeError) as error:
            raise self.translate(error) from error

    def search(self, query: str, page: int, page_size: int) -> SearchPage:
        """Search and return one page of results, best first.

        It asks for this page and the next one in a single call: if the answer has more than ``page_size`` results,
        there is a next page.

        Args:
            query (str): The words to search (already checked).
            page (int): The page wanted, from 0.
            page_size (int): Results per page (the Gateway's ``PAGE_SIZE``).

        Raises:
            ApiError: 400 the Gateway refuses the query, 503 no Barrel can answer (or the system is recovering),
                504 too slow.
        """
        request = googol_pb2.SearchRequest(query=query, page=page, page_count=2)
        try:
            reply = self.client.call("Search", request)
        except (grpc.RpcError, RuntimeError) as error:
            raise self.translate(error) from error
        results: list[Result] = []
        for found in reply.results[:page_size]:
            results.append({"url": found.url, "title": found.title, "snippet": found.snippet})
        return {
            "query": query,
            "page": page,
            "page_size": page_size,
            "results": results,
            "has_previous": page > 0,
            "has_next": len(reply.results) > page_size,
        }

    def inlinks(self, url: str) -> list[str]:
        """Return the known pages that link to a URL.

        Raises:
            ApiError: 400 the Gateway refuses the URL, 503 no Barrel can answer, 504 too slow.
        """
        try:
            reply = self.client.call("Inlinks", googol_pb2.UrlRequest(url=url))
        except (grpc.RpcError, RuntimeError) as error:
            raise self.translate(error) from error
        return list(reply.urls)

    def watch_stats(self) -> Generator[googol_pb2.StatsResponse]:
        """Follow the system statistics: the current ones, then one message each time they change.

        The stream has no deadline and moves to the next Gateway when one breaks (see ``GatewayClient.watch``).

        Raises:
            grpc.RpcError: No Gateway streamed.
            RuntimeError: There is no Gateway in the config.
        """
        yield from self.client.watch("WatchStats", empty_pb2.Empty())

    @staticmethod
    def translate(error: Exception) -> ApiError:
        """Turn a failed Gateway call into the error to answer the browser.

        Args:
            error (Exception): A gRPC error, or the RuntimeError of a config with no Gateway.
        """
        if not isinstance(error, grpc.RpcError):
            return ApiError(
                503,
                "unavailable",
                "Não há nenhuma Gateway configurada (chave GATEWAYS do googol.properties). Configure uma e tente outra vez.",
            )
        status = error.code()
        details = error.details() or ""
        if status == grpc.StatusCode.ALREADY_EXISTS:
            return ApiError(
                409,
                "already_known",
                "Este URL já é conhecido: já foi indexado ou está na fila. Não é preciso enviá-lo outra vez.",
            )
        if status == grpc.StatusCode.INVALID_ARGUMENT:
            return ApiError(
                400,
                "invalid_request",
                "A Gateway recusou o pedido (%s). Verifique o que escreveu e tente outra vez." % details,
            )
        if status == grpc.StatusCode.RESOURCE_EXHAUSTED:
            return ApiError(
                503,
                "queue_full",
                "A fila de URLs por indexar está cheia. Tente outra vez dentro de alguns minutos, quando os Downloaders a esvaziarem.",
            )
        if status == grpc.StatusCode.DEADLINE_EXCEEDED:
            return ApiError(
                504,
                "timeout",
                "O sistema demorou demasiado a responder. Tente outra vez; se continuar, os Barrels podem estar sobrecarregados.",
            )
        if status == grpc.StatusCode.UNAVAILABLE:
            if details.startswith(RECOVERING_PREFIX):
                return ApiError(
                    503,
                    "recovering",
                    "A pesquisa está pausada porque os Barrels estão a sincronizar entre si. Tente outra vez daqui a alguns segundos.",
                )
            if details == "no active barrels":
                return ApiError(
                    503,
                    "no_barrels",
                    "Não há nenhum Barrel ativo, por isso não é possível pesquisar. Arranque um Barrel e tente outra vez.",
                )
            return ApiError(
                503, "unavailable", "Nenhuma Gateway respondeu. Verifique se estão a correr e tente outra vez."
            )
        log.warning("unexpected gateway status", extra={"status": status.name, "error": details})
        return ApiError(
            502,
            "gateway_error",
            "A Gateway respondeu com um erro inesperado. Tente outra vez; se continuar, avise o administrador.",
        )
