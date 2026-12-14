import { test, before, after } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import {
  createItem, getItem, appendDiscuss, recordDiscussDelivery, appendThreadReply,
} from '../lib/items.mjs';
import {
  isDiscussAck, pollDiscussReplies, createDiscussReplyPoller,
} from '../lib/discuss_replies.mjs';
import { acquireBridgeLock, createBridge } from '../bridge.mjs';

let home;
let savedHome;

before(() => {
  savedHome = process.env.PIPELINE_HOME;
  home = fs.mkdtempSync(path.join(os.tmpdir(), 'discuss-replies-test-'));
  process.env.PIPELINE_HOME = home;
});

after(() => {
  if (savedHome === undefined) delete process.env.PIPELINE_HOME;
  else process.env.PIPELINE_HOME = savedHome;
  fs.rmSync(home, { recursive: true, force: true });
});

function baseFields(over = {}) {
  return {
    station: 'review',
    mission: { repo_slug: 'acme-app', id: 'm1', ticket: 'WBS-10', title: 'Discuss test' },
    question: 'Approve or fix?',
    options: ['Approve', 'Fix'],
    route: { kind: 'outside_ask', run_id: 'run_coord_1' },
    ...over,
  };
}

test('isDiscussAck matches only the coordinator step-1 placeholder ack', () => {
  const id = '20261214T150000-m1-review-ab12';
  assert.equal(isDiscussAck('discussing ' + id, id), true);
  assert.equal(isDiscussAck('  Discussing ' + id + '.  ', id), true);
  assert.equal(isDiscussAck('Discussing ' + id + ': here is the real answer.', id), false);
  assert.equal(isDiscussAck('Yes, it is safe to merge.', id), false);
  assert.equal(isDiscussAck('', id), false);
});

test('appendThreadReply deduplicates by message_id and preserves in_reply_to', async () => {
  const item = await createItem(baseFields({ mission: { repo_slug: 'acme-app', id: 'dedupe-1', ticket: 'WBS-11', title: 'Dedupe' } }));
  const app = await appendDiscuss(item.id, 'Why did check fail?');
  await recordDiscussDelivery(item.id, app.message.id, { ok: true, message_id: 'msg_ask_1', sender_handle: 'term_sender' });

  const first = await appendThreadReply(item.id, 'Because lint failed.', 'agent', {
    message_id: 'msg_rep_1',
    in_reply_to: 'msg_ask_1',
    home,
  });
  assert.equal(first.discussing, false);
  assert.equal(first.thread.length, 2);
  assert.equal(first.thread[1].role, 'agent');
  assert.equal(first.thread[1].text, 'Because lint failed.');
  assert.equal(first.thread[1].message_id, 'msg_rep_1');
  assert.equal(first.thread[1].in_reply_to, 'msg_ask_1');

  // Calling again with the same message_id is a no-op
  const second = await appendThreadReply(item.id, 'Because lint failed.', 'agent', {
    message_id: 'msg_rep_1',
    in_reply_to: 'msg_ask_1',
    home,
  });
  assert.equal(second.thread.length, 2);
  assert.equal(second.updated, first.updated);
});

test('pollDiscussReplies: zero orca calls when no item is discussing', async () => {
  const subHome = fs.mkdtempSync(path.join(home, 'idle-'));
  let calls = 0;
  const res = await pollDiscussReplies({
    home: subHome,
    run: async () => { calls++; return { stdout: '{}' }; },
  });
  assert.deepEqual(res, { checked: 0, updatedIds: [], appended: 0 });
  assert.equal(calls, 0);
});

