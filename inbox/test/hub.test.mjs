// Phase 1 Hub mode + Mac Bridge tests. Node 24 built-ins only.
import test from 'node:test';
import assert from 'node:assert/strict';
import fsp from 'node:fs/promises';
import os from 'node:os';
import path from 'node:path';

import {
  isValidMachineId, isValidSyncRelPath, ingestHeartbeat, ingestSync,
  listMachines, hubOverview, hubMissionDetail, hubHealth, selectMachine,
} from '../lib/hub.mjs';
import { createServer, DETAIL_CSP } from '../server.mjs';
import { createBridge, sanitizeMachineId, loadBridgeConfig } from '../bridge.mjs';
import { resetLinearCache } from '../lib/linear.mjs';

async function mkTmp(prefix) {
  return fsp.mkdtemp(path.join(os.tmpdir(), prefix));
}

function sampleMission(id, { slug = 'demo', ticket = 'ENG-1', title = 'Fix bug', stage = 'build', updated = new Date().toISOString() } = {}) {
  return {
    id,
    repo_slug: slug,
    ticket,
    title,
    stage,
    run_id: 'run_' + id,
    dispatches: ['disp_' + id],
    created: updated,
    updated,
    stages: { [stage]: { status: 'active' } },
    events: [{ at: updated, text: 'started ' + stage }],
  };
}

function sampleItem(id, missionId, { slug = 'demo', created = new Date().toISOString() } = {}) {
  return {
    id,
    created,
    updated: created,
    station: 'review',
    mission: { repo_slug: slug, id: missionId, ticket: 'ENG-1', title: 'Fix bug' },
    question: 'Approve approach?',
    options: ['Yes', 'No'],
    recommendation: 'Yes',
    detail_path: null,
    route: { kind: 'outside_ask', run_id: 'run_' + missionId },
    status: 'open',
    answer: null,
    delivery: null,
    closed_reason: null,
  };
}

test('isValidMachineId & isValidSyncRelPath reject traversal and secrets', () => {
  assert.equal(isValidMachineId('mac-studio-1'), true);
  assert.equal(isValidMachineId('phuc_mbp.01'), true);
  assert.equal(isValidMachineId('../evil'), false);
  assert.equal(isValidMachineId(''), false);

  assert.equal(isValidSyncRelPath('demo/m1.json'), true);
  assert.equal(isValidSyncRelPath('epics/demo/e1.json'), true);
  assert.equal(isValidSyncRelPath('escalations/20261210-m1.json'), true);
  assert.equal(isValidSyncRelPath('notices.jsonl'), true);
  assert.equal(isValidSyncRelPath('metrics.jsonl'), true);
  assert.equal(isValidSyncRelPath('files/demo/e1/order.json'), true);

  assert.equal(isValidSyncRelPath('inbox-token'), false);
  assert.equal(isValidSyncRelPath('bridge-token'), false);
  assert.equal(isValidSyncRelPath('escalations/x.lock'), false);
  assert.equal(isValidSyncRelPath('../etc/passwd'), false);
  assert.equal(isValidSyncRelPath('/abs/path.json'), false);
  assert.equal(isValidSyncRelPath('files/demo/m1/secret.txt'), false);
  assert.equal(sanitizeMachineId('Phuc MacBook.local'), 'Phuc-MacBook');
});

test('hubOverview aggregates two Macs, tracks online/offline status, and supports machineFilter', async () => {
  const hubHome = await mkTmp('hub-unit-');
  const t0 = Date.parse('2026-12-10T10:00:00.000Z');
  const t1 = t0 + 60_000; // 60s later (> 45s offline threshold)

  try {
    // Mac-1 syncs at t0 (will be offline at t1)
    await ingestSync(hubHome, {
      machine_id: 'mac-1',
      name: 'MacBook Pro',
      full: true,
      files: {
        'repo-a/m1.json': JSON.stringify(sampleMission('m1', { slug: 'repo-a', ticket: 'ENG-10', updated: new Date(t0).toISOString() })),
        'escalations/item-1.json': JSON.stringify(sampleItem('item-1', 'm1', { slug: 'repo-a', created: new Date(t0).toISOString() })),
      },
      workers: { run_m1: [{ dispatchId: 'disp_m1', state: 'running', liveness: 'live', agent: 'claude', terminal: 'term_1' }] },
    }, { now: () => t0 });

    // Mac-2 syncs at t1 (online at t1)
    await ingestSync(hubHome, {
      machine_id: 'mac-2',
      name: 'Cloud Mac',
      full: true,
      files: {
        'repo-b/m2.json': JSON.stringify(sampleMission('m2', { slug: 'repo-b', ticket: 'ENG-20', updated: new Date(t1).toISOString() })),
        'metrics.jsonl': JSON.stringify({
          kind: 'line', id: 'line-1', at: new Date(t1).toISOString(),
          mission: { repo_slug: 'repo-b', id: 'm2', ticket: 'ENG-20', title: 'Fix bug' },
          merged_at: new Date(t1).toISOString(), merge_sha: 'abc123',
        }) + '\n',
      },
      workers: { run_m2: [{ dispatchId: 'disp_m2', state: 'running', liveness: 'live', agent: 'codex', terminal: 'term_2' }] },
    }, { now: () => t1 });

    const ov = await hubOverview(hubHome, { now: () => t1, offlineAfterMs: 45_000 });
    assert.equal(ov.mode, 'hub');
    assert.equal(ov.machines.length, 2);

    const m1Machine = ov.machines.find((m) => m.id === 'mac-1');
    const m2Machine = ov.machines.find((m) => m.id === 'mac-2');
    assert.equal(m1Machine.status, 'offline');
    assert.equal(m2Machine.status, 'online');
    assert.equal(ov.coordinator.online_machines, 1);
    assert.equal(ov.coordinator.total_machines, 2);

    // Both missions visible, tagged with machine metadata; offline Mac's workers are not reported as live
    assert.equal(ov.missions.length, 2);
    assert.equal(ov.missions.find((m) => m.id === 'm1').machine_id, 'mac-1');
    assert.equal(ov.missions.find((m) => m.id === 'm1').machine_status, 'offline');
    assert.equal(ov.missions.find((m) => m.id === 'm2').machine_id, 'mac-2');
    assert.equal(ov.items.length, 1);
    assert.equal(ov.items[0].machine_id, 'mac-1');
    assert.equal(ov.workers.length, 1);
    assert.equal(ov.workers[0].machine_id, 'mac-2');

    // Filtered to mac-2 only
    const ov2 = await hubOverview(hubHome, { now: () => t1, offlineAfterMs: 45_000, machineFilter: 'mac-2' });
    assert.equal(ov2.machines.length, 2); // full machine list stays visible for the sidebar
    assert.equal(ov2.missions.length, 1);
    assert.equal(ov2.missions[0].id, 'm2');
    assert.equal(ov2.items.length, 0);

    // Detail lookup & health aggregation
    const det = await hubMissionDetail(hubHome, 'repo-a', 'm1', { now: () => t1 });
    assert.equal(det.machine_id, 'mac-1');
    assert.equal(det.mission.ticket, 'ENG-10');

    const h = await hubHealth(hubHome, { now: () => t1 });
    assert.equal(h.lines.length, 1);
    assert.equal(h.lines[0].machine_id, 'mac-2');

    // Full sync prunes deleted files
    const pruned = await ingestSync(hubHome, { machine_id: 'mac-1', full: true, files: {} }, { now: () => t1 });
    assert.equal(pruned.deleted, 2);
    const machines = await listMachines(hubHome, { now: () => t1 });
    assert.equal(machines.find((m) => m.id === 'mac-1').status, 'online');
  } finally {
    await fsp.rm(hubHome, { recursive: true, force: true });
  }
});

