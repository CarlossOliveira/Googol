// The inlinks page: lists the known pages that link to the URL in ?url= .

import { sendJson } from "./api.js";
import { showMessage } from "./page.js";
import { errorText, safeHref } from "./results.js";

const target = document.getElementById("target");
const message = document.getElementById("message");
const list = document.getElementById("inlinks");
const back = document.getElementById("back");

back.addEventListener("click", () => window.history.back());

async function load() {
  const url = new URLSearchParams(window.location.search).get("url") || "";
  target.textContent = url;
  back.hidden = window.history.length < 2;
  if (url === "") {
    showMessage(message, "Falta o URL da página.", "error");
    return;
  }
  showMessage(message, "A procurar…", "warn");
  const answer = await sendJson("GET", "/api/inlinks?" + new URLSearchParams({ url: url }).toString());
  if (answer.status !== 200 || answer.error !== null || answer.data === null) {
    showMessage(message, errorText(answer.status, answer.error), "error");
    return;
  }
  if (answer.data.urls.length === 0) {
    showMessage(message, "Nenhuma página liga a esta.", "warn");
    return;
  }
  showMessage(message, answer.data.urls.length + " páginas ligam a esta.", "ok");
  for (const address of answer.data.urls) {
    const item = document.createElement("li");
    const href = safeHref(address);
    const text = document.createElement(href === null ? "span" : "a");
    text.textContent = address;
    if (href !== null) {
      text.href = href;
      text.rel = "noopener noreferrer";
    }
    item.append(text);
    list.append(item);
  }
}

load();
