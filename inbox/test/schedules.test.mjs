import test from 'node:test';
import assert from 'node:assert/strict';
import fsp from 'node:fs/promises';
import os from 'node:os';
import path from 'node:path';
import { createServer } from '../server.mjs';

async function startTestServer({ deliverRun, repoList, senderHandle = 'term_inbox' } = {}) {
  const home = await fsp.mkdtemp(path.join(os.tmpdir(), 'inbox-sched-'));
  await fsp.writeFile(path.join(home, 'coordinator.json'), JSON.stringify({ run_id: 'run_shared', terminal: 'term_coord' }));
  const srv = await createServer({
    home,
    deliverRun: deliverRun || (async () => ({ stdout: JSON.stringify({ ok: true, result: { messageId: 'msg_ok' } }), stderr: '' })),
    workerList: async () => [],
    repoList: repoList || (async () => [{ name: 'field-app', path: '/tmp/field-app', default_branch: 'main' }]),
    senderHandle,
  });
  await new Promise((r) => srv.server.listen(0, '127.0.0.1', r));
  const { port } = srv.server.address();
  const base = `http://127.0.0.1:${port}`;
  const req = async (p, opts = {}) => {
    const res = await fetch(base + p, {
      ...opts,
      headers: { 'X-Inbox-Token': srv.token, ...(opts.body ? { 'Content-Type': 'application/json' } : {}), ...(opts.headers || {}) },
    });
    return { status: res.status, body: await res.json() };
  };
  const close = async () => {
    await new Promise((r) => srv.server.close(r));
    await fsp.rm(home, { recursive: true, force: true });
  };
  return { home, req, close };
}

test('GET /api/repos returns repo list and server saves inbox-terminal.json', async () => {
  const { home, req, close } = await startTestServer();
  try {
    const r = await req('/api/repos');
    assert.equal(r.status, 200);
    assert.equal(r.body.repos.length, 1);
    assert.equal(r.body.repos[0].name, 'field-app');
    const saved = JSON.parse(await fsp.readFile(path.join(home, 'inbox-terminal.json'), 'utf8'));
    assert.equal(saved.terminal, 'term_inbox');
  } finally {
    await close();
  }
});

test('POST /api/launch: immediate send and scheduled lifecycle (update, start-now, cancel)', async () => {
  const calls = [];
  const { req, close } = await startTestServer({
    deliverRun: async (cmd, args) => {
      const bfIdx = args.indexOf('--body-file');
      const body = bfIdx >= 0 ? await fsp.readFile(args[bfIdx + 1], 'utf8') : '';
      calls.push({ cmd, args, body });
      return { stdout: JSON.stringify({ ok: true, result: { messageId: 'msg_' + calls.length } }), stderr: '' };
    },
  });
  try {
    // validation
    assert.equal((await req('/api/launch', { method: 'POST', body: JSON.stringify({ repo: '/tmp/field-app' }) })).status, 400);
    assert.equal((await req('/api/launch', { method: 'POST', body: JSON.stringify({ ticket: 'WBS-1' }) })).status, 400);

    // immediate launch
    const nowRes = await req('/api/launch', {
      method: 'POST',
      body: JSON.stringify({ ticket: 'WBS-10', repo: '/tmp/field-app', autopilot: true }),
    });
    assert.equal(nowRes.status, 200);
    assert.equal(nowRes.body.mode, 'now');
    assert.equal(nowRes.body.message_id, 'msg_1');
    assert.match(calls[0].body, /ticket: WBS-10/);
    assert.match(calls[0].body, /autopilot: true/);

    // schedule for later
    const future = new Date(Date.now() + 3600_000).toISOString();
    const sRes = await req('/api/launch', {
      method: 'POST',
      body: JSON.stringify({ ticket: 'WBS-11', repo: '/tmp/field-app', start_at: future, autopilot: false }),
    });
    assert.equal(sRes.status, 200);
    assert.equal(sRes.body.mode, 'scheduled');
    const sid = sRes.body.schedule.id;

    // appears in /api/state schedules, NOT in missions
    const st = await req('/api/state');
    assert.equal(st.status, 200);
    assert.equal(st.body.missions.length, 0);
    assert.equal(st.body.schedules.length, 1);
    assert.equal(st.body.schedules[0].id, sid);

    // update autopilot
    const uRes = await req(`/api/schedules/${sid}/update`, { method: 'POST', body: JSON.stringify({ autopilot: true }) });
    assert.equal(uRes.status, 200);
    assert.equal(uRes.body.schedule.autopilot, true);

    // start-now sends and marks sent
    const goRes = await req(`/api/schedules/${sid}/start-now`, { method: 'POST', body: '{}' });
    assert.equal(goRes.status, 200);
    assert.equal(goRes.body.schedule.status, 'sent');
    assert.equal(calls.length, 2);
    assert.match(calls[1].body, /autopilot: true/);

    // cancel already-sent returns 409
    const cRes = await req(`/api/schedules/${sid}/cancel`, { method: 'POST', body: '{}' });
    assert.equal(cRes.status, 409);

    // second schedule -> cancel succeeds
    const s2 = await req('/api/launch', {
      method: 'POST',
      body: JSON.stringify({ prompt: 'fix crash', repo: '/tmp/field-app', start_at: future }),
    });
    const c2 = await req(`/api/schedules/${s2.body.schedule.id}/cancel`, { method: 'POST', body: '{}' });
    assert.equal(c2.status, 200);
    assert.equal(c2.body.schedule.status, 'canceled');
  } finally {
    await close();
  }
});

