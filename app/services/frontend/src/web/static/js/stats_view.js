// The logic of the statistics page that needs no browser: it is tested with Node.

const STATES = { synced: "Sincronizado", syncing: "A sincronizar", down: "Em baixo" };

/** The text of a Barrel's state (always text: the colour is never the only sign). */
export function stateText(state) {
  if (Object.hasOwn(STATES, state)) {
    return STATES[state];
  }
  return "Desconhecido";
}

/** Read a WebSocket message. Return the object if it has the shape the page draws, or null (the page ignores it). */
export function parseMessage(text) {
  let data = null;
  try {
    data = JSON.parse(text);
  } catch (error) {
    return null;
  }
  if (data === null || typeof data !== "object" || typeof data.status !== "string") {
    return null;
  }
  if (data.status !== "ok") {
    return { status: data.status, top_searches: [], indexed_pages: 0, barrels: [] };
  }
  if (!Array.isArray(data.top_searches) || !data.top_searches.every((item) => typeof item === "string")) {
    return null;
  }
  if (typeof data.indexed_pages !== "number" || !Array.isArray(data.barrels)) {
    return null;
  }
  for (const barrel of data.barrels) {
    if (
      barrel === null ||
      typeof barrel.address !== "string" ||
      typeof barrel.size !== "number" ||
      typeof barrel.state !== "string" ||
      typeof barrel.avg_text !== "string"
    ) {
      return null;
    }
  }
  return data;
}

/** The address of the statistics WebSocket for the page's own address (wss when the page is https). */
export function socketUrl(location) {
  const scheme = location.protocol === "https:" ? "wss://" : "ws://";
  return scheme + location.host + "/ws/stats";
}

/** Milliseconds to wait before reconnecting after the nth failed try (from 0): 1 s, 2 s, 4 s... at most 30 s. */
export function reconnectDelay(attempt) {
  return Math.min(30000, 1000 * 2 ** attempt);
}

/** What changed in the Barrels' states between two messages, as sentences for a screen reader. */
export function stateChanges(before, after) {
  const known = new Map();
  for (const barrel of before) {
    known.set(barrel.address, barrel.state);
  }
  const sentences = [];
  for (const barrel of after) {
    if (known.has(barrel.address) && known.get(barrel.address) !== barrel.state) {
      sentences.push("Barrel " + barrel.address + ": " + stateText(barrel.state).toLowerCase() + ".");
    } else if (!known.has(barrel.address) && before.length > 0) {
      sentences.push("Barrel " + barrel.address + " ligou-se.");
    }
  }
  return sentences;
}
