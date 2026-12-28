// Scorebook engine. No DOM, no network: a game is a setup object plus a list
// of events, and replaying the events gives the whole state of the game.
// Undo is therefore just "drop the last event and replay".
//
// The rows it produces match what app/gc_parser.py writes, so games scored
// here and games imported from GameChanger can sit in the same tables.

const ORDINALS = { 1: '1st', 2: '2nd', 3: '3rd' };
export const ordinal = n => ORDINALS[n] || `${n}th`;
export const BASE_NAME = { 1: '1st', 2: '2nd', 3: '3rd', 4: 'home' };

// In-play results: batter's base (0 = out) and the usual contact type.
export const PLAY_RESULTS = {
  'Single': { batterTo: 1, hit: true },
  'Double': { batterTo: 2, hit: true },
  'Triple': { batterTo: 3, hit: true },
  'Home Run': { batterTo: 4, hit: true, contact: 'fly ball' },
  'Ground Out': { batterTo: 0, contact: 'ground ball' },
  'Fly Out': { batterTo: 0, contact: 'fly ball' },
  'Line Out': { batterTo: 0, contact: 'line drive' },
  'Pop Out': { batterTo: 0, contact: 'pop fly' },
  'Error': { batterTo: 1, contact: 'ground ball' },
  "Fielder's Choice": { batterTo: 1, contact: 'ground ball' },
  'Double Play': { batterTo: 0, contact: 'ground ball' },
  'Triple Play': { batterTo: 0, contact: 'line drive' },
  'Sacrifice Fly': { batterTo: 0, contact: 'fly ball' },
  'Sacrifice Bunt': { batterTo: 0, contact: 'bunt' },
};
export const CONTACTS = ['ground ball', 'line drive', 'fly ball', 'pop fly', 'bunt'];
export const FIELDERS = {
  P: 'pitcher', C: 'catcher', '1B': 'first baseman', '2B': 'second baseman', '3B': 'third baseman',
  SS: 'shortstop', LF: 'left fielder', CF: 'center fielder', RF: 'right fielder',
};
export const RUNNER_REASONS = {
  steal: b => `steals ${BASE_NAME[b]}`,
  'wild pitch': b => (b === 4 ? 'scores on wild pitch' : `advances to ${BASE_NAME[b]} on wild pitch`),
  'passed ball': b => (b === 4 ? 'scores on passed ball' : `advances to ${BASE_NAME[b]} on passed ball`),
  balk: b => (b === 4 ? 'scores on balk' : `advances to ${BASE_NAME[b]} on balk`),
  error: b => (b === 4 ? 'scores on error' : `advances to ${BASE_NAME[b]} on error`),
  other: b => (b === 4 ? 'scores' : `advances to ${BASE_NAME[b]}`),
};
export const OUT_REASONS = {
  'caught stealing': b => `caught stealing ${BASE_NAME[b]}`,
  'picked off': (b, from) => `picked off at ${BASE_NAME[from]}`,
  other: b => `out at ${BASE_NAME[b]}`,
};
const PLAY_VERB = {
  'Single': 'singles', 'Double': 'doubles', 'Triple': 'triples', 'Home Run': 'homers',
  'Ground Out': 'grounds out', 'Fly Out': 'flies out', 'Line Out': 'lines out', 'Pop Out': 'pops out',
  'Error': 'reaches on an error', "Fielder's Choice": "grounds into fielder's choice",
  'Double Play': 'hits into a double play', 'Triple Play': 'hits into a triple play',
  'Sacrifice Fly': 'out on a sacrifice fly', 'Sacrifice Bunt': 'out on a sacrifice bunt',
};

export class ScoringError extends Error {}

const other = side => (side === 'devon' ? 'opp' : 'devon');
const hand = v => (v ? String(v).trim()[0].toUpperCase() : null);
export const playerName = p => (p ? p.name || (p.num ? `#${p.num}` : '') || p.fallback || 'Unknown' : 'Unknown');

