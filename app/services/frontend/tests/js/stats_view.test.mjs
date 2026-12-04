// Tests of the logic of the statistics page (static/js/stats_view.js). Run: node --test tests/js/

import assert from "node:assert/strict";
import test from "node:test";

import { parseMessage, reconnectDelay, socketUrl, stateChanges, stateText } from "../../src/web/static/js/stats_view.js";

const OK = {
  status: "ok",
  top_searches: ["a", "b"],
  indexed_pages: 3,
  barrels: [{ address: "b1:1", size: 3, state: "synced", avg_ds: 2, avg_text: "2,0 ds" }],
};

test("U-WS-js-01: every state has a text, and an unknown one is not a crash", () => {
  assert.equal(stateText("synced"), "Sincronizado");
  assert.equal(stateText("syncing"), "A sincronizar");
  assert.equal(stateText("down"), "Em baixo");
  assert.equal(stateText("constructor"), "Desconhecido");
  assert.equal(stateText(undefined), "Desconhecido");
});

test("U-WS-03: a good message is read, a malformed one is ignored", () => {
  assert.deepEqual(parseMessage(JSON.stringify(OK)), OK);
  for (const bad of ["not json", "null", "5", "{}", '{"status":"ok"}', '{"status":"ok","top_searches":[1],"indexed_pages":0,"barrels":[]}']) {
    assert.equal(parseMessage(bad), null, bad);
  }
  const broken = { ...OK, barrels: [{ address: "b1:1" }] };
  assert.equal(parseMessage(JSON.stringify(broken)), null);
});

test("U-WS-js-02: an unavailable message is read and has nothing to draw", () => {
  const view = parseMessage('{"status":"unavailable","top_searches":[],"indexed_pages":0,"barrels":[]}');
  assert.equal(view.status, "unavailable");
  assert.deepEqual(view.barrels, []);
});

test("U-WS-js-03: the socket address follows the page's scheme and host", () => {
  assert.equal(socketUrl({ protocol: "http:", host: "localhost:8000" }), "ws://localhost:8000/ws/stats");
  assert.equal(socketUrl({ protocol: "https:", host: "googol.test" }), "wss://googol.test/ws/stats");
});

test("I-WS-11: the pause before reconnecting doubles from 1 s up to 30 s", () => {
  assert.deepEqual([0, 1, 2, 3, 4, 5, 6, 10].map(reconnectDelay), [1000, 2000, 4000, 8000, 16000, 30000, 30000, 30000]);
});

test("E-WS-02: a Barrel changing state or joining is a sentence for the screen reader", () => {
  const before = [{ address: "b1:1", state: "synced" }];
  const after = [
    { address: "b1:1", state: "down" },
    { address: "b2:2", state: "synced" },
  ];
  assert.deepEqual(stateChanges(before, after), ["Barrel b1:1: em baixo.", "Barrel b2:2 ligou-se."]);
  assert.deepEqual(stateChanges([], after), []);
  assert.deepEqual(stateChanges(after, after), []);
});
