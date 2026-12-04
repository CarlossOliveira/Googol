// The logic of the GitHub and AI parts of the search page that needs no browser: it is tested with Node.

/** The address that starts the GitHub sign-in and brings the user back to ``next`` (a path of this site). */
export function loginPath(next) {
  return "/auth/github/login?next=" + encodeURIComponent(next);
}

/** The search string without the ``github`` parameter the sign-in added, so a refresh does not repeat the flow. */
export function withoutFlowParam(search) {
  const params = new URLSearchParams(search);
  params.delete("github");
  const text = params.toString();
  if (text === "") {
    return "";
  }
  return "?" + text;
}

/** What the sign-in left in the address: "ready" (go on), a notice to show, or nothing. */
export function flowResult(search) {
  const value = new URLSearchParams(search).get("github");
  if (value === "ready") {
    return { ready: true, notice: null };
  }
  const notices = {
    denied: "O acesso ao GitHub não foi autorizado.",
    error: "Não foi possível iniciar sessão no GitHub. Tente outra vez.",
    disabled: "A integração com o GitHub está desligada.",
  };
  if (value !== null && Object.hasOwn(notices, value)) {
    return { ready: false, notice: notices[value] };
  }
  return { ready: false, notice: null };
}

/** The text and kind ("ok", "warn" or "error") for the answer of POST /api/github/index. */
export function githubMessage(status, data) {
  if (status === 200) {
    if (data.files.length === 0) {
      return { text: "O GitHub não encontrou ficheiros com estes termos.", kind: "warn" };
    }
    let text = data.queued + " ficheiros enviados para indexação";
    if (data.already_known > 0) {
      text += ", " + data.already_known + " já eram conhecidos";
    }
    if (data.failed > 0) {
      text += ", " + data.failed + " falharam";
    }
    return { text: text + ".", kind: data.failed > 0 ? "warn" : "ok" };
  }
  if (status === 0) {
    return { text: "Não foi possível falar com o servidor. Verifique a ligação.", kind: "error" };
  }
  let text = "Não foi possível indexar ficheiros do GitHub.";
  if (data && data.error && typeof data.error.message === "string") {
    text = data.error.message;
  }
  if (status === 429) {
    return { text: text, kind: "warn" };
  }
  return { text: text, kind: "error" };
}

/** What to show for the answer of GET /api/analysis: the text, nothing to analyse, the AI being off, or an error. */
export function analysisState(status, data) {
  if (status === 200 && data && data.empty === true) {
    return { kind: "empty", text: "" };
  }
  if (status === 200 && data && typeof data.text === "string" && data.text !== "") {
    return { kind: "text", text: data.text };
  }
  if (status === 503 && data && data.error && data.error.code === "ai_disabled") {
    return { kind: "disabled", text: "A análise por IA está desligada." };
  }
  if (status === 0) {
    return { kind: "error", text: "Não foi possível falar com o servidor." };
  }
  if (data && data.error && typeof data.error.message === "string") {
    return { kind: "error", text: data.error.message };
  }
  return { kind: "error", text: "A análise não está disponível." };
}
