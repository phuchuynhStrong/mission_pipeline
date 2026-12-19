// Tests for Inkdrop-inspired Factory Inbox UX (Phases 1-4 backend).
import { test } from 'node:test';
import assert from 'node:assert/strict';
import crypto from 'node:crypto';
import fsp from 'node:fs/promises';
import os from 'node:os';
import path from 'node:path';

import { createItem, listItems, updateItemTriage } from '../lib/items.mjs';
import { bodyText, discussBody, formatDocDiff } from '../lib/deliver.mjs';
import {
  isEditableMarkdownPath,
  computeUnifiedDiff,
  parseChecklist,
  toggleChecklistLine,
  parseOwnerMetadata,
} from '../lib/doc_edit.mjs';
import { parseSearchQuery } from '../lib/search.mjs';
import { overview } from '../lib/overview.mjs';
import { createServer } from '../server.mjs';

async function mkHome(t) {
  const dir = await fsp.mkdtemp(path.join(os.tmpdir(), 'inkdrop-ux-test-'));
  const prev = process.env.PIPELINE_HOME;
  process.env.PIPELINE_HOME = dir;
  t.after(async () => {
    if (prev === undefined) delete process.env.PIPELINE_HOME;
    else process.env.PIPELINE_HOME = prev;
    await fsp.rm(dir, { recursive: true, force: true });
  });
  return dir;
}

async function startServer(t, home, opts = {}) {
  const srv = await createServer({
    home,
    senderHandle: 'term_test_sender',
    workerList: async () => [],
    ...opts,
  });
  await new Promise((r) => srv.server.listen(0, '127.0.0.1', r));
  const { port } = srv.server.address();
  t.after(() => new Promise((r) => srv.server.close(r)));
  return { base: `http://127.0.0.1:${port}`, token: srv.token };
}

function sha256(str) {
  return crypto.createHash('sha256').update(str, 'utf8').digest('hex');
}

