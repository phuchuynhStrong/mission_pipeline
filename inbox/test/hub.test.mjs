// Phase 1 Hub mode + Mac Bridge tests. Node 24 built-ins only.
import test from 'node:test';
import assert from 'node:assert/strict';
import fsp from 'node:fs/promises';
import os from 'node:os';
import path from 'node:path';

import {
  isValidMachineId, isValidSyncRelPath, ingestHeartbeat, ingestSync,
  listMachines, hubOverview, hubMissionDetail, hubHealth,
} from '../lib/hub.mjs';
import { createServer } from '../server.mjs';
import { createBridge, sanitizeMachineId } from '../bridge.mjs';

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
    assert.deepEqual(await hz.json(), { ok: true, mode: 'hub' });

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
