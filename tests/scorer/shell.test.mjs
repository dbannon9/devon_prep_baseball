// A file missing from the service worker's list would break the app offline.
import assert from 'node:assert/strict';
import { readdirSync, readFileSync } from 'node:fs';
import test from 'node:test';

const dir = new URL('../../scorer/', import.meta.url);
test('service worker caches every app file', () => {
  const listed = readFileSync(new URL('sw.js', dir), 'utf8');
  const files = readdirSync(dir, { recursive: true }).filter(f => /\.\w+$/.test(f) && f !== 'sw.js' && f !== 'README.md');
  for (const f of files) assert.ok(listed.includes(`'./${f}'`), `${f} is not in sw.js`);
});
