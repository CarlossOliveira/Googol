"""web: download a page and turn its HTML into what the barrels index. No threads, no gRPC.

Layer 2 (downloader component). Parsing is done with BeautifulSoup (the enunciado's jsoup), the words with the same
words() the Gateway uses on queries.
"""

from urllib.parse import urldefrag, urljoin, urlparse
from urllib.request import Request, urlopen

from bs4 import BeautifulSoup

from services.common.text.words import words

# ponytail: phrases are only found in the first MAX_WORDS words of a page (keeps a Page far below gRPC's 4 MB);
# a positional index instead of the whole text if long pages must be searchable to the end
#: Most words of a page that are kept (and searchable).
MAX_WORDS = 20000
#: User-Agent sent to every site the workers download from.
USER_AGENT = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/155.0.0.0 Safari/537.36"


def fetch(url, timeout):
    """Download a page, if it is HTML.

    At most 2 MB are read; the text is decoded with the page's charset (UTF-8 if it has none), bad bytes replaced.

    Args:
        url (str): An http(s) URL.
        timeout (float): Seconds the server may take to answer.

    Returns:
        str | None: The HTML, or None if the page is not HTML.

    Raises:
        urllib.error.URLError: The server cannot be reached, answers with an error or times out (a dead link).
    """
    with urlopen(Request(url, headers={"User-Agent": USER_AGENT}), timeout=timeout) as r:
        if "html" not in r.headers.get("Content-Type", ""):
            return None
        return r.read(2_000_000).decode(r.headers.get_content_charset() or "utf-8", "replace")


def parse(url, html):
    """Extract from a page what the barrels index.

    Scripts and styles are dropped. Links are made absolute and lose their fragment; links to the page itself
    ("#anchor", its own URL) are dropped, because only links from OTHER pages count as inbound links.

    Args:
        url (str): The page's URL (base of its relative links).
        html (str): Its HTML.

    Returns:
        dict: The page, as googol.proto's Page:

        - url (str): The URL given.
        - title (str): The <title>, or the URL if it has none.
        - snippet (str): The first 200 characters of its text.
        - words (list[str]): Its words in order, repeats included (for phrase searches), at most MAX_WORDS.
        - links (list[str]): Its http(s) links to other pages, sorted, without repeats.
    """
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style"]):
        tag.decompose()
    text = " ".join(soup.get_text(" ").split())
    links = {urldefrag(urljoin(url, a["href"]))[0] for a in soup.select("a[href]")}
    me = urldefrag(url)[0]
    return {
        "url": url,
        "title": soup.title.string.strip() if soup.title and soup.title.string else url,
        "snippet": text[:200],
        "words": words(text)[:MAX_WORDS],
        "links": sorted(l for l in links if l != me and urlparse(l).scheme in ("http", "https")),
    }
