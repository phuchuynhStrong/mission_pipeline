import { test, beforeEach, afterEach } from 'node:test';
import assert from 'node:assert/strict';
import { mkdtempSync, mkdirSync, writeFileSync, readFileSync, existsSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import crypto from 'node:crypto';
import { createServer } from '../server.mjs';
import { createItem, getItem, claimAnswer, appendDiscuss, normalizeOptions, normalizeAnnotations } from '../lib/items.mjs';
import { bodyText, discussBody, formatAnnotations } from '../lib/deliver.mjs';
import { parseUnifiedDiff, parseGuidedReview, verifyGuidedReviewCoverage } from '../lib/guided_review.mjs';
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
  return created;
}

beforeEach(() => {
  home = mkdtempSync(join(tmpdir(), 'inbox-review-ux-'));
  process.env.PIPELINE_HOME = home;
  resetWorkerCache();
  sent = [];
  srv = null;
});

afterEach(async () => {
  if (srv) await new Promise((r) => srv.close(r));
});

// 1x1 valid PNG bytes
const TINY_PNG = Buffer.from(
  'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=',
  'base64',
);

test('1. stale-artifact snapshot: createItem captures sha256 snapshot, server detects drift and serves sent vs current', async () => {
  const filesDir = join(home, 'files', 'APP', 'm1');
  mkdirSync(filesDir, { recursive: true });
  const detailFile = join(filesDir, 'review.md');
  writeFileSync(detailFile, '# Initial Review\nLine 2\n', 'utf8');
  const initialSha = crypto.createHash('sha256').update('# Initial Review\nLine 2\n').digest('hex');

  const item = await createItem({
    mission: { repo_slug: 'APP', id: 'm1', ticket: 'WBS-10', title: 'Snapshot test' },
    station: 'review',
    question: 'Check review.md',
    options: ['Approve', 'Fix'],
    detail_path: detailFile,
    route: { kind: 'outside_ask', run_id: 'run_1' },
  });

  assert.ok(item.detail_snapshot);
  assert.equal(item.detail_snapshot.sha256, initialSha);
  assert.equal(item.detail_snapshot.file, item.id + '.snapshot');
  assert.ok(existsSync(join(home, 'escalations', item.id + '.snapshot')));

  await start();

  // Before modification: not stale
  const r1 = await fetch(base + `/api/items/${item.id}/detail`, { headers: { 'X-Inbox-Token': token } });
  assert.equal(r1.status, 200);
  assert.equal(r1.headers.get('x-detail-stale'), '0');
  assert.equal(r1.headers.get('x-detail-snapshot-available'), '1');
  assert.equal(r1.headers.get('x-detail-version'), 'current');
  assert.equal(await r1.text(), '# Initial Review\nLine 2\n');

  // Modify live file
  writeFileSync(detailFile, '# Updated Review\nLine 2 changed\n', 'utf8');

  // Meta endpoint reports stale=true
  const metaRes = await fetch(base + `/api/items/${item.id}/detail?meta=1`, { headers: { 'X-Inbox-Token': token } });
  assert.equal(metaRes.status, 200);
  const meta = await metaRes.json();
  assert.equal(meta.stale, true);
  assert.equal(meta.snapshot_available, true);
  assert.equal(meta.live_exists, true);
  assert.equal(meta.kind, 'markdown');
  assert.equal(meta.sent_sha256, initialSha);
  assert.notEqual(meta.current_sha256, initialSha);

  // Default (current) serves live updated content with stale header
  const rCur = await fetch(base + `/api/items/${item.id}/detail`, { headers: { 'X-Inbox-Token': token } });
  assert.equal(rCur.status, 200);
  assert.equal(rCur.headers.get('x-detail-stale'), '1');
  assert.equal(rCur.headers.get('x-detail-version'), 'current');
  assert.match(await rCur.text(), /Updated Review/);

  // ?version=sent serves frozen snapshot
  const rSent = await fetch(base + `/api/items/${item.id}/detail?version=sent`, { headers: { 'X-Inbox-Token': token } });
  assert.equal(rSent.status, 200);
  assert.equal(rSent.headers.get('x-detail-stale'), '1');
  assert.equal(rSent.headers.get('x-detail-version'), 'sent');
  assert.equal(await rSent.text(), '# Initial Review\nLine 2\n');

  // If live file is deleted, ?version=sent still works and ?meta=1 reports live_exists=false
  rmSync(detailFile);
  const rMissing = await fetch(base + `/api/items/${item.id}/detail`, { headers: { 'X-Inbox-Token': token } });
  assert.equal(rMissing.status, 404);
  const missingBody = await rMissing.json();
  assert.equal(missingBody.snapshot_available, true);
  const rSentAfterDelete = await fetch(base + `/api/items/${item.id}/detail?version=sent`, { headers: { 'X-Inbox-Token': token } });
  assert.equal(rSentAfterDelete.status, 200);
  assert.equal(await rSentAfterDelete.text(), '# Initial Review\nLine 2\n');
});

