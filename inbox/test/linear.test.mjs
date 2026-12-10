import test from 'node:test';
import assert from 'node:assert/strict';
import fsp from 'node:fs/promises';
import os from 'node:os';
import path from 'node:path';

import {
  fetchLinearIssue, fetchLinearList, fetchLinearSearch,
  isValidLinearId, resetLinearCache,
} from '../lib/linear.mjs';
import { createServer } from '../server.mjs';

test('isValidLinearId accepts keys and UUIDs and rejects garbage', () => {
  assert.equal(isValidLinearId('WBS-15469'), true);
  assert.equal(isValidLinearId('eng_2-99'), true);
  assert.equal(isValidLinearId('258f7b6a-f59b-4f8e-b453-bbd4855089a9'), true);
  assert.equal(isValidLinearId('../etc/passwd'), false);
  assert.equal(isValidLinearId('WBS-15469; rm -rf /'), false);
  assert.equal(isValidLinearId(''), false);
});

test('fetchLinearIssue caches 60s, refreshes on demand, and never caches failures', async () => {
  resetLinearCache();
  let calls = 0;
  const run = async (args) => {
    calls++;
    assert.deepEqual(args, ['linear', 'issue', 'WBS-123', '--comments', '--children', '--attachments', '--relations', '--json']);
    return {
      issue: { id: 'u1', identifier: 'WBS-123', title: 'Test issue' },
      comments: [{ id: 'c1', body: 'hi' }],
      children: [],
      attachments: [],
      relations: [],
      meta: { partial: false },
    };
  };
  const a = await fetchLinearIssue('WBS-123', { run, now: 1000 });
  assert.equal(a.issue.identifier, 'WBS-123');
  assert.equal(calls, 1);

  // Cached hit
  const b = await fetchLinearIssue('wbs-123', { run, now: 30_000 });
  assert.equal(b.issue.title, 'Test issue');
  assert.equal(calls, 1);

  // Forced refresh bypasses cache
  await fetchLinearIssue('WBS-123', { run, refresh: true, now: 31_000 });
  assert.equal(calls, 2);

  // Invalid ID rejected before calling runner
  await assert.rejects(() => fetchLinearIssue('bad id!', { run }), (e) => e.code === 'BAD_ID');
  assert.equal(calls, 2);

  // Failure is not cached
  resetLinearCache();
  let failCalls = 0;
  const flaky = async () => {
    failCalls++;
    if (failCalls === 1) throw new Error('network down');
    return { issue: { id: 'u2', identifier: 'WBS-999', title: 'Recovered' } };
  };
  await assert.rejects(() => fetchLinearIssue('WBS-999', { run: flaky, now: 1000 }));
  const ok = await fetchLinearIssue('WBS-999', { run: flaky, now: 2000 });
  assert.equal(ok.issue.title, 'Recovered');
  assert.equal(failCalls, 2);
});

test('fetchLinearList validates filter/limit/team and caches 30s', async () => {
  resetLinearCache();
  const seen = [];
  const run = async (args) => {
    seen.push(args);
    return { issues: [{ identifier: 'WBS-1', title: 'One' }], truncated: false };
  };
  const r1 = await fetchLinearList({ filter: 'open', team: 'WBS', limit: 200, run, now: 1000 });
  assert.equal(r1.issues.length, 1);
  assert.deepEqual(seen[0], ['linear', 'list', '--filter', 'open', '--limit', '50', '--team', 'WBS', '--json']);

  // Cached hit
  await fetchLinearList({ filter: 'open', team: 'WBS', limit: 50, run, now: 10_000 });
  assert.equal(seen.length, 1);

  // Invalid filter falls back to assigned
  await fetchLinearList({ filter: 'bogus', limit: 5, run, now: 10_000 });
  assert.deepEqual(seen[1], ['linear', 'list', '--filter', 'assigned', '--limit', '5', '--json']);
});

