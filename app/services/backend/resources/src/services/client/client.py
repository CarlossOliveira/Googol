"""Client: the text menu over the Gateway's RPCs.

Layer 3 (wiring): the menu and how each answer is shown; GatewayClient picks the Gateway and retries. The menu text
is in Portuguese, for the users; everything else is in English like the rest of the code.
"""

import time

import grpc
from google.protobuf import empty_pb2

from services.client.components.gateway_client import GatewayClient
from services.common.rpc.stubs import RECONNECT_BACKOFF
from services.common.terminal.key_reader import ESCAPE_WAIT, KeyReader
from services.common.terminal.line_input import LineInput
from stubs.proto import googol_pb2

#: The menu options, in the order the arrow keys go through them: (key, text).
OPTIONS = [
    ("1", "Indexar URL"),
    ("2", "Pesquisar"),
    ("3", "Estatísticas (em tempo real)"),
    ("4", "Ligações para um URL"),
    ("0", "Sair"),
]
#: The menu as a list, shown when the keys cannot be read one by one (input from a pipe or a file).
MENU = "\nGoogol"
for option_key, option_text in OPTIONS:
    MENU += "\n  %s - %s" % (option_key, option_text)
#: The "Sincronizado" column of the statistics, by ``BarrelStats.state``.
STATE_TEXT = {"synced": "sim", "syncing": "a sincronizar (sem pesquisas)", "down": "em baixo (ignorado)"}
#: How the Gateway's refusal starts while the Barrels are catching up with each other (see Gateway.RECOVERING).
RECOVERING_PREFIX = "system recovering"
#: ANSI codes that paint the options pink and go back to the normal colour (only in a terminal, never in a pipe).
PINK = "\033[38;5;205m"
RESET = "\033[0m"


