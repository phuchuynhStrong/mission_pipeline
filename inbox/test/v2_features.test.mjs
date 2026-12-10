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