test('2. draft annotations: persisted on discuss & answer, formatted in deliver.mjs, backwards compatible when omitted', async () => {
  const item = await createItem({
    mission: { repo_slug: 'APP', id: 'm2', ticket: 'WBS-20', title: 'Annotations test' },
    station: 'review',
    question: 'Review changes',
    options: ['Approve', 'Fix'],
    route: { kind: 'outside_ask', run_id: 'run_1' },
  });

  // Pure unit checks for normalizeAnnotations & formatAnnotations
  const norm = normalizeAnnotations([
    { file: 'review.md', line_start: 10, line_end: 12, quote: 'const x = 1;', comment: 'Rename x', version: 'sent' },
    { kind: 'image_pin', file: 'screen.png', x_pct: 42.54, y_pct: 68.19, comment: 'Misaligned button', version: 'current' },
    { comment: '   ' }, // ignored empty comment
  ]);
  assert.equal(norm.length, 2);
  assert.equal(norm[0].kind, 'line');
  assert.equal(norm[1].kind, 'image_pin');
  assert.equal(norm[1].x_pct, 42.5);
  assert.equal(norm[1].y_pct, 68.2);
  assert.equal(norm[1].pin, 1);

  const formatted = formatAnnotations(norm);
  assert.match(formatted, /Inline annotations \(2\):/);
  assert.match(formatted, /review\.md:L10-L12 \(sent version\)/);
  assert.match(formatted, /> const x = 1;/);
  assert.match(formatted, /Comment: Rename x/);
  assert.match(formatted, /screen\.png @ \(42\.5%, 68\.2%\) \[pin #1\] \(current version\)/);
  assert.match(formatted, /Comment: Misaligned button/);

  // Backwards compatibility: omitting annotations leaves bodyText & discussBody unchanged
  assert.equal(formatAnnotations([]), '');
  assert.equal(formatAnnotations(null), '');

  await start();

  // Discuss with line annotation
  const dRes = await fetch(base + `/api/items/${item.id}/discuss`, {
    method: 'POST',
    headers: { 'X-Inbox-Token': token, 'Content-Type': 'application/json' },
    body: JSON.stringify({
      text: 'Can you clarify this block?',
      annotations: [{ file: 'review.md', line_start: 4, line_end: 6, quote: 'if (!ok) return;', comment: 'Should this throw?' }],
    }),
  });
  assert.equal(dRes.status, 200);
  const dBody = await dRes.json();
  assert.equal(dBody.item.thread[0].annotations.length, 1);
  assert.match(sent[0].body, /Can you clarify this block\?/);
  assert.match(sent[0].body, /review\.md:L4-L6/);
  assert.match(sent[0].body, /Should this throw\?/);

  // Finalize answer with image_pin annotation
  const aRes = await fetch(base + `/api/items/${item.id}/answer`, {
    method: 'POST',
    headers: { 'X-Inbox-Token': token, 'Content-Type': 'application/json' },
    body: JSON.stringify({
      text: 'Fix first',
      annotations: [{ kind: 'image_pin', file: 'ui.png', x_pct: 25, y_pct: 75, comment: 'Padding too tight' }],
    }),
  });
  assert.equal(aRes.status, 200);
  const aBody = await aRes.json();
  assert.equal(aBody.item.status, 'answered');
  assert.equal(aBody.item.answer.annotations.length, 1);
  assert.match(sent[1].body, /Decision for mission m2/);
  assert.match(sent[1].body, /ui\.png @ \(25%, 75%\) \[pin #1\]/);
  assert.match(sent[1].body, /Padding too tight/);
  // Also carries prior thread annotation
  assert.match(sent[1].body, /Should this throw\?/);

  // Worker reply also appends annotations cleanly
  const repItem = {
    id: 'r1',
    route: { kind: 'worker_reply', run_id: 'run_1', msg_id: 'm', from_handle: 't' },
    answer: { text: 'Fix', annotations: [{ kind: 'line', file: 'a.js', line_start: 2, line_end: 2, comment: 'Null check' }] },
  };
  assert.match(bodyText(repItem), /^Fix\n\nInline annotations \(1\):\n1\. a\.js:L2/);
  assert.equal(bodyText({ ...repItem, answer: { text: 'Fix' } }), 'Fix');
  assert.equal(discussBody(item, 'Hello').includes('Inline annotations'), false);
});

test('3. guided review parser + real-diff coverage verification (100% covered, uncovered, unknown) + API endpoints', async () => {
  const sampleDiff = [
    'diff --git a/src/auth.mjs b/src/auth.mjs',
    '--- a/src/auth.mjs',
    '+++ b/src/auth.mjs',
    '@@ -1,3 +1,4 @@',
    ' export function login() {',
    '+  validateToken();',
    '   return true;',
    ' }',
    'diff --git a/src/db.mjs b/src/db.mjs',
    '--- a/src/db.mjs',
    '+++ b/src/db.mjs',
    '@@ -10,2 +10,3 @@',
    ' export function query() {',
    '+  return [];',
    ' }',
  ].join('\n');

  const parsedDiff = parseUnifiedDiff(sampleDiff);
  assert.deepEqual(parsedDiff.files.map((f) => f.path), ['src/auth.mjs', 'src/db.mjs']);

  // Case A: 100% covered
  const fullReview = parseGuidedReview({
    schema: 'guided-review/v1',
    title: 'Auth + DB walkthrough',
    sections: [
      { id: 's1', title: 'Auth', summary: 'Token check', files: [{ path: 'src/auth.mjs', note: 'Adds validateToken' }] },
      { id: 's2', title: 'DB', summary: 'Query stub', files: [{ path: 'src/db.mjs' }] },
    ],
  });
  assert.equal(fullReview.ok, true);
  const covFull = verifyGuidedReviewCoverage(fullReview.review, sampleDiff);
  assert.equal(covFull.verified, true);
  assert.deepEqual(covFull.covered_files, ['src/auth.mjs', 'src/db.mjs']);
  assert.deepEqual(covFull.uncovered_files, []);
  assert.deepEqual(covFull.unknown_files, []);
  assert.equal(covFull.sections[0].files[0].hunks_data.length, 1);

  // Case B: Uncovered + Unknown files
  const partialReview = parseGuidedReview({
    schema: 'guided-review/v1',
    sections: [
      { id: 's1', title: 'Auth only', files: [{ path: 'src/auth.mjs' }, { path: 'src/ghost.mjs' }] },
    ],
  });
  const covPart = verifyGuidedReviewCoverage(partialReview.review, sampleDiff);
  assert.equal(covPart.verified, false);
  assert.deepEqual(covPart.covered_files, ['src/auth.mjs']);
  assert.deepEqual(covPart.uncovered_files, ['src/db.mjs']);
  assert.deepEqual(covPart.unknown_files, ['src/ghost.mjs']);
  assert.equal(covPart.uncovered_diffs.length, 1);

  // Invalid schema rejected
  assert.equal(parseGuidedReview({ schema: 'wrong/v1', sections: [] }).ok, false);

  // API endpoints: /api/items/:id/guided-review and /api/missions/:slug/:id/guided-review
  const filesDir = join(home, 'files', 'APP', 'm3');
  mkdirSync(filesDir, { recursive: true });
  writeFileSync(join(filesDir, 'changes.diff'), sampleDiff, 'utf8');
  const grPath = join(filesDir, 'guided_review.json');
  writeFileSync(grPath, JSON.stringify({
    schema: 'guided-review/v1',
    title: 'Walkthrough',
    diff_path: 'changes.diff',
    sections: [{ id: 's1', title: 'Auth', files: [{ path: 'src/auth.mjs' }] }],
  }), 'utf8');

  mkdirSync(join(home, 'APP'), { recursive: true });
  writeFileSync(join(home, 'APP', 'm3.json'), JSON.stringify({
    id: 'm3', ticket: 'WBS-30', title: 'Guided review mission', repo: '/tmp/APP', repo_slug: 'APP',
    run_id: 'run_1', stage: 'review', updated: new Date().toISOString(), created: new Date().toISOString(),
    stages: { review: { status: 'waiting_user' } }, events: [],
  }));

  const item = await createItem({
    mission: { repo_slug: 'APP', id: 'm3', ticket: 'WBS-30', title: 'Guided review mission' },
    station: 'review',
    question: 'Review walkthrough',
    detail_path: grPath,
    route: { kind: 'outside_ask', run_id: 'run_1' },
  });

  await start();

  const ir = await fetch(base + `/api/items/${item.id}/guided-review`, { headers: { 'X-Inbox-Token': token } });
  assert.equal(ir.status, 200);
  const irJson = await ir.json();
  assert.equal(irJson.diff_found, true);
  assert.equal(irJson.coverage.verified, false);
  assert.deepEqual(irJson.coverage.uncovered_files, ['src/db.mjs']);

  const mr = await fetch(base + `/api/missions/APP/m3/guided-review`, { headers: { 'X-Inbox-Token': token } });
  assert.equal(mr.status, 200);
  const mrJson = await mr.json();
  assert.equal(mrJson.diff_found, true);
  assert.deepEqual(mrJson.coverage.covered_files, ['src/auth.mjs']);

  // Forbidden diff_path outside allowed roots -> 403
  writeFileSync(grPath, JSON.stringify({
    schema: 'guided-review/v1',
    diff_path: '/etc/hosts',
    sections: [],
  }), 'utf8');
  const badGr = await fetch(base + `/api/items/${item.id}/guided-review`, { headers: { 'X-Inbox-Token': token } });
  assert.equal(badGr.status, 403);
});

test('4. structured image options: backwards-compat, safe option-image serving, MIME & path guards', async () => {
  const filesDir = join(home, 'files', 'APP', 'm4');
  mkdirSync(filesDir, { recursive: true });
  const imgA = join(filesDir, 'opt-a.png');
  const txtBad = join(filesDir, 'not-an-image.txt');
  writeFileSync(imgA, TINY_PNG);
  writeFileSync(txtBad, 'hello');

  assert.deepEqual(normalizeOptions(['Yes', 'No']), ['Yes', 'No']);

  const item = await createItem({
    mission: { repo_slug: 'APP', id: 'm4', ticket: 'WBS-40', title: 'Visual options' },
    station: 'ui_review',
    question: 'Pick layout',
    options: [
      'Keep current',
      { label: 'Compact grid', image_path: imgA, caption: '2-column layout' },
      { label: 'Bad media', image_path: txtBad },
      { label: 'Outside path', image_path: '/etc/hosts' },
    ],
    detail_path: imgA,
    route: { kind: 'outside_ask', run_id: 'run_1' },
  });

  const saved = await getItem(item.id);
  assert.equal(saved.options[0], 'Keep current');
  assert.equal(saved.options[1].label, 'Compact grid');
  assert.equal(saved.options[1].caption, '2-column layout');

  await start();

  // Serving valid PNG option image
  const okImg = await fetch(base + `/api/items/${item.id}/option-image?idx=1&t=${token}`);
  assert.equal(okImg.status, 200);
  assert.equal(okImg.headers.get('content-type'), 'image/png');
  assert.equal(okImg.headers.get('x-content-type-options'), 'nosniff');
  assert.match(okImg.headers.get('content-security-policy'), /sandbox/);
  const buf = Buffer.from(await okImg.arrayBuffer());
  assert.deepEqual(buf, TINY_PNG);

  // Plain string option has no image -> 404
  const noImg = await fetch(base + `/api/items/${item.id}/option-image?idx=0`, { headers: { 'X-Inbox-Token': token } });
  assert.equal(noImg.status, 404);

  // Non-image file rejected with 415
  const badMime = await fetch(base + `/api/items/${item.id}/option-image?idx=2`, { headers: { 'X-Inbox-Token': token } });
  assert.equal(badMime.status, 415);

  // Path outside allowed roots rejected with 403
  const badPath = await fetch(base + `/api/items/${item.id}/option-image?idx=3`, { headers: { 'X-Inbox-Token': token } });
  assert.equal(badPath.status, 403);

  // Image detail_path also serves as image/png
  const detImg = await fetch(base + `/api/items/${item.id}/detail`, { headers: { 'X-Inbox-Token': token } });
  assert.equal(detImg.status, 200);
  assert.equal(detImg.headers.get('content-type'), 'image/png');
});

test('5. autoResolveSender fallback uses resolveSenderTerminal when autoResolveSender=true (headless autostart)', async () => {
  const item = await createItem({
    mission: { repo_slug: 'APP', id: 'm5', ticket: 'WBS-50', title: 'Headless test' },
    station: 'review',
    question: 'Approve?',
    options: ['Yes'],
    route: { kind: 'outside_ask', run_id: 'run_1' },
  });

  const calls = [];
  await start({
    senderHandle: '',
    autoResolveSender: true,
    deliverRun: async (_cmd, args) => {
      calls.push(args);
      if (args[0] === 'terminal' && args[1] === 'list') {
        return {
          stdout: JSON.stringify({
            ok: true,
            result: { terminals: [{ handle: 'term_shell_1', connected: true, orphaned: false }] },
          }),
          stderr: '',
        };
      }
      return { stdout: JSON.stringify({ ok: true, result: { messageId: 'msg_auto' } }), stderr: '' };
    },
  });

  const prevHandle = process.env.ORCA_TERMINAL_HANDLE;
  delete process.env.ORCA_TERMINAL_HANDLE;
  try {
    const res = await fetch(base + `/api/items/${item.id}/answer`, {
      method: 'POST',
      headers: { 'X-Inbox-Token': token, 'Content-Type': 'application/json' },
      body: JSON.stringify({ text: 'Yes' }),
    });
    assert.equal(res.status, 200);
    const body = await res.json();
    assert.equal(body.item.status, 'answered');
    assert.equal(body.item.delivery.message_id, 'msg_auto');
    const sendCall = calls.find((a) => a[0] === 'orchestration' && a[1] === 'send');
    assert.ok(sendCall);
    assert.ok(sendCall.includes('--from'));
    assert.ok(sendCall.includes('term_shell_1'));
  } finally {
    if (prevHandle !== undefined) process.env.ORCA_TERMINAL_HANDLE = prevHandle;
  }
});

test('6. index.html includes split review modal, stale banner, version toggle, lightbox, and strict iframe sandboxing', () => {
  const html = readFileSync(new URL('../public/index.html', import.meta.url), 'utf8');
  for (const id of [
    'review-modal', 'review-stale', 'review-ver-sent', 'review-ver-current',
    'review-split', 'review-left-body', 'review-right', 'review-pane-full',
    'img-lightbox', 'img-lb-img',
  ]) {
    assert.ok(html.includes(`id="${id}"`), `expected #${id} in index.html`);
  }
  assert.doesNotMatch(html, /sandbox="[^"]*allow-same-origin/);
  // renderReviewRight must filter nullish children before native replaceChildren() so literal "null" text nodes never appear.
  assert.match(html, /host\.replaceChildren\(\.\.\.\[[\s\S]*?\]\.filter\(Boolean\)\)/);
});
