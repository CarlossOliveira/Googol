// "Estou com sorte": goes straight to the first result of the query, or to the results page if there is none.

import { sendJson } from "./api.js";
import { apiSearchPath, safeHref, searchPath } from "./results.js";

const button = document.getElementById("lucky");
const input = document.getElementById("home-q");

async function feelLucky() {
  const q = input.value.trim();
  if (q === "") {
    input.focus();
    return;
  }
  button.disabled = true;
  const answer = await sendJson("GET", apiSearchPath(q, 0));
  let target = searchPath(q, 0);
  if (answer.status === 200 && answer.data !== null && answer.data.results.length > 0) {
    const href = safeHref(answer.data.results[0].url);
    if (href !== null) {
      target = href;
    }
  }
  window.location.assign(target);
}

button.addEventListener("click", feelLucky);