test('pollDiscussReplies: picks up orchestration reply by thread_id, ignores step-1 ack, and dedupes across polls', async () => {
  const subHome = fs.mkdtempSync(path.join(home, 'poll-'));
  process.env.PIPELINE_HOME = subHome;
  try {
    const item = await createItem(baseFields({ mission: { repo_slug: 'acme-app', id: 'poll-1', ticket: 'WBS-12', title: 'Poll' } }));
    const app = await appendDiscuss(item.id, 'Does this touch auth?');
    await recordDiscussDelivery(item.id, app.message.id, {
      ok: true,
      message_id: 'msg_ask_poll',
      sender_handle: 'term_bridge_1',
    });

    const seenArgs = [];
    const inboxMessages = [
      // Unrelated reply to another message
      { id: 'msg_other', thread_id: 'msg_unrelated', body: 'Unrelated', sequence: 100, created_at: '2026-12-14T11:00:00Z' },
      // Step-1 ack should be ignored
      { id: 'msg_ack_1', thread_id: 'msg_ask_poll', body: 'discussing ' + item.id, sequence: 101, created_at: '2026-12-14T11:00:01Z' },
    ];

    const run = async (_cmd, args) => {
      seenArgs.push(args);
      return { stdout: JSON.stringify({ ok: true, result: { messages: inboxMessages } }) };
    };

    // Poll 1: only the ack exists -> nothing appended, discussing stays true
    const r1 = await pollDiscussReplies({ home: subHome, run });
    assert.deepEqual(r1, { checked: 1, updatedIds: [], appended: 0 });
    assert.equal(seenArgs.length, 1);
    assert.ok(seenArgs[0].includes('--terminal'));
    assert.equal(seenArgs[0][seenArgs[0].indexOf('--terminal') + 1], 'term_bridge_1');
    const afterAck = await getItem(item.id);
    assert.equal(afterAck.discussing, true);
    assert.equal(afterAck.thread.length, 1);

    // Coordinator sends two substantive replies (newest-first in inbox output)
    inboxMessages.unshift(
      { id: 'msg_rep_b', thread_id: 'msg_ask_poll', body: 'Second detail: refresh token stays intact.', sequence: 103, created_at: '2026-12-14T11:00:05Z' },
      { id: 'msg_rep_a', thread_id: 'msg_ask_poll', body: 'No, auth is untouched.', sequence: 102, created_at: '2026-12-14T11:00:03Z' },
    );

    // Poll 2: both replies appended oldest-first, discussing becomes false
    const r2 = await pollDiscussReplies({ home: subHome, run });
    assert.deepEqual(r2, { checked: 1, updatedIds: [item.id], appended: 2 });
    const afterReply = await getItem(item.id);
    assert.equal(afterReply.discussing, false);
    assert.equal(afterReply.thread.length, 3);
    assert.equal(afterReply.thread[1].text, 'No, auth is untouched.');
    assert.equal(afterReply.thread[1].message_id, 'msg_rep_a');
    assert.equal(afterReply.thread[2].text, 'Second detail: refresh token stays intact.');
    assert.equal(afterReply.thread[2].message_id, 'msg_rep_b');

    // Poll 3: item is no longer discussing -> zero orca calls
    const beforeCalls = seenArgs.length;
    const r3 = await pollDiscussReplies({ home: subHome, run });
    assert.deepEqual(r3, { checked: 0, updatedIds: [], appended: 0 });
    assert.equal(seenArgs.length, beforeCalls);

    // User asks a second turn -> discussing becomes true again; old replies are NOT re-appended
    const app2 = await appendDiscuss(item.id, 'Thanks, any tests?');
    await recordDiscussDelivery(item.id, app2.message.id, {
      ok: true,
      message_id: 'msg_ask_poll_2',
      sender_handle: 'term_bridge_1',
    });
    const r4 = await pollDiscussReplies({ home: subHome, run });
    assert.deepEqual(r4, { checked: 1, updatedIds: [], appended: 0 });
    assert.equal((await getItem(item.id)).thread.length, 4);
  } finally {
    process.env.PIPELINE_HOME = home;
  }
});

