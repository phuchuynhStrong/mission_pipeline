import { test, beforeEach, afterEach } from 'node:test';
import assert from 'node:assert/strict';
import http from 'node:http';
import { spawn } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import { mkdtempSync, mkdirSync, writeFileSync, readFileSync, statSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';

// PIPELINE_HOME must point at a temp dir before any lib reads it; never the real ~/.claude/pipeline.
let home = mkdtempSync(join(tmpdir(), 'inbox-server-'));
process.env.PIPELINE_HOME = home;

const { createServer, NO_SENDER_ERROR } = await import('../server.mjs');
const items = await import('../lib/items.mjs');

let srv;
let port;
let token;
let runCalls;

const okRun = async (cmd, args) => {
  runCalls.push(args);
  await new Promise((r) => setTimeout(r, 50));
  return { stdout: JSON.stringify({ ok: true, result: { messageId: 'msg_' + runCalls.length } }), stderr: '' };
};
const noWorkers = async () => [];

async function start(opts = {}) {
  const made = await createServer({ home, deliverRun: okRun, workerList: noWorkers, senderHandle: 'term_test', ...opts });
  srv = made.server;
  token = made.token;
  await new Promise((r) => srv.listen(0, '127.0.0.1', r));
  port = srv.address().port;
  return made;
}

function request(method, path, { body, headers = {}, withToken = true } = {}) {
  return new Promise((resolve, reject) => {
    const data = body === undefined ? null : typeof body === 'string' ? body : JSON.stringify(body);
    const h = { ...headers };
    if (withToken) h['x-inbox-token'] = token;
    if (data !== null) {
      h['content-type'] = 'application/json';
      h['content-length'] = Buffer.byteLength(data);
    }
    const req = http.request({ host: '127.0.0.1', port, method, path, headers: h }, (res) => {
      const chunks = [];
      res.on('data', (c) => chunks.push(c));
      res.on('end', () => {
        const text = Buffer.concat(chunks).toString('utf8');
        let json = null;
        try { json = JSON.parse(text); } catch {}
        resolve({ status: res.statusCode, headers: res.headers, text, json });
      });
    });
    req.on('error', reject);
    if (data !== null) req.write(data);
    req.end();
  });
}

function newItem(over = {}) {
  return items.createItem({
    station: 'review',
    mission: { repo_slug: 'APP', id: 'm1', ticket: 'WBS-1', title: 't' },
    question: 'fix or decline?',
    options: ['fix', 'decline'],
    route: { kind: 'outside_ask', run_id: 'run_a' },
    ...over,
  });
}

beforeEach(() => {
  home = mkdtempSync(join(tmpdir(), 'inbox-server-'));
  process.env.PIPELINE_HOME = home;
  runCalls = [];
});

afterEach(async () => {
  if (srv) await new Promise((r) => srv.close(r));
  srv = null;
});

test('token file is created with mode 0600 and 32 hex', async () => {
  await start();
  const f = join(home, 'inbox-token');
  assert.match(readFileSync(f, 'utf8').trim(), /^[0-9a-f]{32}$/);
  assert.equal(statSync(f).mode & 0o777, 0o600);
  assert.equal(readFileSync(f, 'utf8').trim(), token);
});

test('token is required: page, state, and POST', async () => {
  await start();
  assert.equal((await request('GET', '/', { withToken: false })).status, 403);
  assert.equal((await request('GET', '/?t=wrong', { withToken: false })).status, 403);
  assert.equal((await request('GET', '/api/state', { withToken: false })).status, 403);
  assert.equal((await request('GET', '/api/state', { headers: { 'x-inbox-token': 'nope' }, withToken: false })).status, 403);
  const it = await newItem();
  const r = await request('POST', '/api/items/' + it.id + '/answer', { body: { text: 'fix' }, withToken: false });
  assert.equal(r.status, 403);
  // A POST with the token only in the query string is refused too.
  const q = await request('POST', '/api/items/' + it.id + '/answer?t=' + token, { body: { text: 'fix' }, withToken: false });
  assert.equal(q.status, 403);
  assert.equal((await items.getItem(it.id)).status, 'open');
  const s = await request('GET', '/api/state');
  assert.equal(s.status, 200);
  assert.deepEqual(s.json.items.map((i) => i.id), [it.id]);
});

test('POST from another origin is refused', async () => {
  await start();
  const it = await newItem();
  const r = await request('POST', '/api/items/' + it.id + '/answer', { body: { text: 'fix' }, headers: { origin: 'http://evil.example' } });
  assert.equal(r.status, 403);
  const r2 = await request('POST', '/api/items/' + it.id + '/answer', { body: { text: 'fix' }, headers: { host: 'evil.example:80' } });
  assert.equal(r2.status, 403);
  assert.equal((await items.getItem(it.id)).status, 'open');
});

test('answer flow writes answered with the message id', async () => {
  await start();
  const it = await newItem();
  const r = await request('POST', '/api/items/' + it.id + '/answer', { body: { text: 'fix it' }, headers: { origin: 'http://127.0.0.1:' + port } });
  assert.equal(r.status, 200);
  assert.equal(r.json.item.status, 'answered');
  assert.equal(r.json.item.answer.text, 'fix it');
  assert.deepEqual(r.json.item.delivery.ok, true);
  assert.equal(r.json.item.delivery.message_id, 'msg_1');
  assert.equal((await items.getItem(it.id)).status, 'answered');
  assert.equal(runCalls.length, 1);
  assert.equal(runCalls[0][1], 'send');
});

test('empty text → 400; unknown item → 404; big body → 413', async () => {
  await start();
  const it = await newItem();
  assert.equal((await request('POST', '/api/items/' + it.id + '/answer', { body: { text: '   ' } })).status, 400);
  assert.equal((await request('POST', '/api/items/nope-1/answer', { body: { text: 'x' } })).status, 404);
  assert.equal((await request('POST', '/api/items/' + it.id + '/answer', { body: { text: 'x'.repeat(70 * 1024) } })).status, 413);
  assert.equal((await items.getItem(it.id)).status, 'open');
  assert.equal(runCalls.length, 0);
});

test('two parallel answers on one item → one 200, one 409', async () => {
  await start();
  const it = await newItem();
  const [a, b] = await Promise.all([
    request('POST', '/api/items/' + it.id + '/answer', { body: { text: 'fix' } }),
    request('POST', '/api/items/' + it.id + '/answer', { body: { text: 'decline' } }),
  ]);
  assert.deepEqual([a.status, b.status].sort(), [200, 409]);
  const lost = a.status === 409 ? a : b;
  assert.equal(lost.json.reason, 'not_claimable');
  assert.ok(lost.json.item);
  assert.equal(runCalls.length, 1);
});

test('two items answered in parallel → both 200', async () => {
  await start();
  const i1 = await newItem();
  const i2 = await newItem({ mission: { repo_slug: 'APP', id: 'm2', ticket: 'WBS-2', title: 't2' } });
  const [a, b] = await Promise.all([
    request('POST', '/api/items/' + i1.id + '/answer', { body: { text: 'one' } }),
    request('POST', '/api/items/' + i2.id + '/answer', { body: { text: 'two' } }),
  ]);
  assert.equal(a.status, 200);
  assert.equal(b.status, 200);
  assert.equal(a.json.item.status, 'answered');
  assert.equal(b.json.item.status, 'answered');
  assert.equal(runCalls.length, 2);
});

test('delivery failure → delivery_failed, then a second answer is accepted', async () => {
  let fail = true;
  const run = async (cmd, args) => {
    runCalls.push(args);
    if (fail) {
      const e = new Error('orca: run not found');
      e.stderr = 'run gone';
      throw e;
    }
    return { stdout: JSON.stringify({ ok: true, result: { messageId: 'msg_ok' } }) };
  };
  await start({ deliverRun: run });
  const it = await newItem();
  const r1 = await request('POST', '/api/items/' + it.id + '/answer', { body: { text: 'fix' } });
  assert.equal(r1.status, 200);
  assert.equal(r1.json.item.status, 'delivery_failed');
  assert.match(r1.json.item.delivery.error, /run not found/);
  fail = false;
  const r2 = await request('POST', '/api/items/' + it.id + '/answer', { body: { text: 'fix again' } });
  assert.equal(r2.status, 200);
  assert.equal(r2.json.item.status, 'answered');
  assert.equal(r2.json.item.answer.text, 'fix again');
  assert.equal(r2.json.item.delivery.message_id, 'msg_ok');
});

test('close sets closed with the reason', async () => {
  await start();
  const it = await newItem();
  const r = await request('POST', '/api/items/' + it.id + '/close', { body: { reason: 'done in chat' } });
  assert.equal(r.status, 200);
  assert.equal(r.json.item.status, 'closed');
  assert.equal(r.json.item.closed_reason, 'done in chat');
  const a = await request('POST', '/api/items/' + it.id + '/answer', { body: { text: 'late' } });
  assert.equal(a.status, 409);
});

test('detail: inside <home>/files → served; path traversal and outside paths → 403', async () => {
  await start();
  const dir = join(home, 'files', 'APP', 'm1');
  mkdirSync(dir, { recursive: true });
  writeFileSync(join(dir, 'review.html'), '<p>detail</p>');
  writeFileSync(join(dir, 'notes.txt'), 'plain');
  const outsideDir = mkdtempSync(join(tmpdir(), 'inbox-outside-'));
  writeFileSync(join(outsideDir, 'secret.txt'), 'secret');

  const ok = await newItem({ detail_path: join(dir, 'review.html') });
  const r = await request('GET', '/api/items/' + ok.id + '/detail');
  assert.equal(r.status, 200);
  assert.match(r.headers['content-type'], /^text\/html/);
  assert.equal(r.text, '<p>detail</p>');

  const txt = await newItem({ detail_path: join(dir, 'notes.txt') });
  const r2 = await request('GET', '/api/items/' + txt.id + '/detail?t=' + token, { withToken: false });
  assert.equal(r2.status, 200);
  assert.match(r2.headers['content-type'], /^text\/plain/);

  const trav = await newItem({ detail_path: join(home, 'files', '..', '..', outsideDir.split('/').pop(), 'secret.txt') });
  const r3 = await request('GET', '/api/items/' + trav.id + '/detail');
  assert.equal(r3.status, 403);
  assert.ok(!r3.text.includes('secret'));

  const abs = await newItem({ detail_path: join(outsideDir, 'secret.txt') });
  assert.equal((await request('GET', '/api/items/' + abs.id + '/detail')).status, 403);

  // A mission worktree outside ~/orca/workspaces does not open a root.
  mkdirSync(join(home, 'APP'), { recursive: true });
  writeFileSync(join(home, 'APP', 'm9.json'), JSON.stringify({ id: 'm9', stage: 'build', stages: { worktree: { status: 'done', path: outsideDir } } }));
  const wt = await newItem({ mission: { repo_slug: 'APP', id: 'm9', ticket: null, title: '' }, detail_path: join(outsideDir, 'secret.txt') });
  assert.equal((await request('GET', '/api/items/' + wt.id + '/detail')).status, 403);

  // A mission precheck path outside ~/orca does not open a root.
  writeFileSync(join(home, 'APP', 'm10.json'), JSON.stringify({ id: 'm10', stage: 'ready', stages: { precheck: { status: 'done', path: join(outsideDir, 'secret.txt') } } }));
  const badPre = await newItem({ mission: { repo_slug: 'APP', id: 'm10', ticket: null, title: '' }, detail_path: join(outsideDir, 'secret.txt') });
  assert.equal((await request('GET', '/api/items/' + badPre.id + '/detail?meta=1')).status, 403);
});

test('detail: precheck report.html under a-tester/runs and WB_AI_DevCheck/runs → 200', async () => {
  await start();
  const fakeHome = mkdtempSync(join(tmpdir(), 'inbox-fake-home-'));
  const prevHome = process.env.HOME;
  process.env.HOME = fakeHome;
  try {
    const agDir = join(fakeHome, 'orca', 'workspaces', 'a-tester', 'runs', 'ag-15938-eb94', 'results', 'ag-15938-eb94');
    const wbDir = join(fakeHome, 'orca', 'WB_AI_DevCheck', 'runs', 'wb-15882-abc1');
    mkdirSync(agDir, { recursive: true });
    mkdirSync(wbDir, { recursive: true });
    const agReport = join(agDir, 'report.html');
    const wbReport = join(wbDir, 'report.html');
    writeFileSync(agReport, '<h1>Autogate report</h1>');
    writeFileSync(wbReport, '<h1>DevCheck report</h1>');

    const agItem = await newItem({ detail_path: agReport });
    const agMeta = await request('GET', '/api/items/' + agItem.id + '/detail?meta=1');
    assert.equal(agMeta.status, 200);
    assert.equal(agMeta.json.filename, 'report.html');
    assert.equal(agMeta.json.kind, 'html');
    const agHtml = await request('GET', '/api/items/' + agItem.id + '/detail');
    assert.equal(agHtml.status, 200);
    assert.equal(agHtml.text, '<h1>Autogate report</h1>');

    const wbItem = await newItem({ detail_path: wbReport });
    const wbMeta = await request('GET', '/api/items/' + wbItem.id + '/detail?meta=1');
    assert.equal(wbMeta.status, 200);
    assert.equal(wbMeta.json.kind, 'html');
    const wbHtml = await request('GET', '/api/items/' + wbItem.id + '/detail');
    assert.equal(wbHtml.status, 200);
    assert.equal(wbHtml.text, '<h1>DevCheck report</h1>');
  } finally {
    if (prevHome === undefined) delete process.env.HOME;
    else process.env.HOME = prevHome;
    rmSync(fakeHome, { recursive: true, force: true });
  }
});

test('HTML detail is sandboxed (opaque origin, no same-origin) and sends no referrer', async () => {
  await start();
  const dir = join(home, 'files', 'APP', 'm1');
  mkdirSync(dir, { recursive: true });
  writeFileSync(join(dir, 'page.html'), '<script>fetch("/api/state")</script>');
  const it = await newItem({ detail_path: join(dir, 'page.html') });
  const r = await request('GET', '/api/items/' + it.id + '/detail?t=' + token, { withToken: false });
  assert.equal(r.status, 200);
  assert.match(r.headers['content-type'], /^text\/html/);
  assert.equal(r.headers['content-security-policy'],
    "sandbox allow-scripts; default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; font-src data:; img-src data:; connect-src 'none'");
  assert.doesNotMatch(r.headers['content-security-policy'], /allow-same-origin/);
  assert.equal(r.headers['referrer-policy'], 'no-referrer');
  // A fetch from the sandboxed page carries Origin: null; the API refuses it.
  const f = await request('GET', '/api/state', { headers: { origin: 'null' } });
  assert.equal(f.status, 403);
});

test('item stuck in sending for more than 60 s is recovered at start; a fresh one is not', async () => {
  const old = await newItem();
  const fresh = await newItem({ mission: { repo_slug: 'APP', id: 'm2', ticket: null, title: '' } });
  assert.equal((await items.claimAnswer(old.id, 'fix')).ok, true);
  assert.equal((await items.claimAnswer(fresh.id, 'fix')).ok, true);
  const f = join(home, 'escalations', old.id + '.json');
  const obj = JSON.parse(readFileSync(f, 'utf8'));
  obj.updated = new Date(Date.now() - 120_000).toISOString();
  writeFileSync(f, JSON.stringify(obj, null, 2));

  const made = await start();
  assert.deepEqual(made.recovered, [old.id]);
  const o = await items.getItem(old.id);
  assert.equal(o.status, 'delivery_failed');
  assert.equal(o.delivery.ok, false);
  assert.equal(o.delivery.error, 'server stopped during send; it may have been delivered');
  assert.equal((await items.getItem(fresh.id)).status, 'sending');
});

test('SSE sends "event: change" after an item file is written', async () => {
  await start();
  const got = await new Promise((resolve, reject) => {
    const timer = setTimeout(() => reject(new Error('no change event in 5 s')), 5000);
    const req = http.get({ host: '127.0.0.1', port, path: '/api/events?t=' + token }, (res) => {
      assert.equal(res.statusCode, 200);
      assert.match(res.headers['content-type'], /^text\/event-stream/);
      let buf = '';
      res.on('data', (c) => {
        buf += c.toString('utf8');
        if (buf.includes('event: change')) {
          clearTimeout(timer);
          req.destroy();
          resolve(buf);
        }
      });
      // Write an item only after the stream is open.
      newItem().catch(reject);
    });
    req.on('error', (e) => { if (e.code !== 'ECONNRESET') reject(e); });
  });
  assert.match(got, /event: change/);
});

test('SSE without the token → 403', async () => {
  await start();
  const r = await request('GET', '/api/events', { withToken: false });
  assert.equal(r.status, 403);
});

test('close accepts only open and delivery_failed; sending, answered and closed → 409', async () => {
  let hold;
  const gate = new Promise((r) => { hold = r; });
  const run = async (cmd, args) => {
    runCalls.push(args);
    const subject = args[args.indexOf('--subject') + 1] || '';
    if (subject.includes('slow')) await gate;
    if (subject.includes('failme')) throw new Error('orca down');
    return { stdout: JSON.stringify({ ok: true, result: { messageId: 'msg_x' } }) };
  };
  // The runner sees only args; the mission ticket in the subject marks how it behaves.
  await start({ deliverRun: run });
  const failed = await newItem({ mission: { repo_slug: 'APP', id: 'm3', ticket: 'failme', title: '' } });
  const r1 = await request('POST', '/api/items/' + failed.id + '/answer', { body: { text: 'x' } });
  assert.equal(r1.json.item.status, 'delivery_failed');
  const c1 = await request('POST', '/api/items/' + failed.id + '/close', { body: { reason: 'r' } });
  assert.equal(c1.status, 200);
  assert.equal(c1.json.item.status, 'closed');
  const c1b = await request('POST', '/api/items/' + failed.id + '/close', { body: {} });
  assert.equal(c1b.status, 409);
  assert.equal(c1b.json.reason, 'not_closable');

  const answered = await newItem();
  await request('POST', '/api/items/' + answered.id + '/answer', { body: { text: 'fix' } });
  const c2 = await request('POST', '/api/items/' + answered.id + '/close', { body: {} });
  assert.equal(c2.status, 409);
  assert.equal(c2.json.item.status, 'answered');

  const sending = await newItem({ mission: { repo_slug: 'APP', id: 'm4', ticket: 'slow', title: '' } });
  const pendingAnswer = request('POST', '/api/items/' + sending.id + '/answer', { body: { text: 'go' } });
  for (let i = 0; i < 100 && (await items.getItem(sending.id)).status !== 'sending'; i++) await new Promise((r) => setTimeout(r, 10));
  const c3 = await request('POST', '/api/items/' + sending.id + '/close', { body: {} });
  assert.equal(c3.status, 409);
  assert.equal(c3.json.item.status, 'sending');
  hold();
  assert.equal((await pendingAnswer).json.item.status, 'answered');
  assert.equal((await items.getItem(sending.id)).status, 'answered');
});

test('no sender terminal: an outside_ask answer fails with the /inbox text and orca is not called; worker_reply still runs', async () => {
  const made = await start({ senderHandle: '' });
  assert.equal(made.hasSender, false);
  const ask = await newItem();
  const r = await request('POST', '/api/items/' + ask.id + '/answer', { body: { text: 'fix' } });
  assert.equal(r.status, 200);
  assert.equal(r.json.item.status, 'delivery_failed');
  assert.equal(r.json.item.delivery.error, NO_SENDER_ERROR);
  assert.match(NO_SENDER_ERROR, /start it with \/inbox so it runs in its own Orca terminal; answers to the coordinator will fail/);
  assert.equal(runCalls.length, 0);

  const rep = await newItem({ route: { kind: 'worker_reply', run_id: 'run_a', msg_id: 'msg_9', from_handle: 'term_coord' } });
  const r2 = await request('POST', '/api/items/' + rep.id + '/answer', { body: { text: 'yes' } });
  assert.equal(r2.json.item.status, 'answered');
  assert.equal(runCalls.length, 1);
  assert.equal(runCalls[0][1], 'reply');
});

// Runs server.mjs as its own process on port 0 with stdin ignored; resolves its output up to the URL line.
async function runServerProcess(env) {
  const serverPath = fileURLToPath(new URL('../server.mjs', import.meta.url));
  const child = spawn(process.execPath, [serverPath], { env, stdio: ['ignore', 'pipe', 'pipe'] });
  try {
    return await new Promise((resolve, reject) => {
      let buf = '';
      const timer = setTimeout(() => reject(new Error('no start line in 5 s: ' + buf)), 5000);
      child.stdout.on('data', (c) => {
        buf += c.toString('utf8');
        if (buf.includes('Factory inbox:')) { clearTimeout(timer); resolve(buf); }
      });
      child.on('exit', (code) => { clearTimeout(timer); reject(new Error('exited ' + code + ': ' + buf)); });
    });
  } finally {
    child.kill();
  }
}

test('server.mjs run directly prints the PIPELINE_HOME it uses; no warning inside an Orca terminal', async () => {
  const out = await runServerProcess({ ...process.env, PIPELINE_HOME: home, INBOX_PORT: '0', ORCA_TERMINAL_HANDLE: 'term_test' });
  assert.ok(out.includes('Pipeline home: ' + home + '\n'), out);
  assert.doesNotMatch(out, /WARNING/);
});

test('server.mjs without ORCA_TERMINAL_HANDLE prints the /inbox warning', async () => {
  const env = { ...process.env, PIPELINE_HOME: home, INBOX_PORT: '0' };
  delete env.ORCA_TERMINAL_HANDLE;
  const out = await runServerProcess(env);
  assert.match(out, /WARNING: ORCA_TERMINAL_HANDLE is not set\. Start it with \/inbox so it runs in its own Orca terminal; answers to the coordinator will fail\./);
});

test('GET /api/missions/<slug>/<id>: 200 with detail, 404 when missing or bad, 403 without token, 405 on POST', async () => {
  await start();
  mkdirSync(join(home, 'APP'), { recursive: true });
  writeFileSync(join(home, 'APP', 'm1.json'), JSON.stringify({ id: 'm1', repo_slug: 'APP', stage: 'build', stages: {}, events: [] }));
  const ok = await request('GET', '/api/missions/APP/m1');
  assert.equal(ok.status, 200);
  assert.equal(ok.json.mission.id, 'm1');
  assert.deepEqual(ok.json.timeline.columns, []);
  assert.equal((await request('GET', '/api/missions/APP/nope')).status, 404);
  assert.equal((await request('GET', '/api/missions/..%2F..%2Fetc/passwd')).status, 404);
  assert.equal((await request('GET', '/api/missions/APP/m1', { withToken: false })).status, 403);
  assert.equal((await request('POST', '/api/missions/APP/m1', { body: {} })).status, 405);
});

test('GET /api/epics/<slug>/<id>: 200 with detail, 404 when missing or bad, 403 without token, 405 on POST', async () => {
  await start();
  mkdirSync(join(home, 'epics', 'APP'), { recursive: true });
  writeFileSync(join(home, 'epics', 'APP', 'e1.json'), JSON.stringify({ id: 'e1', repo_slug: 'APP', status: 'planning', children: ['k1'], events: [] }));
  const ok = await request('GET', '/api/epics/APP/e1');
  assert.equal(ok.status, 200);
  assert.equal(ok.json.epic.id, 'e1');
  assert.deepEqual(ok.json.waves, { k1: 1 });
  assert.equal((await request('GET', '/api/epics/APP/nope')).status, 404);
  assert.equal((await request('GET', '/api/epics/..%2F..%2Fetc/passwd')).status, 404);
  assert.equal((await request('GET', '/api/epics/APP/e1', { withToken: false })).status, 403);
  assert.equal((await request('POST', '/api/epics/APP/e1', { body: {} })).status, 405);
  // the epics folder is never a mission repo
  assert.equal((await request('GET', '/api/missions/epics/APP')).status, 404);
});

test('health, metric set and proposal decide routes', async () => {
  await start({ evals: join(home, 'no-evals') });
  writeFileSync(join(home, 'metrics.jsonl'), JSON.stringify({ kind: 'line', id: 'L1', at: new Date().toISOString(), mission: { repo_slug: 'APP', id: 'm1' }, risk: { agent: null, phuc: null } }) + '\n');
  const h = await request('GET', '/api/health');
  assert.equal(h.status, 200);
  assert.equal(h.json.summary.n, 1);
  assert.equal((await request('GET', '/api/health', { withToken: false })).status, 403);
  const ok = await request('POST', '/api/metrics/L1/set', { body: { field: 'risk.phuc', value: 'High' } });
  assert.equal(ok.status, 200);
  assert.equal(ok.json.line.risk.phuc, 'High');
  assert.equal((await request('POST', '/api/metrics/L1/set', { body: { field: 'risk.phuc', value: 'Huge' } })).status, 400);
  assert.equal((await request('POST', '/api/metrics/L1/set', { body: { field: 'risk.phuc' } })).status, 400);
  assert.equal((await request('POST', '/api/metrics/nope/set', { body: { field: 'risk.phuc', value: 'Low' } })).status, 404);
  assert.equal((await request('GET', '/api/metrics/L1/set')).status, 405);
  assert.equal((await request('POST', '/api/metrics/L1/set', { body: { field: 'risk.phuc', value: 'Low' }, withToken: false })).status, 403);
  mkdirSync(join(home, 'proposals'));
  writeFileSync(join(home, 'proposals', 'P1.json'), JSON.stringify({ id: 'P1', title: 't', status: 'needs_review' }));
  assert.equal((await request('GET', '/api/proposals')).json.proposals.length, 1);
  const d = await request('POST', '/api/proposals/P1/decide', { body: { decision: 'rejected', note: 'no' } });
  assert.equal(d.json.proposal.status, 'rejected');
  assert.equal((await request('POST', '/api/proposals/P1/decide', { body: { decision: 'approved' } })).status, 409);
  assert.equal((await request('POST', '/api/proposals/P1/decide', { body: { decision: 'x' } })).status, 400);
});

test('proposal Approve & Run Mission dispatches outside ask and records dispatch metadata', async () => {
  writeFileSync(join(home, 'coordinator.json'), JSON.stringify({ run_id: 'run_shared', terminal: 'term_coord' }));
  mkdirSync(join(home, 'proposals'), { recursive: true });
  writeFileSync(join(home, 'proposals', 'P2.json'), JSON.stringify({
    id: 'P2',
    title: 'Fix validator rule',
    why: 'Paused clear ticket twice',
    evidence: ['L1', 'L2'],
    target: '/repo/skills/pipeline/references/roles.md',
    diff_path: '/tmp/p2.diff',
    draft_eval_path: '/tmp/drafts/L1.md',
    status: 'needs_review',
    decision: null,
  }));
  await start();
  const r = await request('POST', '/api/proposals/P2/decide', {
    body: { decision: 'approved', note: 'run it', dispatch: true, repo: '/repo/mission_pipeline' },
  });
  assert.equal(r.status, 200);
  assert.equal(r.json.proposal.status, 'approved');
  assert.equal(r.json.dispatch.ok, true);
  assert.equal(r.json.dispatch.repo, '/repo/mission_pipeline');
  assert.equal(r.json.dispatch.message_id, 'msg_1');
  assert.equal(r.json.proposal.dispatch.message_id, 'msg_1');
  assert.equal(runCalls.length, 1);

  const audit = await request('POST', '/api/health/weekly-audit', { body: { days: 14 } });
  assert.equal(audit.status, 200);
  assert.equal(audit.json.ok, true);
  assert.equal(audit.json.days, 14);
  assert.equal(audit.json.message_id, 'msg_2');
  assert.equal(runCalls.length, 2);
});