test('Hub HTTP server + Mac Bridge end-to-end sync, auth, SSE, and Phase 1 read-only guard', async () => {
  const hubHome = await mkTmp('hub-srv-');
  const macHome = await mkTmp('mac-home-');
  let srv;
  let bridge;

  try {
    // Seed Mac-1's local ~/.claude/pipeline
    await fsp.mkdir(path.join(macHome, 'app'), { recursive: true });
    await fsp.writeFile(
      path.join(macHome, 'app', 'm100.json'),
      JSON.stringify(sampleMission('m100', { slug: 'app', ticket: 'WBS-100', title: 'Initial mission' }), null, 2),
      'utf8',
    );

    const created = await createServer({ home: hubHome, mode: 'hub' });
    srv = created.server;
    await new Promise((r) => srv.listen(0, '127.0.0.1', r));
    const { port } = srv.address();
    const base = 'http://127.0.0.1:' + port;

    // 1. /healthz works without auth
    const hz = await fetch(base + '/healthz');
    assert.equal(hz.status, 200);
    const hzBody = await hz.json();
    assert.equal(hzBody.ok, true);
    assert.equal(hzBody.mode, 'hub');
    assert.equal(typeof hzBody.version, 'string');

    // 2. Bridge endpoint rejects bad token
    const badBridge = await fetch(base + '/api/fleet/heartbeat', {
      method: 'POST',
      headers: { 'content-type': 'application/json', authorization: 'Bearer wrong' },
      body: JSON.stringify({ machine_id: 'mac-e2e' }),
    });
    assert.equal(badBridge.status, 403);

    // 3. Unsupported local-only endpoints return 501 in Hub mode
    const ro = await fetch(base + '/api/worktrees/cleanup', {
      method: 'POST',
      headers: { 'content-type': 'application/json', 'x-inbox-token': created.token },
      body: JSON.stringify({ path: '/tmp/wt' }),
    });
    assert.equal(ro.status, 501);
    assert.equal((await ro.json()).error, 'not_supported_in_hub_mode');

    // 4. Start Mac Bridge -> Hub
    bridge = createBridge({
      hubUrl: base,
      bridgeToken: created.bridgeToken,
      machineId: 'mac-e2e',
      machineName: 'E2E Mac',
      home: macHome,
      heartbeatMs: 60_000,
      debounceMs: 50,
      workerList: async () => [],
    });
    await bridge.start();

    // 5. Dashboard /api/state sees the synced Mac & mission
    const stRes = await fetch(base + '/api/state', { headers: { 'x-inbox-token': created.token } });
    assert.equal(stRes.status, 200);
    const st = await stRes.json();
    assert.equal(st.mode, 'hub');
    assert.equal(st.machines.length, 1);
    assert.equal(st.machines[0].id, 'mac-e2e');
    assert.equal(st.machines[0].status, 'online');
    assert.equal(st.missions.length, 1);
    assert.equal(st.missions[0].id, 'm100');

    // 6. Delta sync: add a second mission on Mac -> bridge pushes -> Hub serves it
    await fsp.writeFile(
      path.join(macHome, 'app', 'm101.json'),
      JSON.stringify(sampleMission('m101', { slug: 'app', ticket: 'WBS-101', title: 'Second mission' }), null, 2),
      'utf8',
    );
    await bridge.syncDelta(['app/m101.json']);

    const st2 = await (await fetch(base + '/api/state', { headers: { 'x-inbox-token': created.token } })).json();
    assert.equal(st2.missions.length, 2);

    // 7. Mission detail route works in Hub mode
    const md = await fetch(base + '/api/missions/app/m101?machine=mac-e2e', { headers: { 'x-inbox-token': created.token } });
    assert.equal(md.status, 200);
    const mdBody = await md.json();
    assert.equal(mdBody.machine_id, 'mac-e2e');
    assert.equal(mdBody.mission.ticket, 'WBS-101');

    // 8. Delete propagation
    await fsp.rm(path.join(macHome, 'app', 'm100.json'));
    await bridge.syncDelta(['app/m100.json']);
    const st3 = await (await fetch(base + '/api/state', { headers: { 'x-inbox-token': created.token } })).json();
    assert.equal(st3.missions.length, 1);
    assert.equal(st3.missions[0].id, 'm101');
  } finally {
    if (bridge) bridge.stop();
    if (srv) await new Promise((r) => srv.close(r));
    await fsp.rm(hubHome, { recursive: true, force: true });
    await fsp.rm(macHome, { recursive: true, force: true });
  }
});

