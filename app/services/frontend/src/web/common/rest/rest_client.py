"""RestClient: calls a REST service over HTTP with the standard library, so every step is visible.

Layer 1 (common). The enunciado asks for no library that hides the REST and OAuth 2.0 integration. It does not follow
redirects (an ``Authorization`` header must not travel to another host) and it reads a limited number of bytes.
"""

import json
import urllib.error
import urllib.request
from email.message import Message
from http.client import HTTPMessage
from urllib.parse import urlencode, urlsplit

from web.common.rest.rest_error import RestError
from web.common.rest.rest_response import RestResponse


class NoRedirect(urllib.request.HTTPRedirectHandler):
    """Hands a redirect back as an answer instead of following it."""

    def redirect_request(
        self,
        req: urllib.request.Request,
        fp: object,
        code: int,
        msg: str,
        headers: HTTPMessage,
        newurl: str,
    ) -> None:
        """Refuse to follow: urllib then raises an HTTPError with the 3xx status."""
        return None


class RestClient:
    """Sends HTTP requests with a time limit and returns what came back."""

    def __init__(self, timeout: float, max_bytes: int = 1_048_576) -> None:
        """Set the limits.

        Args:
            timeout (float): Seconds before a call counts as failed.
            max_bytes (int): Most bytes of an answer that are read.
        """
        self.timeout = timeout
        self.max_bytes = max_bytes
        self.opener = urllib.request.build_opener(NoRedirect)

    def request(
        self,
        method: str,
        url: str,
        headers: dict[str, str] | None = None,
        params: dict[str, str] | None = None,
        json_body: object | None = None,
        form: dict[str, str] | None = None,
    ) -> RestResponse:
        """Send a request.

        Args:
            method (str): ``GET``, ``POST``...
            url (str): An http or https address.
            headers (dict[str, str] | None): Extra headers.
            params (dict[str, str] | None): Query parameters, encoded and added to the address.
            json_body (object | None): A body sent as JSON.
            form (dict[str, str] | None): A body sent as ``application/x-www-form-urlencoded`` (OAuth token calls).

        Returns:
            RestResponse: The answer, whatever its status (4xx, 5xx and 3xx are answers, not errors).

        Raises:
            RestError: The address is not http(s), or there was no connection or it timed out.
        """
        if urlsplit(url).scheme not in ("http", "https"):
            raise RestError("only http and https addresses are used")
        if params:
            url += ("&" if "?" in url else "?") + urlencode(params)
        sent = {"User-Agent": "googol-web"}
        if headers:
            sent.update(headers)
        data = None
        if json_body is not None:
            data = json.dumps(json_body).encode()
            sent["Content-Type"] = "application/json"
        elif form is not None:
            data = urlencode(form).encode()
            sent["Content-Type"] = "application/x-www-form-urlencoded"
        call = urllib.request.Request(url, data=data, headers=sent, method=method)
        try:
            with self.opener.open(call, timeout=self.timeout) as answer:
                return self.read(answer.status, answer.headers, answer.read(self.max_bytes))
        except urllib.error.HTTPError as error:
            try:
                return self.read(error.code, error.headers, error.read(self.max_bytes))
            finally:
                error.close()
        except (urllib.error.URLError, TimeoutError, OSError) as error:
            raise RestError(str(error)) from error

    @staticmethod
    def read(status: int, headers: Message[str, str], body: bytes) -> RestResponse:
        """Build the answer: header names in lower case, the body decoded as UTF-8."""
        names = {}
        for name, value in headers.items():
            names[name.lower()] = value
        return RestResponse(status, names, body.decode("utf-8", errors="replace"))
