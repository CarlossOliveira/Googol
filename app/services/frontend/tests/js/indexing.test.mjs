// Tests of the logic of the "index a URL" page (static/js/indexing.js). Run: node --test tests/js/

import assert from "node:assert/strict";
import test from "node:test";

import { checkUrl, messageFor } from "../../src/web/static/js/indexing.js";

test("U-IDX-js-01: an empty or blank URL is refused with a message", () => {
  assert.equal(checkUrl(""), "Escreva um URL.");
  assert.equal(checkUrl("   "), "Escreva um URL.");
});

test("U-IDX-js-02: only http and https URLs without spaces pass", () => {
  assert.equal(checkUrl("https://exemplo.pt/a?b=1"), null);
  assert.equal(checkUrl("  http://exemplo.pt  "), null);
  for (const bad of ["ftp://x", "javascript:alert(1)", "exemplo.pt", "http://x y"]) {
    assert.notEqual(checkUrl(bad), null, bad);
  }
});

test("U-IDX-js-03: 202 is a success that repeats the URL", () => {
  const shown = messageFor(202, { status: "queued", url: "https://exemplo.pt/" });
  assert.equal(shown.kind, "ok");
  assert.ok(shown.text.includes("https://exemplo.pt/"));
});

test("U-IDX-js-04: 409 is a warning, the other errors are errors, and the server's message is used", () => {
  const body = { error: { code: "already_known", message: "Este URL já é conhecido." } };
  assert.deepEqual(messageFor(409, body), { text: "Este URL já é conhecido.", kind: "warn" });
  assert.equal(messageFor(503, { error: { code: "unavailable", message: "Indisponível." } }).kind, "error");
});

test("U-IDX-js-05: a network failure or an answer that is not JSON still gives a message", () => {
  assert.equal(messageFor(0, null).kind, "error");
  assert.ok(messageFor(0, null).text.length > 0);
  assert.equal(messageFor(500, null).text, "Não foi possível indexar o URL.");
});