test('Phase 1 unit: isEditableMarkdownPath, computeUnifiedDiff, and formatDocDiff', () => {
  assert.equal(isEditableMarkdownPath('/tmp/files/repo/m1/validation.md'), true);
  assert.equal(isEditableMarkdownPath('/tmp/files/repo/m1/spec.markdown'), true);
  assert.equal(isEditableMarkdownPath('/tmp/files/repo/m1/owner_page.MDX'), true);
  assert.equal(isEditableMarkdownPath('/tmp/files/repo/m1/changes.diff'), false);
  assert.equal(isEditableMarkdownPath('/tmp/files/repo/m1/fix.patch'), false);
  assert.equal(isEditableMarkdownPath('/tmp/files/repo/m1/app.js'), false);
  assert.equal(isEditableMarkdownPath('/tmp/files/repo/m1/page.html'), false);
  assert.equal(isEditableMarkdownPath('/tmp/files/repo/m1/shot.png'), false);

  assert.equal(computeUnifiedDiff('hello\nworld\n', 'hello\nworld\n'), '');
  const diff = computeUnifiedDiff(
    '# Plan\n\n- Keep old behavior\n- Ship v1\n',
    '# Plan\n\n- Use new behavior\n- Ship v1\n- Add tests\n',
    { fromLabel: 'a/validation.md', toLabel: 'b/validation.md' },
  );
  assert.match(diff, /^--- a\/validation\.md\n\+\+\+ b\/validation\.md\n@@ /);
  assert.match(diff, /-.*Keep old behavior/);
  assert.match(diff, /\+.*Use new behavior/);
  assert.match(diff, /\+- Add tests/);

  const formatted = formatDocDiff(diff);
  assert.match(formatted, /Document edits \(unified diff\):\n```diff\n/);
  assert.equal(formatDocDiff(''), '');

  const item = {
    id: 'it-1',
    station: 'validate',
    question: 'Check spec?',
    mission: { repo_slug: 'web', id: 'm1', ticket: 'ENG-1' },
    route: { kind: 'outside_ask', run_id: 'run_1' },
    answer: { text: 'Looks good with edits', doc_diff: diff },
  };
  const body = bodyText(item);
  assert.match(body, /Looks good with edits/);
  assert.match(body, /```diff\n--- a\/validation\.md/);

  const dBody = discussBody(item, 'Can we adjust line 3?', null, diff);
  assert.match(dBody, /Latest user message: Can we adjust line 3\?/);
  assert.match(dBody, /```diff\n--- a\/validation\.md/);
});

test('Phase 1 E2E: detail?meta=1 editable flag, detail-edit save/conflict/revisions/answer/discuss', async (t) => {
  const home = await mkHome(t);
  const filesDir = path.join(home, 'files', 'web', 'm1');
  await fsp.mkdir(filesDir, { recursive: true });
  const mdPath = path.join(filesDir, 'validation.md');
  const initialMd = '# Validation\n\n- [ ] Check auth\n- [ ] Verify logs\n';
  await fsp.writeFile(mdPath, initialMd, 'utf8');

  const diffPath = path.join(filesDir, 'changes.diff');
  await fsp.writeFile(diffPath, 'diff --git a/a.js b/a.js\n+console.log(1);\n', 'utf8');

  const outsidePath = path.join(os.tmpdir(), `outside-inkdrop-${process.pid}-${Date.now()}.md`);
  await fsp.writeFile(outsidePath, '# Secret\n', 'utf8');
  t.after(() => fsp.rm(outsidePath, { force: true }));

  const mdItem = await createItem({
    station: 'validate',
    mission: { repo_slug: 'web', id: 'm1', ticket: 'ENG-101', title: 'Auth validation' },
    question: 'Approve validation plan?',
    detail_path: mdPath,
    route: { kind: 'outside_ask', run_id: 'run_1' },
  });
  const diffItem = await createItem({
    station: 'review',
    mission: { repo_slug: 'web', id: 'm1', ticket: 'ENG-101', title: 'Code diff' },
    question: 'Review diff?',
    detail_path: diffPath,
    route: { kind: 'outside_ask', run_id: 'run_1' },
  });
  const outsideItem = await createItem({
    station: 'validate',
    mission: { repo_slug: 'web', id: 'm1', ticket: 'ENG-101', title: 'Outside' },
    question: 'Outside?',
    detail_path: outsidePath,
    route: { kind: 'outside_ask', run_id: 'run_1' },
  });

  const deliveredBodies = [];
  const { base, token } = await startServer(t, home, {
    deliverRun: async (_cmd, args) => {
      const bfIdx = args.indexOf('--body-file');
      if (bfIdx >= 0) {
        deliveredBodies.push(await fsp.readFile(args[bfIdx + 1], 'utf8'));
      }
      return { stdout: JSON.stringify({ ok: true, result: { messageId: 'msg_ok_' + deliveredBodies.length } }), stderr: '' };
    },
  });

  // 1. meta=1 exposes editable: true for markdown, false for .diff
  const mdMeta = await (await fetch(`${base}/api/items/${mdItem.id}/detail?meta=1&t=${token}`)).json();
  assert.equal(mdMeta.editable, true);
  assert.equal(mdMeta.current_sha256, sha256(initialMd));
  assert.equal(mdMeta.checklist.total, 2);
  assert.equal(mdMeta.checklist.done, 0);

  const diffMeta = await (await fetch(`${base}/api/items/${diffItem.id}/detail?meta=1&t=${token}`)).json();
  assert.equal(diffMeta.editable, false);

  // 2. Rejects non-markdown (403 not_editable) and outside path (403 forbidden_path)
  const rDiff = await fetch(`${base}/api/items/${diffItem.id}/detail-edit`, {
    method: 'POST',
    headers: { 'content-type': 'application/json', 'x-inbox-token': token },
    body: JSON.stringify({ content: 'hacked', base_sha256: sha256('x'), action: 'save' }),
  });
  assert.equal(rDiff.status, 403);

  const rOutside = await fetch(`${base}/api/items/${outsideItem.id}/detail-edit`, {
    method: 'POST',
    headers: { 'content-type': 'application/json', 'x-inbox-token': token },
    body: JSON.stringify({ content: 'hacked', base_sha256: sha256('# Secret\n'), action: 'save' }),
  });
  assert.equal(rOutside.status, 403);

  // 3. Rejects stale base_sha256 with 409 conflict
  const rConflict = await fetch(`${base}/api/items/${mdItem.id}/detail-edit`, {
    method: 'POST',
    headers: { 'content-type': 'application/json', 'x-inbox-token': token },
    body: JSON.stringify({ content: '# Changed\n', base_sha256: 'deadbeef', action: 'save' }),
  });
  assert.equal(rConflict.status, 409);
  const conflictJson = await rConflict.json();
  assert.equal(conflictJson.error, 'conflict');
  assert.equal(conflictJson.current_sha256, sha256(initialMd));

  // 4. action: "save" writes atomically, saves rev-1.md, returns unified diff
  const v2Md = '# Validation\n\n- [x] Check auth\n- [ ] Verify logs\n- [ ] Test SSO\n';
  const rSave = await fetch(`${base}/api/items/${mdItem.id}/detail-edit`, {
    method: 'POST',
    headers: { 'content-type': 'application/json', 'x-inbox-token': token },
    body: JSON.stringify({ content: v2Md, base_sha256: sha256(initialMd), action: 'save' }),
  });
  assert.equal(rSave.status, 200);
  const saveJson = await rSave.json();
  assert.equal(saveJson.ok, true);
  assert.equal(saveJson.rev, 1);
  assert.equal(saveJson.revision, `${mdItem.id}.rev-1.md`);
  assert.equal(saveJson.sha256, sha256(v2Md));
  assert.equal(saveJson.checklist.done, 1);
  assert.equal(saveJson.checklist.total, 3);
  assert.match(saveJson.diff, /\+- \[ \] Test SSO/);
  assert.equal(await fsp.readFile(mdPath, 'utf8'), v2Md);
  assert.equal(await fsp.readFile(path.join(home, 'escalations', `${mdItem.id}.rev-1.md`), 'utf8'), v2Md);

  // 5. action: "discuss" saves rev-2.md and delivers diff in discussBody
  const v3Md = '# Validation\n\n- [x] Check auth\n- [x] Verify logs\n- [ ] Test SSO\n';
  const rDiscuss = await fetch(`${base}/api/items/${mdItem.id}/detail-edit`, {
    method: 'POST',
    headers: { 'content-type': 'application/json', 'x-inbox-token': token },
    body: JSON.stringify({ content: v3Md, base_sha256: saveJson.sha256, note: 'Added SSO check', action: 'discuss' }),
  });
  assert.equal(rDiscuss.status, 200);
  const discussJson = await rDiscuss.json();
  assert.equal(discussJson.rev, 2);
  assert.equal(discussJson.item.status, 'open');
  assert.equal(deliveredBodies.length, 1);
  assert.match(deliveredBodies[0], /Added SSO check/);
  assert.match(deliveredBodies[0], /```diff\n--- a\/validation\.md/);

  // 6. action: "answer" saves rev-3.md and delivers diff in bodyText, closing as answered
  const v4Md = '# Validation\n\n- [x] Check auth\n- [x] Verify logs\n- [x] Test SSO\n';
  const rAnswer = await fetch(`${base}/api/items/${mdItem.id}/detail-edit`, {
    method: 'POST',
    headers: { 'content-type': 'application/json', 'x-inbox-token': token },
    body: JSON.stringify({ content: v4Md, base_sha256: discussJson.sha256, note: 'Approved with edits', action: 'answer' }),
  });
  assert.equal(rAnswer.status, 200);
  const ansJson = await rAnswer.json();
  assert.equal(ansJson.rev, 3);
  assert.equal(ansJson.item.status, 'answered');
  assert.equal(deliveredBodies.length, 2);
  assert.match(deliveredBodies[1], /Approved with edits/);
  assert.match(deliveredBodies[1], /```diff\n--- a\/validation\.md/);
});

test('Phase 2: PATCH /api/items/<id>/triage and pinned-first sort order', async (t) => {
  const home = await mkHome(t);
  const it1 = await createItem({
    station: 'validate',
    mission: { repo_slug: 'web', id: 'm1', ticket: 'ENG-1' },
    question: 'First item',
    route: { kind: 'outside_ask', run_id: 'run_1' },
  });
  await new Promise((r) => setTimeout(r, 15));
  const it2 = await createItem({
    station: 'escalation',
    mission: { repo_slug: 'web', id: 'm2', ticket: 'ENG-2' },
    question: 'Second item',
    route: { kind: 'outside_ask', run_id: 'run_1' },
  });

  // Before pinning: newest first (it2 before it1)
  let listed = await listItems();
  assert.equal(listed[0].id, it2.id);
  assert.equal(listed[1].id, it1.id);

  const { base, token } = await startServer(t, home);

  // Token required
  const rNoTok = await fetch(`${base}/api/items/${it1.id}/triage`, {
    method: 'PATCH',
    headers: { 'content-type': 'application/json' },
    body: JSON.stringify({ pinned: true }),
  });
  assert.equal(rNoTok.status, 403);

  // Pin it1 and put it2 on_hold
  const rPin = await fetch(`${base}/api/items/${it1.id}/triage`, {
    method: 'PATCH',
    headers: { 'content-type': 'application/json', 'x-inbox-token': token },
    body: JSON.stringify({ pinned: true }),
  });
  assert.equal(rPin.status, 200);
  const pinJson = await rPin.json();
  assert.equal(pinJson.item.pinned, true);
  assert.equal(pinJson.item.status, 'open'); // delivery status untouched

  const rHold = await fetch(`${base}/api/items/${it2.id}/triage`, {
    method: 'PATCH',
    headers: { 'content-type': 'application/json', 'x-inbox-token': token },
    body: JSON.stringify({ triage_status: 'on_hold' }),
  });
  assert.equal(rHold.status, 200);
  const holdJson = await rHold.json();
  assert.equal(holdJson.item.triage_status, 'on_hold');
  assert.equal(holdJson.item.status, 'open'); // still open for delivery

  // Invalid triage_status -> 400
  const rBad = await fetch(`${base}/api/items/${it2.id}/triage`, {
    method: 'PATCH',
    headers: { 'content-type': 'application/json', 'x-inbox-token': token },
    body: JSON.stringify({ triage_status: 'snoozed' }),
  });
  assert.equal(rBad.status, 400);

  // Pinned item now sorts first
  listed = await listItems();
  assert.equal(listed[0].id, it1.id);
  assert.equal(listed[1].id, it2.id);

  // Direct helper test
  const updated = await updateItemTriage(it2.id, { triage_status: 'active', pinned: false });
  assert.equal(updated.triage_status, 'active');
});

test('Phase 3: GFM checklist parser, byte-preserving toggle, overview progress, and checklist-toggle route', async (t) => {
  const md = [
    '# Owner Page',
    'Risk: Medium',
    '',
    '- [ ] Verify migration',
    '- [x] Run unit tests',
    '  * [ ] Check mobile layout',
    '```md',
    '- [ ] Inside code fence (must ignore)',
    '```',
    '1. [ ] Final sign-off',
  ].join('\n');

  const cl = parseChecklist(md);
  assert.equal(cl.total, 4);
  assert.equal(cl.done, 1);
  assert.deepEqual(cl.items.map((i) => i.line_index), [3, 4, 5, 9]);

  const meta = parseOwnerMetadata(md);
  assert.equal(meta.risk, 'Medium');

  // Toggle line 3 to checked -> only line 3 changes
  const tog = toggleChecklistLine(md, 3, true);
  assert.equal(tog.ok, true);
  assert.equal(tog.changed, true);
  assert.equal(tog.checklist.done, 2);
  assert.equal(tog.checklist.total, 4);
  const origLines = md.split('\n');
  const nextLines = tog.content.split('\n');
  assert.equal(nextLines[3], '- [x] Verify migration');
  for (let i = 0; i < origLines.length; i++) {
    if (i !== 3) assert.equal(nextLines[i], origLines[i]);
  }

  // Rejects non-checkbox line (e.g. inside fence line 7 or header line 0)
  assert.equal(toggleChecklistLine(md, 0, true).ok, false);
  assert.equal(toggleChecklistLine(md, 7, true).ok, false);

  // E2E route + overview enrichment
  const home = await mkHome(t);
  const filesDir = path.join(home, 'files', 'web', 'm2');
  await fsp.mkdir(filesDir, { recursive: true });
  const ownerPath = path.join(filesDir, 'owner_page.md');
  await fsp.writeFile(ownerPath, md, 'utf8');

  const item = await createItem({
    station: 'qa_confirm',
    mission: { repo_slug: 'web', id: 'm2', ticket: 'ENG-202', title: 'Owner sign-off' },
    question: 'Sign off Owner Page?',
    detail_path: ownerPath,
    route: { kind: 'outside_ask', run_id: 'run_1' },
  });

  const ov = await overview({ home, workerList: async () => [] });
  const ovItem = ov.items.find((i) => i.id === item.id);
  assert.deepEqual(ovItem.checklist, { done: 1, total: 4 });

  const { base, token } = await startServer(t, home);
  const rToggle = await fetch(`${base}/api/items/${item.id}/checklist-toggle`, {
    method: 'POST',
    headers: { 'content-type': 'application/json', 'x-inbox-token': token },
    body: JSON.stringify({ line_index: 3, checked: true, base_sha256: sha256(md) }),
  });
  assert.equal(rToggle.status, 200);
  const togJson = await rToggle.json();
  assert.equal(togJson.ok, true);
  assert.equal(togJson.checklist.done, 2);
  assert.equal(togJson.checklist.total, 4);

  // Stale sha rejected with 409
  const rStale = await fetch(`${base}/api/items/${item.id}/checklist-toggle`, {
    method: 'POST',
    headers: { 'content-type': 'application/json', 'x-inbox-token': token },
    body: JSON.stringify({ line_index: 5, checked: true, base_sha256: sha256(md) }),
  });
  assert.equal(rStale.status, 409);
});