export function newState(setup) {
  return {
    inning: 1, half: 'Top', outs: 0, balls: 0, strikes: 0,
    bases: { 1: null, 2: null, 3: null },
    score: { devon: 0, opp: 0 },
    order: { devon: 0, opp: 0 },
    lineup: { devon: setup.lineups.devon.map(p => ({ ...p })), opp: setup.lineups.opp.map(p => ({ ...p })) },
    pitcher: { devon: setup.pitchers.devon || null, opp: setup.pitchers.opp || null },
    pitchCount: {},
    lineScore: { devon: [], opp: [] },
    hits: { devon: 0, opp: 0 }, errors: { devon: 0, opp: 0 },
    pas: [], cur: null, final: false, isHome: !!setup.isHome,
  };
}

export const battingSide = s => ((s.half === 'Bottom') === s.isHome ? 'devon' : 'opp');
export const batterOf = s => { const side = battingSide(s); return s.lineup[side][s.order[side] % s.lineup[side].length]; };
export const pitcherOf = s => s.pitcher[other(battingSide(s))];
export const inningLabel = s => `${s.half} ${ordinal(s.inning)}`;

const keyOf = p => (p ? p.key : null);
const occupancy = b => [1, 2, 3].map(n => (b[n] ? String(n) : '-')).join('');

function openPa(s) {
  if (!s.cur) {
    s.cur = {
      inning: inningLabel(s), side: battingSide(s), outsBefore: s.outs,
      scoreBefore: { ...s.score }, events: [],
    };
  }
  return s.cur;
}

// Record one row for the pitches table; `move` changes bases/outs/score.
function record(s, { isPitch, result = null, text, move }) {
  const cur = openPa(s);
  const side = battingSide(s);
  const before = { balls: s.balls, strikes: s.strikes, outs: s.outs, bases: { ...s.bases }, runs: s.score[side] };
  if (result === 'ball') s.balls = Math.min(4, s.balls + 1);
  else if (['called_strike', 'swinging_strike', 'foul_tip', 'foul_bunt'].includes(result)) s.strikes = Math.min(3, s.strikes + 1);
  else if (result === 'foul' && s.strikes < 2) s.strikes += 1;
  const pitcher = pitcherOf(s), batter = batterOf(s);
  if (isPitch && pitcher) s.pitchCount[pitcher.key] = (s.pitchCount[pitcher.key] || 0) + 1;
  if (typeof text === 'function') text = text(s);
  if (move) move();
  cur.events.push({
    event_index: cur.events.length + 1, is_pitch: isPitch, pitch_result: result, description: text,
    batter, pitcher,
    balls_before: before.balls, strikes_before: before.strikes, balls_after: s.balls, strikes_after: s.strikes,
    outs_before: before.outs, outs_after: s.outs,
    basesBefore: before.bases, basesAfter: { ...s.bases },
    runs_scored: s.score[side] - before.runs,
  });
}

function run(s) {
  const side = battingSide(s);
  s.score[side] += 1;
  const line = s.lineScore[side];
  while (line.length < s.inning) line.push(0);
  line[s.inning - 1] += 1;
}

function forceTo(s, player, base) {
  if (base === 4) return run(s);
  if (s.bases[base]) forceTo(s, s.bases[base], base + 1);
  s.bases[base] = player;
}

function closePa(s, { result, isPa, description, contact = null, fielder = null }) {
  const cur = openPa(s);
  s.pas.push({
    inning: cur.inning, side: cur.side, result, isPa, description, contact, fielder,
    batter: batterOf(s), pitcher: pitcherOf(s),
    outs_before: cur.outsBefore, outs_after: s.outs,
    scoreBefore: cur.scoreBefore, scoreAfter: { ...s.score }, events: cur.events,
  });
  if (isPa) s.order[cur.side] = (s.order[cur.side] + 1) % s.lineup[cur.side].length;
  s.cur = null;
  s.balls = 0; s.strikes = 0;
  if (s.outs >= 3) nextHalf(s);
}

