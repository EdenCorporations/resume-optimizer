// Pieces used by both the whole page (book.js) and one line at a time (one.js).

import { announce, busy, button, el, showError } from "./dom.js";
import { stage } from "./api.js";
import { compareWords } from "./diff.js";
import { bare, blanksIn, lines, under } from "./model.js";

// -- words -----------------------------------------------------------------

const spaced = (nodes) => nodes.flatMap((node, n) => (n ? [" ", node] : [node]));

export function struck(edit) {
  const { old } = compareWords(edit.original, edit.replacement);
  const out = [];
  for (const item of old) {
    const last = out[out.length - 1];
    if (last && last.kept === item.kept) last.words.push(item.word);
    else out.push({ kept: item.kept, words: [item.word] });
  }
  return spaced(out.map((run) => (run.kept ? run.words.join(" ") : el("del", {}, el("span", { class: "sr-only", text: "taken out: " }), run.words.join(" ")))));
}

export function pencilled(edit) {
  const { fresh } = compareWords(edit.original, edit.replacement);
  return spaced(fresh.map((item, n) => el("span", {
    class: `w${item.kept ? "" : " new"}${!item.kept && edit.origins?.[n] === "job" ? " job-word" : ""}`, "data-k": item.key, text: item.word,
  })));
}

export const yours = (edit) => spaced(compareWords(edit.original, edit.replacement).old.map((item) => el("span", { class: "w", "data-k": item.key, text: item.word })));
export const inked = (text) => el("span", { class: "pen-t" }, spaced(withBlanks(text, (word) => el("span", { class: "w", text: word }))));

// Text with any blank marked, one node per word when `wrap` is given.
export function withBlanks(text, wrap) {
  const out = [];
  let at = 0;
  const plain = (piece) => (wrap ? piece.split(/\s+/).filter(Boolean).map(wrap) : [piece]);
  for (const blank of blanksIn(text)) {
    out.push(...plain(text.slice(at, blank.start)), el("mark", { class: "blank" }, el("span", { class: "sr-only", text: "blank to fill: " }), blank.text));
    at = blank.end;
  }
  if (at < text.length) out.push(...plain(text.slice(at)));
  return out;
}

// -- why, and where the words came from ------------------------------------

export const because = (edit) => (edit.job_quote
  ? el("p", {}, el("b", { text: "The job says: " }), el("q", { class: "quote", text: edit.job_quote }))
  : edit.reason ? el("p", { text: edit.reason }) : "");

const SOURCES = [["resume", "From your resume"], ["answer", "From your answers"], ["job", "From the job"], ["grammar", "Just grammar"]];

