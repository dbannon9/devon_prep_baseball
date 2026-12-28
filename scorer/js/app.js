import { replay } from './engine.js';
import { isDk } from './dk-submission.js';
import { dkSummary, dkView, newDkView } from './dk-view.js';
import { gameView } from './game-view.js';
import { knownOpponents, knownTeams, teamSpelling } from './opponents.js';
import { allDocs, deleteDoc, getDoc, getSetting, saveDoc, setSetting } from './store.js';
import { onStatus, refreshRoster, savedCode, signIn, startSync, status, syncNow } from './sync.js';
import { LEVELS, button, choices, confirmSheet, field, h, pickOpponent, pickPlayer, prettyDate, rosterPlayers, toast, today } from './ui.js';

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
    catch (err) { toast(err.status ? err.message : 'You need internet the first time you use a code.', true); }
  };
  root.replaceChildren(h('main', { class: 'narrow' }, h('h1', {}, 'Devon Prep Scorebook'), message ? h('p', {}, message) : null,
    h('form', { onsubmit: submit, class: 'card' },
      field('Code', h('input', { type: 'text', autocomplete: 'off', autocapitalize: 'characters', spellcheck: 'false', required: true, oninput: e => { code = e.target.value; } })),
      h('button', { class: 'primary wide' }, 'Continue'),
      h('p', { class: 'note' }, 'Get this from your coach. You enter it once, while online. After that the app works without internet.'))));
}

function summary(doc) {
  if (isDk(doc)) return dkSummary(doc);
  const s = replay(doc.setup, doc.events);
  return { title: `${doc.setup.level} vs ${doc.setup.opponent}`, detail: `${prettyDate(doc.setup.date)} · Devon ${s.score.devon}, ${doc.setup.opponent} ${s.score.opp}${doc.final ? ' · Final' : ` · ${s.half} ${s.inning}`}` };
}

function download(doc) {
  const url = URL.createObjectURL(new Blob([JSON.stringify(doc)], { type: 'application/json' }));
  h('a', { href: url, download: `${doc.kind || 'game'}-${doc.setup.date}.json` }).click();
  setTimeout(() => URL.revokeObjectURL(url), 10000);
}

async function homeView() {
  const docs = await allDocs();
  docs.sort((a, b) => b.updatedAt.localeCompare(a.updatedAt));
  root.replaceChildren(
    h('header', { class: 'top' }, h('h1', {}, 'Devon Prep Scorebook'), syncBadge()),
    h('main', { class: 'narrow' },
      h('div', { class: 'starts' }, button('Score a game', () => go('#/new-game'), 'primary'), button('Track DK swings', () => go('#/new-dk'), 'primary')),
      h('h2', {}, 'On this device'),
      docs.length ? h('ul', { class: 'docs' }, docs.map(d => {
        const { title, detail } = summary(d), sent = (d.syncedRev || 0) >= d.rev;
        return h('li', {}, button([h('strong', {}, title), h('span', {}, detail), h('small', { class: d.syncError ? 'bad' : '' }, d.syncError || (sent ? (d.final ? 'Sent to coach' : 'Backed up') : 'Saved on this device'))], () => go(`#/${d.kind || 'game'}/${d.id}`), 'doc'),
          button('Copy', () => download(d), 'quiet', { 'aria-label': `Save a copy of ${title}` }),
          button('Delete', async () => {
            const warn = sent ? 'This only removes it from this device.' : 'This has NOT been sent yet. Deleting it loses it for good.';
            if (await confirmSheet(`Delete ${title}?`, warn, 'Delete', true)) { await deleteDoc(d.id); homeView(); }
          }, 'quiet'));
      })) : h('p', { class: 'note' }, 'Nothing yet.'),
      button('Settings', () => go('#/settings'), 'quiet')));
}

// Where opposing players' names come from: approved games, and games on this device.
async function pastGames() {
  const [roster, docs] = await Promise.all([getSetting('roster'), allDocs()]);
  return { saved: roster?.opponents, docs };
}