test('pollDiscussReplies: falls back to --run when sender_handle is absent', async () => {
  const subHome = fs.mkdtempSync(path.join(home, 'run-fallback-'));
  process.env.PIPELINE_HOME = subHome;
  try {
    const item = await createItem(baseFields({
      mission: { repo_slug: 'acme-app', id: 'run-fb', ticket: 'WBS-13', title: 'Fallback' },
      route: { kind: 'outside_ask', run_id: 'run_fallback_99' },
    }));
    const app = await appendDiscuss(item.id, 'Status?');
    await recordDiscussDelivery(item.id, app.message.id, { ok: true, message_id: 'msg_ask_fb' });

    const seenArgs = [];
    const run = async (_cmd, args) => {
      seenArgs.push(args);
      return {
        stdout: JSON.stringify({
          ok: true,
          result: {
            messages: [
              { id: 'msg_rep_fb', thread_id: 'msg_ask_fb', body: 'All green.', sequence: 5 },
            ],
          },
        }),
      };
    };

    const res = await pollDiscussReplies({ home: subHome, run });
    assert.deepEqual(res, { checked: 1, updatedIds: [item.id], appended: 1 });
    assert.equal(seenArgs.length, 1);
    assert.ok(seenArgs[0].includes('--run'));
    assert.equal(seenArgs[0][seenArgs[0].indexOf('--run') + 1], 'run_fallback_99');
  } finally {
    process.env.PIPELINE_HOME = home;
  }
});

test('createDiscussReplyPoller invokes onUpdated when replies arrive', async () => {
  const subHome = fs.mkdtempSync(path.join(home, 'poller-'));
  process.env.PIPELINE_HOME = subHome;
  try {
    const item = await createItem(baseFields({ mission: { repo_slug: 'acme-app', id: 'poller-1', ticket: 'WBS-14', title: 'Poller' } }));
    const app = await appendDiscuss(item.id, 'Ready?');
    await recordDiscussDelivery(item.id, app.message.id, { ok: true, message_id: 'msg_p1', sender_handle: 'term_p' });

    const notified = [];
    const poller = createDiscussReplyPoller({
      home: subHome,
      intervalMs: 0,
      run: async () => ({
        stdout: JSON.stringify({
          ok: true,
          result: { messages: [{ id: 'msg_pr1', thread_id: 'msg_p1', body: 'Ready!', sequence: 1 }] },
        }),
      }),
      onUpdated: (ids) => { notified.push(ids); },
    });
    const r = await poller.pollOnce();
    assert.equal(r.appended, 1);
    assert.deepEqual(notified, [[item.id]]);
    poller.stop();
  } finally {
    process.env.PIPELINE_HOME = home;
  }
});

test('acquireBridgeLock: refuses duplicate live bridge, releases on stop, reclaims stale dead-PID lock', async () => {
  const lockHome = fs.mkdtempSync(path.join(home, 'bridge-lock-'));
  const release1 = await acquireBridgeLock(lockHome, 'mac-studio');
  const lockFile = path.join(lockHome, 'bridge-mac-studio.lock');
  assert.ok(fs.existsSync(lockFile));

  // Second acquire while first is alive fails with BRIDGE_ALREADY_RUNNING
  await assert.rejects(
    acquireBridgeLock(lockHome, 'mac-studio'),
    (err) => err && err.code === 'BRIDGE_ALREADY_RUNNING' && err.pid === process.pid,
  );

  // Different machineId in same home is allowed
  const releaseOther = await acquireBridgeLock(lockHome, 'mac-mini');
  releaseOther();

  // After release, acquiring again succeeds
  release1();
  assert.ok(!fs.existsSync(lockFile));
  const release2 = await acquireBridgeLock(lockHome, 'mac-studio');
  release2();

  // Stale lock with a non-existent PID is reclaimed
  fs.writeFileSync(lockFile, JSON.stringify({ pid: 999999, instance_id: 'dead', machine_id: 'mac-studio' }) + '\n');
  const release3 = await acquireBridgeLock(lockHome, 'mac-studio');
  const cur = JSON.parse(fs.readFileSync(lockFile, 'utf8'));
  assert.equal(cur.pid, process.pid);
  release3();
  assert.ok(!fs.existsSync(lockFile));
});

