// After a download, someone at Panimalar can add one to their department's count.
// The browser remembers only that it was answered, not what was picked.

import { $, announce, busy, showError } from "./dom.js";
import { post } from "./api.js";

const ANSWERED = "department-counted";

let answered = false; // for a browser that blocks storage

const asked = () => { try { return answered || Boolean(localStorage.getItem(ANSWERED)); } catch { return answered; } };

export function askDepartment() {
  $("department").hidden = asked();
  $("department-form").hidden = false;
  $("department-done").hidden = true;
}

function done(text) {
  $("department-form").hidden = true;
  $("department-done").textContent = text;
  $("department-done").hidden = false;
  $("department-done").focus({ preventScroll: true });
}

function complain(message) {
  $("department-pick").setAttribute("aria-invalid", message ? "true" : "false");
  showError($("department-error"), message);
}

$("department-pick").addEventListener("change", () => complain(""));
$("department-form").addEventListener("submit", (event) => {
  event.preventDefault();
  const pick = $("department-pick");
  if (!pick.value) {
    complain("Choose a department first.");
    announce("Choose a department first.");
    pick.focus();
    return;
  }
  busy(event.target.querySelector("button"), "Counting\u2026", async () => {
    try {
      if (!asked()) await post("/api/department", { id: pick.value }); // it may have been answered in another tab
      answered = true;
      try { localStorage.setItem(ANSWERED, "1"); } catch { /* storage blocked */ }
      done("Thanks. That\u2019s counted.");
    } catch {
      done("That could not be counted right now. Your download is not affected.");
    }
  });
});
