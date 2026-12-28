// Keeps the whole app on the device so it opens with no internet.
// Bump VERSION whenever any file in scorer/ changes, or devices keep the old one.
// (tests/scorer/shell.test.mjs checks that FILES is complete.)
const VERSION = 'v4';
const CACHE = `dp-scorer-${VERSION}`;
const FILES = [
  './', './index.html', './style.css', './manifest.webmanifest', './icon-180.png', './icon-512.png',
  './js/app.js', './js/config.js', './js/dk-submission.js', './js/dk-view.js', './js/engine.js', './js/game-view.js',
  './js/opponents.js', './js/store.js', './js/sync.js', './js/ui.js',
];

self.addEventListener('install', e => {
  e.waitUntil(caches.open(CACHE).then(c => c.addAll(FILES.map(f => new Request(f, { cache: 'reload' })))));
});
// A new version takes over once the app has been fully closed, never mid-game.
self.addEventListener('activate', e => {
  e.waitUntil(caches.keys().then(keys => Promise.all(keys.filter(k => k.startsWith('dp-scorer-') && k !== CACHE).map(k => caches.delete(k)))));
});
self.addEventListener('fetch', e => {
  const url = new URL(e.request.url);
  if (e.request.method !== 'GET' || url.origin !== location.origin) return;
  e.respondWith(caches.open(CACHE).then(c => c.match(e.request, { ignoreSearch: true })).then(hit => hit || fetch(e.request)));
});