test('createBridge: single-instance guard blocks second bridge and discuss reply poller syncs updated item to hub', async () => {
  const bridgeHome = fs.mkdtempSync(path.join(home, 'bridge-e2e-'));
  const savedTerm = process.env.ORCA_TERMINAL_HANDLE;
  delete process.env.ORCA_TERMINAL_HANDLE;
  process.env.PIPELINE_HOME = bridgeHome;
  try {
    const item = await createItem(baseFields({ mission: { repo_slug: 'acme-app', id: 'br-1', ticket: 'WBS-15', title: 'Bridge discuss' } }));
    const syncedPayloads = [];
    const fakeFetch = async (url, opts) => {
      const body = opts?.body ? JSON.parse(opts.body) : null;
      if (url.endsWith('/api/fleet/sync')) syncedPayloads.push(body);
      return {
        ok: true,
        status: 200,
        text: async () => JSON.stringify({ ok: true, written: 1, deleted: 0 }),
      };
    };

    const inboxMessages = [];
    const bridge = createBridge({
      hubUrl: 'http://hub.local',
      bridgeToken: 'tok_test',
      machineId: 'mac-discuss',
      home: bridgeHome,
      repos: [],
      workerList: async () => [],
      fetchImpl: fakeFetch,
      enableCommandStream: false,
      heartbeatMs: 60_000,
      discussPollMs: 0,
      resolveSender: async () => 'term_headless',
      deliverRun: async () => ({ stdout: JSON.stringify({ ok: true, result: { messageId: 'msg_br_ask' } }) }),
      discussReplyRun: async () => ({ stdout: JSON.stringify({ ok: true, result: { messages: inboxMessages } }) }),
    });

    await bridge.start();
    try {
      // Second bridge for same machineId refuses to start
      const dup = createBridge({
        hubUrl: 'http://hub.local',
        bridgeToken: 'tok_test',
        machineId: 'mac-discuss',
        home: bridgeHome,
        repos: [],
        workerList: async () => [],
        fetchImpl: fakeFetch,
        enableCommandStream: false,
      });
      await assert.rejects(dup.start(), (err) => err && err.code === 'BRIDGE_ALREADY_RUNNING');

      // Bridge executes discuss_escalation command
      await bridge.executeCommand({
        id: 'cmd_disc_1',
        type: 'discuss_escalation',
        payload: { id: item.id, text: 'Can we ship without migration?' },
      });

      const afterSend = await getItem(item.id);
      assert.equal(afterSend.discussing, true);
      assert.equal(afterSend.thread[0].message_id, 'msg_br_ask');
      assert.equal(afterSend.thread[0].sender_handle, 'term_headless');

      // Coordinator answers via orchestration reply
      inboxMessages.push({
        id: 'msg_br_rep',
        thread_id: 'msg_br_ask',
        body: 'Yes, migration is backward-compatible.',
        sequence: 50,
      });

      const pollRes = await bridge.pollDiscussReplies();
      assert.deepEqual(pollRes, { checked: 1, updatedIds: [item.id], appended: 1 });

      const afterReply = await getItem(item.id);
      assert.equal(afterReply.discussing, false);
      assert.equal(afterReply.thread.length, 2);
      assert.equal(afterReply.thread[1].text, 'Yes, migration is backward-compatible.');

      // Verify delta sync sent the updated escalation JSON to the hub
      const lastSync = syncedPayloads[syncedPayloads.length - 1];
      assert.equal(lastSync.full, false);
      const syncedItem = JSON.parse(lastSync.files['escalations/' + item.id + '.json']);
      assert.equal(syncedItem.discussing, false);
      assert.equal(syncedItem.thread[1].text, 'Yes, migration is backward-compatible.');
    } finally {
      bridge.stop();
    }
  } finally {
    process.env.PIPELINE_HOME = home;
    if (savedTerm === undefined) delete process.env.ORCA_TERMINAL_HANDLE;
    else process.env.ORCA_TERMINAL_HANDLE = savedTerm;
  }
});