function nextHalf(s) {
  const line = s.lineScore[battingSide(s)];
  while (line.length < s.inning) line.push(0);
  if (s.half === 'Top') s.half = 'Bottom';
  else { s.half = 'Top'; s.inning += 1; }
  s.outs = 0; s.balls = 0; s.strikes = 0;
  s.bases = { 1: null, 2: null, 3: null };
}

const sentence = parts => parts.filter(Boolean).join(', ') + '.';

function strikeText(kind) {
  return s => `Strike ${s.strikes} ${kind}`;
}

const APPLY = {
  pitch(s, e) {
    const text = {
      ball: st => `Ball ${st.balls}`, called_strike: strikeText('looking'), swinging_strike: strikeText('swinging'),
      foul: 'Foul', foul_tip: 'Foul tip', foul_bunt: 'Foul bunt',
    }[e.r];
    if (!text) throw new ScoringError(`Unknown pitch: ${e.r}`);
    const batter = batterOf(s), pitcher = pitcherOf(s);
    if (e.r === 'ball' && s.balls === 3) {
      record(s, { isPitch: true, result: 'ball', text, move: () => forceTo(s, batter, 1) });
      closePa(s, { result: 'Walk', isPa: true, description: sentence([`${playerName(batter)} walks`, `${playerName(pitcher)} pitching`]) });
    } else if (e.r !== 'ball' && e.r !== 'foul' && s.strikes === 2) {
      const how = e.r === 'called_strike' ? 'looking' : 'swinging';
      if (e.reached) {
        record(s, { isPitch: true, result: e.r, text, move: () => forceTo(s, batter, 1) });
        closePa(s, { result: 'Dropped 3rd Strike', isPa: true, description: sentence([`${playerName(batter)} strikes out ${how} and reaches on a dropped 3rd strike`, `${playerName(pitcher)} pitching`]) });
      } else {
        record(s, { isPitch: true, result: e.r, text, move: () => { s.outs += 1; } });
        closePa(s, { result: 'Strikeout', isPa: true, description: sentence([`${playerName(batter)} strikes out ${how}`, `${playerName(pitcher)} pitching`]) });
      }
    } else {
      if (e.reached) throw new ScoringError('A dropped 3rd strike needs two strikes first.');
      record(s, { isPitch: true, result: e.r, text });
    }
  },

  hbp(s) {
    const batter = batterOf(s), pitcher = pitcherOf(s);
    record(s, { isPitch: true, result: 'hit_by_pitch', text: 'Hit by pitch', move: () => forceTo(s, batter, 1) });
    closePa(s, { result: 'Hit By Pitch', isPa: true, description: sentence([`${playerName(batter)} is hit by pitch`, `${playerName(pitcher)} pitching`]) });
  },

  award(s, e) { // intentional walk or catcher's interference: first base without a pitch
    const batter = batterOf(s), pitcher = pitcherOf(s);
    const text = e.result === 'Intentional Walk' ? 'is intentionally walked' : "reaches on catcher's interference";
    const description = sentence([`${playerName(batter)} ${text}`, `${playerName(pitcher)} pitching`]);
    record(s, { isPitch: false, text: description, move: () => forceTo(s, batter, 1) });
    if (e.result !== 'Intentional Walk') s.errors[other(battingSide(s))] += 1;
    closePa(s, { result: e.result, isPa: true, description });
  },

  play(s, e) {
    const def = PLAY_RESULTS[e.result];
    if (!def) throw new ScoringError(`Unknown result: ${e.result}`);
    const problem = checkPlay(s, e);
    if (problem) throw new ScoringError(problem);
    const batter = batterOf(s), side = battingSide(s);
    const verb = PLAY_VERB[e.result];
    const contact = e.contact ? ` on a ${e.contact}` : '';
    const where = e.fielder ? ` to ${FIELDERS[e.fielder]}` : '';
    const parts = [e.result === 'Error'
      ? `${playerName(batter)} hits a ${e.contact || 'ball'} and reaches on an error${e.fielder ? ` by ${FIELDERS[e.fielder]}` : ''}`
      : `${playerName(batter)} ${verb}${contact}${where}`];
    record(s, {
      isPitch: true, result: 'in_play', text: 'In play', move: () => {
        const start = { ...s.bases };
        s.bases = { 1: null, 2: null, 3: null };
        for (const b of [3, 2, 1]) {
          if (!start[b]) continue;
          const to = e.moves[b], who = playerName(start[b]);
          if (to === 0) { s.outs += 1; parts.push(`${who} out advancing`); }
          else if (to === 4) { run(s); parts.push(`${who} scores`); }
          else { s.bases[to] = start[b]; parts.push(to === b ? `${who} remains at ${BASE_NAME[b]}` : `${who} advances to ${BASE_NAME[to]}`); }
        }
        if (e.batterTo === 0) s.outs += 1;
        else if (e.batterTo === 4) run(s);
        else s.bases[e.batterTo] = batter;
        if (e.batterTo === 0 && def.batterTo > 0) parts.push(`${playerName(batter)} out advancing`);
      },
    });
    if (def.hit) s.hits[side] += 1;
    if (e.result === 'Error') s.errors[other(side)] += 1;
    closePa(s, { result: e.result, isPa: true, description: sentence(parts), contact: e.contact || null, fielder: e.fielder ? FIELDERS[e.fielder] : null });
  },

  runner(s, e) { // {from, to, reason}: to 0 = out (at = base he was going to)
    const runner = s.bases[e.from];
    if (!runner) throw new ScoringError(`Nobody is on ${BASE_NAME[e.from]}.`);
    if (e.to !== 0 && e.to <= e.from) throw new ScoringError('Runners can only move forward.');
    if (e.to !== 0) {
      for (let b = e.from + 1; b <= Math.min(e.to, 3); b++) {
        if (s.bases[b]) throw new ScoringError(`Move the runner on ${BASE_NAME[b]} first.`);
      }
    }
    const say = e.to === 0 ? OUT_REASONS[e.reason] || OUT_REASONS.other : RUNNER_REASONS[e.reason] || RUNNER_REASONS.other;
    const target = e.to === 0 ? Math.min(4, e.from + 1) : e.to;
    record(s, {
      isPitch: false, text: `${playerName(runner)} ${say(target, e.from)}`, move: () => {
        s.bases[e.from] = null;
        if (e.to === 0) s.outs += 1;
        else if (e.to === 4) run(s);
        else s.bases[e.to] = runner;
      },
    });
    if (e.reason === 'error') s.errors[other(battingSide(s))] += 1;
    // Inning over with the batter still up: same convention as the GameChanger import.
    if (s.outs >= 3) closePa(s, { result: 'Runner Out', isPa: false, description: 'Half-inning ended by out on the base paths.' });
  },

  pitcher(s, e) {
    const text = `Lineup changed: ${playerName(e.player)} in at pitcher`;
    s.pitcher[e.side] = e.player;
    if (s.cur && e.side === other(battingSide(s))) record(s, { isPitch: false, text });
  },

  sub(s, e) { s.lineup[e.side][e.slot] = e.player; },
  addBatter(s, e) { s.lineup[e.side].push(e.player); },

  dropBatter(s, e) { // lineup turned out shorter than entered
    const line = s.lineup[e.side];
    if (line.length < 2) throw new ScoringError('A lineup needs at least one batter.');
    line.splice(e.slot, 1);
    if (e.slot < s.order[e.side]) s.order[e.side] -= 1;
    s.order[e.side] %= line.length;
  },

  setBatter(s, e) { // jump to a spot in the order (batting out of turn, or a scoring slip)
    if (s.cur && s.cur.events.some(x => x.is_pitch)) throw new ScoringError('Finish or undo this at-bat first.');
    s.order[battingSide(s)] = e.slot;
  },

  pinchRun(s, e) {
    const old = s.bases[e.base];
    if (!old) throw new ScoringError(`Nobody is on ${BASE_NAME[e.base]}.`);
    record(s, { isPitch: false, text: `${e.courtesy ? 'Courtesy runner' : 'Pinch runner'} ${playerName(e.player)} in for ${playerName(old)}`, move: () => { s.bases[e.base] = e.player; } });
    if (!e.courtesy) {
      const line = s.lineup[battingSide(s)], i = line.findIndex(p => keyOf(p) === keyOf(old));
      if (i >= 0) line[i] = e.player;
    }
  },

  info() {}, // applied up front in replay()

  endHalf(s) {
    if (s.cur) closePa(s, { result: 'Incomplete', isPa: false, description: 'Half-inning ended early.' });
    nextHalf(s);
  },

  endGame(s) {
    if (s.cur) closePa(s, { result: 'Incomplete', isPa: false, description: 'Game ended during this at-bat.' });
    s.final = true;
  },
};

