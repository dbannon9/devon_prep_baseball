// Pitch charting screen: tap where it crossed, then what happened.

import { CHART_CONTACT, CHART_RESULTS, PITCH_TYPES, QUALITIES, countAfter } from './chart.js';
import { ordinal } from './engine.js';
import { saveDoc } from './store.js';
import { syncNow, syncSoon } from './sync.js';
import { button, choices, confirmSheet, h, pickPlayer, sheet, toast } from './ui.js';

const SPAN = 2.4; // the pad shows -2.4 to 2.4; the strike zone is -1 to 1

export function chartView(doc, roster, root, header) {
  const game = doc.context === 'game';
  // What the next pitch starts from. Saved with the session so a reload keeps it.
  const now = doc.now ??= { inning: 1, half: 'Top', pitcher: null, batter: null, newBatter: false };
  let draft = { x: null, y: null, type: null, velo: '' };

  const devonPitching = () => !game || (now.half === 'Top') === doc.isHome;

  async function save() {
    try { await saveDoc(doc); syncSoon(); } catch (e) { toast(`Could not save on this device: ${e.message}`, true); }
    draw();
  }

  async function choose(role) {
    const ours = !game || (role === 'pitcher') === devonPitching();
    const player = await pickPlayer(role === 'pitcher' ? 'Who is pitching?' : 'Who is batting?', roster, doc.level, { numberOnly: !ours, throws: role === 'pitcher' });
    if (!player) return;
    if (role === 'batter' && now.batter && now.batter.key !== player.key) now.newBatter = true;
    now[role] = player;
    save();
  }

  async function record(result) {
    let contact = null, quality = null;
    if (result === 'in_play') {
      const got = await sheet('In play', (close, redraw) => [
        h('h3', {}, 'How was it hit?'), choices(Object.entries(CHART_CONTACT), contact, v => { contact = v; redraw(); }, { cls: 'grid' }),
        h('h3', {}, 'How hard?'), choices(QUALITIES, quality, v => { quality = v; redraw(); }),
        button('Save pitch', () => close(true), 'primary wide')]);
      if (!got) return;
    }
    const velo = parseFloat(draft.velo);
    if (draft.velo && !(velo >= 20 && velo <= 110)) return toast('Velocity should be between 20 and 110.', true);
    const strip = p => (p ? { key: p.key, id: p.id, name: p.name, bats: p.bats, throws: p.throws } : null);
    doc.pitches.push({
      id: crypto.randomUUID(), at: new Date().toISOString(), result, contact, quality,
      x: draft.x, y: draft.y, type: draft.type, velo: velo || null,
      pitcher: strip(now.pitcher), batter: strip(now.batter), newBatter: now.newBatter,
      ...(game ? { inning: `${now.half} ${ordinal(now.inning)}` } : {}),
    });
    now.newBatter = false;
    // In a game the at-bat ending means someone new is up; in practice it's usually the same hitter.
    if (game && !countAfter(doc.pitches).open) now.batter = null;
    draft = { x: null, y: null, type: null, velo: '' };
    save();
  }

  function moveInning(step) {
    const i = Math.max(0, (now.inning - 1) * 2 + (now.half === 'Bottom' ? 1 : 0) + step);
    // Hold each side's pitcher so coming back to them doesn't need a re-pick.
    now.mound = { ...now.mound, [now.half]: now.pitcher };
    now.inning = Math.floor(i / 2) + 1; now.half = i % 2 ? 'Bottom' : 'Top';
    now.pitcher = now.mound[now.half] || null; now.batter = null; now.newBatter = true;
    save();
  }

  function pad() {
    const S = 100;
    const dot = (p, cls) => h('circle', { cx: p.x * S, cy: -p.y * S, r: 13, class: cls });
    const svg = h('svg', { viewBox: `${-SPAN * S} ${-SPAN * S} ${2 * SPAN * S} ${2 * SPAN * S}`, class: 'pad', role: 'img', 'aria-label': 'Strike zone, catcher view. Tap where the pitch crossed.' },
      h('rect', { x: -133, y: -133, width: 266, height: 266, class: 'shadow' }),
      h('rect', { x: -100, y: -100, width: 200, height: 200, class: 'zone' }),
      [-33.3, 33.3].map(v => [h('line', { x1: v, x2: v, y1: -100, y2: 100 }), h('line', { y1: v, y2: v, x1: -100, x2: 100 })]),
      doc.pitches.filter(p => p.x !== null && p.pitcher?.key === now.pitcher?.key).slice(-15).map(p => dot(p, `past ${p.result}`)),
      draft.x === null ? null : dot(draft, 'draft'));
    svg.addEventListener('pointerdown', e => {
      const r = svg.getBoundingClientRect(), clamp = v => Math.round(Math.max(-SPAN, Math.min(SPAN, v)) * 100) / 100;
      draft.x = clamp(((e.clientX - r.left) / r.width * 2 - 1) * SPAN);
      draft.y = clamp((1 - (e.clientY - r.top) / r.height * 2) * SPAN);
      draw();
    });
    return svg;
  }

  function draw() {
    const all = countAfter(doc.pitches), fresh = now.newBatter && all.open;
    const count = fresh ? '0–0' : `${all.balls}–${all.strikes}`;
    const thrown = doc.pitches.filter(p => p.pitcher && p.pitcher.key === now.pitcher?.key).length;
    const who = (role, label, detail) => button([h('small', {}, label), h('strong', {}, now[role]?.name || 'Tap to choose'), h('span', {}, detail)], () => choose(role), 'person');
    const velo = h('input', { type: 'text', inputmode: 'decimal', maxlength: 5, value: draft.velo, placeholder: 'Optional', oninput: e => { draft.velo = e.target.value; } });
    root.replaceChildren(header(game ? `Charting vs ${doc.opponent}` : 'Practice charting'),
      h('main', { class: 'chart' },
        h('section', {},
          game ? h('div', { class: 'inning-step' }, button('‹', () => moveInning(-1), '', { 'aria-label': 'Previous half inning' }), h('strong', {}, `${now.half} ${ordinal(now.inning)}`), button('›', () => moveInning(1), '', { 'aria-label': 'Next half inning' })) : null,
          h('div', { class: 'people' }, who('pitcher', 'Pitching', `${thrown} charted`), who('batter', 'Batting', `Count ${count}`)),
          pad(), h('p', { class: 'note' }, 'Catcher’s view. Tap where it crossed, or skip it.')),
        h('section', {},
          h('h3', {}, 'Pitch type'), choices(PITCH_TYPES, draft.type, v => { draft.type = v; draw(); }, { clear: true }),
          h('label', { class: 'field inline' }, h('span', {}, 'Velocity'), velo),
          h('h3', {}, 'Result (saves the pitch)'),
          h('div', { class: 'pitches' }, Object.entries(CHART_RESULTS).map(([r, label]) => button(label, () => record(r), `pitch ${{ ball: 'ball', in_play: 'inplay', foul: 'foul', hit_by_pitch: 'more' }[r] || 'strike'}`))),
          h('div', { class: 'undo-bar' },
            button('Undo pitch', () => {
              const p = doc.pitches.pop();
              Object.assign(now, { pitcher: p.pitcher, batter: p.batter, newBatter: !!p.newBatter });
              if (p.inning) { const [half, n] = p.inning.split(' '); now.half = half; now.inning = parseInt(n, 10); }
              draft = { x: p.x, y: p.y, type: p.type, velo: p.velo ? String(p.velo) : '' };
              doc.final = false;
              save();
            }, '', { disabled: !doc.pitches.length }),
            button('New at-bat', () => { now.newBatter = true; if (game) now.batter = null; save(); }),
            button(doc.final ? 'Reopen' : 'Finish', async () => {
              if (doc.final) { doc.final = false; return save(); }
              if (!doc.pitches.length) return toast('Chart a pitch first.', true);
              if (await confirmSheet('Finish this chart?', `${doc.pitches.length} pitches will go to your coach for approval when this device is online.`, 'Finish')) { doc.final = true; await save(); syncNow(); }
            }, doc.final ? '' : 'primary')),
          doc.final ? h('p', { class: 'note' }, 'Finished. Reopen it to add more pitches.') : null,
          h('ol', { class: 'log' }, [...doc.pitches].reverse().slice(0, 12).map((p, i) => h('li', {}, h('b', {}, `${doc.pitches.length - i}. ${CHART_RESULTS[p.result]}`),
            h('span', {}, [p.type, p.velo && `${p.velo} mph`, p.pitcher && p.batter ? `${p.pitcher.name} to ${p.batter.name}` : ''].filter(Boolean).join(' · '))))))));
  }
  draw();
}
