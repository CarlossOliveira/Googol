"""FakeRest: a local HTTP server that plays GitHub, its token address and the AI service in the tests.

Every request is recorded. The answers are scripted per method and path; the last one of a script repeats. Nothing
here touches the Internet.
"""

import json
import threading
import time
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit


@dataclass
class Reply:
    """One scripted answer: status, body (text, or any value that is sent as JSON), headers and a delay in seconds."""

    status: int = 200
    body: object = ""
    headers: dict[str, str] = field(default_factory=dict)
    delay: float = 0


@dataclass
class Call:
    """One request received."""

    method: str
    path: str
    query: dict[str, list[str]]
    headers: dict[str, str]
    body: str


class FakeRest:
    """The server. Use ``script`` before the call and ``calls`` after."""

    def __init__(self) -> None:
        """Start listening on an ephemeral port."""
        self.scripts: dict[tuple[str, str], list[Reply]] = {}
        self.calls: list[Call] = []
        self.lock = threading.Lock()
        outer = self

        class Handler(BaseHTTPRequestHandler):
            """Records the request and answers from the script."""

            def handle_any(self) -> None:
                """Answer one request."""
                parts = urlsplit(self.path)
                length = int(self.headers.get("Content-Length", "0"))
                body = self.rfile.read(length).decode() if length else ""
                headers = {name.lower(): value for name, value in self.headers.items()}
                call = Call(self.command, parts.path, parse_qs(parts.query), headers, body)
                reply = outer.next_reply(call)
                if reply.delay:
                    time.sleep(reply.delay)
                data = reply.body if isinstance(reply.body, str) else json.dumps(reply.body)
                encoded = data.encode()
                self.send_response(reply.status)
                self.send_header("Content-Length", str(len(encoded)))
                for name, value in reply.headers.items():
                    self.send_header(name, value)
                self.end_headers()
                try:
                    self.wfile.write(encoded)
                except (BrokenPipeError, ConnectionResetError):
                    pass  # the client gave up (a timeout test)

            do_GET = handle_any  # noqa: N815
            do_POST = handle_any  # noqa: N815

            def log_message(self, format: str, *args: object) -> None:
                """Stay quiet."""

        self.server = ThreadingHTTPServer(("localhost", 0), Handler)
        self.base = "http://localhost:%d" % self.server.server_port
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def script(self, method: str, path: str, *replies: Reply) -> None:
        """Set the answers for a method and path (a path nobody scripted answers 404)."""
        with self.lock:
            self.scripts[(method, path)] = list(replies)

    def next_reply(self, call: Call) -> Reply:
        """Record a call and return its answer."""
        with self.lock:
            self.calls.append(call)
            script = self.scripts.get((call.method, call.path))
            if not script:
                return Reply(404, "not found")
            if len(script) > 1:
                return script.pop(0)
            return script[0]

    def calls_to(self, path: str) -> list[Call]:
        """Return the calls received on a path."""
        with self.lock:
            return [call for call in self.calls if call.path == path]

    def stop(self) -> None:
        """Stop the server."""
        self.server.shutdown()
        self.server.server_close()
