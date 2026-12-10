import test from 'node:test';
import assert from 'node:assert/strict';
import fsp from 'node:fs/promises';
import os from 'node:os';
import path from 'node:path';

import { readDefaults, updateDefault, listStaleWorktrees, removeStaleWorktree } from '../lib/qol.mjs';
import { resumeWatchdog } from '../lib/overview.mjs';
import { createServer } from '../server.mjs';

test('defaults: upsert, normalize prefix, reject bad prefix, and delete', async () => {
  const home = await fsp.mkdtemp(path.join(os.tmpdir(), 'pipe-def-'));
  try {
    assert.deepEqual(await readDefaults(home), { prefixes: {} });
    const after = await updateDefault({ prefix: 'wbs', repo: '/repos/vnext', base_branch: 'VNEXT_DEV' }, home);
    assert.deepEqual(after.prefixes.WBS, { repo: '/repos/vnext', base_branch: 'VNEXT_DEV' });

    await assert.rejects(() => updateDefault({ prefix: '../bad', repo: '/x' }, home), (e) => e.code === 'BAD_VALUE');
    await assert.rejects(() => updateDefault({ prefix: 'ENG', repo: '' }, home), (e) => e.code === 'BAD_VALUE');

    const cleared = await updateDefault({ prefix: 'WBS', remove: true }, home);
    assert.deepEqual(cleared.prefixes, {});
  } finally {
    await fsp.rm(home, { recursive: true, force: true });
  }
});

test('resumeWatchdog resets paused/failures and clears watchdog notices', async () => {
  const home = await fsp.mkdtemp(path.join(os.tmpdir(), 'pipe-wd-'));
  try {
    await fsp.writeFile(path.join(home, 'watchdog.json'), JSON.stringify({ paused: true, failures: 2, last_launch_ms: 123 }), 'utf8');
    await fsp.writeFile(
      path.join(home, 'notices.jsonl'),
      JSON.stringify({ id: 'n1', kind: 'watchdog', message: 'paused', at: '2026-12-10T00:00:00Z' }) + '\n' +
      JSON.stringify({ id: 'n2', kind: 'coord', message: 'other', at: '2026-12-10T00:00:00Z' }) + '\n',
      'utf8',
    );
    const res = await resumeWatchdog(home);
    assert.equal(res.ok, true);
    assert.equal(res.paused, false);
    assert.equal(res.cleared_notices, 1);
    const wd = JSON.parse(await fsp.readFile(path.join(home, 'watchdog.json'), 'utf8'));
    assert.equal(wd.paused, false);
    assert.equal(wd.failures, 0);
    assert.equal(wd.last_launch_ms, 123);
  } finally {
    await fsp.rm(home, { recursive: true, force: true });
  }
});

test('listStaleWorktrees & removeStaleWorktree only allow finished-mission worktrees inside workspacesRoot', async () => {
  const tmp = await fsp.mkdtemp(path.join(os.tmpdir(), 'pipe-wt-'));
  const home = path.join(tmp, 'home');
  const wsRoot = path.join(tmp, 'workspaces');
  const doneWt = path.join(wsRoot, 'app', 'wbs-1');
  const activeWt = path.join(wsRoot, 'app', 'wbs-2');
  const outsideWt = path.join(tmp, 'outside-dir');
  try {
    await fsp.mkdir(path.join(home, 'app'), { recursive: true });
    await fsp.mkdir(doneWt, { recursive: true });
    await fsp.mkdir(activeWt, { recursive: true });
    await fsp.mkdir(outsideWt, { recursive: true });
    await fsp.writeFile(path.join(home, 'app', 'wbs-1.json'), JSON.stringify({
      id: 'wbs-1', ticket: 'WBS-1', stage: 'done', updated: '2026-12-10T01:00:00Z',
      stages: { worktree: { path: doneWt } },
    }));
    await fsp.writeFile(path.join(home, 'app', 'wbs-2.json'), JSON.stringify({
      id: 'wbs-2', ticket: 'WBS-2', stage: 'build', updated: '2026-12-10T02:00:00Z',
      stages: { worktree: { path: activeWt } },
    }));
    await fsp.writeFile(path.join(home, 'app', 'wbs-3.json'), JSON.stringify({
      id: 'wbs-3', ticket: 'WBS-3', stage: 'aborted', updated: '2026-12-10T03:00:00Z',
      stages: { worktree: { path: outsideWt } },
    }));

    const stale = await listStaleWorktrees({ home, workspacesRoot: wsRoot });
    assert.equal(stale.length, 1);
    assert.equal(stale[0].id, 'wbs-1');

    // Refuses active worktree and outside path
    await assert.rejects(() => removeStaleWorktree(activeWt, { home, workspacesRoot: wsRoot, run: async () => ({}) }), (e) => e.code === 'FORBIDDEN');
    await assert.rejects(() => removeStaleWorktree(outsideWt, { home, workspacesRoot: wsRoot, run: async () => ({}) }), (e) => e.code === 'FORBIDDEN');

    // Allows removing the stale done worktree
    const calls = [];
    const rmRes = await removeStaleWorktree(doneWt, {
      home,
      workspacesRoot: wsRoot,
      run: async (args) => { calls.push(args); return { ok: true }; },
    });
    assert.equal(rmRes.ok, true);
    assert.equal(calls.length, 1);
    assert.equal(calls[0][0], 'worktree');
    assert.equal(calls[0][1], 'rm');
  } finally {
    await fsp.rm(tmp, { recursive: true, force: true });
  }
});

