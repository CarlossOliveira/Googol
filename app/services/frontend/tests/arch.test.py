"""Tests of the base of the frontend (spec 00): the health check, the settings, the error pages and the layers."""

import ast
import tempfile
import unittest
from pathlib import Path

import web_helpers

from services.common.config.resources import Resources

#: The frontend's source folder.
SRC = Path(__file__).parent.parent / "src"

#: The layers of ``web``, from the bottom: a module may import only from the ones listed for its folder.
ALLOWED = {
    "common": ("common",),
    "types": ("common",),
    "components": ("common", "types"),
    "controllers": ("common", "types", "components"),
}


def web_modules() -> list[Path]:
    """Return every Python file of the ``web`` package."""
    return sorted((SRC / "web").rglob("*.py"))


class HealthTest(unittest.TestCase):
    """RF-ARQ-04, RNF-ARQ-01."""

    def setUp(self) -> None:
        """Build the application with a Gateway that does not exist."""
        self.directory = tempfile.TemporaryDirectory()
        self.config = web_helpers.write_config(self.directory.name, {"GATEWAYS": "localhost:1"})
        _, self.client = web_helpers.make_client(self.config)

    def tearDown(self) -> None:
        """Remove the folder."""
        self.directory.cleanup()

    def test_healthz_answers_without_a_gateway(self) -> None:
        """U-ARQ-01: ``/healthz`` answers 200 and ok with no Gateway running."""
        reply = self.client.get("/healthz")
        self.assertEqual(reply.status_code, 200)
        self.assertEqual(reply.json(), {"status": "ok"})

    def test_unknown_page_is_the_sites_404(self) -> None:
        """U-ARQ-05: an unknown path gets the site's own HTML page, with no traceback."""
        reply = self.client.get("/nao-existe")
        self.assertEqual(reply.status_code, 404)
        self.assertIn("text/html", reply.headers["content-type"])
        self.assertIn("Página não encontrada", reply.text)
        self.assertNotIn("Traceback", reply.text)

    def test_head_works_on_pages_and_health(self) -> None:
        """RF-ARQ-04: a HEAD request (what health checkers send) answers 200, with no body."""
        for path in ("/healthz", "/", "/search", "/stats"):
            reply = self.client.head(path)
            self.assertEqual(reply.status_code, 200, path)
            self.assertEqual(reply.content, b"", path)

    def test_wrong_method_is_the_sites_405(self) -> None:
        """U-ARQ-05: a wrong method gets the site's own error page, with status 405."""
        reply = self.client.post("/healthz")
        self.assertEqual(reply.status_code, 405)
        self.assertIn("Não foi possível concluir o pedido", reply.text)

    def test_api_errors_are_json(self) -> None:
        """U-ARQ-05: under ``/api`` an error is a problem (RFC 9457) as JSON, never HTML."""
        reply = self.client.get("/api/nao-existe")
        self.assertEqual(reply.status_code, 404)
        self.assertTrue(reply.headers["content-type"].startswith("application/problem+json"))
        self.assertEqual(reply.json()["type"], "/problems/not-found")
        self.assertIn('"/api/nao-existe" não existe', reply.json()["detail"])

    def test_api_documentation_pages_are_off(self) -> None:
        """The generated API pages (``/docs``, ``/openapi.json``) are not served."""
        for path in ("/docs", "/redoc", "/openapi.json"):
            self.assertEqual(self.client.get(path).status_code, 404, path)


