// The "Indexar" button of the search box: sends the typed URL by AJAX, without reloading the page.

import { sendJson } from "./api.js";
import { checkUrl, messageFor } from "./indexing.js";
import { showMessage } from "./page.js";

const input = document.getElementById("q");
const button = document.getElementById("send");
const message = document.getElementById("message");

button.addEventListener("click", async () => {
  const problem = checkUrl(input.value);
  if (problem !== null) {
    showMessage(message, problem, "error");
    input.focus();
    return;
  }
  button.disabled = true;
  button.textContent = "A enviar…";
  showMessage(message, "A enviar o URL…", "warn");
  const answer = await sendJson("POST", "/api/index", { url: input.value });
  const shown = messageFor(answer.status, answer.data, answer.error);
  showMessage(message, shown.text, shown.kind);
  if (answer.status === 202) {
    input.value = "";
  }
  button.disabled = false;
  button.textContent = "Indexar";
  input.focus();
});
