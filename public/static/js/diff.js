// Word-level diff (longest common subsequence). Inputs are single resume lines.

const tokens = (text) => text.match(/\s+|\S+/g) || [];

export function diffWords(before, after) {
  const a = tokens(before);
  const b = tokens(after);
  const width = b.length + 1;
  const table = new Uint16Array((a.length + 1) * width);
  for (let i = a.length - 1; i >= 0; i--) {
    for (let j = b.length - 1; j >= 0; j--) {
      table[i * width + j] = a[i] === b[j]
        ? table[(i + 1) * width + j + 1] + 1
        : Math.max(table[(i + 1) * width + j], table[i * width + j + 1]);
    }
  }
  const steps = [];
  const push = (type, text) => {
    const last = steps[steps.length - 1];
    if (last && last.type === type) last.text += text;
    else steps.push({ type, text });
  };
  let i = 0;
  let j = 0;
  while (i < a.length || j < b.length) {
    if (i < a.length && j < b.length && a[i] === b[j]) { push("same", a[i]); i++; j++; }
    else if (j >= b.length || (i < a.length && table[(i + 1) * width + j] >= table[i * width + j + 1])) push("del", a[i++]);
    else push("ins", b[j++]);
  }
  return tidy(steps);
}

// Join changes separated only by a space, and put each deletion before its insertion.
function tidy(steps) {
  const out = [];
  let del = "";
  let ins = "";
  const flush = () => {
    // Keep a shared trailing space outside the marks.
    const space = del && ins ? (del.match(/\s+$/) || [""])[0] : "";
    const shared = space && ins.endsWith(space) ? space : "";
    if (del) out.push({ type: "del", text: shared ? del.slice(0, -shared.length) : del });
    if (ins) out.push({ type: "ins", text: shared ? ins.slice(0, -shared.length) : ins });
    if (shared) out.push({ type: "same", text: shared });
    del = ins = "";
  };
  steps.forEach((step, index) => {
    if (step.type === "del") del += step.text;
    else if (step.type === "ins") ins += step.text;
    else if (!step.text.trim() && (del || ins) && index < steps.length - 1) { del += step.text; ins += step.text; }
    else { flush(); out.push(step); }
  });
  flush();
  return out;
}

// Split the resume into plain text and edits, in reading order.
export function segments(text, edits) {
  const placed = edits
    .map((edit) => ({ edit, start: text.indexOf(edit.original) }))
    .filter((item) => item.start >= 0)
    .sort((x, y) => x.start - y.start);
  const out = [];
  let cursor = 0;
  for (const { edit, start } of placed) {
    if (start < cursor) continue;
    if (start > cursor) out.push({ text: text.slice(cursor, start) });
    out.push({ edit });
    cursor = start + edit.original.length;
  }
  if (cursor < text.length) out.push({ text: text.slice(cursor) });
  return out;
}

export const applyAccepted = (text, edits) => segments(text, edits)
  .map((part) => (part.edit ? (part.edit.state === "accepted" ? part.edit.replacement : part.edit.original) : part.text))
  .join("");
