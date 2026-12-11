// The "AI analysis" block of the search page. It is asked for after the results are shown, so they never wait for it.

import { sendJson } from "./api.js";
import { analysisState } from "./integrations.js";

const section = document.getElementById("analysis");
const text = document.getElementById("analysis-text");

/** Show "A analisar…" right away, before the results arrive, unless the analysis of this query is already saved. */
export function showAnalysisPending(query) {
  if (sessionStorage.getItem("analysis:" + query) !== null) {
    return;
  }
  section.hidden = false;
  section.setAttribute("aria-busy", "true");
  text.textContent = "A analisar…";
}

export function hideAnalysis() {
  section.removeAttribute("aria-busy");
  section.hidden = true;
}

/** Ask for the analysis of a query once (always from its first page) and show it as plain text (never as HTML). Other pages reuse it. */
export async function initAnalysis(query) {
  const key = "analysis:" + query;
  const saved = sessionStorage.getItem(key);
  if (saved !== null) {
    text.textContent = saved;
    section.hidden = false;
    return;
  }
  section.hidden = false;
  section.setAttribute("aria-busy", "true");
  text.textContent = "A analisar…";
  const path = "/api/analysis?" + new URLSearchParams({ q: query, page: "0" }).toString();
  const answer = await sendJson("GET", path, undefined, 60000);
  section.removeAttribute("aria-busy");
  const state = analysisState(answer.status, answer.data, answer.error);
  if (state.kind === "empty") {
    section.hidden = true;
    return;
  }
  text.textContent = state.text;
  if (state.kind === "text") {
    sessionStorage.setItem(key, state.text);
  }
}
