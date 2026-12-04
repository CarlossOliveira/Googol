// Shared by every page: writes text into the page without ever parsing it as HTML.
// Everything that comes from the server goes in with textContent, so it is never read as markup.

/** Tell screen readers a message (the live region #status is in every page). */
export function announce(text) {
  const region = document.getElementById("status");
  if (region !== null) {
    region.textContent = text;
  }
}

/** Show a message in an element: kind is "ok", "error" or "warn" (a CSS class). */
export function showMessage(element, text, kind) {
  element.textContent = text;
  element.className = "message " + kind;
  element.hidden = text === "";
  announce(text);
}
