// The "index files from GitHub" block of the search page.

import { sendJson } from "./api.js";
import { flowResult, githubMessage, loginPath, withoutFlowParam } from "./integrations.js";
import { showMessage } from "./page.js";
import { safeHref } from "./results.js";

const section = document.getElementById("github");
const button = document.getElementById("github-button");
const message = document.getElementById("github-message");
const files = document.getElementById("github-files");

const STATUS_TEXT = { queued: "enviado", already_known: "já conhecido", failed: "falhou" };

/** Where the files of a query are kept, so they stay on screen when the page changes. */
function storageKey(query) {
  return "github-files:" + query;
}

function savedFiles(query) {
  try {
    return JSON.parse(sessionStorage.getItem(storageKey(query))) || [];
  } catch {
    return [];
  }
}

/** List the files that were asked for, each with what happened to it (text only, never HTML). */
function drawFiles(list) {
  files.replaceChildren();
  for (const file of list) {
    const item = document.createElement("li");
    const link = document.createElement("a");
    link.textContent = file.url;
    link.href = safeHref(file.url) || "#";
    link.rel = "noopener noreferrer";
    const status = document.createElement("span");
    status.textContent = " (" + (STATUS_TEXT[file.status] || file.status) + ")";
    item.append(link, status);
    files.append(item);
  }
}

async function run(query) {
  const known = savedFiles(query);
  button.disabled = true;
  showMessage(message, "A procurar ficheiros no GitHub…", "warn");
  const answer = await sendJson("POST", "/api/github/index", { q: query });
  button.disabled = false;
  if (answer.status === 401) {
    const back = window.location.pathname + withoutFlowParam(window.location.search);
    window.location.assign(loginPath(back));
    return;
  }
  const shown = githubMessage(answer.status, answer.data, answer.error);
  showMessage(message, shown.text, shown.kind);
  if (answer.status === 200 && answer.data !== null) {
    const all = known.concat(answer.data.files);
    sessionStorage.setItem(storageKey(query), JSON.stringify(all));
    drawFiles(all);
  }
}

/**
 * Show the block for a query and handle the way back from GitHub (``?github=ready`` runs the indexing).
 * With the integration off it only says so and disables the button, instead of letting a click fail.
 */
export async function initGithub(query) {
  section.hidden = false;
  drawFiles(savedFiles(query));
  const state = await sendJson("GET", "/api/github/session");
  if (state.status === 200 && state.data && state.data.enabled === false) {
    button.disabled = true;
    showMessage(message, "A integração com o GitHub está desligada.", "warn");
    return;
  }
  button.addEventListener("click", () => run(query));
  const flow = flowResult(window.location.search);
  if (flow.notice !== null) {
    showMessage(message, flow.notice, "warn");
  }
  if (flow.ready || flow.notice !== null) {
    window.history.replaceState(null, "", window.location.pathname + withoutFlowParam(window.location.search));
  }
  if (flow.ready) {
    run(query);
  }
}
