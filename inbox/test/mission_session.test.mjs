import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs/promises';
import os from 'node:os';
import path from 'node:path';

import { createServer } from '../server.mjs';
import { createBridge } from '../bridge.mjs';
import { pollDiscussReplies } from '../lib/discuss_replies.mjs';

async function mkHome() {
  return fs.mkdtemp(path.join(os.tmpdir(), 'inbox-mission-session-'));
}

async function seedMission(home, slug, id, extra = {}) {
  await fs.mkdir(path.join(home, slug), { recursive: true });
  const m = {
    id,
    ticket: id.toUpperCase(),
    title: 'Ready mission test',
    repo: '/repos/' + slug,
    base_branch: 'main',
    run_id: 'run_shared_1',
    stage: 'ready',
    note: 'ready: risk Low; merge when you like',
    created: '2026-12-15T10:00:00Z',
    updated: '2026-12-15T10:05:00Z',
    stages: {
      worktree: { status: 'done', branch: 'feat/' + id, path: '/worktrees/' + id },
      pr: { status: 'done', number: 42, url: 'https://github.com/org/repo/pull/42' },
    },
    events: [{ at: '2026-12-15T10:05:00Z', text: 'ready to merge' }],
    ...extra,
  };
  await fs.writeFile(path.join(home, slug, id + '.json'), JSON.stringify(m, null, 2));
  await fs.writeFile(path.join(home, 'coordinator.json'), JSON.stringify({ run_id: 'run_shared_1', terminal: 'term_coord' }));
  return m;
}

test('local server: /fix, /message (+ reply poller), /action (merge/close/abort), and /open-worktree', async () => {
  const home = await mkHome();
  await seedMission(home, 'app', 'wbs-101');

  const sentAsks = [];
  const termCalls = [];
  const srv = await createServer({
    home,
    senderHandle: 'term_inbox',
    workerList: async () => [],
    deliverRun: async (cmd, args) => {
      const bi = args.indexOf('--body-file');
      const body = bi >= 0 ? await fs.readFile(args[bi + 1], 'utf8') : '';
      const si = args.indexOf('--subject');
      const subject = si >= 0 ? args[si + 1] : '';
      const messageId = 'msg_' + (sentAsks.length + 1);
      sentAsks.push({ cmd, args, subject, body, messageId });
      return { ok: true, stdout: JSON.stringify({ ok: true, result: { messageId } }), stderr: '' };
    },
    terminalOpen: async (opts) => {
      termCalls.push(opts);
      return { ok: true, selector: 'path:' + opts.worktreePath, handle: 'term_wt_1' };
    },
    discussPollMs: 0,
  });
  await new Promise((r) => srv.server.listen(0, '127.0.0.1', r));
  const { port } = srv.server.address();

  try {
    const base = `http://127.0.0.1:${port}`;
    const headers = { 'Content-Type': 'application/json', 'X-Inbox-Token': srv.token };

    // 1. Request fix
    const badFix = await fetch(base + '/api/missions/app/wbs-101/fix', { method: 'POST', headers, body: JSON.stringify({ text: '   ' }) });
    assert.equal(badFix.status, 400);

    const fixRes = await fetch(base + '/api/missions/app/wbs-101/fix', {
      method: 'POST', headers, body: JSON.stringify({ text: 'Submit button stays disabled after error' }),
    });
    assert.equal(fixRes.status, 200);
    const fixJson = await fixRes.json();
    assert.equal(fixJson.ok, true);
    assert.equal(sentAsks[0].subject, 'Fix mission wbs-101');
    assert.match(sentAsks[0].body, /Request fix for mission app\/wbs-101/);
    assert.match(sentAsks[0].body, /Submit button stays disabled/);

    // 2. Mission message (ask mode) + reply poller
    const askRes = await fetch(base + '/api/missions/app/wbs-101/message', {
      method: 'POST', headers, body: JSON.stringify({ text: 'Does this touch auth middleware?', mode: 'ask' }),
    });
    assert.equal(askRes.status, 200);
    const askJson = await askRes.json();
    assert.equal(askJson.ok, true);
    assert.equal(askJson.discussing, true);
    assert.equal(askJson.thread.length, 1);
    assert.equal(askJson.thread[0].mode, 'ask');
    assert.equal(askJson.thread[0].status, 'sent');
    const askMsgId = askJson.message_id;
    assert.equal(sentAsks[1].subject, 'Discuss mission wbs-101');
    assert.match(sentAsks[1].body, /Discuss mission: app\/wbs-101/);

    // Poll ignores step-1 ack, picks up substantive reply
    const poll1 = await pollDiscussReplies({
      home,
      senderHandle: 'term_inbox',
      run: async () => ({
        stdout: JSON.stringify({
          ok: true,
          result: {
            messages: [
              { id: 'rep_ack', thread_id: askMsgId, body: 'discussing mission app/wbs-101', sequence: 1 },
              { id: 'rep_real', thread_id: askMsgId, body: 'No, auth middleware is untouched.', sequence: 2 },
            ],
          },
        }),
      }),
    });
    assert.equal(poll1.appended, 1);
    assert.deepEqual(poll1.updatedMissions, ['app/wbs-101.json']);

    const detRes = await fetch(base + '/api/missions/app/wbs-101', { headers });
    assert.equal(detRes.status, 200);
    const det = await detRes.json();
    assert.equal(det.discussing, false);
    assert.equal(det.thread.length, 2);
    assert.equal(det.thread[1].role, 'agent');
    assert.equal(det.thread[1].text, 'No, auth middleware is untouched.');

    // 3. Mission message (instruct mode)
    const instRes = await fetch(base + '/api/missions/app/wbs-101/message', {
      method: 'POST', headers, body: JSON.stringify({ text: 'Rebase onto latest main', mode: 'instruct' }),
    });
    assert.equal(instRes.status, 200);
    assert.equal(sentAsks[2].subject, 'Message mission wbs-101');
    assert.match(sentAsks[2].body, /Mission instruction for app\/wbs-101/);

    // 4. Lifecycle actions: merge, close, abort, and invalid action
    const badAct = await fetch(base + '/api/missions/app/wbs-101/action', {
      method: 'POST', headers, body: JSON.stringify({ action: 'delete_everything' }),
    });
    assert.equal(badAct.status, 400);

    const mergeRes = await fetch(base + '/api/missions/app/wbs-101/action', {
      method: 'POST', headers, body: JSON.stringify({ action: 'merge', method: 'rebase' }),
    });
    assert.equal(mergeRes.status, 200);
    assert.equal(sentAsks[3].subject, 'Merge PR for wbs-101');
    assert.match(sentAsks[3].body, /method: rebase/);

    const closeRes = await fetch(base + '/api/missions/app/wbs-101/action', {
      method: 'POST', headers, body: JSON.stringify({ action: 'close', reason: 'shipped manually' }),
    });
    assert.equal(closeRes.status, 200);
    assert.equal(sentAsks[4].subject, 'Close mission wbs-101');
    assert.match(sentAsks[4].body, /shipped manually/);

    const abortRes = await fetch(base + '/api/missions/app/wbs-101/action', {
      method: 'POST', headers, body: JSON.stringify({ action: 'abort', reason: 'superseded' }),
    });
    assert.equal(abortRes.status, 200);
    assert.equal(sentAsks[5].subject, 'Abort mission wbs-101');
    assert.match(sentAsks[5].body, /superseded/);

    // 5. Open worktree shell
    const owRes = await fetch(base + '/api/missions/app/wbs-101/open-worktree', {
      method: 'POST', headers, body: JSON.stringify({}),
    });
    assert.equal(owRes.status, 200);
    const owJson = await owRes.json();
    assert.equal(owJson.ok, true);
    assert.equal(owJson.handle, 'term_wt_1');
    assert.deepEqual(termCalls[0], { worktreePath: '/worktrees/wbs-101', missionId: 'wbs-101', title: 'WBS-101' });
  } finally {
    await new Promise((r) => srv.server.close(r));
    await fs.rm(home, { recursive: true, force: true });
  }
});

