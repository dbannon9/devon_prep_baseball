// Hitter log for sessions with one DK bat sensor. DK knows when each swing
// happened but not who swung, so this records who was up and when.
// A coach matches the two on the "DK Session Tracking" page.

import { getSetting, saveDoc, setSetting } from './store.js';
import { syncNow, syncSoon } from './sync.js';
import { button, choices, confirmSheet, field, h, pickPlayer, prettyDate, rosterPlayers, sheet, toast, today } from './ui.js';

const BAT_LENGTHS = [29, 30, 31, 32, 33, 34];
const clock = iso => new Date(iso).toLocaleTimeString([], { hour: 'numeric', minute: '2-digit', second: '2-digit' });
const inches = bat => (bat ? `${bat} in` : 'no bat size');

export function dkSummary(doc) {
  const hitters = new Set(doc.turns.map(t => t.player.key)).size;
  return { title: 'DK bat sensor', detail: `${prettyDate(doc.setup.date)} · ${hitters} ${hitters === 1 ? 'hitter' : 'hitters'}${doc.final ? ' · Finished' : ''}` };
}

export async function newDkView(root, header) {
  const [level, saved, name, last] = await Promise.all([getSetting('level'), getSetting('roster'), getSetting('scorerName'), getSetting('dk:order')]);
  const roster = rosterPlayers(saved), known = new Map(roster.map(p => [p.key, p]));
  let scorerName = name || '';
  const order = (last || []).filter(k => known.has(k)).map(k => known.get(k));

  async function start() {
    if (!scorerName.trim()) return toast('Enter your name.', true);
    if (!order.length) return toast('Add at least one hitter.', true);
    const doc = {
      id: crypto.randomUUID(), kind: 'dk', scorerName: scorerName.trim(), setup: { level, date: today() },
      order, turns: [], final: false, endedAt: null,
    };
    await setSetting('scorerName', doc.scorerName);
    await saveDoc(doc);
    location.hash = `#/dk/${doc.id}`;
  }
  function draw() {
    const swap = (i, j) => { [order[i], order[j]] = [order[j], order[i]]; draw(); };
    root.replaceChildren(header('New DK session'), h('main', { class: 'narrow form' },
      h('div', { class: 'card' }, field('Your name', h('input', { type: 'text', value: scorerName, oninput: e => { scorerName = e.target.value; } }))),
      h('div', { class: 'card' }, h('h2', {}, 'Hitting order'),
        h('p', { class: 'note' }, 'You can add hitters or go out of order during the session.'),
        h('div', { class: 'lineup' }, order.map((p, i) => h('div', { class: 'slot' }, h('b', {}, i + 1), h('span', {}, p.name),
          button('↑', () => swap(i, i - 1), '', { disabled: i === 0, 'aria-label': `Move ${p.name} up` }),
          button('↓', () => swap(i, i + 1), '', { disabled: i === order.length - 1, 'aria-label': `Move ${p.name} down` }),
          button('Remove', () => { order.splice(i, 1); draw(); }, '', { 'aria-label': `Remove ${p.name}` })))),
        button(`Add hitter ${order.length + 1}`, async () => {
          const p = await pickPlayer(`Hitter ${order.length + 1}`, roster, level, { exclude: order.map(x => x.key) });
          if (p) { order.push(p); draw(); }
        }, 'wide')),
      button('Start session', start, 'primary wide')));
  }
  draw();
}

