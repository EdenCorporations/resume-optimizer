// One resume against up to three jobs. Counted by code, so it costs no model calls.

import { button, el, jobName, plural } from "./dom.js";

const WORD = { required: "Asked for", wanted: "Nice to have" };

export function comparePage(result, { choose, back }) {
  const { jobs, terms, missing_everywhere: everywhere } = result;
  const missing = terms.filter((row) => !row.in_resume);
  const table = (rows) => el("div", { class: "table-wrap", tabindex: "0", role: "region", "aria-label": "Words by job" }, el("table", { class: "grid" },
    el("thead", {}, el("tr", {}, el("th", { scope: "col", text: "Word" }), jobs.map((job) => el("th", { scope: "col", text: jobName(job) })))),
    el("tbody", {}, rows.map((row) => el("tr", {}, el("th", { scope: "row", text: row.term }), row.jobs.map((use) => el("td", { text: use ? WORD[use] : "\u2013" })))))));

  return el("div", { class: "leaves" },
    el("div", { class: "title-block" }, el("h1", { class: "sr-only", text: "Compare jobs" }), el("h2", { text: "Which job is this resume for?", tabindex: "-1" }),
      el("p", { text: "Code counted which of each job\u2019s words are already in your resume. It is not a prediction of who will call you. Pick the job you want, and we\u2019ll pencil in edits for that one." })),
    el("div", { class: "jobs" }, jobs.map((job, index) => el("section", {},
      el("h3", { text: jobName(job) }),
      el("p", {}, el("span", { class: "count", text: job.total ? `${job.found} of ${job.total}` : "0" }), el("br"), job.total ? "words already in your resume" : "words recognised. This posting names few skills."),
      job.missing_required.length ? el("p", {}, el("b", { text: "Asked for, not in your resume: " }), job.missing_required.join(", ")) : job.total ? el("p", { text: "Nothing it asks for is missing." }) : "",
      job.missing_other.length ? el("p", { class: "soft" }, el("b", { text: "Nice to have, not there: " }), job.missing_other.join(", ")) : "",
      el("div", { class: "acts" }, button("Tailor for this job", () => choose(index), "btn pen", { "aria-label": `Tailor for ${jobName(job)}` }))))),
    everywhere.length ? el("section", {}, el("h2", { text: `Missing for ${jobs.length === 2 ? "both" : "all three"}` }),
      el("p", { text: `${everywhere.join(", ")}. If ${everywhere.length === 1 ? "it is" : "any are"} true of you, writing ${everywhere.length === 1 ? "it" : "them"} in helps every time.` })) : "",
    missing.length ? el("section", {}, el("h2", { text: "Not in your resume, job by job" }), table(missing)) : "",
    el("section", {}, el("details", {}, el("summary", { text: `${plural(terms.length - missing.length, "word")} already in your resume` }), table(terms.filter((row) => row.in_resume)))),
    el("section", {}, el("div", { class: "acts" }, button("Back to the label", back))));
}
