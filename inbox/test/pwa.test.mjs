import { test, beforeEach, afterEach } from 'node:test';
import assert from 'node:assert/strict';
import http from 'node:http';
import { mkdtempSync, readFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';

let home = mkdtempSync(join(tmpdir(), 'inbox-pwa-'));
process.env.PIPELINE_HOME = home;

const { createServer } = await import('../server.mjs');
const HERE = dirname(fileURLToPath(import.meta.url));
const INDEX_HTML = join(HERE, '..', 'public', 'index.html');

let srv;
let port;
let token;

async function start() {
  const made = await createServer({ home, workerList: async () => [], senderHandle: 'term_test' });
  srv = made.server;
  token = made.token;
  await new Promise((r) => srv.listen(0, '127.0.0.1', r));
  port = srv.address().port;
}

function get(path) {
  return new Promise((resolve, reject) => {
    const req = http.request({ host: '127.0.0.1', port, method: 'GET', path }, (res) => {
      const chunks = [];
      res.on('data', (c) => chunks.push(c));
      res.on('end', () => {
        const buf = Buffer.concat(chunks);
        resolve({ status: res.statusCode, headers: res.headers, buf, text: buf.toString('utf8') });
      });
    });
    req.on('error', reject);
    req.end();
  });
}

beforeEach(() => {
  home = mkdtempSync(join(tmpdir(), 'inbox-pwa-'));
  process.env.PIPELINE_HOME = home;
});

afterEach(async () => {
  if (srv) await new Promise((r) => srv.close(r));
  srv = null;
});

test('GET /manifest.webmanifest without token returns standalone manifest without leaking token', async () => {
  await start();
  const r = await get('/manifest.webmanifest');
  assert.equal(r.status, 200);
  assert.match(r.headers['content-type'], /application\/manifest\+json/);
  const m = JSON.parse(r.text);
  assert.equal(m.short_name, 'Factory');
  assert.equal(m.display, 'standalone');
  assert.equal(m.start_url, '/');
  assert.ok(Array.isArray(m.icons) && m.icons.length >= 3);
  assert.ok(!r.text.includes(token));
});

test('GET /manifest.webmanifest with valid ?t= embeds authenticated start_url and sets no-store', async () => {
  await start();
  const r = await get('/manifest.webmanifest?t=' + encodeURIComponent(token));
  assert.equal(r.status, 200);
  assert.equal(r.headers['cache-control'], 'no-store');
  const m = JSON.parse(r.text);
  assert.equal(m.start_url, '/?t=' + encodeURIComponent(token));
});

test('GET /manifest.webmanifest with wrong ?t= does not echo invalid token into start_url', async () => {
  await start();
  const r = await get('/manifest.webmanifest?t=wrongtoken');
  assert.equal(r.status, 200);
  const m = JSON.parse(r.text);
  assert.equal(m.start_url, '/');
});

test('GET static PWA icon assets return valid SVG and PNG payloads', async () => {
  await start();
  const svg = await get('/icon.svg');
  assert.equal(svg.status, 200);
  assert.match(svg.headers['content-type'], /image\/svg\+xml/);
  assert.match(svg.text, /<svg/);

  for (const p of ['/icon-192.png', '/icon-512.png', '/apple-touch-icon.png']) {
    const r = await get(p);
    assert.equal(r.status, 200, p);
    assert.equal(r.headers['content-type'], 'image/png', p);
    // PNG magic bytes: 89 50 4E 47
    assert.deepEqual([...r.buf.subarray(0, 4)], [0x89, 0x50, 0x4e, 0x47], p);
  }
});

test('index.html wires manifest, apple-touch-icon, theme-color, and Dock badge API', () => {
  const html = readFileSync(INDEX_HTML, 'utf8');
  assert.match(html, /rel="manifest" id="pwa-manifest"/);
  assert.match(html, /rel="apple-touch-icon" href="\/apple-touch-icon\.png"/);
  assert.match(html, /name="theme-color"/);
  assert.match(html, /navigator\.setAppBadge/);
  assert.match(html, /navigator\.clearAppBadge/);
});