test('Phase 2 E2E: manual dispatch to chosen Mac, auto-routed escalation answer, and offline guard', async () => {
  const hubHome = await mkTmp('hub-p2-');
  const mac1Home = await mkTmp('mac1-p2-');
  const mac2Home = await mkTmp('mac2-p2-');
  let srv;
  let b1;
  let b2;

  try {
    // Seed Mac-1 with coordinator.json + an open escalation item
    await fsp.writeFile(path.join(mac1Home, 'coordinator.json'), JSON.stringify({ run_id: 'run_mac1' }), 'utf8');
    await fsp.mkdir(path.join(mac1Home, 'escalations'), { recursive: true });
    await fsp.writeFile(
      path.join(mac1Home, 'escalations', 'item-42.json'),
      JSON.stringify(sampleItem('item-42', 'm1', { slug: 'app' }), null, 2),
      'utf8',
    );
    // Seed Mac-2 with coordinator.json
    await fsp.writeFile(path.join(mac2Home, 'coordinator.json'), JSON.stringify({ run_id: 'run_mac2' }), 'utf8');

    const created = await createServer({ home: hubHome, mode: 'hub', offlineAfterMs: 60_000 });
    srv = created.server;
    await new Promise((r) => srv.listen(0, '127.0.0.1', r));
    const { port } = srv.address();
    const base = 'http://127.0.0.1:' + port;

    const mac1Calls = [];
    const mac2Calls = [];
    const fakeDeliver = (bucket, prefix) => async (cmd, args) => {
      const idx = args.indexOf('--body-file');
      const bodyText = idx >= 0 ? await fsp.readFile(args[idx + 1], 'utf8') : '';
      bucket.push({ cmd, args, bodyText });
      return { stdout: JSON.stringify({ ok: true, result: { messageId: prefix + '_msg_' + bucket.length } }) };
    };

    b1 = createBridge({
      hubUrl: base,
      bridgeToken: created.bridgeToken,
      machineId: 'mac-1',
      machineName: 'MacBook 1',
      home: mac1Home,
      repos: [{ name: 'app', path: '/Users/alice/app' }],
      workerList: async () => [],
      deliverRun: fakeDeliver(mac1Calls, 'm1'),
      heartbeatMs: 60_000,
    });
    b2 = createBridge({
      hubUrl: base,
      bridgeToken: created.bridgeToken,
      machineId: 'mac-2',
      machineName: 'Cloud Mac 2',
      home: mac2Home,
      repos: [{ name: 'app', path: '/Users/bob/app' }],
      workerList: async () => [],
      deliverRun: fakeDeliver(mac2Calls, 'm2'),
      heartbeatMs: 60_000,
    });
    await b1.start();
    await b2.start();
    // Give SSE streams a brief moment to attach
    await new Promise((r) => setTimeout(r, 80));

    // 1. GET /api/repos returns deduplicated repos from connected Macs
    const reposRes = await fetch(base + '/api/repos', { headers: { 'x-inbox-token': created.token } });
    assert.equal(reposRes.status, 200);
    const reposBody = await reposRes.json();
    assert.equal(reposBody.repos.length, 1);
    assert.equal(reposBody.repos[0].name, 'app');

    // 2. Manual dispatch without machine_id when 2 Macs are online -> 400 machine_id_required
    const noTarget = await fetch(base + '/api/launch', {
      method: 'POST',
      headers: { 'content-type': 'application/json', 'x-inbox-token': created.token },
      body: JSON.stringify({ ticket: 'WBS-900', repo: '/Users/alice/app' }),
    });
    assert.equal(noTarget.status, 400);
    assert.equal((await noTarget.json()).error, 'machine_id_required');

    // 3. Manual dispatch targeting mac-2 -> resolves Mac-2's local repo path & runs on Mac-2 only
    const launchRes = await fetch(base + '/api/launch', {
      method: 'POST',
      headers: { 'content-type': 'application/json', 'x-inbox-token': created.token },
      body: JSON.stringify({ machine_id: 'mac-2', ticket: 'WBS-900', repo: '/Users/alice/app' }),
    });
    assert.equal(launchRes.status, 200);
    const launchBody = await launchRes.json();
    assert.equal(launchBody.ok, true);
    assert.equal(launchBody.machine_id, 'mac-2');
    assert.equal(launchBody.message_id, 'm2_msg_1');
    assert.equal(mac1Calls.length, 0);
    assert.equal(mac2Calls.length, 1);
    assert.ok(mac2Calls[0].args.includes('run:run_mac2'));
    assert.ok(mac2Calls[0].bodyText.includes('/Users/bob/app'), 'Mac-2 should resolve repo to its own local path');

    // 4. Answer escalation item-42 without specifying machine_id -> Hub auto-routes to Mac-1
    const ansRes = await fetch(base + '/api/items/item-42/answer', {
      method: 'POST',
      headers: { 'content-type': 'application/json', 'x-inbox-token': created.token },
      body: JSON.stringify({ text: 'Ship it' }),
    });
    assert.equal(ansRes.status, 200);
    const ansBody = await ansRes.json();
    assert.equal(ansBody.machine_id, 'mac-1');
    assert.equal(ansBody.item.status, 'answered');
    assert.equal(ansBody.item.answer.text, 'Ship it');
    assert.equal(mac1Calls.length, 1);

    // 5. Command history shows both succeeded commands
    const cmdsRes = await fetch(base + '/api/fleet/commands', { headers: { 'x-inbox-token': created.token } });
    assert.equal(cmdsRes.status, 200);
    const cmdsBody = await cmdsRes.json();
    assert.equal(cmdsBody.commands.length, 2);
    assert.ok(cmdsBody.commands.every((c) => c.status === 'succeeded'));

    // 6. Dispatch to an offline Mac -> 409 machine_offline
    await ingestHeartbeat(hubHome, { machine_id: 'mac-offline', name: 'Offline Mac' }, { now: () => Date.now() - 120_000 });
    const offRes = await fetch(base + '/api/launch', {
      method: 'POST',
      headers: { 'content-type': 'application/json', 'x-inbox-token': created.token },
      body: JSON.stringify({ machine_id: 'mac-offline', ticket: 'WBS-901', repo: 'app' }),
    });
    assert.equal(offRes.status, 409);
    assert.equal((await offRes.json()).error, 'machine_offline');
  } finally {
    if (b1) b1.stop();
    if (b2) b2.stop();
    if (srv) await new Promise((r) => srv.close(r));
    await fsp.rm(hubHome, { recursive: true, force: true });
    await fsp.rm(mac1Home, { recursive: true, force: true });
    await fsp.rm(mac2Home, { recursive: true, force: true });
  }
});

