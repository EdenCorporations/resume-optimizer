// Cover letter and interview pages. The same rule holds here: a draft is pencil, and only
// what you have inked can be downloaded.

import { announce, busy, button, copy, el, save, showError } from "./dom.js";
import { exportDocument } from "./api.js";
import { blanksIn, notKnown, settings } from "./model.js";
import { ownKey } from "./key.js";

function exporter(format, build, error) {
  return button(`Download ${format.toUpperCase()}`, (event) => busy(event.currentTarget, "Preparing\u2026", async () => {
    try {
      const { blob, name } = await exportDocument({ ...build(), format });
      save(blob, name);
      showError(error, "");
      announce(`Downloaded ${name}.`);
    } catch (problem) { showError(error, problem.message); }
  }));
}

// Shows a failure, and the way round it when the shared limit is the reason.
function trouble(box, problem, ctx) {
  const limited = ["busy", "unavailable", "no_key"].includes(problem.code);
  box.replaceChildren(el("p", { class: "err", role: "alert", text: problem.message }),
    limited ? el("div", {}, el("p", { text: "With a key of your own you can carry on now. Press the button again once it is in." }), ownKey({ changed: ctx.keyChanged })) : "");
}

export function letterPage(check, ctx) {
  const node = el("div", { class: "leaves slim" });

  function draw(focus) {
    const { letter } = check;
    const problem = el("div", { "aria-live": "polite" });
    const findings = check.results.research?.findings || [];
    const tone = check.tone || settings.tones[0];
    const start = button(letter ? "Write it again" : "Pencil a letter", (event) => {
      if (letter?.touched && !confirm("Replace the letter, including your changes?")) return;
      busy(event.currentTarget, "Writing\u2026", async () => {
        try {
          check.letter = { ...await ctx.model("cover-letter", { tone: check.tone || tone, research: findings, not_known: notKnown(check) }), inked: false };
          ctx.saved();
          draw(true);
          announce("A draft is ready, in pencil.");
        } catch (error) { trouble(problem, error, ctx); }
      });
    }, letter ? "btn" : "btn pen");
    const controls = el("section", {}, el("fieldset", {}, el("legend", { text: "Tone" }), el("div", { class: "tones" }, settings.tones.map((name) => el("label", {},
      el("input", { type: "radio", name: "tone", value: name, checked: name === tone, onchange: () => { check.tone = name; } }), name)))), el("div", { class: "acts" }, start), problem);
    node.replaceChildren(el("div", { class: "title-block" }, el("h2", { text: "Cover letter" }),
      el("p", { text: letter ? "Read it as if someone else wrote it, because someone else did. Change what doesn\u2019t sound like you." : "Drafted from your resume as you have inked it so far. Sentences with figures you never wrote are taken out before you see them." })), controls);
    if (letter) node.append(sheet(letter));
    if (findings.length) {
      node.append(el("section", {}, el("details", {}, el("summary", { text: `Web results used as background (${findings.length})` }),
        el("ul", { class: "ruled" }, findings.map((row) => el("li", {}, el("a", { href: row.url, rel: "noopener noreferrer nofollow", target: "_blank" }, row.title, el("span", { class: "sr-only", text: " (opens in a new tab)" })), el("p", { class: "from", text: row.snippet })))))));
    }
    if (focus) node.querySelector("textarea")?.focus({ preventScroll: true });
  }

  function sheet(letter) {
    const area = el("textarea", { class: `letter${letter.inked ? " inked" : ""}`, "aria-label": "Cover letter", spellcheck: "true", maxlength: "12000" });
    area.value = letter.body;
    const error = el("p", { class: "err", role: "alert", hidden: true });
    const blank = el("p", { class: "err" });
    const actions = el("div", { class: "acts" });
    const notes = [];
    if (letter.removed) notes.push(`${letter.removed} ${letter.removed === 1 ? "sentence was" : "sentences were"} taken out for using figures that are not in your resume or the job.`);
    if (letter.check?.length) notes.push(`Check how it mentions ${letter.check.join(", ")}. Your resume does not.`);

    function refresh() {
      const gaps = blanksIn(letter.body);
      blank.textContent = gaps.length ? `Fill in or take out ${gaps.map((gap) => `\u201c${gap.text}\u201d`).join(", ")} before you download.` : "";
      area.classList.toggle("inked", Boolean(letter.inked));
      const build = () => ({ kind: "cover-letter", text: letter.body });
      actions.replaceChildren(...(letter.inked
        ? [exporter("docx", build, error), exporter("pdf", build, error), button("Copy the letter", (event) => copy(letter.body, event.currentTarget)), button("Back to pencil", () => { letter.inked = false; ctx.saved(); refresh(); actions.querySelector("button").focus(); }, "link")]
        : [button("Ink this letter", () => {
          if (blanksIn(letter.body).length) { area.focus(); announce(blank.textContent); return; }
          letter.inked = true;
          ctx.saved();
          refresh();
          announce("Inked. You can download it now.");
          actions.querySelector("button").focus({ preventScroll: true });
        }, "btn pen"), el("span", { class: "soft", text: "Ink it when it says what you mean. Then you can download it." })]));
    }
    let timer = 0;
    area.addEventListener("input", () => {
      letter.body = area.value;
      letter.touched = true;
      clearTimeout(timer);
      timer = setTimeout(() => { ctx.saved(); refresh(); }, 400);
    });
    refresh();
    return el("section", {}, notes.map((text) => el("p", { class: "para-list", text })), el("div", { class: "paper" }, area), blank, error, actions);
  }

  draw();
  return { node, onStage(id) { if (id === "research" && !check.letter) draw(); }, bar: () => ctx.drawCase([]) };
}

