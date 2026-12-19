import { test, before, after } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { execFile } from 'node:child_process';
import { fileURLToPath, pathToFileURL } from 'node:url';

const here = path.dirname(fileURLToPath(import.meta.url));
const itemsUrl = pathToFileURL(path.join(here, '..', 'lib', 'items.mjs')).href;

let home;
let items;

before(async () => {
  home = fs.mkdtempSync(path.join(os.tmpdir(), 'inbox-items-test-'));
  process.env.PIPELINE_HOME = home;
  items = await import(itemsUrl);
});

after(() => {
  fs.rmSync(home, { recursive: true, force: true });
});

function fields(over = {}) {
  return {
    station: 'review',
    mission: { repo_slug: 'acme-app', id: 'm1', ticket: 'WBS-1', title: 'Fix the thing' },
    question: 'Fix or decline?',
    options: ['fix', 'decline'],
    recommendation: 'fix',
    detail_path: null,
    route: { kind: 'outside_ask', run_id: 'run_abc' },
    ...over,
  };
}

const dir = () => path.join(home, 'escalations');

test('PIPELINE_HOME is a temp dir, never the real one', () => {
  assert.ok(home.startsWith(os.tmpdir()));
  assert.ok(!home.includes(path.join('.claude', 'pipeline')));
});

test('createItem fills fields and writes the contract shape', async () => {
  const it = await items.createItem(fields());
  assert.match(it.id, /^\d{8}T\d{6}-m1-review-[0-9a-f]{4}$/);
  assert.equal(it.status, 'open');
  assert.equal(it.answer, null);
  assert.equal(it.delivery, null);
  assert.equal(it.closed_reason, null);
  assert.match(it.created, /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}[+-]\d{2}:\d{2}$/);
  assert.equal(it.created, it.updated);
  const raw = fs.readFileSync(path.join(dir(), it.id + '.json'), 'utf8');
  assert.deepEqual(JSON.parse(raw), it);
  assert.ok(raw.startsWith('{\n  "id"'), '2-space indent');
  assert.deepEqual(Object.keys(it), ['id', 'created', 'updated', 'station', 'mission', 'question', 'options',
    'recommendation', 'detail_path', 'route', 'status', 'answer', 'delivery', 'closed_reason']);
});

test('createItem rejects a bad station or route', async () => {
  await assert.rejects(items.createItem(fields({ station: 'nope' })));
  await assert.rejects(items.createItem(fields({ route: { kind: 'worker_reply', run_id: 'run_x' } })));
});

test('getItem and listItems (newest first, status filter, bad files skipped)', async () => {
  const a = await items.createItem(fields({ mission: { repo_slug: 'acme-app', id: 'list-a', ticket: null, title: 'A' } }));
  // make "a" older on disk so order is decided by created
  const pa = path.join(dir(), a.id + '.json');
  const old = { ...JSON.parse(fs.readFileSync(pa, 'utf8')), created: '2020-01-01T00:00:00+00:00' };
  fs.writeFileSync(pa, JSON.stringify(old, null, 2));
  const b = await items.createItem(fields({ mission: { repo_slug: 'acme-app', id: 'list-b', ticket: null, title: 'B' } }));
  fs.writeFileSync(path.join(dir(), 'broken.json'), '{ not json');

  assert.equal((await items.getItem(b.id)).id, b.id);
  assert.equal(await items.getItem('does-not-exist'), null);
  assert.equal(await items.getItem('../secret'), null);

  const all = await items.listItems();
  const ids = all.map((i) => i.id);
  assert.ok(ids.indexOf(b.id) < ids.indexOf(a.id), 'newest first');
  assert.ok(!ids.includes(undefined));
  const open = await items.listItems({ status: 'open' });
  assert.ok(open.every((i) => i.status === 'open'));
  assert.deepEqual(await items.listItems({ status: 'answered' }), []);
  fs.rmSync(path.join(dir(), 'broken.json'));
});

