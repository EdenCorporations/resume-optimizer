import { $, announce, busy, copy, el, plural, showError } from "./dom.js";
import { get, post } from "./api.js";
import { ownKey, whose } from "./key.js";
import { scrollTo } from "./motion.js";

$("own-key-form").replaceChildren(ownKey());
try { if (sessionStorage.getItem("current-check")) $("back-to-work").href = "/#resume"; } catch { /* storage blocked */ }

async function drawPool() {
  if (!$("pool")) return;
  try {
    const health = await get("/api/pool/health");
    $("pool").textContent = `${plural(health.keys_active, "key")} on loan from ${plural(health.providers.length, "company", "companies")}, ${health.keys_ready} ready now.`;
  } catch { $("pool").textContent = ""; }
}

// -- lending ---------------------------------------------------------------

const STATES = {
  ready: "", waiting: "We are still looking for a model that works with it, so it may take a day before it helps.",
  no_credit: "The company says this account has no credit. We will try again later, or once you top it up.",
};
let lender = null; // the company the key in the field belongs to, once its costs are on the page

async function nameLender() {
  const key = $("key").value.trim();
  lender = null;
  $("key-about").hidden = true;
  $("key-rule").textContent = "";
  if (!key) return null;
  const found = await identify(key, () => nameLender().catch(() => {}));
  if (!found || key !== $("key").value.trim()) return null;
  $("key-about").replaceChildren(el("p", {}, el("b", { text: `This is a key from ${found.name}. ` }), found.cost), el("p", { text: found.data }));
  $("key-about").hidden = false;
  $("key-rule").textContent = `${found.name}: ${found.rule}`;
  if (found.suggested_cap && !$("daily-limit").value) $("daily-limit").value = found.suggested_cap;
  if (found.bills) $("consent").checked = false; // a tick from before the costs were shown does not count
  lender = found;
  return found;
}
const identify = $("key-choice") && whose($("key-choice"));
// Named soon after it is pasted, so that the costs are there before the consent box. A wrong key is reported on submit.
let typing = 0;
$("key")?.addEventListener("input", () => {
  lender = null;
  clearTimeout(typing);
  typing = setTimeout(() => nameLender().catch(() => {}), 250);
});

$("consent")?.addEventListener("change", () => showError($("donate-error"), ""));

$("donate-form")?.addEventListener("submit", (event) => {
  event.preventDefault();
  const error = $("donate-error");
  const key = $("key").value.trim();
  const fail = (message, field) => { showError(error, message); announce(message); field.focus(); };
  showError(error, "");
  return busy($("donate-submit"), "Testing the key\u2026", async () => {
    clearTimeout(typing);
    const seen = lender;
    try {
      if (!seen && !await nameLender()) { fail("Choose the company this key is from, then press the button again.", $("key-choice").querySelector("input") || $("key")); return; }
    } catch (problem) { fail(problem.message, $("key")); return; }
    // Costs are read before consent counts, so a key that bills takes a second press if they only just appeared.
    if (!seen && lender.bills) { fail(`${lender.name} can charge you for this. Read the costs, check the daily limit, then press the button again.`, $("daily-limit")); return; }
    if (!$("daily-limit").checkValidity()) { fail(`The daily limit must be a whole number from 1 to ${$("daily-limit").max}.`, $("daily-limit")); return; }
    if (!$("consent").checked) { fail("Tick the box to agree before lending a key.", $("consent")); return; }
    try {
      const { last4, removal_token: token, provider, state, renewed } = await post("/api/keys/donate", {
        key, provider: lender.id, consent: true, billing_ok: lender.bills, daily_limit: $("daily-limit").value ? Number($("daily-limit").value) : null,
      });
      $("donate-form").reset();
      $("donate-form").hidden = true;
      $("lent-title").textContent = renewed
        ? `The ${provider} key ending in ${last4} was already on loan. Here is a new stub. Any older one has stopped working.`
        : `The ${provider} key ending in ${last4} is on loan.`;
      $("lent-state").textContent = STATES[state] || "";
      $("lent").hidden = false;
      $("token").textContent = token;
      $("token").translate = false;
      $("token").classList.remove("blank");
      $("copy-token").hidden = false;
      $("save-token").hidden = false;
      stub = `Resume Optimizer loan stub\n${provider} key ending in ${last4}\n\nRemoval token: ${token}\n\nTo return the key, enter this token at ${location.origin}/keys\n`;
      unsaved = true;
      $("stub-title").textContent = "Keep this stub";
      $("stub").classList.add("torn");
      $("stub-title").focus({ preventScroll: true });
      scrollTo($("stub"), "nearest");
      drawPool();
    } catch (problem) { fail(problem.message, $("key")); }
  });
});

// The token is shown once, so the browser asks before the page closes on an unsaved one.
let unsaved = false;
let stub = "";
window.addEventListener("beforeunload", (event) => { if (unsaved) event.preventDefault(); });
$("copy-token")?.addEventListener("click", async (event) => {
  const target = event.currentTarget;
  await copy($("token").textContent, target);
  if (target.textContent === "Copied") unsaved = false;
});
$("save-token")?.addEventListener("click", () => {
  const link = el("a", { href: URL.createObjectURL(new Blob([stub], { type: "text/plain" })), download: "loan-stub.txt" });
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 1000);
  unsaved = false;
});

$("remove-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const say = (message) => { showError($("remove-result"), message); announce(message); };
  await busy(event.target.querySelector("button"), "Working\u2026", async () => {
    try {
      const { last4, provider } = await post("/api/keys/remove", { token: $("removal-token").value.trim() });
      $("removal-token").value = "";
      say(`The ${provider} key ending in ${last4} is deleted. Revoke it at ${provider} too if you no longer need it.`);
      drawPool();
    } catch (problem) { say(problem.message); $("removal-token").focus(); }
  });
});

drawPool();
