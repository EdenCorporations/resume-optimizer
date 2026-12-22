// "Use your own key", wherever it is needed: the cover, a busy moment, and the keys page.

import { announce, button, el, showError } from "./dom.js";
import { KEY_FORMAT, sessionKey } from "./api.js";

let count = 0;

export function ownKey({ changed = () => {} } = {}) {
  const id = `own-key-${++count}`;
  const input = el("input", { type: "password", id, autocomplete: "off", spellcheck: "false", "aria-describedby": `${id}-hint ${id}-error` });
  const error = el("p", { class: "err", id: `${id}-error`, hidden: true });
  const state = el("p", { role: "status" });
  const field = el("div", { class: "fl" }, el("label", { for: id, text: "Your Groq API key" }), input,
    el("p", { class: "hint", id: `${id}-hint` }, "Starts with gsk_. It stays in this tab and is never saved on our server. ",
      el("a", { href: "https://console.groq.com/keys", rel: "noopener noreferrer", target: "_blank" }, "Get a free key", el("span", { class: "sr-only", text: " (opens in a new tab)" }))), error);
  const use = button("Use this key", null, "btn pen");
  const forget = button("Forget my key", () => { sessionKey.clear(); draw(); announce("Key forgotten."); input.focus(); changed(""); });

  function draw() {
    const key = sessionKey.get();
    field.hidden = use.hidden = Boolean(key);
    forget.hidden = !key;
    state.textContent = key ? `Using your key ending in ${key.slice(-4)}.` : "";
  }
  function submit() {
    const value = input.value.trim();
    const complain = (message) => { showError(error, message); input.setAttribute("aria-invalid", "true"); input.focus(); };
    if (!KEY_FORMAT.test(value)) { complain("That does not look like a Groq key. They start with gsk_ and are at least 44 characters long."); return; }
    try { sessionKey.set(value); } catch { complain("This browser is blocking session storage, so the key cannot be kept."); return; }
    input.value = "";
    input.removeAttribute("aria-invalid");
    showError(error, "");
    draw();
    announce(state.textContent);
    forget.focus();
    changed(value);
  }
  use.addEventListener("click", submit);
  // Enter must not submit the form this may sit in.
  input.addEventListener("keydown", (event) => { if (event.key === "Enter") { event.preventDefault(); submit(); } });
  draw();
  return el("div", { class: "own" }, state, field, el("div", { class: "acts" }, use, forget));
}
