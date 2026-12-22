// Phones: one line fills the screen and asks for one decision. Same pencil and ink as the page.

import { announce, button, el, plural } from "./dom.js";
import { isInk, isPencil, lines, ownWords, tally, under, undo } from "./model.js";
import { because, inked, pencilled, sources, strengthenForm, writeForm, yours } from "./parts.js";
import { byPointer, inkIn, rubOut, travel, turn } from "./motion.js";

export function oneLine(check, { changed, download, page, words }) {
  const queue = () => lines(check).filter((row) => row.edit && (row.edit.kind !== "own" || row.edit.was));
  let rows = queue();
  let at = Math.max(0, rows.findIndex((row) => isPencil(row.edit)));
  let side = "ours";
  let mode = "read";  // read, write or ask
  let locked = false; // while a decision is being drawn
  const slab = el("p", { class: "slab", tabindex: "-1" });
  const node = el("div", { class: "one" });

  const edit = () => rows[at]?.edit;

  function fill() {
    const now = edit();
    slab.className = `slab${side === "ours" && isPencil(now) ? " pcl" : ""}`;
    slab.replaceChildren(...(isInk(now) ? [inked(now.replacement)] : side === "ours" && isPencil(now) ? pencilled(now) : yours(now)));
  }

  const ticks = () => el("ol", { class: "ticks", "aria-hidden": "true" }, rows.map((row, n) => el("li", {
    class: `${isInk(row.edit) ? "ink" : row.edit.state === "rejected" ? "gone" : ""}${n === at ? " at" : ""}`,
  })));

  function draw() {
    rows = queue();
    if (at >= rows.length) { drawEnd(); return; }
    const now = edit();
    const where = under(lines(check), rows[at].index);
    const back = at > 0 ? button("Back a line", () => { at -= 1; side = "ours"; mode = "read"; draw(); slab.focus({ preventScroll: true }); }, "link") : "";
    const head = el("div", { class: "where" }, el("p", { text: `Line ${at + 1} of ${rows.length}${where ? `, ${where}` : ""}` }), button("Show me the page", page, "link"));

    if (mode !== "read") {
      const done = (query) => () => { mode = "read"; draw(); (node.querySelector(query) || slab).focus({ preventScroll: true }); };
      const form = mode === "write"
        ? writeForm({
          value: isInk(now) ? now.replacement : now.original, onCancel: done("[data-do=write]"),
          onSave: (text) => {
            ownWords(now, text);
            mode = "read";
            changed();
            announce("Saved in ink.");
            next({ detail: 0 });
          },
        })
        : strengthenForm({
          check, line: now.original, onCancel: done("[data-do=ask]"), onWrite: () => { mode = "write"; draw(); },
          onDone: (result) => {
            Object.assign(now, { kind: "answers", replacement: result.replacement, origins: result.origins, job_quote: result.job_quote, reason: "Built from your answers.", question: "", state: "pending" });
            mode = "read";
            side = "ours";
            changed();
            draw();
            slab.focus({ preventScroll: true });
          },
        });
      node.replaceChildren(head, ticks(), el("div", { class: "slab write" }, mode === "ask" ? el("p", { text: now.original }) : "", form.node));
      form.focus();
      return;
    }

    const choose = (value) => button(value === "ours" ? "Suggested" : "Yours", (event) => {
      if (side === value) return;
      travel(slab, () => { side = value; fill(); }, byPointer(event));
      const pressed = event.currentTarget.parentNode;
      for (const item of pressed.children) item.setAttribute("aria-pressed", String(item === event.currentTarget));
    }, "", { "aria-pressed": String(side === value) });

    fill();
    const pencil = isPencil(now);
    node.replaceChildren(head, ticks(),
      pencil ? el("div", { class: "switch", role: "group", "aria-label": "Which version to show" }, choose("yours"), choose("ours")) : "",
      slab,
      el("div", { class: "why" }, pencil ? [because(now), sources(now), now.question ? el("p", {}, el("b", { text: "Only you know: " }), now.question) : ""]
        : el("p", { text: now.kind === "own" ? "Your own words, in ink." : isInk(now) ? "This is in ink." : "Rubbed out. Yours stays." }),
      el("div", { class: "acts" }, pencil ? button("Strengthen it", () => { mode = "ask"; draw(); }, "link", { "data-do": "ask" }) : "", back)),
      pencil ? el("div", { class: "three" },
        button("Keep mine", (event) => decide("rejected", event), "", { "data-do": "rub" }),
        button("Use this", (event) => decide("accepted", event), "pen", { "data-do": "ink" }),
        button("Write my own", () => { mode = "write"; draw(); }, "", { "data-do": "write" }))
        : el("div", { class: "three" },
          button("Undo", () => { undo(check, now); changed(); draw(); slab.focus({ preventScroll: true }); }, ""),
          button("Next line", (event) => next(event), "pen"),
          button("Write my own", () => { mode = "write"; draw(); }, "", { "data-do": "write" })));
  }

  async function next(event) {
    await turn(() => slab, () => {
      const later = rows.findIndex((row, n) => n > at && isPencil(row.edit));
      const any = rows.findIndex((row) => isPencil(row.edit));
      at = later >= 0 ? later : any >= 0 ? any : rows.length;
      side = "ours";
      draw();
    }, byPointer(event));
    if (at < rows.length) slab.focus({ preventScroll: true });
  }

  async function decide(state, event) {
    if (locked) return;
    locked = true;
    const moved = byPointer(event);
    const now = edit();
    if (state === "accepted") {
      now.state = state;
      side = "ours";
      fill();
      await inkIn(slab, moved, 480);
      announce(`Inked. ${now.replacement}`);
    } else {
      if (side === "ours") await rubOut(slab, moved);
      now.state = state;
      announce("Rubbed out. Your line stays.");
    }
    changed();
    slab.getAnimations().forEach((animation) => animation.cancel());
    await next(event);
    locked = false;
  }

  function drawEnd() {
    const { ink } = tally(check);
    const gone = check.edits.filter((item) => item.state === "rejected").length;
    const title = el("h2", { text: "That\u2019s every line", tabindex: "-1" });
    node.replaceChildren(el("div", { class: "paper" }, title,
      el("p", { text: `${plural(ink, "line")} in ink, ${gone} rubbed out. Only the ink goes into your file.` }),
      el("div", { class: "acts" },
        button("Download the ink", (event) => download(check.parsed.editable ? "file" : "docx", event.currentTarget), "btn pen"),
        button("Show me the page", page)),
      check.results.ats?.keywords.missing.some((row) => !check.words[row.term])
        ? [el("p", { text: "The job also asks for things your resume doesn\u2019t mention. Some may be true of you." }), el("div", { class: "acts" }, button("Go through the words", words))] : ""));
    title.focus({ preventScroll: true });
  }

  draw();
  return { node, focus: () => (at < rows.length ? slab : node.querySelector("h2")).focus({ preventScroll: true }) };
}
