// Scores, Keywords, Gaps, Cover letter and Interview tabs.

import { busy, copy, el, icon, save, showError } from "./dom.js";
import { exportDocument } from "./api.js";

const waiting = (text) => el("p", { class: "waiting", text });
const failed = (message, retry) => el("div", { class: "notice alert" }, el("p", { text: message }),
  el("button", { type: "button", class: "btn slim", text: "Try again", onclick: retry }));

function pendingOr(stage, label, retry) {
  if (stage?.state === "failed") return failed(stage.error, retry);
  return waiting(`${label} will appear here when this stage finishes.`);
}

// -- scores ----------------------------------------------------------------

function scoreRow({ name, value, was, why, quotes, retry }) {
  const known = typeof value === "number";
  const row = el("li", {}, el("h2", { text: name }));
  if (!known) {
    row.append(el("p", { class: "none", text: "Couldn't score this" }), el("div", { class: "why" }, el("p", { class: "soft", text: why }),
      retry ? el("button", { type: "button", class: "btn slim", text: "Try again", onclick: retry }) : ""));
    return row;
  }
  const change = typeof was === "number" && was !== value ? `was ${was}` : "out of 100";
  row.append(el("p", { class: "num" }, String(value), el("small", { text: change })));
  const fill = el("i");
  fill.style.setProperty("--value", typeof was === "number" ? was : 0);
  const bar = el("div", { class: "bar", "aria-hidden": "true" }, fill);
  if (typeof was === "number" && was !== value) {
    const mark = el("u");
    mark.style.setProperty("--was", was);
    bar.append(mark);
  }
  row.append(bar, el("div", { class: "why" }, el("p", { text: why }),
    quotes?.length ? el("ul", { class: "quotes small" }, quotes.map((quote) => el("li", { class: "quote", text: `\u201c${quote}\u201d` }))) : ""));
  requestAnimationFrame(() => requestAnimationFrame(() => fill.style.setProperty("--value", value)));
  return row;
}

export function renderScores(check, retry) {
  const { ats, score } = check.results;
  const old = check.previous || {};
  const rows = [];
  if (ats) {
    const terms = ats.keywords;
    const total = terms.matched.length + terms.missing.length;
    const weak = ats.checks.filter((item) => item.status !== "pass").map((item) => item.name.toLowerCase());
    rows.push(scoreRow({
      name: "Readable by tracking systems", value: ats.score, was: old.ats?.score,
      why: weak.length ? `Points lost on ${weak.join(", ")}. Each check is listed below.` : "All six checks below pass.",
    }), scoreRow({
      name: "Keyword coverage", value: terms.score, was: old.ats?.keywords.score,
      why: terms.score === null ? "The job description names too few recognisable skills to give a fair percentage."
        : `${terms.matched.length} of ${total} terms from the job description appear in your resume. Required and repeated terms count for more.`,
    }));
  }
  const judged = [["skills", "Skills shown"], ["experience", "Relevant experience"], ["impact", "Evidence of results"]];
  for (const [key, name] of judged) {
    const item = score?.dimensions[key];
    if (item) rows.push(scoreRow({ name, value: item.score, was: old.score?.dimensions[key].score, why: item.reason, quotes: item.evidence }));
    else if (check.stages.score?.state === "failed") {
      rows.push(scoreRow({ name, why: check.stages.score.error, retry: key === "skills" ? () => retry("score") : null }));
    }
  }
  const pending = !score && check.stages.score?.state !== "failed";
  return el("div", { class: "panel" },
    check.rescored ? el("p", { class: "notice", text: "These scores include your accepted edits." })
      : check.previous ? el("p", { class: "notice", text: "You have changed your decisions since these scores. Re-score from the Edits tab to update them." }) : "",
    rows.length ? el("ul", { class: "scores" }, rows) : pendingOr(check.stages.ats, "Scores", () => retry("ats")),
    pending ? waiting("The three judged scores are still being worked out.") : "",
    el("p", { class: "small soft", text: "The first two scores are calculated by fixed rules. The other three are a model's opinion and can vary between runs." }),
    ats ? el("section", {}, el("h2", { text: "Tracking system checks" }), el("table", { class: "checks" },
      el("thead", {}, el("tr", {}, ["Check", "Result", "What was found", "Points"].map((text) => el("th", { scope: "col", text })))),
      el("tbody", {}, ats.checks.map((item) => el("tr", {},
        el("th", { scope: "row", text: item.name }),
        el("td", {}, el("span", { class: `status ${item.status}` }, icon(item.status), { pass: "Pass", warn: "Could improve", fail: "Problem" }[item.status])),
        el("td", { text: item.detail }),
        el("td", { text: `${item.earned} of ${item.points}` })))))) : "");
}