// Default runner movement for a play, which the scorer can then adjust.
export function defaultPlay(s, result) {
  const def = PLAY_RESULTS[result], b = s.bases, lastOut = s.outs === 2;
  const forced = { 1: !!b[1], 2: !!(b[1] && b[2]), 3: !!(b[1] && b[2] && b[3]) };
  const moves = {};
  for (const base of [1, 2, 3]) {
    if (!b[base]) continue;
    let to = base;
    if (def.hit) to = Math.min(4, base + def.batterTo);
    else if (['Error', "Fielder's Choice"].includes(result)) to = forced[base] ? base + 1 : base;
    else if (result === 'Sacrifice Bunt') to = base + 1;
    else if (result === 'Sacrifice Fly') to = base === 3 ? 4 : base;
    else if (result === 'Ground Out' && !lastOut) to = forced[base] ? base + 1 : base;
    else if (result === 'Double Play' && s.outs === 0) to = forced[base] ? base + 1 : base;
    moves[base] = to;
  }
  const occupied = [1, 2, 3].filter(x => b[x]);
  if (result === "Fielder's Choice" && occupied.length) moves[b[1] ? 1 : occupied[occupied.length - 1]] = 0;
  if (result === 'Double Play' && occupied.length) moves[occupied[0]] = 0;
  if (result === 'Triple Play') occupied.slice(0, 2).forEach(x => { moves[x] = 0; });
  return { t: 'play', result, contact: def.contact || null, fielder: null, batterTo: def.batterTo, moves };
}

