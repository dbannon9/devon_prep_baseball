// Small DOM helpers. Text always goes in as text nodes, never as HTML.

import { opponentLabel } from './opponents.js';

export function h(tag, props = {}, ...children) {
  const svg = ['svg', 'path', 'rect', 'circle', 'g', 'text', 'line'].includes(tag);
  const el = svg ? document.createElementNS('http://www.w3.org/2000/svg', tag) : document.createElement(tag);
  for (const [k, v] of Object.entries(props || {})) {
    if (v === null || v === undefined || v === false) continue;
    if (k.startsWith('on')) el.addEventListener(k.slice(2), v);
    else if (k === 'value' || k === 'checked' || k === 'selected') el[k] = v;
    else el.setAttribute(k, v === true ? '' : v);
  }
  el.append(...children.flat(Infinity).filter(c => c !== null && c !== undefined && c !== false));
  return el;
}

export const button = (label, onclick, cls = '', props = {}) => h('button', { type: 'button', class: cls, onclick, ...props }, label);

export function toast(message, isError = false) {
  document.querySelector('.toast')?.remove();
  const el = h('div', { class: `toast${isError ? ' bad' : ''}`, role: 'status' }, message);
  document.body.append(el);
  setTimeout(() => el.remove(), 3500);
}

// Bottom sheet. `build(close, redraw)` returns the content; resolves with what close() was given.
export function sheet(title, build) {
  return new Promise(resolve => {
    const body = h('div', { class: 'sheet-body' });
    const dlg = h('dialog', { class: 'sheet', 'aria-label': title },
      h('header', {}, h('h2', {}, title), button('Cancel', () => dlg.close(), 'quiet')), body);
    let result;
    const close = v => { result = v; dlg.close(); };
    const redraw = () => body.replaceChildren(...[build(close, redraw)].flat(Infinity).filter(Boolean));
    dlg.addEventListener('close', () => { dlg.remove(); resolve(result); });
    dlg.addEventListener('click', e => { if (e.target === dlg) dlg.close(); });
    document.body.append(dlg);
    redraw();
    dlg.showModal();
  });
}

export const confirmSheet = (title, text, yes, danger = false) => sheet(title, close => [
  h('p', {}, text), button(yes, () => close(true), `wide ${danger ? 'danger' : 'primary'}`)]);

// A row of choices; tapping the chosen one again clears it when `clear` is set.
export function choices(options, value, onpick, { clear = false, cls = '' } = {}) {
  return h('div', { class: `choices ${cls}`, role: 'group' }, options.map(o => {
    const [v, label] = Array.isArray(o) ? o : [o, o];
    return button(label, () => onpick(clear && v === value ? null : v), v === value ? 'on' : '', { 'aria-pressed': String(v === value) });
  }));
}

export const field = (label, input) => h('label', { class: 'field' }, h('span', {}, label), input);

export const LEVELS = ['Varsity', 'Junior Varsity', 'Freshman'];

// Name an opposing player: tap someone seen before, or type a number and/or name.
// `was` is the player being corrected, if any.
export function pickOpponent(title, known, { was = {}, throws = false } = {}) {
  const hand = throws ? 'throws' : 'bats';
  const f = { num: was.num || '', realName: was.realName || '', [hand]: was[hand]?.[0].toUpperCase() || null };
  let typedNum = false;
  return sheet(title, (close, redraw) => {
    const done = p => close({ key: `o${crypto.randomUUID()}`, id: null, ...p, name: opponentLabel(p.num, p.realName) });
    const num = () => f.num.trim().replace(/^#/, ''), name = () => f.realName.trim().replace(/\s+/g, ' ');
    // Someone back with a new number: keep the number just typed.
    const use = p => done({ num: typedNum && num() && !p.num.startsWith(num()) ? num() : p.num, realName: p.name, bats: p.bats, throws: p.throws });
    const list = h('div', { class: 'player-list known' });
    const fill = () => {
      const n = num(), who = name().toLowerCase();
      const hits = known.filter(p => (!n && !who) || (n && p.num.startsWith(n)) || (who && p.name.toLowerCase().includes(who)));
      list.replaceChildren(...hits.map(p => button([h('b', {}, p.num || '–'), ` ${p.name}`], () => use(p))));
    };
    const input = (key, props, after) => h('input', { type: 'text', value: f[key], oninput: e => { f[key] = e.target.value; after?.(); fill(); }, ...props });
    fill();
    return [h('div', { class: 'who' },
      field('Number', input('num', { inputmode: 'numeric', maxlength: 4 }, () => { typedNum = true; })),
      field('Name (optional)', input('realName', { maxlength: 60, autocomplete: 'off', autocapitalize: 'words', spellcheck: 'false' }))),
    known.length ? [h('h3', {}, 'Seen before'), list] : null,
    h('div', { class: 'field' }, h('span', {}, throws ? 'Throws' : 'Bats'), choices(throws ? [['R', 'Right'], ['L', 'Left']] : [['R', 'Right'], ['L', 'Left'], ['S', 'Switch']], f[hand], v => { f[hand] = v; redraw(); }, { clear: true })),
    button('Save', () => done({ num: num(), realName: name(), [hand]: f[hand] }), 'primary wide')];
  });
}

// Choose a player. Roster players first (this level, then the rest), or type someone in.
export async function pickPlayer(title, roster, level, { exclude = [] } = {}) {
  let typed = '';
  const rows = roster.filter(p => !exclude.includes(p.key));
  const mine = rows.filter(p => p.roster === level), rest = rows.filter(p => p.roster !== level);
  return sheet(title, close => {
    const list = ps => h('div', { class: 'player-list' }, ps.map(p => button([h('b', {}, p.num || '–'), ` ${p.name}`], () => close(p))));
    return [mine.length ? list(mine) : null, mine.length && rest.length ? h('h3', {}, 'Other players') : null, list(rest),
      h('h3', {}, 'Not listed?'),
      h('div', { class: 'row' }, h('input', { type: 'text', placeholder: 'Name', 'aria-label': 'Player name', oninput: e => { typed = e.target.value; } }),
        button('Add', () => typed.trim() && close({ key: `x${crypto.randomUUID()}`, id: null, name: typed.trim(), num: '' }), 'primary'))];
  });
}

export const rosterPlayers = saved => ((saved && saved.players) || []).map(p => ({
  key: `d${p.id}`, id: p.id, name: `${p.first_name} ${p.last_name}`, num: p.num || '', bats: p.bats, throws: p.throws, roster: p.roster,
}));

export const today = () => { const d = new Date(); return new Date(d - d.getTimezoneOffset() * 60000).toISOString().slice(0, 10); };
export const prettyDate = iso => new Date(`${iso}T12:00`).toLocaleDateString(undefined, { weekday: 'short', month: 'short', day: 'numeric' });
