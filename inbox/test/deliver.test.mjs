import { test, before, after } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { buildCommand, bodyText, discussBody, deliver, deliverDiscuss, resolveSenderTerminal } from '../lib/deliver.mjs';

let savedOrca;
before(() => {
  savedOrca = process.env.ORCA_CLI_COMMAND;
  delete process.env.ORCA_CLI_COMMAND;
});
after(() => {
  if (savedOrca === undefined) delete process.env.ORCA_CLI_COMMAND;
  else process.env.ORCA_CLI_COMMAND = savedOrca;
});

const base = {
  id: '20261209T113858-m1-review-ab12',
  station: 'review',
  mission: { repo_slug: 'acme-app', id: 'm1', ticket: 'WBS-1', title: 'Fix the thing' },
  question: 'Fix or decline?',
  answer: { text: 'fix it; keep the "old" name $(rm -rf /)', at: '2026-12-09T11:40:00+07:00' },
};
const outside = { ...base, route: { kind: 'outside_ask', run_id: 'run_abc' } };
const reply = { ...base, route: { kind: 'worker_reply', run_id: 'run_abc', msg_id: 'msg_42', from_handle: 'term_coord' } };

test('buildCommand: outside_ask argument array', () => {
  assert.deepEqual(buildCommand(outside, '/tmp/b.txt'), {
    cmd: 'orca',
    args: ['orchestration', 'send', '--to', 'run:run_abc', '--type', 'question',
      '--subject', 'Inbox WBS-1 review', '--body-file', '/tmp/b.txt', '--json'],
  });
});

test('buildCommand: outside_ask without ticket uses the mission id', () => {
  const it = { ...outside, mission: { ...outside.mission, ticket: null } };
  assert.equal(buildCommand(it, '/b').args[7], 'Inbox m1 review');
});

test('buildCommand: worker_reply argument array', () => {
  assert.deepEqual(buildCommand(reply, '/tmp/b.txt'), {
    cmd: 'orca',
    args: ['orchestration', 'reply', '--id', 'msg_42', '--run', 'run_abc', '--from', 'term_coord',
      '--body-file', '/tmp/b.txt', '--json'],
  });
});

test('buildCommand: ORCA_CLI_COMMAND overrides the executable', () => {
  process.env.ORCA_CLI_COMMAND = '/opt/orca/bin/orca';
  try {
    assert.equal(buildCommand(reply, '/b').cmd, '/opt/orca/bin/orca');
  } finally {
    delete process.env.ORCA_CLI_COMMAND;
  }
});

test('bodyText for both routes', () => {
  assert.equal(bodyText(outside),
    'Inbox item: 20261209T113858-m1-review-ab12\n' +
    'Decision for mission m1 (WBS-1), station review: ' + base.answer.text + '\nQuestion was: Fix or decline?');
  assert.equal(bodyText(reply), base.answer.text);
});

test('deliver: runs the command once, passes the body by file, removes the file, returns message_id', async () => {
  const calls = [];
  const run = async (cmd, args) => {
    const bodyFile = args[args.indexOf('--body-file') + 1];
    calls.push({ cmd, args, bodyFile, body: fs.readFileSync(bodyFile, 'utf8') });
    return { stdout: JSON.stringify({ result: { messageId: 'msg_new' } }), stderr: '' };
  };
  const res = await deliver(outside, { run });
  assert.deepEqual(res, { ok: true, message_id: 'msg_new', error: null });
  assert.equal(calls.length, 1);
  assert.equal(calls[0].cmd, 'orca');
  assert.deepEqual(calls[0].args, buildCommand(outside, calls[0].bodyFile).args);
  assert.equal(calls[0].body, bodyText(outside));
  assert.ok(calls[0].bodyFile.startsWith(os.tmpdir()));
  assert.ok(!fs.existsSync(calls[0].bodyFile), 'body file removed');
  assert.ok(!fs.existsSync(path.dirname(calls[0].bodyFile)), 'temp dir removed');
});