class Client:
    """The Googol client: index a URL, search (in pages of 10), stats and inbound links.

    In a terminal the menu has one highlighted option that the left and right arrows change, and the arrows go
    through the pages of a search. With input from a pipe or a file it reads whole lines instead.

    Attributes:
        gateway (GatewayClient): Calls the client's Gateways with failover.
        page_size (int): Results per page: what the Gateway answers a search with (it must be the same number).
        fetch_pages (int): Pages asked for in each Search call; the ones not shown yet wait in memory.
        keys (KeyReader): Reads the arrow keys.
        lines (LineInput): Reads typed text; the up and down arrows bring back what was typed before.
    """

    def __init__(
        self,
        gateways,
        timeout,
        keys=None,
        page_size=10,
        rounds=3,
        pause_max=10,
        escape_wait=ESCAPE_WAIT,
        fetch_pages=1,
        reconnect_backoff=RECONNECT_BACKOFF,
    ):
        """Use the Gateways gateways() gives at each call.

        Args:
            gateways (Callable[[], list[str]]): The client's Gateways right now (host:port).
            timeout (float): Seconds per call to a Gateway.
            keys (KeyReader | None): Where the keys come from; the terminal if None.
            page_size (int): Results per page of a search (the Gateway's PAGE_SIZE).
            rounds (int): Times every Gateway is tried before giving up.
            pause_max (float): Seconds: the longest pause between those rounds (they double from 1 s).
            escape_wait (float): Seconds the terminal keys wait after ESC for the rest of an arrow sequence (only
                used when ``keys`` is None).
            fetch_pages (int): Pages asked for in each Search call (the SEARCH_FETCH_PAGES setting).
            reconnect_backoff (float): Seconds between two tries to reconnect to a Gateway that is down.
        """
        self.gateway = GatewayClient(gateways, timeout, rounds, pause_max, reconnect_backoff)
        self.page_size = page_size
        self.fetch_pages = fetch_pages
        if keys is None:
            self.keys = KeyReader(escape_wait=escape_wait)
        else:
            self.keys = keys
        self.lines = LineInput()

    def run(self):
        """Show the menu until the user leaves (0, end of input or Ctrl+C at the menu).

        An error from a call is shown and the menu comes back: the client never stops on a failure. Ctrl+C inside an
        option goes back to the menu (the statistics already did).
        """
        while True:
            try:
                choice = self._menu_choice()
            except KeyboardInterrupt:
                print()
                return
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
            except KeyboardInterrupt:
                print()
            except grpc.RpcError as e:
                self._show_error(e)
            except Exception as e:  # e.g. no Gateway in the config: report it and keep the menu
                print("Erro:", e)

    def _show_error(self, error):
        """Show the error of a call; a Gateway that is waiting for its Barrels to catch up gets a plain explanation.

        Args:
            error (grpc.RpcError): The error, after GatewayClient gave up on every Gateway.
        """
        if error.code() == grpc.StatusCode.UNAVAILABLE and error.details().startswith(RECOVERING_PREFIX):
            print("O sistema está a recuperar: os Barrels estão a sincronizar-se uns com os outros.")
            print("As pesquisas voltam a funcionar daqui a pouco. Tenta outra vez.")
        else:
            print("Erro:", error.code().name, error.details())

    def _menu_choice(self):
        """Ask which menu option to run.

        Returns:
            str | None: The key of the option ("1" ... "0"; anything else the user typed in line mode), or None at
            the end of the input.
        """
        if not self.keys.is_interactive():
            print(MENU)
            return self._ask("Opção: ", "menu")
        print("\nGoogol  (setas ↑ ↓ mudam de opção, Enter escolhe, ou prime o número)")
        position = 0
        while True:
            for index, (option_key, option_text) in enumerate(OPTIONS):
                if index == position:
                    print("%s> %s - %s%s" % (PINK, option_key, option_text, RESET))
                else:
                    print("  %s - %s" % (option_key, option_text))
            option_key = OPTIONS[position][0]
            pressed = self.keys.read()
            if pressed in ("left", "up"):
                position = (position - 1) % len(OPTIONS)
            elif pressed in ("right", "down"):
                position = (position + 1) % len(OPTIONS)
            elif pressed == "enter":
                return option_key
            elif pressed == "":
                return None
            else:
                for typed_key, _ in OPTIONS:
                    if pressed == typed_key:
                        return typed_key
            print("\033[%dA" % len(OPTIONS), end="")  # back to the first option, to draw the menu over itself

    def _page_choice(self, has_next, has_previous):
        """Ask what to do after a page of results.

        In a terminal: right arrow = next page, left arrow = previous page, Enter or Esc = back. Otherwise a line is
        read: s = next, a = previous, anything else = back.

        Args:
            has_next (bool): There may be a next page.
            has_previous (bool): There is a previous page.

        Returns:
            str: "next", "previous" or "back".
        """
        options = []
        if not self.keys.is_interactive():
            if has_next:
                options.append("[s] seguinte")
            if has_previous:
                options.append("[a] anterior")
            options.append("[Enter] voltar")
            choice = self._ask("\n" + ", ".join(options) + ": ", "page")
            if choice == "s" and has_next:
                return "next"
            if choice == "a" and has_previous:
                return "previous"
            return "back"
        if has_next:
            options.append("[→] seguinte")
        if has_previous:
            options.append("[←] anterior")
        options.append("[Enter] voltar")
        print("\n" + PINK + ", ".join(options) + RESET)
        while True:
            pressed = self.keys.read()
            if pressed == "right" and has_next:
                return "next"
            if pressed == "left" and has_previous:
                return "previous"
            if pressed in ("enter", "esc", ""):
                return "back"

    def _ask(self, prompt, kind):
        """Read a line typed by the user.

        Args:
            prompt (str): Shown before the input.
            kind (str): Which history the up and down arrows use: "url", "search", "menu" or "page".

        Returns:
            str | None: The line without surrounding spaces, or None at the end of the input.
        """
        try:
            return self.lines.ask(prompt, kind).strip()
        except EOFError:
            return None

    def index_url(self):
        """Option 1: ask for a URL and queue it for indexing.

        Raises:
            grpc.RpcError: No Gateway answered (see GatewayClient.call), the URL is invalid (INVALID_ARGUMENT) or the
                Gateway already knows it (ALREADY_EXISTS).
        """
        url = self._ask("URL: ", "url")
        if not url:
            return
        self.gateway.call("IndexUrl", googol_pb2.UrlRequest(url=url))
        print("Na fila para indexar.")

    def search(self):
        """Option 2: ask for a search and show its results 10 at a time, with next and previous page (arrows).

        Each call to the Gateway brings ``fetch_pages`` pages, which are kept in memory: going to the next or the
        previous page needs no call, until a page that was not fetched is wanted.

        Raises:
            grpc.RpcError: No Gateway answered, or none has barrels (see GatewayClient.call).
        """
        query = self._ask("Pesquisa (páginas com todas as palavras, em qualquer ordem): ", "search")
        if not query:
            return
        fetched = {}
        page = 0
        while True:
            if page not in fetched:
                self._fetch(query, page, fetched)
            results = fetched[page]
            if len(results) == 0:
                print("Sem resultados." if page == 0 else "Não há mais resultados.")
            number = page * self.page_size
            for r in results:
                number += 1
                print("\n%d. %s\n   %s\n   %s" % (number, r.title, r.url, r.snippet))
            choice = self._page_choice(len(results) == self.page_size, page > 0)
            if choice == "next":
                page += 1
            elif choice == "previous":
                page -= 1
            else:
                return

    def _fetch(self, query, first, fetched):
        """Ask the Gateway for ``fetch_pages`` pages from one on, and file each page of the answer by its number.

        A page is filed only if the answer has it (a full page, or the last one, which is shorter): a page the
        Gateway left out because it cut the request is fetched when the user gets there.

        Args:
            query (str): What the user typed.
            first (int): The first page wanted, from 0.
            fetched (dict[int, list[googol_pb2.Result]]): The pages already here, by number; filled in.
        """
        request = googol_pb2.SearchRequest(query=query, page=first, page_count=self.fetch_pages)
        results = self.gateway.call("Search", request).results
        number = first
        start = 0
        while start < len(results):
            fetched[number] = results[start : start + self.page_size]
            number += 1
            start += self.page_size
        if first not in fetched:
            fetched[first] = []  # no results at all from this page on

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
        """Show one statistics message: indexed pages, a table of the barrels, top 10 searches.

        Args:
            s (googol_pb2.StatsResponse): The statistics.
        """
        print("\n--- %s ---" % time.strftime("%H:%M:%S"))
        print("Páginas indexadas:", s.indexed_pages)
        print("Barrels:")
        if len(s.barrels) == 0:
            print("  nenhum")
        else:
            header = ("IP:porta", "Resposta média (ds)", "Páginas indexadas", "Sincronizado")
            print("  %-21s  %-22s  %-17s  %s" % header)
        for b in s.barrels:
            synced = STATE_TEXT.get(b.state, b.state)
            print("  %-21s  %-22.1f  %-17d  %s" % (b.address, b.avg_ds, b.size, synced))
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
        url = self._ask("URL: ", "url")
        if not url:
            return
        urls = self.gateway.call("Inlinks", googol_pb2.UrlRequest(url=url)).urls
        if len(urls) == 0:
            print("Nenhuma página indexada liga para este URL.")
        for u in urls:
            print(" ", u)