export function interviewPage(check, ctx) {
  const node = el("div", { class: "leaves slim" });

  function draw(focus) {
    const { questions } = check;
    const problem = el("div", { "aria-live": "polite" });
    const error = el("p", { class: "err", role: "alert", hidden: true });
    const ruledOut = notKnown(check);
    const quotes = Object.fromEntries((check.results.ats?.keywords.missing || []).map((row) => [row.term, row.quote]));
    const start = button(questions ? "Write new questions" : "Pencil some questions", (event) => busy(event.currentTarget, "Writing\u2026", async () => {
      try {
        check.questions = (await ctx.model("interview", { not_known: ruledOut })).questions;
        ctx.saved();
        draw(true);
        announce("Interview questions are ready.");
      } catch (failure) { trouble(problem, failure, ctx); }
    }), questions ? "btn" : "btn pen");
    const plain = (item) => [item.question, item.why, ...item.talking_points.map((point) => `- ${point}`)].filter(Boolean).join("\n");
    const build = () => ({ kind: "interview", questions, job_title: check.inputs.job_title });
    node.replaceChildren(el("div", { class: "title-block" }, el("h2", { text: "Interview", tabindex: "-1" }),
      el("p", { text: "Likely questions for this job, with points drawn from your own resume. These are notes for you, so they never go into your file." })));
    if (ruledOut.length) {
      node.append(el("section", {}, el("h2", { text: "Be ready if they ask" }), el("p", { text: "You said these are not true of you, and the job names them. Say so plainly, then name the nearest thing you have done." }),
        el("ul", { class: "ruled" }, ruledOut.map((term) => el("li", {}, el("b", { text: term }), quotes[term] ? ["The job says: ", el("q", { class: "quote", text: quotes[term] })] : "")))));
    }
    if (questions) {
      node.append(el("section", {}, el("ol", { class: "questions ruled" }, questions.map((item) => el("li", {}, el("h3", { text: item.question }), el("p", { class: "from", text: item.why }),
        item.talking_points.length ? el("ul", { class: "points" }, item.talking_points.map((point) => el("li", { text: point }))) : el("p", { text: "Prepare a real example of your own for this one." })))),
      el("div", { class: "acts" }, exporter("docx", build, error), exporter("pdf", build, error), button("Copy all", (event) => copy(questions.map(plain).join("\n\n"), event.currentTarget))), error));
    }
    node.append(el("section", {}, el("div", { class: "acts" }, start), problem));
    if (focus) node.querySelector("h2").focus({ preventScroll: true });
  }

  draw();
  return { node, onStage() {}, bar: () => ctx.drawCase([]) };
}
