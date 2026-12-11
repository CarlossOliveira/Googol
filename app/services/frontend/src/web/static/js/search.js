// The search page: reads ?q= and ?page= from the address, asks the API and draws the results.
// Every text from the server goes in with textContent, so a title such as "<script>" stays text.

import { sendJson } from "./api.js";
import { initAnalysis } from "./analysis.js";
import { initGithub } from "./github.js";
import { announce, showMessage } from "./page.js";
import { apiSearchPath, errorText, inlinksPath, pagerTargets, readParams, searchPath, safeHref } from "./results.js";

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

/** The "Goooogol" of the pages: one "o" per page known so far (the Barrels do not count the total). */
function drawPageNumbers(params, hasNext) {
  const wrap = document.createElement("span");
  wrap.className = "pages";
  wrap.append("G");
  const last = hasNext ? params.page + 1 : params.page;
  for (let page = 0; page <= last; page++) {
    const label = String(page + 1);
    if (page === params.page) {
      const here = document.createElement("strong");
      here.textContent = "o";
      here.title = "Página " + label;
      here.setAttribute("aria-current", "page");
      wrap.append(here);
    } else {
      const link = document.createElement("a");
      link.href = searchPath(params.q, page);
      link.textContent = "o";
      link.title = "Página " + label;
      link.setAttribute("aria-label", "Página " + label);
      wrap.append(link);
    }
  }
  wrap.append("gol");
  return wrap;
}

function draw(data, links, params) {
  list.replaceChildren();
  pager.replaceChildren();
  if (data.results.length === 0) {
    showMessage(message, params.page === 0 ? "Sem resultados para esta pesquisa." : "Não há mais resultados.", "warn");
  } else {
    showMessage(message, "", "ok");
    for (const result of data.results) {
      list.append(drawResult(result));
    }
    const size = data.page_size || data.results.length;
    const first = params.page * size + 1;
    summary.textContent = "Web   Resultados " + first + " - " + (first + data.results.length - 1) + " para " + params.q + ".";
    summary.hidden = false;
    announce(data.results.length + " resultados na página " + (params.page + 1));
  }
  const hasPrevious = links.prev !== undefined;
  const hasNext = links.next !== undefined;
  const targets = pagerTargets(params.q, params.page, hasPrevious, hasNext);
  if (hasPrevious || hasNext) {
    pager.append(
      drawPagerLink("← Anterior", targets.previous),
      drawPageNumbers(params, hasNext),
      drawPagerLink("Seguinte →", targets.next),
    );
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
  if (answer.status !== 200 || answer.error !== null || answer.data === null) {
    showMessage(message, errorText(answer.status, answer.error), "error");
    return;
  }
  draw(answer.data, answer.links, params);
  summary.focus();
  initGithub(params.q);
  if (answer.data.results.length > 0) {
    initAnalysis(params.q);
  }
}

load();