// -- keywords --------------------------------------------------------------

export function renderKeywords(check, retry) {
  const { ats } = check.results;
  if (!ats) return pendingOr(check.stages.ats, "Keywords", () => retry("ats"));
  const { matched, missing } = ats.keywords;
  const times = (count, where) => `${count}\u00d7 in ${where}`;
  const column = (title, rows, kind, empty) => el("section", {}, el("h2", { text: `${title} (${rows.length})` }),
    rows.length ? el("ul", { class: `terms ${kind}` }, rows.map((row) => el("li", {}, el("span", {}, el("b", { text: row.term })),
      el("span", { class: "small soft", text: times(row.mentions, "job") + (row.in_resume ? `, ${times(row.in_resume, "resume")}` : "") })))) : el("p", { class: "soft", text: empty }));
  return el("div", { class: "panel" },
    el("div", { class: "halves" },
      column("In your resume", matched, "matched", "None of the job's terms were found in your resume."),
      column("Missing", missing, "missing", matched.length ? "Every term found in the job description is in your resume." : "No recognisable terms were found in the job description.")),
    el("p", { class: "notice", text: "Add a missing term only if it is true for you. If you have the skill under another name, use the job's wording." }));
}

// -- gaps ------------------------------------------------------------------

export function renderGaps(check, retry) {
  const { gaps } = check.results;
  if (!gaps) return pendingOr(check.stages.gaps, "Strengths and gaps", () => retry("gaps"));
  return el("div", { class: "panel" },
    el("p", { style: null, class: "notice", text: gaps.summary }),
    el("div", { class: "halves" },
      el("section", {}, el("h2", { text: "What already fits" }),
        gaps.strengths.length ? el("ul", { class: "facts" }, gaps.strengths.map((item) => el("li", {}, el("strong", { text: item.point }),
          el("span", { class: "quote soft", text: `\u201c${item.evidence}\u201d` })))) : el("p", { class: "soft", text: "No strengths could be tied to a line in your resume." })),
      el("section", {}, el("h2", { text: "What the job asks for that you don't show" }),
        gaps.gaps.length ? el("ul", { class: "facts" }, gaps.gaps.map((item) => el("li", {}, el("strong", { text: item.requirement }),
          el("span", { class: "small soft", text: item.importance === "required" ? "Required" : "Nice to have" }), el("span", { text: item.advice })))) : el("p", { class: "soft", text: "No gaps found against the stated requirements." }))));
}

// -- shared by the letter and interview tabs -------------------------------

function exporter(format, build, error) {
  return el("button", { type: "button", class: "btn slim", text: `Download ${format.toUpperCase()}`, onclick: (event) =>
    busy(event.currentTarget, "Preparing", async () => {
      try {
        const { blob, name } = await exportDocument({ ...build(), format });
        save(blob, name);
        showError(error, "");
      } catch (problem) { showError(error, problem.message); }
    }) });
}

// -- cover letter ----------------------------------------------------------

