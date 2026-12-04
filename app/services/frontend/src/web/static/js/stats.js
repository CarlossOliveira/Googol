// The statistics page: listens to the WebSocket and draws each message. No polling: the server sends when something
// changes. Text from the server goes in with textContent.

import { announce, showMessage } from "./page.js";
import { parseMessage, reconnectDelay, socketUrl, stateChanges, stateText } from "./stats_view.js";

const connection = document.getElementById("connection");
const indexed = document.getElementById("indexed");
const top = document.getElementById("top");
const topEmpty = document.getElementById("top-empty");
const table = document.getElementById("barrels-table");
const barrelsBody = document.getElementById("barrels");
const barrelsEmpty = document.getElementById("barrels-empty");

let attempt = 0;
let previous = [];

function cell(text) {
  const element = document.createElement("td");
  element.textContent = text;
  return element;
}

function draw(view) {
  indexed.textContent = String(view.indexed_pages);
  top.replaceChildren();
  for (const query of view.top_searches) {
    const item = document.createElement("li");
    item.textContent = query;
    top.append(item);
  }
  topEmpty.hidden = view.top_searches.length > 0;
  barrelsBody.replaceChildren();
  for (const barrel of view.barrels) {
    const row = document.createElement("tr");
    row.append(cell(barrel.address), cell(stateText(barrel.state)), cell(String(barrel.size)), cell(barrel.avg_text));
    barrelsBody.append(row);
  }
  table.hidden = view.barrels.length === 0;
  barrelsEmpty.hidden = view.barrels.length > 0;
  for (const sentence of stateChanges(previous, view.barrels)) {
    announce(sentence);
  }
  previous = view.barrels;
}

function connect() {
  const socket = new WebSocket(socketUrl(window.location));
  socket.addEventListener("message", (event) => {
    const view = parseMessage(event.data);
    if (view === null) {
      return; // not a message this page knows: keep what is on screen
    }
    attempt = 0;
    if (view.status === "ok") {
      showMessage(connection, "Atualizado em tempo real.", "ok");
      draw(view);
    } else {
      showMessage(connection, "O sistema não está a responder. A tentar outra vez…", "error");
      draw(view);
    }
  });
  socket.addEventListener("close", () => {
    const delay = reconnectDelay(attempt);
    attempt += 1;
    showMessage(connection, "Ligação perdida. A reconectar…", "warn");
    window.setTimeout(connect, delay);
  });
}

connect();
