import { test, beforeEach } from 'node:test';
import assert from 'node:assert/strict';
import { mkdtempSync, mkdirSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { overview, resetWorkerCache } from '../lib/overview.mjs';

// Mission shape copied from scripts/state.py cmd_new.
function mission(id, over = {}) {
  return {
    id, ticket: id.toUpperCase(), title: `title ${id}`, repo: '/r', repo_slug: 'APP', run_id: 'run_a',
    dispatches: [], settled: [], base_branch: 'main', created: '2026-12-09T10:00:00+07:00',
    updated: '2026-12-09T10:00:00+07:00', kind: 'feature', tier: 'none', cases_hash: '', counters: {},
    stage: 'build', note: 'n', attention: null,
    stages: {
      read: { status: 'done', workers: [], paths: [] },
      spec: { status: 'done', worker: '', path: '' },
      build: { status: 'active', workers: [], done: 0 },
      pr: { status: 'pending', number: 0, url: '', greptile: '', worker: '' },
    },
    events: [],
    ...over,
  };
}

let home;
function put(slug, m) {
  mkdirSync(join(home, slug), { recursive: true });
  writeFileSync(join(home, slug, `${m.id}.json`), JSON.stringify(m, null, 2));
}
const noItems = async () => [];
const noWorkers = async () => [];

beforeEach(() => {
  home = mkdtempSync(join(tmpdir(), 'inbox-overview-'));
  process.env.PIPELINE_HOME = home; // never the real ~/.claude/pipeline
  resetWorkerCache();
});

test('done and aborted missions older than 14 days are skipped; stray dirs and bad files too', async () => {
  put('APP', mission('m1'));
  put('APP', mission('m2', { stage: 'done', updated: '2026-11-20T10:00:00+07:00' }));
  put('APP', mission('m3', { stage: 'aborted', updated: 'not a date' }));
  put('APP', mission('m4', { stage: 'ready' }));
  writeFileSync(join(home, 'APP', 'bad.json'), '{not json');
  put('files', mission('f1'));
  put('escalations', mission('e1'));
  writeFileSync(join(home, 'coordinator.json'), JSON.stringify({ run_id: 'run_a' }));
  const o = await overview({ workerList: noWorkers, listItems: noItems, now: () => Date.parse('2026-12-09T12:00:00+07:00') });
  assert.deepEqual(o.missions.map((m) => m.id).sort(), ['m1', 'm4']);
  const m1 = o.missions.find((m) => m.id === 'm1');
  assert.equal(m1.repo_slug, 'APP');
  assert.equal(m1.status, 'active');
  assert.equal(m1.pr, null);
  assert.deepEqual(m1.stages_order, ['read', 'spec', 'build', 'pr']);
  assert.equal(m1.run_id, 'run_a');
});

test('pr is set when stages.pr has number and url', async () => {
  const m = mission('m1');
  m.stages.pr = { status: 'active', number: 12, url: 'https://x/pull/12', greptile: '', worker: '' };
  put('APP', m);
  const o = await overview({ workerList: noWorkers, listItems: noItems });
  assert.deepEqual(o.missions[0].pr, { number: 12, url: 'https://x/pull/12' });
});

test('waiting flag from attention and from waiting_user', async () => {
  put('APP', mission('att', { attention: { terminal: 'term_1', reason: 'pick one' } }));
  const w = mission('wu');
  w.stages.build.status = 'waiting_user';
  put('APP', w);
  put('APP', mission('none'));
  const o = await overview({ workerList: noWorkers, listItems: noItems });
  const by = Object.fromEntries(o.missions.map((m) => [m.id, m]));
  assert.equal(by.att.waiting, true);
  assert.deepEqual(by.att.attention, { terminal: 'term_1', reason: 'pick one' });
  assert.equal(by.wu.waiting, true);
  assert.equal(by.wu.status, 'waiting_user');
  assert.equal(by.none.waiting, false);
});

test('workers are matched to missions through dispatches, once per run', async () => {
  put('APP', mission('m1', { dispatches: ['ctx_1', 'ctx_2'] }));
  put('APP', mission('m2', { dispatches: ['ctx_3'] }));
  put('WEB', mission('m3', { repo_slug: 'WEB', run_id: 'run_b', dispatches: ['ctx_9'] }));
  const calls = [];
  const workerList = async (run) => {
    calls.push(run);
    if (run === 'run_a') {
      return [
        { dispatchId: 'ctx_2', taskId: 't', state: 'running', liveness: 'alive', terminal: 'term_2', host: 'local' },
        { dispatchId: 'ctx_3', state: 'succeeded', liveness: 'exited', terminal: 'term_3' },
        { dispatchId: 'ctx_x', state: 'running', liveness: 'alive', terminal: 'term_x' },
      ];
    }
    return [{ dispatchId: 'ctx_9', state: 'running', liveness: 'alive', terminal: 'term_9', agent: 'claude' }];
  };
  const o = await overview({ workerList, listItems: noItems });
  assert.deepEqual(calls.sort(), ['run_a', 'run_b']);
  assert.equal(o.workers_error, null);
  const by = Object.fromEntries(o.workers.map((w) => [w.dispatch_id, w]));
  assert.deepEqual(by.ctx_2, {
    run_id: 'run_a', dispatch_id: 'ctx_2', state: 'running', liveness: 'alive', agent: null,
    terminal: 'term_2', mission_id: 'm1', role: null,
  });
  assert.equal(by.ctx_3.mission_id, 'm2');
  assert.equal(by.ctx_x.mission_id, null);
  assert.equal(by.ctx_9.mission_id, 'm3');
  assert.equal(by.ctx_9.agent, 'claude');
});

test('a dispatch id of another run does not match', async () => {
  put('APP', mission('m1', { run_id: 'run_a', dispatches: ['ctx_1'] }));
  put('WEB', mission('m2', { repo_slug: 'WEB', run_id: 'run_b', dispatches: [] }));
  const workerList = async (run) => (run === 'run_b' ? [{ dispatchId: 'ctx_1', state: 's', liveness: 'l', terminal: 't' }] : []);
  const o = await overview({ workerList, listItems: noItems });
  assert.equal(o.workers.length, 1);
  assert.equal(o.workers[0].mission_id, null);
});

test('worker-list failure gives workers [] and workers_error; the rest still loads', async () => {
  put('APP', mission('m1', { dispatches: ['ctx_1'] }));
  put('WEB', mission('m2', { repo_slug: 'WEB', run_id: 'run_b' }));
  const workerList = async (run) => {
    if (run === 'run_b') throw new Error('orca not running');
    return [{ dispatchId: 'ctx_1', state: 'running', liveness: 'alive', terminal: 't' }];
  };
  const o = await overview({ workerList, listItems: noItems });
  assert.deepEqual(o.workers, []);
  assert.match(o.workers_error, /orca not running/);
  assert.equal(o.missions.length, 2);
});

test('worker list is cached 5 s per run; a failure is not cached', async () => {
  put('APP', mission('m1'));
  let t = 1_000_000;
  const now = () => t;
  let calls = 0;
  let fail = false;
  const workerList = async () => {
    calls += 1;
    if (fail) throw new Error('down');
    return [];
  };
  await overview({ workerList, listItems: noItems, now });
  t += 4999;
  await overview({ workerList, listItems: noItems, now });
  assert.equal(calls, 1);
  t += 1;
  fail = true;
  const o = await overview({ workerList, listItems: noItems, now });
  assert.equal(calls, 2);
  assert.match(o.workers_error, /down/);
  fail = false;
  await overview({ workerList, listItems: noItems, now });
  assert.equal(calls, 3);
});

test('no open missions: worker list is not called', async () => {
  put('APP', mission('m1', { stage: 'done' }));
  let calls = 0;
  const o = await overview({ workerList: async () => { calls += 1; return []; }, listItems: noItems });
  assert.equal(calls, 0);
  assert.deepEqual(o.workers, []);
  assert.equal(o.workers_error, null);
});

test('open notices: clear lines fold over adds (state.py read_notices format)', async () => {
  const lines = [
    { id: 'n_1', at: '2026-12-09T10:00:00+07:00', kind: 'abort', mission: 'm1', line: 'first', cleared: false },
    { id: 'n_2', at: '2026-12-09T10:00:01+07:00', kind: 'stale', mission: '', line: 'second', cleared: false },
    { id: 'n_1', cleared: true, at: '2026-12-09T10:01:00+07:00' },
    { id: 'n_404', cleared: true, at: '2026-12-09T10:01:00+07:00' },
  ].map((l) => JSON.stringify(l));
  writeFileSync(join(home, 'notices.jsonl'), lines.join('\n') + '\n{broken\n\n');
  const o = await overview({ workerList: noWorkers, listItems: noItems });
  assert.deepEqual(o.notices.map((n) => n.id), ['n_2']);
  assert.equal(o.notices[0].line, 'second');
});

test('empty PIPELINE_HOME gives an empty overview; items come from listItems', async () => {
  const items = [{ id: 'i1', status: 'open' }];
  const o = await overview({ workerList: noWorkers, listItems: async () => items, home: join(home, 'missing') });
  assert.deepEqual(o.missions, []);
  assert.deepEqual(o.notices, []);
  assert.deepEqual(o.items, items);
  assert.ok(!Number.isNaN(Date.parse(o.generated)));
});

test('done and aborted missions of the last 14 days are listed with terminal true; their runs are not asked', async () => {
  const now = () => Date.parse('2026-12-09T12:00:00+07:00');
  put('APP', mission('d1', { stage: 'done', run_id: 'run_old', updated: '2026-12-06T10:00:00+07:00' }));
  const pr = mission('a1', { stage: 'aborted', run_id: 'run_old', updated: '2026-11-26T12:00:00+07:00' });
  put('APP', pr);
  const g = mission('o1');
  g.stages.pr = { status: 'done', number: 3, url: 'https://x/pull/3', greptile: '5/5', worker: '' };
  put('APP', g);
  const asked = [];
  const o = await overview({ workerList: async (r) => { asked.push(r); return []; }, listItems: noItems, now });
  const by = Object.fromEntries(o.missions.map((m) => [m.id, m]));
  assert.deepEqual(Object.keys(by).sort(), ['a1', 'd1', 'o1']);
  assert.equal(by.d1.terminal, true);
  assert.equal(by.a1.terminal, true);
  assert.equal(by.o1.terminal, false);
  assert.equal(by.o1.greptile, '5/5');
  assert.equal(by.d1.greptile, null);
  assert.deepEqual(asked, ['run_a']);
});
