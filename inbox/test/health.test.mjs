import { test, beforeEach } from 'node:test';
import assert from 'node:assert/strict';
import { mkdtempSync, mkdirSync, writeFileSync, readFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { readMetrics, setMetric, summarize, failuresOf, readEvals, listProposals, decideProposal, checkMetricValue, health, precheckAbSummary, METRIC_FIELDS, buildProposalMissionPrompt, recordProposalDispatch, defaultSelfRepo, readLaterFixes, laterFixesSummary } from '../lib/health.mjs';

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

test('health counts review rounds of older lines from gate-blocks.jsonl', async () => {
  const at = '2026-12-08T10:00:00+0700';
  putLog([line('a'), line('b'), line('c', { gate_blocks: { review: 1 }, review_fix_rounds: 1 })]);
  writeFileSync(join(home, 'gate-blocks.jsonl'), [
    { at, slug: 'APP', id: 'm-a', gate: 'review' }, { at, slug: 'APP', id: 'm-a', gate: 'review' }, { at, slug: 'APP', id: 'm-a', gate: 'ui_review' },
    { at, slug: 'WEB', id: 'm-b', gate: 'review' }, { at, slug: 'APP', id: 'm-c', gate: 'review' }, { at, slug: 'APP', id: 'm-c', gate: 'review' },
  ].map((r) => JSON.stringify(r)).join('\n') + '\nbroken\n');
  const h = await health({ home, evals: join(home, 'none'), now: () => NOW });
  const by = Object.fromEntries(h.lines.map((l) => [l.id, l]));
  assert.deepEqual([by.a.review_fix_rounds, by.b.review_fix_rounds, by.c.review_fix_rounds], [2, 0, 1]);
  assert.deepEqual(by.a.gate_blocks, { review: 2, ui_review: 1 });
  assert.equal(h.summary.strip.find((s) => s.key === 'first_pass').value, 33);
  assert.equal(h.gate_blocks.total, 6);
});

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

test('proposals: buildProposalMissionPrompt and recordProposalDispatch', async () => {
  mkdirSync(join(home, 'proposals'));
  const prop = {
    id: '20261215T000000-cc01',
    created: '2026-12-15T00:00:00Z',
    updated: '2026-12-15T00:00:00Z',
    title: 'Tighten reviewer prompt',
    why: '2 review fix rounds on missing null checks',
    evidence: ['L1', 'L2'],
    target: '/repo/skills/pipeline/references/roles.md',
    diff_path: '/tmp/proposal-1.diff',
    draft_eval_path: '/tmp/drafts/eval-L1.md',
    status: 'approved',
    decision: { at: '2026-12-15T00:01:00Z', note: 'ship it' },
    dispatch: null,
  };
  writeFileSync(join(home, 'proposals', prop.id + '.json'), JSON.stringify(prop));
  const prompt = buildProposalMissionPrompt(prop);
  assert.match(prompt, /Tighten reviewer prompt/);
  assert.match(prompt, /2 review fix rounds/);
  assert.match(prompt, /Target file: \/repo\/skills\/pipeline\/references\/roles\.md/);
  assert.match(prompt, /Proposed diff: \/tmp\/proposal-1\.diff/);
  assert.match(prompt, /Draft eval fixture: \/tmp\/drafts\/eval-L1\.md/);
  assert.match(prompt, /Evidence metric lines: L1, L2/);
  assert.match(prompt, /Reviewer note: ship it/);

  const updated = await recordProposalDispatch(home, prop.id, {
    ok: true,
    repo: defaultSelfRepo(),
    mode: 'now',
    message_id: 'msg_99',
    error: null,
  });
  assert.equal(updated.dispatch.ok, true);
  assert.equal(updated.dispatch.message_id, 'msg_99');
  assert.equal(updated.dispatch.mode, 'now');
  assert.ok(updated.dispatch.at);
});

test('health returns lines newest first, summary and evals', async () => {
  putLog([line('1', { at: '2026-12-08T10:00:00+07:00' }), line('2', { at: '2026-12-08T11:00:00+07:00' })]);
  const h = await health({ home, evals: join(home, 'none'), now: () => NOW });
  assert.deepEqual(h.lines.map((l) => l.id), ['2', '1']);
  assert.equal(h.summary.n, 2);
  assert.deepEqual(h.evals, []);
});


test('precheck.qa_escapes: a set row folds into the precheck object; integer >= 0 or null only', async () => {
  assert.equal(METRIC_FIELDS['precheck.qa_escapes'], 'int');
  putLog([line('1', { precheck_method: 'autogate', precheck: { bugs_found: 1, qa_escapes: null } }), line('2')]);
  const l = await setMetric(home, '1', 'precheck.qa_escapes', 2);
  assert.deepEqual(l.precheck, { bugs_found: 1, qa_escapes: 2 });
  const l2 = await setMetric(home, '2', 'precheck.qa_escapes', 0); // an older line with no precheck object
  assert.deepEqual(l2.precheck, { qa_escapes: 0 });
  await assert.rejects(setMetric(home, '1', 'precheck.qa_escapes', -1), { code: 'BAD_VALUE' });
  await assert.rejects(setMetric(home, '1', 'precheck.qa_escapes', '2'), { code: 'BAD_VALUE' });
  await assert.rejects(setMetric(home, '1', 'precheck.bugs_found', 2), { code: 'BAD_VALUE' });
  assert.equal((await setMetric(home, '1', 'precheck.qa_escapes', null)).precheck.qa_escapes, null);
});

test('precheckAbSummary: per method, filters, rates and bugs per hour (same numbers as state.py precheck-compare)', () => {
  const lines = [
    line('1', { precheck_method: 'autogate', precheck_gate: 'GREEN', precheck: { surface: 'field', kind: 'bug', duration_sec: 1800, bugs_found: 1,
      false_positives: 1, expecteds_covered_pct: 50, qa_escapes: 1, phase_sec: { setup_build: 600, unit_tdd: 300, e2e_walk: 800, report: 100 } } }),
    line('2', { precheck_method: 'autogate', precheck_gate: 'RED', precheck: { surface: 'web', kind: 'feature', duration_sec: 1800, bugs_found: 2, expecteds_covered_pct: 100 } }),
    line('3', { precheck_method: 'wb-ai-check', precheck_gate: 'BLOCKED', precheck: { surface: 'field', kind: 'bug', duration_sec: 3600, bugs_found: 3, ui_defects_found: 2 } }),
    line('4', { precheck_method: null, precheck_gate: 'GREEN' }),
    line('5'),
  ];
  const ab = precheckAbSummary(lines);
  const a = ab.methods.autogate, b = ab.methods['wb-ai-check'];
  assert.deepEqual([a.runs, a.median_duration_sec, a.bugs_found, a.avg_bugs_per_run, a.bugs_per_hour], [2, 1800, 3, 1.5, 3]);
  assert.deepEqual([a.green_rate, a.red_rate, a.blocked_rate, a.human_interrupt_rate], [50, 50, 0, 50]);
  assert.deepEqual([a.median_coverage_pct, a.qa_escapes, a.false_positives, a.ui_defects_found], [75, 1, 1, 0]);
  assert.deepEqual(a.median_phase_sec, { setup_build: 600, unit_tdd: 300, e2e_walk: 800, report: 100 });
  assert.deepEqual([b.runs, b.bugs_per_hour, b.ui_defects_found, b.blocked_rate, b.qa_escapes, b.median_coverage_pct], [1, 3, 2, 100, null, null]);
  assert.equal(ab.by_surface.web.autogate.runs, 1);
  assert.equal(ab.by_surface.web['wb-ai-check'].runs, 0);
  assert.equal(ab.by_kind.bug['wb-ai-check'].runs, 1);
  assert.equal(ab.by_filter['field|bug'].autogate.runs, 1);
  assert.equal(ab.by_filter['web|bug'].autogate.runs, 0);
  assert.equal(ab.by_filter['web|bug'].autogate.green_rate, null);
  assert.deepEqual(ab.rows.map((r) => [r.id, r.method, r.gate, r.bugs_found]), [['1', 'autogate', 'GREEN', 1], ['2', 'autogate', 'RED', 2], ['3', 'wb-ai-check', 'BLOCKED', 3]]);
  assert.equal(Object.keys(ab.by_filter).length, 12);
});

test('health adds precheck_ab and keeps the older fields', async () => {
  putLog([line('1', { precheck_method: 'wb-ai-check', precheck_gate: 'GREEN', precheck: { duration_sec: 600, bugs_found: 0 } })]);
  const h = await health({ home, evals: join(home, 'none'), now: () => NOW });
  assert.deepEqual(Object.keys(h).sort(), ['evals', 'gate_blocks', 'later_fixes', 'lines', 'precheck_ab', 'summary']);
  assert.equal(h.precheck_ab.methods['wb-ai-check'].runs, 1);
  assert.equal(h.precheck_ab.methods['wb-ai-check'].bugs_per_hour, 0);
  assert.equal(h.precheck_ab.methods.autogate.runs, 0);
});

const fix = (sha, over = {}) => ({ sha, title: 'fix: ' + sha, at: '2026-12-10T00:00:00+00:00', lines: 2, mission: null, ...over });
const entry = (complete, fixes = [], over = {}) => ({ days: 14, merged_at: '2026-12-08T14:00:00+07:00', complete, error: null, fixes, ...over });

test('laterFixesSummary: share of the complete missions, open windows and unreadable ones apart', () => {
  const lines = [line('a', { pr: { number: 1, url: 'https://github.com/o/r/pull/1' }, merged_at: '2026-12-01T00:00:00Z' }), line('b', { merged_at: '2026-12-02T00:00:00Z' }),
    line('c', { merged_at: '2026-12-03T00:00:00Z' })];
  const s = laterFixesSummary(lines, { updated: 'u', not_a_defect: ['s2'], lines: {
    a: entry(true, [fix('s1', { mission: 'm-b' }), fix('s2')]), b: entry(true, [fix('s2')]), c: entry(false, [fix('s3')]),
    d: entry(false, [], { error: 'the repo folder is gone' }), gone: entry(true, [fix('s4')], { merged_at: '2026-11-30T00:00:00Z' }) } });
  assert.deepEqual([s.complete, s.with_fix, s.open, s.unreadable, s.days, s.updated], [3, 2, 1, 1, 14, 'u']);
  assert.deepEqual(s.rows.map((r) => [r.line_id, r.complete, r.fixes.map((f) => f.sha)]), [['c', false, ['s3']], ['a', true, ['s1']], ['gone', true, ['s4']]]);
  assert.equal(s.rows[1].mission.id, 'm-a');
  assert.equal(s.rows[1].fixes[0].url, 'https://github.com/o/r/commit/s1');
  assert.equal(s.rows[0].fixes[0].url, null); // no GitHub PR link on the line
  assert.equal(s.rows[2].mission, null); // the line is not in the log any more
});

test('laterFixesSummary: no share below 10 complete missions', () => {
  const at = (n) => {
    const lines = { o1: entry(false, [fix('s1')]), o2: entry(false) };
    for (let i = 0; i < n; i++) lines['c' + i] = entry(true, i === 0 ? [fix('s2')] : []);
    const s = laterFixesSummary([], { updated: 'u', lines });
    return [s.pct, s.detail];
  };
  assert.deepEqual(at(0), [null, 'too few closed windows (0 of 10) · 2 windows open']);
  assert.deepEqual(at(1), [null, 'too few closed windows (1 of 10) · 2 windows open']);
  assert.deepEqual(at(9), [null, 'too few closed windows (9 of 10) · 2 windows open']);
  assert.deepEqual(at(10), [10, '1 of 10 · 2 windows open']);
});

test('laterFixesSummary: the text names one open window, unreadable missions and a count that did not run', () => {
  const s = laterFixesSummary([], { updated: 'u', lines: { a: entry(false), b: entry(false, [], { error: 'x' }) } });
  assert.equal(s.detail, 'too few closed windows (0 of 10) · 1 window open · 1 not readable');
  assert.equal(laterFixesSummary([], null).detail, 'not counted yet');
});

test('readLaterFixes: no file, a broken file and bad entries do not break the page', async () => {
  const empty = laterFixesSummary([], null);
  assert.deepEqual([empty.pct, empty.updated, empty.rows], [null, null, []]);
  assert.equal(await readLaterFixes(home), null);
  for (const text of ['{no', '[]', 'null', '{"lines": []}']) {
    writeFileSync(join(home, 'later-fixes.json'), text);
    assert.equal((await health({ home, evals: join(home, 'none'), now: () => NOW })).later_fixes.complete, 0, text);
  }
  writeFileSync(join(home, 'later-fixes.json'), JSON.stringify({ lines: { a: null, b: { complete: true }, c: entry(true, [null, fix('s1')]) }, not_a_defect: 'x' }));
  const s = (await health({ home, evals: join(home, 'none'), now: () => NOW })).later_fixes;
  assert.deepEqual([s.complete, s.with_fix, s.pct], [1, 1, null]); // an entry with no list of fixes is not "no fix"
});
