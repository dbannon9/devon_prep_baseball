// On-device storage. Every tap is written here before anything else happens.

let opening;
function open() {
  opening ??= new Promise((resolve, reject) => {
    const req = indexedDB.open('dp-scorer', 1);
    req.onupgradeneeded = () => {
      req.result.createObjectStore('docs', { keyPath: 'id' });
      req.result.createObjectStore('settings');
    };
    req.onsuccess = () => resolve(req.result);
    req.onerror = () => reject(req.error);
  });
  return opening;
}

async function run(store, mode, fn) {
  const tx = (await open()).transaction(store, mode, { durability: 'strict' }); // on disk, not just in memory
  const req = fn(tx.objectStore(store));
  return new Promise((resolve, reject) => {
    tx.oncomplete = () => resolve(req.result);
    tx.onerror = tx.onabort = () => reject(tx.error);
  });
}

export const getDoc = id => run('docs', 'readonly', s => s.get(id));
export const allDocs = () => run('docs', 'readonly', s => s.getAll());
export const deleteDoc = id => run('docs', 'readwrite', s => s.delete(id));
export const getSetting = key => run('settings', 'readonly', s => s.get(key));
export const setSetting = (key, value) => run('settings', 'readwrite', s => s.put(value, key));

// Save an edit. The revision tells sync (and the server) which copy is newest.
export function saveDoc(doc) {
  doc.rev = (doc.rev || 0) + 1;
  doc.updatedAt = new Date().toISOString();
  return run('docs', 'readwrite', s => s.put(structuredClone(doc)));
}

// Note what the server has, without touching edits made while it was sending.
export async function markSynced(id, rev, error = null) {
  const tx = (await open()).transaction('docs', 'readwrite');
  const store = tx.objectStore('docs');
  const get = store.get(id);
  get.onsuccess = () => {
    const doc = get.result;
    if (!doc) return;
    if (rev) doc.syncedRev = Math.max(doc.syncedRev || 0, rev);
    doc.syncError = error;
    store.put(doc);
  };
  return new Promise((resolve, reject) => { tx.oncomplete = resolve; tx.onerror = () => reject(tx.error); });
}
