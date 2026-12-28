import { chartView } from './chart-view.js';
import { replay } from './engine.js';
import { gameView } from './game-view.js';
import { allDocs, deleteDoc, getDoc, getSetting, saveDoc, setSetting } from './store.js';
import { onStatus, refreshRoster, signIn, startSync, status, syncNow } from './sync.js';
import { button, choices, confirmSheet, field, h, pickPlayer, prettyDate, rosterPlayers, toast, today } from './ui.js';

const root = document.getElementById('app');
const go = hash => { location.hash = hash; };

function syncBadge() {
  const el = h('button', { type: 'button', class: 'sync', onclick: () => { syncNow(); toast(!navigator.onLine ? 'Offline. Everything is saved on this device and will send later.' : status.message || (status.pending ? 'Sending…' : 'Everything is sent.')); } });
  const draw = () => {
    if (!el.isConnected && el.dataset.shown) return stop();
    el.dataset.shown = '1';
    const text = !navigator.onLine || status.state === 'offline' ? 'Offline' : status.state === 'sending' ? 'Sending' : status.state === 'error' ? 'Not sent' : 'Sent';
    el.textContent = text; el.className = `sync ${status.state}`;
  };
  const stop = onStatus(draw);
  draw();
  return el;
}
const header = title => h('header', { class: 'top' }, button('‹ Home', () => go('#/'), 'quiet'), h('h1', {}, title), syncBadge());

function signInView(message = '') {
  let code = '';
  const submit = async e => {
    e.preventDefault();
    try { await signIn(code.trim()); go('#/'); route(); }
    catch (err) { toast(err.status ? err.message : 'You need internet the first time you use a team code.', true); }
  };
  root.replaceChildren(h('main', { class: 'narrow' }, h('h1', {}, 'Devon Prep Scorebook'), message ? h('p', {}, message) : null,
    h('form', { onsubmit: submit, class: 'card' },
      field('Team code', h('input', { type: 'text', autocomplete: 'off', autocapitalize: 'characters', spellcheck: 'false', required: true, oninput: e => { code = e.target.value; } })),
      h('button', { class: 'primary wide' }, 'Continue'),
      h('p', { class: 'note' }, 'Get this from your coach. You enter it once, while online. After that the app works without internet.'))));
}

function summary(doc) {
  if (doc.kind === 'chart') return { title: doc.context === 'game' ? `Chart vs ${doc.opponent}` : 'Practice chart', detail: `${prettyDate(doc.date)} · ${doc.pitches.length} pitches` };
  const s = replay(doc.setup, doc.events);
  return { title: `vs ${doc.setup.opponent}`, detail: `${prettyDate(doc.setup.date)} · Devon ${s.score.devon}, ${doc.setup.opponent} ${s.score.opp}${doc.final ? ' · Final' : ` · ${s.half} ${s.inning}`}` };
}

function download(doc) {
  const url = URL.createObjectURL(new Blob([JSON.stringify(doc)], { type: 'application/json' }));
  h('a', { href: url, download: `${doc.kind}-${doc.kind === 'game' ? doc.setup.date : doc.date}.json` }).click();
  setTimeout(() => URL.revokeObjectURL(url), 10000);
}

async function homeView() {
  const [docs, level] = await Promise.all([allDocs(), getSetting('level')]);
  docs.sort((a, b) => b.updatedAt.localeCompare(a.updatedAt));
  root.replaceChildren(
    h('header', { class: 'top' }, h('h1', {}, 'Devon Prep Scorebook'), syncBadge()),
    h('main', { class: 'narrow' },
      h('p', { class: 'level' }, level),
      h('div', { class: 'starts' }, button('Score a game', () => go('#/new-game'), 'primary'), button('Chart a game', () => go('#/new-chart/game')), button('Chart practice', () => go('#/new-chart/practice'))),
      h('h2', {}, 'On this device'),
      docs.length ? h('ul', { class: 'docs' }, docs.map(d => {
        const { title, detail } = summary(d), sent = (d.syncedRev || 0) >= d.rev;
        return h('li', {}, button([h('strong', {}, title), h('span', {}, detail), h('small', { class: d.syncError ? 'bad' : '' }, d.syncError || (sent ? (d.final ? 'Sent to coach' : 'Backed up') : 'Saved on this device'))], () => go(`#/${d.kind}/${d.id}`), 'doc'),
          button('Copy', () => download(d), 'quiet', { 'aria-label': `Save a copy of ${title}` }),
          button('Delete', async () => {
            const warn = sent ? 'This only removes it from this device.' : 'This has NOT been sent yet. Deleting it loses it for good.';
            if (await confirmSheet(`Delete ${title}?`, warn, 'Delete', true)) { await deleteDoc(d.id); homeView(); }
          }, 'quiet'));
      })) : h('p', { class: 'note' }, 'Nothing yet.'),
      button('Settings', () => go('#/settings'), 'quiet')));
}

