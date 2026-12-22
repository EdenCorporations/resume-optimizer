// Past checks, in this browser's IndexedDB. Nothing here is sent anywhere.

const NAME = "resume-optimizer";
const TABLE = "checks";
const KEEP = 12;

function open() {
  return new Promise((resolve, reject) => {
    const request = indexedDB.open(NAME, 1);
    request.onupgradeneeded = () => request.result.createObjectStore(TABLE, { keyPath: "id" });
    request.onsuccess = () => resolve(request.result);
    request.onerror = () => reject(request.error);
  });
}

async function run(mode, work) {
  const db = await open();
  try {
    return await new Promise((resolve, reject) => {
      const transaction = db.transaction(TABLE, mode);
      const request = work(transaction.objectStore(TABLE));
      transaction.oncomplete = () => resolve(request.result);
      transaction.onerror = transaction.onabort = () => reject(transaction.error);
    });
  } finally {
    db.close();
  }
}

export async function list() {
  try {
    const rows = await run("readonly", (table) => table.getAll());
    return rows.sort((a, b) => b.savedAt - a.savedAt);
  } catch {
    return []; // private windows can block storage; the tool still works
  }
}

export async function put(check) {
  try {
    await run("readwrite", (table) => table.put(check));
    for (const old of (await list()).slice(KEEP)) await remove(old.id);
  } catch { /* storage full or blocked */ }
}

export const remove = (id) => run("readwrite", (table) => table.delete(id)).catch(() => {});
export const clear = () => run("readwrite", (table) => table.clear());
