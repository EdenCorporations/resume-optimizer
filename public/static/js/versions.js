// Named versions, kept in this browser. Also draws the same list on the cover.

import { announce, button, el, jobName, plural, showError, when } from "./dom.js";
import { tally } from "./model.js";
import { versions } from "./store.js";

// `on` holds what each row can do: open, another (use for another job) and gone (after a delete).
export function versionList(rows, on, redraw) {
  return el("ul", { class: "ruled" }, rows.map((row) => {
    const count = tally(row);
    const name = el("div", { class: "name" }, el("b", { text: row.name }),
      el("span", { text: `${jobName(row.inputs)}. ${row.file.name}, ${count.ink} in ink, ${count.pencil} in pencil. Saved ${when(row.savedAt)}.` }));
    const item = el("li", {}, name,
      button("Open", () => on.open(row), "btn", { "aria-label": `Open ${row.name}` }),
      button("Use for another job", (event) => on.another(row, event.currentTarget), "btn", { "aria-label": `Use ${row.name} for another job` }),
      button("Rename", () => {
        const input = el("input", { type: "text", value: row.name, maxlength: "80", "aria-label": `New name for ${row.name}` });
        const done = async () => { const next = input.value.trim(); if (next && next !== row.name) await versions.put({ ...row, name: next }); await redraw(row.id); };
        const editor = el("div", { class: "name write" }, input);
        input.addEventListener("keydown", (event) => { if (event.key === "Enter") done(); if (event.key === "Escape") redraw(row.id); });
        item.replaceChildren(editor, button("Save name", done, "btn pen"), button("Cancel", () => redraw(row.id)));
        input.focus();
        input.select();
      }, "link", { "aria-label": `Rename ${row.name}` }),
      button("Delete", async () => {
        if (!confirm(`Delete \u201c${row.name}\u201d from this browser?`)) return;
        await versions.remove(row.id);
        on.gone?.(row);
        await redraw();
        announce("Version deleted.");
      }, "link", { "aria-label": `Delete ${row.name}` }));
    item.dataset.id = row.id;
    return item;
  }));
}

export function versionsPage(check, ctx) {
  const node = el("div", { class: "leaves slim" });

  async function draw(focusId) {
    const rows = await versions.list();
    const mine = rows.find((row) => row.id === check.versionId);
    const count = tally(check);
    const input = el("input", { type: "text", id: "version-name", maxlength: "80", autocomplete: "off", "aria-describedby": "version-error" });
    input.value = mine ? "" : jobName(check.inputs).slice(0, 80);
    const error = el("p", { class: "err", id: "version-error", role: "alert", hidden: true });
    const keep = async (id, name) => {
      const saved = await versions.put({ ...ctx.snapshot(), id, name, versionId: id, savedAt: Date.now() });
      if (!saved) { showError(error, "This browser would not save it. Private windows and full storage both do this. Download your file instead."); return; }
      check.versionId = id;
      ctx.saved();
      await draw(id);
      announce(`Saved as ${name}.`);
    };
    const saveNew = () => {
      const name = input.value.trim();
      if (!name) { showError(error, "Give it a name, such as the employer."); input.focus(); return; }
      if (rows.some((row) => row.name.toLowerCase() === name.toLowerCase())) { showError(error, "You already have a version with that name. Pick another."); input.focus(); return; }
      keep(crypto.randomUUID?.() || String(Date.now()), name);
    };
    input.addEventListener("keydown", (event) => { if (event.key === "Enter") saveNew(); });
    node.replaceChildren(el("div", { class: "title-block" }, el("h2", { text: "Versions" }),
      el("p", { text: "Keep a tailored resume under a name, then open it later or use it as the start for another job. Versions stay in this browser. Clearing its data deletes them." })),
    el("section", {},
      mine ? el("div", {}, el("p", {}, "You are working on ", el("b", { text: mine.name }), "."), el("div", { class: "acts" }, button("Save changes to it", () => keep(mine.id, mine.name), "btn pen"))) : "",
      el("div", { class: "fl" }, el("label", { for: "version-name", text: mine ? "Or save as a new version" : "Name this version" }), input, error),
      el("p", { class: "hint", text: `It keeps your file, ${plural(count.ink, "line")} in ink, ${count.pencil} in pencil, and your letter and notes.` }),
      el("div", { class: "acts" }, button("Save this version", saveNew, mine ? "btn" : "btn pen"), button("Use it for another job", (event) => ctx.another(check, event.currentTarget)))),
    el("section", {}, el("h2", { text: "Saved in this browser" }), rows.length
      ? versionList(rows, { open: ctx.open, another: ctx.another, gone: (row) => { if (row.id === check.versionId) delete check.versionId; } }, draw)
      : el("p", { text: "Nothing saved yet." })));
    if (focusId) node.querySelector(`[data-id="${CSS.escape(focusId)}"] button`)?.focus({ preventScroll: true });
  }

  draw();
  return { node, onStage() {}, bar: () => ctx.drawCase([]) };
}
