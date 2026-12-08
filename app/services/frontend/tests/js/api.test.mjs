// Tests of how the browser reads the API's answer (static/js/api.js). Run: node --test tests/js/

import assert from "node:assert/strict";
import test from "node:test";

import { parseLinks, readBody } from "../../src/web/static/js/api.js";

test("U-API-js-01: a success is the resource itself, with no error and no type", () => {
  assert.deepEqual(readBody(200, { urls: [] }), { error: null, type: null, data: { urls: [] } });
  assert.deepEqual(readBody(202, { url: "https://x.pt/" }), {
    error: null,
    type: null,
    data: { url: "https://x.pt/" },
  });
});

test("U-API-js-02: a failure is a problem: the detail is the error and the type says what kind", () => {
  const detail = "A pesquisa tem 245 caracteres; o máximo é 200. Encurte os termos e tente outra vez.";
  const problem = { type: "/problems/query-too-long", title: "Bad Request", status: 400, detail: detail, instance: "/api/search" };
  assert.deepEqual(readBody(400, problem), { error: detail, type: "/problems/query-too-long", data: null });
});

test("U-API-js-03: a failure that is not a problem (HTML, null, no detail) gives no error, so the status is used", () => {
  const nothing = { error: null, type: null, data: null };
  for (const body of [null, "texto", 5, [], {}, { detail: 5 }, { error: "x" }]) {
    assert.deepEqual(readBody(500, body), nothing, JSON.stringify(body));
  }
});

test("U-API-js-04: the Link header gives the relations that exist and no others", () => {
  const header = '</api/search?q=a&page=0>; rel="prev", </api/search?q=a&page=2>; rel="next"';
  assert.deepEqual(parseLinks(header), { prev: "/api/search?q=a&page=0", next: "/api/search?q=a&page=2" });
  assert.deepEqual(parseLinks('</api/search?q=a&page=1>; rel="next"'), { next: "/api/search?q=a&page=1" });
  for (const none of ["", null, undefined, "garbage"]) {
    assert.deepEqual(parseLinks(none), {}, String(none));
  }
});