test('fetchLinearSearch validates query', async () => {
  await assert.rejects(() => fetchLinearSearch('   ', { run: async () => ({}) }), (e) => e.code === 'BAD_QUERY');
  const res = await fetchLinearSearch('layout', {
    run: async (args) => {
      assert.deepEqual(args, ['linear', 'search', 'layout', '--limit', '20', '--json']);
      return { issues: [{ identifier: 'WBS-15469', title: 'Layout' }] };
    },
  });
  assert.equal(res.issues.length, 1);
});

test('server exposes /api/linear/issue/:id, /api/linear/list, and /api/linear/search with auth', async () => {
  const home = await fsp.mkdtemp(path.join(os.tmpdir(), 'pipe-lin-'));
  const srv = await createServer({
    home,
    senderHandle: 'term_test',
    workerList: async () => [],
    linearIssue: async (id, opts) => {
      if (id === 'BAD') { const e = new Error('bad'); e.code = 'BAD_ID'; throw e; }
      return { issue: { identifier: id, title: 'Ticket ' + id, refresh: Boolean(opts.refresh) }, comments: [], children: [], attachments: [], relations: [] };
    },
    linearList: async ({ filter, limit }) => ({ issues: [{ identifier: 'WBS-1', filter, limit }], truncated: false }),
    linearSearch: async (q) => ({ issues: [{ identifier: 'WBS-2', q }] }),
  });
  await new Promise((r) => srv.server.listen(0, '127.0.0.1', r));
  const { port } = srv.server.address();
  const base = `http://127.0.0.1:${port}`;
  const hdr = { 'x-inbox-token': srv.token };
  try {
    // Requires auth
    const unauth = await fetch(base + '/api/linear/list');
    assert.equal(unauth.status, 403);

    const listRes = await fetch(base + '/api/linear/list?filter=open&limit=10', { headers: hdr });
    assert.equal(listRes.status, 200);
    const listBody = await listRes.json();
    assert.equal(listBody.issues[0].filter, 'open');
    assert.equal(listBody.issues[0].limit, 10);

    const issRes = await fetch(base + '/api/linear/issue/WBS-15469?refresh=1', { headers: hdr });
    assert.equal(issRes.status, 200);
    const issBody = await issRes.json();
    assert.equal(issBody.issue.identifier, 'WBS-15469');
    assert.equal(issBody.issue.refresh, true);

    const badRes = await fetch(base + '/api/linear/issue/BAD', { headers: hdr });
    assert.equal(badRes.status, 400);

    const sEmpty = await fetch(base + '/api/linear/search?q=', { headers: hdr });
    assert.equal(sEmpty.status, 400);

    const sOk = await fetch(base + '/api/linear/search?q=surface', { headers: hdr });
    assert.equal(sOk.status, 200);
    assert.equal((await sOk.json()).issues[0].q, 'surface');
  } finally {
    await new Promise((r) => srv.server.close(r));
    await fsp.rm(home, { recursive: true, force: true });
  }
});

test('embedded Linear ticket viewer shares reader-modal mechanism and Linear-like layout', async () => {
  const html = await fsp.readFile(new URL('../public/index.html', import.meta.url), 'utf8');

  // Linear modal must share the embedded reader-bg / reader-modal shell (never capped at 540px)
  assert.match(html, /<div class="modal-bg reader-bg" id="linear-modal"/);
  assert.match(html, /<div class="modal reader-modal lin-modal" id="linear-dialog"/);
  for (const id of ['lin-m-crumb', 'lin-zoom-out', 'lin-zoom-reset', 'lin-zoom-in', 'lin-m-full', 'lin-m-stage', 'lin-m-body']) {
    assert.ok(html.includes(`id="${id}"`), `expected #${id} in index.html`);
  }

  // Linear-like two-pane layout (main canvas + right properties sidebar), icons, and threaded comments
  for (const cls of ['.lin-layout', '.lin-main', '.lin-side', '.lin-prop', '.lin-thread', '.lin-replies']) {
    assert.ok(html.includes(cls), `expected ${cls} style in index.html`);
  }
  assert.ok(html.includes('function linStatusIcon('), 'expected linStatusIcon helper');
  assert.ok(html.includes('function linPriorityIcon('), 'expected linPriorityIcon helper');
});
