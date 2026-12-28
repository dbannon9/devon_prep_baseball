import assert from 'node:assert/strict';
import test from 'node:test';
import { knownOpponents, knownTeams, opponentsIn, teamSpelling } from '../../scorer/js/opponents.js';

let n = 0;
const named = (key, num, realName, more = {}) => ({ t: 'info', key, patch: { num, realName, ...more } });
const game = (date, events, over = {}) => ({
  id: `g${n += 1}`, events,
  setup: { opponent: 'Rivals', level: 'Varsity', date, gameNumber: 1, lineups: { devon: [], opp: [{ key: 'o1' }, { key: 'o2' }] }, pitchers: { opp: { key: 'op' } }, ...over },
});

test('only named opponents are kept, once each', () => {
  const doc = game('2027-03-01', [named('o1', '12', 'Smith', { bats: 'L' }), named('o2', '9', ''), named('op', '12', 'Smith', { throws: 'R' }),
    { t: 'sub', side: 'opp', slot: 1, player: { key: 'oX', num: '7', realName: 'Jones' } }, { t: 'sub', side: 'devon', slot: 1, player: { key: 'd4', name: 'Devon' } }]);
  assert.deepEqual(opponentsIn(doc), [{ name: 'Smith', num: '12', bats: 'L', throws: 'R' }, { name: 'Jones', num: '7', bats: null, throws: null }]);
});

test('a returning player shows only the latest number', () => {
  const docs = [game('2027-03-01', [named('o1', '12', 'Smith'), named('o2', '3', 'Old')]), game('2028-03-01', [named('o1', '5', 'smith')]), game('2028-03-02', [named('o1', '1', 'Smith')], { opponent: 'Others' })];
  assert.deepEqual(knownOpponents(' rivals', 'Varsity', [], docs).map(p => [p.num, p.name]), [['3', 'Old'], ['5', 'smith']]);
});

test('players at the same level come first', () => {
  const docs = [game('2027-03-01', [named('o1', '2', 'Jay')], { level: 'Junior Varsity' }), game('2027-03-02', [named('o1', '40', 'Vee')])];
  assert.deepEqual(knownOpponents('Rivals', 'Varsity', [], docs).map(p => p.name), ['Vee', 'Jay']);
});

test('two players with one name in the same game are both kept', () => {
  assert.equal(knownOpponents('Rivals', 'Varsity', [], [game('2027-03-01', [named('o1', '12', 'Smith'), named('o2', '3', 'Smith')])]).length, 2);
});

test('a game on this device replaces its server copy', () => {
  const doc = game('2027-03-01', [named('o1', '12', 'Smith')]);
  const row = { game: doc.id, team: 'Rivals', level: 'Varsity', date: '2027-03-01', game_number: 1, num: '12', name: 'Smtih' };
  assert.deepEqual(knownOpponents('Rivals', 'Varsity', [row, { ...row, game: 'other', name: 'Lee', num: '4' }], [doc]).map(p => p.name), ['Lee', 'Smith']);
});

test('team names reuse the spelling from before, and DK logs are ignored', () => {
  const teams = knownTeams([{ team: 'Rivals' }], [{ id: 'dk', kind: 'dk', setup: { date: '2027-01-01' } }]);
  assert.deepEqual(teams, ['Rivals']);
  assert.equal(teamSpelling(' RIVALS ', teams), 'Rivals');
  assert.equal(teamSpelling(' New  ', teams), 'New');
});
