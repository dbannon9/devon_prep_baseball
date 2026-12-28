import assert from 'node:assert/strict';
import test from 'node:test';
import { batterOf, checkPlay, defaultPlay, gameOverHint, replay, toRows } from '../../scorer/js/engine.js';

const setup = (over = {}) => ({
  level: 'Varsity', opponent: 'Rivals', date: '2027-03-01', isHome: true, gameNumber: 1,
  lineups: {
    devon: Array.from({ length: 9 }, (_, i) => ({ key: `d${i + 1}`, id: i + 1, name: `Devon ${i + 1}`, bats: 'Right', throws: 'Right' })),
    opp: Array.from({ length: 9 }, (_, i) => ({ key: `o${i + 1}`, id: null, name: '', num: '', fallback: `Batter ${i + 1}` })),
  },
  pitchers: { devon: { key: 'd20', id: 20, name: 'Devon Ace', throws: 'Left' }, opp: { key: 'op', id: null, name: '#30', throws: 'R' } },
  ...over,
});
const p = r => ({ t: 'pitch', r });
const times = (n, e) => Array(n).fill(e);
const K = times(3, p('swinging_strike')), BB = times(4, p('ball'));
const play = (events, result, over = {}, s = setup()) => {
  const d = defaultPlay(replay(s, events), result);
  return { ...d, ...over, moves: { ...d.moves, ...over.moves } };
};
const then = (events, result, over) => [...events, play(events, result, over)];

test('three strikeouts end the half', () => {
  const s = replay(setup(), [...K, ...K, ...K]);
  assert.equal(s.half, 'Bottom'); assert.equal(s.outs, 0); assert.equal(s.pas.length, 3);
  assert.equal(s.pas[2].outs_after, 3);
});

test('a two-strike foul keeps the at-bat going, a foul bunt or tip ends it', () => {
  const two = times(2, p('foul'));
  assert.equal(replay(setup(), [...two, p('foul')]).strikes, 2);
  assert.equal(replay(setup(), [...two, p('foul_bunt')]).pas[0].result, 'Strikeout');
  assert.equal(replay(setup(), [...two, p('foul_tip')]).outs, 1);
});

test('walks force runners only when forced', () => {
  let ev = then([], 'Double');               // runner on 2nd
  let s = replay(setup(), [...ev, ...BB]);
  assert.ok(s.bases[1] && s.bases[2] && !s.bases[3]);
  s = replay(setup(), [...ev, ...BB, ...BB, ...BB]);
  assert.equal(s.score.opp, 1); assert.ok(s.bases[1] && s.bases[2] && s.bases[3]);
});

test('grand slam scores four', () => {
  const ev = then([...BB, ...BB, ...BB], 'Home Run');
  const s = replay(setup(), ev);
  assert.equal(s.score.opp, 4); assert.deepEqual(s.bases, { 1: null, 2: null, 3: null });
  assert.equal(s.pas[3].events[0].runs_scored, 4);
});

test('default plays are always legal', () => {
  const starts = [[], [...BB], then([], 'Double'), then([], 'Triple'), [...BB, ...BB], [...BB, ...BB, ...BB]];
  for (const base of starts) for (const outs of [[], K]) {
    const ev = [...outs, ...base], s = replay(setup(), ev), on = Object.values(s.bases).some(Boolean);
    for (const r of ['Single', 'Double', 'Triple', 'Home Run', 'Ground Out', 'Fly Out', 'Error']) assert.equal(checkPlay(s, defaultPlay(s, r)), null, r);
    if (on) for (const r of ["Fielder's Choice", 'Double Play']) assert.equal(checkPlay(s, defaultPlay(s, r)), null, `${r} ${JSON.stringify(ev.length)}`);
  }
});

test('impossible plays are refused', () => {
  const s = replay(setup(), [...BB, ...BB]);
  const d = defaultPlay(s, 'Single');
  assert.match(checkPlay(s, { ...d, moves: { 1: 3, 2: 3 } }), /passed/);
  assert.match(checkPlay(s, { ...d, moves: { 1: 1, 2: 3 } }), /same base/);
  assert.match(checkPlay(s, { ...defaultPlay(s, 'Double Play'), moves: { 1: 1, 2: 2 } }), /needs 2 outs/);
  assert.throws(() => replay(setup(), [{ t: 'runner', from: 3, to: 4, reason: 'steal' }]), /Nobody/);
});

test('caught stealing for the third out keeps the batter up next inning', () => {
  const ev = [...K, ...K, ...BB, p('ball'), { t: 'runner', from: 1, to: 0, reason: 'caught stealing' }];
  const s = replay(setup(), ev), last = s.pas.at(-1);
  assert.equal(last.result, 'Runner Out'); assert.equal(last.isPa, false); assert.equal(last.events.length, 2);
  assert.equal(s.half, 'Bottom');
  assert.equal(replay(setup(), [...ev, ...K, ...K, ...K]).order.opp, 3);   // 4th batter leads off
});

