// The logic of the search and inlinks pages that needs no browser: it is tested with Node.

/** Return the URL if it is a plain http(s) address that is safe to use as a link, or null (never a javascript: URL). */
export function safeHref(url) {
  if (typeof url === "string" && /^https?:\/\/\S+$/i.test(url)) {
    return url;
  }
  return null;
}

/** Read the query and the page (from 0) from the part of the address that starts with "?". A bad page is 0. */
export function readParams(search) {
  const params = new URLSearchParams(search);
  const q = (params.get("q") || "").trim();
  const text = params.get("page") || "0";
  let page = 0;
  if (/^\d+$/.test(text)) {
    page = Number(text);
  }
  return { q: q, page: page };
}

/** The address of the search page showing a query at a page. */
export function searchPath(q, page) {
  return "/search?" + new URLSearchParams({ q: q, page: String(page) }).toString();
}

/** The address of the API call that gives a page of results. */
export function apiSearchPath(q, page) {
  return "/api/search?" + new URLSearchParams({ q: q, page: String(page) }).toString();
}

/** The address of the page that lists who links to a URL. */
export function inlinksPath(url) {
  return "/inlinks?" + new URLSearchParams({ url: url }).toString();
}

/** Where "previous" and "next" go: an address, or null when there is no such page. */
export function pagerTargets(q, page, hasPrevious, hasNext) {
  let previous = null;
  let next = null;
  if (hasPrevious && page > 0) {
    previous = searchPath(q, page - 1);
  }
  if (hasNext) {
    next = searchPath(q, page + 1);
  }
  return { previous: previous, next: next };
}

/** The text to show for a failed call: the server's message, or one made from the status. */
export function errorText(status, data) {
  if (status === 0) {
    return "Não foi possível falar com o servidor. Verifique a ligação.";
  }
  if (data && data.error && typeof data.error.message === "string") {
    return data.error.message;
  }
  return "O pedido falhou (erro " + status + ").";
}