async function newGameView() {
  const [lastLevel, saved, scorer, past] = await Promise.all([getSetting('level'), getSetting('roster'), getSetting('scorerName'), pastGames()]);
  const teams = knownTeams(past.saved, past.docs);
  const roster = rosterPlayers(saved), known = new Map(roster.map(p => [p.key, p]));
  const f = {
    level: lastLevel || LEVELS[0], scorerName: scorer || '', opponent: '', date: today(), isHome: true, gameNumber: 1, venue: '',
    devon: [], pitcher: null, oppCount: 9, oppPitcher: null,
  };
  // Each team starts from the lineup it used last on this device.
  async function pickLevel(level) {
    f.level = level;
    f.devon = ((await getSetting(`lineup:${level}`)) || []).filter(k => known.has(k)).map(k => known.get(k));
    f.pitcher = null;
    draw();
  }
  const text = (key, props = {}) => h('input', { type: 'text', value: f[key], oninput: e => { f[key] = e.target.value; }, ...props });

  async function start() {
    const opponent = teamSpelling(f.opponent, teams);
    if (!f.scorerName.trim()) return toast('Enter your name.', true);
    if (!opponent) return toast('Enter the opponent.', true);
    if (!f.devon.length) return toast('Add the Devon Prep lineup.', true);
    if (!f.pitcher) return toast('Choose the Devon Prep starting pitcher.', true);
    const opp = Array.from({ length: f.oppCount }, (_, i) => ({ key: `o${i + 1}`, id: null, num: '', name: '', fallback: `Batter ${i + 1}` }));
    const doc = {
      id: crypto.randomUUID(), scorerName: f.scorerName.trim(), events: [], redo: [], final: false,
      setup: {
        level: f.level, opponent, date: f.date, isHome: f.isHome, gameNumber: f.gameNumber, venue: f.venue.trim() || (f.isHome ? 'Devon Prep' : opponent),
        lineups: { devon: f.devon, opp }, pitchers: { devon: f.pitcher, opp: { id: null, num: '', name: '', ...f.oppPitcher, key: 'op', fallback: 'Pitcher 1' } },
      },
    };
    await setSetting('scorerName', doc.scorerName);
    await setSetting('level', f.level);
    await setSetting(`lineup:${f.level}`, f.devon.map(p => p.key));
    await saveDoc(doc);
    go(`#/game/${doc.id}`);
  }

  function draw() {
    const swap = (i, j) => { [f.devon[i], f.devon[j]] = [f.devon[j], f.devon[i]]; draw(); };
    root.replaceChildren(header('New game'), h('main', { class: 'narrow form' },
      h('div', { class: 'card' },
        h('div', { class: 'field' }, h('span', {}, 'Team'), choices(LEVELS, f.level, v => { if (v !== f.level) pickLevel(v); })),
        field('Your name', text('scorerName')), field('Opponent', text('opponent', { list: 'teams', autocomplete: 'off' })), h('datalist', { id: 'teams' }, teams.map(t => h('option', { value: t }))),
        field('Date', h('input', { type: 'date', value: f.date, onchange: e => { f.date = e.target.value || today(); } })),
        h('div', { class: 'field' }, h('span', {}, 'Devon Prep is'), choices([[true, 'Home'], [false, 'Away']], f.isHome, v => { f.isHome = v; draw(); })),
        h('div', { class: 'field' }, h('span', {}, 'Game of the day'), choices([[1, '1st'], [2, '2nd']], f.gameNumber, v => { f.gameNumber = v; draw(); })),
        field('Field (optional)', text('venue'))),
      h('div', { class: 'card' }, h('h2', {}, 'Devon Prep lineup'),
        h('div', { class: 'lineup' }, f.devon.map((p, i) => h('div', { class: 'slot' }, h('b', {}, i + 1), h('span', {}, p.name),
          button('↑', () => swap(i, i - 1), '', { disabled: i === 0, 'aria-label': `Move ${p.name} up` }), button('↓', () => swap(i, i + 1), '', { disabled: i === f.devon.length - 1, 'aria-label': `Move ${p.name} down` }),
          button('Remove', () => { f.devon.splice(i, 1); draw(); })))),
        button(`Add batter ${f.devon.length + 1}`, async () => {
          const p = await pickPlayer(`Batting ${f.devon.length + 1}`, roster, f.level, { exclude: f.devon.map(x => x.key) });
          if (p) { f.devon.push(p); draw(); }
        }, 'wide'),
        h('h3', {}, 'Starting pitcher'),
        button(f.pitcher ? f.pitcher.name : 'Choose pitcher', async () => { const p = await pickPlayer('Starting pitcher', roster, f.level); if (p) { f.pitcher = p; draw(); } }, 'wide')),
      h('div', { class: 'card' }, h('h2', {}, f.opponent || 'Opponent'),
        h('div', { class: 'field' }, h('span', {}, 'Batters in their lineup'), choices([8, 9, 10, 11, 12], f.oppCount, v => { f.oppCount = v; draw(); })),
        h('div', { class: 'field' }, h('span', {}, 'Starting pitcher (optional)'),
          button(f.oppPitcher?.name || 'Enter pitcher', async () => {
            const p = await pickOpponent('Their starting pitcher', knownOpponents(f.opponent, f.level, past.saved, past.docs), { was: f.oppPitcher || {}, throws: true });
            if (p) { f.oppPitcher = p; draw(); }
          }, 'wide')),
        h('p', { class: 'note' }, 'You can fill in batters’ numbers and names as they come up, or under Lineups once you start.')),
      button('Start scoring', start, 'primary wide')));
  }
  await pickLevel(f.level);
}

async function settingsView() {
  const saved = await getSetting('roster');
  root.replaceChildren(header('Settings'), h('main', { class: 'narrow' },
    h('div', { class: 'card' }, h('h2', {}, 'Code'),
      button('Enter a new code', () => signInView(), 'wide')),
    h('div', { class: 'card' }, h('h2', {}, 'Roster'), h('p', {}, `${saved?.players.length || 0} players, updated ${saved ? new Date(saved.fetchedAt).toLocaleString() : 'never'}.`),
      button('Update roster', async () => { try { await refreshRoster(); toast('Roster updated.'); settingsView(); } catch (e) { toast(e.status ? e.message : 'You need internet to update the roster.', true); } }, 'wide'))));
}

async function route() {
  if (!(await savedCode())) return signInView();
  const [, page, arg] = location.hash.split('/');
  if (page === 'new-game') return newGameView();
  if (page === 'new-dk') return newDkView(root, header);
  if (page === 'dk') {
    const doc = await getDoc(arg);
    if (doc) return dkView(doc, root, header);
  }
  if (page === 'settings') return settingsView();
  if (page === 'game') {
    const doc = await getDoc(arg);
    if (doc) return gameView(doc, rosterPlayers(await getSetting('roster')), await pastGames(), root, header);
  }
  return homeView();
}

addEventListener('hashchange', () => { document.querySelectorAll('dialog').forEach(d => d.close()); scrollTo(0, 0); route(); });
route().then(startSync).catch(e => root.replaceChildren(h('main', { class: 'narrow' }, h('h1', {}, 'Something went wrong'), h('p', {}, e.message))));
navigator.storage?.persist?.();
if ('serviceWorker' in navigator) navigator.serviceWorker.register('./sw.js');
