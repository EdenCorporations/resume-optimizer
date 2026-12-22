import { $, announce, busy, copy, showError } from "./dom.js";
import { get, post } from "./api.js";

async function drawPool() {
  try {
    const health = await get("/api/pool/health");
    $("pool-active").textContent = health.keys_active;
    $("pool-ready").textContent = health.keys_ready;
    $("pool-models").textContent = health.models_available;
    $("pool").hidden = false;
  } catch { $("pool").hidden = true; }
}

$("donate-form")?.addEventListener("submit", (event) => {
  event.preventDefault();
  const error = $("donate-error");
  const key = $("key").value.trim();
  const fail = (message, field) => { showError(error, message); announce(message); field.focus(); };
  showError(error, "");
  if (!/^gsk_[A-Za-z0-9]{40,80}$/.test(key)) return fail("Enter a Groq key. They start with gsk_.", $("key"));
  if (!$("consent").checked) return fail("Tick the consent box before donating a key.", $("consent"));
  return busy($("donate-submit"), "Testing with Groq", async () => {
    try {
      const { last4, removal_token: token } = await post("/api/keys/donate", { key, consent: true });
      $("donate-form").reset();
      $("donate-form").hidden = true;
      $("donated-title").textContent = `Thank you. The key ending in ${last4} is in the pool.`;
      $("token").textContent = token;
      $("donated").hidden = false;
      $("donated").focus();
      drawPool();
    } catch (problem) { fail(problem.message, $("key")); }
  });
});

$("copy-token")?.addEventListener("click", (event) => copy($("token").textContent, event.currentTarget));

$("remove-form")?.addEventListener("submit", async (event) => {
  event.preventDefault();
  const result = $("remove-result");
  const say = (message, bad) => {
    result.className = bad ? "error-text" : "small";
    showError(result, message);
    announce(message);
  };
  await busy(event.submitter || event.target.querySelector("button"), "Removing", async () => {
    try {
      const { last4 } = await post("/api/keys/remove", { token: $("removal-token").value.trim() });
      $("removal-token").value = "";
      say(`The key ending in ${last4} has been removed. Revoke it in the Groq console too if you no longer need it.`);
      drawPool();
    } catch (problem) { say(problem.message, true); }
  });
});

drawPool();