export function sources(edit) {
  if (!edit.origins?.length) return "";
  const { fresh } = compareWords(edit.original, edit.replacement);
  const groups = {};
  fresh.forEach((item, n) => {
    const from = edit.origins[n];
    const word = item.word.replace(/^[("'\u201c]+|[.,;:)"'\u201d]+$/g, "");
    if (!item.kept && from && from !== "same" && word) (groups[from] ||= new Set()).add(word);
  });
  const found = SOURCES.filter(([from]) => groups[from]).map(([from, label]) => `${label}: ${[...groups[from]].join(", ")}`);
  return found.length ? el("p", { class: "from", text: `New words. ${found.join(". ")}.` }) : "";
}

// -- writing a line yourself -----------------------------------------------

let fieldCount = 0;

export function writeForm({ label = "In your own pen", value, onSave, onCancel, save = "Save my line" }) {
  const id = `own-${++fieldCount}`;
  const area = el("textarea", { id, maxlength: "2000", "aria-describedby": `${id}-note` });
  area.value = value;
  const error = el("p", { class: "err", role: "alert", hidden: true });
  const node = el("div", {}, el("label", { for: id, text: label }), area,
    el("p", { class: "hint", id: `${id}-note`, text: "What you write is ink from the first letter. Only write what is true." }), error,
    el("div", { class: "acts" },
      button(save, () => {
        const text = area.value.replace(/\s+/g, " ").trim();
        if (!text) { showError(error, "Write something, or cancel to keep your line as it was."); area.focus(); return; }
        onSave(text);
      }, "btn pen"),
      button("Cancel", onCancel)));
  return { node, focus: () => { area.focus({ preventScroll: true }); area.setSelectionRange(area.value.length, area.value.length); } };
}

// -- strengthening a line --------------------------------------------------

// Asks up to three questions, then rewrites from the answers. `onDone` gets a pencilled edit.
export function strengthenForm({ check, line, onDone, onCancel, onWrite }) {
  const request = () => ({ ...check.inputs, resume_text: check.parsed.text, line });
  const status = el("p", { role: "status", text: "Thinking of what to ask\u2026" });
  const cancel = button("Cancel", onCancel);
  const node = el("div", {}, status, el("div", { class: "acts" }, cancel));

  function failed(message, again) {
    node.replaceChildren(el("p", { class: "err", role: "alert", text: message }),
      el("div", { class: "acts" }, again, button("Write my own", onWrite), button("Cancel", onCancel)));
  }

  function ask(questions) {
    const id = `ask-${++fieldCount}`;
    const inputs = questions.map((_, n) => el("input", { type: "text", id: `${id}-${n}`, maxlength: "400", autocomplete: "off" }));
    const error = el("p", { class: "err", role: "alert", hidden: true });
    const refused = el("div", { "aria-live": "polite" });
    const go = button("Rewrite my line", () => {
      const answers = inputs.map((input) => input.value.trim());
      if (!answers.some(Boolean)) { showError(error, "Answer at least one. Skip any you are not sure of."); inputs[0].focus(); return; }
      showError(error, "");
      refused.replaceChildren();
      busy(go, "Rewriting\u2026", async () => {
        try {
          const result = await stage("strengthen", { ...request(), answers }, true);
          if (result.replacement) { onDone(result); return; }
          refused.replaceChildren(el("p", {}, el("b", { text: `We rubbed out our own rewrite. ${result.refused.title}. ` }), result.refused.detail, " Change an answer and try again, or write the line yourself."));
        } catch (problem) { showError(error, problem.message); }
      });
    }, "btn pen");
    node.replaceChildren(
      el("p", { class: "hint", text: "Only you know this. We use what you type here and what your resume says, and nothing else." }),
      ...questions.flatMap((row, n) => [el("label", { for: `${id}-${n}`, text: row.question }), inputs[n]]), error, refused,
      el("div", { class: "acts" }, go, button("Write my own", onWrite), button("Cancel", onCancel)));
    inputs[0].focus({ preventScroll: true });
    announce(`${questions.length} questions about this line. ${questions[0].question}`);
  }

  async function load() {
    try {
      const { questions } = await stage("questions", request(), true);
      if (node.isConnected) ask(questions);
    } catch (problem) { failed(problem.message, button("Try again", () => { node.replaceChildren(status, cancel); load(); }, "btn pen")); }
  }
  load();
  return { node, focus: () => cancel.focus({ preventScroll: true }) };
}

// -- "Is this true of you?" ------------------------------------------------

// A yes opens this: the person writes the line and says where it goes.
export function trueForm({ check, term, onSave, onCancel }) {
  const all = lines(check).filter((row) => row.editable);
  const rows = all.filter((row) => row.kind === "bullet");
  const id = `place-${++fieldCount}`;
  const place = el("select", { id }, rows.map((row) => {
    const text = bare(row.text);
    return el("option", { value: text, text: `${under(lines(check), row.index)}: ${text.length > 60 ? `${text.slice(0, 58)}\u2026` : text}` });
  }));
  const form = writeForm({
    label: `Where did you use ${term}? Write the line yourself`, value: "", save: "Write it in", onCancel,
    onSave: (text) => onSave(text, place.value || bare(all[all.length - 1]?.text || "")),
  });
  if (rows.length) {
    form.node.querySelector(".hint").before(el("label", { for: id, text: "Put it after" }), place);
    if (check.parsed.file_type === "pdf") {
      form.node.querySelector(".hint").after(el("p", { class: "hint", text: "A PDF has no room for a new line, so this one goes into the plain copy. A DOCX takes it in place." }));
    }
  } else {
    form.node.querySelector(".hint").after(el("p", { class: "hint", text: "Your resume has no bullet points to put this after, so it will be the last line." }));
  }
  return form;
}
