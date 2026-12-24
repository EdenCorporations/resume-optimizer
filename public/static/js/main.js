// The cover, the pages of the book, and the stages that fill them.

import { $, announce, busy, button, el, jobName, plural, save, showError, when } from "./dom.js";
import { compareJobs, exportDocument, generate, get, parseFile, post, readAsParser, sessionKey, stage as callStage } from "./api.js";
import { bare, blankLines, exportEdits, finalText, isInk, lines, nextId, outcome, revive, settings, summary, tally } from "./model.js";
import { STAGES, resumePage } from "./book.js";
import { parserPage } from "./parser.js";
import { interviewPage, letterPage } from "./letter.js";
import { versionList, versionsPage } from "./versions.js";
import { comparePage } from "./compare.js";
import { checks, versions } from "./store.js";
import { ownKey } from "./key.js";
import { openCover } from "./motion.js";
import { askDepartment } from "./department.js";

const PAGES = { resume: ["Resume", resumePage], parser: ["Parser", parserPage], letter: ["Letter", letterPage], interview: ["Interview", interviewPage], versions: ["Versions", versionsPage] };
const AUTO_RETRIES = 2;
const LONGEST_WAIT = 60;
const LIMITS = ["busy", "rate_limited"]; // both clear by themselves, after a time the server names
const CURRENT = "current-check";

let picked = null;   // { file, parsed, notes, original } on the cover
let check = null;    // the open book
let view = null;     // the page being shown
let comparison = null;
let tab = "";

const remember = (id) => { try { if (id) sessionStorage.setItem(CURRENT, id); else sessionStorage.removeItem(CURRENT); } catch { /* storage blocked */ } };
const recall = () => { try { return sessionStorage.getItem(CURRENT); } catch { return null; } };

// -- the label: file -------------------------------------------------------

const fileInput = $("file");
const emptyLine = $("file-name").textContent;
let readTicket = 0;

function showFile() {
  $("choose").textContent = picked ? "Choose another" : "Choose a file";
  $("file-name").textContent = !picked ? emptyLine : picked.parsed ? picked.file.name : `${picked.file.name} (reading\u2026)`;
  const notes = [...(picked?.parsed?.notes || []), ...(picked?.notes || [])].map((text) => el("p", { class: "hint", text }));
  if (picked?.original) notes.push(button("Use the original file instead", () => choose(picked.original), "link"));
  if (picked?.parsed?.looks_early && !$("student").checked) {
    notes.push(el("p", { class: "hint", text: "This looks like the start of a career. If it is, tick the box below and it will be marked that way." }));
  }
  $("file-notes").replaceChildren(...notes);
  $("file-notes").hidden = !notes.length;
}

async function choose(file, extra = {}) {
  const ticket = ++readTicket;
  showError($("file-error"), "");
  const limit = Number($("start-form").dataset.maxMb);
  const complain = (message) => { picked = null; showFile(); showError($("file-error"), message); announce(message); };
  if (!/\.(docx|pdf)$/i.test(file.name)) return complain("Choose a .docx or .pdf file.");
  if (file.size > limit * 1024 * 1024) return complain(`This file is larger than ${limit} MB.`);
  picked = { file, parsed: null, ...extra };
  showFile();
  const since = performance.now();
  try {
    const parsed = await parseFile(file);
    if (ticket !== readTicket) return undefined;
    picked.parsed = { ...parsed, took: performance.now() - since };
    showFile();
    announce(`${file.name} is ready.`);
  } catch (error) {
    if (ticket === readTicket) complain(error.message);
  }
  return undefined;
}

$("choose").addEventListener("click", () => fileInput.click());
fileInput.addEventListener("change", () => { if (fileInput.files[0]) choose(fileInput.files[0]); fileInput.value = ""; });
$("student").addEventListener("change", showFile);
for (const name of ["dragover", "dragleave", "drop"]) {
  $("drop").addEventListener(name, (event) => {
    event.preventDefault();
    $("drop").classList.toggle("over", name === "dragover");
    if (name === "drop" && event.dataTransfer.files[0]) choose(event.dataTransfer.files[0]);
  });
}