test('Phase 4: search qualifier parser and GET /api/search?q=...', async (t) => {
  const parsed = parseSearchQuery('station:validate repo:web status:on_hold "auth flow" timeout');
  assert.deepEqual(parsed.stations, ['validate']);
  assert.deepEqual(parsed.repos, ['web']);
  assert.deepEqual(parsed.statuses, ['on_hold']);
  assert.deepEqual(parsed.terms, ['auth flow', 'timeout']);

  const home = await mkHome(t);
  await fsp.mkdir(path.join(home, 'web'), { recursive: true });
  await fsp.writeFile(path.join(home, 'web', 'm1.json'), JSON.stringify({
    id: 'm1',
    repo_slug: 'web',
    ticket: 'ENG-301',
    title: 'Checkout refactor',
    stage: 'validate',
    stages: { validate: { status: 'waiting_user' } },
    updated: new Date().toISOString(),
  }));
  const filesDir = path.join(home, 'files', 'web', 'm1');
  await fsp.mkdir(filesDir, { recursive: true });
  const valPath = path.join(filesDir, 'validation.md');
  await fsp.writeFile(valPath, '# Checkout Validation\n\n## Stripe Webhook Retry\nDetails here.\n', 'utf8');

  const outsidePath = path.join(os.tmpdir(), `outside-search-${process.pid}-${Date.now()}.md`);
  await fsp.writeFile(outsidePath, '# Top Secret Heading\n', 'utf8');
  t.after(() => fsp.rm(outsidePath, { force: true }));

  const it1 = await createItem({
    station: 'validate',
    mission: { repo_slug: 'web', id: 'm1', ticket: 'ENG-301', title: 'Checkout refactor' },
    question: 'Approve checkout validation?',
    detail_path: valPath,
    route: { kind: 'outside_ask', run_id: 'run_1' },
  });
  const it2 = await createItem({
    station: 'escalation',
    mission: { repo_slug: 'api', id: 'm9', ticket: 'API-9', title: 'DB migration' },
    question: 'Advisor needed for schema lock',
    detail_path: outsidePath,
    route: { kind: 'outside_ask', run_id: 'run_1' },
  });
  await updateItemTriage(it2.id, { triage_status: 'on_hold' });

  const { base, token } = await startServer(t, home);

  // Qualifier: station:validate repo:web + heading match
  const r1 = await (await fetch(`${base}/api/search?q=${encodeURIComponent('station:validate repo:web Stripe')}&t=${token}`)).json();
  assert.ok(r1.results.some((x) => x.kind === 'item' && x.id === it1.id));
  assert.ok(r1.results.some((x) => x.kind === 'artifact' && x.title === 'validation.md'));
  assert.ok(!r1.results.some((x) => x.id === it2.id));

  // Qualifier: status:on_hold
  const r2 = await (await fetch(`${base}/api/search?q=${encodeURIComponent('status:on_hold')}&t=${token}`)).json();
  assert.equal(r2.results.length, 1);
  assert.equal(r2.results[0].id, it2.id);

  // Outside file heading must NEVER be indexed or matched
  const r3 = await (await fetch(`${base}/api/search?q=${encodeURIComponent('Top Secret Heading')}&t=${token}`)).json();
  assert.equal(r3.results.length, 0);
});