const OUTS_NEEDED = { 'Double Play': 2, 'Triple Play': 3 };

// Returns a message when a play can't be right, otherwise null.
export function checkPlay(s, e) {
  const ends = [];
  let outs = e.batterTo === 0 ? 1 : 0;
  let ahead = 5; // where the runner in front ended up
  for (const b of [3, 2, 1]) {
    if (!s.bases[b]) continue;
    const to = e.moves[b];
    if (to === undefined || to === null) return `Where did the runner on ${BASE_NAME[b]} go?`;
    if (to === 0) { outs += 1; continue; }
    if (to < b) return 'Runners can only move forward.';
    if (to !== 4 && to >= ahead) return 'A runner has passed the one in front.';
    ends.push(to); ahead = to;
  }
  if (e.batterTo !== 0) {
    if (e.batterTo !== 4 && e.batterTo >= ahead) return 'The batter and a runner are on the same base.';
    if (e.batterTo === 4 && ahead !== 5 && ahead !== 4) return 'The batter passed a runner.';
  }
  if (s.outs + outs > 3) return `That makes ${s.outs + outs} outs.`;
  const need = OUTS_NEEDED[e.result];
  if (need && outs !== need) return `A ${e.result.toLowerCase()} needs ${need} outs. Mark who was out.`;
  if (PLAY_RESULTS[e.result].batterTo === 0 && outs === 0) return `A ${e.result.toLowerCase()} needs an out.`;
  if (e.result === "Fielder's Choice" && s.bases && ![1, 2, 3].some(b => s.bases[b])) return "A fielder's choice needs a runner on base.";
  if (e.result === 'Sacrifice Fly' && !Object.values(e.moves).includes(4)) return 'A sacrifice fly needs a run to score.';
  return null;
}