test('Phase 3 E2E: drain+checkpoint, cross-Mac mission transfer, and stale-owner fencing on wake-up', async () => {
  const hubHome = await mkTmp('hub-p3-');
  const mac1Home = await mkTmp('mac1-p3-');
  const mac2Home = await mkTmp('mac2-p3-');
  let srv;
  let b1;
  let b2;

  try {
    await fsp.writeFile(path.join(mac1Home, 'coordinator.json'), JSON.stringify({ run_id: 'run_mac1' }), 'utf8');
    await fsp.writeFile(path.join(mac2Home, 'coordinator.json'), JSON.stringify({ run_id: 'run_mac2' }), 'utf8');

    const m50 = {
      ...sampleMission('m50', { slug: 'app', ticket: 'WBS-50', title: 'Transferable mission', stage: 'build' }),
      repo: '/Users/alice/app',
      base_branch: 'main',
      run_id: 'run_mac1',
      stages: {
        worktree: { status: 'done', path: '/Users/alice/wt/m50', branch: 'feat/m50' },
        build: { status: 'active' },
      },
    };
    await fsp.mkdir(path.join(mac1Home, 'app'), { recursive: true });
    await fsp.writeFile(path.join(mac1Home, 'app', 'm50.json'), JSON.stringify(m50, null, 2), 'utf8');

    const created = await createServer({ home: hubHome, mode: 'hub', offlineAfterMs: 60_000 });
    srv = created.server;
    await new Promise((r) => srv.listen(0, '127.0.0.1', r));
    const { port } = srv.address();
    const base = 'http://127.0.0.1:' + port;

    const checkpoints = [];
    const fetches = [];
    const mac2Deliveries = [];

    b1 = createBridge({
      hubUrl: base,
      bridgeToken: created.bridgeToken,
      machineId: 'mac-1',
      machineName: 'MacBook 1',
      home: mac1Home,
      repos: [{ name: 'app', path: '/Users/alice/app' }],
      workerList: async () => [],
      checkpointRun: async (slug, id) => { checkpoints.push({ slug, id }); return { slug, id, ok: true, pushed: true }; },
      heartbeatMs: 60_000,
    });
    b2 = createBridge({
      hubUrl: base,
      bridgeToken: created.bridgeToken,
      machineId: 'mac-2',
      machineName: 'Cloud Mac 2',
      home: mac2Home,
      repos: [{ name: 'app', path: '/Users/bob/app' }],
      workerList: async () => [],
      gitFetchRun: async (repoPath, branch) => { fetches.push({ repoPath, branch }); return true; },
      deliverRun: async (cmd, args) => {
        const idx = args.indexOf('--body-file');
        const bodyText = idx >= 0 ? await fsp.readFile(args[idx + 1], 'utf8') : '';
        mac2Deliveries.push({ cmd, args, bodyText });
        return { stdout: JSON.stringify({ ok: true, result: { messageId: 'mac2_resume_1' } }) };
      },
      heartbeatMs: 60_000,
    });
    await b1.start();
    await b2.start();
    await new Promise((r) => setTimeout(r, 80));

    // 1. Drain + checkpoint Mac-1 before logoff
    const drainRes = await fetch(base + '/api/fleet/machines/mac-1/drain', {
      method: 'POST',
      headers: { 'content-type': 'application/json', 'x-inbox-token': created.token },
      body: JSON.stringify({ draining: true, checkpoint: true }),
    });
    assert.equal(drainRes.status, 200);
    const drainBody = await drainRes.json();
    assert.equal(drainBody.draining, true);
    assert.equal(checkpoints.length, 1);
    assert.deepEqual(checkpoints[0], { slug: 'app', id: 'm50' });

    // Draining Mac-1 refuses new launches with 409 machine_draining
    const blockedLaunch = await fetch(base + '/api/launch', {
      method: 'POST',
      headers: { 'content-type': 'application/json', 'x-inbox-token': created.token },
      body: JSON.stringify({ machine_id: 'mac-1', ticket: 'WBS-51', repo: 'app' }),
    });
    assert.equal(blockedLaunch.status, 409);
    assert.equal((await blockedLaunch.json()).error, 'machine_draining');

    // 2. Mac-1 logs off (stop bridge), then transfer app/m50 -> mac-2
    b1.stop();
    const trRes = await fetch(base + '/api/missions/app/m50/transfer', {
      method: 'POST',
      headers: { 'content-type': 'application/json', 'x-inbox-token': created.token },
      body: JSON.stringify({ to_machine_id: 'mac-2' }),
    });
    assert.equal(trRes.status, 200);
    const trBody = await trRes.json();
    assert.equal(trBody.ok, true);
    assert.equal(trBody.to_machine_id, 'mac-2');
    assert.equal(trBody.from_machine_id, 'mac-1');
    assert.equal(trBody.fetched, true);
    assert.equal(trBody.message_id, 'mac2_resume_1');

    // Verify Mac-2 fetched the branch, wrote localized mission JSON, and notified coordinator
    assert.deepEqual(fetches, [{ repoPath: '/Users/bob/app', branch: 'feat/m50' }]);
    assert.equal(mac2Deliveries.length, 1);
    assert.ok(mac2Deliveries[0].bodyText.includes('origin/feat/m50'));
    const mac2Mission = JSON.parse(await fsp.readFile(path.join(mac2Home, 'app', 'm50.json'), 'utf8'));
    assert.equal(mac2Mission.repo, '/Users/bob/app');
    assert.equal(mac2Mission.run_id, 'run_mac2');
    assert.equal(mac2Mission.transferred_from, 'mac-1');
    assert.equal(mac2Mission.stages.worktree.path, null);
    assert.equal(mac2Mission.stages.worktree.branch, 'feat/m50');

    // 3. Split-brain fencing: Mac-1 wakes back up and pushes its stale app/m50.json
    const wakeSync = await b1.syncFull();
    assert.equal(wakeSync.fenced, 1);
    assert.equal(wakeSync.revoked_missions.length, 1);
    assert.equal(wakeSync.revoked_missions[0].owner_machine_id, 'mac-2');

    // Mac-1's local copy is automatically fenced as aborted/transferred
    const mac1Fenced = JSON.parse(await fsp.readFile(path.join(mac1Home, 'app', 'm50.json'), 'utf8'));
    assert.equal(mac1Fenced.stage, 'aborted');
    assert.equal(mac1Fenced.transferred_to, 'mac-2');

    // Hub overview shows ONLY Mac-2 as owner of m50 (zero duplicates)
    const st = await (await fetch(base + '/api/state', { headers: { 'x-inbox-token': created.token } })).json();
    const m50Rows = st.missions.filter((m) => m.id === 'm50');
    assert.equal(m50Rows.length, 1);
    assert.equal(m50Rows[0].machine_id, 'mac-2');
  } finally {
    if (b1) b1.stop();
    if (b2) b2.stop();
    if (srv) await new Promise((r) => srv.close(r));
    await fsp.rm(hubHome, { recursive: true, force: true });
    await fsp.rm(mac1Home, { recursive: true, force: true });
    await fsp.rm(mac2Home, { recursive: true, force: true });
  }
});

