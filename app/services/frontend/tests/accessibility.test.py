"""Tests of accessibility and responsiveness (spec 05) that a machine can check on the static pages and the CSS."""

import re
import unittest
from html.parser import HTMLParser
from pathlib import Path

#: The static files of the site.
STATIC = Path(__file__).parent.parent / "src" / "web" / "static"

#: The least contrast of normal text on its background that WCAG 2.2 level AA accepts.
MIN_CONTRAST = 4.5


class Page(HTMLParser):
    """Reads an HTML page and keeps what the accessibility checks need."""

    def __init__(self) -> None:
        """Start empty."""
        super().__init__()
        self.tags: list[tuple[str, dict[str, str | None]]] = []
        self.title = ""
        self.headings: list[int] = []
        self.label_targets: set[str] = set()
        self.open: list[tuple[str, dict[str, str | None], list[str]]] = []
        self.unnamed: list[str] = []
        self.in_title = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        """Record a tag; the ones that need a name collect their text until they close."""
        attributes = dict(attrs)
        self.tags.append((tag, attributes))
        if tag == "title":
            self.in_title = True
        if tag in ("h1", "h2", "h3", "h4"):
            self.headings.append(int(tag[1]))
        if tag == "label" and attributes.get("for"):
            self.label_targets.add(str(attributes["for"]))
        if tag in ("button", "a", "label"):
            self.open.append((tag, attributes, []))

    def handle_data(self, data: str) -> None:
        """Give text to the title and to the tags waiting for a name."""
        if self.in_title:
            self.title += data
        for _, _, texts in self.open:
            texts.append(data)

    def handle_endtag(self, tag: str) -> None:
        """Close a tag; one with no text and no ``aria-label`` has no accessible name."""
        if tag == "title":
            self.in_title = False
        if self.open and self.open[-1][0] == tag:
            name, attributes, texts = self.open.pop()
            if name in ("button", "a") and "".join(texts).strip() == "" and not attributes.get("aria-label"):
                self.unnamed.append("<%s id=%s>" % (name, attributes.get("id")))

    def elements(self, tag: str) -> list[dict[str, str | None]]:
        """Return the attributes of every ``tag`` in the page."""
        return [attributes for name, attributes in self.tags if name == tag]


def pages() -> dict[str, Page]:
    """Return every static HTML page, read."""
    found = {}
    for path in sorted(STATIC.glob("*.html")):
        page = Page()
        page.feed(path.read_text(encoding="utf-8"))
        found[path.name] = page
    return found


def luminance(color: str) -> float:
    """Return the relative luminance (WCAG) of a ``#rrggbb`` colour."""
    channels = []
    for start in (1, 3, 5):
        value = int(color[start : start + 2], 16) / 255
        channels.append(value / 12.92 if value <= 0.03928 else ((value + 0.055) / 1.055) ** 2.4)
    return 0.2126 * channels[0] + 0.7152 * channels[1] + 0.0722 * channels[2]


def contrast(first: str, second: str) -> float:
    """Return the WCAG contrast ratio between two ``#rrggbb`` colours (1 to 21)."""
    lighter, darker = sorted((luminance(first), luminance(second)), reverse=True)
    return (lighter + 0.05) / (darker + 0.05)


def variables(block: str) -> dict[str, str]:
    """Return the ``--name: #rrggbb`` colours of a CSS block."""
    return dict(re.findall(r"(--[a-z]+):\s*(#[0-9a-fA-F]{6})", block))


