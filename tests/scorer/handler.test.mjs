import assert from 'node:assert/strict';
import test from 'node:test';
import { handle, hashCode } from '../../supabase/functions/scorer/handler.js';

const saved = [];
const hash = await hashCode('ABCD-EFGH-JKMN');
const db = {
  findCode: async h => (h === hash ? { id: 1, level: 'Varsity', label: 'V' } : null),
  roster: async () => [{ id: 1 }], opponents: async () => [{ name: 'A' }],
  submit: async b => { saved.push(b); return b.revision; },
};
const body = { client_id: crypto.randomUUID(), revision: 2, document: {}, rows: { game: { date: '2027-03-01', level: 'Varsity' }, plate_appearances: [] } };
const send = (b, code = 'ABCD-EFGH-JKMN') => handle(new Request('http://x', { method: 'POST', headers: { 'x-team-code': code }, body: JSON.stringify(b) }), db);

test('no code or a wrong code gets nothing', async () => {
  assert.equal((await handle(new Request('http://x'), db)).status, 401);
  assert.equal((await send(body, 'WRONG')).status, 401);
  assert.equal(saved.length, 0);
});
test('codes ignore case and dashes', async () => {
  const res = await handle(new Request('http://x', { headers: { 'x-team-code': 'abcdefghjkmn' } }), db);
  assert.deepEqual((await res.json()).players, [{ id: 1 }]);
});
test('good submission is stored', async () => { assert.deepEqual(await (await send(body)).json(), { revision: 2 }); });
test('opposing players are returned, and checked when sent', async () => {
  const res = await handle(new Request('http://x', { headers: { 'x-team-code': 'ABCDEFGHJKMN' } }), db);
  assert.deepEqual((await res.json()).opponents, [{ name: 'A' }]);
  const rows = opponents => ({ ...body, rows: { ...body.rows, opponents } });
  assert.equal((await send(rows([{ name: 'A', num: '12' }]))).status, 200);
  for (const bad of ['x', [null], [{ num: '12' }]]) assert.equal((await send(rows(bad))).status, 400);
});
test('any team is accepted', async () => {
  for (const level of ['Junior Varsity', 'Freshman']) assert.equal((await send({ ...body, rows: { ...body.rows, game: { date: '2027-03-01', level } } })).status, 200);
});
test('unknown team or malformed data is refused', async () => {
  const n = saved.length;
  assert.equal((await send({ ...body, rows: { ...body.rows, game: { date: '2027-03-01', level: 'Other' } } })).status, 400);
  assert.equal((await send({ ...body, client_id: 'x' })).status, 400);
  assert.equal((await send({ ...body, rows: {} })).status, 400);
  assert.equal(saved.length, n);
});

const turn = { at: '2027-01-15T21:03:00Z', player_id: 4, name: 'A Hitter', bat_length: 33 };
const log = { kind: 'dk', client_id: crypto.randomUUID(), revision: 1, session: { date: '2027-01-15', ended_at: null }, turns: [turn] };
test('DK logs are checked and kept apart from games', async () => {
  const n = saved.length, logs = [];
  db.submitDk = async b => { logs.push(b); return b.revision; };
  assert.equal((await send(log)).status, 200);
  assert.equal((await send({ ...log, turns: [{ ...turn, player_id: null, bat_length: null }] })).status, 200);
  for (const bad of [{ turns: null }, { session: null }, { session: { ...log.session, date: 'x' } },
    { turns: [{ ...turn, at: 'soon' }] }, { turns: [{ ...turn, bat_length: 'x' }] }, { turns: [null] }]) {
    assert.equal((await send({ ...log, ...bad })).status, 400);
  }
  assert.equal(logs.length, 2);
  assert.equal(saved.length, n);
});