test('selectMachine policies: least_loaded, round_robin, prefer_machine, and capacity/status filtering', () => {
  const fleet = [
    { id: 'mac-off', status: 'offline', active_missions: 0, max_missions: 3, repos: [] },
    { id: 'mac-drain', status: 'draining', active_missions: 0, max_missions: 3, repos: [] },
    { id: 'mac-full', status: 'online', active_missions: 2, max_missions: 2, repos: [] },
    { id: 'mac-a', status: 'online', active_missions: 1, max_missions: 3, repos: [] },
    { id: 'mac-b', status: 'online', active_missions: 0, max_missions: 3, repos: [] },
  ];

  // least_loaded picks mac-b (0 active)
  const p1 = selectMachine(fleet, { repo: 'app' }, { policy: 'least_loaded', default_max_missions: 3 });
  assert.equal(p1.machine.id, 'mac-b');

  // round_robin cycles mac-a -> mac-b
  const r1 = selectMachine(fleet, { repo: 'app' }, { policy: 'round_robin', default_max_missions: 3 }, { rrIndex: 0 });
  const r2 = selectMachine(fleet, { repo: 'app' }, { policy: 'round_robin', default_max_missions: 3 }, { rrIndex: r1.nextRrIndex });
  assert.equal(r1.machine.id, 'mac-a');
  assert.equal(r2.machine.id, 'mac-b');

  // prefer_machine picks preferred mac-a when eligible, falls back if full
  const pref1 = selectMachine(fleet, { repo: 'app' }, { policy: 'prefer_machine', preferred_machine_id: 'mac-a', default_max_missions: 3 });
  assert.equal(pref1.machine.id, 'mac-a');
  const pref2 = selectMachine(fleet, { repo: 'app' }, { policy: 'prefer_machine', preferred_machine_id: 'mac-full', default_max_missions: 3 });
  assert.equal(pref2.machine.id, 'mac-b');
});

test('Phase 4 E2E: Fleet Queue, opt-in auto-dispatch respecting capacity, and auto-dispatch on freed slot', async () => {
  const hubHome = await mkTmp('hub-p4-');
  const mac1Home = await mkTmp('mac1-p4-');
  const mac2Home = await mkTmp('mac2-p4-');
  let srv;
  let b1;
  let b2;

  try {
    await fsp.writeFile(path.join(mac1Home, 'coordinator.json'), JSON.stringify({ run_id: 'run_mac1' }), 'utf8');
    await fsp.writeFile(path.join(mac2Home, 'coordinator.json'), JSON.stringify({ run_id: 'run_mac2' }), 'utf8');

    // Mac-1 starts busy with 1 active mission (at capacity 1/1); Mac-2 starts idle (0/1)
    await fsp.mkdir(path.join(mac1Home, 'app'), { recursive: true });
    await fsp.writeFile(
      path.join(mac1Home, 'app', 'busy1.json'),
      JSON.stringify(sampleMission('busy1', { slug: 'app', ticket: 'WBS-1', stage: 'build' }), null, 2),
      'utf8',
    );

    const created = await createServer({ home: hubHome, mode: 'hub', offlineAfterMs: 60_000 });
    srv = created.server;
    await new Promise((r) => srv.listen(0, '127.0.0.1', r));
    const { port } = srv.address();
    const base = 'http://127.0.0.1:' + port;

    const mac1Dispatches = [];
    const mac2Dispatches = [];
    const fakeDeliver = (bucket, prefix) => async (cmd, args) => {
      const idx = args.indexOf('--body-file');
      const bodyText = idx >= 0 ? await fsp.readFile(args[idx + 1], 'utf8') : '';
      bucket.push({ cmd, args, bodyText });
      return { stdout: JSON.stringify({ ok: true, result: { messageId: prefix + '_' + bucket.length } }) };
    };

    b1 = createBridge({
      hubUrl: base, bridgeToken: created.bridgeToken,
      machineId: 'mac-1', machineName: 'Mac 1', home: mac1Home,
      maxMissions: 1, repos: [{ name: 'app', path: '/Users/alice/app' }],
      workerList: async () => [], deliverRun: fakeDeliver(mac1Dispatches, 'm1'), heartbeatMs: 60_000,
    });
    b2 = createBridge({
      hubUrl: base, bridgeToken: created.bridgeToken,
      machineId: 'mac-2', machineName: 'Mac 2', home: mac2Home,
      maxMissions: 1, repos: [{ name: 'app', path: '/Users/bob/app' }],
      workerList: async () => [], deliverRun: fakeDeliver(mac2Dispatches, 'm2'), heartbeatMs: 60_000,
    });
    await b1.start();
    await b2.start();
    await new Promise((r) => setTimeout(r, 80));

    // 1. Default scheduler is OFF -> queuing items via /api/launch (__queue__) and /api/fleet/queue keeps them queued
    const q1 = await (await fetch(base + '/api/launch', {
      method: 'POST',
      headers: { 'content-type': 'application/json', 'x-inbox-token': created.token },
      body: JSON.stringify({ machine_id: '__queue__', ticket: 'WBS-201', repo: 'app', priority: 1 }),
    })).json();
    assert.equal(q1.mode, 'queued');

    const q2 = await (await fetch(base + '/api/fleet/queue', {
      method: 'POST',
      headers: { 'content-type': 'application/json', 'x-inbox-token': created.token },
      body: JSON.stringify({ ticket: 'WBS-202', repo: 'app', priority: 10 }),
    })).json();
    assert.equal(q2.item.status, 'queued');

    const q3 = await (await fetch(base + '/api/fleet/queue', {
      method: 'POST',
      headers: { 'content-type': 'application/json', 'x-inbox-token': created.token },
      body: JSON.stringify({ ticket: 'WBS-203', repo: 'app' }),
    })).json();
    // Cancel q3
    const cancelRes = await fetch(base + '/api/fleet/queue/' + encodeURIComponent(q3.item.id) + '/cancel', {
      method: 'POST',
      headers: { 'content-type': 'application/json', 'x-inbox-token': created.token },
      body: '{}',
    });
    assert.equal(cancelRes.status, 200);
    assert.equal((await cancelRes.json()).item.status, 'cancelled');
    assert.equal(mac1Dispatches.length, 0);
    assert.equal(mac2Dispatches.length, 0);

    // 2. Enable auto-dispatch -> highest-priority WBS-202 dispatches to idle Mac-2; WBS-201 stays queued (Mac-1 full)
    const enRes = await fetch(base + '/api/fleet/scheduler', {
      method: 'POST',
      headers: { 'content-type': 'application/json', 'x-inbox-token': created.token },
      body: JSON.stringify({ enabled: true, policy: 'least_loaded', default_max_missions: 1, wait: true }),
    });
    assert.equal(enRes.status, 200);
    const enBody = await enRes.json();
    assert.equal(enBody.dispatched.length, 1);
    assert.equal(enBody.dispatched[0].machine_id, 'mac-2');
    assert.equal(mac2Dispatches.length, 1);
    assert.ok(mac2Dispatches[0].bodyText.includes('WBS-202'));
    assert.equal(mac1Dispatches.length, 0);

    // Confirm WBS-201 is still queued
    const qAfter = await (await fetch(base + '/api/fleet/queue', { headers: { 'x-inbox-token': created.token } })).json();
    assert.equal(qAfter.queue.length, 1);
    assert.equal(qAfter.queue[0].ticket, 'WBS-201');

    // 3. Mac-1 finishes busy1 (stage=done) and syncs -> auto-dispatch frees slot and dispatches WBS-201 to Mac-1!
    await fsp.writeFile(
      path.join(mac1Home, 'app', 'busy1.json'),
      JSON.stringify(sampleMission('busy1', { slug: 'app', ticket: 'WBS-1', stage: 'done' }), null, 2),
      'utf8',
    );
    await b1.syncDelta(['app/busy1.json']);
    // Give async auto-dispatch + SSE command execution a brief moment
    for (let i = 0; i < 20 && mac1Dispatches.length === 0; i++) {
      await new Promise((r) => setTimeout(r, 30));
    }
    assert.equal(mac1Dispatches.length, 1);
    assert.ok(mac1Dispatches[0].bodyText.includes('WBS-201'));
  } finally {
    if (b1) b1.stop();
    if (b2) b2.stop();
    if (srv) await new Promise((r) => srv.close(r));
    await fsp.rm(hubHome, { recursive: true, force: true });
    await fsp.rm(mac1Home, { recursive: true, force: true });
    await fsp.rm(mac2Home, { recursive: true, force: true });
  }
});