export function renderLetter(check, tones, { write, changed }) {
  const { letter } = check;
  const error = el("p", { class: "error-text", role: "alert", hidden: true });
  const findings = check.results.research?.findings || [];
  const picker = el("fieldset", {}, el("legend", { class: "label", text: "Tone" }), el("div", { class: "tones" },
    tones.map((tone) => el("label", {}, el("input", { type: "radio", name: "tone", value: tone, checked: tone === (check.tone || tones[0]), onchange: () => { check.tone = tone; } }), tone))));
  const start = el("button", { type: "button", class: letter ? "btn" : "btn primary", text: letter ? "Write it again" : "Write a cover letter", onclick: (event) => {
    if (check.letter?.touched && !confirm("Replace the letter, including your changes?")) return;
    busy(event.currentTarget, "Writing", async () => {
      try { await write(check.tone || tones[0]); } catch (problem) { showError(error, problem.message); }
    });
  } });
  const panel = el("div", { class: "letter-wrap" }, picker, el("div", { class: "row" }, start), error);
  if (letter) {
    const area = el("textarea", { class: "letter", "aria-label": "Cover letter", spellcheck: "true", maxlength: "12000", oninput: () => { letter.body = area.value; letter.touched = true; changed(); } });
    area.value = letter.body;
    const build = () => ({ kind: "cover-letter", text: letter.body });
    const notes = [];
    if (letter.removed) notes.push(`${letter.removed} ${letter.removed === 1 ? "sentence was" : "sentences were"} removed for using figures that are not in your resume or the job description.`);
    if (letter.check?.length) notes.push(`Check how the letter mentions ${letter.check.join(", ")}: your resume does not.`);
    panel.append(...notes.map((text) => el("p", { class: "notice small", text })), area,
      el("div", { class: "row" }, el("button", { type: "button", class: "btn slim", text: "Copy letter", onclick: (event) => copy(letter.body, event.currentTarget) }),
        exporter("docx", build, error), exporter("pdf", build, error)));
  }
  if (findings.length) {
    panel.append(el("details", {}, el("summary", { text: `Web results used as background (${findings.length})` }),
      el("ul", { class: "facts small" }, findings.map((row) => el("li", {}, el("a", { href: row.url, rel: "noopener noreferrer nofollow", target: "_blank" }, row.title, el("span", { class: "sr-only", text: " (opens in a new tab)" })), el("span", { class: "soft", text: row.snippet }))))));
  }
  return el("div", { class: "panel" }, panel);
}

// -- interview -------------------------------------------------------------

export function renderInterview(check, { write }) {
  const error = el("p", { class: "error-text", role: "alert", hidden: true });
  const { questions } = check;
  const start = el("button", { type: "button", class: questions ? "btn" : "btn primary", text: questions ? "Write new questions" : "Write interview questions", onclick: (event) =>
    busy(event.currentTarget, "Writing", async () => { try { await write(); } catch (problem) { showError(error, problem.message); } }) });
  const plain = (item) => [item.question, item.why, ...item.talking_points.map((point) => `- ${point}`)].filter(Boolean).join("\n");
  const panel = el("div", { class: "panel" }, questions ? "" : el("p", { class: "soft", text: "Likely questions for this job, with talking points drawn from your own resume." }));
  if (questions) {
    const build = () => ({ kind: "interview", questions, job_title: check.inputs.job_title });
    panel.append(el("div", { class: "row" },
      el("button", { type: "button", class: "btn slim", text: "Copy all", onclick: (event) => copy(questions.map(plain).join("\n\n"), event.currentTarget) }),
      exporter("docx", build, error), exporter("pdf", build, error)),
    el("ol", { class: "questions" }, questions.map((item) => el("li", {}, el("h2", { text: item.question }), el("p", { class: "small soft", text: item.why }),
      item.talking_points.length ? el("ul", { class: "points" }, item.talking_points.map((point) => el("li", { text: point }))) : el("p", { class: "small", text: "Prepare a real example of your own for this one." }),
      el("div", {}, el("button", { type: "button", class: "btn slim", text: "Copy", "aria-label": `Copy question: ${item.question}`, onclick: (event) => copy(plain(item), event.currentTarget) }))))));
  }
  panel.append(el("div", { class: "row" }, start), error);
  return panel;
}