test('dropped third strike reaches with no out', () => {
  const s = replay(setup(), [...times(2, p('swinging_strike')), { ...p('swinging_strike'), reached: true }]);
  assert.equal(s.outs, 0); assert.ok(s.bases[1]); assert.equal(s.pas[0].result, 'Dropped 3rd Strike');
});

test('renaming an opponent late fixes earlier at-bats', () => {
  const s = replay(setup(), [...K, { t: 'info', key: 'o1', patch: { num: '12', name: '#12', bats: 'S' } }]);
  const row = toRows(setup(), s).plate_appearances[0];
  assert.equal(row.opponent_batter, '#12');
  assert.equal(row.batter_handedness, 'R');        // switch hitter against a lefty
  assert.match(row.description, /^#12 strikes out swinging/);
});

test('mid at-bat pitching change is recorded on each pitch', () => {
  const s = replay(setup(), [p('ball'), { t: 'pitcher', side: 'devon', player: { key: 'd21', id: 21, name: 'Devon Relief' } }, p('called_strike')]);
  assert.deepEqual(s.cur.events.map(e => e.pitcher.id), [20, 21, 21]);
  assert.deepEqual(s.pitchCount, { d20: 1, d21: 1 });
});

test('subs, pinch runners and shortened lineups keep the order right', () => {
  let s = replay(setup(), [...K, { t: 'dropBatter', side: 'opp', slot: 0 }]);
  assert.equal(batterOf(s).key, 'o2');
  const sub = { key: 'x', id: null, name: '#99' };
  s = replay(setup(), [...BB, { t: 'pinchRun', base: 1, player: sub, courtesy: false }]);
  assert.equal(s.bases[1].name, '#99'); assert.equal(s.lineup.opp[0].name, '#99');
  s = replay(setup(), [...BB, { t: 'pinchRun', base: 1, player: sub, courtesy: true }]);
  assert.equal(s.lineup.opp[0].key, 'o1');
});

test('ending the game mid at-bat keeps the pitches', () => {
  const s = replay(setup(), [p('ball'), { t: 'endGame' }]);
  assert.equal(s.final, true); assert.equal(s.pas[0].result, 'Incomplete'); assert.equal(s.pas[0].isPa, false);
  assert.throws(() => replay(setup(), [{ t: 'endGame' }, p('ball')]), /over/);
});

test('game over hint', () => {
  const half = [...K, ...K, ...K], hr = [play([...half], 'Home Run')];
  let ev = [...half, ...hr, ...half];
  for (let i = 0; i < 11; i++) ev = [...ev, ...half];
  const s = replay(setup(), ev);
  assert.equal(`${s.half} ${s.inning}`, 'Bottom 7'); assert.match(gameOverHint(s), /home team/);
});

// Random games: whatever is tapped, the rows must stay internally consistent.
test('random games always produce consistent rows', () => {
  let seed = 7;
  const rnd = n => { seed = (seed * 1103515245 + 12345) % 2147483648; return Math.floor(seed / 65536) % n; };
  for (let g = 0; g < 25; g++) {
    const st = setup({ isHome: g % 2 === 0 }); const ev = []; let s = replay(st, ev);
    const kinds = ['ball', 'called_strike', 'swinging_strike', 'foul', 'foul_tip'];
    const results = ['Single', 'Double', 'Triple', 'Home Run', 'Ground Out', 'Fly Out', 'Error', "Fielder's Choice", 'Double Play', 'Sacrifice Fly', 'Pop Out'];
    while (s.inning < 8 && ev.length < 600) {
      let e; const r = rnd(20);
      if (r < 13) e = p(kinds[rnd(5)]); else if (r < 18) e = defaultPlay(s, results[rnd(11)]);
      else if (r === 18) e = { t: 'hbp' }; else { const b = 1 + rnd(3); e = { t: 'runner', from: b, to: rnd(2) ? b + 1 : 0, reason: 'other' }; }
      try { s = replay(st, [...ev, e]); ev.push(e); } catch (err) { if (err.constructor.name !== 'ScoringError') throw err; }
    }
    const rows = toRows(st, s); let devon = 0, opp = 0;
    for (const pa of rows.plate_appearances) {
      assert.deepEqual([pa.devon_score_before, pa.other_score_before], [devon, opp]);
      const runs = pa.pitches.reduce((n, x) => n + x.runs_scored, 0);
      assert.equal(runs, pa.devon_score_after - devon + pa.other_score_after - opp);
      devon = pa.devon_score_after; opp = pa.other_score_after;
      assert.ok(pa.outs_after <= 3); assert.equal(pa.pitches[0].outs_before, pa.outs_before); assert.equal(pa.pitches.at(-1).outs_after, pa.outs_after);
      pa.pitches.forEach((x, i) => {
        assert.equal(x.event_index, i + 1); assert.match(x.bases_after, /^[1-][2-][3-]$/);
        if (i) assert.equal(x.bases_before, pa.pitches[i - 1].bases_after);
      });
    }
    assert.deepEqual([devon, opp], [rows.game.devon_score, rows.game.opponent_score]);
  }
});