test('Phase 5 E2E: remote artifact & detail preview via Bridge, strict CSP, forbidden_path guard, and bridge-config', async () => {
  const hubHome = await mkTmp('hub-p5-');
  const macHome = await mkTmp('mac-p5-');
  const outsideFile = path.join(os.tmpdir(), 'outside-secret-' + Date.now() + '.txt');
  let srv;
  let bridge;

  try {
    await fsp.writeFile(outsideFile, 'top-secret', 'utf8');
    await fsp.writeFile(
      path.join(macHome, 'bridge-config.json'),
      JSON.stringify({ hub_url: 'https://hub.test', bridge_token: 'tok123', machine_name: 'My Mac' }),
      'utf8',
    );
    const cfg = await loadBridgeConfig(macHome);
    assert.equal(cfg.hub_url, 'https://hub.test');
    assert.equal(cfg.machine_name, 'My Mac');

    const filesDir = path.join(macHome, 'files', 'app', 'm70');
    await fsp.mkdir(filesDir, { recursive: true });
    const planPath = path.join(filesDir, 'plan.html');
    const specPath = path.join(filesDir, 'spec.md');
    const largePath = path.join(filesDir, 'owner-page.html');
    const largeHtml = '<!doctype html><html><body>' + '<p>Risk gate details</p>\n'.repeat(4000) + '</body></html>';
    await fsp.writeFile(planPath, '<h1>Plan 70</h1>', 'utf8');
    await fsp.writeFile(specPath, '# Spec 70\nDetails here.', 'utf8');
    await fsp.writeFile(largePath, largeHtml, 'utf8');

    const m70 = {
      ...sampleMission('m70', { slug: 'app', ticket: 'WBS-70', title: 'Previewable mission', stage: 'plan' }),
      stages: {
        spec: { status: 'done', path: specPath },
        plan: { status: 'active', path: planPath },
      },
    };
    await fsp.mkdir(path.join(macHome, 'app'), { recursive: true });
    await fsp.writeFile(path.join(macHome, 'app', 'm70.json'), JSON.stringify(m70, null, 2), 'utf8');

    await fsp.mkdir(path.join(macHome, 'escalations'), { recursive: true });
    await fsp.writeFile(
      path.join(macHome, 'escalations', 'item-70.json'),
      JSON.stringify({ ...sampleItem('item-70', 'm70', { slug: 'app' }), detail_path: planPath }, null, 2),
      'utf8',
    );
    await fsp.writeFile(
      path.join(macHome, 'escalations', 'item-70-large.json'),
      JSON.stringify({ ...sampleItem('item-70-large', 'm70', { slug: 'app' }), detail_path: largePath }, null, 2),
      'utf8',
    );
    await fsp.writeFile(
      path.join(macHome, 'escalations', 'item-evil.json'),
      JSON.stringify({ ...sampleItem('item-evil', 'm70', { slug: 'app' }), detail_path: outsideFile }, null, 2),
      'utf8',
    );

    const created = await createServer({ home: hubHome, mode: 'hub', offlineAfterMs: 60_000 });
    srv = created.server;
    await new Promise((r) => srv.listen(0, '127.0.0.1', r));
    const { port } = srv.address();
    const base = 'http://127.0.0.1:' + port;

    bridge = createBridge({
      hubUrl: base, bridgeToken: created.bridgeToken,
      machineId: 'mac-p5', machineName: 'Preview Mac', home: macHome,
      workerList: async () => [], heartbeatMs: 60_000,
    });
    await bridge.start();
    await new Promise((r) => setTimeout(r, 80));

    // Fetch mission detail to find artifact indices
    const det = await (await fetch(base + '/api/missions/app/m70', { headers: { 'x-inbox-token': created.token } })).json();
    const specIdx = det.artifacts.findIndex((a) => a.value === specPath);
    const planIdx = det.artifacts.findIndex((a) => a.value === planPath);
    assert.ok(specIdx >= 0 && planIdx >= 0);

    // 1. Remote spec.md preview -> text/plain + DETAIL_CSP
    const rSpec = await fetch(base + '/api/missions/app/m70/artifact?idx=' + specIdx + '&t=' + created.token);
    assert.equal(rSpec.status, 200);
    assert.equal(rSpec.headers.get('content-security-policy'), DETAIL_CSP);
    assert.ok(rSpec.headers.get('content-type').startsWith('text/plain'));
    assert.equal(await rSpec.text(), '# Spec 70\nDetails here.');

    // 2. Remote plan.html preview -> text/html + DETAIL_CSP
    const rPlan = await fetch(base + '/api/missions/app/m70/artifact?idx=' + planIdx + '&t=' + created.token);
    assert.equal(rPlan.status, 200);
    assert.equal(rPlan.headers.get('content-security-policy'), DETAIL_CSP);
    assert.ok(rPlan.headers.get('content-type').startsWith('text/html'));
    assert.equal(await rPlan.text(), '<h1>Plan 70</h1>');

    // 3. Remote escalation detail preview -> 200 HTML
    const rDet = await fetch(base + '/api/items/item-70/detail?t=' + created.token);
    assert.equal(rDet.status, 200);
    assert.equal(rDet.headers.get('content-security-policy'), DETAIL_CSP);
    assert.equal(await rDet.text(), '<h1>Plan 70</h1>');

    // 3b. Large (>64KB) remote escalation detail preview -> 200 HTML, and commands.json stays compact
    const rLarge = await fetch(base + '/api/items/item-70-large/detail?t=' + created.token);
    assert.equal(rLarge.status, 200);
    assert.equal(rLarge.headers.get('content-security-policy'), DETAIL_CSP);
    assert.equal(await rLarge.text(), largeHtml);
    const cmdsRaw = JSON.parse(await fsp.readFile(path.join(hubHome, 'machines', 'mac-p5', '_commands.json'), 'utf8'));
    const largeCmd = cmdsRaw.find((c) => c.type === 'fetch_file' && c.payload?.id === 'item-70-large');
    assert.ok(largeCmd);
    assert.equal(largeCmd.result.content, undefined);
    assert.equal(largeCmd.result.bytes, Buffer.byteLength(largeHtml, 'utf8'));

    // 3c. Split Review metadata (?meta=1), stale snapshot (?version=sent), binary image, option-image, and guided-review in Hub mode
    const rMeta = await fetch(base + '/api/items/item-70/detail?meta=1&version=current', {
      headers: { 'x-inbox-token': created.token },
    });
    assert.equal(rMeta.status, 200);
    const metaBody = await rMeta.json();
    assert.equal(metaBody.filename, 'plan.html');
    assert.equal(metaBody.kind, 'html');
    assert.equal(metaBody.live_exists, true);
    assert.equal(metaBody.stale, false);

    // Snapshot drift + version=sent in Hub mode
    const snapFile = 'item-70-snap.snapshot.md';
    await fsp.writeFile(path.join(macHome, 'escalations', snapFile), '# Old spec\n', 'utf8');
    await fsp.writeFile(
      path.join(macHome, 'escalations', 'item-70-snap.json'),
      JSON.stringify({
        ...sampleItem('item-70-snap', 'm70', { slug: 'app' }),
        detail_path: specPath,
        detail_snapshot: { file: snapFile, sha256: 'deadbeef', captured_at: '2026-01-01T00:00:00Z' },
      }, null, 2),
      'utf8',
    );
    const pngBytes = Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a, 0, 0, 0, 0]);
    const imgPath = path.join(filesDir, 'shot.png');
    await fsp.writeFile(imgPath, pngBytes);
    await fsp.writeFile(
      path.join(macHome, 'escalations', 'item-70-img.json'),
      JSON.stringify({
        ...sampleItem('item-70-img', 'm70', { slug: 'app' }),
        detail_path: imgPath,
        options: [{ label: 'Option A', image_path: imgPath }],
      }, null, 2),
      'utf8',
    );
    const grPath = path.join(filesDir, 'guided_review.json');
    const diffPath = path.join(filesDir, 'changes.diff');
    await fsp.writeFile(diffPath, 'diff --git a/foo.js b/foo.js\n--- a/foo.js\n+++ b/foo.js\n@@ -1 +1 @@\n-old\n+new\n', 'utf8');
    await fsp.writeFile(grPath, JSON.stringify({
      schema: 'guided-review/v1',
      summary: 'One file change',
      sections: [{ title: 'Core', files: [{ path: 'foo.js', note: 'Updated' }] }],
    }), 'utf8');
    await fsp.writeFile(
      path.join(macHome, 'escalations', 'item-70-gr.json'),
      JSON.stringify({ ...sampleItem('item-70-gr', 'm70', { slug: 'app' }), detail_path: grPath }, null, 2),
      'utf8',
    );
    await bridge.syncDelta([
      'escalations/item-70-snap.json',
      'escalations/item-70-img.json',
      'escalations/item-70-gr.json',
    ]);

    const rSnapMeta = await fetch(base + '/api/items/item-70-snap/detail?meta=1&version=current', {
      headers: { 'x-inbox-token': created.token },
    });
    assert.equal(rSnapMeta.status, 200);
    const snapMeta = await rSnapMeta.json();
    assert.equal(snapMeta.stale, true);
    assert.equal(snapMeta.snapshot_available, true);
    assert.equal(snapMeta.kind, 'markdown');

    const rSent = await fetch(base + '/api/items/item-70-snap/detail?version=sent&t=' + created.token);
    assert.equal(rSent.status, 200);
    assert.equal(await rSent.text(), '# Old spec\n');

    const rImg = await fetch(base + '/api/items/item-70-img/detail?t=' + created.token);
    assert.equal(rImg.status, 200);
    assert.equal(rImg.headers.get('content-type'), 'image/png');
    assert.deepEqual(Buffer.from(await rImg.arrayBuffer()), pngBytes);

    const rOptImg = await fetch(base + '/api/items/item-70-img/option-image?idx=0&t=' + created.token);
    assert.equal(rOptImg.status, 200);
    assert.equal(rOptImg.headers.get('content-type'), 'image/png');
    assert.deepEqual(Buffer.from(await rOptImg.arrayBuffer()), pngBytes);

    const rGr = await fetch(base + '/api/items/item-70-gr/guided-review?version=current', {
      headers: { 'x-inbox-token': created.token },
    });
    assert.equal(rGr.status, 200);
    const grBody = await rGr.json();
    assert.equal(grBody.diff_found, true);
    assert.equal(grBody.coverage.verified, true);

    // 4. Path outside allowedMissionRoots -> 403 forbidden_path
    const rEvil = await fetch(base + '/api/items/item-evil/detail?t=' + created.token);
    assert.equal(rEvil.status, 403);
    assert.equal((await rEvil.json()).error, 'forbidden_path');
  } finally {
    if (bridge) bridge.stop();
    if (srv) await new Promise((r) => srv.close(r));
    await fsp.rm(outsideFile, { force: true });
    await fsp.rm(hubHome, { recursive: true, force: true });
    await fsp.rm(macHome, { recursive: true, force: true });
  }
});