class PagesTest(unittest.TestCase):
    """A-NFR-01 to A-NFR-05: the structure of every page."""

    def test_there_are_pages_to_check(self) -> None:
        """The site has its pages (a test that checks nothing is not a test)."""
        self.assertGreaterEqual(len(pages()), 6)

    def test_language_title_and_viewport(self) -> None:
        """A-NFR-01 and M-NFR-07: each page has ``lang``, a title and the viewport that makes it responsive."""
        for name, page in pages().items():
            self.assertEqual(page.elements("html")[0].get("lang"), "pt-PT", name)
            self.assertNotEqual(page.title.strip(), "", name)
            viewports = [tag.get("content") for tag in page.elements("meta") if tag.get("name") == "viewport"]
            self.assertEqual(viewports, ["width=device-width, initial-scale=1"], name)

    def test_landmarks_and_skip_link(self) -> None:
        """A-NFR-01 and A-NFR-02: one ``main`` that can take the focus, a named ``nav`` and a skip link first."""
        for name, page in pages().items():
            mains = page.elements("main")
            self.assertEqual(len(mains), 1, name)
            self.assertEqual((mains[0].get("id"), mains[0].get("tabindex")), ("content", "-1"), name)
            navs = page.elements("nav")
            self.assertTrue(all(nav.get("aria-label") for nav in navs), name)
            first_link = page.elements("a")[0]
            self.assertEqual((first_link.get("href"), first_link.get("class")), ("#content", "skip"), name)

    def test_headings_are_in_order(self) -> None:
        """A-NFR-01: exactly one ``h1`` first, and no level skipped."""
        for name, page in pages().items():
            self.assertEqual(page.headings[0], 1, name)
            self.assertEqual(page.headings.count(1), 1, name)
            for before, after in zip(page.headings, page.headings[1:]):
                self.assertLessEqual(after, before + 1, name)

    def test_every_field_has_a_label(self) -> None:
        """A-NFR-01: each visible input has a ``label`` for it (or an ``aria-label``)."""
        for name, page in pages().items():
            for field in page.elements("input"):
                if field.get("type") == "hidden":
                    continue
                self.assertTrue(field.get("id") in page.label_targets or field.get("aria-label"), (name, field))

    def test_every_button_and_link_has_a_name(self) -> None:
        """A-NFR-05: buttons and links have text or an ``aria-label``."""
        for name, page in pages().items():
            self.assertEqual(page.unnamed, [], name)

    def test_pages_with_scripts_have_a_live_region(self) -> None:
        """A-NFR-05: a page that changes by script announces it through a ``role="status"`` region."""
        for name, page in pages().items():
            scripts = [tag for tag in page.elements("script") if tag.get("src")]
            if scripts:
                regions = [tag for tag in page.elements("div") if tag.get("role") == "status"]
                self.assertEqual(len(regions), 1, name)
                self.assertEqual(regions[0].get("aria-live"), "polite", name)

    def test_tables_have_a_caption_and_header_scopes(self) -> None:
        """A-NFR-01: a table has a ``caption`` and every header cell says what it heads."""
        for name, page in pages().items():
            if page.elements("table"):
                self.assertTrue(page.elements("caption"), name)
                self.assertTrue(all(cell.get("scope") == "col" for cell in page.elements("th")), name)


class StyleTest(unittest.TestCase):
    """A-NFR-02, A-NFR-04 and M-NFR-07: the CSS."""

    css = (STATIC / "app.css").read_text(encoding="utf-8")

    def themes(self) -> dict[str, dict[str, str]]:
        """Return the colours of the light and of the dark theme."""
        light = variables(self.css.split("@media", 1)[0])
        dark = variables(self.css.split("@media", 1)[1].split("* {", 1)[0])
        return {"light": light, "dark": dark}

    def test_text_has_enough_contrast_in_both_themes(self) -> None:
        """A-NFR-04: every text colour has 4.5:1 or more on the backgrounds it is used on, light and dark."""
        pairs = [
            ("--fg", "--bg"), ("--muted", "--bg"), ("--accent", "--bg"), ("--ok", "--bg"), ("--warn", "--bg"),
            ("--error", "--bg"), ("--fg", "--surface"), ("--muted", "--surface"), ("--ok", "--surface"),
            ("--warn", "--surface"), ("--error", "--surface"), ("--bg", "--accent"), ("--accent", "--surface"),
        ]  # fmt: skip
        for theme, colours in self.themes().items():
            for text, background in pairs:
                ratio = contrast(colours[text], colours[background])
                self.assertGreaterEqual(ratio, MIN_CONTRAST, "%s: %s on %s is %.2f" % (theme, text, background, ratio))

    def test_the_focus_is_visible(self) -> None:
        """A-NFR-02: ``:focus-visible`` draws an outline."""
        self.assertRegex(self.css, r":focus-visible\s*\{[^}]*outline:\s*3px")

    def test_touch_targets_are_at_least_44_pixels(self) -> None:
        """M-NFR-06: buttons, fields and the links of the menu are 44 px high or more."""
        for selector in (r"button,\s*\.button", r"input\[type=\"text\"\]", r"nav a"):
            self.assertRegex(self.css, selector + r"[^{]*\{[^}]*min-height:\s*44px")

    def test_the_layout_adapts(self) -> None:
        """M-NFR-07: no fixed width of 10 px or more (only ``max-width``; the 1 px hides text), and tables scroll."""
        self.assertNotRegex(self.css, r"(?<!max-)(?<!min-)width:\s*\d{2,}px")
        self.assertIn("overflow-x: auto", self.css)


if __name__ == "__main__":
    unittest.main()