test('claimAnswer twice in parallel for one id: exactly one ok', async () => {
  const it = await items.createItem(fields());
  const res = await Promise.all([items.claimAnswer(it.id, 'fix'), items.claimAnswer(it.id, 'decline')]);
  assert.equal(res.filter((r) => r.ok).length, 1);
  const lost = res.find((r) => !r.ok);
  assert.equal(lost.reason, 'not_claimable');
  const won = res.find((r) => r.ok);
  const now = await items.getItem(it.id);
  assert.equal(now.status, 'sending');
  assert.equal(now.answer.text, won.item.answer.text);
  assert.ok(!fs.existsSync(path.join(dir(), it.id + '.lock')), 'lock removed');
});

test('claimAnswer for one id from two processes at once: exactly one ok', async () => {
  const it = await items.createItem(fields());
  const script = 'const m = await import(process.argv[1]); ' +
    'const r = await m.claimAnswer(process.argv[2], process.argv[3]); console.log(JSON.stringify({ok: r.ok, reason: r.reason}));';
  const runChild = (text) => new Promise((resolve, reject) => {
    execFile(process.execPath, ['--input-type=module', '-e', script, itemsUrl, it.id, text],
      { env: { ...process.env, PIPELINE_HOME: home } },
      (err, stdout) => (err ? reject(err) : resolve(JSON.parse(stdout.trim()))));
  });
  const res = await Promise.all([runChild('one'), runChild('two'), runChild('three')]);
  assert.equal(res.filter((r) => r.ok).length, 1, JSON.stringify(res));
  assert.ok(res.filter((r) => !r.ok).every((r) => r.reason === 'not_claimable'));
});

test('two different ids claimed in parallel: both ok', async () => {
  const a = await items.createItem(fields());
  const b = await items.createItem(fields({ station: 'greptile' }));
  const [ra, rb] = await Promise.all([items.claimAnswer(a.id, 'x'), items.claimAnswer(b.id, 'y')]);
  assert.equal(ra.ok, true);
  assert.equal(rb.ok, true);
});

test('claimAnswer on an unknown id: not_found', async () => {
  assert.deepEqual(await items.claimAnswer('20260101T000000-x-review-0000', 'a'), { ok: false, reason: 'not_found' });
  assert.deepEqual(await items.claimAnswer('../../etc/passwd', 'a'), { ok: false, reason: 'not_found' });
});

test('recordDelivery: answered on ok, delivery_failed on error, and delivery_failed is claimable again', async () => {
  const a = await items.createItem(fields());
  await items.claimAnswer(a.id, 'fix');
  const done = await items.recordDelivery(a.id, { ok: true, message_id: 'msg_1', error: null });
  assert.equal(done.status, 'answered');
  assert.equal(done.delivery.ok, true);
  assert.equal(done.delivery.message_id, 'msg_1');
  assert.equal((await items.claimAnswer(a.id, 'again')).reason, 'not_claimable');

  const b = await items.createItem(fields());
  await items.claimAnswer(b.id, 'fix');
  const failed = await items.recordDelivery(b.id, { ok: false, error: 'run gone' });
  assert.equal(failed.status, 'delivery_failed');
  assert.equal(failed.delivery.error, 'run gone');
  assert.equal(failed.delivery.message_id, null);
  const retry = await items.claimAnswer(b.id, 'fix, second try');
  assert.equal(retry.ok, true);
  assert.equal(retry.item.status, 'sending');
  assert.equal(retry.item.answer.text, 'fix, second try');
});

test('a stale lock (older than 30 s) is broken; a fresh lock blocks the claim', async () => {
  const a = await items.createItem(fields());
  const lockA = path.join(dir(), a.id + '.lock');
  fs.writeFileSync(lockA, '{}');
  const old = new Date(Date.now() - 31_000);
  fs.utimesSync(lockA, old, old);
  const r = await items.claimAnswer(a.id, 'fix');
  assert.equal(r.ok, true);
  assert.ok(!fs.existsSync(lockA));

  const b = await items.createItem(fields());
  const lockB = path.join(dir(), b.id + '.lock');
  fs.writeFileSync(lockB, '{}');
  const rb = await items.claimAnswer(b.id, 'fix');
  assert.deepEqual(rb, { ok: false, reason: 'not_claimable' });
  assert.equal((await items.getItem(b.id)).status, 'open');
  fs.rmSync(lockB);
});