test('deliver: worker_reply body is the answer only', async () => {
  let seen;
  const run = async (cmd, args) => {
    seen = fs.readFileSync(args[args.indexOf('--body-file') + 1], 'utf8');
    return JSON.stringify({ result: { messageId: 'msg_r' } });
  };
  const res = await deliver(reply, { run });
  assert.equal(res.ok, true);
  assert.equal(res.message_id, 'msg_r');
  assert.equal(seen, base.answer.text);
});

test('deliver: runner error gives {ok:false}, no retry, body file removed', async () => {
  let n = 0;
  let bodyFile;
  const run = async (cmd, args) => {
    n++;
    bodyFile = args[args.indexOf('--body-file') + 1];
    const err = new Error('Command failed: orca');
    err.stderr = 'run not found: run_abc';
    throw err;
  };
  const res = await deliver(outside, { run });
  assert.equal(res.ok, false);
  assert.equal(res.message_id, null);
  assert.match(res.error, /run not found/);
  assert.equal(n, 1, 'never retries');
  assert.ok(!fs.existsSync(bodyFile));
});

test('deliver: output that is not JSON, or an error JSON, gives {ok:false}', async () => {
  const r1 = await deliver(outside, { run: async () => ({ stdout: 'Sent.' }) });
  assert.equal(r1.ok, false);
  assert.match(r1.error, /not JSON/);
  const r2 = await deliver(outside, { run: async () => ({ stdout: JSON.stringify({ ok: false, error: 'held' }) }) });
  assert.deepEqual(r2, { ok: false, message_id: null, error: 'held' });
});

test('deliver: default runner uses execFile (no shell) and reports a missing executable as {ok:false}', async () => {
  process.env.ORCA_CLI_COMMAND = path.join(os.tmpdir(), 'no-such-orca-' + process.pid);
  try {
    const res = await deliver(reply);
    assert.equal(res.ok, false);
    assert.match(res.error, /ENOENT/);
  } finally {
    delete process.env.ORCA_CLI_COMMAND;
  }
});

test('deliver: both routes inherit the env (ORCA_TERMINAL_HANDLE reaches orca); worker_reply keeps --from', async () => {
  const saved = process.env.ORCA_TERMINAL_HANDLE;
  process.env.ORCA_TERMINAL_HANDLE = 'term_inbox';
  try {
    const seen = [];
    const run = async (cmd, args, opts) => {
      seen.push({ args, opts });
      return { stdout: JSON.stringify({ result: { messageId: 'msg_e' } }) };
    };
    assert.equal((await deliver(outside, { run })).ok, true);
    assert.equal((await deliver(reply, { run })).ok, true);
    for (const s of seen) assert.equal(s.opts.env, undefined, 'no env override: execFile inherits process.env');
    assert.ok(!seen[0].args.includes('--from'), 'outside_ask: the sender is the terminal in ORCA_TERMINAL_HANDLE');
    assert.equal(seen[1].args[seen[1].args.indexOf('--from') + 1], 'term_coord');
    assert.equal(process.env.ORCA_TERMINAL_HANDLE, 'term_inbox');
  } finally {
    if (saved === undefined) delete process.env.ORCA_TERMINAL_HANDLE;
    else process.env.ORCA_TERMINAL_HANDLE = saved;
  }
});

test('buildCommand / deliver / deliverDiscuss: optional from passes --from for headless sends', async () => {
  const built = buildCommand(outside, '/tmp/b.txt', { from: 'term_live' });
  assert.deepEqual(built.args, [
    'orchestration', 'send', '--to', 'run:run_abc', '--type', 'question',
    '--subject', 'Inbox WBS-1 review', '--body-file', '/tmp/b.txt', '--from', 'term_live', '--json',
  ]);
  const seen = [];
  const run = async (cmd, args) => {
    seen.push(args);
    return { stdout: JSON.stringify({ result: { messageId: 'msg_from' } }) };
  };
  assert.equal((await deliver(outside, { run, from: 'term_live' })).ok, true);
  assert.equal((await deliverDiscuss(outside, 'Need details', { run, from: 'term_live' })).ok, true);
  assert.equal(seen[0][seen[0].indexOf('--from') + 1], 'term_live');
  assert.equal(seen[1][seen[1].indexOf('--from') + 1], 'term_live');
});

