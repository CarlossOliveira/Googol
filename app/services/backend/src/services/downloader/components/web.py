"""web: download a page and turn its HTML into what the barrels index. No threads, no gRPC.

Layer 2 (downloader component). Parsing is done with BeautifulSoup (the enunciado's jsoup), the words with the same
words() the Gateway uses on queries.
"""

import ipaddress
import socket
import time
from http.client import HTTPMessage, HTTPResponse
from typing import IO
from urllib.error import HTTPError
from urllib.parse import quote, urldefrag, urljoin, urlsplit
from urllib.request import HTTPRedirectHandler, OpenerDirector, Request, build_opener

from bs4 import BeautifulSoup

from services.common.text.clean_text import clean_text
from services.common.text.words import words
from services.common.url.is_safe_url import MAX_URL_LENGTH, is_safe_url
from services.downloader.types.parsed_page import ParsedPage

# The values below are what the functions use when the caller does not say; each one has a key in googol.properties
# (MAX_TITLE, MAX_SNIPPET, MAX_WORDS, USER_AGENT, FETCH_RETRY_CODES, FETCH_RETRY_PAUSES) that the Downloader passes in.
#: Most characters of a page's title that are kept.
MAX_TITLE = 200
#: Most characters of a page's snippet that are kept.
MAX_SNIPPET = 200
# ponytail: only the first MAX_WORDS words of a page are searchable (keeps a Page far below gRPC's 4 MB);
# send the unique words instead of the whole text if long pages must be searchable to the end
#: Most words of a page that are kept (and searchable).
MAX_WORDS = 20000
#: User-Agent sent to every site the workers download from.
USER_AGENT = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/155.0.0.0 Safari/537.36"
#: HTTP codes that mean "try again soon" (bad gateway, unavailable, gateway timeout); every other error is final.
RETRY_CODES = (502, 503, 504)
#: Pauses in seconds between the tries of one download, so a page is tried len(RETRY_PAUSES) + 1 times.
RETRY_PAUSES = (1, 2)
#: Seconds one whole download may take when the caller does not say (``FETCH_DEADLINE`` in googol.properties).
FETCH_DEADLINE = 60.0
#: Bytes asked of the connection at a time while a body is read, so the deadline is looked at often. Not a setting.
READ_CHUNK = 65536
#: Most bytes read from a robots.txt (the standard asks crawlers for at least 500 KiB; the Gateway refuses more).
#: Not a setting: it is the size the standard gives.
MAX_ROBOTS_BYTES = 500 * 1024
#: ASCII characters quote() must keep as they are in a URL (including "%", so existing escapes are not doubled).
#: Not a setting: it is how URLs are written.
ASCII_PUNCTUATION = "%/:?=&#@!$'()*+,;~[]"


def _is_private(host: str) -> bool:
    """Tell whether a host is not on the public Internet (loopback, private, link-local...) or does not resolve."""
    try:
        infos = socket.getaddrinfo(host, None)
    except OSError:
        return True
    for info in infos:
        address = ipaddress.ip_address(str(info[4][0]).split("%")[0])
        if not address.is_global:
            return True
    return False


class SafeRedirect(HTTPRedirectHandler):
    """Follows a redirect only to a safe URL, and never from a public site to a private address.

    Without it a public page could answer ``302 -> http://169.254.169.254/...`` and make the worker call a service of
    the internal network (SSRF). A page that is already on a private host may still redirect inside it (local tests).
    """

    def redirect_request(
        self,
        req: Request,
        fp: IO[bytes],
        code: int,
        msg: str,
        headers: HTTPMessage,
        newurl: str,
    ) -> Request | None:
        """Refuse (as an HTTPError with the 3xx status, so the page is a dead link) a redirect that is not safe."""
        target = urljoin(req.full_url, newurl)
        if not is_safe_url(target):
            raise HTTPError(req.full_url, code, "redirect to an unsafe URL", headers, None)
        origin_host = urlsplit(req.full_url).hostname or ""
        target_host = urlsplit(target).hostname or ""
        # ponytail: the name is resolved here and again by the connection, so DNS rebinding can still get through
        if _is_private(target_host) and not _is_private(origin_host):
            raise HTTPError(req.full_url, code, "redirect from a public to a private address", headers, None)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


#: Opens every URL the Downloader requests (a module-level opener is thread-safe: it keeps no state per call).
OPENER: OpenerDirector = build_opener(SafeRedirect)


def _read_within(response: HTTPResponse, limit: int, deadline: float, started: float) -> bytes:
    """Read at most ``limit`` bytes of a response, giving up when the whole download passes ``deadline`` seconds.

    The socket timeout only limits each wait for data, so a server that sends one byte just before it expires would
    hold the worker until ``limit`` bytes arrive (slowloris). Each ``read1`` waits for one read of the socket at most.

    Raises:
        TimeoutError: ``deadline`` seconds passed since ``started`` (a ``time.monotonic`` instant) with the body
            incomplete.
    """
    chunks: list[bytes] = []
    size = 0
    while size < limit:
        if time.monotonic() - started >= deadline:
            raise TimeoutError("the download took longer than %g seconds" % deadline)
        block = response.read1(min(READ_CHUNK, limit - size))
        if not block:
            break
        chunks.append(block)
        size += len(block)
    return b"".join(chunks)


