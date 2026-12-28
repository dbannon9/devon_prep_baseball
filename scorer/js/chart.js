// Pitch charting model. Works on its own for practice, or alongside a scored
// game; charted pitches are matched to scored ones later, on the server.
//
// Location is stored as x, y from the catcher's view, where the strike zone
// runs from -1 to 1 both ways. The zone names on the old Plate Discipline
// page (Heart / Shadow / Waste, In / Out) are derived from it.

export const PITCH_TYPES = ['Fastball', 'Breaking Ball', 'Offspeed'];
export const CHART_RESULTS = {
  ball: 'Ball', called_strike: 'Called strike', swinging_strike: 'Whiff', foul: 'Foul',
  in_play: 'In play', hit_by_pitch: 'Hit by pitch',
};
export const CHART_CONTACT = { 'ground ball': 'Grounder', 'line drive': 'Line drive', 'fly ball': 'Fly ball', 'pop fly': 'Pop up' };
export const QUALITIES = ['Soft', 'Medium', 'Hard'];

const HEART = 0.67, SHADOW = 1.33;

export function zoneNames(x, y, batterHand) {
  if (x === null || x === undefined || y === null || y === undefined) return { v_location: null, h_location: null, zone: null };
  const band = v => (Math.abs(v) <= HEART ? 'Heart' : Math.abs(v) <= SHADOW ? 'Shadow' : 'Waste');
  const v = band(y), h = band(x);
  // A right-handed batter stands on the catcher's left, so his inside is negative x.
  const inside = batterHand === 'L' ? x > 0 : x < 0;
  const far = Math.max(Math.abs(x), Math.abs(y));
  return {
    v_location: v === 'Heart' ? v : `${v} ${y > 0 ? 'Up' : 'Down'}`,
    h_location: h === 'Heart' ? h : batterHand === 'R' || batterHand === 'L' ? `${h} ${inside ? 'In' : 'Out'}` : null,
    zone: far <= HEART ? 'Heart' : far <= SHADOW ? 'Shadow' : far <= 2 ? 'Chase' : 'Waste',
  };
}

// Count and at-bat number before the next pitch, from the pitches so far.
// `newBatter` on a pitch forces a fresh at-bat (practice, or a batter change).
export function countAfter(pitches) {
  let balls = 0, strikes = 0, pa = 1, open = false;
  for (const p of pitches) {
    if (p.newBatter && open) { balls = strikes = 0; pa += 1; }
    open = true;
    let done = false;
    if (p.result === 'ball') done = ++balls === 4;
    else if (p.result === 'foul') strikes = Math.min(2, strikes + 1);
    else if (p.result === 'called_strike' || p.result === 'swinging_strike') done = ++strikes === 3;
    else done = true;
    if (done) { balls = strikes = 0; pa += 1; open = false; }
  }
  return { balls, strikes, pa, open };
}

const hand = v => (v ? String(v).trim()[0].toUpperCase() : null);

export function toChartRows(doc) {
  const game = doc.context === 'game';
  const pitches = [];
  doc.pitches.forEach((p, i) => {
    const before = countAfter(doc.pitches.slice(0, i));
    const fresh = p.newBatter && before.open;
    const ph = hand(p.pitcher && p.pitcher.throws);
    let bh = hand(p.batter && p.batter.bats);
    if (bh === 'S') bh = ph === 'R' ? 'L' : ph === 'L' ? 'R' : null;
    pitches.push({
      client_id: p.id, pitch_number: i + 1, at_bat_number: before.pa + (fresh ? 1 : 0),
      inning: game ? p.inning : null,
      pitcher_id: (p.pitcher && p.pitcher.id) || null, batter_id: (p.batter && p.batter.id) || null,
      pitcher_label: p.pitcher && !p.pitcher.id ? p.pitcher.name : null,
      batter_label: p.batter && !p.batter.id ? p.batter.name : null,
      pitcher_handedness: ph, batter_handedness: bh,
      balls_before: fresh ? 0 : before.balls, strikes_before: fresh ? 0 : before.strikes,
      pitch_type: p.type || null, velocity: p.velo || null, x: p.x ?? null, y: p.y ?? null, ...zoneNames(p.x, p.y, bh),
      pitch_result: p.result, contact_type: p.contact || null, contact_quality: p.quality || null, charted_at: p.at,
    });
  });
  return {
    session: { context: doc.context, date: doc.date, level: doc.level, opponent_name: game ? doc.opponent : null, game_number: doc.gameNumber || 1 },
    pitches,
  };
}