$("sample").addEventListener("click", (event) => busy(event.currentTarget, "Filling in\u2026", async () => {
  try {
    const sample = await (await fetch("/static/samples/sample.json")).json();
    const blob = await (await fetch(sample.file)).blob();
    $("job-title").value = sample.job_title;
    $("company").value = sample.company;
    $("job-description").value = sample.job_description;
    ["job-title", "job-description"].forEach((id) => fieldError(id, ""));
    await choose(new File([blob], sample.file_name, { type: blob.type }), { notes: ["A made-up person. Elena Marsh does not exist."] });
  } catch {
    showError($("file-error"), "The sample could not be loaded. Try again.");
  }
}));

// -- the label: more jobs, and opening the book ----------------------------

function fieldError(id, message) {
  $(id).setAttribute("aria-invalid", message ? "true" : "false");
  showError($(`${id}-error`), message);
}

const extraJobs = () => [...$("more-jobs").children].map((box) => box.dataset.n);
const jobCount = () => 1 + extraJobs().length;

function drawJobCount() {
  $("submit").textContent = jobCount() > 1 ? `Compare ${jobCount()} jobs` : "Open the book";
  $("add-job").hidden = jobCount() >= settings.max_jobs;
}

$("add-job").addEventListener("click", () => {
  const n = String(Math.max(1, ...extraJobs().map(Number)) + 1);
  const field = (name, label, tag, limit) => el("div", { class: "fl" }, el("label", { for: `${name}-${n}`, text: label }),
    el(tag, { id: `${name}-${n}`, type: tag === "input" ? "text" : null, maxlength: String(limit), autocomplete: "off", "aria-describedby": `${name}-${n}-error` }), el("p", { class: "err", id: `${name}-${n}-error`, hidden: true }));
  const box = el("fieldset", { class: "another", "data-n": n, "aria-label": "Another job" }, el("div", { class: "head" }, el("h3", { text: "Another job" }),
    button("Take it off", () => { box.remove(); drawJobCount(); $("add-job").focus(); }, "link")),
  field("job-title", "Job title", "input", 150), field("job-description", "Job description", "textarea", $("job-description").maxLength), field("company", "Company (optional)", "input", 120));
  $("more-jobs").append(box);
  drawJobCount();
  $(`job-title-${n}`).focus();
});

const jobFrom = (suffix) => ({
  job_title: $(`job-title${suffix}`).value.trim(), company: $(`company${suffix}`).value.trim(), job_description: $(`job-description${suffix}`).value.trim(),
});

$("start-form").addEventListener("submit", (event) => {
  event.preventDefault();
  const suffixes = ["", ...extraJobs().map((n) => `-${n}`)];
  let first = null;
  for (const suffix of suffixes) {
    for (const [name, message] of [["job-title", "Add the job title, as the posting writes it."], ["job-description", "Paste the job description. The whole posting works best."]]) {
      const missing = !$(name + suffix).value.trim();
      fieldError(name + suffix, missing ? message : "");
      if (missing) first ||= $(name + suffix);
    }
  }
  if (!picked?.parsed) {
    showError($("file-error"), picked ? "Your file is still being read. Try again in a moment." : "Add your resume as a DOCX or PDF.");
    first ||= $("choose");
  }
  if (first) { first.focus(); return; }
  const jobs = suffixes.map(jobFrom);
  if (jobs.length === 1) { begin(jobs[0]); return; }
  busy($("submit"), "Counting\u2026", async () => {
    try {
      comparison = { jobs, result: await compareJobs({ resume_text: picked.parsed.text, jobs }) };
      location.hash = "compare";
    } catch (error) { showError($("file-error"), error.message); }
  }).then(drawJobCount);
});