def fetch(
    url: str,
    timeout: float,
    retry_pauses: tuple[float, ...] | None = None,
    retry_codes: tuple[int, ...] = RETRY_CODES,
    user_agent: str = USER_AGENT,
    max_url_length: int = MAX_URL_LENGTH,
    deadline: float = FETCH_DEADLINE,
) -> str | None:
    """Download a page, if it is HTML.

    At most 2 MB are read; the text is decoded with the page's charset (UTF-8 if it has none), bad bytes replaced.
    A temporary server error (one of ``retry_codes``) is tried again after each pause in ``retry_pauses``; this blocks
    the calling worker thread, which has nothing else to do with this URL anyway.

    Args:
        retry_pauses (tuple[float, ...] | None): Pauses in seconds between the tries; none means RETRY_PAUSES (read
            at each call, so a test can shorten it).
        retry_codes (tuple[int, ...]): HTTP error codes that are tried again; every other error is final.
        deadline (float): Seconds one attempt may take in all, reading the body included (``timeout`` only limits each
            wait for data).

    Returns:
        str | None: The HTML, or None if the page is not HTML.

    Raises:
        ValueError: The URL fails is_safe_url (the Gateway checked it, but a worker never trusts what it is given).
        urllib.error.URLError: The server cannot be reached, answers with an error or times out (a dead link).
        TimeoutError: The body took longer than ``deadline`` seconds to arrive (a dead link too).
    """
    if not is_safe_url(url, max_url_length):
        raise ValueError("unsafe url")
    if retry_pauses is None:
        retry_pauses = RETRY_PAUSES
    pauses = list(retry_pauses)
    while True:
        try:
            return _download(url, timeout, user_agent, deadline)
        except HTTPError as e:
            if e.code not in retry_codes or not pauses:
                raise
            time.sleep(pauses.pop(0))


def fetch_robots(
    site: str, timeout: float, user_agent: str = USER_AGENT, deadline: float = FETCH_DEADLINE
) -> tuple[int, str]:
    """Download the robots.txt of a site.

    At most ``MAX_ROBOTS_BYTES`` are read. An error answer is a result, not an exception: the worker publishes it, because
    "this site has no robots.txt" (404) is something the other Downloaders should know too.

    Returns:
        tuple[int, str]: The HTTP status of ``site``/robots.txt, and its body (empty unless the status is 2xx).

    Raises:
        ValueError: The site fails is_safe_url (a worker never trusts what it is given).
        urllib.error.URLError: The server cannot be reached or times out (nothing to publish).
        TimeoutError: The body took longer than ``deadline`` seconds to arrive (nothing to publish).
    """
    if not is_safe_url(site):
        raise ValueError("unsafe site")
    request = Request(site + "/robots.txt", headers={"User-Agent": user_agent})
    started = time.monotonic()
    try:
        with OPENER.open(request, timeout=timeout) as response:
            body = _read_within(response, MAX_ROBOTS_BYTES, deadline, started)
            return response.status, body.decode("utf-8", "replace")
    except HTTPError as e:
        e.close()
        return e.code, ""


def _download(url: str, timeout: float, user_agent: str, deadline: float) -> str | None:
    """Make one download attempt (see fetch).

    Characters outside ASCII in the URL (e.g. ".../Página%20principal") are percent-encoded for the request, because
    HTTP/1.1 request lines are ASCII; the URL kept and indexed is the one given. Existing "%XX" escapes are left alone.
    """
    # ponytail: a non-ASCII host name (IDN) is not converted to punycode, so such a URL fails as a dead link
    request_url = quote(url, safe=ASCII_PUNCTUATION)
    started = time.monotonic()
    with OPENER.open(Request(request_url, headers={"User-Agent": user_agent}), timeout=timeout) as r:
        if "html" not in r.headers.get("Content-Type", ""):
            return None
        body = _read_within(r, 2_000_000, deadline, started)
        return body.decode(r.headers.get_content_charset() or "utf-8", "replace")


def parse(
    url: str,
    html: str,
    max_words: int = MAX_WORDS,
    max_title: int = MAX_TITLE,
    max_snippet: int = MAX_SNIPPET,
    max_url_length: int = MAX_URL_LENGTH,
) -> ParsedPage:
    """Extract from a page what the barrels index.

    Scripts and styles are dropped. Links are made absolute and lose their fragment; links to the page itself
    ("#anchor", its own URL) are dropped, because only links from OTHER pages count as inbound links.

    Returns:
        dict: The page, as googol.proto's Page:

        - url (str): The URL given.
        - title (str): The <title> as plain text (control characters removed), or the URL if it has none.
        - snippet (str): The first ``max_snippet`` characters of its text, as plain text (HTML is not escaped:
          whoever shows it in a Web page must).
        - words (list[str]): Its words in order, repeats included, at most ``max_words``.
        - links (list[str]): Its http(s) links to other pages, sorted, without repeats.
    """
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style"]):
        tag.decompose()
    text = " ".join(soup.get_text(" ").split())
    links: set[str] = set()
    for anchor in soup.select("a[href]"):
        href = anchor["href"]
        # bs4 types multi-valued attributes as a list; href never is one, so a list is skipped
        if isinstance(href, str):
            links.add(urldefrag(urljoin(url, href))[0])
    me = urldefrag(url)[0]
    title = ""
    if soup.title and soup.title.string:
        title = clean_text(soup.title.string, max_title)
    return {
        "url": url,
        "title": title or url,
        "snippet": clean_text(text, max_snippet),
        "words": words(text)[:max_words],
        "links": sorted(l for l in links if l != me and is_safe_url(l, max_url_length)),
    }
