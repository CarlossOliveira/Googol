// Tests of the logic of the GitHub and AI blocks of the search page (static/js/integrations.js). Run: node --test tests/js/

import assert from "node:assert/strict";
import test from "node:test";

import {
  analysisState,
  flowResult,
  githubMessage,
  loginPath,
  withoutFlowParam,
} from "../../src/web/static/js/integrations.js";

test("U-GH-js-01: the sign-in path carries the page to come back to, encoded", () => {
  assert.equal(loginPath("/search?q=a b&page=1"), "/auth/github/login?next=%2Fsearch%3Fq%3Da%20b%26page%3D1");
});

test("U-GH-js-02: the flow parameter is removed and the rest of the address is kept", () => {
  assert.equal(withoutFlowParam("?q=x&page=2&github=ready"), "?q=x&page=2");
  assert.equal(withoutFlowParam("?github=ready"), "");
  assert.equal(withoutFlowParam("?q=x"), "?q=x");
});

test("U-GH-js-03: what the sign-in left in the address: go on, a notice, or nothing", () => {
  assert.deepEqual(flowResult("?q=x&github=ready"), { ready: true, notice: null });
  assert.equal(flowResult("?github=denied").ready, false);
  assert.ok(flowResult("?github=denied").notice.length > 0);
  assert.ok(flowResult("?github=error").notice.length > 0);
  assert.ok(flowResult("?github=disabled").notice.length > 0);
  assert.deepEqual(flowResult("?github=constructor"), { ready: false, notice: null });
  assert.deepEqual(flowResult("?q=x"), { ready: false, notice: null });
});

test("U-GH-js-04: the answer of the indexing says how many files went where", () => {
  const ok = githubMessage(200, { files: [1, 2, 3, 4, 5], queued: 5, already_known: 0, failed: 0 });
  assert.deepEqual(ok, { text: "5 ficheiros enviados para indexação.", kind: "ok" });
  const mixed = githubMessage(200, { files: [1, 2, 3], queued: 1, already_known: 1, failed: 1 });
  assert.equal(mixed.kind, "warn");
  assert.ok(mixed.text.includes("1 já eram conhecidos") && mixed.text.includes("1 falharam"));
  assert.equal(githubMessage(200, { files: [], queued: 0, already_known: 0, failed: 0 }).kind, "warn");
});

test("U-GH-js-05: errors show the server's message; a limit is a warning; no server is an error", () => {
  assert.deepEqual(githubMessage(429, null, "O GitHub limitou os pedidos."), {
    text: "O GitHub limitou os pedidos.",
    kind: "warn",
  });
  assert.deepEqual(githubMessage(502, null, "O GitHub não respondeu."), { text: "O GitHub não respondeu.", kind: "error" });
  assert.equal(githubMessage(502, null, null).kind, "error");
  assert.equal(githubMessage(0, null, null).kind, "error");
});

test("U-AI-js-01: the analysis is shown as text, hidden when empty, and says when it is off", () => {
  assert.deepEqual(analysisState(200, { text: "Uma análise.", empty: false }), { kind: "text", text: "Uma análise." });
  assert.equal(analysisState(200, { text: "", empty: true }).kind, "empty");
  assert.deepEqual(analysisState(200, { text: "", empty: true, enabled: false }), {
    kind: "disabled",
    text: "A análise por IA está desligada.",
  });
});

test("U-AI-js-02: an AI failure is an error message, never a crash", () => {
  assert.deepEqual(analysisState(502, null, "O serviço de IA não respondeu."), {
    kind: "error",
    text: "O serviço de IA não respondeu.",
  });
  assert.equal(analysisState(0, null, null).kind, "error");
  assert.equal(analysisState(500, null, null).kind, "error");
  assert.equal(analysisState(200, { text: 5 }).kind, "error");
});