// -- running stages --------------------------------------------------------

const request = (target, text = target.parsed.text) => ({ ...target.inputs, resume_text: text, layout: target.parsed.layout, pages: target.parsed.pages });

function begin(job) {
  const { file, parsed } = picked;
  const next = revive({
    id: crypto.randomUUID?.() || String(Date.now()), file, parsed, inputs: { ...job, student: $("student").checked }, results: {}, stages: {}, edits: [],
  });
  openCover(job.job_title);
  open(next);
  Promise.all(STAGES.map((item) => runStage(next, item))).then(() => {
    const bad = STAGES.filter((item) => next.stages[item.id].state === "failed").length;
    const { pencil } = tally(next);
    const result = pencil ? `${plural(pencil, "suggestion")} in pencil.` : outcome(next).text;
    if (check === next) announce(bad ? `Finished, but ${plural(bad, "step")} did not work. You can try again. ${result}` : `Done. ${result}`);
  });
}

function open(target) {
  check = target;
  view = null;
  remember(target.id);
  if (location.hash === "#resume") route(); else location.hash = "resume";
}

async function runStage(target, item) {
  const mine = target.stages[item.id] = { state: "running", since: performance.now() };
  const changed = () => { if (check === target) view?.onStage(item.id); };
  changed();
  for (let attempt = 0; ; attempt++) {
    try {
      const result = item.id === "reading" ? await readAsParser(target.file) : await callStage(item.id, request(target), item.model);
      if (target.stages[item.id] !== mine) return;
      Object.assign(mine, { state: "done", took: performance.now() - mine.since, until: 0 });
      target.results[item.id] = result;
      if (item.id === "suggestions") pencilled(target, result);
      break;
    } catch (error) {
      if (target.stages[item.id] !== mine) return;
      const wait = error.retryAfter;
      if (LIMITS.includes(error.code) && attempt < AUTO_RETRIES && wait <= LONGEST_WAIT) {
        mine.until = performance.now() + wait * 1000;
        mine.why = error.code;
        changed();
        // A key of the visitor's own ends the wait early.
        await new Promise((resolve) => { mine.wake = resolve; setTimeout(resolve, wait * 1000); });
        if (target.stages[item.id] !== mine) return;
        mine.until = 0;
        changed();
        continue;
      }
      const later = LIMITS.includes(error.code) && wait > LONGEST_WAIT ? ` Try again in about ${wait > 5400 ? plural(Math.ceil(wait / 3600), "hour") : plural(Math.ceil(wait / 60), "minute")}.` : "";
      Object.assign(mine, { state: "failed", error: error.message + later, code: error.code, until: 0 });
      break;
    }
  }
  changed();
  persist(target);
}

// New suggestions never replace a line someone has already written or strengthened.
function pencilled(target, result) {
  target.edits = target.edits.filter((edit) => edit.kind !== "suggested" || isInk(edit));
  const taken = new Set(lines(target).filter((row) => row.edit).map((row) => row.index));
  for (const row of result.suggestions) {
    const edit = { ...row, id: nextId(target, "s"), kind: "suggested", state: "pending" };
    const place = lines({ ...target, edits: [edit] }).find((item) => item.edit);
    if (place && !taken.has(place.index)) target.edits.push(edit);
  }
  target.rejected = result.rejected;
}

const retry = (id) => runStage(check, STAGES.find((item) => item.id === id));

function keyChanged(key) {
  if (!key || !check) return;
  for (const item of STAGES.filter((entry) => entry.model)) {
    const state = check.stages[item.id];
    if (state?.until && state.why === "busy") state.wake?.();
    else if (state?.state === "failed") retry(item.id);
  }
}

