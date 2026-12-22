// The resume page: your resume whole, marks in the left margin, pencil under the lines it is
// about, and the working behind the marks at the back. On phones, one line at a time.

import { announce, busy, button, el, icon, plural } from "./dom.js";
import { bare, blankLines, blanksIn, isInk, isPencil, lines, lineText, nextId, outcome, ownWords, tally, undo } from "./model.js";
import { because, inked, pencilled, sources, strengthenForm, struck, trueForm, withBlanks, writeForm } from "./parts.js";
import { byPointer, inkIn, pencilIn, rubOut, scrollTo } from "./motion.js";
import { oneLine } from "./one.js";
import { ownKey } from "./key.js";
import { sessionKey } from "./api.js";

export const STAGES = [
  { id: "ats", label: "Mark the file", model: false },
  { id: "reading", label: "Read it like a parser", model: false },
  { id: "research", label: "Look up the company", model: false },
  { id: "score", label: "Score the match", model: true },
  { id: "gaps", label: "Find what fits", model: true },
  { id: "suggestions", label: "Pencil in edits", model: true },
];
const wide = matchMedia("(min-width: 1100px)");
const phone = matchMedia("(max-width: 640px)");
const seconds = (ms) => `${(ms / 1000).toFixed(1)} s`;

export function resumePage(check, ctx) {
  const settled = () => ["done", "failed"].includes(check.stages.suggestions?.state);
  let rows = lines(check);
  let open = null;          // { index, mode } for the one line being written or strengthened
  let single = null;        // the one-line-at-a-time view, when showing
  let active = null;        // the one pencilled line whose note is unfolded in the margin
  const cells = new Map();  // line index -> its .row node

  const band = el("div", { class: "band", hidden: true });
  const sheet = el("div", { class: "sheet" });
  const phoneView = el("div", { hidden: true });
  const jobSteps = el("ol", { class: "steps-now" });
  const jobTitle = el("h2");
  const jobAsk = el("div");
  const job = el("div", { class: "job" }, el("div", {}, jobTitle, jobSteps,
    el("p", { class: "from", text: "We can\u2019t tell how long the model will take, so this counts up." }), jobAsk));
  const working = el("section");
  const words = el("section");
  const bin = el("section");
  const fit = el("section");
  const take = el("section");
  const back = el("div", { class: "leaves two backs" }, el("div", { class: "stack" }, working, bin, fit), el("div", { class: "stack" }, words, take));
  const node = el("div", {}, band, phoneView, sheet, back);
  const bar = [];

  // -- lines ---------------------------------------------------------------

  function decide(edit, state) {
    edit.state = state;
    changed();
    const left = rows.filter((row) => row.edit && isPencil(row.edit)).map((row) => row.index);
    unfold(left.find((index) => index > active) ?? left[0] ?? null);
  }

  // One note is unfolded at a time. The rest are a single line beside theirs.
  function unfold(index) {
    active = index;
    cells.forEach((cell, at) => {
      const open = at === active;
      cell.querySelector(".note").classList.toggle("open", open);
      const why = cell.querySelector("[data-do=why]");
      if (why) { why.setAttribute("aria-expanded", String(open)); why.textContent = open ? "Less" : "Why"; }
    });
    settle();
  }

  // Beside a wide page, marks and notes are placed by their line without stretching it, so the
  // resume keeps its own spacing. Marks move down past each other. Only the unfolded note is
  // taller than a line, and the one-line notes it covers step aside until it folds.
  function settle() {
    if (!sheet.isConnected || !sheet.offsetHeight) return;
    const placed = [...sheet.querySelectorAll(":scope > .row")];
    if (!wide.matches) {
      sheet.style.paddingBottom = "";
      for (const cell of placed) { cell.querySelector(".mark").style.top = ""; cell.querySelector(".note").classList.remove("under"); }
      return;
    }
    const spots = placed.map((cell) => {
      const [mark, note] = [cell.querySelector(".mark"), cell.querySelector(".note")];
      return { mark, note, top: cell.offsetTop, markHeight: mark.offsetHeight, noteHeight: note.offsetHeight };
    });
    const up = spots.find((spot) => spot.note.classList.contains("open"));
    let end = 0;
    let lowest = 0;
    for (const spot of spots) {
      if (spot.mark.childNodes.length) {
        const top = Math.max(spot.top, end);
        spot.mark.style.top = `${top - spot.top}px`;
        end = top + spot.markHeight;
        lowest = Math.max(lowest, end);
      }
      lowest = Math.max(lowest, spot.top + spot.noteHeight);
      spot.note.classList.toggle("under", Boolean(up && spot !== up && spot.top < up.top + up.noteHeight && spot.top + spot.noteHeight > up.top));
    }
    const last = placed[placed.length - 1];
    const spare = last ? lowest - last.offsetTop - last.offsetHeight : 0;
    sheet.style.paddingBottom = spare > 0 ? `${Math.ceil(spare) + 28}px` : "";
  }

  function changed() {
    rows = lines(check);
    check.rescored = false;
    ctx.saved();
    drawBar();
  }

  const undoFocus = (cell, query) => cell?.querySelector(query)?.focus({ preventScroll: true });

  async function act(kind, row, event) {
    const moved = byPointer(event);
    const { edit } = row;
    if (kind === "ink") {
      decide(edit, "accepted");
      const cell = drawRow(row.index);
      inkIn(cell, moved);
      undoFocus(cell, "[data-do=undo]");
      announce(`Inked. ${edit.replacement}`);
    } else if (kind === "rub") {
      const cell = cells.get(row.index);
      if (cell.dataset.busy) return;
      cell.dataset.busy = "1";
      await rubOut(cell, moved);
      decide(edit, "rejected");
      undoFocus(drawRow(row.index), "[data-do=undo]");
      announce("Rubbed out. Your line stays.");
    } else if (kind === "undo") {
      undo(check, edit);
      changed();
      if (edit.state === "pending") active = row.index;
      undoFocus(drawRow(row.index), "[data-do]");
      announce(edit.state === "pending" && check.edits.includes(edit) ? "Back in pencil." : "Your line is back as it was.");
    } else if (kind === "write" || kind === "ask") {
      const before = open;
      open = { index: row.index, mode: kind };
      if (before && before.index !== row.index) drawRow(before.index);
      drawRow(row.index);
    }
  }

  function close(index, query) {
    open = null;
    undoFocus(drawRow(index), query);
  }

  function writeOwn(row, text) {
    if (row.edit) ownWords(row.edit, text);
    else {
      check.edits.push({ id: nextId(check, "o"), kind: "own", original: bare(row.text), replacement: text, state: "accepted" });
    }
    open = null;
    changed();
    undoFocus(drawRow(row.index), "[data-do=undo]");
    announce("Saved in ink.");
  }

  function strengthened(row, result) {
    const made = { kind: "answers", original: result.original, replacement: result.replacement, origins: result.origins, job_quote: result.job_quote, reason: "Built from your answers.", question: "", state: "pending" };
    if (row.edit) Object.assign(row.edit, made);
    else check.edits.push({ id: nextId(check, "q"), ...made });
    open = null;
    changed();
    const cell = drawRow(row.index);
    pencilIn([cell]);
    undoFocus(cell, "[data-do=ink]");
    announce(`New version in pencil. ${result.replacement}`);
  }

  function lineNode(row) {
    const kind = row.kind === "bullet" ? "li" : "li para";
    const { edit } = row;
    const text = bare(lineText(row));
    if (open?.index === row.index) {
      const target = edit ? edit.original : bare(row.text);
      const context = (piece) => (piece && bare(piece) ? el("p", { text: bare(piece) }) : "");
      const form = open.mode === "write"
        ? writeForm({ value: edit && isInk(edit) ? edit.replacement : target, onSave: (value) => writeOwn(row, value), onCancel: () => close(row.index, "[data-do=write]") })
        : strengthenForm({
          check, line: target, onDone: (result) => strengthened(row, result), onCancel: () => close(row.index, "[data-do=ask]"),
          onWrite: () => { open = { index: row.index, mode: "write" }; drawRow(row.index); },
        });
      queueMicrotask(form.focus);
      return el("div", { class: "li write" }, open.mode === "ask" ? el("p", { text: target }) : context(edit ? row.before : ""), form.node, open.mode === "write" ? context(edit ? row.after : "") : "");
    }
    if (edit && isPencil(edit) && settled()) {
      return el("div", { class: kind }, bare(row.before), row.before && bare(row.before) ? " " : "", struck(edit), row.after,
        el("span", { class: "pcl" }, el("span", { class: "sr-only", text: "Suggested in pencil: " }), pencilled(edit)));
    }
    if (edit && isInk(edit)) return el("div", { class: kind }, bare(row.before) ? `${bare(row.before)} ` : "", inked(edit.replacement), row.after);
    if (row.kind === "heading") return el("h2", {}, withBlanks(text));
    if (row.kind === "role") return el("p", { class: "role" }, text.split(/\t| {2,}/).filter(Boolean).map((piece) => el("span", {}, withBlanks(piece))));
    if (row.kind === "name" || row.kind === "contact") return el("p", { class: row.kind === "name" ? "who" : "contact" }, withBlanks(text));
    return el("p", { class: kind }, withBlanks(text));
  }

  function noteNode(row) {
    const { edit } = row;
    const on = (kind) => (event) => act(kind, rows[row.index], event);
    const own = (label, kind, name) => button(label, on(kind), name, { "data-do": kind });
    if (open?.index === row.index) return "";
    const blank = blanksIn(lineText(row)).length > 0;
    const warning = blank ? el("span", { class: "err", text: "A blank to fill." }) : "";
    if (edit && isPencil(edit) && settled()) {
      const more = `why-${row.index}`;
      return el("div", {}, el("div", { class: "more", id: more }, because(edit), sources(edit),
        el("p", { class: edit.question ? "q" : "from" }, edit.question ? [el("b", { text: "Only you know: " }), edit.question] : "Know more about this?", " ", own(edit.question ? "Answer and strengthen it" : "Strengthen it", "ask", "inline"))),
      el("div", { class: "acts" }, own("Ink it", "ink", "btn pen"), own("Rub it out", "rub", "btn lead"), own("Write my own", "write", "btn"),
        button("Why", () => unfold(active === row.index ? null : row.index), "link", { "data-do": "why", "aria-expanded": "false", "aria-controls": more })));
    }
    if (edit && !isPencil(edit)) {
      const said = edit.state === "rejected" ? "Rubbed out. Yours stays." : edit.kind === "own" ? "Your own words." : "Inked.";
      return el("div", { class: "settled" }, warning || el("span", { text: said }), own("Undo", "undo", "link"), blank || edit.kind === "own" ? own("Change it", "write", "link") : "");
    }
    if (!settled() || !row.editable) return blank && settled() ? el("div", { class: "settled" }, warning) : "";
    if (blank) return el("div", { class: "settled" }, warning, own("Fix this line", "write", "link"));
    if (row.kind === "bullet") return el("div", { class: "tools" }, own("Strengthen it", "ask", "link"), own("Write my own", "write", "link"));
    if (row.kind === "body") return el("div", { class: "tools" }, own("Write my own", "write", "link"));
    return "";
  }

  function addedNode(edit) {
    const cell = el("div", { class: "row sug", "data-added": edit.id }, el("div", { class: "mark" }),
      el("div", { class: "txt" }, el("div", { class: "li" }, inked(edit.replacement))),
      el("div", { class: "note" },
        el("div", { class: "settled" }, blanksIn(edit.replacement).length ? el("span", { class: "err", text: "It has a blank." }) : el("span", { text: "A line you wrote in." }), button("Take it out", () => {
          check.edits = check.edits.filter((item) => item !== edit);
          if (check.words[edit.term]?.id === edit.id) delete check.words[edit.term];
          changed();
          draw();
          announce("Line taken out.");
          words.querySelector("button")?.focus({ preventScroll: true });
        }, "link"))));
    return cell;
  }

  function rowNode(row) {
    const active = open?.index === row.index || (row.edit && settled());
    const cell = el("div", { class: `row${active ? " sug" : ""}`, "data-line": String(row.index) },
      el("div", { class: "mark" }, marksFor(row.index)), el("div", { class: "txt" }, lineNode(row)), el("div", { class: "note" }, noteNode(row)));
    cell.addEventListener("keydown", (event) => {
      if (event.target.matches("textarea, input, select") || event.ctrlKey || event.metaKey || event.altKey) return;
      const now = rows[row.index];
      if (!now.edit || !isPencil(now.edit) || !settled()) return;
      const kind = { a: "ink", r: "rub", e: "write" }[event.key.toLowerCase()];
      if (kind) { event.preventDefault(); act(kind, now, { detail: 0 }); }
    });
    // A tap on a pencilled line unfolds its note. "Why" does the same from the keyboard.
    cell.querySelector(".txt").addEventListener("click", () => {
      const now = rows[row.index];
      if (now.edit && isPencil(now.edit) && settled() && active !== row.index && open?.index !== row.index && !String(getSelection())) unfold(row.index);
    });
    // Focus must never land on a note that is out of sight under the unfolded one.
    cell.querySelector(".note").addEventListener("focusin", (event) => {
      if (!event.currentTarget.classList.contains("under")) return;
      const now = rows[row.index];
      unfold(now.edit && isPencil(now.edit) ? row.index : null);
    });
    return cell;
  }

  function drawRow(index) {
    const fresh = rowNode(rows[index]);
    const old = cells.get(index);
    fresh.classList.toggle("first", old.classList.contains("first"));
    fresh.classList.toggle("last", old.classList.contains("last"));
    if (job.parentNode && old.contains(job)) fresh.querySelector(".note").append(job);
    old.replaceWith(fresh);
    cells.set(index, fresh);
    unfold(active);
    return fresh;
  }

  function draw() {
    rows = lines(check);
    cells.clear();
    const nodes = [];
    for (const row of rows) {
      if (!row.text.trim()) continue;
      const cell = rowNode(row);
      cells.set(row.index, cell);
      nodes.push(cell, ...row.added.map(addedNode));
    }
    nodes[0]?.classList.add("first");
    nodes[nodes.length - 1]?.classList.add("last");
    sheet.replaceChildren(...nodes);
    placeJob();
    const pencil = settled() ? rows.filter((row) => row.edit && isPencil(row.edit)).map((row) => row.index) : [];
    unfold(pencil.includes(active) ? active : pencil[0] ?? null);
  }

  // -- marks ---------------------------------------------------------------

  function marksFor(index) {
    const { ats } = check.results;
    if (!ats) return [];
    const out = [];
    const top = rows.findIndex((row) => row.text.trim());
    const home = (item) => (rows[item.line]?.text.trim() ? item.line : top);
    if (index === top) {
      const old = check.previous?.ats?.score;
      out.push(el("b", { class: "tot", text: `${ats.score} / 100` }), el("span", { text: `File check, all marks added up${typeof old === "number" && old !== ats.score ? `. It was ${old}` : ""}` }));
    }
    for (const item of ats.checks.filter((entry) => home(entry) === index)) {
      const lost = item.status !== "pass";
      out.push(el("b", { class: lost ? "low" : "", text: `${Math.round(item.earned)} / ${item.points}` }), el("span", { text: `${item.name}${lost ? `. ${item.detail}` : ""}` }));
      if (item.fix) out.push(el("span", { class: "fix", text: item.fix }));
    }
    return out;
  }

  const drawMarks = () => { cells.forEach((cell, index) => cell.querySelector(".mark").replaceChildren(...marksFor(index))); settle(); };

  // -- while waiting -------------------------------------------------------

  function placeJob() {
    if (settled()) { job.remove(); return; }
    if (wide.matches) sheet.querySelector(".row .note")?.append(job);
    else sheet.prepend(job);
  }

  function stepRow(label, state) {
    const time = state?.state === "running" ? (state.until ? `again in ${Math.max(0, Math.ceil((state.until - performance.now()) / 1000))} s` : `${Math.floor((performance.now() - state.since) / 1000)} s`)
      : state?.state === "done" ? (state.took ? seconds(state.took) : "") : state?.state === "failed" ? "stopped" : "";
    return el("li", { class: state?.state === "done" ? "done" : state?.state === "running" ? "now" : "" },
      state?.state === "done" ? icon("tick") : state?.state === "failed" ? icon("lost") : el("span"), el("span", { text: label }), el("span", { text: time }));
  }

  function tick() {
    if (!job.isConnected) return;
    const current = [...STAGES].reverse().find((item) => check.stages[item.id]?.state === "running");
    jobTitle.textContent = current ? `${current.label}\u2026` : "Nearly there\u2026";
    jobSteps.replaceChildren(stepRow("Open your file", { state: "done", took: check.parsed.took }), ...STAGES.map((item) => stepRow(item.label, check.stages[item.id])));
  }

  const openTerms = () => (check.results.ats?.keywords.missing || []).filter((row) => !check.words[row.term]);

  function answerWord(term, answer) {
    if (answer === "no") check.words[term] = { answer: "no" };
    else delete check.words[term];
    ctx.saved();
    drawWords();
  }

  function writeWord(term, text, anchor) {
    const id = nextId(check, "a");
    check.edits.push({ id, kind: "added", original: anchor, replacement: text, state: "accepted", term });
    check.words[term] = { answer: "yes", id };
    changed();
    draw();
    drawWords();
    announce(`Written in after \u201c${anchor.slice(0, 60)}\u201d.`);
  }

  // One question at a time, while the model works. The person can ignore it.
  function drawAsk() {
    const next = openTerms()[0];
    if (!next || settled()) { jobAsk.replaceChildren(); return; }
    const focus = () => (jobAsk.querySelector("button") || jobTitle).focus?.({ preventScroll: true });
    const box = el("div", { class: "ask" }, el("h3", { text: "While you wait: is this true of you?" }),
      el("p", {}, "The job asks for ", el("b", { text: next.term }), " and your resume does not mention it."),
      next.quote ? el("p", { class: "from" }, el("q", { class: "quote", text: next.quote })) : "",
      el("div", { class: "acts" },
        button("Yes, true of me", () => {
          const form = trueForm({
            check, term: next.term, onCancel: () => { drawAsk(); focus(); },
            onSave: (text, anchor) => { writeWord(next.term, text, anchor); drawAsk(); focus(); },
          });
          box.replaceChildren(el("div", { class: "write" }, form.node));
          form.focus();
        }, "btn", { "aria-label": `Yes, ${next.term} is true of me` }),
        button("Not me", () => { answerWord(next.term, "no"); drawAsk(); focus(); announce(`${next.term} stays out. It is added to your interview page.`); }, "btn lead", { "aria-label": `${next.term} is not true of me` })));
    jobAsk.replaceChildren(box);
  }

  // Stages that stopped, or that are waiting for a key. Everything else stays usable.
  function drawBand() {
    const waiting = STAGES.filter((item) => check.stages[item.id]?.until);
    const failed = STAGES.filter((item) => check.stages[item.id]?.state === "failed");
    const running = settled() ? STAGES.filter((item) => check.stages[item.id]?.state === "running" && !check.stages[item.id].until) : [];
    band.hidden = !waiting.length && !failed.length && !running.length;
    if (band.hidden) { band.replaceChildren(); return; }
    if (band.contains(document.activeElement) && document.activeElement.matches("input")) return; // someone is typing a key
    const stopped = [...waiting, ...failed].filter((item) => item.model);
    const codes = stopped.map((item) => check.stages[item.id].why && check.stages[item.id].until ? check.stages[item.id].why : check.stages[item.id].code);
    const keyHelps = codes.some((code) => ["busy", "unavailable", "no_key"].includes(code));
    const counted = ["ats", "reading"].every((id) => check.stages[id]?.state === "done");
    const list = el("ul", { class: "ruled" }, [...failed, ...waiting, ...running].map((item) => {
      const state = check.stages[item.id];
      return el("li", {}, el("span", {}, el("b", { text: item.label }), state.state === "failed" ? state.error : state.until ? `${state.why === "rate_limited" ? "Too many requests from this connection." : "Waiting for the limit to clear."} It tries again by itself.` : "Still working."),
        state.state === "failed" ? button("Try again", () => ctx.retry(item.id), "btn", { "aria-label": `Try again: ${item.label}` }) : "");
    }));
    const title = codes.includes("busy") ? (sessionKey.get() ? "The limit on your key is reached" : "The shared limit is reached") : codes.includes("rate_limited") ? "Too many requests from this connection" : failed.length ? "Some of this did not finish" : waiting.length ? "Waiting" : "Still working";
    band.replaceChildren(el("div", { role: "group", "aria-label": title }, el("div", { class: keyHelps ? "halves" : "" },
      el("div", {}, el("h2", { text: title }),
        stopped.length && counted ? el("p", { text: "The marks, the parser\u2019s reading and the word list below are done. They are counted by code and need no model." }) : "", list),
      keyHelps ? el("div", {}, el("h3", { text: "Carry on with your own key" }), ownKey({ changed: ctx.keyChanged })) : "")));
  }

  // -- back matter ---------------------------------------------------------

  function drawWorking() {
    const { ats, score } = check.results;
    const old = check.previous?.score?.dimensions;
    const names = [["skills", "Skills"], ["experience", "Experience"], ["impact", "Impact"]];
    const rescore = button("Mark it again with my ink", (event) => {
      if (!tally(check).ink) { ctx.report("Nothing is in ink yet, so the marks would be the same."); return; }
      busy(event.currentTarget, "Marking\u2026", ctx.rescore);
    });
    working.replaceChildren(el("h2", { text: "Show the working" }),
      el("p", { text: ats ? `The marks beside your resume add up to ${ats.score} out of 100. Code counts them, and the same file always gets the same marks. The three below are a language model\u2019s opinion and can differ between runs.` : "The marks are still being counted." }),
      score ? el("div", { class: "ruled wk" }, names.map(([key, name]) => {
        const item = score.dimensions[key];
        const was = old?.[key]?.score;
        return el("details", {}, el("summary", {}, el("span", { text: name }), el("b", { text: `${item.score} / 100` }), el("span", { text: "Why" })),
          typeof was === "number" && was !== item.score ? el("p", { text: `It was ${was} before your ink.` }) : "", el("p", { text: item.reason }),
          item.evidence.length ? el("p", {}, "From your resume: ", item.evidence.map((quote, n) => [n ? ", " : "", el("q", { class: "quote", text: quote })])) : "");
      })) : el("p", { class: "ruled para-list", text: check.stages.score?.state === "failed" ? `Couldn\u2019t score this. ${check.stages.score.error}` : "The three opinions are not in yet." }),
      ats?.advice?.length ? el("ul", { class: "ruled" }, ats.advice.map((item) => el("li", {}, el("b", { text: item.section }), item.advice))) : "",
      score ? el("div", { class: "acts" }, rescore, check.rescored ? el("span", { class: "soft", text: "These marks include your ink." }) : "") : "");
  }

  function drawBin() {
    const gone = check.rejected || [];
    bin.hidden = !check.results.suggestions || outcome(check).kind === "none";
    bin.replaceChildren(el("h2", { text: "Rubbed out before you saw it" }),
      el("p", { text: gone.length ? `Code checks every suggestion against your resume. ${gone.length === 1 ? "This one" : `These ${gone.length}`} failed.` : "Code checks every suggestion against your resume. None failed this time." }),
      gone.length ? el("ul", { class: "ruled" }, gone.map((row) => el("li", {}, el("b", { text: row.title }), el("q", { class: "quote", text: row.replacement }), " ", row.detail))) : "");
  }

  function drawWords() {
    const { ats } = check.results;
    words.hidden = !ats;
    if (!ats) return;
    const { matched, missing } = ats.keywords;
    const redraw = (term, query) => { drawWords(); words.querySelector(`[data-term="${CSS.escape(term)}"] ${query || "button"}`)?.focus({ preventScroll: true }); };
    words.replaceChildren(el("h2", { text: "Words the job uses" }),
      el("p", { text: `${matched.length} of ${matched.length + missing.length} are in your resume. Inking our edits rarely changes that, because we won\u2019t write a word you haven\u2019t earned. If one is true of you, write it in.` }),
      missing.length ? el("ul", { class: "ruled words" }, missing.map((row) => {
        const state = check.words[row.term];
        const item = el("li", { "data-term": row.term }, el("span", {}, state?.answer === "no" ? el("s", { text: row.term }) : row.term, row.required ? "" : el("span", { class: "from", text: " nice to have" })));
        if (state?.answer === "yes") item.append(el("span", { text: "Written in" }));
        else if (state) item.append(el("span", { text: "Be ready if they ask" }), button("Undo", () => { answerWord(row.term, null); redraw(row.term); }, "link", { "aria-label": `Undo ${row.term}` }));
        else {
          item.append(button("True of me", () => {
            const form = trueForm({ check, term: row.term, onCancel: () => redraw(row.term), onSave: (text, anchor) => { writeWord(row.term, text, anchor); scrollTo(sheet.querySelector(`[data-added="${check.words[row.term].id}"]`)); } });
            item.replaceChildren(el("div", { class: "write" }, form.node));
            form.focus();
          }, "btn", { "aria-label": `True of me: ${row.term}` }), button("Not me", () => { answerWord(row.term, "no"); redraw(row.term); }, "btn lead", { "aria-label": `Not me: ${row.term}` }));
        }
        return item;
      })) : el("p", { text: matched.length ? "Every term we recognised in the job is in your resume." : "We recognised no skills in this job description." }),
      matched.length ? el("p", { class: "para-list" }, el("b", { text: "Already there: " }), matched.map((row) => row.term).join(", ")) : "");
  }

  function drawFit() {
    const { gaps } = check.results;
    fit.hidden = !gaps;
    if (!gaps) return;
    fit.replaceChildren(el("h2", { text: "What fits, and what\u2019s missing" }), el("p", { text: gaps.summary }),
      el("ul", { class: "ruled" },
        gaps.strengths.map((item) => el("li", {}, el("b", { text: item.point }), el("q", { class: "quote", text: item.evidence }))),
        gaps.gaps.map((item) => el("li", {}, el("b", { text: `Missing: ${item.requirement}` }), item.importance === "required" ? "Required. " : "Nice to have. ", item.advice))));
  }

  function drawTake() {
    const type = check.parsed.file_type.toUpperCase();
    take.replaceChildren(el("h2", { text: "Take it with you" }),
      el("p", { text: check.parsed.editable ? `Your own ${type} keeps its formatting. The plain copies are one simple column, for when a layout is hard for parsers to read.` : "Your file is a picture, so your ink goes into a clean copy instead." }),
      el("div", { class: "acts" }, check.parsed.editable ? button(`Your ${type}`, (event) => ctx.download("file", event.currentTarget), "btn pen") : "",
        button("Plain DOCX", (event) => ctx.download("docx", event.currentTarget)), button("Plain PDF", (event) => ctx.download("pdf", event.currentTarget))),
      el("div", { class: "acts" }, el("a", { class: "btn", href: "#versions", text: "Save this version" })));
  }

  // -- the bar and the phone view ------------------------------------------

  function drawBar() {
    const count = tally(check);
    const blanks = blankLines(check).length;
    const now = outcome(check);
    const text = el("p", { role: "status" });
    if (["open", "decided"].includes(now.kind)) text.append(el("b", { text: String(count.pencil) }), " in pencil, ", el("b", { text: String(count.ink) }), " in ink. ");
    else if (count.ink) text.append(el("b", { text: String(count.ink) }), " in ink. ");
    if (blanks && settled()) text.append(el("b", { class: "err", text: `${plural(blanks, "line")} with a blank to fill.` }), now.again ? ` ${now.text}` : "");
    else text.append(now.text);
    bar.splice(0, bar.length, text,
      now.again ? button(now.again, () => { ctx.retry("suggestions"); ctx.focusBar(); }, "btn", { "aria-label": `${now.again} for suggestions` }) : "",
      settled() && count.pencil && !single ? button("Rub out all pencil", async (event) => {
        const moved = byPointer(event);
        const left = rows.filter((row) => row.edit && isPencil(row.edit));
        await Promise.all(left.map((row) => rubOut(cells.get(row.index), moved)));
        for (const row of left) row.edit.state = "rejected";
        open = active = null;
        changed();
        left.forEach((row) => drawRow(row.index));
        announce("All pencil rubbed out. Undo any line beside it.");
        ctx.focusBar();
      }, "btn lead") : "",
      settled() && phone.matches && !single && count.pencil ? button("One line at a time", () => showOne(true)) : "",
      settled() && !single && (count.ink || !now.again) ? button("Download the ink", (event) => ctx.download(check.parsed.editable ? "file" : "docx", event.currentTarget), "btn pen") : "");
    ctx.drawCase(bar);
  }

  function showOne(focus) {
    if (single) return;
    open = null;
    single = oneLine(check, {
      changed, download: ctx.download,
      page: () => { hideOne(); const first = rows.find((row) => row.edit && isPencil(row.edit)); if (first) scrollTo(cells.get(first.index)); ctx.focusTitle(); },
      words: () => { hideOne(); scrollTo(words, "start"); words.querySelector("button")?.focus({ preventScroll: true }); },
    });
    phoneView.replaceChildren(single.node);
    phoneView.hidden = false;
    sheet.hidden = back.hidden = true;
    drawBar();
    if (focus) single.focus();
  }
  function hideOne() {
    if (!single) return;
    single = null;
    phoneView.replaceChildren();
    phoneView.hidden = true;
    sheet.hidden = back.hidden = false;
    draw();
    drawWords();
    drawBar();
  }

  // -- public --------------------------------------------------------------

  function onStage(id) {
    if (id === "suggestions" && !settled() && !job.isConnected) { placeJob(); drawAsk(); } // asked again
    if (id === "suggestions" && settled()) {
      const typing = jobAsk.contains(document.activeElement) && document.activeElement.matches("textarea, select");
      const draft = typing ? jobAsk.querySelector("textarea").value : "";
      draw();
      drawBin();
      if (draft) ctx.report("The edits arrived while you were writing. Your line is still here:", draft);
      pencilIn([...sheet.querySelectorAll(".row.sug")].filter((cell) => cell.querySelector(".pcl")));
      if (phone.matches && !typing && tally(check).pencil && ctx.showing()) {
        showOne(false);
        if (phoneView.getBoundingClientRect().top < 0) scrollTo(phoneView, "start");
      }
    }
    if (id === "ats") { drawMarks(); drawAsk(); drawWords(); }
    if (id === "ats" || id === "score") drawWorking();
    if (id === "gaps") drawFit();
    drawBand();
    drawBar();
    tick();
  }

  const relayout = () => { if (!phone.matches) hideOne(); if (job.isConnected) placeJob(); settle(); drawBar(); };
  const resized = new ResizeObserver(settle); // also runs once, when the page is first shown
  resized.observe(sheet);
  wide.addEventListener("change", relayout);
  phone.addEventListener("change", relayout);

  draw(); drawAsk(); drawBand(); drawWorking(); drawWords(); drawBin(); drawFit(); drawTake(); tick();
  if (phone.matches && settled() && tally(check).pencil) showOne(false);

  return {
    node, onStage, tick, bar: drawBar,
    stop() { resized.disconnect(); wide.removeEventListener("change", relayout); phone.removeEventListener("change", relayout); },
    goTo(index) { hideOne(); const cell = cells.get(index); scrollTo(cell); cell?.querySelector(".note button, .txt textarea")?.focus({ preventScroll: true }); },
  };
}
