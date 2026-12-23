import { test, beforeEach } from 'node:test';
import assert from 'node:assert/strict';
import { mkdtempSync, mkdirSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { lanesFrom, waitsFrom, layoutTimeline, missionDetail, fmtDuration } from '../lib/mission.mjs';

const T = (hm) => '2026-12-08T' + hm + ':00+07:00';
const ev = (hm, phase, role, name, dispatch = null, outcome = null) =>
  ({ at: T(hm), text: 'lane ' + phase + ' ' + role + ' ' + name, lane: { phase, role, name, dispatch, outcome } });

let home;
beforeEach(() => {
  home = mkdtempSync(join(tmpdir(), 'inbox-mission-'));
  process.env.PIPELINE_HOME = home;
});

test('fmtDuration', () => {
  assert.equal(fmtDuration(45 * 60000), '45 m');
  assert.equal(fmtDuration(96 * 60000), '1 h 36 m');
  assert.equal(fmtDuration(120 * 60000), '2 h');
  assert.equal(fmtDuration((49 * 60) * 60000), '2 d 1 h');
});

test('lanesFrom pairs by dispatch, else role+name; an end with no start is ignored', () => {
  const lanes = lanesFrom([
    { at: T('11:00'), text: 'mission created' },
    ev('11:01', 'start', 'reader', 'a', 'ctx_1'),
    ev('11:01', 'start', 'reader', 'b', 'ctx_2'),
    ev('11:02', 'end', 'reader', 'x', 'ctx_9', 'succeeded'),
    ev('11:03', 'end', 'reader', 'b', 'ctx_2', 'succeeded'),
    ev('11:04', 'start', 'review', 'r1'),
    ev('11:05', 'end', 'review', 'r1', null, 'failed'),
    'not an object',
  ]);
  assert.deepEqual(lanes.map((l) => [l.role, l.name, l.end ? l.end.slice(11, 16) : null, l.outcome]), [
    ['reader', 'a', null, null], ['reader', 'b', '11:03', 'succeeded'], ['review', 'r1', '11:05', 'failed'],
  ]);
});

test('waitsFrom: only this mission; answer time, closed time, or open', () => {
  const items = [
    { id: 'i1', station: 'review', mission: { repo_slug: 'APP', id: 'm1' }, created: T('12:00'), status: 'answered', answer: { at: T('12:30') } },
    { id: 'i2', station: 'question', mission: { repo_slug: 'APP', id: 'm1' }, created: T('11:00'), status: 'closed', updated: T('11:10'), answer: null },
    { id: 'i3', station: 'greptile', mission: { repo_slug: 'APP', id: 'm1' }, created: T('13:00'), status: 'open', answer: null },
    { id: 'i5', station: 'review', mission: { repo_slug: 'APP', id: 'm1' }, created: T('13:30'), status: 'delivery_failed', answer: { at: T('13:40') } },
    { id: 'i4', station: 'review', mission: { repo_slug: 'APP', id: 'other' }, created: T('10:00'), status: 'open' },
  ];
  assert.deepEqual(waitsFrom(items, 'APP', 'm1').map((w) => [w.item_id, w.end && w.end.slice(11, 16)]), [
    ['i2', '11:10'], ['i1', '12:30'], ['i3', null], ['i5', null],
  ]);
});

test('layout: a 96-minute wait and a 94-minute idle become fixed bands; bars keep 6 px', () => {
  const lanes = lanesFrom([
    ev('11:12', 'start', 'reader', 'a', 'c1'), ev('11:14', 'end', 'reader', 'a', 'c1', 'succeeded'),
    ev('11:12', 'start', 'reader', 'b', 'c2'), ev('11:14', 'end', 'reader', 'b', 'c2', 'succeeded'),
    ev('11:14', 'start', 'senior', 'spec', 'c3'), ev('11:19', 'end', 'senior', 'spec', 'c3', 'succeeded'),
    ev('12:55', 'start', 'planner', 'plan', 'c4'), ev('12:57', 'end', 'planner', 'plan', 'c4', 'succeeded'),
    ev('12:57', 'start', 'build', 'task 1', 'c5'), ev('13:08', 'end', 'build', 'task 1', 'c5', 'succeeded'),
    ev('13:09', 'start', 'review', 'r1', 'c6'), ev('13:12', 'end', 'review', 'r1', 'c6', 'succeeded'),
    ev('14:46', 'start', 'greptile', 'PR 1', 'c7'),
  ]);
  const waits = [{ start: T('11:19'), end: T('12:55') }];
  const t = layoutTimeline({ lanes, waits, to: Date.parse(T('15:00')) });
  assert.deepEqual(t.columns, [
    { role: 'reader', slots: 2 }, { role: 'senior', slots: 1 }, { role: 'planner', slots: 1 },
    { role: 'build', slots: 1 }, { role: 'review', slots: 1 }, { role: 'greptile', slots: 1 },
  ]);
  assert.deepEqual(t.bands.map((b) => [b.kind, b.label, b.y2 - b.y1]), [
    ['wait', 'waiting for you · 1 h 36 m', 36], ['idle', 'idle · 1 h 34 m', 36],
  ]);
  const readers = t.bars.filter((b) => b.role === 'reader');
  assert.deepEqual(readers.map((b) => b.slot), [0, 1]);
  for (const b of t.bars) assert.ok(b.y2 - b.y1 >= 6, b.name);
  const g = t.bars.find((b) => b.role === 'greptile');
  assert.equal(g.open, true);
  assert.equal(g.end, null);
  assert.ok(t.height < 900);
  assert.equal(t.ticks[0].label, new Date(Date.parse(T('11:12'))).getHours().toString().padStart(2, '0') + ':12');
  for (let i = 1; i < t.ticks.length; i++) assert.ok(t.ticks[i].y - t.ticks[i - 1].y >= 24);
  const plan = t.bars.find((b) => b.role === 'planner');
  const senior = t.bars.find((b) => b.role === 'senior');
  assert.ok(plan.y1 >= senior.y2 + 36, 'the wait band sits between senior and planner');
});

test('layout: no lanes gives an empty timeline; a lane with a bad time is dropped', () => {
  assert.deepEqual(layoutTimeline({ lanes: [], waits: [], to: 0 }), { height: 0, columns: [], bars: [], bands: [], ticks: [] });
  const t = layoutTimeline({ lanes: [{ role: 'build', name: 'x', start: 'bad', end: null }], waits: [], to: 0 });
  assert.equal(t.columns.length, 0);
});

test('layout: an end before its start is clamped to a 6 px bar', () => {
  const t = layoutTimeline({ lanes: [{ role: 'build', name: 'x', start: T('10:00'), end: T('09:00') }], waits: [], to: 0 });
  assert.equal(t.bars[0].y2 - t.bars[0].y1, 6);
});

function putMission(slug, m) {
  mkdirSync(join(home, slug), { recursive: true });
  writeFileSync(join(home, slug, m.id + '.json'), JSON.stringify(m));
}

test('missionDetail: bad names and missing files give null', async () => {
  const li = async () => [];
  assert.equal(await missionDetail('../x', 'm1', { home, listItems: li }), null);
  assert.equal(await missionDetail('APP', '..', { home, listItems: li }), null);
  assert.equal(await missionDetail('files', 'm1', { home, listItems: li }), null);
  assert.equal(await missionDetail('APP', 'nope', { home, listItems: li }), null);
  mkdirSync(join(home, 'APP'), { recursive: true });
  writeFileSync(join(home, 'APP', 'bad.json'), '{not json');
  assert.equal(await missionDetail('APP', 'bad', { home, listItems: li }), null);
});

test('missionDetail: events, lanes, items, artifacts and timeline of one mission', async () => {
  putMission('APP', {
    id: 'm1', ticket: 'WBS-1', title: 't', repo_slug: 'APP', run_id: 'run_a', stage: 'done', updated: T('14:00'),
    stages: {
      read: { status: 'done', readings: { stopjob: '/r/stopjob.md', empty: '' } },
      spec: { status: 'done', path: '/s/spec.md' }, plan: { status: 'done', path: '' },
      pr: { status: 'done', number: 7, url: 'https://github.com/o/r/pull/7', greptile: '5/5' },
    },
    events: [{ at: T('11:00'), text: 'mission created' }, ev('11:01', 'start', 'build', 'task 1', 'c1'),
      ev('11:30', 'end', 'build', 'task 1', 'c1', 'succeeded'), { at: T('14:00'), text: 'DONE' }],
  });
  mkdirSync(join(home, 'files', 'APP', 'm1'), { recursive: true });
  const items = [{ id: 'i1', station: 'review', mission: { repo_slug: 'APP', id: 'm1' }, created: T('11:30'), status: 'open' },
    { id: 'i2', station: 'review', mission: { repo_slug: 'APP', id: 'm2' }, created: T('11:30'), status: 'open' }];
  const d = await missionDetail('APP', 'm1', { home, listItems: async () => items });
  assert.equal(d.mission.terminal, true);
  assert.equal(d.mission.greptile, '5/5');
  assert.equal(d.events.length, 4);
  assert.equal(d.events[1].lane, true);
  assert.equal(d.lanes.length, 1);
  assert.deepEqual(d.items.map((i) => i.id), ['i1']);
  assert.deepEqual(d.waits.map((w) => w.item_id), ['i1']);
  assert.deepEqual(d.artifacts.map((a) => [a.label, a.kind]), [
    ['PR #7', 'url'], ['reading stopjob', 'path'], ['spec', 'path'], ['mission files', 'path'],
  ]);
  assert.equal(d.timeline.columns[0].role, 'build');
  assert.equal(d.timeline.bands.at(-1).kind, 'wait', 'the open item waits until the last event of a done mission');
});

test('layout: an agent that runs 9 hours is drawn shortened, not 1000 px tall', () => {
  const lanes = [{ role: 'greptile', name: 'PR 1', start: T('14:00'), end: '2026-12-08T23:00:00+07:00' },
    { role: 'build', name: 'task 1', start: T('14:00'), end: T('14:10') }];
  const t = layoutTimeline({ lanes, waits: [], to: 0 });
  assert.deepEqual(t.bands.map((b) => [b.kind, b.label]), [['skip', 'shortened · 8 h 50 m']]);
  assert.ok(t.height < 200, String(t.height));
});

test('layout: a long busy mission (30 overlapping lanes) stays under 900 px; long stretches get inner ticks and an end tick', () => {
  const base = Date.parse(T('08:00'));
  const iso = (m) => new Date(base + m * 60000).toISOString();
  const lanes = Array.from({ length: 30 }, (_, i) => ({ role: 'build', name: 'task ' + i, start: iso(i * 35), end: iso(i * 35 + 40) }));
  const t = layoutTimeline({ lanes, waits: [], to: 0 });
  assert.ok(t.height < 900, String(t.height));
  const one = layoutTimeline({ lanes: [{ role: 'build', name: 'x', start: T('08:00'), end: T('08:50') }], waits: [], to: 0 });
  assert.ok(one.ticks.length >= 4, JSON.stringify(one.ticks));
  assert.equal(one.ticks.at(-1).label.slice(3), '50');
});

test('missionDetail: includes git branch, base_branch, worktree_path, and repo', async () => {
  putMission('APP', {
    id: 'm2', ticket: 'WBS-2', title: 'branch test', repo: '/repos/APP', repo_slug: 'APP',
    base_branch: 'VNEXT_DEV', stage: 'build', updated: T('14:00'),
    stages: {
      worktree: { status: 'done', path: '/ws/APP/m2', branch: 'feature/wbs-2' },
    },
    events: [],
  });
  const d = await missionDetail('APP', 'm2', { home, listItems: async () => [] });
  assert.deepEqual(d.git, {
    branch: 'feature/wbs-2',
    base_branch: 'VNEXT_DEV',
    worktree_path: '/ws/APP/m2',
    repo: '/repos/APP',
  });
});

test('missionDetail: surfaces multi-ticket bundle fields and per-ticket QA/precheck artifacts', async () => {
  const fdir = join(home, 'files', 'APP', 'bundle-1');
  mkdirSync(fdir, { recursive: true });
  writeFileSync(join(fdir, 'qa-handoff-WBS-101.html'), '<h1>WBS-101</h1>');
  writeFileSync(join(fdir, 'qa-handoff-WBS-102.html'), '<h1>WBS-102</h1>');
  writeFileSync(join(fdir, 'ticket-comment-WBS-101.md'), '## Dev check results');
  putMission('APP', {
    id: 'bundle-1',
    ticket: 'WBS-101',
    tickets: ['WBS-101', 'WBS-102'],
    dropped_tickets: [{ ticket: 'WBS-103', at: T('13:00'), reason: 'unclear at validate' }],
    title: 'Job detail fixes',
    repo: '/repos/APP',
    repo_slug: 'APP',
    stage: 'merged',
    updated: T('14:30'),
    stages: {
      precheck: { status: 'done', gate: 'GREEN', posts: { 'WBS-101': 'https://linear.app/comment/1' } },
      qa: { status: 'done', pages: {} },
    },
    events: [],
  });
  const d = await missionDetail('APP', 'bundle-1', { home, listItems: async () => [] });
  assert.deepEqual(d.mission.tickets, ['WBS-101', 'WBS-102']);
  assert.equal(d.mission.dropped_tickets.length, 1);
  assert.equal(d.mission.dropped_tickets[0].ticket, 'WBS-103');
  const labels = d.artifacts.map((a) => a.label);
  assert.ok(labels.includes('QA handoff (WBS-101)'), labels.join(', '));
  assert.ok(labels.includes('QA handoff (WBS-102)'), labels.join(', '));
  assert.ok(labels.includes('Precheck comment (WBS-101)'), labels.join(', '));
});

test('missionDetail: lists the suggested fixes of each precheck worker', async () => {
  const fdir = join(home, 'files', 'APP', 'parts-1');
  mkdirSync(fdir, { recursive: true });
  for (const n of ['precheck-fixes-1.diff', 'precheck-fixes-2.diff']) writeFileSync(join(fdir, n), 'diff');
  putMission('APP', { id: 'parts-1', title: 'x', repo: '/repos/APP', repo_slug: 'APP', stage: 'pr', updated: T('14:30'), stages: {}, events: [] });
  const d = await missionDetail('APP', 'parts-1', { home, listItems: async () => [] });
  assert.deepEqual(d.artifacts.map((a) => a.label), ['precheck fixes 1', 'precheck fixes 2', 'mission files']);
});