async function rescore() {
  const target = check;
  const text = finalText(target);
  // Lines added in ink shift the numbering, so marks are mapped back to the page.
  const map = lines(target).flatMap((row) => [row.index, ...row.added.filter(isInk).map(() => row.index)]);
  const before = { ats: target.results.ats, score: target.results.score };
  const [ats, score] = await Promise.allSettled([callStage("ats", request(target, text), false), callStage("score", request(target, text), true)]);
  if (ats.status === "rejected" || score.status === "rejected") {
    // Old marks beside new ink would look like new marks, so say that this failed.
    report(`Couldn\u2019t mark it again. ${(ats.reason || score.reason).message} The marks shown are from before.`);
    return;
  }
  ats.value.checks.forEach((item) => { item.line = map[item.line] ?? 0; });
  target.previous = before;
  Object.assign(target.results, { ats: ats.value, score: score.value });
  target.rescored = true;
  persist(target);
  if (check !== target) return;
  view?.onStage("ats");
  view?.onStage("score");
  announce(`Marked again. The file check is ${ats.value.score} out of 100.`);
}

// -- the book --------------------------------------------------------------

function report(message, ...more) {
  const box = $("report");
  $("department").hidden = true; // that question belongs to the download it came with
  box.hidden = !message;
  box.replaceChildren(...(message ? [el("p", { text: message }), ...more.map((item) => (typeof item === "string" ? el("p", { class: "pen-t", text: item }) : item)), button("Close", () => { report(""); focusBar(); }, "link")] : []));
}

const downloaded = (message) => { report(message); askDepartment(); };

const focusBar = () => ($("case").querySelector("button:last-of-type") || $("book-title")).focus({ preventScroll: true });
const plainCopies = () => el("div", { class: "acts" }, button("Plain DOCX", (event) => download("docx", event.currentTarget)), button("Plain PDF", (event) => download("pdf", event.currentTarget)));

function blanksLeft(found) {
  report(`Fill in or take out ${plural(found.length, "blank line")} before you download. An employer should never see a gap like this.`,
    el("ul", {}, found.map((item) => el("li", {}, item.text ? `\u201c${bare(item.text)}\u201d ` : "", item.row ? button("Go to the line", () => { report(""); if (tab !== "resume") location.hash = "resume"; setTimeout(() => view.goTo?.(item.row.index)); }, "link") : ""))));
}

async function download(kind, target) {
  const mine = check;
  const gaps = blankLines(mine);
  if (gaps.length) { blanksLeft(gaps); return; }
  const chosen = exportEdits(mine);
  if (kind === "file" && !chosen.length) { report("Nothing is in ink yet, so your file would come back unchanged. Ink a line first."); return; }
  await busy(target, "Preparing\u2026", async () => {
    try {
      if (kind !== "file") {
        const { blob, name } = await exportDocument({ kind: "resume", format: kind, text: finalText(mine) });
        save(blob, name);
        downloaded(`Downloaded ${name}, with ${plural(chosen.length, "line")} in ink.`);
        return;
      }
      const { blob, name, report: outcome } = await generate(mine.file, chosen);
      const failed = el("ul", {}, outcome.failed.map((row) => el("li", { text: `\u201c${mine.edits.find((edit) => edit.id === row.id)?.replacement || ""}\u201d ${row.reason}` })));
      if (!outcome.applied) { report("None of your ink could be placed in this file. A plain copy includes all of it.", failed, plainCopies()); return; }
      save(blob, name);
      const { pencil } = tally(mine);
      const left = pencil ? ` ${plural(pencil, "pencilled line")} stayed out.` : "";
      if (outcome.failed.length) report(`Downloaded ${name} with ${outcome.applied} of ${chosen.length} inked lines.${left} These could not be placed without moving the rest of the page. A plain copy includes them.`, failed, plainCopies());
      else downloaded(`Downloaded ${name} with ${plural(outcome.applied, "line")} in ink.${left}`);
    } catch (error) {
      if (error.blanks) blanksLeft(error.blanks.map((blank) => ({ text: blank.line })));
      else report(error.message);
    }
  });
}

