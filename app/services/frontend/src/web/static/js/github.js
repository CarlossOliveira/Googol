// The "index files from GitHub" block of the search page.

import { sendJson } from "./api.js";
import { flowResult, githubMessage, loginPath, withoutFlowParam } from "./integrations.js";
import { showMessage } from "./page.js";

const section = document.getElementById("github");
const button = document.getElementById("github-button");
const message = document.getElementById("github-message");

async function run(query) {
  button.disabled = true;
  showMessage(message, "A procurar ficheiros no GitHub…", "warn");
  const answer = await sendJson("POST", "/api/github/index", { q: query });
  button.disabled = false;
  if (answer.status === 401 && answer.data && answer.data.error.code === "github_login_required") {
    const back = window.location.pathname + withoutFlowParam(window.location.search);
    window.location.assign(loginPath(back));
    return;
  }
  const shown = githubMessage(answer.status, answer.data);
  showMessage(message, shown.text, shown.kind);
}

/**
 * Show the block for a query and handle the way back from GitHub (``?github=ready`` runs the indexing).
 * With the integration off it only says so and disables the button, instead of letting a click fail.
 */
export async function initGithub(query) {
  section.hidden = false;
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