test('Hub + Bridge E2E: fix_mission, message_mission (syncs thread), and mission_action', async () => {
  const hubHome = await mkHome();
  const macHome = await mkHome();
  await seedMission(macHome, 'app', 'wbs-202');

  const hub = await createServer({
    home: hubHome,
    mode: 'hub',
    hubToken: 'hub_tok_sess',
    bridgeToken: 'br_tok_sess',
  });
  await new Promise((r) => hub.server.listen(0, '127.0.0.1', r));
  const { port: hubPort } = hub.server.address();

  const sent = [];
  const bridge = createBridge({
    home: macHome,
    hubUrl: `http://127.0.0.1:${hubPort}`,
    bridgeToken: hub.bridgeToken,
    machineId: 'mac-sess',
    machineName: 'Mac Session',
    heartbeatMs: 60_000, // 0 sends one each ms: the hub queues them before the commands of this test
    deliverRun: async (cmd, args) => {
      const bi = args.indexOf('--body-file');
      const body = bi >= 0 ? await fs.readFile(args[bi + 1], 'utf8') : '';
      const si = args.indexOf('--subject');
      const subject = si >= 0 ? args[si + 1] : '';
      const messageId = 'bmsg_' + (sent.length + 1);
      sent.push({ subject, body, messageId });
      return { ok: true, stdout: JSON.stringify({ ok: true, result: { messageId } }), stderr: '' };
    },
    workerList: async () => [],
    repoList: async () => [],
  });

  try {
    await bridge.start();
    const base = `http://127.0.0.1:${hubPort}`;
    const headers = { 'Content-Type': 'application/json', 'X-Inbox-Token': hub.token };

    const rFix = await fetch(base + '/api/missions/app/wbs-202/fix', {
      method: 'POST', headers, body: JSON.stringify({ text: 'Fix padding on mobile' }),
    });
    assert.equal(rFix.status, 200);
    assert.equal(sent[0].subject, 'Fix mission wbs-202');

    const rMsg = await fetch(base + '/api/missions/app/wbs-202/message', {
      method: 'POST', headers, body: JSON.stringify({ text: 'Did precheck run on iOS?', mode: 'ask' }),
    });
    assert.equal(rMsg.status, 200);
    const mJson = await rMsg.json();
    assert.equal(mJson.ok, true);
    assert.equal(sent[1].subject, 'Discuss mission wbs-202');

    // Verify synced mission detail on Hub has the new thread message
    const detRes = await fetch(base + '/api/missions/app/wbs-202?machine=mac-sess', { headers });
    assert.equal(detRes.status, 200);
    const det = await detRes.json();
    assert.equal(det.discussing, true);
    assert.equal(det.thread.length, 1);
    assert.equal(det.thread[0].text, 'Did precheck run on iOS?');

    const rAct = await fetch(base + '/api/missions/app/wbs-202/action', {
      method: 'POST', headers, body: JSON.stringify({ action: 'merge', method: 'squash' }),
    });
    assert.equal(rAct.status, 200);
    assert.equal(sent[2].subject, 'Merge PR for wbs-202');
  } finally {
    await bridge.stop();
    await new Promise((r) => hub.server.close(r));
    await fs.rm(hubHome, { recursive: true, force: true });
    await fs.rm(macHome, { recursive: true, force: true });
  }
});
