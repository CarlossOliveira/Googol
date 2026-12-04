// The search page: reads ?q= and ?page= from the address, asks the API and draws the results.
// Every text from the server goes in with textContent, so a title such as "<script>" stays text.

import { sendJson } from "./api.js";
import { initAnalysis } from "./analysis.js";
import { initGithub } from "./github.js";
import { announce, showMessage } from "./page.js";
import { apiSearchPath, errorText, inlinksPath, pagerTargets, readParams, safeHref } from "./results.js";

const input = document.getElementById("q");
const message = document.getElementById("message");
const summary = document.getElementById("summary");
const list = document.getElementById("results");
const pager = document.getElementById("pager");

/** One result: a title that is a link (when the URL is safe), the full URL, the quote and the inlinks link. */
function drawResult(result) {
  const item = document.createElement("li");
  const href = safeHref(result.url);
  const title = document.createElement(href === null ? "span" : "a");
  title.className = "title";
  title.textContent = result.title || result.url;
  if (href !== null) {
    title.href = href;
    title.rel = "noopener noreferrer";
  }
  const address = document.createElement("div");
  address.className = "url";
  address.textContent = result.url;
  const quote = document.createElement("p");
  quote.textContent = result.snippet;
  const inlinks = document.createElement("a");
  inlinks.href = inlinksPath(result.url);
  inlinks.textContent = "Páginas que ligam aqui";
  item.append(title, address, quote, inlinks);
  return item;
}

/** One link of the pager, or a disabled one when there is no such page. */
function drawPagerLink(text, target) {
  if (target === null) {
    const off = document.createElement("span");
    off.textContent = text;
    off.setAttribute("aria-disabled", "true");
    return off;
  }
  const link = document.createElement("a");
  link.href = target;
  link.textContent = text;
  return link;
}

function draw(data, params) {
  list.replaceChildren();
  pager.replaceChildren();
  if (data.results.length === 0) {
    showMessage(message, params.page === 0 ? "Sem resultados para esta pesquisa." : "Não há mais resultados.", "warn");
  } else {
    showMessage(message, "", "ok");
    for (const result of data.results) {
      list.append(drawResult(result));
    }
    summary.textContent = "Resultados, página " + (params.page + 1);
    summary.hidden = false;
    announce(data.results.length + " resultados na página " + (params.page + 1));
  }
  const targets = pagerTargets(params.q, params.page, data.has_previous, data.has_next);
  if (data.has_previous || data.has_next) {
    pager.append(drawPagerLink("← Anterior", targets.previous), drawPagerLink("Seguinte →", targets.next));
  }
}

async function load() {
  const params = readParams(window.location.search);
  input.value = params.q;
  if (params.q === "") {
    input.focus();
    return;
  }
  document.title = params.q + " · Googol";
  list.setAttribute("aria-busy", "true");
  showMessage(message, "A pesquisar…", "warn");
  const answer = await sendJson("GET", apiSearchPath(params.q, params.page));
  list.removeAttribute("aria-busy");
  if (answer.status !== 200) {
    showMessage(message, errorText(answer.status, answer.data), "error");
    return;
  }
  draw(answer.data, params);
  summary.focus();
  initGithub(params.q);
  if (answer.data.results.length > 0) {
    initAnalysis(params.q, params.page);
  }
}

load();
