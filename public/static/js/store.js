// Checks and named versions, in this browser's IndexedDB. Nothing here is sent anywhere.
// "checks" saves itself after every decision and keeps the last 12.
// "versions" holds only what someone chose to keep, under a name they gave it.

const NAME = "resume-optimizer";
const KEEP = 12;

let connection = null;

// One connection stays open, so a save starts at once and survives a reload straight after it.
function open() {
  connection ||= connect().catch((error) => { connection = null; throw error; });
  return connection;
}

function connect() {
  return new Promise((resolve, reject) => {
    const request = indexedDB.open(NAME, 2);
    request.onupgradeneeded = () => {
      for (const table of ["checks", "versions"]) {
        if (!request.result.objectStoreNames.contains(table)) request.result.createObjectStore(table, { keyPath: "id" });
      }
    };
    request.onsuccess = () => {
      request.result.onversionchange = () => { request.result.close(); connection = null; };
      request.result.onclose = () => { connection = null; };
      resolve(request.result);
    };
    request.onerror = () => reject(request.error);
    request.onblocked = () => reject(new Error("blocked"));
  });
}

async function run(table, mode, work) {
  const db = await open();
  return new Promise((resolve, reject) => {
    const transaction = db.transaction(table, mode);
    const request = work(transaction.objectStore(table));
    transaction.oncomplete = () => resolve(request.result);
    transaction.onerror = transaction.onabort = () => reject(transaction.error);
    transaction.commit?.();
  });
}

function shelf(table, keep) {
  const self = {
    async list() {
      try {
        const rows = await run(table, "readonly", (store) => store.getAll());
        return rows.sort((a, b) => b.savedAt - a.savedAt);
      } catch {
        return []; // private windows can block storage; the tool still works
      }
    },
    get: (id) => run(table, "readonly", (store) => store.get(id)).catch(() => undefined),
    // Resolves to false when the browser refused, so the page never claims a save that did not happen.
    async put(row) {
      try {
        await run(table, "readwrite", (store) => store.put(row));
        if (keep) for (const old of (await self.list()).slice(keep)) await self.remove(old.id);
        return true;
      } catch {
        return false;
      }
    },
    remove: (id) => run(table, "readwrite", (store) => store.delete(id)).catch(() => {}),
    clear: () => run(table, "readwrite", (store) => store.clear()).catch(() => {}),
  };
  return self;
}

export const checks = shelf("checks", KEEP);
export const versions = shelf("versions", 0);
