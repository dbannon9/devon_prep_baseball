import assert from 'node:assert/strict';
import test from 'node:test';
import { countAfter, toChartRows, zoneNames } from '../../scorer/js/chart.js';

const mk = rs => rs.map((r, i) => ({ id: `p${i}`, result: r }));

test('count resets when an at-bat ends', () => {
  assert.deepEqual(countAfter(mk(['ball', 'foul', 'foul', 'foul'])), { balls: 1, strikes: 2, pa: 1, open: true });
  assert.deepEqual(countAfter(mk(['ball', 'in_play'])), { balls: 0, strikes: 0, pa: 2, open: false });
  assert.equal(countAfter(mk(['ball', 'ball', 'ball', 'ball', 'ball'])).pa, 2);
});

test('a new batter mid-count starts a fresh at-bat', () => {
  const pitches = mk(['ball', 'ball']); pitches[1].newBatter = true;
  const rows = toChartRows({ context: 'practice', date: '2027-02-20', level: 'Varsity', pitches }).pitches;
  assert.deepEqual(rows.map(r => [r.at_bat_number, r.balls_before]), [[1, 0], [2, 0]]);
});

test('in and out follow the batter', () => {
  assert.equal(zoneNames(-1.1, 0, 'R').h_location, 'Shadow In');
  assert.equal(zoneNames(-1.1, 0, 'L').h_location, 'Shadow Out');
  assert.equal(zoneNames(1.8, 0, null).h_location, null);
  assert.deepEqual(zoneNames(0, 1.8, 'R'), { v_location: 'Waste Up', h_location: 'Heart', zone: 'Chase' });
  assert.equal(zoneNames(null, null, 'R').zone, null);
});

test('practice links two of our own players', () => {
  const doc = { context: 'practice', date: '2027-02-20', level: 'Varsity', pitches: [{ id: 'a', result: 'foul', pitcher: { id: 5, name: 'A', throws: 'Right' }, batter: { id: 6, name: 'B', bats: 'Left' } }] };
  const r = toChartRows(doc).pitches[0];
  assert.deepEqual([r.pitcher_id, r.batter_id, r.pitcher_handedness, r.batter_handedness, r.inning], [5, 6, 'R', 'L', null]);
});