test('POST /api/missions & /api/epics autopilot toggle sends outside_ask', async () => {
  const calls = [];
  const { req, close } = await startTestServer({
    deliverRun: async (cmd, args) => {
      const bfIdx = args.indexOf('--body-file');
      const body = bfIdx >= 0 ? await fsp.readFile(args[bfIdx + 1], 'utf8') : '';
      calls.push(body);
      return { stdout: JSON.stringify({ ok: true, result: { messageId: 'msg_ap' } }), stderr: '' };
    },
  });
  try {
    const r1 = await req('/api/missions/field-app/wbs-1/autopilot', { method: 'POST', body: JSON.stringify({ autopilot: true }) });
    assert.equal(r1.status, 200);
    assert.equal(calls[0], 'Set autopilot on for mission field-app/wbs-1');

    const r2 = await req('/api/epics/field-app/ep-1/autopilot', { method: 'POST', body: JSON.stringify({ autopilot: false }) });
    assert.equal(r2.status, 200);
    assert.equal(calls[1], 'Set autopilot off for epic field-app/ep-1');

    const bad = await req('/api/missions/field-app/wbs-1/autopilot', { method: 'POST', body: JSON.stringify({ autopilot: 'yes' }) });
    assert.equal(bad.status, 400);
  } finally {
    await close();
  }
});

test('launchBody formats multi-ticket bundles with optional group_name', async () => {
  const { launchBody, parseTicketList } = await import('../lib/schedules.mjs');
  assert.deepEqual(parseTicketList('WBS-101, WBS-102 wbs-101 WBS-103'), ['WBS-101', 'WBS-102', 'WBS-103']);
  const bundleText = launchBody({
    ticket: 'WBS-101, WBS-102, WBS-103',
    group_name: 'job-detail-fixes',
    repo: '/repo/app',
    autopilot: true,
  });
  assert.match(bundleText, /tickets: WBS-101, WBS-102, WBS-103/);
  assert.match(bundleText, /group_name: job-detail-fixes/);
  assert.doesNotMatch(bundleText, /^ticket:/m);

  const singleText = launchBody({ ticket: 'WBS-101', repo: '/repo/app' });
  assert.match(singleText, /^ticket: WBS-101$/m);
  assert.doesNotMatch(singleText, /^tickets:/m);
});
