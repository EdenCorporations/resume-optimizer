import { $, announce, busy, el, showError } from "./dom.js";
import { get, parseFile, sessionKey, stage as callStage } from "./api.js";
import { applyAccepted } from "./diff.js";
import * as store from "./store.js";
import { renderEdits } from "./edits.js";
import { renderGaps, renderInterview, renderKeywords, renderLetter, renderScores } from "./panels.js";

const tones = JSON.parse($("tones").textContent);
const STAGES = [
  { id: "ats", label: "Tracking checks", model: false },
  { id: "research", label: "Company research", model: false },
  { id: "score", label: "Scores", model: true },
  { id: "gaps", label: "Strengths and gaps", model: true },
  { id: "suggestions", label: "Edits", model: true },
];
const TABS = [["edits", "Edits"], ["scores", "Scores"], ["keywords", "Keywords"], ["gaps", "Gaps"], ["letter", "Cover letter"], ["interview", "Interview"]];
const AUTO_RETRIES = 2;
const LONGEST_WAIT = 60;

let picked = null;   // { file, parsed } on the start screen
let check = null;    // the check being reviewed
let activeTab = "edits";
let saveTimer = 0;
let ticker = 0;

// -- start screen: file ----------------------------------------------------

const fileInput = $("file");
let readTicket = 0;

function showFile() {
  const ready = Boolean(picked);
  $("drop").hidden = ready;
  $("file-ready").hidden = !ready;
  $("peek").hidden = $("peek-label").hidden = !picked?.parsed;
  $("file-notes").hidden = !picked?.parsed?.notes.length;
  if (!ready) return;
  $("file-name").textContent = picked.file.name + (picked.parsed ? "" : " (reading)");
  if (picked.parsed) {
    $("peek").textContent = picked.parsed.text;
    $("file-notes").replaceChildren(...picked.parsed.notes.map((note) => el("p", { class: "notice", text: note })));
  }
}

async function choose(file) {
  const ticket = ++readTicket;
  showError($("file-error"), "");
  const limit = Number($("start-form").dataset.maxMb);
  const complain = (message) => { picked = null; showFile(); showError($("file-error"), message); announce(message); };
  if (!/\.(docx|pdf)$/i.test(file.name)) return complain("Choose a .docx or .pdf file.");
  if (file.size > limit * 1024 * 1024) return complain(`This file is larger than ${limit} MB.`);
  picked = { file, parsed: null };
  showFile();
  try {
    const parsed = await parseFile(file);
    if (ticket !== readTicket) return;
    picked.parsed = parsed;
    showFile();
    announce(`${file.name} is ready.`);
  } catch (error) {
    if (ticket === readTicket) complain(error.message);
  }
}

$("choose").addEventListener("click", () => fileInput.click());
fileInput.addEventListener("change", () => { if (fileInput.files[0]) choose(fileInput.files[0]); fileInput.value = ""; });
$("file-remove").addEventListener("click", () => { readTicket++; picked = null; showFile(); $("choose").focus(); });
for (const name of ["dragover", "dragleave", "drop"]) {
  $("drop").addEventListener(name, (event) => {
    event.preventDefault();
    $("drop").classList.toggle("over", name === "dragover");
    if (name === "drop" && event.dataTransfer.files[0]) choose(event.dataTransfer.files[0]);
  });
}

$("sample").addEventListener("click", (event) => busy(event.currentTarget, "Filling in", async () => {
  try {
    const sample = await (await fetch("/static/samples/sample.json")).json();
    const blob = await (await fetch(sample.file)).blob();
    $("job-title").value = sample.job_title;
    $("company").value = sample.company;
    $("job-description").value = sample.job_description;
    ["job-title", "job-description"].forEach((id) => fieldError(id, ""));
    await choose(new File([blob], sample.file_name, { type: blob.type }));
  } catch {
    showError($("file-error"), "The sample could not be loaded. Try again.");
  }
}));

// -- start screen: submit --------------------------------------------------

function fieldError(id, message) {
  $(id).setAttribute("aria-invalid", message ? "true" : "false");
  showError($(`${id}-error`), message);
}