test('Hub Linear relay: 503 when no Mac online, relays list/search/issue via online or draining Mac Bridge', async () => {
  resetLinearCache();
  const hubHome = await mkTmp('hub-lin-');
  const macHome = await mkTmp('mac-lin-');
  let srv;
  let bridge;

  try {
    const created = await createServer({ home: hubHome, mode: 'hub', offlineAfterMs: 60_000 });
    srv = created.server;
    await new Promise((r) => srv.listen(0, '127.0.0.1', r));
    const { port } = srv.address();
    const base = 'http://127.0.0.1:' + port;
    const hdr = { 'x-inbox-token': created.token };

    // 1. No online Mac -> 503 no_online_machine
    const noMac = await fetch(base + '/api/linear/list', { headers: hdr });
    assert.equal(noMac.status, 503);
    assert.equal((await noMac.json()).error, 'no_online_machine');

    // Empty search query -> 400 immediately without needing a Mac
    const emptyQ = await fetch(base + '/api/linear/search?q=', { headers: hdr });
    assert.equal(emptyQ.status, 400);

    // 2. Connect a Mac Bridge with a fake linearRun
    const seenArgs = [];
    const fakeLinearRun = async (args) => {
      seenArgs.push(args);
      if (args[1] === 'list') {
        return { issues: [{ identifier: 'WBS-101', title: 'List ticket' }], truncated: false };
      }
      if (args[1] === 'search') {
        return { issues: [{ identifier: 'WBS-202', title: 'Found: ' + args[2] }] };
      }
      if (args[1] === 'issue') {
        if (args[2] === 'WBS-404') return {};
        return {
          issue: { id: 'u-1', identifier: args[2], title: 'Relayed ' + args[2] },
          comments: [{ id: 'c1', body: 'hello' }],
          children: [],
          attachments: [],
          relations: [],
        };
      }
      throw new Error('unexpected args: ' + args.join(' '));
    };

    bridge = createBridge({
      hubUrl: base, bridgeToken: created.bridgeToken,
      machineId: 'mac-lin', machineName: 'Linear Mac', home: macHome,
      workerList: async () => [], linearRun: fakeLinearRun, heartbeatMs: 60_000,
    });
    await bridge.start();
    await new Promise((r) => setTimeout(r, 80));

    // 3. /api/linear/list relays through bridge
    const listRes = await fetch(base + '/api/linear/list?filter=open&team=WBS&limit=10', { headers: hdr });
    assert.equal(listRes.status, 200);
    const listBody = await listRes.json();
    assert.equal(listBody.issues.length, 1);
    assert.equal(listBody.issues[0].identifier, 'WBS-101');

    // 4. /api/linear/search relays through bridge
    const searchRes = await fetch(base + '/api/linear/search?q=fleet&limit=5', { headers: hdr });
    assert.equal(searchRes.status, 200);
    const searchBody = await searchRes.json();
    assert.equal(searchBody.issues[0].title, 'Found: fleet');

    // 5. /api/linear/issue/:id relays through bridge + maps 400/404 errors
    const issRes = await fetch(base + '/api/linear/issue/WBS-303', { headers: hdr });
    assert.equal(issRes.status, 200);
    const issBody = await issRes.json();
    assert.equal(issBody.issue.title, 'Relayed WBS-303');
    assert.equal(issBody.comments.length, 1);

    const badRes = await fetch(base + '/api/linear/issue/not_valid!!', { headers: hdr });
    assert.equal(badRes.status, 400);
    assert.equal((await badRes.json()).error, 'invalid_linear_id');

    const missRes = await fetch(base + '/api/linear/issue/WBS-404', { headers: hdr });
    assert.equal(missRes.status, 404);
    assert.equal((await missRes.json()).error, 'not_found');

    // 6. Draining Mac still serves read-only Linear queries
    const drainRes = await fetch(base + '/api/fleet/machines/mac-lin/drain', {
      method: 'POST',
      headers: { 'content-type': 'application/json', ...hdr },
      body: JSON.stringify({ draining: true }),
    });
    assert.equal(drainRes.status, 200);

    const drainedIss = await fetch(base + '/api/linear/issue/WBS-303?refresh=1', { headers: hdr });
    assert.equal(drainedIss.status, 200);
    assert.equal((await drainedIss.json()).issue.identifier, 'WBS-303');
    assert.ok(seenArgs.length >= 4);
  } finally {
    if (bridge) bridge.stop();
    if (srv) await new Promise((r) => srv.close(r));
    await fsp.rm(hubHome, { recursive: true, force: true });
    await fsp.rm(macHome, { recursive: true, force: true });
  }
});

