import assert from 'node:assert/strict';
import fsp from 'node:fs/promises';
import os from 'node:os';
import path from 'node:path';
import test from 'node:test';

import {
  readProvider, writeProvider, normalizeProvider, isSupportedProvider,
} from '../lib/provider.mjs';
import { launchBody, createSchedule } from '../lib/schedules.mjs';
import { overview } from '../lib/overview.mjs';
import { createServer } from '../server.mjs';

test('provider: read default, switch to codex/antigravity, normalize aliases, reject unknown', async () => {
  const home = await fsp.mkdtemp(path.join(os.tmpdir(), 'provider-test-'));
  try {
    const def = await readProvider(home);
    assert.equal(def.provider, 'claude');
    assert.equal(def.source, 'default');
    assert.ok(def.providers.some((p) => p.id === 'codex'));
    assert.ok(def.providers.some((p) => p.id === 'antigravity'));

    assert.equal(normalizeProvider('AGY'), 'antigravity');
    assert.equal(isSupportedProvider('codex'), true);
    assert.equal(isSupportedProvider('bogus'), false);

    const w1 = await writeProvider('codex', home);
    assert.equal(w1.provider, 'codex');
    assert.equal(w1.source, 'config');
    assert.equal((await readProvider(home)).provider, 'codex');

    const w2 = await writeProvider('agy', home);
    assert.equal(w2.provider, 'antigravity');
    assert.equal((await readProvider(home)).provider, 'antigravity');

    await assert.rejects(() => writeProvider('nope', home), (err) => err.code === 'BAD_VALUE');
  } finally {
    await fsp.rm(home, { recursive: true, force: true });
  }
});

test('launchBody & createSchedule include optional provider line', async () => {
  const home = await fsp.mkdtemp(path.join(os.tmpdir(), 'provider-sched-'));
  try {
    const bodyDefault = launchBody({ ticket: 'WBS-1', repo: '/repo', autopilot: false });
    assert.ok(!bodyDefault.includes('provider:'));

    const bodyCodex = launchBody({ ticket: 'WBS-1', repo: '/repo', autopilot: true, provider: 'codex' });
    assert.ok(bodyCodex.includes('provider: codex'));

    const sched = await createSchedule({
      home,
      ticket: 'WBS-2',
      repo: '/repo',
      start_at: '2026-12-20T09:00:00Z',
      provider: 'antigravity',
    });
    assert.equal(sched.provider, 'antigravity');
    assert.ok(launchBody(sched).includes('provider: antigravity'));
  } finally {
    await fsp.rm(home, { recursive: true, force: true });
  }
});

test('overview includes active global provider and providers list', async () => {
  const home = await fsp.mkdtemp(path.join(os.tmpdir(), 'provider-ov-'));
  try {
    await writeProvider('codex', home);
    const ov = await overview({ home, workerList: async () => [] });
    assert.equal(ov.provider, 'codex');
    assert.ok(Array.isArray(ov.providers));
    assert.deepEqual(ov.providers.map((p) => p.id).sort(), ['antigravity', 'claude', 'codex']);
  } finally {
    await fsp.rm(home, { recursive: true, force: true });
  }
});

test('HTTP API: GET/POST /api/provider, POST /api/coordinator/restart, and POST /api/launch with provider', async () => {
  const home = await fsp.mkdtemp(path.join(os.tmpdir(), 'provider-http-'));
  await fsp.writeFile(path.join(home, 'coordinator.json'), JSON.stringify({ run_id: 'run_shared', terminal: 'term_coord', provider: 'claude' }));
  let sentBody = '';
  const restartCalls = [];
  const srv = await createServer({
    home,
    deliverRun: async (_cmd, args) => {
      const idx = args.indexOf('--body-file');
      if (idx >= 0 && args[idx + 1]) sentBody = await fsp.readFile(args[idx + 1], 'utf8');
      return { stdout: JSON.stringify({ ok: true, result: { messageId: 'msg_p1' } }), stderr: '' };
    },
    restartCoordinatorFn: async (opts) => {
      restartCalls.push(opts);
      return { ok: true, provider: opts.provider || 'codex', terminal: 'term_new', previous_terminal: 'term_coord' };
    },
    workerList: async () => [],
    repoList: async () => [{ name: 'app', path: '/tmp/app', default_branch: 'main' }],
    senderHandle: 'term_inbox',
  });
  await new Promise((r) => srv.server.listen(0, '127.0.0.1', r));
  const { port } = srv.server.address();
  const base = `http://127.0.0.1:${port}`;
  const req = async (p, opts = {}) => {
    const res = await fetch(base + p, {
      ...opts,
      headers: { 'X-Inbox-Token': srv.token, ...(opts.body ? { 'Content-Type': 'application/json' } : {}) },
    });
    return { status: res.status, body: await res.json() };
  };
  try {
    const g0 = await req('/api/provider');
    assert.equal(g0.status, 200);
    assert.equal(g0.body.provider, 'claude');

    const pBad = await req('/api/provider', { method: 'POST', body: JSON.stringify({ provider: 'invalid' }) });
    assert.equal(pBad.status, 400);

    const pOk = await req('/api/provider', { method: 'POST', body: JSON.stringify({ provider: 'codex' }) });
    assert.equal(pOk.status, 200);
    assert.equal(pOk.body.provider, 'codex');

    const st = await req('/api/state');
    assert.equal(st.status, 200);
    assert.equal(st.body.provider, 'codex');
    assert.equal(st.body.coordinator.provider, 'claude');

    const rs = await req('/api/coordinator/restart', { method: 'POST', body: JSON.stringify({ provider: 'codex' }) });
    assert.equal(rs.status, 200);
    assert.equal(rs.body.ok, true);
    assert.equal(rs.body.provider, 'codex');
    assert.equal(restartCalls.length, 1);

    const pAndRs = await req('/api/provider', { method: 'POST', body: JSON.stringify({ provider: 'antigravity', restart_coordinator: true, force: true }) });
    assert.equal(pAndRs.status, 200);
    assert.equal(pAndRs.body.provider, 'antigravity');
    assert.equal(pAndRs.body.restart.ok, true);
    assert.equal(restartCalls.length, 2);
    assert.equal(restartCalls[1].force, true);

    const launch = await req('/api/launch', {
      method: 'POST',
      body: JSON.stringify({ ticket: 'WBS-99', repo: '/tmp/app', provider: 'antigravity' }),
    });
    assert.equal(launch.status, 200);
    assert.ok(sentBody.includes('provider: antigravity'));
  } finally {
    await new Promise((r) => srv.server.close(r));
    await fsp.rm(home, { recursive: true, force: true });
  }
});
