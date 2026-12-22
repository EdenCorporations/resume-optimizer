import { $, announce, busy, copy, plural, showError } from "./dom.js";
import { get, KEY_FORMAT, post } from "./api.js";
import { ownKey } from "./key.js";
import { scrollTo } from "./motion.js";

$("own-key-form").replaceChildren(ownKey());
try { if (sessionStorage.getItem("current-check")) $("back-to-work").href = "/#resume"; } catch { /* storage blocked */ }

async function drawPool() {
  if (!$("pool")) return;
  try {
    const health = await get("/api/pool/health");
    $("pool").textContent = `${plural(health.keys_active, "key")} on loan, ${health.keys_ready} ready now.`;
  } catch { $("pool").textContent = ""; }
}

$("donate-form")?.addEventListener("submit", (event) => {
  event.preventDefault();
  const error = $("donate-error");
  const key = $("key").value.trim();
  const fail = (message, field) => { showError(error, message); announce(message); field.focus(); };
  showError(error, "");
  if (!KEY_FORMAT.test(key)) return fail("That does not look like a Groq key. They start with gsk_ and are at least 44 characters long.", $("key"));
  if (!$("consent").checked) return fail("Tick the box to agree before lending a key.", $("consent"));
  return busy($("donate-submit"), "Testing with Groq\u2026", async () => {
    try {
      const { last4, removal_token: token } = await post("/api/keys/donate", { key, consent: true });
      $("donate-form").reset();
      $("donate-form").hidden = true;
      $("lent-title").textContent = `The key ending in ${last4} is on loan.`;
      $("lent").hidden = false;
      $("token").textContent = token;
      $("token").translate = false;
      $("token").classList.remove("blank");
      $("copy-token").hidden = false;
      $("stub-title").textContent = "Keep this stub";
      $("stub").classList.add("torn");
      $("stub-title").focus({ preventScroll: true });
      scrollTo($("stub"), "nearest");
      drawPool();
    } catch (problem) { fail(problem.message, $("key")); }
  });
});

$("copy-token")?.addEventListener("click", (event) => copy($("token").textContent, event.currentTarget));

$("remove-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const say = (message) => { showError($("remove-result"), message); announce(message); };
  await busy(event.target.querySelector("button"), "Working\u2026", async () => {
    try {
      const { last4 } = await post("/api/keys/remove", { token: $("removal-token").value.trim() });
      $("removal-token").value = "";
      say(`The key ending in ${last4} is deleted. Revoke it in the Groq console too if you no longer need it.`);
      drawPool();
    } catch (problem) { say(problem.message); $("removal-token").focus(); }
  });
});

drawPool();