$("start-form").addEventListener("submit", (event) => {
  event.preventDefault();
  const title = $("job-title").value.trim();
  const description = $("job-description").value.trim();
  fieldError("job-title", title ? "" : "Enter the job title.");
  fieldError("job-description", description ? "" : "Paste the job description.");
  showError($("file-error"), picked?.parsed ? "" : picked ? "Your file is still being read. Try again in a moment." : "Choose your resume first.");
  const first = !picked?.parsed ? (picked ? $("file-remove") : $("choose")) : !title ? $("job-title") : !description ? $("job-description") : null;
  if (first) { first.focus(); return; }
  begin({
    id: crypto.randomUUID ? crypto.randomUUID() : String(Date.now()),
    file: picked.file, parsed: picked.parsed,
    inputs: { job_title: title, company: $("company").value.trim(), job_description: description },
    results: {}, stages: {}, edits: [], dropped: 0, letter: null, questions: null,
  });
});

// -- running stages --------------------------------------------------------

const requestBody = (target, text = target.parsed.text) => ({
  ...target.inputs, resume_text: text, layout: target.parsed.layout, pages: target.parsed.pages,
});

function begin(next) {
  open(next);
  activeTab = "edits";
  drawAll();
  Promise.all(STAGES.map((item) => runStage(next, item))).then(() => {
    const bad = STAGES.filter((item) => next.stages[item.id].state === "failed").length;
    if (check === next) announce(bad ? `Finished. ${bad} of ${STAGES.length} stages failed and can be retried.` : "All stages finished.");
  });
}

async function runStage(target, item) {
  const mine = target.stages[item.id] = { state: "running", since: performance.now() };
  drawStages();
  for (let attempt = 0; ; attempt++) {
    try {
      const result = await callStage(item.id, requestBody(target), item.model);
      if (target.stages[item.id] !== mine) return;
      Object.assign(mine, { state: "done", took: performance.now() - mine.since });
      target.results[item.id] = result;
      if (item.id === "suggestions") {
        target.edits = result.suggestions.map((row) => ({ ...row, state: "pending" }));
        target.dropped = result.dropped;
      }
      break;
    } catch (error) {
      if (target.stages[item.id] !== mine) return;
      const wait = error.retryAfter;
      if (error.code === "busy" && attempt < AUTO_RETRIES && wait <= LONGEST_WAIT) {
        mine.until = performance.now() + wait * 1000;
        drawStages();
        await new Promise((resolve) => { setTimeout(resolve, wait * 1000); });
        mine.until = 0;
        continue;
      }
      Object.assign(mine, { state: "failed", error: error.message });
      break;
    }
  }
  if (check === target) {
    drawStages();
    const uses = { ats: ["scores", "keywords"], research: ["letter"], score: ["scores"], gaps: ["gaps"], suggestions: ["edits"] };
    uses[item.id].forEach(drawPanel);
  }
  persist(target);
}

const retry = (id) => runStage(check, STAGES.find((item) => item.id === id));

async function rescore() {
  const target = check;
  const text = applyAccepted(target.parsed.text, target.edits);
  const before = { ats: target.results.ats, score: target.results.score };
  const [ats, score] = await Promise.allSettled([
    callStage("ats", requestBody(target, text), false), callStage("score", requestBody(target, text), true),
  ]);
  target.previous = before;
  target.rescored = true;
  const settle = (id, outcome) => {
    if (outcome.status === "fulfilled") {
      target.results[id] = outcome.value;
      target.stages[id] = { state: "done", took: target.stages[id]?.took };
    } else {
      // A stale number would look like a new score, so show that scoring failed.
      delete target.results[id];
      target.stages[id] = { state: "failed", error: outcome.reason.message };
    }
  };
  settle("ats", ats);
  settle("score", score);
  persist(target);
  if (check !== target) return;
  drawStages();
  drawPanel("scores");
  drawPanel("keywords");
  selectTab("scores", true);
  announce("Scores updated with your accepted edits.");
}

// -- review screen ---------------------------------------------------------

function open(next) {
  check = next;
  $("start").hidden = true;
  $("review").hidden = false;
  const { job_title: title, company } = next.inputs;
  $("review-title").textContent = title + (company ? `, ${company}` : "");
  $("review-sub").textContent = next.file.name;
  scrollTo(0, 0);
  $("review-title").focus({ preventScroll: true });
}