test('resolveSenderTerminal: prefers inbox-terminal.json, else non-orphaned non-coordinator, else coordinator; skipped when ORCA_TERMINAL_HANDLE is set', async () => {
  const saved = process.env.ORCA_TERMINAL_HANDLE;
  const home = fs.mkdtempSync(path.join(os.tmpdir(), 'resolve-sender-'));
  try {
    fs.writeFileSync(path.join(home, 'coordinator.json'), JSON.stringify({ terminal: 'term_coord' }));
    fs.writeFileSync(path.join(home, 'inbox-terminal.json'), JSON.stringify({ terminal: 'term_inbox' }));

    const listRun = (terminals) => async () => ({ stdout: JSON.stringify({ ok: true, result: { terminals } }) });

    // When ORCA_TERMINAL_HANDLE is set, returns null without calling orca
    process.env.ORCA_TERMINAL_HANDLE = 'term_env';
    let called = 0;
    assert.equal(await resolveSenderTerminal({ home, run: async () => { called++; return '{}'; } }), null);
    assert.equal(called, 0);

    // Headless: prefers live inbox-terminal.json
    delete process.env.ORCA_TERMINAL_HANDLE;
    assert.equal(
      await resolveSenderTerminal({
        home,
        run: listRun([
          { handle: 'term_coord', connected: true, orphaned: false },
          { handle: 'term_other', connected: true, orphaned: false },
          { handle: 'term_inbox', connected: true, orphaned: false },
        ]),
      }),
      'term_inbox',
    );

    // Headless: if inbox-terminal is gone, prefers plain shell (no agentIdentity) over agent workers
    assert.equal(
      await resolveSenderTerminal({
        home,
        run: listRun([
          { handle: 'term_coord', connected: true, orphaned: false, agentIdentity: 'claude' },
          { handle: 'term_a_codex', connected: true, orphaned: false, agentIdentity: 'codex' },
          { handle: 'term_b_orphan', connected: true, orphaned: true },
          { handle: 'term_c_shell', connected: true, orphaned: false },
        ]),
      }),
      'term_c_shell',
    );

    // Headless: if only coordinator terminal is live, falls back to coordinator
    assert.equal(
      await resolveSenderTerminal({
        home,
        run: listRun([{ handle: 'term_coord', connected: true, orphaned: false }]),
      }),
      'term_coord',
    );
  } finally {
    if (saved === undefined) delete process.env.ORCA_TERMINAL_HANDLE;
    else process.env.ORCA_TERMINAL_HANDLE = saved;
    fs.rmSync(home, { recursive: true, force: true });
  }
});

test('buildCommand, bodyText, and discussBody handle missionless coordinator items', () => {
  const item = {
    id: '20261219-coordinator-coordinator-abcd',
    station: 'coordinator',
    mission: null,
    title: 'Missing repo',
    question: 'Which repo?',
    route: { kind: 'outside_ask', run_id: 'run_c' },
    answer: { text: 'APP' },
    thread: [{ role: 'user', text: 'Is it APP or WEB?', status: 'sent' }],
  };
  const cmd = buildCommand(item, '/tmp/body.txt', { from: 'term_1' });
  assert.ok(cmd.args.includes('Inbox Missing repo coordinator'));
  const body = bodyText(item);
  assert.match(body, /Decision for coordinator item \(station coordinator\): APP/);
  assert.doesNotMatch(body, /mission undefined/i);
  const disc = discussBody(item, 'Is it APP or WEB?');
  assert.match(disc, /Scope: coordinator \(no mission\), station coordinator/);
});
