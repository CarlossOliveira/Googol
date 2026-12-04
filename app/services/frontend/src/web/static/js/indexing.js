// The logic of the "index a URL" page that needs no browser: it is tested with Node.

/** Check what the user typed before sending it; return a message, or null if it can be sent. The server checks again. */
export function checkUrl(text) {
  const url = text.trim();
  if (url === "") {
    return "Escreva um URL.";
  }
  if (!/^https?:\/\/\S+$/i.test(url)) {
    return "URL inválido: só são aceites endereços http e https, sem espaços.";
  }
  return null;
}

/** Turn the answer of POST /api/index into the text to show and its kind ("ok", "warn" or "error"). */
export function messageFor(status, data) {
  if (status === 202) {
    return { text: "URL enviado para indexação: " + data.url, kind: "ok" };
  }
  if (status === 0) {
    return { text: "Não foi possível falar com o servidor. Verifique a ligação.", kind: "error" };
  }
  let text = "Não foi possível indexar o URL.";
  if (data && data.error && typeof data.error.message === "string") {
    text = data.error.message;
  }
  if (status === 409) {
    return { text: text, kind: "warn" };
  }
  return { text: text, kind: "error" };
}
