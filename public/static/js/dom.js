// Small DOM helpers. Text always goes in as text nodes, so model output cannot become markup.

export const $ = (id) => document.getElementById(id);

export function el(tag, props = {}, ...children) {
  const node = document.createElement(tag);
  for (const [name, value] of Object.entries(props)) {
    if (value === undefined || value === null || value === false) continue;
    if (name === "class") node.className = value;
    else if (name === "text") node.textContent = value;
    else if (name.startsWith("on")) node.addEventListener(name.slice(2), value);
    else node.setAttribute(name, value === true ? "" : value);
  }
  for (const child of children.flat(Infinity)) {
    if (child !== undefined && child !== null && child !== false && child !== "") node.append(child);
  }
  return node;
}

export const button = (text, onclick, kind = "btn", props = {}) => el("button", { type: "button", class: kind, text, onclick, ...props });

const PATHS = { tick: "M4 12.5l5 5L20 6.5", warn: "M12 5v9M12 18.5v.5", lost: "M6 6l12 12M18 6L6 18" };

export function icon(name) {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("class", "icon");
  svg.setAttribute("aria-hidden", "true");
  const path = document.createElementNS("http://www.w3.org/2000/svg", "path");
  path.setAttribute("d", PATHS[name]);
  svg.append(path);
  return svg;
}

export function announce(message) {
  const live = $("live");
  live.textContent = "";
  setTimeout(() => { live.textContent = message; }, 60);
}

export function showError(node, message) {
  node.textContent = message || "";
  node.hidden = !message;
}

export async function copy(text, target) {
  const label = target.dataset.label || (target.dataset.label = target.textContent);
  let done = true;
  try {
    await navigator.clipboard.writeText(text);
  } catch {
    const area = el("textarea", { class: "sr-only" });
    area.value = text;
    document.body.append(area);
    area.select();
    done = document.execCommand("copy");
    area.remove();
    target.focus();
  }
  target.textContent = done ? "Copied" : "Copy failed";
  announce(target.textContent);
  setTimeout(() => { target.textContent = label; }, 1800);
}

export function save(blob, name) {
  const url = URL.createObjectURL(blob);
  const link = el("a", { href: url, download: name });
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 10000);
}

export async function busy(target, label, task) {
  if (target.getAttribute("aria-disabled") === "true") return undefined;
  const before = target.textContent;
  target.setAttribute("aria-disabled", "true");
  target.textContent = label;
  try {
    return await task();
  } finally {
    target.removeAttribute("aria-disabled");
    target.textContent = before;
  }
}

export const plural = (count, one, many = `${one}s`) => `${count} ${count === 1 ? one : many}`;
export const when = (time) => new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeStyle: "short" }).format(new Date(time));
export const jobName = ({ job_title: title, company }) => title + (company ? `, ${company}` : "");