test('atomic write: no partial or temp file is left, readers never see half a file', async () => {
  const a = await items.createItem(fields());
  // A crash between write and rename leaves only a temp file; it must not count as an item.
  fs.writeFileSync(path.join(dir(), a.id + '.json.tmp-999-dead'), '{"id": "half');
  const before = await items.getItem(a.id);

  let reads = 0;
  let stop = false;
  const reader = (async () => {
    while (!stop) {
      const got = await items.getItem(a.id);
      assert.ok(got && got.id === a.id, 'reader saw a partial file');
      reads++;
      await new Promise((r) => setImmediate(r));
    }
  })();
  for (let i = 0; i < 20; i++) {
    await items.claimAnswer(a.id, 'try ' + i);
    await items.recordDelivery(a.id, { ok: false, error: 'e' + i });
  }
  stop = true;
  await reader;
  assert.ok(reads > 0);

  const listed = (await items.listItems()).filter((i) => i.id === a.id);
  assert.equal(listed.length, 1);
  assert.equal(before.id, a.id);
  fs.rmSync(path.join(dir(), a.id + '.json.tmp-999-dead'));
  const leftovers = fs.readdirSync(dir()).filter((n) => n.includes('.tmp-') || n.endsWith('.lock'));
  assert.deepEqual(leftovers, []);
});

test('closeItem and closeMissionItems (open/delivery_failed only)', async () => {
  const mission = { repo_slug: 'close-repo', id: 'close-m', ticket: 'WBS-9', title: 'T' };
  const open = await items.createItem(fields({ mission }));
  const failed = await items.createItem(fields({ mission }));
  await items.claimAnswer(failed.id, 'a');
  await items.recordDelivery(failed.id, { ok: false, error: 'x' });
  const answered = await items.createItem(fields({ mission }));
  await items.claimAnswer(answered.id, 'a');
  await items.recordDelivery(answered.id, { ok: true, message_id: 'm' });
  const other = await items.createItem(fields({ mission: { ...mission, id: 'other-m' } }));

  assert.equal(await items.closeMissionItems('close-repo', 'close-m', 'mission done'), 2);
  assert.equal((await items.getItem(open.id)).status, 'closed');
  assert.equal((await items.getItem(open.id)).closed_reason, 'mission done');
  assert.equal((await items.getItem(failed.id)).status, 'closed');
  assert.equal((await items.getItem(answered.id)).status, 'answered');
  assert.equal((await items.getItem(other.id)).status, 'open');
  assert.equal((await items.claimAnswer(open.id, 'late')).reason, 'not_claimable');

  const c = await items.closeItem(other.id, 'by hand');
  assert.equal(c.status, 'closed');
  assert.equal(c.closed_reason, 'by hand');
});

test('closeMissionItems also closes a "sending" item older than 60 s, not a fresh one', async () => {
  const mission = { repo_slug: 'send-repo', id: 'send-m', ticket: null, title: '' };
  const old = await items.createItem(fields({ mission }));
  const fresh = await items.createItem(fields({ mission }));
  await items.claimAnswer(old.id, 'a');
  await items.claimAnswer(fresh.id, 'b');
  const f = path.join(dir(), old.id + '.json');
  const obj = JSON.parse(fs.readFileSync(f, 'utf8'));
  obj.updated = new Date(Date.now() - 61_000).toISOString();
  fs.writeFileSync(f, JSON.stringify(obj, null, 2));

  assert.equal(await items.closeMissionItems('send-repo', 'send-m', 'decided in chat'), 1);
  assert.equal((await items.getItem(old.id)).status, 'closed');
  assert.equal((await items.getItem(old.id)).closed_reason, 'decided in chat');
  assert.equal((await items.getItem(fresh.id)).status, 'sending');
});

