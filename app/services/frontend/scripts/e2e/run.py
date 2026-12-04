"""The demo script in a real browser: indexing, search, inlinks, statistics in real time, a narrow screen.

Needs Playwright and a Chromium:  pip install playwright   (then ``playwright install chromium``, or give the browser
with CHROME=/path/to/chrome). Start ``server.py`` first, then:
    python scripts/e2e/run.py <address of the test pages printed by server.py> [site, default http://localhost:18100]
Prints one PASS or FAIL line per check (the ids are those of docs/specs) and exits 1 if one fails.
"""

import glob
import os
import sys
import time
from pathlib import Path

from playwright.sync_api import Page, sync_playwright

#: What the browser console may report: the 409 of indexing the same URL twice, which the script does on purpose.
EXPECTED = ("status of 409",)

failures: list[str] = []


def check(name: str, passed: bool, detail: str = "") -> None:
    """Print one result and remember a failure."""
    print("%s  %s  %s" % ("PASS" if passed else "FAIL", name, detail))
    if not passed:
        failures.append(name)


def watch(page: Page, problems: list[str]) -> None:
    """Collect the errors and warnings of the console and the exceptions of the scripts of a page."""

    def on_console(message: object) -> None:
        """Keep an error or warning that is not expected."""
        kind = getattr(message, "type", "")
        text = str(getattr(message, "text", ""))
        if kind in ("error", "warning") and not any(part in text for part in EXPECTED):
            problems.append("console %s: %s" % (kind, text))

    def on_error(error: object) -> None:
        """Keep an exception thrown by a script."""
        problems.append("script error: %s" % error)

    page.on("console", on_console)
    page.on("pageerror", on_error)


def browser_path() -> str | None:
    """Return the Chromium to use: ``CHROME``, or the one Playwright downloaded, or None for Playwright's own."""
    if os.environ.get("CHROME"):
        return os.environ["CHROME"]
    found = sorted(glob.glob(str(Path.home() / ".cache/ms-playwright/chromium-*/chrome-linux64/chrome")))
    return found[-1] if found else None


def run(site: str, pages: str) -> None:
    """Run the checks against the Web server at ``site`` whose system serves the test pages at ``pages``."""
    problems: list[str] = []
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=browser_path(), headless=True, args=["--no-sandbox"])
        page = browser.new_page(viewport={"width": 1000, "height": 900})
        watch(page, problems)

        page.goto(site + "/")
        page.fill("#url", pages + "/a")
        page.click("#send")
        page.wait_for_selector("#message:has-text('enviado para indexação')", timeout=10000)
        check("E-IDX-01 indexing by AJAX", page.input_value("#url") == "", page.inner_text("#message"))
        check("E-IDX-01 focus returns to the field", page.evaluate("document.activeElement.id") == "url")
        page.fill("#url", pages + "/a")
        page.click("#send")
        page.wait_for_selector("#message.warn", timeout=10000)
        check("E-IDX-02 a known URL is a warning", "já é conhecido" in page.inner_text("#message"))
        page.fill("#url", "ftp://x")
        page.click("#send")
        page.wait_for_selector("#message.error", timeout=5000)
        check("E-IDX-03 an invalid URL is an error", "inválido" in page.inner_text("#message"))

        end = time.time() + 30
        while time.time() < end:
            page.goto(site + "/search?q=common&page=0")
            page.wait_for_selector("#results li, #message:not([hidden])", timeout=10000)
            if page.locator("#results li").count() == 3:
                break
            time.sleep(0.5)
        titles = page.locator("#results li .title").all_inner_texts()
        check("E-SRCH-01 ordered by inbound links", titles == ["Page /c", "Page /b", "Page /a"], str(titles))
        check("E-SRCH-01 the address can be shared", page.url.endswith("/search?q=common&page=0"))
        page.locator("#results li").first.get_by_text("Páginas que ligam aqui").click()
        page.wait_for_selector("#inlinks li", timeout=10000)
        links = page.locator("#inlinks li").all_inner_texts()
        check("E-SRCH-03 inbound links of the first result", sorted(links) == [pages + "/a", pages + "/b"], str(links))
        page.go_back()
        page.wait_for_selector("#results li")
        check("E-SRCH-02 the Back button restores the results", page.locator("#results li").count() == 3)
        page.goto(site + "/search?q=zzzxyzzz")
        page.wait_for_selector("#message:not([hidden])")
        check("E-SRCH-04 empty state", "Sem resultados" in page.inner_text("#message"))
        page.goto(site + "/search?q=common")
        page.wait_for_selector("#github-message:not([hidden])", timeout=10000)
        check("E-GH-00 integration off: notice and disabled button", page.is_disabled("#github-button"))

        stats = browser.new_page(viewport={"width": 1000, "height": 900})
        watch(stats, problems)
        stats.goto(site + "/stats")
        stats.wait_for_selector("#barrels tr", timeout=10000)
        check("E-WS-03 two Barrels with the time column", stats.locator("#barrels tr").count() == 2)
        check("E-WS-03 the page says it is live", "tempo real" in stats.inner_text("#connection"))
        page.goto(site + "/search?q=universidade+coimbra")
        page.wait_for_selector("#message:not([hidden])")
        stats.wait_for_selector("#top li:has-text('universidade coimbra')", timeout=10000)
        check("E-WS-01 the top 10 updates without a reload", True)

        for target in (page, stats):
            target.set_viewport_size({"width": 360, "height": 740})
        page.goto(site + "/search?q=common")
        page.wait_for_selector("#results li")
        fits = page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
        check("M-NFR-07 no horizontal scroll at 360 px (search)", bool(fits))
        statistics_fit = stats.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
        check("M-NFR-07 no horizontal scroll at 360 px (statistics)", bool(statistics_fit))
        browser.close()
    check("N-NFR-04 the console and the scripts report no error", problems == [], "; ".join(problems))


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(2)
    run(sys.argv[2] if len(sys.argv) > 2 else "http://localhost:18100", sys.argv[1])
    print("FAILED: %s" % ", ".join(failures) if failures else "ALL CHECKS PASSED")
    sys.exit(1 if failures else 0)
