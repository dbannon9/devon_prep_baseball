// Opposing players worth remembering: anyone a scorer has given a name.
//
// They come from two places: approved games on the server (`saved`) and the
// games still on this device. Nothing is stored separately, so fixing a name in
// a game fixes it everywhere.

const same = s => (s || '').trim().replace(/\s+/g, ' ').toLowerCase();
const isGame = doc => !!doc.setup.opponent;

export const opponentLabel = (num, realName) => [num && `#${num}`, realName].filter(Boolean).join(' ');

// Named opponents in one game, with any numbers and names filled in later.
export function opponentsIn({ setup, events }) {
  const info = {};
  for (const e of events) if (e.t === 'info') info[e.key] = { ...info[e.key], ...e.patch };
  const everyone = [...setup.lineups.opp, setup.pitchers.opp, ...events.map(e => e.player)]
    .filter(p => p && p.key.startsWith('o')).map(p => ({ ...p, ...info[p.key] }));
  return merge(everyone.filter(p => p.realName).map(p => ({ name: p.realName, num: p.num || '', bats: p.bats || null, throws: p.throws || null })));
}

// One entry per person: a pitcher who also bats shows up twice in a game.
function merge(list) {
  const found = new Map();
  for (const p of list) {
    const key = `${same(p.name)}|${p.num}`, had = found.get(key);
    found.set(key, had ? { ...had, bats: had.bats || p.bats, throws: had.throws || p.throws } : p);
  }
  return [...found.values()];
}

const when = p => `${p.date} ${p.game_number || 1}`;

// Everyone known on a team. Numbers change between seasons, so each name keeps
// only what its latest game says. This level's players are listed first.
export function knownOpponents(team, level, saved, docs) {
  const here = docs.filter(isGame), ids = new Set(here.map(d => d.id));
  const all = [
    ...here.flatMap(d => opponentsIn(d).map(p => ({ ...p, team: d.setup.opponent, level: d.setup.level, date: d.setup.date, game_number: d.setup.gameNumber }))),
    ...(saved || []).filter(p => !ids.has(p.game)),
  ].filter(p => same(p.team) === same(team));
  const latest = {};
  for (const p of all) if (!(latest[same(p.name)] > when(p))) latest[same(p.name)] = when(p);
  return merge(all.filter(p => when(p) === latest[same(p.name)])).sort((a, b) => (b.level === level) - (a.level === level) || a.num - b.num || a.name.localeCompare(b.name));
}

// Team names used before, so the same school is spelled the same way each time.
export function knownTeams(saved, docs) {
  const teams = new Map();
  for (const name of [...(saved || []).map(p => p.team), ...docs.filter(isGame).map(d => d.setup.opponent)]) teams.set(same(name), name);
  return [...teams.values()].sort((a, b) => a.localeCompare(b));
}
export const teamSpelling = (typed, teams) => teams.find(t => same(t) === same(typed)) || typed.trim();