test('server exposes /api/watchdog/resume, /api/defaults, /api/missions/:slug/:id/retry, and /api/worktrees/*', async () => {
  const tmp = await fsp.mkdtemp(path.join(os.tmpdir(), 'pipe-qol-srv-'));
  const home = path.join(tmp, 'home');
  const wsRoot = path.join(tmp, 'workspaces');
  const doneWt = path.join(wsRoot, 'app', 'wbs-9');
  await fsp.mkdir(path.join(home, 'app'), { recursive: true });
  await fsp.mkdir(doneWt, { recursive: true });
  await fsp.writeFile(path.join(home, 'coordinator.json'), JSON.stringify({ run_id: 'run_1', terminal: 'term_c' }));
  await fsp.writeFile(path.join(home, 'watchdog.json'), JSON.stringify({ paused: true, failures: 2 }));
  await fsp.writeFile(path.join(home, 'app', 'wbs-9.json'), JSON.stringify({
    id: 'wbs-9', ticket: 'WBS-9', stage: 'done', updated: '2026-12-10T01:00:00Z',
    stages: { worktree: { path: doneWt } },
  }));

  const sent = [];
  const srv = await createServer({
    home,
    workspacesRoot: wsRoot,
    senderHandle: 'term_inbox',
    workerList: async () => [],
    deliverRun: async (_cmd, args) => {
      sent.push(args);
      return { ok: true, stdout: JSON.stringify({ ok: true, result: { messageId: 'msg_retry_1' } }), stderr: '' };
    },
    worktreeRmRun: async () => ({ removed: true }),
  });
  await new Promise((r) => srv.server.listen(0, '127.0.0.1', r));
  const { port } = srv.server.address();
  const base = `http://127.0.0.1:${port}`;
  const hdr = { 'x-inbox-token': srv.token, 'content-type': 'application/json' };
  try {
    // State includes safe_to_restart & watchdog_paused
    const st1 = await (await fetch(base + '/api/state', { headers: hdr })).json();
    assert.equal(st1.coordinator.watchdog_paused, true);
    assert.equal(st1.coordinator.safe_to_restart, true);
    assert.equal(st1.coordinator.active_workers, 0);

    // Resume watchdog
    const wdRes = await fetch(base + '/api/watchdog/resume', { method: 'POST', headers: hdr });
    assert.equal(wdRes.status, 200);
    assert.equal((await wdRes.json()).paused, false);

    // Save & read defaults
    const dPost = await fetch(base + '/api/defaults', {
      method: 'POST', headers: hdr,
      body: JSON.stringify({ prefix: 'WBS', repo: '/repos/app', base_branch: 'main' }),
    });
    assert.equal(dPost.status, 200);
    const dGet = await (await fetch(base + '/api/defaults', { headers: hdr })).json();
    assert.equal(dGet.prefixes.WBS.repo, '/repos/app');

    // Retry mission stage
    const rtRes = await fetch(base + '/api/missions/app/wbs-9/retry', {
      method: 'POST', headers: hdr,
      body: JSON.stringify({ stage: 'precheck' }),
    });
    assert.equal(rtRes.status, 200);
    const rtBody = await rtRes.json();
    assert.equal(rtBody.message_id, 'msg_retry_1');
    assert.equal(sent.length, 1);

    // Stale worktrees list & cleanup
    const wtList = await (await fetch(base + '/api/worktrees/stale', { headers: hdr })).json();
    assert.equal(wtList.worktrees.length, 1);
    const wtRm = await fetch(base + '/api/worktrees/cleanup', {
      method: 'POST', headers: hdr,
      body: JSON.stringify({ path: wtList.worktrees[0].worktree_path }),
    });
    assert.equal(wtRm.status, 200);
  } finally {
    await new Promise((r) => srv.server.close(r));
    await fsp.rm(tmp, { recursive: true, force: true });
  }
});