function drawStages() {
  if (!check) return;
  clearInterval(ticker);
  const seconds = (ms) => `${(ms / 1000).toFixed(1)} s`;
  const clocks = [];
  $("stages").replaceChildren(...STAGES.map((item) => {
    const now = check.stages[item.id] || {};
    const note = el("span");
    if (now.state === "running") {
      clocks.push(() => {
        note.textContent = now.until ? `Keys are busy, retrying in ${Math.max(0, Math.ceil((now.until - performance.now()) / 1000))} s`
          : `Working, ${Math.floor((performance.now() - now.since) / 1000)} s`;
      });
    } else if (now.state === "done") {
      const empty = item.id === "research" && !check.results.research?.findings.length;
      note.textContent = empty ? "Nothing found" : now.took ? `Done in ${seconds(now.took)}` : "Done";
    } else if (now.state === "failed") note.textContent = now.error;
    return el("li", { class: "stage", "data-state": now.shown === now.state ? now.state : "running", id: `stage-${item.id}` }, el("b", { text: item.label }), note,
      now.state === "failed" ? el("div", {}, el("button", { type: "button", class: "btn slim", text: "Retry", "aria-label": `Retry ${item.label}`, onclick: () => { retry(item.id); $("review-title").focus({ preventScroll: true }); } })) : "");
  }));
  // Set the final state a frame later, so the marker is seen being drawn once.
  requestAnimationFrame(() => requestAnimationFrame(() => {
    for (const item of STAGES) {
      const now = check?.stages[item.id];
      if (now) { now.shown = now.state; $(`stage-${item.id}`)?.setAttribute("data-state", now.state); }
    }
  }));
  const tick = () => clocks.forEach((clock) => clock());
  tick();
  if (clocks.length) ticker = setInterval(tick, 500);
}

$("tabs").append(...TABS.map(([id, label]) => el("button", {
  type: "button", role: "tab", id: `tab-${id}`, "aria-controls": `panel-${id}`, text: label, onclick: () => selectTab(id),
})));
$("panels").append(...TABS.map(([id]) => el("div", { role: "tabpanel", id: `panel-${id}`, "aria-labelledby": `tab-${id}`, tabindex: "0", hidden: true })));
$("tabs").addEventListener("keydown", (event) => {
  const index = TABS.findIndex(([id]) => id === activeTab);
  const next = { ArrowRight: index + 1, ArrowLeft: index - 1, Home: 0, End: TABS.length - 1 }[event.key];
  if (next === undefined) return;
  event.preventDefault();
  selectTab(TABS[(next + TABS.length) % TABS.length][0], true);
});

function selectTab(id, focus) {
  activeTab = id;
  for (const [name] of TABS) {
    const on = name === id;
    const tab = $(`tab-${name}`);
    tab.setAttribute("aria-selected", String(on));
    tab.tabIndex = on ? 0 : -1;
    $(`panel-${name}`).hidden = !on;
    if (on) tab.scrollIntoView({ block: "nearest", inline: "nearest" });
    if (on && focus) tab.focus();
  }
  if (id === "scores") drawPanel("scores");
}

function drawPanel(id) {
  if (!check) return;
  const target = check;
  const changed = () => { target.rescored = false; persist(target); };
  const views = {
    edits() {
      const now = target.stages.suggestions;
      if (target.results.suggestions) return renderEdits(target, { changed, rescore });
      if (now?.state !== "failed") return el("p", { class: "waiting", text: "Suggested edits will appear here when this stage finishes. The other tabs fill in as their stages finish." });
      return el("div", { class: "notice alert" }, el("p", { text: now.error }), el("button", { type: "button", class: "btn slim", text: "Try again", onclick: () => retry("suggestions") }));
    },
    scores: () => renderScores(target, retry),
    keywords: () => renderKeywords(target, retry),
    gaps: () => renderGaps(target, retry),
    letter: () => renderLetter(target, tones, { changed: () => persist(target), write: async (tone) => {
      target.letter = await callStage("cover-letter", {
        ...requestBody(target, applyAccepted(target.parsed.text, target.edits)), tone, research: target.results.research?.findings || [],
      }, true);
      persist(target);
      if (check === target) { drawPanel("letter"); announce("Cover letter written."); $("panel-letter").focus({ preventScroll: true }); }
    } }),
    interview: () => renderInterview(target, { write: async () => {
      target.questions = (await callStage("interview", requestBody(target, applyAccepted(target.parsed.text, target.edits)), true)).questions;
      persist(target);
      if (check === target) { drawPanel("interview"); announce("Interview questions written."); $("panel-interview").focus({ preventScroll: true }); }
    } }),
  };
  $(`panel-${id}`).replaceChildren(views[id]());
}

