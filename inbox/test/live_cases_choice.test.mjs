// Live cases are chosen for one start: a mission, a bundle or an epic. The choice goes from the launch form to the ask of the coordinator.
import test from 'node:test';
import assert from 'node:assert/strict';
import fsp from 'node:fs/promises';
import os from 'node:os';
import path from 'node:path';
import { createServer } from '../server.mjs';
import { createBridge } from '../bridge.mjs';
import { launchBody } from '../lib/schedules.mjs';
import { overview } from '../lib/overview.mjs';

const LINE = /^flow: live_cases=on$/m;
const mkTmp = (name) => fsp.mkdtemp(path.join(os.tmpdir(), name));
const listen = async (srv) => {
  await new Promise((r) => srv.listen(0, '127.0.0.1', r));
  return 'http://127.0.0.1:' + srv.address().port;
};
const fakeDeliver = (bodies) => async (cmd, args) => {
  bodies.push(await fsp.readFile(args[args.indexOf('--body-file') + 1], 'utf8'));
  return { stdout: JSON.stringify({ ok: true, result: { messageId: 'msg_' + bodies.length } }), stderr: '' };
};
const poster = (base, token) => async (p, body) => {
  const res = await fetch(base + p, { method: 'POST', headers: { 'content-type': 'application/json', 'x-inbox-token': token }, body: JSON.stringify(body) });
  return { status: res.status, body: await res.json() };
};

test('launchBody: one line when live cases are chosen, else the text of before', () => {
  const plain = launchBody({ ticket: 'WBS-1', repo: '/r' });
  assert.doesNotMatch(plain, /flow:/);
  assert.equal(launchBody({ ticket: 'WBS-1', repo: '/r', live_cases: false }), plain);
  assert.equal(launchBody({ ticket: 'WBS-1', repo: '/r', live_cases: true }), plain + '\nflow: live_cases=on');
  assert.match(launchBody({ ticket: 'WBS-1, WBS-2', repo: '/r', live_cases: true }), LINE);
});

test('POST /api/launch: now and scheduled; only true counts; the schedule keeps the choice', async () => {
  const home = await mkTmp('live-choice-');
  await fsp.writeFile(path.join(home, 'coordinator.json'), JSON.stringify({ run_id: 'run_shared' }));
  const bodies = [];
  const srv = await createServer({ home, deliverRun: fakeDeliver(bodies), workerList: async () => [], repoList: async () => [], senderHandle: 'term_inbox' });
  try {
    const post = poster(await listen(srv.server), srv.token);
    for (const [live_cases, on] of [[true, true], [false, false], [undefined, false], ['true', false], [1, false]]) {
      const r = await post('/api/launch', { ticket: 'WBS-1', repo: '/tmp/app', live_cases });
      assert.equal(r.status, 200);
      assert.equal(LINE.test(bodies.at(-1)), on, String(live_cases));
      assert.equal(r.body.live_cases === true, on, 'the answer says what was sent: ' + String(live_cases));
    }
    const start_at = new Date(Date.now() + 3600_000).toISOString();
    const chosen = await post('/api/launch', { ticket: 'WBS-2', repo: '/tmp/app', start_at, live_cases: true });
    assert.equal(chosen.body.schedule.live_cases, true);
    await post('/api/schedules/' + chosen.body.schedule.id + '/update', { autopilot: true });
    assert.equal((await post('/api/schedules/' + chosen.body.schedule.id + '/start-now', {})).status, 200);
    assert.match(bodies.at(-1), LINE);
    const plain = await post('/api/launch', { ticket: 'WBS-3', repo: '/tmp/app', start_at });
    assert.equal('live_cases' in plain.body.schedule, false);
  } finally {
    await new Promise((r) => srv.server.close(r));
    await fsp.rm(home, { recursive: true, force: true });
  }
});

