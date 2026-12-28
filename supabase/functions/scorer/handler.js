// The only door between the scorer app and the database. It can do two things
// for a device with a valid access code: return player lists, and store a
// submission for a coach to review. `db` is injected so tests can fake it.

const LEVELS = ['Varsity', 'Junior Varsity', 'Freshman'];
const MAX_BYTES = 3_000_000;
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

const CORS = {
  'access-control-allow-origin': '*', // the access code is the gate, not the origin
  'access-control-allow-headers': 'content-type, x-team-code',
  'access-control-allow-methods': 'GET, POST, OPTIONS',
};
const reply = (status, body) => new Response(JSON.stringify(body), {
  status, headers: { ...CORS, 'content-type': 'application/json', 'cache-control': 'no-store' },
});

export async function hashCode(code) {
  const clean = code.toUpperCase().replace(/[^A-Z0-9]/g, '');
  const bytes = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(clean));
  return [...new Uint8Array(bytes)].map(b => b.toString(16).padStart(2, '0')).join('');
}

const isTime = v => typeof v === 'string' && !Number.isNaN(Date.parse(v));

// A DK hitter log: who had the bat sensor, and from when.
function badDkLog({ session, turns }) {
  if (!session || !Array.isArray(turns) || turns.length > 1000) return 'Missing data';
  if (!/^\d{4}-\d{2}-\d{2}$/.test(session.date || '')) return 'Bad date';
  if (session.ended_at !== null && !isTime(session.ended_at)) return 'Bad time';
  const ok = t => t && isTime(t.at) && (t.player_id === null || Number.isInteger(t.player_id))
    && (t.bat_length === null || (Number.isInteger(t.bat_length) && t.bat_length > 0 && t.bat_length < 50));
  return turns.every(ok) ? null : 'Bad turn';
}

function badSubmission(b) {
  if (!b || typeof b !== 'object') return 'Empty submission';
  if (!UUID.test(b.client_id || '')) return 'Bad id';
  if (!Number.isInteger(b.revision) || b.revision < 1) return 'Bad revision';
  if (b.kind === 'dk') return badDkLog(b);
  if (!b.document || !b.rows || typeof b.rows !== 'object') return 'Missing data';
  const head = b.rows.game;
  const list = b.rows.plate_appearances;
  if (!head || !Array.isArray(list)) return 'Missing data';
  if (!/^\d{4}-\d{2}-\d{2}$/.test(head.date || '')) return 'Bad date';
  if (!LEVELS.includes(head.level)) return 'Bad team';
  // Opposing players the scorer named. App versions before this don't send any.
  const named = b.rows.opponents ?? [];
  if (!Array.isArray(named) || named.length > 200 || !named.every(o => o && typeof o.name === 'string' && typeof o.num === 'string')) return 'Bad opponents';
  return null;
}

export async function handle(req, db) {
  if (req.method === 'OPTIONS') return new Response(null, { status: 204, headers: CORS });
  try {
    const given = req.headers.get('x-team-code') || '';
    const code = given ? await db.findCode(await hashCode(given)) : null;
    if (!code) return reply(401, { error: 'That code is not valid.' });

    if (req.method === 'GET') {
      // `level` is only for app versions from before one code covered every team.
      const [players, opponents] = await Promise.all([db.roster(), db.opponents()]);
      return reply(200, { level: code.level ?? 'Varsity', label: code.label, players, opponents });
    }
    if (req.method !== 'POST') return reply(405, { error: 'Not allowed' });

    const text = await req.text();
    if (text.length > MAX_BYTES) return reply(413, { error: 'Too large' });
    let body;
    try { body = JSON.parse(text); } catch { return reply(400, { error: 'Bad JSON' }); }
    const problem = badSubmission(body);
    if (problem) return reply(400, { error: problem });
    const stored = await (body.kind === 'dk' ? db.submitDk(body, code.id) : db.submit(body, code.id));
    if (stored === null) return reply(403, { error: 'This was submitted with a different code.' });
    return reply(200, { revision: stored });
  } catch (e) {
    console.error(e);
    return reply(500, { error: 'Server error. Your data is still on this device.' });
  }
}