test('closeItem with onlyClaimable refuses sending, answered and closed items', async () => {
  const mission = { repo_slug: 'oc-repo', id: 'oc-m', ticket: null, title: '' };
  const sending = await items.createItem(fields({ mission }));
  await items.claimAnswer(sending.id, 'a');
  await assert.rejects(items.closeItem(sending.id, 'x', { onlyClaimable: true }),
    (e) => e.code === 'NOT_CLOSABLE' && e.item.status === 'sending');
  assert.equal((await items.getItem(sending.id)).status, 'sending');
  const open = await items.createItem(fields({ mission }));
  assert.equal((await items.closeItem(open.id, 'x', { onlyClaimable: true })).status, 'closed');
  await assert.rejects(items.closeItem(open.id, 'y', { onlyClaimable: true }), (e) => e.code === 'NOT_CLOSABLE');
});

test('a stale lock (older than 30 s) is broken by rename; a fresh lock is kept', async () => {
  const it = await items.createItem(fields({ mission: { repo_slug: 'lock-repo', id: 'lock-m', ticket: null, title: '' } }));
  const lock = path.join(dir(), it.id + '.lock');
  fs.writeFileSync(lock, '{"pid":1}');
  const old = new Date(Date.now() - 31_000);
  fs.utimesSync(lock, old, old);
  const r = await items.claimAnswer(it.id, 'go');
  assert.equal(r.ok, true);
  const left = fs.readdirSync(dir()).filter((n) => n.startsWith(it.id) && (n.includes('.lock')));
  assert.deepEqual(left, [], 'no lock and no .stale- file left');

  const it2 = await items.createItem(fields({ mission: { repo_slug: 'lock-repo', id: 'lock-m2', ticket: null, title: '' } }));
  const lock2 = path.join(dir(), it2.id + '.lock');
  fs.writeFileSync(lock2, '{"pid":1}');
  const r2 = await items.claimAnswer(it2.id, 'go');
  assert.deepEqual(r2, { ok: false, reason: 'not_claimable' });
  assert.ok(fs.existsSync(lock2), 'fresh lock kept');
  assert.equal((await items.getItem(it2.id)).status, 'open');
  fs.rmSync(lock2);
});

test('two processes break one stale lock at the same time: exactly one claim wins', async () => {
  const it = await items.createItem(fields({ mission: { repo_slug: 'lock-repo', id: 'race-m', ticket: null, title: '' } }));
  const lock = path.join(dir(), it.id + '.lock');
  fs.writeFileSync(lock, '{"pid":1}');
  const old = new Date(Date.now() - 60_000);
  fs.utimesSync(lock, old, old);
  const code = 'const m = await import(' + JSON.stringify(itemsUrl) + ');' +
    'const r = await m.claimAnswer(process.argv[1], process.argv[2]); console.log(JSON.stringify({ok: r.ok}));';
  const runOne = (text) => new Promise((resolve, reject) => {
    execFile(process.execPath, ['--input-type=module', '-e', code, it.id, text], { env: { ...process.env, PIPELINE_HOME: home } },
      (err, stdout) => (err ? reject(err) : resolve(JSON.parse(stdout.trim()))));
  });
  const res = await Promise.all([runOne('a'), runOne('b'), runOne('c')]);
  assert.equal(res.filter((x) => x.ok).length, 1);
  assert.equal((await items.getItem(it.id)).status, 'sending');
  assert.deepEqual(fs.readdirSync(dir()).filter((n) => n.startsWith(it.id) && n.includes('.lock')), []);
});

test('createItem allows missionless coordinator items', async () => {
  const it = await items.createItem({
    station: 'coordinator',
    mission: null,
    title: 'Intake question',
    question: 'Which repo should this run in?',
    options: ['APP', 'WEB'],
    route: { kind: 'outside_ask', run_id: 'run_coord' },
  });
  assert.match(it.id, /-coordinator-coordinator-/);
  assert.equal(it.mission, null);
  assert.equal(it.title, 'Intake question');
  assert.equal(it.station, 'coordinator');
  const read = await items.getItem(it.id);
  assert.equal(read.mission, null);
  assert.equal(read.title, 'Intake question');
});
