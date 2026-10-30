"""web: download a page and turn its HTML into what the barrels index. No threads, no gRPC.

Layer 2 (downloader component). Parsing is done with BeautifulSoup (the enunciado's jsoup), the words with the same
words() the Gateway uses on queries.
"""

import time
from urllib.error import HTTPError
from urllib.parse import quote, urldefrag, urljoin
from urllib.request import Request, urlopen

from bs4 import BeautifulSoup

from services.common.text.clean_text import clean_text
from services.common.text.words import words
from services.common.url.is_safe_url import MAX_URL_LENGTH, is_safe_url

# The values below are what the functions use when the caller does not say; each one has a key in googol.properties
# (MAX_TITLE, MAX_SNIPPET, MAX_WORDS, USER_AGENT, FETCH_RETRY_CODES, FETCH_RETRY_PAUSES) that the Downloader passes in.
#: Most characters of a page's title that are kept.
MAX_TITLE = 200
#: Most characters of a page's snippet that are kept.
MAX_SNIPPET = 200
# ponytail: phrases are only found in the first MAX_WORDS words of a page (keeps a Page far below gRPC's 4 MB);
# a positional index instead of the whole text if long pages must be searchable to the end
#: Most words of a page that are kept (and searchable).
MAX_WORDS = 20000
#: User-Agent sent to every site the workers download from.
USER_AGENT = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/155.0.0.0 Safari/537.36"
#: HTTP codes that mean "try again soon" (bad gateway, unavailable, gateway timeout); every other error is final.
RETRY_CODES = (502, 503, 504)
#: Pauses in seconds between the tries of one download, so a page is tried len(RETRY_PAUSES) + 1 times.
RETRY_PAUSES = (1, 2)
#: Most bytes read from a robots.txt (the standard asks crawlers for at least 500 KiB; the Gateway refuses more).
#: Not a setting: it is the size the standard gives.
MAX_ROBOTS_BYTES = 500 * 1024
#: ASCII characters quote() must keep as they are in a URL (including "%", so existing escapes are not doubled).
#: Not a setting: it is how URLs are written.
ASCII_PUNCTUATION = "%/:?=&#@!$'()*+,;~[]"


def fetch(
    url,
    timeout,
    retry_pauses=None,
    retry_codes=RETRY_CODES,
    user_agent=USER_AGENT,
    max_url_length=MAX_URL_LENGTH,
):
    """Download a page, if it is HTML.

    At most 2 MB are read; the text is decoded with the page's charset (UTF-8 if it has none), bad bytes replaced.
    A temporary server error (one of ``retry_codes``) is tried again after each pause in ``retry_pauses``; this blocks
    the calling worker thread, which has nothing else to do with this URL anyway.

    Args:
        url (str): An http(s) URL.
        timeout (float): Seconds the server may take to answer.
        retry_pauses (tuple[float, ...] | None): Pauses in seconds between the tries; none means RETRY_PAUSES (read
            at each call, so a test can shorten it).
        retry_codes (tuple[int, ...]): HTTP error codes that are tried again; every other error is final.
        user_agent (str): The User-Agent sent to the web server.
        max_url_length (int): Longest URL accepted, in characters.

    Returns:
        str | None: The HTML, or None if the page is not HTML.

    Raises:
        ValueError: The URL fails is_safe_url (the Gateway checked it, but a worker never trusts what it is given).
        urllib.error.URLError: The server cannot be reached, answers with an error or times out (a dead link).
    """
    if not is_safe_url(url, max_url_length):
        raise ValueError("unsafe url")
    if retry_pauses is None:
        retry_pauses = RETRY_PAUSES
    pauses = list(retry_pauses)
    while True:
        try:
            return _download(url, timeout, user_agent)
        except HTTPError as e:
            if e.code not in retry_codes or not pauses:
                raise
            time.sleep(pauses.pop(0))


def fetch_robots(site, timeout, user_agent=USER_AGENT):
    """Download the robots.txt of a site.

    At most ``MAX_ROBOTS_BYTES`` are read. An error answer is a result, not an exception: the worker publishes it, because
    "this site has no robots.txt" (404) is something the other Downloaders should know too.

    Args:
        site (str): ``scheme://host:port`` of the site, as site_of gives it.
        timeout (float): Seconds the server may take to answer.
        user_agent (str): The User-Agent sent to the web server.

    Returns:
        tuple[int, str]: The HTTP status of ``site``/robots.txt, and its body (empty unless the status is 2xx).

    Raises:
        ValueError: The site fails is_safe_url (a worker never trusts what it is given).
        urllib.error.URLError: The server cannot be reached or times out (nothing to publish).
    """
    if not is_safe_url(site):
        raise ValueError("unsafe site")
    request = Request(site + "/robots.txt", headers={"User-Agent": user_agent})
    try:
        with urlopen(request, timeout=timeout) as response:
            return response.status, response.read(MAX_ROBOTS_BYTES).decode("utf-8", "replace")
    except HTTPError as e:
        e.close()
        return e.code, ""


def _download(url, timeout, user_agent):
    """Make one download attempt (see fetch).

    Characters outside ASCII in the URL (e.g. ".../Página%20principal") are percent-encoded for the request, because
    HTTP/1.1 request lines are ASCII; the URL kept and indexed is the one given. Existing "%XX" escapes are left alone.

    Args:
        url (str): An http(s) URL.
        timeout (float): Seconds the server may take to answer.
        user_agent (str): The User-Agent sent to the web server.

    Returns:
        str | None: The HTML, or None if the page is not HTML.
    """
    # ponytail: a non-ASCII host name (IDN) is not converted to punycode, so such a URL fails as a dead link
    request_url = quote(url, safe=ASCII_PUNCTUATION)
    with urlopen(Request(request_url, headers={"User-Agent": user_agent}), timeout=timeout) as r:
        if "html" not in r.headers.get("Content-Type", ""):
            return None
        return r.read(2_000_000).decode(r.headers.get_content_charset() or "utf-8", "replace")


def parse(url, html, max_words=MAX_WORDS, max_title=MAX_TITLE, max_snippet=MAX_SNIPPET, max_url_length=MAX_URL_LENGTH):
    """Extract from a page what the barrels index.

    Scripts and styles are dropped. Links are made absolute and lose their fragment; links to the page itself
    ("#anchor", its own URL) are dropped, because only links from OTHER pages count as inbound links.

    Args:
        url (str): The page's URL (base of its relative links).
        html (str): Its HTML.
        max_words (int): Most words of the page that are kept.
        max_title (int): Most characters of the title that are kept.
        max_snippet (int): Most characters of the snippet that are kept.
        max_url_length (int): Longest link accepted, in characters.

    Returns:
        dict: The page, as googol.proto's Page:

        - url (str): The URL given.
        - title (str): The <title> as plain text (control characters removed), or the URL if it has none.
        - snippet (str): The first ``max_snippet`` characters of its text, as plain text (HTML is not escaped:
          whoever shows it in a Web page must).
        - words (list[str]): Its words in order, repeats included (for phrase searches), at most ``max_words``.
        - links (list[str]): Its http(s) links to other pages, sorted, without repeats.
    """
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style"]):
        tag.decompose()
    text = " ".join(soup.get_text(" ").split())
    links = {urldefrag(urljoin(url, a["href"]))[0] for a in soup.select("a[href]")}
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
