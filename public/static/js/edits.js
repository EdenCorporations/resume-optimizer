// The Edits tab: marked-up document on one side, decisions on the other.

import { announce, busy, el, save, showError } from "./dom.js";
import { applyAccepted, diffWords, segments } from "./diff.js";
import { exportDocument, generate } from "./api.js";

const STATE_LABEL = { pending: "Undecided", accepted: "Accepted", rejected: "Rejected" };
const HEADING = /^(?:\w+ )?(?:summary|profile|objective|about|experience|employment|work history|education|skills|projects|certifications?|awards|languages|interests)\b.{0,20}$/i;

function changeNodes(edit) {
  return diffWords(edit.original, edit.replacement).map((step) => {
    if (step.type === "same") return step.text;
    return el(step.type, {}, el("span", { class: "sr-only", text: step.type === "del" ? "removed: " : "added: " }), step.text);
  });
}

export function renderEdits(check, { changed, rescore }) {
  const { edits } = check;
  const text = check.parsed.text;
  const marks = new Map();
  const items = new Map();
  const report = el("div", { "aria-live": "polite" });
  const count = el("strong");

  // -- document --
  const doc = el("div", { class: "doc sheet", "data-view": "marked", tabindex: "0", role: "region", "aria-label": "Resume text" });
  function drawDocument() {
    doc.replaceChildren();
    marks.clear();
    let line = el("p");
    let started = false;
    const flush = () => {
      const plain = line.textContent.trim();
      if (plain) {
        if (!started) line.className = "name";
        else if (plain.startsWith("\u2022")) line.className = "bullet";
        else if (HEADING.test(plain) || (plain.length < 40 && /[A-Z]{4}/.test(plain) && plain === plain.toUpperCase())) line.className = "head";
        started = true;
        doc.append(line);
      }
      line = el("p");
    };
    for (const part of segments(text, edits)) {
      if (part.edit) {
        const mark = el("span", { class: "mark", "data-state": part.edit.state, onclick: () => select(part.edit, true) }, changeNodes(part.edit));
        marks.set(part.edit.id, mark);
        line.append(mark);
        continue;
      }
      part.text.split("\n").forEach((piece, index) => {
        if (index) flush();
        line.append(piece);
      });
    }
    flush();
  }

  const views = el("fieldset", { class: "segment" }, el("legend", { class: "sr-only", text: "Show document" }),
    [["marked", "Marked up"], ["before", "Before"], ["after", "After"]].map(([value, label]) =>
      el("label", {},
        el("input", { type: "radio", name: "doc-view", value, checked: value === "marked", onchange: () => { doc.dataset.view = value; } }),
        el("span", { text: label }))));

  function select(edit, focus) {
    for (const [id, mark] of marks) mark.classList.toggle("current", id === edit.id);
    const smooth = matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth";
    if (focus) {
      items.get(edit.id).scrollIntoView({ block: "center", behavior: smooth });
      items.get(edit.id).querySelector("button").focus({ preventScroll: true });
    } else {
      const mark = marks.get(edit.id);
      const box = mark && doc.scrollHeight > doc.clientHeight ? mark.getBoundingClientRect() : null;
      if (box) {
        const frame = doc.getBoundingClientRect();
        if (box.top < frame.top || box.bottom > frame.bottom) {
          doc.scrollTo({ top: doc.scrollTop + box.top - frame.top - doc.clientHeight / 3, behavior: smooth });
        }
      }
    }
  }

  // -- decisions --
  function decide(edit, state, refocus = true) {
    edit.state = state;
    marks.get(edit.id)?.setAttribute("data-state", state);
    drawItem(edit);
    if (refocus) items.get(edit.id).querySelector("button").focus({ preventScroll: true });
    tally();
    changed();
  }

  function tally() {
    const accepted = edits.filter((edit) => edit.state === "accepted").length;
    count.textContent = `${accepted} of ${edits.length} accepted`;
    report.replaceChildren();
  }

  function drawItem(edit, editing = false) {
    const item = items.get(edit.id);
    item.dataset.state = edit.state;
    const actions = el("div", { class: "row" });
    let change = el("p", { class: "change" }, changeNodes(edit));
    if (editing) {
      const area = el("textarea", { id: `edit-${edit.id}`, maxlength: "2000" });
      area.value = edit.replacement;
      const error = el("p", { class: "error-text", hidden: true, role: "alert" });
      change = el("div", { class: "editor" }, el("label", { for: area.id, class: "label", text: "Your wording" }), area,
        el("p", { class: "small soft", text: "Only write what is true. This goes into your resume as typed." }), error);
      actions.append(
        el("button", { type: "button", class: "btn slim primary", text: "Save and accept", onclick: () => {
          const value = area.value.replace(/\s+/g, " ").trim();
          if (!value) { showError(error, "Write something, or cancel and reject the edit instead."); area.focus(); return; }
          edit.replacement = value;
          edit.edited = true;
          drawDocument();
          decide(edit, "accepted");
        } }),
        el("button", { type: "button", class: "btn slim", text: "Cancel", onclick: () => { drawItem(edit); item.querySelector("button").focus(); } }));
      queueMicrotask(() => area.focus());
    } else if (edit.state === "pending") {
      actions.append(
        el("button", { type: "button", class: "btn slim", text: "Accept", onclick: () => decide(edit, "accepted") }),
        el("button", { type: "button", class: "btn slim", text: "Reject", onclick: () => decide(edit, "rejected") }),
        el("button", { type: "button", class: "btn slim plain", text: "Edit wording", onclick: () => drawItem(edit, true) }));
    } else {
      actions.append(
        el("button", { type: "button", class: "btn slim", text: "Undo", onclick: () => decide(edit, "pending") }),
        el("button", { type: "button", class: "btn slim plain", text: "Edit wording", onclick: () => drawItem(edit, true) }));
    }
    item.replaceChildren(
      el("div", { class: "meta" }, el("span", { text: edit.section || "Resume" }), el("b", { text: STATE_LABEL[edit.state] + (edit.edited ? ", your wording" : "") })),
      change,
      edit.reason && el("p", { class: "small soft", text: edit.reason }) || "",
      edit.question && edit.state !== "rejected" && !editing ? el("p", { class: "ask" }, el("strong", { text: "Could you add this? " }), edit.question) : "",
      actions);
  }

  const list = el("ul", { class: "edits", "aria-label": "Suggested edits" }, edits.map((edit) => {
    const item = el("li", {
      onfocusin: () => select(edit, false),
      onkeydown: (event) => {
        if (event.target.matches("textarea, input") || event.ctrlKey || event.metaKey || event.altKey) return;
        const key = event.key.toLowerCase();
        if (key === "a" && edit.state !== "accepted") decide(edit, "accepted");
        else if (key === "r" && edit.state !== "rejected") decide(edit, "rejected");
        else if (key === "e") drawItem(edit, true);
        else return;
        event.preventDefault();
      },
    });
    items.set(edit.id, item);
    return item;
  }));

  // -- output --
  const accepted = () => edits.filter((edit) => edit.state === "accepted");
  const problem = (message) => report.replaceChildren(el("p", { class: "error-text", text: message }));

  async function download(event) {
    if (!accepted().length) { problem("Accept at least one edit first."); return; }
    await busy(event.currentTarget, "Preparing", async () => {
      try {
        const chosen = accepted().map(({ id, original, replacement }) => ({ id, original, replacement }));
        const { blob, name, report: outcome } = await generate(check.file, chosen);
        if (!outcome.applied) {
          problem(`None of the edits could be placed in the file. ${outcome.failed[0]?.reason || ""} Use the plain copy instead.`);
          return;
        }
        save(blob, name);
        announce(`Downloaded with ${outcome.applied} edits.`);
        report.replaceChildren(el("p", { text: `Downloaded ${name} with ${outcome.applied} of ${chosen.length} edits.` }));
        if (outcome.failed.length) {
          report.append(el("div", { class: "notice alert small" },
            el("p", { text: "These could not be placed without disturbing the layout. The plain copy includes them." }),
            el("ul", {}, outcome.failed.map((row) => el("li", {},
              el("span", { class: "quote", text: edits.find((edit) => edit.id === row.id)?.replacement || "" }), ` (${row.reason})`)))));
        }
      } catch (error) { problem(error.message); }
    });
  }

  const plain = (format) => async (event) => busy(event.currentTarget, "Preparing", async () => {
    try {
      const { blob, name } = await exportDocument({ kind: "resume", format, text: applyAccepted(text, edits) });
      save(blob, name);
      report.replaceChildren(el("p", { text: `Downloaded ${name}.` }));
    } catch (error) { problem(error.message); }
  });

  for (const edit of edits) drawItem(edit);
  drawDocument();
  tally();

  const type = check.parsed.file_type.toUpperCase();
  const bar = el("div", { class: "actionbar" }, count,
    edits.length ? el("button", { type: "button", class: "btn slim", text: "Accept all", onclick: () => {
      for (const edit of edits) if (edit.state === "pending") decide(edit, "accepted", false);
      announce(count.textContent);
    } }) : "",
    el("button", { type: "button", class: "btn slim", text: "Re-score", onclick: (event) => {
      if (!accepted().length) { problem("Accept at least one edit first."); return; }
      busy(event.currentTarget, "Scoring", rescore);
    } }),
    check.parsed.editable ? el("button", { type: "button", class: "btn slim primary", text: `Download ${type}`, onclick: download }) : "");

  const side = el("div", { class: "doc-side" }, el("div", { class: "doc-bar" }, views), doc);
  const decisions = el("div", {},
    edits.length ? list : el("p", { class: "waiting", text: "No edits passed the checks this time. Your wording may already fit, or you can retry the Edits stage above." }),
    check.dropped ? el("p", { class: "small soft", text: `${check.dropped} more ${check.dropped === 1 ? "suggestion was" : "suggestions were"} thrown out for adding claims your resume does not make, or for not matching its text.` }) : "",
    bar, report,
    el("details", {}, el("summary", { text: "Download a plain copy" }),
      el("p", { class: "small soft", text: "A simple single-column version with your accepted edits. Useful if your original layout is hard for tracking systems to read." }),
      el("div", { class: "row" },
        el("button", { type: "button", class: "btn slim", text: "Plain DOCX", onclick: plain("docx") }),
        el("button", { type: "button", class: "btn slim", text: "Plain PDF", onclick: plain("pdf") }))));
  return el("div", { class: "desk" }, side, decisions);
}