test('Web UI smoke: index.html parses cleanly and wires all 4 Inkdrop UX phases', async () => {
  const html = await fsp.readFile(new URL('../public/index.html', import.meta.url), 'utf8');
  // Extract inline script and verify JS syntax with Function constructor
  const scripts = [...html.matchAll(/<script>([\s\S]*?)<\/script>/g)];
  assert.ok(scripts.length >= 1, 'expected inline script in index.html');
  for (const [, code] of scripts) {
    assert.doesNotThrow(() => new Function(code), 'index.html inline script must have valid JS syntax');
  }
  // Phase 1: direct edit, diff preview, detail-edit endpoint
  assert.match(html, /\/detail-edit/);
  assert.match(html, /Save & Send Diff to Mission/);
  assert.match(html, /clientUnifiedDiff/);
  // Phase 2: 3-pane shell, rail collapse, focus mode, triage PATCH
  assert.match(html, /id="ink-shell"/);
  assert.match(html, /id="ink-rail"/);
  assert.match(html, /id="ink-work"/);
  assert.match(html, /\/triage/);
  assert.match(html, /toggleInkFocus/);
  assert.match(html, /toggleInkRail/);
  // Phase 3: checklist toggle & progress pill
  assert.match(html, /\/checklist-toggle/);
  assert.match(html, /ink-cl-pill/);
  assert.match(html, /Approve & Send Checked State/);
  // Phase 4: Telescope search, qualifiers, nav history, sessionStorage draft persistence
  assert.match(html, /\/api\/search\?q=/);
  assert.match(html, /stepNavHistory/);
  assert.match(html, /factory-inbox-drafts-v1/);
  // Workspace stability: persistent DOM shells prevent HTML iframe reload, chat scroll jump, and textarea focus loss on SSE ticks
  assert.match(html, /const inkDom = \{/);
  assert.match(html, /artStageKey !== inkDom\.artStageKey/);
  assert.match(html, /composerKey !== inkDom\.decComposerKey/);
  assert.match(html, /decThreadKey !== inkDom\.decThreadKey/);
  assert.match(html, /function threadSig\(/);
  assert.match(html, /data-order-page-sig/);
  assert.match(html, /function renderArtifactsTab\(/);
  assert.match(html, /function renderHandoffsTab\(/);
  assert.match(html, /const propCardCache = new Map\(/);
  assert.match(html, /function updateOpenCard\(/);
});

