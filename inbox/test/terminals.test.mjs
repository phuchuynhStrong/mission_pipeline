import test from 'node:test';
import assert from 'node:assert/strict';
import fsp from 'node:fs/promises';
import os from 'node:os';
import path from 'node:path';

import { focusTerminal, peekTerminalScreen, isValidHandle } from '../lib/terminals.mjs';
import { createServer } from '../server.mjs';

test('isValidHandle accepts Orca terminal handles and rejects injection', () => {
  assert.equal(isValidHandle('term_1cbeef3d-2167-43be-b2f2-227faf894c87'), true);
  assert.equal(isValidHandle('tab:leaf.1'), true);
  assert.equal(isValidHandle('../bad'), false);
  assert.equal(isValidHandle('term_1; echo hi'), false);
  assert.equal(isValidHandle(''), false);
});

test('focusTerminal and peekTerminalScreen call orca with expected args', async () => {
  const seen = [];
  const run = async (args) => {
    seen.push(args);
    if (args[1] === 'switch') return { switched: true };
    if (args[1] === 'read') return { screen: 'line 1\nline 2' };
    return {};
  };
  const f = await focusTerminal('term_abc', { run });
  assert.equal(f.ok, true);
  assert.deepEqual(seen[0], ['terminal', 'switch', '--terminal', 'term_abc', '--json']);

  const p = await peekTerminalScreen('term_abc', { run, now: 5000 });
  assert.equal(p.screen, 'line 1\nline 2');
  assert.deepEqual(seen[1], ['terminal', 'read', '--terminal', 'term_abc', '--screen', '--json']);

  await assert.rejects(() => focusTerminal('bad handle!', { run }), (e) => e.code === 'BAD_HANDLE');
  await assert.rejects(() => peekTerminalScreen('', { run }), (e) => e.code === 'BAD_HANDLE');
});

test('server exposes POST /api/terminals/:handle/focus and GET /api/terminals/:handle/screen', async () => {
  const home = await fsp.mkdtemp(path.join(os.tmpdir(), 'pipe-term-'));
  const srv = await createServer({
    home,
    senderHandle: 'term_sender',
    workerList: async () => [],
    terminalFocus: async (h) => {
      if (h === 'BAD!') { const e = new Error('bad'); e.code = 'BAD_HANDLE'; throw e; }
      return { ok: true, handle: h };
    },
    terminalPeek: async (h) => ({ handle: h, screen: 'hello from ' + h, fetched_at: '2026-12-10T00:00:00.000Z' }),
  });
  await new Promise((r) => srv.server.listen(0, '127.0.0.1', r));
  const { port } = srv.server.address();
  const base = `http://127.0.0.1:${port}`;
  const hdr = { 'x-inbox-token': srv.token };
  try {
    const rFocus = await fetch(base + '/api/terminals/term_123/focus', { method: 'POST', headers: hdr });
    assert.equal(rFocus.status, 200);
    assert.equal((await rFocus.json()).handle, 'term_123');

    const rScreen = await fetch(base + '/api/terminals/term_123/screen', { headers: hdr });
    assert.equal(rScreen.status, 200);
    assert.equal((await rScreen.json()).screen, 'hello from term_123');

    const rMethod = await fetch(base + '/api/terminals/term_123/focus', { method: 'GET', headers: hdr });
    assert.equal(rMethod.status, 405);
  } finally {
    await new Promise((r) => srv.server.close(r));
    await fsp.rm(home, { recursive: true, force: true });
  }
});
