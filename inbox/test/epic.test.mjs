import { test, beforeEach } from 'node:test';
import assert from 'node:assert/strict';
import { mkdtempSync, mkdirSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { wavesOf, epicDetail, readEpics } from '../lib/epic.mjs';
import { overview, resetWorkerCache } from '../lib/overview.mjs';

let home;
beforeEach(() => {
  home = mkdtempSync(join(tmpdir(), 'inbox-epic-'));
  process.env.PIPELINE_HOME = home;
  resetWorkerCache();
});

// Shapes copied from scripts/state.py epic new and new --epic.
function epic(over = {}) {
  return { id: 'wbs-1', ticket: 'WBS-1', title: 'Epic', repo: '/r', repo_slug: 'APP', base_branch: 'main', run_id: 'run_a',
    children: ['a', 'b', 'c'], status: 'building', order: { path: '', json_path: '', dispatch: '', applied_at: '' },
    created: '2026-12-10T09:00:00+07:00', updated: '2026-12-10T10:00:00+07:00', events: [{ at: '2026-12-10T09:00:00+07:00', text: 'epic created' }], ...over };
}
function kid(id, over = {}) {
  return { id, ticket: id.toUpperCase(), title: 't ' + id, repo_slug: 'APP', run_id: 'run_a', stage: 'queue', note: '', attention: null,
    updated: '2026-12-10T10:00:00+07:00', epic: 'wbs-1', waits_for: [], merged: false, dispatches: [], settled: [],
    stages: { queue: { status: 'active' } }, events: [], ...over };
}
function put(rel, obj) {
  const p = join(home, ...rel.split('/'));
  mkdirSync(join(p, '..'), { recursive: true });
  writeFileSync(p, typeof obj === 'string' ? obj : JSON.stringify(obj));
}
const at = (iso) => () => Date.parse(iso);

test('wavesOf: none, chain, fork, unknown id, loop', () => {
  const c = (id, w = []) => ({ id, waits_for: w });
  assert.deepEqual(wavesOf([c('a'), c('b')]), { a: 1, b: 1 });
  assert.deepEqual(wavesOf([c('a'), c('b', ['a']), c('c', ['b'])]), { a: 1, b: 2, c: 3 });
  assert.deepEqual(wavesOf([c('a'), c('b', ['a']), c('c', ['a']), c('d', ['b', 'c'])]), { a: 1, b: 2, c: 2, d: 3 });
  assert.deepEqual(wavesOf([c('a', ['zz'])]), { a: 1 });
  const loop = wavesOf([c('a', ['b']), c('b', ['a'])]);
  assert.ok(loop.a <= 2 && loop.b <= 2);
  assert.deepEqual(wavesOf([]), {});
});

test('epicDetail: children, waits with why from order.json, waves, artifacts', async () => {
  put('epics/APP/wbs-1.json', epic());
  put('APP/a.json', kid('a', { stage: 'merged', merged: true }));
  put('APP/b.json', kid('b', { waits_for: ['a'] }));
  put('APP/c.json', kid('c', { stage: 'build' }));
  put('files/APP/wbs-1/order.json', { a: { waits_for: [], why: 'first' }, b: { waits_for: ['a'], why: 'shares x.dart' }, c: { waits_for: [], why: 'no shared files' } });
  put('files/APP/wbs-1/order.html', '<p>x</p>');
  const d = await epicDetail('APP', 'wbs-1', { home });
  assert.equal(d.epic.merged, 1);
  assert.equal(d.epic.waits, 1);
  assert.deepEqual(d.epic.children.map((c) => [c.id, c.stage]), [['a', 'merged'], ['b', 'queue'], ['c', 'build']]);
  assert.deepEqual(d.order, { ready: true, waits: [{ from: 'b', to: 'a', why: 'shares x.dart' }] });
  assert.deepEqual(d.waves, { a: 1, b: 2, c: 1 });
  assert.deepEqual(d.artifacts.map((x) => x.label), ['order page', 'order data', 'epic files']);
  assert.equal(d.events[0].text, 'epic created');
});

test('epicDetail: no order.json yet, a missing child, bad names and bad files', async () => {
  put('epics/APP/wbs-1.json', epic({ status: 'planning' }));
  put('APP/a.json', kid('a', { stage: 'spec' }));
  const d = await epicDetail('APP', 'wbs-1', { home });
  assert.equal(d.order.ready, false);
  assert.deepEqual(d.order.waits, []);
  assert.deepEqual(d.epic.children.map((c) => c.stage), ['spec', null, null]);
  assert.deepEqual(d.artifacts, []);
  assert.equal(await epicDetail('APP', 'nope', { home }), null);
  assert.equal(await epicDetail('..', 'wbs-1', { home }), null);
  put('epics/APP/bad.json', '{not json');
  assert.equal(await epicDetail('APP', 'bad', { home }), null);
});

test('readEpics: open ones, closed ones for 14 days, bad files skipped', async () => {
  put('epics/APP/e1.json', epic({ id: 'e1' }));
  put('epics/APP/e2.json', epic({ id: 'e2', status: 'done', updated: '2026-11-01T10:00:00+07:00' }));
  put('epics/APP/e3.json', epic({ id: 'e3', status: 'done', updated: '2026-12-09T10:00:00+07:00' }));
  put('epics/APP/bad.json', '{not json');
  const got = await readEpics(home, Date.parse('2026-12-10T12:00:00+07:00'));
  assert.deepEqual(got.map((e) => e.id).sort(), ['e1', 'e3']);
});

test('overview: epics with their children; the epics folder is not a repo; missions carry epic fields', async () => {
  put('epics/APP/wbs-1.json', epic());
  put('APP/a.json', kid('a', { stage: 'merged', merged: true }));
  put('APP/b.json', kid('b', { waits_for: ['a'] }));
  const o = await overview({ workerList: async () => [], listItems: async () => [], home, now: at('2026-12-10T12:00:00+07:00') });
  assert.deepEqual(o.missions.map((m) => m.id).sort(), ['a', 'b']);
  const b = o.missions.find((m) => m.id === 'b');
  assert.deepEqual([b.epic, b.waits_for, b.merged], ['wbs-1', ['a'], false]);
  assert.equal(o.epics.length, 1);
  assert.deepEqual([o.epics[0].id, o.epics[0].merged, o.epics[0].waits], ['wbs-1', 1, 1]);
  assert.equal(o.epics[0].children[2].stage, null);
});

test('overview: an open epic counts a child merged more than 14 days ago', async () => {
  put('epics/APP/wbs-1.json', epic({ children: ['a', 'b'] }));
  put('APP/a.json', kid('a', { stage: 'done', merged: true, updated: '2026-11-01T10:00:00+07:00' }));
  put('APP/b.json', kid('b', { waits_for: ['a'] }));
  const o = await overview({ workerList: async () => [], listItems: async () => [], home, now: at('2026-12-10T12:00:00+07:00') });
  assert.deepEqual(o.missions.map((m) => m.id), ['b']);
  assert.equal(o.epics[0].merged, 1);
  assert.equal(o.epics[0].children[0].stage, 'done');
});

test('overview: a mission with no epic has epic null and empty waits', async () => {
  put('APP/m1.json', { id: 'm1', repo_slug: 'APP', stage: 'build', stages: {}, updated: '2026-12-10T10:00:00+07:00' });
  const o = await overview({ workerList: async () => [], listItems: async () => [], home, now: at('2026-12-10T12:00:00+07:00') });
  assert.deepEqual([o.missions[0].epic, o.missions[0].waits_for, o.missions[0].merged], [null, [], false]);
  assert.deepEqual(o.epics, []);
});