export async function dkView(doc, root, header) {
  const roster = rosterPlayers(await getSetting('roster'));
  const bats = (await getSetting('dk:bats')) || {}; // each hitter's last bat size, kept between sessions
  let lastTap = 0;

  // One change at a time, and nothing shows on screen until it is saved.
  let queue = Promise.resolve();
  const commit = change => {
    queue = queue.then(async () => {
      const next = { ...doc, order: [...doc.order], turns: doc.turns.map(t => ({ ...t })) };
      if (change(next) === false) return;
      try { await saveDoc(next); } catch (e) { return toast(`Could not save on this device: ${e.message}`, true); }
      Object.assign(doc, next);
      setSetting('dk:order', doc.order.map(p => p.key)); // next session starts from this order
      if (root.contains(screen)) draw();
      syncSoon();
    });
    return queue;
  };

  const now = () => doc.turns.at(-1);
  const nextUp = () => {
    if (!now()) return doc.order[0];
    const next = doc.order[(doc.order.findIndex(p => p.key === now().player.key) + 1) % doc.order.length];
    return next.key === now().player.key ? null : next;
  };

  function stepIn(player) {
    const at = Date.now();
    if (at - lastTap < 1200) return; // a double tap must not skip a hitter
    if (now()?.player.key === player.key) return toast(`${player.name} is already up.`);
    lastTap = at;
    commit(d => { d.turns.push({ id: crypto.randomUUID(), at: new Date(at).toISOString(), player, bat: bats[player.key] ?? null }); });
  }
  function setBat(turn, bat) {
    bats[turn.player.key] = bat;
    setSetting('dk:bats', bats);
    return commit(d => { d.turns.find(t => t.id === turn.id).bat = bat; });
  }
  async function add(then) {
    const p = await pickPlayer('Add hitter', roster, doc.setup.level, { exclude: doc.order.map(x => x.key) });
    if (!p) return;
    await commit(d => { d.order.push(p); });
    then?.(p);
  }
  async function editTurn(turn) {
    const action = await sheet(`Up at ${clock(turn.at)}`, close => [
      h('h3', {}, 'Hitter'),
      h('div', { class: 'player-list' }, doc.order.map(p => button(p.name, () => close({ player: p }), p.key === turn.player.key ? 'on' : '', { 'aria-pressed': String(p.key === turn.player.key) }))),
      button('Someone else', () => close({ other: true }), 'wide'),
      h('h3', {}, 'Bat length'), choices(BAT_LENGTHS, turn.bat, bat => close({ bat })),
      button('Remove this turn', () => close({ remove: true }), 'wide danger'),
    ]);
    if (!action) return;
    const change = player => commit(d => { Object.assign(d.turns.find(t => t.id === turn.id), { player, bat: bats[player.key] ?? turn.bat }); });
    if (action.player) change(action.player);
    if (action.other) add(change);
    if (action.bat) setBat(turn, action.bat);
    if (action.remove && await confirmSheet(`Remove ${turn.player.name}?`, 'Swings from this turn will count for the hitter before.', 'Remove', true)) commit(d => { d.turns = d.turns.filter(t => t.id !== turn.id); });
  }
  async function finish() {
    const missing = doc.turns.filter(t => !t.bat).length;
    const text = missing ? `${missing} ${missing === 1 ? 'turn has' : 'turns have'} no bat length. You can finish anyway and fill it in later.` : 'It will be sent to your coach. You can reopen it if something needs fixing.';
    if (!await confirmSheet('Finish this session?', text, 'Finish session')) return;
    await commit(d => { d.final = true; d.endedAt = new Date().toISOString(); });
    syncNow();
  }

  const screen = h('main', { class: 'narrow dk' });
  function draw() {
    const cur = now(), next = nextUp();
    const log = h('ol', { class: 'log' }, [...doc.turns].reverse().map(t => h('li', {},
      button([h('strong', {}, t.player.name), h('small', { class: t.bat ? '' : 'bad' }, `${clock(t.at)} · ${inches(t.bat)}`)], () => editTurn(t), 'doc', { disabled: doc.final }))));
    if (doc.final) {
      screen.replaceChildren(h('div', { class: 'card' }, h('h2', {}, 'Session finished'),
        h('p', {}, 'Your coach can match it to the DK file on the DK Session Tracking page.'),
        button('Reopen', () => commit(d => { d.final = false; d.endedAt = null; }), 'wide')), log);
      return;
    }
    screen.replaceChildren(...[
      h('div', { class: 'card now-up' }, cur
        ? [h('small', {}, `Up since ${clock(cur.at)}`), h('strong', {}, cur.player.name),
          h('span', { class: cur.bat ? '' : 'bad' }, cur.bat ? `Set the DK app to ${cur.bat} in` : 'Choose the bat length'),
          choices(BAT_LENGTHS, cur.bat, v => setBat(cur, v))]
        : [h('strong', {}, 'Ready'), h('span', {}, 'Tap when the first hitter gets the sensor.')]),
      next ? button([h('small', {}, cur ? 'Next' : 'First'), h('strong', {}, next.name), h('small', {}, inches(bats[next.key]))], () => stepIn(next), 'primary wide next-up') : null,
      h('div', { class: 'undo-bar' },
        button('Undo last hitter', async () => {
          if (cur && await confirmSheet(`Undo ${cur.player.name}?`, `Removes the turn that started at ${clock(cur.at)}.`, 'Undo')) commit(d => { d.turns = d.turns.filter(t => t.id !== cur.id); });
        }, '', { disabled: !cur }),
        button('Finish', finish, '', { disabled: !cur })),
      h('h3', {}, 'Out of order? Tap who is up'),
      h('div', { class: 'player-list' }, doc.order.map(p => button(p.name, () => stepIn(p), p.key === cur?.player.key ? 'on' : '')), button('+ Add hitter', () => add())),
      h('h3', {}, 'Turns so far (tap to fix)'), log].filter(Boolean));
  }
  root.replaceChildren(header(`DK session · ${prettyDate(doc.setup.date)}`), screen);
  draw();
}
