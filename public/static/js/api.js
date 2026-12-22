const KEY = "groq-session-key";

export const sessionKey = {
  get() { try { return sessionStorage.getItem(KEY) || ""; } catch { return ""; } },
  set(value) { sessionStorage.setItem(KEY, value); },
  clear() { try { sessionStorage.removeItem(KEY); } catch { /* storage blocked */ } },
};

export class ApiError extends Error {
  constructor(message, code, retryAfter) {
    super(message);
    this.code = code;
    this.retryAfter = retryAfter;
  }
}

async function send(path, options, useKey) {
  const headers = { ...(options.headers || {}) };
  if (useKey && sessionKey.get()) headers["X-Groq-Key"] = sessionKey.get();
  let response;
  try {
    response = await fetch(path, { ...options, headers });
  } catch {
    throw new ApiError("The connection failed. Check your network and try again.", "offline");
  }
  if (response.ok) return response;
  let error = {};
  try { error = (await response.json()).error || {}; } catch { /* not JSON, such as a platform timeout page */ }
  const fallback = response.status === 413 ? "This file is too large."
    : response.status === 504 ? "This took too long and was stopped. Try again."
      : "Something went wrong. Try again.";
  throw new ApiError(error.message || fallback, error.code || `http_${response.status}`, error.retry_after);
}

const json = (body) => ({ method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });

export const post = async (path, body) => (await send(path, json(body), false)).json();
export const get = async (path) => (await send(path, {}, false)).json();
export const stage = async (name, body, needsModel) => (await send(`/api/stage/${name}`, json(body), needsModel)).json();

export async function parseFile(file) {
  const form = new FormData();
  form.append("resume", file, file.name);
  return (await send("/api/parse", { method: "POST", body: form }, true)).json();
}

const fileName = (response, fallback) => {
  const header = response.headers.get("Content-Disposition") || "";
  const encoded = header.match(/filename\*=UTF-8''([^;]+)/i);
  if (encoded) return decodeURIComponent(encoded[1]);
  const plain = header.match(/filename="?([^";]+)"?/i);
  return plain ? plain[1] : fallback;
};

export async function generate(file, edits) {
  const form = new FormData();
  form.append("resume", file, file.name);
  form.append("edits", JSON.stringify(edits));
  const response = await send("/api/generate", { method: "POST", body: form }, false);
  let report = { applied: edits.length, failed: [] };
  try { report = JSON.parse(response.headers.get("X-Edit-Results")); } catch { /* keep the default */ }
  return { blob: await response.blob(), name: fileName(response, file.name), report };
}

export async function exportDocument(body) {
  const response = await send("/api/export", json(body), false);
  return { blob: await response.blob(), name: fileName(response, `document.${body.format}`) };
}
