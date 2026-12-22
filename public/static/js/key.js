// API keys: naming the company a key is from, and "Use your own key", wherever that is needed.

import { $, announce, busy, button, el, showError } from "./dom.js";
import { post, sessionKey } from "./api.js";

let count = 0;

// Asks the server whose key this is. It answers from the format alone and sends the key nowhere.
// When several companies fit, `box` shows them and this resolves to null until one is chosen.
export function whose(box) {
  let chosen = "";
  let askedFor = "";
  return async function identify(key, changed = () => {}) {
    if (key !== askedFor) { chosen = ""; box.replaceChildren(); }
    askedFor = key;
    try {
      return await post("/api/keys/identify", { key, provider: chosen });
    } catch (problem) {
      if (problem.code !== "choose_provider") throw problem;
      const name = `whose-${++count}`;
      box.replaceChildren(el("fieldset", { class: "fl whose" }, el("legend", { text: "Which company gave you this key?" }),
        el("p", { class: "hint", text: "Its format fits more than one. We won\u2019t try it with each, because that would show it to companies it isn\u2019t for." }),
        problem.providers.map((row) => el("label", {}, el("input", { type: "radio", name, value: row.id, onchange: () => { chosen = row.id; changed(); } }), row.name))));
      return null;
    }
  };
}

export function ownKey({ changed = () => {} } = {}) {
  const id = `own-key-${++count}`;
  const input = el("input", { type: "password", id, autocomplete: "off", spellcheck: "false", "aria-describedby": `${id}-hint ${id}-error` });
  const error = el("p", { class: "err", id: `${id}-error`, hidden: true });
  const state = el("p", { role: "status" });
  const choice = el("div");
  const identify = whose(choice);
  const field = el("div", { class: "fl" }, el("label", { for: id, text: "Your API key" }), input,
    el("p", { class: "hint", id: `${id}-hint` }, `From ${$("main").dataset.keyNames}. It stays in this tab and is never saved on our server. `,
      el("a", { href: "/keys#companies", target: "_blank" }, "Where to get one", el("span", { class: "sr-only", text: " (opens in a new tab)" }))), choice, error);
  const use = button("Use this key", null, "btn pen");
  const forget = button("Forget my key", () => { sessionKey.clear(); draw(); announce("Key forgotten."); input.focus(); changed(""); });

  function draw() {
    const own = sessionKey.get();
    field.hidden = use.hidden = Boolean(own);
    forget.hidden = !own;
    state.textContent = own ? `Using your ${own.name} key ending in ${own.key.slice(-4)}.` : "";
  }
  const submit = () => busy(use, "Checking\u2026", async () => {
    const key = input.value.trim();
    const complain = (message) => { showError(error, message); input.setAttribute("aria-invalid", "true"); input.focus(); };
    showError(error, "");
    let provider;
    try { provider = await identify(key); } catch (problem) { complain(problem.message); return; }
    if (!provider) { showError(error, "Choose the company, then press the button again."); choice.querySelector("input").focus(); return; }
    try { sessionKey.set({ key, provider: provider.id, name: provider.name }); } catch { complain("This browser is blocking session storage, so the key cannot be kept."); return; }
    input.value = "";
    choice.replaceChildren();
    input.removeAttribute("aria-invalid");
    draw();
    announce(state.textContent);
    forget.focus();
    changed(key);
  });
  use.addEventListener("click", submit);
  // Enter must not submit the form this may sit in.
  input.addEventListener("keydown", (event) => { if (event.key === "Enter") { event.preventDefault(); submit(); } });
  draw();
  return el("div", { class: "own" }, state, field, el("div", { class: "acts" }, use, forget));
}