async function newGameView() {
  const [level, saved, scorer, last] = await Promise.all([getSetting('level'), getSetting('roster'), getSetting('scorerName'), getSetting(`lineup:${await getSetting('level')}`)]);
  const roster = rosterPlayers(saved), known = new Map(roster.map(p => [p.key, p]));
  const f = {
    scorerName: scorer || '', opponent: '', date: today(), isHome: true, gameNumber: 1, venue: '',
    devon: (last || []).filter(k => known.has(k)).map(k => known.get(k)), pitcher: null, oppCount: 9, oppPitcher: '',
  };
  const text = (key, props = {}) => h('input', { type: 'text', value: f[key], oninput: e => { f[key] = e.target.value; }, ...props });

  async function start() {
    const opponent = f.opponent.trim();
    if (!f.scorerName.trim()) return toast('Enter your name.', true);
    if (!opponent) return toast('Enter the opponent.', true);
    if (!f.devon.length) return toast('Add the Devon Prep lineup.', true);
    if (!f.pitcher) return toast('Choose the Devon Prep starting pitcher.', true);
    const opp = Array.from({ length: f.oppCount }, (_, i) => ({ key: `o${i + 1}`, id: null, num: '', name: '', fallback: `Batter ${i + 1}` }));
    const num = f.oppPitcher.trim().replace(/^#/, '');
    const doc = {
      id: crypto.randomUUID(), kind: 'game', scorerName: f.scorerName.trim(), events: [], redo: [], final: false,
      setup: {
        level, opponent, date: f.date, isHome: f.isHome, gameNumber: f.gameNumber, venue: f.venue.trim() || (f.isHome ? 'Devon Prep' : opponent),
        lineups: { devon: f.devon, opp }, pitchers: { devon: f.pitcher, opp: { key: 'op', id: null, num, name: num ? `#${num}` : '', fallback: 'Pitcher 1' } },
      },
    };
    await setSetting('scorerName', doc.scorerName);
    await setSetting(`lineup:${level}`, f.devon.map(p => p.key));
    await saveDoc(doc);
    go(`#/game/${doc.id}`);
  }

  function draw() {
    const swap = (i, j) => { [f.devon[i], f.devon[j]] = [f.devon[j], f.devon[i]]; draw(); };
    root.replaceChildren(header('New game'), h('main', { class: 'narrow form' },
      h('div', { class: 'card' },
        field('Your name', text('scorerName')), field('Opponent', text('opponent')),
        field('Date', h('input', { type: 'date', value: f.date, onchange: e => { f.date = e.target.value || today(); } })),
        h('div', { class: 'field' }, h('span', {}, 'Devon Prep is'), choices([[true, 'Home'], [false, 'Away']], f.isHome, v => { f.isHome = v; draw(); })),
        h('div', { class: 'field' }, h('span', {}, 'Game of the day'), choices([[1, '1st'], [2, '2nd']], f.gameNumber, v => { f.gameNumber = v; draw(); })),
        field('Field (optional)', text('venue'))),
      h('div', { class: 'card' }, h('h2', {}, 'Devon Prep lineup'),
        h('div', { class: 'lineup' }, f.devon.map((p, i) => h('div', { class: 'slot' }, h('b', {}, i + 1), h('span', {}, p.name),
          button('↑', () => swap(i, i - 1), '', { disabled: i === 0, 'aria-label': `Move ${p.name} up` }), button('↓', () => swap(i, i + 1), '', { disabled: i === f.devon.length - 1, 'aria-label': `Move ${p.name} down` }),
          button('Remove', () => { f.devon.splice(i, 1); draw(); })))),
        button(`Add batter ${f.devon.length + 1}`, async () => {
          const p = await pickPlayer(`Batting ${f.devon.length + 1}`, roster, level, { exclude: f.devon.map(x => x.key) });
          if (p) { f.devon.push(p); draw(); }
        }, 'wide'),
        h('h3', {}, 'Starting pitcher'),
        button(f.pitcher ? f.pitcher.name : 'Choose pitcher', async () => { const p = await pickPlayer('Starting pitcher', roster, level); if (p) { f.pitcher = p; draw(); } }, 'wide')),
      h('div', { class: 'card' }, h('h2', {}, f.opponent || 'Opponent'),
        h('div', { class: 'field' }, h('span', {}, 'Batters in their lineup'), choices([8, 9, 10, 11, 12], f.oppCount, v => { f.oppCount = v; draw(); })),
        field('Starting pitcher’s number (optional)', text('oppPitcher', { inputmode: 'numeric' })),
        h('p', { class: 'note' }, 'You can fill in batters’ numbers as they come up.')),
      button('Start scoring', start, 'primary wide')));
  }
  draw();
}

async function newChartView(context) {
  const [level, name] = await Promise.all([getSetting('level'), getSetting('scorerName')]);
  const f = { name: name || '', opponent: '', date: today(), isHome: true, gameNumber: 1 };
  const game = context === 'game';
  const draw = () => root.replaceChildren(header(game ? 'Chart a game' : 'Chart practice'), h('main', { class: 'narrow form' }, h('div', { class: 'card' },
    field('Your name', h('input', { type: 'text', value: f.name, oninput: e => { f.name = e.target.value; } })),
    field('Date', h('input', { type: 'date', value: f.date, onchange: e => { f.date = e.target.value || today(); } })),
    game ? [field('Opponent', h('input', { type: 'text', value: f.opponent, oninput: e => { f.opponent = e.target.value; } })),
      h('div', { class: 'field' }, h('span', {}, 'Devon Prep is'), choices([[true, 'Home'], [false, 'Away']], f.isHome, v => { f.isHome = v; draw(); })),
      h('div', { class: 'field' }, h('span', {}, 'Game of the day'), choices([[1, '1st'], [2, '2nd']], f.gameNumber, v => { f.gameNumber = v; draw(); }))] : null),
  button('Start charting', async () => {
    if (!f.name.trim()) return toast('Enter your name.', true);
    if (game && !f.opponent.trim()) return toast('Enter the opponent.', true);
    const doc = { id: crypto.randomUUID(), kind: 'chart', context, level, date: f.date, scorerName: f.name.trim(), opponent: f.opponent.trim(), isHome: f.isHome, gameNumber: f.gameNumber, pitches: [], final: false };
    await setSetting('scorerName', doc.scorerName);
    await saveDoc(doc);
    go(`#/chart/${doc.id}`);
  }, 'primary wide')));
  draw();
}

async function settingsView() {
  const [codes, level, saved] = await Promise.all([getSetting('codes'), getSetting('level'), getSetting('roster')]);
  root.replaceChildren(header('Settings'), h('main', { class: 'narrow' },
    h('div', { class: 'card' }, h('h2', {}, 'Team'),
      choices(Object.keys(codes || {}), level, async v => { await setSetting('level', v); settingsView(); }),
      button('Enter another team code', () => signInView(), 'wide')),
    h('div', { class: 'card' }, h('h2', {}, 'Roster'), h('p', {}, `${saved?.players.length || 0} players, updated ${saved ? new Date(saved.fetchedAt).toLocaleString() : 'never'}.`),
      button('Update roster', async () => { try { await refreshRoster(); toast('Roster updated.'); settingsView(); } catch (e) { toast(e.status ? e.message : 'You need internet to update the roster.', true); } }, 'wide'))));
}

async function route() {
  if (!(await getSetting('level'))) return signInView();
  const [, page, arg] = location.hash.split('/');
  if (page === 'new-game') return newGameView();
  if (page === 'new-chart') return newChartView(arg === 'game' ? 'game' : 'practice');
  if (page === 'settings') return settingsView();
  if (page === 'game' || page === 'chart') {
    const doc = await getDoc(arg);
    if (doc) return (page === 'game' ? gameView : chartView)(doc, rosterPlayers(await getSetting('roster')), root, header);
  }
  return homeView();
}

addEventListener('hashchange', () => { document.querySelectorAll('dialog').forEach(d => d.close()); scrollTo(0, 0); route(); });
route().then(startSync).catch(e => root.replaceChildren(h('main', { class: 'narrow' }, h('h1', {}, 'Something went wrong'), h('p', {}, e.message))));
navigator.storage?.persist?.();
if ('serviceWorker' in navigator) navigator.serviceWorker.register('./sw.js');
