import { test, beforeEach, afterEach } from 'node:test';
import assert from 'node:assert/strict';
import { mkdtempSync, mkdirSync, writeFileSync, readFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { createServer } from '../server.mjs';
import { resetWorkerCache } from '../lib/overview.mjs';

let home, srv, base, token, sent;

async function start(opts = {}) {
  const created = await createServer({
    home,
    senderHandle: 'term_inbox',
    workerList: async () => [],
    repoList: async () => [{ name: 'APP', path: '/tmp/APP' }],
    deliverRun: async (_cmd, args) => {
      const bi = args.indexOf('--body-file');
      const body = bi >= 0 ? readFileSync(args[bi + 1], 'utf8') : '';
      sent.push({ args, body });
      return { stdout: JSON.stringify({ ok: true, result: { messageId: 'msg_1' } }), stderr: '' };
    },
    ...opts,
  });
  srv = created.server;
  token = created.token;
  await new Promise((r) => srv.listen(0, '127.0.0.1', r));
  base = 'http://127.0.0.1:' + srv.address().port;
}

beforeEach(() => {
  home = mkdtempSync(join(tmpdir(), 'inbox-v2-'));
  process.env.PIPELINE_HOME = home;
  resetWorkerCache();
  sent = [];
  srv = null;
});

afterEach(async () => {
  if (srv) await new Promise((r) => srv.close(r));
});

test('coordinator health telemetry, notice dismissal, rich mission artifacts & inline preview', async () => {
  const nowIso = new Date().toISOString();
  writeFileSync(join(home, 'coordinator.json'), JSON.stringify({ run_id: 'run_1', terminal: 'term_coord' }));
  writeFileSync(join(home, 'heartbeat'), JSON.stringify({ at: nowIso, terminal: 'term_coord' }));
  writeFileSync(join(home, 'notices.jsonl'), JSON.stringify({ id: 'n_1', kind: 'watchdog', line: 'test notice', at: nowIso }) + '\n');
  writeFileSync(join(home, 'gate-blocks.jsonl'), JSON.stringify({
    at: nowIso, slug: 'APP', id: 'wbs-1', ticket: 'WBS-1', gate: 'review', round: 1, line: 'missing null check',
  }) + '\n');

  const filesDir = join(home, 'files', 'APP', 'wbs-1');
  mkdirSync(filesDir, { recursive: true });
  writeFileSync(join(filesDir, 'review.md'), '# Review\nAll good.\n');
  writeFileSync(join(filesDir, 'owner-page.html'), '<!doctype html><h1>Owner Page</h1>');
  writeFileSync(join(filesDir, 'spec-check.json'), JSON.stringify({ ok: true, ac_ids: ['AC-1', 'AC-2'], high_risk_assumptions: [], warnings: [] }));
  writeFileSync(join(filesDir, 'diff-check.json'), JSON.stringify({ ok: true, errors: [], warnings: [], stats: { files_changed: 2 } }));

  mkdirSync(join(home, 'APP'), { recursive: true });
  writeFileSync(join(home, 'APP', 'wbs-1.json'), JSON.stringify({
    id: 'wbs-1', ticket: 'WBS-1', title: 'Improve search', repo: '/tmp/APP', repo_slug: 'APP',
    run_id: 'run_1', stage: 'review', updated: nowIso, created: nowIso,
    stages: {
      read: { status: 'done' },
      review: { status: 'active', rounds: 1 },
      pr: { status: 'pending', greptile: '5/5' },
    },
    events: [],
  }));

  await start();

  // 1. State includes coordinator telemetry + stages_summary
  const stRes = await fetch(base + '/api/state', { headers: { 'X-Inbox-Token': token } });
  assert.equal(stRes.status, 200);
  const st = await stRes.json();
  assert.equal(st.coordinator.status, 'live');
  assert.equal(st.coordinator.terminal, 'term_coord');
  assert.equal(st.notices.length, 1);
  assert.equal(st.missions[0].stages_summary.review.rounds, 1);

  // 2. Dismiss notice
  const clr = await fetch(base + '/api/notices/n_1/clear', { method: 'POST', headers: { 'X-Inbox-Token': token }, body: '{}' });
  assert.equal(clr.status, 200);
  const st2 = await (await fetch(base + '/api/state', { headers: { 'X-Inbox-Token': token } })).json();
  assert.equal(st2.notices.length, 0);

  // 3. Mission detail includes discovered artifacts and quality scorecard
  const md = await (await fetch(base + '/api/missions/APP/wbs-1', { headers: { 'X-Inbox-Token': token } })).json();
  assert.equal(md.quality.spec_check.ac_count, 2);
  assert.equal(md.quality.diff_check.ok, true);
  assert.equal(md.quality.gate_blocks.length, 1);
  const htmlIdx = md.artifacts.findIndex((a) => a.label === 'owner page');
  const txtIdx = md.artifacts.findIndex((a) => a.label === 'review');
  assert.ok(htmlIdx >= 0 && txtIdx >= 0);

  // 4. Inline artifact endpoint serves HTML with sandbox CSP and text as text/plain
  const aHtml = await fetch(base + '/api/missions/APP/wbs-1/artifact?idx=' + htmlIdx + '&t=' + token);
  assert.equal(aHtml.status, 200);
  assert.match(aHtml.headers.get('content-type'), /text\/html/);
  assert.match(aHtml.headers.get('content-security-policy'), /sandbox allow-scripts/);
  assert.match(await aHtml.text(), /Owner Page/);

  const aTxt = await fetch(base + '/api/missions/APP/wbs-1/artifact?idx=' + txtIdx, { headers: { 'X-Inbox-Token': token } });
  assert.equal(aTxt.status, 200);
  assert.match(aTxt.headers.get('content-type'), /text\/plain/);
  assert.match(await aTxt.text(), /All good/);

  // 5. Health includes gate_blocks analytics and first_pass KPI
  const hRes = await (await fetch(base + '/api/health', { headers: { 'X-Inbox-Token': token } })).json();
  assert.equal(hRes.gate_blocks.total, 1);
  assert.equal(hRes.gate_blocks.by_gate[0].gate, 'review');
  assert.ok(hRes.summary.strip.some((x) => x.key === 'first_pass'));

  // 6. Launch with plan / brainstorm mode
  const lRes = await fetch(base + '/api/launch', {
    method: 'POST',
    headers: { 'X-Inbox-Token': token, 'Content-Type': 'application/json' },
    body: JSON.stringify({ ticket: 'WBS-99', repo: '/tmp/APP', mode: 'brainstorm', autopilot: false }),
  });
  assert.equal(lRes.status, 200);
  assert.match(sent[0].body, /spec_mode: brainstorm/);
});

test('proposal diff & epic order.html embedded artifact endpoints with strict sandboxing', async () => {
  const propDir = join(home, 'files', 'weekly', '2026-12-10');
  mkdirSync(propDir, { recursive: true });
  const diffFile = join(propDir, 'proposal-1.diff');
  writeFileSync(diffFile, '--- a/roles.md\n+++ b/roles.md\n@@ -1 +1 @@\n-old\n+new\n');
  const htmlProp = join(propDir, 'proposal-2.html');
  writeFileSync(htmlProp, '<!doctype html><h1>Proposal 2</h1>');

  mkdirSync(join(home, 'proposals'), { recursive: true });
  writeFileSync(join(home, 'proposals', 'p1.json'), JSON.stringify({
    id: 'p1', created: '2026-12-10T00:00:00Z', updated: '2026-12-10T00:00:00Z',
    title: 'Diff proposal', why: 'reason', evidence: [], target: null, diff_path: diffFile, status: 'needs_review', decision: null,
  }));
  writeFileSync(join(home, 'proposals', 'p2.json'), JSON.stringify({
    id: 'p2', created: '2026-12-10T00:00:00Z', updated: '2026-12-10T00:00:00Z',
    title: 'HTML proposal', why: 'reason', evidence: [], target: null, diff_path: htmlProp, status: 'needs_review', decision: null,
  }));
  writeFileSync(join(home, 'proposals', 'p_bad.json'), JSON.stringify({
    id: 'p_bad', created: '2026-12-10T00:00:00Z', updated: '2026-12-10T00:00:00Z',
    title: 'Bad path', why: 'reason', evidence: [], target: null, diff_path: '/etc/hosts', status: 'needs_review', decision: null,
  }));

  const epicFiles = join(home, 'files', 'APP', 'ep-1');
  mkdirSync(epicFiles, { recursive: true });
  writeFileSync(join(epicFiles, 'order.html'), '<!doctype html><h1>Epic Order</h1>');
  mkdirSync(join(home, 'epics', 'APP'), { recursive: true });
  writeFileSync(join(home, 'epics', 'APP', 'ep-1.json'), JSON.stringify({
    id: 'ep-1', ticket: 'WBS-E1', title: 'Epic 1', repo_slug: 'APP', status: 'building', children: [], events: [], updated: '2026-12-10T00:00:00Z',
  }));

  await start();

  // Proposal unified diff
  const d1 = await fetch(base + '/api/proposals/p1/diff', { headers: { 'X-Inbox-Token': token } });
  assert.equal(d1.status, 200);
  assert.match(d1.headers.get('content-type'), /text\/plain/);
  assert.match(await d1.text(), /\+new/);

  // Proposal HTML with sandbox CSP
  const d2 = await fetch(base + '/api/proposals/p2/diff?t=' + token);
  assert.equal(d2.status, 200);
  assert.match(d2.headers.get('content-type'), /text\/html/);
  assert.match(d2.headers.get('content-security-policy'), /sandbox allow-scripts/);

  // Forbidden path outside allowed roots
  const dBad = await fetch(base + '/api/proposals/p_bad/diff', { headers: { 'X-Inbox-Token': token } });
  assert.equal(dBad.status, 403);

  // Epic order.html embedded artifact
  const ed = await (await fetch(base + '/api/epics/APP/ep-1', { headers: { 'X-Inbox-Token': token } })).json();
  const idx = ed.artifacts.findIndex((a) => a.label === 'order page');
  assert.ok(idx >= 0);
  const ea = await fetch(base + '/api/epics/APP/ep-1/artifact?idx=' + idx + '&t=' + token);
  assert.equal(ea.status, 200);
  assert.match(ea.headers.get('content-type'), /text\/html/);
  assert.match(ea.headers.get('content-security-policy'), /sandbox allow-scripts/);
  assert.match(await ea.text(), /Epic Order/);
});

test('multi-turn inbox discussion keeps item open, streams replies, and carries thread into final decision', async () => {
  const { createItem, appendThreadReply } = await import('../lib/items.mjs');
  const item = await createItem({
    mission: { repo_slug: 'APP', id: 'wbs-77', ticket: 'WBS-77', title: 'Owner page check' },
    station: 'risk_gate',
    question: 'Risk Medium: check owner page',
    options: ['I will merge', 'Fix first'],
    route: { kind: 'outside_ask', run_id: 'run_1' },
  });
  await start();

  // Turn 1: user asks a follow-up — item stays open & discussing=true
  const d1 = await fetch(base + '/api/items/' + item.id + '/discuss', {
    method: 'POST',
    headers: { 'X-Inbox-Token': token, 'Content-Type': 'application/json' },
    body: JSON.stringify({ text: 'Does this affect offline sync when token expires?' }),
  });
  assert.equal(d1.status, 200);
  const b1 = await d1.json();
  assert.equal(b1.item.status, 'open');
  assert.equal(b1.item.discussing, true);
  assert.equal(b1.item.thread.length, 1);
  assert.equal(b1.item.thread[0].status, 'sent');
  assert.match(sent[0].body, /Discuss inbox item:/);
  assert.match(sent[0].body, /offline sync/);

  // Agent replies (simulating state.py escalate-reply)
  await appendThreadReply(item.id, 'Offline sync retries with refreshed token at sync.dart:88, but we should add a unit test.');

  // Turn 2: second follow-up includes prior thread
  const d2 = await fetch(base + '/api/items/' + item.id + '/discuss', {
    method: 'POST',
    headers: { 'X-Inbox-Token': token, 'Content-Type': 'application/json' },
    body: JSON.stringify({ text: 'Great, let us add that unit test in fix round.' }),
  });
  assert.equal(d2.status, 200);
  assert.match(sent[1].body, /Thread so far:/);
  assert.match(sent[1].body, /sync\.dart:88/);

  // Finalize decision: closes stop and embeds discussion thread in final body
  const fin = await fetch(base + '/api/items/' + item.id + '/answer', {
    method: 'POST',
    headers: { 'X-Inbox-Token': token, 'Content-Type': 'application/json' },
    body: JSON.stringify({ text: 'Fix first' }),
  });
  assert.equal(fin.status, 200);
  const bf = await fin.json();
  assert.equal(bf.item.status, 'answered');
  assert.equal(bf.item.discussing, false);
  assert.match(sent[2].body, /Decision for mission wbs-77/);
  assert.match(sent[2].body, /Discussion thread before final decision:/);
  assert.match(sent[2].body, /sync\.dart:88/);

  // Discussing after finalized returns 409
  const after = await fetch(base + '/api/items/' + item.id + '/discuss', {
    method: 'POST',
    headers: { 'X-Inbox-Token': token, 'Content-Type': 'application/json' },
    body: JSON.stringify({ text: 'One more thing' }),
  });
  assert.equal(after.status, 409);
});

test('embedded pages reader modal overrides base modal width and keeps focus in-app', async () => {
  const { readFileSync } = await import('node:fs');
  const html = readFileSync(new URL('../public/index.html', import.meta.url), 'utf8');

  // .modal.reader-modal must be declared after .modal so it is not capped at 540px
  const baseModalIdx = html.indexOf('.modal {');
  const readerModalIdx = html.indexOf('.modal.reader-modal {');
  assert.ok(baseModalIdx > 0 && readerModalIdx > baseModalIdx, 'reader-modal CSS must appear after .modal');
  assert.match(html, /\.modal\.reader-modal\s*\{[^}]*max-width:\s*none/);

  // In-app reader controls (zoom, full-screen, page switcher, context subtitle) & strict sandbox
  for (const id of ['reader-tabs', 'reader-zoom-out', 'reader-zoom-reset', 'reader-zoom-in', 'reader-full', 'reader-sub', 'reader-stage', 'reader-frame']) {
    assert.ok(html.includes(`id="${id}"`), `expected #${id} in index.html`);
  }
  assert.doesNotMatch(html, /sandbox="[^"]*allow-same-origin/);

  // Mission wide view toggle and SSE-safe handoffs signature
  assert.ok(html.includes('id="msplit"'));
  assert.ok(html.includes('data-handoffs-sig'));
});
