// The "AI analysis" block of the search page. It is asked for after the results are shown, so they never wait for it.

import { sendJson } from "./api.js";
import { analysisState } from "./integrations.js";

const section = document.getElementById("analysis");
const text = document.getElementById("analysis-text");

/** Ask for the analysis of a page of results and show it as plain text (never as HTML). */
export async function initAnalysis(query, page) {
  section.hidden = false;
  section.setAttribute("aria-busy", "true");
  text.textContent = "A gerar a análise…";
  const path = "/api/analysis?" + new URLSearchParams({ q: query, page: String(page) }).toString();
  const answer = await sendJson("GET", path, undefined, 60000);
  section.removeAttribute("aria-busy");
  const state = analysisState(answer.status, answer.data, answer.error);
  if (state.kind === "empty") {
    section.hidden = true;
    return;
  }
  text.textContent = state.text;
}