// Replay every event. `info` events rename a player everywhere, including
// earlier at-bats, so an opponent's number can be filled in late.
export function replay(setup, events) {
  const info = {};
  for (const e of events) if (e.t === 'info') info[e.key] = { ...info[e.key], ...e.patch };
  const fix = p => (p && info[p.key] ? { ...p, ...info[p.key] } : p);
  const fixed = {
    ...setup,
    lineups: { devon: setup.lineups.devon.map(fix), opp: setup.lineups.opp.map(fix) },
    pitchers: { devon: fix(setup.pitchers.devon), opp: fix(setup.pitchers.opp) },
  };
  const s = newState(fixed);
  for (const e of events) {
    if (s.final) throw new ScoringError('The game is over. Undo to reopen it.');
    if (!APPLY[e.t]) throw new ScoringError(`Unknown event: ${e.t}`);
    APPLY[e.t](s, e.player ? { ...e, player: fix(e.player) } : e);
  }
  return s;
}

// Why the game might be over, for a prompt (the scorer always decides).
export function gameOverHint(s, regulation = 7) {
  if (s.final) return null;
  const home = s.isHome ? s.score.devon : s.score.opp;
  const away = s.isHome ? s.score.opp : s.score.devon;
  if (s.half === 'Bottom' && s.inning >= regulation && home > away) return 'The home team leads. Is the game over?';
  if (s.half === 'Top' && s.inning > regulation && home !== away && !s.cur && s.outs === 0) return 'Regulation is done. Is the game over?';
  return null;
}

// --- Database rows ---------------------------------------------------------

function hands(batter, pitcher) {
  const p = hand(pitcher && pitcher.throws);
  let b = hand(batter && batter.bats);
  if (b === 'S') b = p === 'R' ? 'L' : p === 'L' ? 'R' : 'S';
  return [b, p];
}

// Rows for games / plate_appearances / pitches. Only Devon players have ids;
// opponents are kept as text labels.
export function toRows(setup, s) {
  const id = p => (p && p.id) || null;
  const label = p => (p && !p.id ? playerName(p) : null);
  return {
    game: {
      date: setup.date, is_devon_home: !!setup.isHome, opponent_name: setup.opponent, venue: setup.venue || null,
      devon_score: s.score.devon, opponent_score: s.score.opp, level: setup.level, game_number: setup.gameNumber || 1,
    },
    plate_appearances: s.pas.map(pa => {
      const [bh, ph] = hands(pa.batter, pa.pitcher);
      const devon = pa.side === 'devon';
      return {
        inning: pa.inning, result: pa.result, is_plate_appearance: pa.isPa,
        batter_id: devon ? id(pa.batter) : null, pitcher_id: devon ? null : id(pa.pitcher),
        opponent_batter: devon ? null : label(pa.batter), opponent_pitcher: devon ? label(pa.pitcher) : null,
        batter_handedness: bh, pitcher_handedness: ph,
        outs_before: pa.outs_before, outs_after: pa.outs_after,
        devon_score_before: pa.scoreBefore.devon, devon_score_after: pa.scoreAfter.devon,
        other_score_before: pa.scoreBefore.opp, other_score_after: pa.scoreAfter.opp,
        contact_type: pa.contact, fielder: pa.fielder, description: pa.description,
        pitches: pa.events.map(ev => {
          const row = {
            event_index: ev.event_index, is_pitch: ev.is_pitch, pitch_result: ev.pitch_result, description: ev.description,
            batter_id: devon ? id(ev.batter) : null, pitcher_id: devon ? null : id(ev.pitcher),
            balls_before: ev.balls_before, strikes_before: ev.strikes_before, balls_after: ev.balls_after, strikes_after: ev.strikes_after,
            outs_before: ev.outs_before, outs_after: ev.outs_after,
            bases_before: occupancy(ev.basesBefore), bases_after: occupancy(ev.basesAfter), runs_scored: ev.runs_scored,
          };
          for (const b of [1, 2, 3]) {
            row[`runner_${b}b_before_id`] = devon ? id(ev.basesBefore[b]) : null;
            row[`runner_${b}b_after_id`] = devon ? id(ev.basesAfter[b]) : null;
          }
          return row;
        }),
      };
    }),
  };
}