test('Hub SSE command stream and dashboard events send keepalive pings', async () => {
  const hubHome = await mkTmp('hub-ping-');
  let srv = null;
  try {
    const created = await createServer({
      home: hubHome, mode: 'hub', hubToken: 'htok-ping', bridgeToken: 'btok-ping',
      sseKeepaliveMs: 25,
    });
    srv = created.server;
    await new Promise((r) => srv.listen(0, '127.0.0.1', r));
    const base = `http://127.0.0.1:${srv.address().port}`;

    const ac = new AbortController();
    const res = await fetch(base + '/api/fleet/commands/stream?machine_id=mac-ping', {
      headers: { authorization: 'Bearer ' + created.bridgeToken, accept: 'text/event-stream' },
      signal: ac.signal,
    });
    assert.equal(res.status, 200);
    assert.equal(res.headers.get('x-accel-buffering'), 'no');

    const reader = res.body.getReader();
    const decoder = new TextDecoder();
    let seen = '';
    const deadline = Date.now() + 2000;
    while (!seen.includes(': ping\n\n') && Date.now() < deadline) {
      const { value, done } = await reader.read();
      if (done) break;
      seen += decoder.decode(value, { stream: true });
    }
    ac.abort();
    assert.match(seen, /: connected\n\n/);
    assert.match(seen, /: ping\n\n/);
  } finally {
    if (srv) await new Promise((r) => srv.close(r));
    await fsp.rm(hubHome, { recursive: true, force: true });
  }
});