function drawAll() {
  drawStages();
  TABS.forEach(([id]) => drawPanel(id));
  selectTab(activeTab);
}

$("restart").addEventListener("click", () => {
  check = null;
  clearInterval(ticker);
  $("review").hidden = true;
  $("start").hidden = false;
  drawHistory();
  scrollTo(0, 0);
  $("main").focus({ preventScroll: true });
});

// -- history ---------------------------------------------------------------

function persist(target) {
  clearTimeout(saveTimer);
  saveTimer = setTimeout(() => {
    const stages = Object.fromEntries(Object.entries(target.stages).map(([id, item]) => [id,
      item.state === "running" ? { state: "failed", error: "This stage was interrupted." } : { state: item.state, took: item.took, error: item.error }]));
    store.put({ ...target, stages, savedAt: Date.now() });
  }, 300);
}

async function drawHistory() {
  const rows = await store.list();
  $("history").hidden = $("history-clear").hidden = !rows.length;
  $("history-empty").hidden = Boolean(rows.length);
  $("history").replaceChildren(...rows.map((row) => {
    const name = row.inputs.job_title + (row.inputs.company ? `, ${row.inputs.company}` : "");
    const when = new Date(row.savedAt).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
    return el("li", {},
      el("button", { type: "button", onclick: () => { open(row); activeTab = "edits"; drawAll(); } },
        el("span", { text: name }), el("span", { class: "small soft", text: `${row.file.name}, ${when}` })),
      el("button", { type: "button", class: "btn slim", text: "Delete", "aria-label": `Delete ${name}`, onclick: async () => {
        await store.remove(row.id);
        await drawHistory();
        announce("Deleted.");
        ($("history").querySelector("button") || $("main")).focus();
      } }));
  }));
}

$("history-clear").addEventListener("click", async () => {
  if (!confirm("Delete every past check from this browser?")) return;
  await store.clear();
  await drawHistory();
  announce("All past checks deleted.");
  $("main").focus({ preventScroll: true });
});

// -- own key and pool state ------------------------------------------------

function drawKey(message) {
  const key = sessionKey.get();
  $("session-key-clear").hidden = !key;
  $("session-key-state").textContent = message || (key ? `Using your key ending in ${key.slice(-4)}.` : "");
  if (key) $("own-key").open = true;
}
$("session-key-save").addEventListener("click", () => {
  const value = $("session-key").value.trim();
  if (!/^gsk_[A-Za-z0-9]{40,80}$/.test(value)) { drawKey("That does not look like a Groq key. They start with gsk_."); announce($("session-key-state").textContent); return; }
  try { sessionKey.set(value); } catch { drawKey("This browser is blocking session storage, so the key cannot be kept."); return; }
  $("session-key").value = "";
  drawKey();
  drawPool();
  announce($("session-key-state").textContent);
});
$("session-key-clear").addEventListener("click", () => { sessionKey.clear(); drawKey("Key forgotten."); drawPool(); $("session-key").focus(); });

async function drawPool() {
  const line = $("pool-line");
  if (sessionKey.get()) { line.textContent = "Using your own Groq key."; return; }
  try {
    const { status } = await get("/api/pool/health");
    line.textContent = {
      ready: "", busy: "Every shared key is resting right now. You can start, but expect a wait.",
      empty: "There are no shared keys at the moment. Tracking checks still work. Add your own key below for the rest.",
    }[status];
  } catch { line.textContent = ""; }
}

drawKey();
drawPool();
drawHistory();
