// What a parser reads: the file as you see it, beside the text our parser gets, in its order.

import { button, el, icon } from "./dom.js";
import { scrollTo } from "./motion.js";

const REASONS = {
  columns: "Out of order: text from another column is mixed in",
  contact: "May be skipped by some systems",
  garbled: "These characters could not be read",
  spaced: "Read as single letters, not a word",
  sideways: "Sideways on the page",
};
const PARTS = { header: "Page header", footer: "Page footer", box: "Text box", table: "Table", picture: "Picture: nothing in it can be read" };
const STATUS = { read: "tick", risk: "warn", lost: "lost", missing: "lost" };

export function parserPage(check, ctx) {
  const node = el("div", { class: "leaves" });

  function draw() {
    const { reading } = check.results;
    const state = check.stages.reading;
    const head = el("div", { class: "title-block" }, el("h2", { text: "What a parser reads" }),
      el("p", { text: "Hiring software turns your file into plain text before anyone sees it. This is our own parser\u2019s reading, in the order it reads. It isn\u2019t a copy of any named system, and others may read your file differently." }));
    if (!reading) {
      node.replaceChildren(head, el("section", {}, state?.state === "running" ? el("p", { text: "Reading your file\u2026" })
        : [state?.error ? el("p", { class: "err", text: state.error }) : "", el("div", { class: "acts" }, button("Read my file", () => ctx.retry("reading"), "btn pen"))]));
      return;
    }
    const buttons = reading.lines.map((line, n) => el("button", { type: "button", "aria-pressed": "false", onclick: () => show([n], n) }, el("span", { text: line.text })));
    const boxes = new Map();
    const planned = new Map();
    const pair = el("div", { class: "pair", "data-show": "out" });

    function show(numbers, focus) {
      const on = new Set(numbers);
      buttons.forEach((item, n) => item.setAttribute("aria-pressed", String(on.has(n))));
      planned.forEach((item, n) => item.classList.toggle("on", on.has(n)));
      boxes.forEach((item, n) => { item.hidden = !(on.has(n) || item.classList.contains("bad")); });
      if (focus === undefined && numbers.length) { scrollTo(buttons[numbers[0]]); buttons[numbers[0]].focus({ preventScroll: true }); }
    }

    const original = el("section", { class: "original" }, el("h2", { text: "Your file" }),
      reading.kind === "pdf" ? reading.pages.map((page, number) => pageView(page, number)) : [
        el("p", { class: "from", text: "Word lays out a DOCX when you open it, so this is a plan of what is in your file, not a picture of the page." }), plan()]);

    function pageView(page, number) {
      const view = el("div", { class: "view" }, page.image
        ? el("img", { src: page.image, alt: `Page ${number + 1} of your resume`, width: page.width, height: page.height })
        : el("p", { text: `Page ${number + 1} is not shown, because the pages before it filled the space we can send.` }));
      const place = (box, bad, hidden) => {
        const mark = el("div", { class: `box${bad ? " bad" : ""}`, "aria-hidden": "true" });
        mark.hidden = hidden;
        ["left", "top", "width", "height"].forEach((side, n) => { mark.style[side] = `${box[n] * 100}%`; });
        view.append(mark);
        return mark;
      };
      if (page.image) {
        reading.lines.forEach((line, n) => { if (line.page === number && line.box) boxes.set(n, place(line.box, line.flags.length > 0, line.flags.length === 0)); });
        reading.findings.filter((row) => row.box && row.page === number).forEach((row) => place(row.box, true, false));
      }
      return view;
    }

    function plan() {
      const kinds = reading.lines.length === check.parsed.kinds?.length ? check.parsed.kinds : [];
      const line = (n) => { const item = el("p", { class: `as-${kinds[n] || "body"}`, text: reading.lines[n].text }); planned.set(n, item); return item; };
      return el("div", { class: "plan" }, reading.parts.map((part) => (part.place === "body"
        ? el("div", { class: "part body" }, part.lines.map(line))
        : el("div", { class: "part" }, el("p", { class: "tag", text: PARTS[part.place] }),
          part.rows ? el("table", {}, el("tbody", {}, part.rows.map((row) => el("tr", {}, row.map((cell) => el("td", {}, cell.map(line))))))) : (part.lines || []).map(line)))));
    }

    const out = el("section", { class: "out" }, el("h2", { text: "What our parser read" }),
      buttons.length ? el("ol", { class: "read-out" }, reading.lines.map((line, n) => {
        const flag = line.flags.find((name) => REASONS[name]);
        const again = n && reading.lines[n - 1].flags.includes(flag);
        return el("li", { class: line.flags.length ? "bad" : "" }, buttons[n], flag && !again ? el("p", { class: "why", text: REASONS[flag] }) : "");
      })) : el("p", { class: "read-out", text: "Nothing at all. There is no text in this file, only a picture of it." }));

    const toggle = (value, label) => button(label, () => {
      pair.dataset.show = value;
      switcher.querySelectorAll("button").forEach((item) => item.setAttribute("aria-pressed", String(item.dataset.value === value)));
    }, "", { "aria-pressed": String(value === "out"), "data-value": value });
    const switcher = el("div", { class: "switch pair-switch", role: "group", "aria-label": "Which side to show" }, toggle("original", "Your file"), toggle("out", "Parser"));
    pair.append(original, out);

    const lost = reading.findings.filter((row) => row.level === "lost").length;
    node.replaceChildren(head,
      el("section", {}, el("h2", { text: "Your contact details" }), el("ul", { class: "contacts ruled" }, reading.contacts.map((row) => el("li", {},
        el("b", {}, icon(STATUS[row.status]), ` ${row.name}: ${{ read: "read", risk: "at risk", lost: "lost", missing: "not found" }[row.status]}`), row.value, el("span", { text: row.note }))))),
      el("section", {}, el("h2", { text: reading.findings.length ? "What got lost or could be" : "Nothing got lost" }),
        el("p", { text: `${reading.sections.length ? `Sections it recognised, in order: ${reading.sections.join(", ")}.` : "It recognised no section headings."}${reading.findings.length ? "" : " Every line came out in order."}` }),
        reading.findings.length ? el("ul", { class: "findings ruled" }, reading.findings.map((row) => el("li", {}, icon(row.level === "lost" ? "lost" : "warn"),
          el("div", {}, el("b", { text: `${row.level === "lost" ? "Lost" : "At risk"}: ${row.title[0].toLowerCase()}${row.title.slice(1)}` }), row.detail),
          row.lines.length ? button(row.lines.length === 1 ? "Show the line" : `Show ${row.lines.length} lines`, () => { toggleTo("out"); show(row.lines); }, "link", { "aria-label": `Show the lines for: ${row.title}` }) : ""))) : ""),
      switcher, pair);

    function toggleTo(value) { if (pair.dataset.show !== value) switcher.querySelector(`[data-value="${value}"]`).click(); }
    node.dataset.lost = String(lost);
  }

  draw();
  return { node, onStage(id) { if (id === "reading") draw(); }, bar: () => ctx.drawCase([]) };
}
