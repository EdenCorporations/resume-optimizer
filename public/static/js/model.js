// The resume as lines, the edits on them, and what ends up in the file.
//
// An edit: { id, kind, original, replacement, state, ... }
//   kind   "suggested" (ours), "answers" (ours, from what they told us), "own" (their words),
//          "added" (a new line of theirs; `original` is the line it follows)
//   state  "pending" is pencil, "accepted" is ink, "rejected" is rubbed out

import { $ } from "./dom.js";

export const settings = JSON.parse($("data")?.textContent || "{}");
const blankPatterns = (settings.blanks || []).map(([source, flags]) => new RegExp(source, flags + "g"));

export const bare = (line) => line.replace(/^\u2022\s*/, "").trim();
const kindOf = (line) => (line.startsWith("\u2022") ? "bullet" : "body");

// Blanks such as "X%". The server refuses an export with the same patterns.
export function blanksIn(text) {
  const found = [];
  for (const pattern of blankPatterns) {
    for (const match of text.matchAll(pattern)) {
      const start = match.index;
      const end = start + match[0].length;
      if (match[0].trim() && !found.some((other) => start < other.end && end > other.start)) found.push({ start, end, text: match[0].trim() });
    }
  }
  return found.sort((a, b) => a.start - b.start);
}

export function lines(check) {
  const { text, kinds } = check.parsed;
  const out = [];
  let start = 0;
  text.split("\n").forEach((line, index) => {
    const own = start + line.indexOf(bare(line));
    out.push({
      index, text: line, start, kind: kinds?.[index] || kindOf(line), edit: null, added: [],
      // The file editor changes the first match, so a repeated line cannot be edited safely.
      editable: bare(line).length > 3 && text.indexOf(bare(line)) === own,
    });
    start += line.length + 1;
  });
  for (const edit of check.edits) {
    if (edit.kind === "added") {
      out.find((row) => bare(row.text) === edit.original)?.added.push(edit);
      continue;
    }
    const at = text.indexOf(edit.original);
    const row = at < 0 ? null : out.find((item) => at >= item.start && at < item.start + item.text.length + 1);
    if (row && !row.edit) {
      row.edit = edit;
      row.before = row.text.slice(0, at - row.start);
      row.after = row.text.slice(at - row.start + edit.original.length);
    }
  }
  return out;
}

export const isInk = (edit) => edit.state === "accepted";
export const isPencil = (edit) => edit.state === "pending";

export const lineText = (row) => (row.edit && isInk(row.edit) ? row.before + row.edit.replacement + row.after : row.text);

export const finalText = (check) => lines(check)
  .flatMap((row) => [lineText(row), ...row.added.filter(isInk).map((edit) => `\u2022 ${edit.replacement}`)])
  .join("\n");

// Lines that would leave a gap in the finished file.
export const blankLines = (check) => lines(check).flatMap((row) => [
  { row, text: lineText(row) }, ...row.added.filter(isInk).map((edit) => ({ row, edit, text: edit.replacement })),
]).map((item) => ({ ...item, blanks: blanksIn(item.text) })).filter((item) => item.blanks.length);

export const tally = (check) => ({
  pencil: check.edits.filter(isPencil).length,
  ink: check.edits.filter(isInk).length,
});

// What became of the suggestions. A step that failed, was refused or found nothing is never
// described as "nothing left to decide": each has its own words and, where it helps, a way to ask again.
export function outcome(check) {
  const step = check.stages?.suggestions;
  if (!step || step.state === "running") {
    if (!step?.until) return { kind: "running", text: "Reading and marking. You can read along." };
    return { kind: "waiting", text: step.why === "rate_limited" ? "The suggestions are waiting: too many requests came from this connection. They try again by themselves."
      : "The suggestions are waiting for the limit to clear. They try again by themselves." };
  }
  if (step.state === "failed") {
    const why = { busy: "the limit is reached", rate_limited: "too many requests came from this connection", interrupted: "the page was closed too soon", offline: "the connection failed" }[step.code];
    return { kind: "failed", text: why ? `No suggestions yet: ${why}.` : "The suggestions step failed, so there are none to show.", again: "Try again" };
  }
  if (check.edits.some(isPencil)) return { kind: "open", text: "Pencil stays out of your file." };
  if (check.edits.some((edit) => edit.kind === "suggested" || edit.kind === "answers" || edit.was)) return { kind: "decided", text: "Nothing left to decide." };
  const refused = check.rejected?.length || 0;
  if (refused) return { kind: "refused", text: `${refused === 1 ? "The one suggestion" : `All ${refused} suggestions`} failed our honesty check, so there is nothing to show.`, again: "Ask again" };
  if (check.results.suggestions?.suggestions.length) return { kind: "taken", text: "The suggestions were all for lines you have already changed.", again: "Ask again" };
  return { kind: "none", text: "The model suggested no changes to this resume.", again: "Ask again" };
}

// "1 in ink, 6 in pencil", or what went wrong, for lists of saved checks.
export function summary(check) {
  const { pencil, ink } = tally(check);
  const { kind, text } = outcome(check);
  return ["open", "decided"].includes(kind) ? `${ink} in ink, ${pencil} in pencil.` : `${ink ? `${ink} in ink. ` : ""}${text}`;
}

export const exportEdits = (check) => check.edits.filter(isInk).map(({ id, kind, original, replacement }) => ({
  id, original, replacement, insert: kind === "added",
}));

export const notKnown = (check) => Object.entries(check.words).filter(([, word]) => word.answer === "no").map(([term]) => term);

export const nextId = (check, letter) => `${letter}${1 + Math.max(0, ...check.edits.filter((edit) => edit.id[0] === letter).map((edit) => Number(edit.id.slice(1)) || 0))}`;

// Their own words go straight to ink. The pencilled version is kept, so undo can bring it back.
export function ownWords(edit, text) {
  if (!edit.was && edit.kind !== "own") edit.was = { kind: edit.kind, replacement: edit.replacement, origins: edit.origins };
  Object.assign(edit, { kind: "own", replacement: text, origins: null, state: "accepted" });
}

export function undo(check, edit) {
  if (edit.was) {
    Object.assign(edit, edit.was, { state: "pending" });
    delete edit.was;
  } else if (edit.kind === "own") check.edits = check.edits.filter((item) => item !== edit);
  else edit.state = "pending";
}

// The heading and role a line sits under, for "Line 2 of 7, Northgate".
export function under(rows, index) {
  for (let n = index; n >= 0; n--) if (rows[n].kind === "role") return rows[n].text.split(/\t| {2,}/)[0].trim();
  for (let n = index; n >= 0; n--) if (rows[n].kind === "heading") return rows[n].text.trim();
  return "";
}

// Fills in anything an older saved check does not have.
export function revive(saved) {
  return {
    words: {}, letter: null, questions: null, rejected: [], ...saved,
    inputs: { student: false, company: "", ...saved.inputs },
    edits: (saved.edits || []).map((edit) => ({ kind: edit.edited ? "own" : "suggested", ...edit })),
  };
}
