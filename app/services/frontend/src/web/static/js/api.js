// Calls to the JSON API of the Web server. It follows the standards: a success answers the resource itself (the status
// is 2xx), a failure answers a problem (RFC 9457, application/problem+json) and the other pages of a list are in the
// Link header (RFC 8288).

/** Read a Link header: {prev: "/path?..", next: "/path?.."}, with only the relations that are there. */
export function parseLinks(header) {
  const links = {};
  if (typeof header !== "string") {
    return links;
  }
  for (const part of header.split(/,\s*(?=<)/)) {
    const match = /^<([^>]*)>\s*;\s*rel="?([a-z]+)"?/i.exec(part.trim());
    if (match !== null) {
      links[match[2].toLowerCase()] = match[1];
    }
  }
  return links;
}

/**
 * Turn the body of an answer into {error, type, data}. After a failure (status 400 and up) error is the problem's
 * detail, the sentence to show, and type is its kind (a path such as /problems/query-too-long); data is null. After a
 * success error and type are null and data is the body. A failure whose body is not a problem (a proxy's HTML page,
 * say) has error and type null, so the callers fall back to a message made from the HTTP status.
 */
export function readBody(status, body) {
  if (status < 400) {
    return { error: null, type: null, data: body };
  }
  if (body === null || typeof body !== "object" || typeof body.detail !== "string") {
    return { error: null, type: null, data: null };
  }
  const type = typeof body.type === "string" ? body.type : null;
  return { error: body.detail, type: type, data: null };
}

/**
 * Send a request and read the answer. Never throws: status 0 means the server could not be reached or took more than
 * timeoutMs. The result is {status, error, type, data, links}: see readBody and parseLinks.
 */
export async function sendJson(method, path, body, timeoutMs = 30000) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  const options = { method: method, headers: { Accept: "application/json" }, signal: controller.signal };
  if (body !== undefined) {
    options.headers["Content-Type"] = "application/json";
    options.body = JSON.stringify(body);
  }
  try {
    const response = await fetch(path, options);
    let parsed = null;
    try {
      parsed = await response.json();
    } catch (error) {
      parsed = null;
    }
    const links = parseLinks(response.headers.get("Link"));
    return { status: response.status, ...readBody(response.status, parsed), links: links };
  } catch (error) {
    return { status: 0, error: null, type: null, data: null, links: {} };
  } finally {
    clearTimeout(timer);
  }
}
