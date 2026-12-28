// Live game scoring screen. `past` is what's known from other games: { saved, docs }.

import {
  BASE_NAME, CONTACTS, FIELDERS, OUT_REASONS, PLAY_RESULTS, RUNNER_REASONS,
  batterOf, battingSide, checkPlay, defaultPlay, gameOverHint, inningLabel, pitcherOf, playerName, replay,
} from './engine.js';
import { knownOpponents } from './opponents.js';
import { saveDoc } from './store.js';
import { syncSoon, syncNow } from './sync.js';
import { button, choices, confirmSheet, h, pickOpponent, pickPlayer, sheet, toast } from './ui.js';

export function gameView(doc, roster, past, root, header) {
  let state = replay(doc.setup, doc.events);
  let hintDismissed = null;

  async function commit(events, redo) {
    let next;
    try { next = replay(doc.setup, events); } catch (e) { toast(e.message, true); return false; }
    const old = [doc.events, doc.redo, doc.final];
    doc.events = events; doc.redo = redo; doc.final = next.final;
    try { await saveDoc(doc); } catch (e) {
      [doc.events, doc.redo, doc.final] = old;
      toast(`Could not save on this device: ${e.message}`, true);
      return false;
    }
    state = next; draw(); syncSoon();
    return true;
  }
  // Taps are applied one at a time so two quick ones can't overwrite each other.
  let queue = Promise.resolve();
  const later = fn => { queue = queue.then(fn, fn); return queue; };
  const add = e => later(() => commit([...doc.events, { ...e, at: Date.now() }], []));
  const undo = () => later(() => doc.events.length && commit(doc.events.slice(0, -1), [...(doc.redo || []), doc.events.at(-1)]));
  const redo = () => later(() => doc.redo?.length && commit([...doc.events, doc.redo.at(-1)], doc.redo.slice(0, -1)));

  const teamName = side => (side === 'devon' ? 'Devon Prep' : doc.setup.opponent);
  const fielding = () => (battingSide(state) === 'devon' ? 'opp' : 'devon');

  async function inPlay() {
    let play = null;
    const e = await sheet('Ball in play', (close, redraw) => {
      const pick = r => { const keep = play; play = defaultPlay(state, r); if (keep) play.fielder = keep.fielder; redraw(); };
      const names = Object.keys(PLAY_RESULTS);
      const group = (label, list) => [h('h3', {}, label), choices(list, play?.result, pick, { cls: 'grid' })];
      const parts = [group('Hit', names.slice(0, 4)), group('Out', names.slice(4, 8)), group('Other', names.slice(8))];
      if (!play) return parts;
      const mover = (label, value, from, set) => h('div', { class: 'mover' }, h('span', {}, label),
        choices([[0, 'Out'], ...[1, 2, 3, 4].filter(b => b >= from).map(b => [b, b === 4 ? 'Scores' : BASE_NAME[b]])], value, v => { set(v); redraw(); }));
      const problem = checkPlay(state, play);
      // Spelled out next to Save, since the runner controls can be scrolled out of view.
      const place = to => (to === 0 ? 'out' : to === 4 ? 'scores' : `on ${BASE_NAME[to]}`);
      const outcome = () => [...[3, 2, 1].filter(b => state.bases[b]).map(b => `${playerName(state.bases[b])} ${place(play.moves[b])}`), `${playerName(batterOf(state))} ${place(play.batterTo)}`].join(', ');
      parts.push(h('h3', {}, 'How was it hit?'), choices(CONTACTS, play.contact, v => { play.contact = v; redraw(); }, { clear: true, cls: 'grid' }),
        h('h3', {}, play.result === 'Error' ? 'Who made the error?' : 'Fielder'), choices(Object.keys(FIELDERS), play.fielder, v => { play.fielder = v; redraw(); }, { clear: true, cls: 'nine' }),
        h('h3', {}, 'Where did everyone end up?'),
        [3, 2, 1].filter(b => state.bases[b]).map(b => mover(playerName(state.bases[b]), play.moves[b], b, v => { play.moves[b] = v; })),
        mover(`${playerName(batterOf(state))} (batter)`, play.batterTo, 1, v => { play.batterTo = v; }),
        h('div', { class: 'sticky' }, h('p', { class: problem ? 'problem' : 'outcome' }, problem || outcome()),
          button('Save play', () => close(play), 'primary wide', { disabled: !!problem })));
      return parts;
    });
    if (e) add(e);
  }

  async function runnerSheet(base) {
    const runner = state.bases[base];
    if (!runner || state.final) return;
    let to = null;
    const e = await sheet(playerName(runner), (close, redraw) => [
      h('h3', {}, 'Runner on ' + BASE_NAME[base]),
      choices([...[1, 2, 3, 4].filter(b => b > base).map(b => [b, b === 4 ? 'Scores' : `To ${BASE_NAME[b]}`]), [0, 'Out']], to, v => { to = v; redraw(); }, { cls: 'grid' }),
      to === null ? null : [h('h3', {}, 'How?'), h('div', { class: 'choices grid' }, Object.keys(to === 0 ? OUT_REASONS : RUNNER_REASONS).map(r => button(r[0].toUpperCase() + r.slice(1), () => close({ t: 'runner', from: base, to, reason: r }))))],
      h('h3', {}, 'Replace runner'),
      h('div', { class: 'choices' }, button('Pinch runner', () => close('pinch')), button('Courtesy runner', () => close('courtesy'))),
    ]);
    if (e === 'pinch' || e === 'courtesy') {
      const player = await newPlayer(battingSide(state), 'New runner');
      if (player) add({ t: 'pinchRun', base, player, courtesy: e === 'courtesy' });
    } else if (e) add(e);
  }

  // Opponents seen before, including earlier in this game.
  const seen = () => knownOpponents(doc.setup.opponent, doc.setup.level, past.saved, [doc, ...past.docs.filter(d => d.id !== doc.id)]);
  const isIn = (p, players) => players.some(x => x.realName === p.name && (x.num || '') === p.num);
  const newPlayer = (side, title, { exclude = [], throws } = {}) => (side === 'opp'
    ? pickOpponent(title, seen().filter(p => !isIn(p, exclude)), { throws })
    : pickPlayer(title, roster, doc.setup.level, { exclude: exclude.map(p => p.key) }));

  async function changePitcher(side = fielding()) {
    const player = await newPlayer(side, `New pitcher for ${teamName(side)}`, { throws: true });
    if (player) add({ t: 'pitcher', side, player });
  }

  async function editOpponent(p, throws = false) {
    const others = throws ? [] : state.lineup.opp.filter(x => x.key !== p.key);
    const got = await pickOpponent(playerName(p), seen().filter(x => !isIn(x, others)), { was: p, throws });
    if (!got) return;
    const { key, id, ...patch } = got;
    await add({ t: 'info', key: p.key, patch });
  }

  async function lineupSheet(side) {
    const act = await sheet(`${teamName(side)} lineup`, close => [
      h('div', { class: 'lineup' }, state.lineup[side].map((p, i) => h('div', { class: `slot${i === state.order[side] ? ' up' : ''}` },
        h('b', {}, i + 1), h('span', {}, playerName(p)),
        side === 'opp' ? button('Edit', () => close(async () => { await editOpponent(p); lineupSheet(side); })) : null,
        button('Sub', () => close(async () => {
          const player = await newPlayer(side, `Batting ${i + 1}`, { exclude: state.lineup[side] });
          if (player) add({ t: 'sub', side, slot: i, player });
        })),
        button('Remove', () => close(() => add({ t: 'dropBatter', side, slot: i }))),
        side === battingSide(state) && i !== state.order[side] ? button('Now up', () => close(() => add({ t: 'setBatter', slot: i }))) : null))),
      button('Add batter to the end', () => close(async () => {
        const player = await newPlayer(side, `Batting ${state.lineup[side].length + 1}`, { exclude: state.lineup[side] });
        if (player) add({ t: 'addBatter', side, player });
      }), 'wide'),
      button('Change pitcher', () => close(() => changePitcher(side)), 'wide'),
    ]);
    act?.();
  }

  async function morePitches() {
    const two = state.strikes === 2;
    const e = await sheet('More', close => [
      h('h3', {}, 'Pitch'),
      h('div', { class: 'choices grid' },
        button('Hit by pitch', () => close({ t: 'hbp' })), button('Foul tip', () => close({ t: 'pitch', r: 'foul_tip' })), button('Foul bunt', () => close({ t: 'pitch', r: 'foul_bunt' })),
        button('Dropped 3rd, safe (swinging)', () => close({ t: 'pitch', r: 'swinging_strike', reached: true }), '', { disabled: !two }),
        button('Dropped 3rd, safe (looking)', () => close({ t: 'pitch', r: 'called_strike', reached: true }), '', { disabled: !two })),
      h('h3', {}, 'No pitch'),
      h('div', { class: 'choices grid' },
        button('Intentional walk', () => close({ t: 'award', result: 'Intentional Walk' })),
        button("Catcher's interference", () => close({ t: 'award', result: "Catcher's Interference" }))),
      h('h3', {}, 'Game'),
      h('div', { class: 'choices grid' },
        button('End half inning early', () => close('half')), button('End game', () => close('end'), 'danger')),
    ]);
    if (e === 'half') { if (await confirmSheet('End this half inning?', 'Use this for a run limit or a time limit. You can undo it.', 'End half inning')) add({ t: 'endHalf' }); }
    else if (e === 'end') endGame();
    else if (e) add(e);
  }

  async function endGame() {
    const ok = await confirmSheet('End the game?', `Final score: Devon Prep ${state.score.devon}, ${doc.setup.opponent} ${state.score.opp}. It will be sent to your coach for approval when this device is online.`, 'End game');
    if (ok && await add({ t: 'endGame' })) syncNow();
  }

  function scoreboard() {
    const played = Math.max(state.lineScore.devon.length, state.lineScore.opp.length);
    const n = Math.max(7, state.final ? played : state.inning), sides = doc.setup.isHome ? ['opp', 'devon'] : ['devon', 'opp'];
    return h('div', { class: 'linescore' }, h('table', {},
      h('tr', {}, h('th', {}), Array.from({ length: n }, (_, i) => h('th', { class: i + 1 === state.inning && !state.final ? 'now' : '' }, i + 1)), ['R', 'H', 'E'].map(x => h('th', { class: 'tot' }, x))),
      sides.map(side => h('tr', { class: side === battingSide(state) && !state.final ? 'batting' : '' }, h('th', {}, teamName(side)),
        Array.from({ length: n }, (_, i) => h('td', {}, state.lineScore[side][i] ?? '')),
        [state.score, state.hits, state.errors].map(x => h('td', { class: 'tot' }, x[side]))))));
  }

  function diamond() {
    const spots = { 1: [150, 92], 2: [100, 42], 3: [50, 92] };
    return h('svg', { viewBox: '0 0 200 172', class: 'diamond', role: 'group', 'aria-label': 'Bases' },
      h('path', { d: 'M100 142 L150 92 L100 42 L50 92 Z', class: 'paths' }),
      h('path', { d: 'M94 136 h12 v7 l-6 6 l-6 -6 z', class: 'plate' }),
      [2, 1, 3].map(b => {
        const [x, y] = spots[b], p = state.bases[b];
        const words = p ? playerName(p).split(' ') : [];
        return h('g', { class: `base${p ? ' on' : ''}`, onclick: () => runnerSheet(b), role: p ? 'button' : null, tabindex: p ? 0 : null, 'aria-label': p ? `${playerName(p)} on ${BASE_NAME[b]}` : null,
          onkeydown: ev => { if (ev.key === 'Enter') runnerSheet(b); } },
        h('circle', { cx: x, cy: y, r: 24, class: 'hit' }),
        h('rect', { x: x - 11, y: y - 11, width: 22, height: 22, transform: `rotate(45 ${x} ${y})` }),
        p ? h('text', { x, y: b === 2 ? y - 20 : y + 30, 'text-anchor': 'middle' }, words.at(-1).slice(0, 11)) : null);
      }));
  }

  const dots = (label, n, max) => h('div', { class: 'dots', 'aria-label': `${n} ${label}` }, h('span', {}, label), Array.from({ length: max }, (_, i) => h('i', { class: i < n ? 'full' : '' })));

  function log() {
    const items = [];
    if (state.cur) items.push(h('li', { class: 'live' }, h('b', {}, `${playerName(batterOf(state))} at bat`), h('span', {}, state.cur.events.map(e => e.description).join(', '))));
    let last = state.cur ? state.cur.inning : null;
    if (last) items.unshift(h('li', { class: 'inning' }, last));
    for (const pa of [...state.pas].reverse()) {
      if (pa.inning !== last) { last = pa.inning; items.push(h('li', { class: 'inning' }, last)); }
      items.push(h('li', {}, h('b', {}, pa.result), h('span', {}, pa.description), h('small', {}, pa.events.map(e => e.description).filter(d => d !== pa.description).join(', '))));
    }
    return h('ol', { class: 'log' }, items.length ? items : h('li', {}, 'Plays will show up here.'));
  }

  function draw() {
    const batter = batterOf(state), pitcher = pitcherOf(state), side = battingSide(state), off = fielding();
    const hint = gameOverHint(state), pos = doc.events.length;
    const person = (role, p, detail, onclick) => button([h('small', {}, role), h('strong', {}, playerName(p)), h('span', {}, detail)], onclick, 'person');
    const pitch = (label, r, cls) => button(label, () => add({ t: 'pitch', r }), `pitch ${cls}`);
    const undoBar = h('div', { class: 'undo-bar' },
      button('Undo', undo, '', { disabled: !doc.events.length }), button('Redo', redo, '', { disabled: !doc.redo?.length }),
      button('Lineups', async () => {
        const s = await sheet('Lineups', close => [button('Devon Prep', () => close('devon'), 'wide'), button(doc.setup.opponent, () => close('opp'), 'wide')]);
        if (s) lineupSheet(s);
      }));
    root.replaceChildren(header(state.final ? 'Final' : `${inningLabel(state)}`), scoreboard(),
      h('main', { class: 'game' },
        h('section', { class: 'live-panel' },
          state.final
            ? h('div', { class: 'card' }, h('h2', {}, `Final: ${state.score.devon}–${state.score.opp}`), h('p', {}, 'Your coach approves it before it counts. To fix something, tap Undo to reopen the game.'), undoBar)
            : [
              hint && hintDismissed !== pos ? h('div', { class: 'hint' }, h('span', {}, hint), button('End game', endGame, 'primary'), button('Keep playing', () => { hintDismissed = pos; draw(); })) : null,
              h('div', { class: 'situation' }, diamond(),
                h('div', { class: 'count' }, h('div', { class: 'big', 'aria-label': `Count ${state.balls} balls ${state.strikes} strikes` }, `${state.balls}–${state.strikes}`),
                  dots('Outs', state.outs, 2),
                  h('small', {}, Object.values(state.bases).some(Boolean) ? 'Tap a runner to move them' : ''))),
              h('div', { class: 'people' },
                person('At bat', batter, `${state.order[side] + 1} in the order${batter.bats ? ` · bats ${batter.bats[0].toUpperCase()}` : ''}`, () => (side === 'opp' ? editOpponent(batter) : lineupSheet(side))),
                person('Pitching', pitcher, `Pitch count ${state.pitchCount[pitcher?.key] || 0}`, () => (off === 'opp' && pitcher ? pitcherSheet(pitcher) : changePitcher()))),
              h('div', { class: 'pitches' },
                pitch('Ball', 'ball', 'ball'), pitch('Called strike', 'called_strike', 'strike'), pitch('Swinging strike', 'swinging_strike', 'strike'),
                pitch('Foul', 'foul', 'foul'), button('In play', inPlay, 'pitch inplay'), button('More', morePitches, 'pitch more')),
              undoBar,
            ]),
        h('section', { class: 'log-panel' }, h('h2', {}, 'Play by play'), log())));
  }

  async function pitcherSheet(p) {
    const act = await sheet(playerName(p), close => [
      button('New pitcher', () => close(() => changePitcher()), 'wide primary'),
      button('Edit number, name or throwing hand', () => close(() => editOpponent(p, true)), 'wide')]);
    act?.();
  }

  draw();
}
