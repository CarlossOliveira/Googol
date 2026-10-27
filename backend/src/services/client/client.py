"""Client: the text menu over the Gateway's RPCs.

Layer 3 (wiring): the menu and how each answer is shown; GatewayClient picks the Gateway and retries. The menu text
is in Portuguese, for the users; everything else is in English like the rest of the code.
"""

import time

import grpc
from google.protobuf import empty_pb2

from services.client.components.gateway_client import GatewayClient
from stubs.proto import googol_pb2

#: The menu shown before each choice.
MENU = """
Googol
  1 - Indexar URL
  2 - Pesquisar
  3 - Estatísticas (em tempo real)
  4 - Ligações para um URL
  0 - Sair"""
#: Results per page: the Gateway answers searches 10 at a time.
PAGE_SIZE = 10


class Client:
    """The Googol client: index a URL, search (in pages of 10), stats and inbound links.

    Attributes:
        gateway (GatewayClient): Calls the client's Gateways with failover.
    """

    def __init__(self, gateways, timeout):
        """Use the Gateways gateways() gives at each call.

        Args:
            gateways (Callable[[], list[str]]): The client's Gateways right now (host:port).
            timeout (float): Seconds per call to a Gateway.
        """
        self.gateway = GatewayClient(gateways, timeout)

    def run(self):
        """Show the menu until the user leaves (0 or end of input).

        An error from a call is shown and the menu comes back: the client never stops on a failure.
        """
        while True:
            print(MENU)
            choice = self._ask("Opção: ")
            if choice is None or choice == "0":
                return
            try:
                if choice == "1":
                    self.index_url()
                elif choice == "2":
                    self.search()
                elif choice == "3":
                    self.stats()
                elif choice == "4":
                    self.inlinks()
                else:
                    print("Opção inválida.")
            except grpc.RpcError as e:
                print("Erro:", e.code().name, e.details())
            except Exception as e:  # e.g. no Gateway in the config: report it and keep the menu
                print("Erro:", e)

    def _ask(self, prompt):
        """Read a line typed by the user.

        Args:
            prompt (str): Shown before the input.

        Returns:
            str | None: The line without surrounding spaces, or None at the end of the input.
        """
        try:
            return input(prompt).strip()
        except EOFError:
            return None

    def index_url(self):
        """Option 1: ask for a URL and queue it for indexing.

        Raises:
            grpc.RpcError: No Gateway answered (see GatewayClient.call).
        """
        url = self._ask("URL: ")
        if not url:
            return
        if self.gateway.call("IndexUrl", googol_pb2.UrlRequest(url=url)).is_new:
            print("Na fila para indexar.")
        else:
            print("Não aceite: já conhecido (ou a ser indexado) ou não é http/https.")

    def search(self):
        """Option 2: ask for a search and show its results 10 at a time, with next and previous page.

        Raises:
            grpc.RpcError: No Gateway answered, or none has barrels (see GatewayClient.call).
        """
        query = self._ask("Pesquisa (uma palavra, ou várias como expressão exata): ")
        if not query:
            return
        page = 0
        while True:
            request = googol_pb2.SearchRequest(query=query, page=page)
            results = self.gateway.call("Search", request).results
            if len(results) == 0:
                print("Sem resultados." if page == 0 else "Não há mais resultados.")
            number = page * PAGE_SIZE
            for r in results:
                number += 1
                print("\n%d. %s\n   %s\n   %s" % (number, r.title, r.url, r.snippet))
            options = []
            if len(results) == PAGE_SIZE:
                options.append("[s] seguinte")
            if page > 0:
                options.append("[a] anterior")
            options.append("[Enter] voltar")
            choice = self._ask("\n" + ", ".join(options) + ": ")
            if choice == "s" and len(results) == PAGE_SIZE:
                page += 1
            elif choice == "a" and page > 0:
                page -= 1
            else:
                return

    def stats(self):
        """Option 3: follow the statistics live, until Ctrl+C.

        The Gateway streams them: the current ones at once, then a new block each time they change. If the
        Gateway dies the stream moves to another one (see GatewayClient.watch).

        Raises:
            grpc.RpcError: No Gateway streamed (see GatewayClient.watch).
        """
        print("\nEstatísticas em tempo real (só aparecem quando mudam). Ctrl+C para voltar ao menu.")
        try:
            for s in self.gateway.watch("WatchStats", empty_pb2.Empty()):
                self._print_stats(s)
        except KeyboardInterrupt:
            print()

    def _print_stats(self, s):
        """Show one statistics message: indexed pages, average indexing time, active barrels, top 10 searches.

        Args:
            s (googol_pb2.StatsResponse): The statistics.
        """
        print("\n--- %s ---" % time.strftime("%H:%M:%S"))
        print("Páginas indexadas:", s.indexed_pages)
        print("Tempo médio de indexação (do pedido até pesquisável): %.2f s" % s.avg_index_seconds)
        print("Barrels ativos (tempo médio de resposta às pesquisas, em décimas de segundo):")
        if len(s.barrels) == 0:
            print("  nenhum")
        for b in s.barrels:
            print("  %s: %d páginas, %.1f ds" % (b.address, b.size, b.avg_ds))
        print("Top 10 pesquisas:")
        if len(s.top_searches) == 0:
            print("  nenhuma")
        position = 0
        for query in s.top_searches:
            position += 1
            print("  %d. %s" % (position, query))

    def inlinks(self):
        """Option 4: ask for a URL and show the indexed pages that link to it.

        Raises:
            grpc.RpcError: No Gateway answered, or none has barrels (see GatewayClient.call).
        """
        url = self._ask("URL: ")
        if not url:
            return
        urls = self.gateway.call("Inlinks", googol_pb2.UrlRequest(url=url)).urls
        if len(urls) == 0:
            print("Nenhuma página indexada liga para este URL.")
        for u in urls:
            print(" ", u)
