// Tests of the logic of the search and inlinks pages (static/js/results.js). Run: node --test tests/js/

import assert from "node:assert/strict";
import test from "node:test";

import {
  apiSearchPath,
  errorText,
  inlinksPath,
  pagerTargets,
  readParams,
  safeHref,
  searchPath,
} from "../../src/web/static/js/results.js";

test("U-SRCH-js-01: only plain http(s) URLs become links", () => {
  assert.equal(safeHref("https://exemplo.pt/a?b=1"), "https://exemplo.pt/a?b=1");
  for (const bad of ["javascript:alert(1)", "data:text/html,x", "/relativo", "ftp://x", "http://a b", "", null, 5]) {
    assert.equal(safeHref(bad), null, String(bad));
  }
});

test("U-SRCH-js-02: the address gives the query and the page, and a bad page is 0", () => {
  assert.deepEqual(readParams("?q=universidade%20de%20coimbra&page=2"), { q: "universidade de coimbra", page: 2 });
  assert.deepEqual(readParams("?q=  x  "), { q: "x", page: 0 });
  assert.deepEqual(readParams(""), { q: "", page: 0 });
  for (const bad of ["-1", "abc", "1.5", ""]) {
    assert.equal(readParams("?q=x&page=" + bad).page, 0, bad);
  }
});

test("U-SRCH-js-03: paths encode the query, so it cannot add parameters", () => {
  assert.equal(searchPath("a&page=9", 1), "/search?q=a%26page%3D9&page=1");
  assert.equal(apiSearchPath("é ü", 0), "/api/search?q=%C3%A9+%C3%BC&page=0");
  assert.equal(inlinksPath("http://x.test/?a=1&b=2"), "/inlinks?url=http%3A%2F%2Fx.test%2F%3Fa%3D1%26b%3D2");
});

test("U-SRCH-js-04: previous and next exist only where there is a page", () => {
  assert.deepEqual(pagerTargets("x", 0, false, true), { previous: null, next: "/search?q=x&page=1" });
  assert.deepEqual(pagerTargets("x", 1, true, true), { previous: "/search?q=x&page=0", next: "/search?q=x&page=2" });
  assert.deepEqual(pagerTargets("x", 2, true, false), { previous: "/search?q=x&page=1", next: null });
  assert.deepEqual(pagerTargets("x", 0, false, false), { previous: null, next: null });
});

test("U-SRCH-js-05: a failed call shows the server's message, or one made from the status", () => {
  assert.equal(errorText(503, { error: { code: "no_barrels", message: "Não há Barrels ativos." } }), "Não há Barrels ativos.");
  assert.equal(errorText(500, null), "O pedido falhou (erro 500).");
  assert.ok(errorText(0, null).includes("servidor"));
});
