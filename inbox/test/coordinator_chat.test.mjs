import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';

import {
  readCoordinatorChat,
  appendCoordinatorUserMessage,
  recordCoordinatorMessageDelivery,
  appendCoordinatorReply,
  coordinatorMessageBody,
} from '../lib/coordinator_chat.mjs';
import { pollDiscussReplies } from '../lib/discuss_replies.mjs';
import { createServer } from '../server.mjs';
import { dispatchFleetNotifications, buildNoticeNotification, buildCoordinatorChatNotification, buildEscalationNotification } from '../lib/push.mjs';
import { startPairing, exchangePairing, DEFAULT_DEVICE_PREFS } from '../lib/mobile.mjs';

function makeTmp() {
  return fs.mkdtempSync(path.join(os.tmpdir(), 'coord-chat-test-'));
}

test('coordinator_chat store appends user msg, records delivery, and dedupes agent reply', async () => {
  const home = makeTmp();
  try {
    const empty = await readCoordinatorChat(home);
    assert.deepEqual(empty, { updated: null, discussing: false, thread: [] });

    const app = await appendCoordinatorUserMessage('hello coordinator', { home });
    assert.equal(app.ok, true);
    assert.equal(app.chat.discussing, true);
    assert.equal(app.message.status, 'sending');

    const sent = await recordCoordinatorMessageDelivery(app.message.id, {
      home, ok: true, message_id: 'orca-1', sender_handle: 'term_inbox',
    });
    assert.equal(sent.discussing, true);
    assert.equal(sent.thread[0].status, 'sent');
    assert.equal(sent.thread[0].message_id, 'orca-1');

    const body = coordinatorMessageBody('follow up', { thread: sent.thread });
    assert.match(body, /^Coordinator chat message \(no mission\)/);
    assert.match(body, /\[user\] hello coordinator/);
    assert.match(body, /Latest user message: follow up/);

    const r1 = await appendCoordinatorReply({
      home, role: 'agent', text: 'hi back', message_id: 'orca-r1', in_reply_to: 'orca-1',
    });
    assert.equal(r1.discussing, false);
    assert.equal(r1.thread.length, 2);

    // Dedup same message_id
    const r2 = await appendCoordinatorReply({
      home, role: 'agent', text: 'hi back', message_id: 'orca-r1', in_reply_to: 'orca-1',
    });
    assert.equal(r2.thread.length, 2);
  } finally {
    fs.rmSync(home, { recursive: true, force: true });
  }
});

test('pollDiscussReplies picks up coordinator chat replies and ignores trivial acks', async () => {
  const home = makeTmp();
  try {
    fs.writeFileSync(path.join(home, 'coordinator.json'), JSON.stringify({ run_id: 'run_c' }));
    const app = await appendCoordinatorUserMessage('status?', { home });
    await recordCoordinatorMessageDelivery(app.message.id, {
      home, ok: true, message_id: 'msg-100', sender_handle: 'term_inbox',
    });

    const run = async () => ({
      stdout: JSON.stringify({
        ok: true,
        result: {
          messages: [
            { id: 'ack-1', in_reply_to: 'msg-100', body: 'received', sequence: 1 },
            { id: 'rep-1', in_reply_to: 'msg-100', body: 'Everything is green.', sequence: 2 },
          ],
        },
      }),
    });

    const res = await pollDiscussReplies({ home, senderHandle: 'term_inbox', run });
    assert.equal(res.appended, 1);
    assert.equal(res.updatedCoordinatorChat, true);

    const chat = await readCoordinatorChat(home);
    assert.equal(chat.discussing, false);
    assert.equal(chat.thread.length, 2);
    assert.equal(chat.thread[1].text, 'Everything is green.');
  } finally {
    fs.rmSync(home, { recursive: true, force: true });
  }
});

