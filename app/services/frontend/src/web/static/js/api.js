// Calls to the JSON API of the Web server.

/**
 * Send a request and read the JSON answer. Never throws: status 0 means the server could not be reached or took
 * more than timeoutMs, and data is null when the answer is not JSON.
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
    let data = null;
    try {
      data = await response.json();
    } catch (error) {
      data = null;
    }
    return { status: response.status, data: data };
  } catch (error) {
    return { status: 0, data: null };
  } finally {
    clearTimeout(timer);
  }
}
