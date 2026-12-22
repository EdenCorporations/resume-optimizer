const KEY = "own-key";

// The visitor's own key, in this tab only: { key, provider, name }. The server decides whose it is.
export const sessionKey = {
  get() { try { return JSON.parse(sessionStorage.getItem(KEY)); } catch { return null; } },
  set(value) { sessionStorage.setItem(KEY, JSON.stringify(value)); },
  clear() { try { sessionStorage.removeItem(KEY); } catch { /* storage blocked */ } },
};

export class ApiError extends Error {
  constructor(message, code, retryAfter, blanks, providers) {
    super(message);
    this.providers = providers;
    this.code = code;
    this.retryAfter = retryAfter;
    this.blanks = blanks;
  }
}

async function send(path, options, useKey) {
  const headers = { ...(options.headers || {}) };
  const own = useKey && sessionKey.get();
  if (own) Object.assign(headers, { "X-Own-Key": own.key, "X-Own-Key-Provider": own.provider });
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
  throw new ApiError(error.message || fallback, error.code || `http_${response.status}`, error.retry_after, error.blanks, error.providers);
}

const json = (body) => ({ method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
const upload = (file, fields = {}) => {
  const form = new FormData();
  form.append("resume", file, file.name);
  for (const [name, value] of Object.entries(fields)) form.append(name, value);
  return { method: "POST", body: form };
};

export const post = async (path, body) => (await send(path, json(body), false)).json();
export const get = async (path) => (await send(path, {}, false)).json();
export const stage = async (name, body, needsModel) => (await send(`/api/stage/${name}`, json(body), needsModel)).json();
export const parseFile = async (file) => (await send("/api/parse", upload(file), true)).json();
export const readAsParser = async (file) => (await send("/api/reading", upload(file), false)).json();
export const compareJobs = (body) => post("/api/compare", body);

const fileName = (response, fallback) => {
  const header = response.headers.get("Content-Disposition") || "";
  const encoded = header.match(/filename\*=UTF-8''([^;]+)/i);
  if (encoded) return decodeURIComponent(encoded[1]);
  const plain = header.match(/filename="?([^";]+)"?/i);
  return plain ? plain[1] : fallback;
};

export async function generate(file, edits) {
  const response = await send("/api/generate", upload(file, { edits: JSON.stringify(edits) }), false);
  let report = { applied: edits.length, failed: [] };
  try { report = JSON.parse(response.headers.get("X-Edit-Results")) || report; } catch { /* keep the default */ }
  return { blob: await response.blob(), name: fileName(response, file.name), report };
}

export async function exportDocument(body) {
  const response = await send("/api/export", json(body), false);
  return { blob: await response.blob(), name: fileName(response, `document.${body.format}`) };
}
