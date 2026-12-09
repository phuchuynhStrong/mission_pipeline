import { test, beforeEach } from 'node:test';
import assert from 'node:assert/strict';
import { mkdtempSync, mkdirSync, writeFileSync, readFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { readMetrics, setMetric, summarize, failuresOf, readEvals, listProposals, decideProposal, checkMetricValue, health } from '../lib/health.mjs';

let home;
beforeEach(() => {
  home = mkdtempSync(join(tmpdir(), 'inbox-health-'));
  process.env.PIPELINE_HOME = home;
});

// Line shape copied from scripts/state.py cmd_metrics add.
function line(id, over = {}) {
  return {
    kind: 'line', id, at: '2026-12-08T14:00:00+07:00',
    mission: { repo_slug: 'APP', id: 'm-' + id, ticket: 'WBS-' + id, title: 't' },
    pr: { number: 1, url: 'https://x/pull/1' }, merged_at: '2026-12-08T14:00:00+07:00', merge_sha: 'abc',
    pr_created_at: '2026-12-08T12:00:00+07:00', pr_open_to_merge_min: 120, wall_minutes: 300, agent_minutes: 30,
    review_fix_rounds: 0, greptile: '5/5', validate: { result: null, phuc_verdict: null }, risk: { agent: null, phuc: null },
    reverted: null, tokens: null, trace: { mission_file: '/x', files_dir: null }, ...over,
  };
}
const NOW = Date.parse('2026-12-09T12:00:00+07:00');
function putLog(rows) {
  writeFileSync(join(home, 'metrics.jsonl'), rows.map((r) => (typeof r === 'string' ? r : JSON.stringify(r))).join('\n') + '\n');
}

test('readMetrics folds set rows and skips bad rows and unknown fields', async () => {
  putLog([line('1'), '{not json', '[1]', { kind: 'set', id: ['1'], field: 'risk.phuc', value: 'Low' },
    { kind: 'set', id: '1', field: ['risk.phuc'], value: 'Low' }, { kind: 'line', id: 7 }, { kind: 'set', id: '1', field: 'risk.phuc', value: 'High' },
    { kind: 'set', id: '1', field: 'greptile', value: '1/5' }, { kind: 'set', id: 'nope', field: 'risk.phuc', value: 'Low' }]);
  const [l] = await readMetrics(home);
  assert.equal(l.risk.phuc, 'High');
  assert.equal(l.greptile, '5/5');
  assert.deepEqual(await readMetrics(join(home, 'missing')), []);
});

test('setMetric appends a set row; refuses unknown line, field or value', async () => {
  putLog([line('1')]);
  const l = await setMetric(home, '1', 'reverted', { at: '2026-12-09', sha: 'def' });
  assert.deepEqual(l.reverted, { at: '2026-12-09', sha: 'def' });
  await assert.rejects(setMetric(home, 'nope', 'risk.phuc', 'Low'), { code: 'NOT_FOUND' });
  await assert.rejects(setMetric(home, '1', 'risk.phuc', 'Huge'), { code: 'BAD_VALUE' });
  await assert.rejects(setMetric(home, '1', 'greptile', '1/5'), { code: 'BAD_VALUE' });
  await assert.rejects(setMetric(home, '1', '__proto__', null), { code: 'BAD_VALUE' });
  await assert.rejects(setMetric(home, '1', 'reverted', {}), { code: 'BAD_VALUE' });
  assert.equal(readFileSync(join(home, 'metrics.jsonl'), 'utf8').trim().split('\n').length, 2);
  assert.equal(checkMetricValue('reverted', { evil: 1 }), false);
  assert.equal(checkMetricValue('tokens', 1.5), false);
});

test('failuresOf: risk disagreement, revert, validate wrong, 2 fix rounds, low Greptile', () => {
  assert.deepEqual(failuresOf(line('1')), []);
  const all = failuresOf(line('2', { risk: { agent: 'Low', phuc: 'Medium' }, reverted: { at: 'x' }, validate: { result: 'paused', phuc_verdict: 'wrong' },
    review_fix_rounds: 2, greptile: '3/5' }));
  assert.deepEqual(all.map((f) => f.station + ': ' + f.cause), [
    'risk gate: agent level lower than Phuc', 'merge: reverted after merge', 'validate: paused a clear ticket',
    'review: 2 or more fix rounds', 'greptile: score below 4/5',
  ]);
  assert.equal(failuresOf(line('3', { validate: { result: 'clear', phuc_verdict: 'wrong' } }))[0].cause, 'missed an unclear ticket');
  assert.equal(failuresOf(line('4', { validate: { result: null, phuc_verdict: 'wrong' } }))[0].cause, 'verdict wrong, no result recorded');
  assert.equal(failuresOf(line('5', { risk: { agent: 'High', phuc: 'Low' } }))[0].cause, 'agent level higher than Phuc');
  assert.equal(failuresOf(line('6', { greptile: '3' }))[0].cause, 'score below 4/5');
  assert.deepEqual(failuresOf(line('7', { greptile: '4' })), []);
  assert.deepEqual(failuresOf(line('8', { precheck_gate: 'RED' })).map((f) => f.station + ': ' + f.cause), ['precheck: gate RED']);
  assert.deepEqual(failuresOf(line('9', { precheck_gate: 'GREEN' })), []);
  assert.deepEqual(failuresOf(line('10', { precheck_gate: 'skipped' })), []);
});

test('summarize: 30-day window, medians, agreement, groups sorted by count', () => {
  const lines = [
    line('old', { at: '2026-10-01T10:00:00+07:00', reverted: { at: 'x' } }),
    line('a', { pr_open_to_merge_min: 60, risk: { agent: 'Low', phuc: 'Medium' }, at: '2026-12-01T10:00:00+07:00' }),
    line('b', { pr_open_to_merge_min: 180, risk: { agent: 'Medium', phuc: 'High' }, at: '2026-12-02T10:00:00+07:00' }),
    line('c', { pr_open_to_merge_min: 600, risk: { agent: 'High', phuc: 'High' }, reverted: { at: 'y' }, agent_minutes: 0, at: '2026-12-03T10:00:00+07:00' }),
    line('d', { pr_open_to_merge_min: null, at: 'not a date' }),
  ];
  const s = summarize(lines, NOW);
  assert.equal(s.n, 3);
  assert.equal(s.total, 5);
  assert.equal(s.enough, false);
  const by = Object.fromEntries(s.strip.map((x) => [x.key, x]));
  assert.equal(by.open_to_merge.value, 3);
  assert.deepEqual(by.open_to_merge.series, [1, 3, 10]);
  assert.equal(by.risk_agreement.value, 33);
  assert.equal(by.revert_rate.value, 33);
  assert.equal(by.agent_minutes.value, 30);
  assert.equal(by.validate_pauses.value, null);
  assert.deepEqual(s.failures.map((f) => [f.station, f.cause, f.count, f.last.ticket, f.last.detail]), [
    ['risk gate', 'agent level lower than Phuc', 2, 'WBS-b', 'agent Medium, Phuc High'], ['merge', 'reverted after merge', 1, 'WBS-c', null]]);
});

test('summarize: tokens replace agent minutes once a line has tokens; 20 lines is enough', () => {
  const lines = Array.from({ length: 20 }, (_, i) => line(String(i), { tokens: i === 0 ? 1000 : null }));
  const s = summarize(lines, NOW);
  assert.equal(s.enough, true);
  assert.equal(s.strip.find((x) => x.key === 'tokens').value, 1000);
});

test('readEvals takes the last "X/Y = N%" of each run file', async () => {
  const d = join(home, 'evals');
  mkdirSync(join(d, 'handoff', 'results', '2026-12-09'), { recursive: true });
  writeFileSync(join(d, 'handoff', 'results', '2026-12-09.md'), '**Pass rate: 76/120 = 63%**\n...\n104/120 = 87% (script)');
  writeFileSync(join(d, 'handoff', 'results', '2026-12-09-r2.md'), '75/120 = 63%\n106/120 = 88%');
  writeFileSync(join(d, 'handoff', 'results', 'notes.md'), 'no score here');
  writeFileSync(join(d, 'handoff', 'results', '2026-12-16.md'), '110/120 = 92%');
  mkdirSync(join(d, 'empty'));
  assert.deepEqual(await readEvals(d), [{ name: 'handoff', runs: [
    { run: '2026-12-16', passed: 110, total: 120, pct: 92 }, { run: '2026-12-09-r2', passed: 106, total: 120, pct: 88 },
    { run: '2026-12-09', passed: 104, total: 120, pct: 87 },
  ] }]);
  assert.deepEqual(await readEvals(join(home, 'nope')), []);
});

test('proposals: list newest first, decide once, bad ids', async () => {
  mkdirSync(join(home, 'proposals'));
  const p = (id) => ({ id, created: 'x', updated: 'x', title: 'T' + id, why: 'w', evidence: [], target: null, diff_path: null, status: 'needs_review', decision: null });
  writeFileSync(join(home, 'proposals', '20261201T000000-aaaa.json'), JSON.stringify(p('20261201T000000-aaaa')));
  writeFileSync(join(home, 'proposals', '20261202T000000-bbbb.json'), JSON.stringify(p('20261202T000000-bbbb')));
  writeFileSync(join(home, 'proposals', 'bad.json'), '{');
  assert.deepEqual((await listProposals(home)).map((x) => x.id), ['20261202T000000-bbbb', '20261201T000000-aaaa']);
  const d = await decideProposal(home, '20261202T000000-bbbb', 'approved', ' ok ');
  assert.equal(d.status, 'approved');
  assert.equal(d.decision.note, 'ok');
  await assert.rejects(decideProposal(home, '20261202T000000-bbbb', 'rejected'), { code: 'NOT_DECIDABLE' });
  await assert.rejects(decideProposal(home, '../x', 'rejected'), { code: 'NOT_FOUND' });
  await assert.rejects(decideProposal(home, 'nope', 'rejected'), { code: 'NOT_FOUND' });
  await assert.rejects(decideProposal(home, '20261201T000000-aaaa', 'maybe'), { code: 'BAD_VALUE' });
  writeFileSync(join(home, 'proposals', 'nul.json'), 'null');
  await assert.rejects(decideProposal(home, 'nul', 'approved'), { code: 'NOT_FOUND' });
  writeFileSync(join(home, 'proposals', '20261201T000000-aaaa.lock'), '');
  await assert.rejects(decideProposal(home, '20261201T000000-aaaa', 'approved'), { code: 'LOCKED' });
});

test('health returns lines newest first, summary and evals', async () => {
  putLog([line('1', { at: '2026-12-08T10:00:00+07:00' }), line('2', { at: '2026-12-08T11:00:00+07:00' })]);
  const h = await health({ home, evals: join(home, 'none'), now: () => NOW });
  assert.deepEqual(h.lines.map((l) => l.id), ['2', '1']);
  assert.equal(h.summary.n, 2);
  assert.deepEqual(h.evals, []);
});