function snapshot(target = check) {
  const { stages, ...rest } = target;
  const settled = Object.fromEntries(Object.entries(stages).map(([id, item]) => [id, item.state === "running"
    ? { state: "failed", error: "This step was interrupted.", code: "interrupted" } : { state: item.state, took: item.took, error: item.error, code: item.code }]));
  return structuredClone({ ...rest, stages: settled });
}
const persist = (target) => checks.put({ ...snapshot(target), savedAt: Date.now() });

// Start a new label from this resume. The inked version becomes the starting file.
async function another(row, target) {
  await busy(target, "Preparing\u2026", async () => {
    const chosen = exportEdits(row);
    let file = row.file;
    let extra = {};
    if (chosen.length) {
      try {
        const made = row.parsed.editable ? await generate(row.file, chosen) : await exportDocument({ kind: "resume", format: "docx", text: finalText(row) });
        if (made.report?.failed.length === chosen.length) throw new Error("None of the ink could be placed in it.");
        file = new File([made.blob], made.name, { type: made.blob.type });
        const lost = made.report?.failed.length || 0;
        extra = { original: row.file, notes: [`This is your resume with ${plural(chosen.length - lost, "inked line")} from \u201c${row.name || jobName(row.inputs)}\u201d.${lost ? ` ${plural(lost, "line")} could not be placed in it.` : ""}`] };
      } catch (error) {
        extra = { notes: [`Your inked copy could not be made, so this is the original file. ${error.message}`] };
      }
    }
    $("student").checked = Boolean(row.inputs.student);
    for (const id of ["job-title", "job-description", "company"]) $(id).value = "";
    $("more-jobs").replaceChildren();
    drawJobCount();
    location.hash = "";
    await choose(file, extra);
    $("job-title").focus();
  });
}

const ctx = {
  saved: () => persist(check), retry, keyChanged, rescore, download, report, focusBar, another, snapshot,
  focusTitle: () => $("book-title").focus({ preventScroll: true }),
  showing: () => tab === "resume",
  drawCase: (parts) => { $("case").hidden = !parts.length; $("case").replaceChildren(...parts.filter(Boolean)); },
  model: (name, extra) => callStage(name, { ...request(check, finalText(check)), ...extra }, true),
  open: (row) => open(revive(structuredClone({ ...row, id: crypto.randomUUID?.() || String(Date.now()), versionId: row.id }))),
};

$("pages").append(...Object.entries(PAGES).map(([id, [label]]) => el("a", { href: `#${id}`, id: `page-${id}`, text: label })));

function showBook(id) {
  tab = id;
  $("book-title").textContent = jobName(check.inputs);
  $("book-sub").textContent = check.file.name + (check.inputs.student ? ". Marked as early career" : "");
  for (const name of Object.keys(PAGES)) $(`page-${name}`).toggleAttribute("aria-current", false);
  $(`page-${id}`).setAttribute("aria-current", "page");
  view?.stop?.();
  report("");
  view = PAGES[id][1](check, ctx);
  $("page").replaceChildren(view.node);
  view.bar();
}
setInterval(() => view?.tick?.(), 500);

// -- moving between cover, comparison and book -----------------------------

async function route() {
  const id = location.hash.slice(1);
  if (id in PAGES && !check) {
    const saved = recall() && await checks.get(recall());
    if (saved) check = revive(saved);
  }
  const where = id in PAGES && check ? "book" : id === "compare" && comparison ? "compare" : "cover";
  const fresh = $(`v-${where}`).hidden;
  for (const name of ["cover", "compare", "book"]) $(`v-${name}`).hidden = name !== where;
  if (where === "book") showBook(id);
  else {
    view?.stop?.();
    view = null;
    tab = "";
    if (where === "cover") drawShelf();
    else {
      $("v-compare").replaceChildren(comparePage(comparison.result, {
        choose: (index) => { const job = comparison.jobs[index]; if (picked?.parsed) begin(job); else location.hash = ""; }, back: () => { location.hash = ""; },
      }));
    }
  }
  if (fresh || where === "compare") {
    scrollTo(0, 0);
    ({ book: $("book-title"), compare: $("v-compare").querySelector("h2"), cover: $("main") })[where].focus({ preventScroll: true });
  } else if (where === "book") {
    const top = document.querySelector(".book-head").getBoundingClientRect().top;
    if (top < 0) scrollBy(0, top);
  }
}
addEventListener("hashchange", route);