test('GET and POST /api/coordinator/chat work in local mode', async () => {
  const home = makeTmp();
  const savedHome = process.env.PIPELINE_HOME;
  fs.writeFileSync(path.join(home, 'coordinator.json'), JSON.stringify({ run_id: 'run_c' }));
  let sentBody = '';
  const srv = await createServer({
    home,
    mode: 'local',
    senderHandle: 'term_inbox',
    deliverRun: async (cmd, args) => {
      const bfIdx = args.indexOf('--body-file');
      if (bfIdx !== -1) sentBody = fs.readFileSync(args[bfIdx + 1], 'utf8');
      return { stdout: JSON.stringify({ ok: true, result: { messageId: 'm-99' } }), stderr: '' };
    },
  });
  await new Promise((r) => srv.server.listen(0, '127.0.0.1', r));
  const port = srv.server.address().port;
  const base = `http://127.0.0.1:${port}`;
  try {
    const r0 = await fetch(`${base}/api/coordinator/chat?t=${srv.token}`);
    assert.equal(r0.status, 200);
    assert.deepEqual(await r0.json(), { updated: null, discussing: false, thread: [] });

    const r1 = await fetch(`${base}/api/coordinator/chat`, {
      method: 'POST',
      headers: {
        'content-type': 'application/json',
        'x-inbox-token': srv.token,
      },
      body: JSON.stringify({ text: 'Need help with intake' }),
    });
    assert.equal(r1.status, 200);
    const data = await r1.json();
    assert.equal(data.ok, true);
    assert.equal(data.message_id, 'm-99');
    assert.equal(data.chat.discussing, true);
    assert.match(sentBody, /Coordinator chat message \(no mission\)/);
    assert.match(sentBody, /Need help with intake/);
  } finally {
    await new Promise((r) => srv.server.close(r));
    if (savedHome === undefined) delete process.env.PIPELINE_HOME;
    else process.env.PIPELINE_HOME = savedHome;
    fs.rmSync(home, { recursive: true, force: true });
  }
});

test('push notifications cover missionless escalations, notices, and coordinator chat with dedup', async () => {
  const hubHome = makeTmp();
  try {
    assert.equal(DEFAULT_DEVICE_PREFS.notices, true);
    assert.equal(DEFAULT_DEVICE_PREFS.coordinator_chat, true);

    const { code } = startPairing({ hubUrl: 'https://hub.example' });
    await exchangePairing(hubHome, {
      code,
      name: 'Phone',
      platform: 'ios',
      push_token: 'tok-123',
    });

    const escNotif = buildEscalationNotification({
      id: 'it-1', station: 'coordinator', mission: null, title: 'Repo needed', question: 'Which repo?',
    });
    assert.match(escNotif.title, /^Coordinator · Repo needed/);
    assert.equal(escNotif.body, 'Which repo?');

    const nNotif = buildNoticeNotification({ id: 'n-1', kind: 'error', line: 'Watchdog stalled', machine_id: 'm1' });
    assert.equal(nNotif.data.kind, 'notice');
    assert.match(nNotif.title, /Notice · error/);

    const cNotif = buildCoordinatorChatNotification({ id: 'cc-1', text: 'Done checking', machine_id: 'm1' });
    assert.equal(cNotif.data.kind, 'coordinator_chat');
    assert.equal(cNotif.body, 'Done checking');

    const sent = [];
    const sendFn = async (_dev, payload) => { sent.push(payload); return { ok: true }; };
    const nowMs = Date.parse('2026-12-19T12:00:00Z');
    const oldAt = '2026-12-19T10:00:00Z';
    const freshAt = '2026-12-19T11:58:00Z';

    const nextOverview = {
      items: [],
      machines: [],
      missions: [],
      notices: [{ id: 'n-1', kind: 'warning', line: 'Disk low', machine_id: 'm1' }],
      coordinator_chat: {
        discussing: false,
        thread: [
          { id: 'cc-old', role: 'agent', text: 'Old msg', at: oldAt, machine_id: 'm1' },
          { id: 'cc-fresh', role: 'agent', text: 'Fresh msg', at: freshAt, machine_id: 'm1' },
          { id: 'cc-user', role: 'user', text: 'User msg', at: freshAt, machine_id: 'm1' },
        ],
      },
    };

    // Initial boot: notifies open notice + recent agent msg, ignores old agent msg & user msg
    const r1 = await dispatchFleetNotifications(hubHome, { prevOverview: null, nextOverview, sendFn, now: () => nowMs });
    assert.equal(r1.sent, 2);
    assert.deepEqual(sent.map((s) => s.data.kind).sort(), ['coordinator_chat', 'notice']);

    // Second run with identical state: deduped
    const r2 = await dispatchFleetNotifications(hubHome, { prevOverview: nextOverview, nextOverview, sendFn, now: () => nowMs });
    assert.equal(r2.sent, 0);
  } finally {
    fs.rmSync(hubHome, { recursive: true, force: true });
  }
});