test('hub: the choice reaches the coordinator of the Mac, sent now, scheduled, and from the queue', async () => {
  const hubHome = await mkTmp('live-choice-hub-');
  const macHome = await mkTmp('live-choice-mac-');
  await fsp.writeFile(path.join(macHome, 'coordinator.json'), JSON.stringify({ run_id: 'run_mac' }));
  const bodies = [];
  const hub = await createServer({ home: hubHome, mode: 'hub', offlineAfterMs: 60_000 });
  const base = await listen(hub.server);
  const bridge = createBridge({
    hubUrl: base, bridgeToken: hub.bridgeToken, machineId: 'mac-1', machineName: 'Mac 1', home: macHome, maxMissions: 5,
    repos: [{ name: 'app', path: '/tmp/app' }], workerList: async () => [], deliverRun: fakeDeliver(bodies), heartbeatMs: 60_000,
  });
  try {
    await bridge.start();
    const post = poster(base, hub.token);
    const now = await post('/api/launch', { machine_id: 'mac-1', ticket: 'WBS-1', repo: 'app', live_cases: true });
    assert.equal(now.status, 200);
    assert.equal(now.body.live_cases, true); // an older bridge does not send this back
    assert.match(bodies.at(-1), LINE);
    const plain = await post('/api/launch', { machine_id: 'mac-1', ticket: 'WBS-2', repo: 'app' });
    assert.equal('live_cases' in plain.body, false);
    assert.doesNotMatch(bodies.at(-1), /flow:/);

    const start_at = new Date(Date.now() + 3600_000).toISOString();
    const later = await post('/api/launch', { machine_id: 'mac-1', ticket: 'WBS-3', repo: 'app', start_at, live_cases: true });
    assert.equal(later.body.schedule.live_cases, true);

    await post('/api/fleet/scheduler', { enabled: true, default_max_missions: 5, wait: true });
    const before = bodies.length;
    await post('/api/launch', { machine_id: '__queue__', ticket: 'WBS-4', repo: 'app', live_cases: true });
    for (let i = 0; i < 50 && bodies.length === before; i++) await new Promise((r) => setTimeout(r, 30));
    assert.match(bodies.at(-1), /^ticket: WBS-4$/m);
    assert.match(bodies.at(-1), LINE);
    const queue = async () => (await (await fetch(base + '/api/fleet/queue?all=1', { headers: { 'x-inbox-token': hub.token } })).json()).queue;
    const sent = (await queue()).find((x) => x.ticket === 'WBS-4');
    assert.deepEqual([sent.status, sent.live_cases, 'live_cases_lost' in sent], ['dispatched', true, false]);

    // a bridge from before this choice: it sends the work and answers without live_cases
    const withoutAnswer = (url, o) => {
      if (!/\/commands\/[^/]+\/ack$/.test(String(url))) return fetch(url, o);
      const b = JSON.parse(o.body);
      if (b.result) delete b.result.live_cases;
      return fetch(url, { ...o, body: JSON.stringify(b) });
    };
    const old = createBridge({
      hubUrl: base, bridgeToken: hub.bridgeToken, machineId: 'mac-old', machineName: 'Mac old', home: macHome, maxMissions: 5, singleInstance: false,
      repos: [{ name: 'app', path: '/tmp/app' }], workerList: async () => [], deliverRun: fakeDeliver(bodies), heartbeatMs: 60_000, fetchImpl: withoutAnswer,
    });
    try {
      await old.start();
      await post('/api/fleet/scheduler', { enabled: false });
      const q = await post('/api/launch', { machine_id: '__queue__', ticket: 'WBS-5', repo: 'app', live_cases: true });
      await post('/api/fleet/queue/' + encodeURIComponent(q.body.item.id) + '/assign', { machine_id: 'mac-old', wait: true });
      const lost = (await queue()).find((x) => x.ticket === 'WBS-5');
      assert.deepEqual([lost.status, lost.live_cases_lost], ['dispatched', true]);
    } finally { await old.stop(); }
  } finally {
    await bridge.stop();
    await new Promise((r) => hub.server.close(r));
    await fsp.rm(hubHome, { recursive: true, force: true });
    await fsp.rm(macHome, { recursive: true, force: true });
  }
});