// -- the shelf: last check, versions, past checks --------------------------

async function drawShelf() {
  const [past, kept] = await Promise.all([checks.list(), versions.list()]);
  const [last, ...older] = past.map(revive);
  $("shelf").hidden = !past.length && !kept.length;
  $("resume-last").hidden = !last;
  $("saved").hidden = !kept.length;
  $("past").hidden = !older.length;
  const describe = (row) => `${row.file.name}. ${summary(row)} ${when(row.savedAt)}.`;
  const forget = (row) => button("Delete", async () => {
    await checks.remove(row.id);
    if (check?.id === row.id) { check = null; remember(""); }
    await drawShelf();
    announce("Deleted from this browser.");
    ($("shelf").querySelector("button") || $("main")).focus({ preventScroll: true });
  }, "btn lead", { "aria-label": `Delete ${jobName(row.inputs)}` });
  const reopen = (row) => () => open(check?.id === row.id ? check : row);
  if (last) {
    $("resume-last").replaceChildren(el("h2", { text: "Pick up where you left off" }), el("ul", { class: "ruled" }, el("li", {},
      el("div", { class: "name" }, el("b", { text: jobName(last.inputs) }), el("span", { text: describe(last) })), button("Carry on", reopen(last), "btn pen"), forget(last))),
    el("p", { class: "hint", text: "Kept in this browser only. Deleting it here removes it for good." }));
  }
  if (kept.length) $("saved").replaceChildren(el("h2", { text: "Your versions" }), versionList(kept.map((row) => ({ ...revive(row), name: row.name })), { open: ctx.open, another }, drawShelf));
  if (older.length) {
    $("past").replaceChildren(el("h2", { text: "Past checks" }), el("ul", { class: "ruled" }, older.map((row) => el("li", {},
      el("div", { class: "name" }, el("b", { text: jobName(row.inputs) }), el("span", { text: describe(row) })), button("Open", reopen(row), "btn", { "aria-label": `Open ${jobName(row.inputs)}` }), forget(row)))),
    el("div", { class: "acts" }, button("Delete every check", async () => {
      if (!confirm("Delete every past check from this browser? Your named versions stay.")) return;
      await checks.clear();
      check = null;
      remember("");
      await drawShelf();
      announce("All past checks deleted.");
      $("main").focus({ preventScroll: true });
    }, "link")));
  }
}

async function drawPool() {
  const box = $("shared-limit");
  if (sessionKey.get()) { box.hidden = false; box.replaceChildren(ownKey({ changed: drawPool })); return; }
  try {
    const { status } = await get("/api/pool/health");
    box.hidden = status === "ready";
    if (status !== "ready") {
      box.replaceChildren(el("p", {}, el("b", { text: status === "empty" ? "There is no shared key right now. " : "The shared limit is reached. " }), "The marks, the parser\u2019s reading and job comparison still work. For edits, wait a little or use your own key."), ownKey({ changed: drawPool }));
    }
  } catch { box.hidden = true; }
}

// The title from a link is in the field now, so take it out of the address: it should not be
// shared again by accident or come back on reload.
if (location.search) history.replaceState(null, "", location.pathname + location.hash);
drawJobCount();
drawPool();
post("/api/pool/refresh", {}).catch(() => {}); // renews the server's model lists if they are a day old
route();
