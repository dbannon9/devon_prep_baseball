// Sends finished and in-progress work to the server whenever there's a
// connection. In-progress copies are only a backup; a coach approves finals.

import { API_URL } from './config.js';
import { allDocs, getSetting, markSynced, setSetting } from './store.js';
import { dkSubmission, isDk } from './dk-submission.js';
import { replay, toRows } from './engine.js';
import { opponentsIn } from './opponents.js';

export const status = { state: 'idle', pending: 0, message: '' };
const listeners = new Set();
export const onStatus = fn => { listeners.add(fn); return () => listeners.delete(fn); };
function set(patch) { Object.assign(status, patch); listeners.forEach(fn => fn(status)); }

async function call(code, options = {}) {
  const res = await fetch(API_URL, {
    ...options, cache: 'no-store', signal: AbortSignal.timeout(20000),
    headers: { 'x-team-code': code, ...(options.body ? { 'content-type': 'application/json' } : {}) },
  });
  const body = await res.json().catch(() => ({}));
  if (!res.ok) throw Object.assign(new Error(body.error || `Server error (${res.status})`), { status: res.status });
  return body;
}

// Check the code and keep the roster for offline use.
export async function signIn(code) {
  await loadRoster(code);
  await setSetting('code', code);
}

async function loadRoster(code) {
  const { label, players, opponents = [] } = await call(code);
  await setSetting('roster', { players, opponents, label, fetchedAt: new Date().toISOString() });
}

// Devices set up before one code covered every team stored one per level.
export async function savedCode() {
  return (await getSetting('code')) || Object.values((await getSetting('codes')) || {})[0] || null;
}

export function submission(doc) {
  if (isDk(doc)) return dkSubmission(doc);
  const rows = { ...toRows(doc.setup, replay(doc.setup, doc.events)), opponents: opponentsIn(doc) };
  return {
    client_id: doc.id, revision: doc.rev, scorer_name: doc.scorerName || '',
    is_final: !!doc.final, document: doc, rows,
  };
}

let running = false, again = false;
export async function syncNow() {
  if (running) { again = true; return; }
  running = true;
  try {
    do {
      again = false;
      const code = await savedCode();
      const waiting = (await allDocs()).filter(d => d.rev > (d.syncedRev || 0));
      set({ pending: waiting.length, state: waiting.length ? 'sending' : 'idle', message: '' });
      for (const doc of waiting) {
        try {
          if (!code) throw Object.assign(new Error('Enter the code again in Settings.'), { status: 401 });
          await call(code, { method: 'POST', body: JSON.stringify(submission(doc)) });
          await markSynced(doc.id, doc.rev);
          set({ pending: status.pending - 1 });
        } catch (e) {
          if (!e.status) { set({ state: 'offline', message: 'Saved on this device. Will send when online.' }); return; }
          await markSynced(doc.id, null, e.message);
          set({ message: e.message });
        }
      }
      set({ state: status.pending ? 'error' : 'idle' });
    } while (again);
  } finally { running = false; }
}

let timer;
export function syncSoon() {
  clearTimeout(timer);
  timer = setTimeout(syncNow, 4000);
}

export function startSync() {
  addEventListener('online', syncNow);
  document.addEventListener('visibilitychange', () => { if (!document.hidden) syncNow(); });
  syncNow();
  refreshRoster().catch(() => {}); // offline: keep using the saved one
}

export async function refreshRoster() {
  const code = await savedCode();
  if (code) await loadRoster(code);
}