test('the lists say which missions and epics have live cases', async () => {
  const home = await mkTmp('live-choice-list-');
  const old = process.env.PIPELINE_HOME;
  process.env.PIPELINE_HOME = home;
  try {
    await fsp.mkdir(path.join(home, 'APP'), { recursive: true });
    await fsp.mkdir(path.join(home, 'epics', 'APP'), { recursive: true });
    const on = { live_cases: true };
    const m = (id, flow, more = {}) => ({ id, ticket: id, title: id, repo_slug: 'APP', stage: 'build', stages: {}, updated: new Date().toISOString(), epic: 'e1', ...(flow === undefined ? {} : { flow }), ...more });
    const dropped = { stages: { build: { status: 'active', live: 'skipped' } } };
    for (const [id, flow, more] of [['on', on], ['off', { live_cases: false }], ['old', undefined], ['bad', 'live_cases'], ['dropped', on, { ...dropped, cases_hash: '' }], ['kept', on, { ...dropped, cases_hash: 'abc' }]]) {
      await fsp.writeFile(path.join(home, 'APP', id + '.json'), JSON.stringify(m(id, flow, more)));
    }
    const e = { id: 'e1', ticket: 'E1', title: 'E', status: 'building', children: ['on'], updated: new Date().toISOString(), flow: { live_cases: true } };
    await fsp.writeFile(path.join(home, 'epics', 'APP', 'e1.json'), JSON.stringify(e));
    const o = await overview({ workerList: async () => [], listItems: async () => [] });
    assert.deepEqual(Object.fromEntries(o.missions.map((x) => [x.id, x.live_cases])), { on: true, off: false, old: false, bad: false, dropped: false, kept: true });
    assert.equal(o.epics.find((x) => x.id === 'e1').live_cases, true);
  } finally {
    if (old === undefined) delete process.env.PIPELINE_HOME; else process.env.PIPELINE_HOME = old;
    await fsp.rm(home, { recursive: true, force: true });
  }
});

test('the form knows from the answer that the choice was lost', async () => {
  const html = await fsp.readFile(new URL('../public/index.html', import.meta.url), 'utf8');
  const from = html.indexOf('// ---------- live cases choice (pure rules'), to = html.indexOf('// ---------- end of live cases choice');
  assert.ok(from > 0 && to > from);
  const { liveCasesLost } = new Function(html.slice(from, to) + '; return { liveCasesLost };')();
  const item = { id: 'q1', status: 'dispatched' };
  for (const [what, answer, lost] of [
    ['sent', { ok: true, mode: 'now', live_cases: true }, false],
    ['scheduled', { ok: true, schedule: { live_cases: true } }, false],
    ['sent by an older server or bridge', { ok: true, mode: 'now', message_id: 'm' }, true],
    ['scheduled by an older one', { ok: true, schedule: { id: 's' } }, true],
    ['waits in the queue', { ok: true, mode: 'queued', item: { ...item, live_cases: true } }, false],
    ['queue of an older hub', { ok: true, mode: 'queued', item }, true],
    ['queue, sent by an older bridge', { ok: true, item: { ...item, live_cases: true, live_cases_lost: true } }, true],
    ['the Mac did not answer yet', { ok: true, queued: true, command_id: 'c' }, false],
  ]) assert.equal(liveCasesLost(true, answer), lost, what);
  assert.equal(liveCasesLost(false, { ok: true, mode: 'now' }), false);
  assert.equal(liveCasesLost(true, null), true);
});

test('the form has the choice, and it is off each time the form opens', async () => {
  const html = await fsp.readFile(new URL('../public/index.html', import.meta.url), 'utf8');
  assert.match(html, /<input id="lm-live" type="checkbox"> Live cases/);
  const open = html.slice(html.indexOf('async function openLaunchModal('), html.indexOf('async function openLaunchModal(') + 900);
  assert.match(open, /\$\("lm-live"\)\.checked = false/);
  assert.match(html, /const live_cases = \$\("lm-live"\)\.checked/);
  assert.match(html, /if \(liveCasesLost\(live_cases, r\.body\)\)/);
});
