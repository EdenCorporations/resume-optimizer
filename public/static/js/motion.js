// The motion plan from DESIGN.md. Everything runs through the Web Animations API on transform,
// opacity and clip-path. Keyboard actions and reduced motion skip all of it, so callers pass
// `moved` (true only for a pointer) and nothing ever waits on an animation that is not running.

import { $ } from "./dom.js";

const calm = matchMedia("(prefers-reduced-motion: reduce)");
const OUT = "cubic-bezier(0.23, 1, 0.32, 1)";
const ACROSS = "cubic-bezier(0.77, 0, 0.175, 1)";
export const still = (moved) => calm.matches || !moved;
export const byPointer = (event) => event.detail > 0;

// The cover opens once per check: it takes you from the form to the work.
export function openCover(title) {
  if (calm.matches) return;
  const lid = $("lid");
  $("lid-title").textContent = title;
  lid.hidden = false;
  const swing = lid.animate(
    [{ transform: "perspective(2200px) rotateY(0deg)" }, { transform: "perspective(2200px) rotateY(-96deg)" }],
    { duration: 760, easing: "cubic-bezier(0.6, 0, 0.2, 1)", fill: "forwards" },
  );
  swing.finished.catch(() => {}).then(() => { lid.hidden = true; swing.cancel(); });
}

// Suggestions have passed the check: they appear word by word, line after line.
export function pencilIn(rows) {
  if (calm.matches) return;
  rows.forEach((row, line) => {
    row.querySelectorAll(".pcl .w").forEach((word, n) => word.animate([{ opacity: 0 }, { opacity: 1 }], { duration: 120, delay: line * 110 + n * 26, fill: "backwards" }));
    row.querySelector(".note")?.animate([{ opacity: 0 }, { opacity: 1 }], { duration: 220, delay: line * 110 + 200, fill: "backwards" });
  });
}

// Ink writes over a line from left to right. `limit` caps the whole line.
export function inkIn(node, moved, limit = Infinity) {
  if (still(moved)) return Promise.resolve();
  const words = [...node.querySelectorAll(".pen-t .w")];
  const spans = words.map((word) => 60 + word.textContent.length * 9);
  const total = spans.reduce((sum, span) => sum + span * 0.62, 0);
  const pace = Math.min(1, limit / Math.max(total, 1));
  let at = 0;
  let last = null;
  words.forEach((word, n) => {
    last = word.animate([{ clipPath: "inset(-10% 100% -10% 0)" }, { clipPath: "inset(-10% -4% -10% 0)" }],
      { duration: spans[n] * pace, delay: at, easing: "linear", fill: "backwards" });
    at += spans[n] * pace * 0.62;
  });
  return last ? last.finished.catch(() => {}) : Promise.resolve();
}

// Three short strokes of the rubber.
export function rubOut(node, moved) {
  const pencil = node?.matches(".pcl") ? node : node?.querySelector(".pcl");
  if (still(moved) || !pencil) return Promise.resolve();
  return pencil.animate([
    { opacity: 1, transform: "none", clipPath: "inset(0 0 0 0)" },
    { transform: "translateX(-3px)", clipPath: "inset(0 30% 0 0)", offset: 0.3 },
    { transform: "translateX(3px)", clipPath: "inset(0 45% 0 0)", offset: 0.5 },
    { transform: "translateX(-2px)", clipPath: "inset(0 80% 0 0)", offset: 0.8 },
    { opacity: 0.3, transform: "none", clipPath: "inset(0 100% 0 0)" },
  ], { duration: 300, easing: "linear", fill: "forwards" }).finished.catch(() => {});
}

// Words that both versions share travel to their new place; the others leave or arrive.
export function travel(box, draw, moved) {
  if (still(moved)) { draw(); return; }
  const was = new Map([...box.querySelectorAll(".w:not(.ghost)")].map((word) => [word.dataset.k, { word, spot: word.getBoundingClientRect() }]));
  const frame = box.getBoundingClientRect();
  draw();
  const now = [...box.querySelectorAll(".w")].map((word) => [word, word.getBoundingClientRect()]);
  let arriving = 0;
  for (const [word, spot] of now) {
    const from = was.get(word.dataset.k);
    if (from) {
      was.delete(word.dataset.k);
      const x = from.spot.left - spot.left;
      const y = from.spot.top - spot.top;
      if (Math.abs(x) + Math.abs(y) > 0.5) word.animate([{ transform: `translate(${x}px, ${y}px)` }, { transform: "none" }], { duration: 460, easing: ACROSS });
    } else {
      word.animate([{ opacity: 0, transform: "translateY(0.3em)" }, { opacity: 1, transform: "none" }], { duration: 260, delay: 260 + 30 * arriving++, easing: OUT, fill: "backwards" });
    }
  }
  for (const { word, spot } of was.values()) {
    word.classList.add("ghost");
    word.style.left = `${spot.left - frame.left}px`;
    word.style.top = `${spot.top - frame.top}px`;
    word.setAttribute("aria-hidden", "true");
    box.append(word);
    word.animate([{ opacity: 1, transform: "none" }, { opacity: 0, transform: "translateY(0.35em)" }], { duration: 180, easing: OUT, fill: "forwards" })
      .finished.catch(() => {}).then(() => word.remove());
  }
}

// One line leaves upwards and the next comes up after it.
export async function turn(node, swap, moved) {
  if (still(moved)) { swap(); return; }
  const leaving = node().animate([{ opacity: 1, transform: "none" }, { opacity: 0, transform: "translateY(-24px)" }], { duration: 150, easing: OUT, fill: "forwards" });
  await leaving.finished.catch(() => {});
  swap();
  leaving.cancel(); // the same element shows the next line, so it must not stay hidden
  node()?.animate([{ opacity: 0, transform: "translateY(32px)" }, { opacity: 1, transform: "none" }], { duration: 260, easing: OUT });
}

export const scrollTo = (node, block = "center") => node?.scrollIntoView({ block, behavior: calm.matches ? "auto" : "smooth" });