class SettingsTest(unittest.TestCase):
    """RNF-ARQ-03, RF-ARQ-03."""

    def test_missing_key_is_a_key_error_naming_it(self) -> None:
        """U-ARQ-02: a file without ``PAGE_SIZE`` stops the start-up with that key."""
        with tempfile.TemporaryDirectory() as directory:
            config = web_helpers.write_config(directory, drop=("PAGE_SIZE",))
            with self.assertRaises(KeyError) as raised:
                web_helpers.make_client(config)
            self.assertEqual(raised.exception.args[0], "PAGE_SIZE")

    def test_example_gives_typed_settings(self) -> None:
        """U-ARQ-03: the example file loads, with numbers where numbers belong."""
        with tempfile.TemporaryDirectory() as directory:
            config = web_helpers.write_config(directory)
            app, _ = web_helpers.make_client(config)
            settings = app.state.settings
            self.assertIsInstance(settings.gateway_timeout, float)
            self.assertIsInstance(settings.page_size, int)
            self.assertGreater(settings.max_query_length, 0)

    def test_https_is_optional_and_its_files_are_in_data_secrets(self) -> None:
        """RF-NFR-11: HTTPS is off by default, and the example always names the certificate and key in ``data/secrets``."""
        with tempfile.TemporaryDirectory() as directory:
            config = web_helpers.write_config(directory)
            self.assertEqual(config.get("HTTPS_ENABLED"), "false")
            self.assertEqual(config.get("SSL_CERT"), "data/secrets/cert.pem")
            self.assertEqual(config.get("SSL_KEY"), "data/secrets/key.pem")

    def test_gateways_are_read_again_when_the_file_changes(self) -> None:
        """U-ARQ-04: a Gateway added to the file is used at the next call, with nothing restarted."""
        with tempfile.TemporaryDirectory() as directory:
            config = web_helpers.write_config(directory, {"GATEWAYS": "localhost:1"})
            resources = Resources(config)
            self.assertEqual(resources.every("gateways"), ["localhost:1"])
            web_helpers.write_config(directory, {"GATEWAYS": "localhost:1,localhost:2"})
            self.assertEqual(resources.every("gateways"), ["localhost:1", "localhost:2"])


class StructureTest(unittest.TestCase):
    """RNF-ARQ-01, RNF-ARQ-02."""

    def test_layers_only_point_down(self) -> None:
        """U-ARQ-06: each folder of ``web`` imports only from the layers below it, never from its own."""
        problems = []
        for path in web_modules():
            relative = path.relative_to(SRC / "web")
            if len(relative.parts) == 1:
                continue  # app.py wires everything
            layer = relative.parts[0]
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                if isinstance(node, ast.ImportFrom) and node.module is not None:
                    parts = node.module.split(".")
                    if parts[0] == "web" and len(parts) > 1 and parts[1] not in ALLOWED[layer]:
                        problems.append("%s imports %s" % (relative, node.module))
        self.assertEqual(problems, [])

    def test_no_html_in_python_code(self) -> None:
        """N-NFR-01: no Python file has an HTML tag; all the HTML is in the templates."""
        tags = ("<div", "<html", "<p>", "<ul", "<table", "<span", "<a href")
        found = []
        for path in [*web_modules(), SRC / "webserver.py"]:
            text = path.read_text(encoding="utf-8")
            for tag in tags:
                if tag in text:
                    found.append("%s has %s" % (path.name, tag))
        self.assertEqual(found, [])

    def test_javascript_never_parses_server_text_as_html(self) -> None:
        """S-NFR-02: no script uses ``innerHTML``, ``outerHTML``, ``insertAdjacentHTML``, ``document.write`` or ``eval``."""
        banned = ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval(", "new Function")
        found = []
        for path in sorted((SRC / "web" / "static").rglob("*.js")):
            text = path.read_text(encoding="utf-8")
            for word in banned:
                if word in text:
                    found.append("%s has %s" % (path.name, word))
        self.assertEqual(found, [])

    def test_pages_have_no_inline_script_or_handler(self) -> None:
        """S-NFR-05: HTML pages only load scripts by ``src`` and have no ``onclick``-style handlers (strict CSP)."""
        found = []
        for path in sorted((SRC / "web" / "static").glob("*.html")):
            text = path.read_text(encoding="utf-8")
            if "<script>" in text or " onclick=" in text or " onload=" in text or " onsubmit=" in text:
                found.append(path.name)
        self.assertEqual(found, [])

    def test_no_print_in_the_server_code(self) -> None:
        """RNF-ARQ-06: the server logs through ``logging``; only the usage line of the entry point prints."""
        for path in web_modules():
            self.assertNotIn("print(", path.read_text(encoding="utf-8"), path.name)


if __name__ == "__main__":
    unittest.main()
