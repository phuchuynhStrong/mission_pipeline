// Overview of the line for the factory inbox: open missions, workers, open notices, items.
// Contract: inbox/CONTRACT.md "inbox/lib/overview.mjs". Node built-ins only.
import { execFile } from 'node:child_process';
import { appendFile, mkdir, readdir, readFile, realpath, rename, rm, stat, writeFile } from 'node:fs/promises';
import { homedir } from 'node:os';
import { isAbsolute, join, relative } from 'node:path';
import crypto from 'node:crypto';
import { isEditableMarkdownPath, parseChecklist } from './doc_edit.mjs';

const TERMINAL = ['done', 'aborted']; // scripts/state.py TERMINAL
const NOT_MISSION_DIRS = new Set(['files', 'escalations', 'proposals', 'epics', 'schedules']); // state.py NOT_SLUGS
const CACHE_MS = 5000;
export const RECENT_MS = 14 * 24 * 60 * 60 * 1000; // done/aborted missions stay listed this long after their last update

export function pipelineHome() {
  return process.env.PIPELINE_HOME || join(homedir(), '.claude', 'pipeline');
}

// run_id -> { at, workers } ; failures are not cached.
const cache = new Map();
export function resetWorkerCache() {
  cache.clear();
}

/** Default worker list: `orca orchestration worker-list --environment local --run <run> --json` -> result.workers. */
export function defaultWorkerList(runId) {
  const cmd = process.env.ORCA_CLI_COMMAND || 'orca';
  const args = ['orchestration', 'worker-list', '--environment', 'local', '--run', runId, '--json'];
  return new Promise((resolve, reject) => {
    execFile(cmd, args, { timeout: 15000, maxBuffer: 16 * 1024 * 1024 }, (err, stdout) => {
      if (err) return reject(err);
      try {
        const out = JSON.parse(stdout);
        if (!out || out.ok === false || !Array.isArray(out.result?.workers)) {
          return reject(new Error(`worker-list failed: ${String(stdout).slice(0, 300)}`));
        }
        resolve(out.result.workers);
      } catch (e) {
        reject(new Error(`worker-list output is not JSON: ${e.message}`));
      }
    });
  });
}

async function readJson(p) {
  try {
    return JSON.parse(await readFile(p, 'utf8'));
  } catch {
    return null; // unreadable or half-written file: skip it
  }
}

async function readMissions(home, nowMs) {
  let slugs;
  try {
    slugs = (await readdir(home, { withFileTypes: true }))
      .filter((d) => d.isDirectory() && !NOT_MISSION_DIRS.has(d.name) && !d.name.startsWith('.'))
      .map((d) => d.name)
      .sort();
  } catch {
    return [];
  }
  const out = [];
  for (const slug of slugs) {
    let names;
    try {
      names = (await readdir(join(home, slug))).filter((n) => n.endsWith('.json')).sort();
    } catch {
      continue;
    }
    for (const name of names) {
      const m = await readJson(join(home, slug, name));
      if (!m || typeof m !== 'object' || Array.isArray(m)) continue;
      if (TERMINAL.includes(m.stage)) {
        const u = typeof m.updated === 'string' ? Date.parse(m.updated) : NaN;
        if (Number.isNaN(u) || nowMs - u > RECENT_MS) continue;
      }
      out.push(m);
      m.__slug = slug;
    }
  }
  return out;
}

const POST_PR_STAGES = ['precheck', 'ui_review', 'handoff', 'qa'];

function isWorkerLive(w) {
  if (!w || typeof w !== 'object') return false;
  if (w.liveness === 'live' || w.liveness === 'alive') return true;
  if (w.liveness === 'exited' || w.liveness === 'dead') return false;
  return w.state === 'running' || w.state === 'waiting';
}

function isOpenEscalationForMission(it, m) {
  if (!it || typeof it !== 'object') return false;
  if (it.status !== 'open' && it.status !== 'delivery_failed' && it.status !== 'sending') return false;
  const im = it.mission;
  if (!im || typeof im !== 'object') return false;
  if (im.id && im.id === m.id && (!im.repo_slug || im.repo_slug === m.repo_slug)) return true;
  if (im.ticket) {
    if (m.ticket && im.ticket === m.ticket) return true;
    if (Array.isArray(m.tickets) && m.tickets.includes(im.ticket)) return true;
  }
  return false;
}

function cleanText(v) {
  if (typeof v !== 'string') return null;
  const s = v.trim();
  return s || null;
}

function attentionReason(m) {
  if (!m.attention) return null;
  if (typeof m.attention === 'string') return cleanText(m.attention);
  if (typeof m.attention === 'object') return cleanText(m.attention.reason);
  return null;
}

/**
 * Classify whether an open, unmerged mission is waiting for the operator's command
 * without an open escalation in the Inbox.
 */
export function computeAwaitingCommand(m, { items = [], workers = [] } = {}) {
  if (!m || m.terminal || m.merged) return null;
  if (items.some((it) => isOpenEscalationForMission(it, m))) return null;

  const hasLiveWorker = workers.some((w) => w && w.mission_id === m.id && isWorkerLive(w));
  const hasPr = Boolean(m.pr && m.pr.number);
  const sum = m.stages_summary && typeof m.stages_summary === 'object' ? m.stages_summary : {};
  const hasActivePostPr = POST_PR_STAGES.some((st) => sum[st]?.status === 'active');

  if (m.stage === 'ready' && hasPr && !m.waiting && !hasActivePostPr && !hasLiveWorker) {
    return {
      kind: 'merge',
      label: 'Ready to merge',
      can_merge: true,
      reason: cleanText(m.note) || `PR #${m.pr.number} open · merge when you like`,
    };
  }
  if (m.stage === 'pr' && hasPr && !m.waiting && !hasLiveWorker) {
    return {
      kind: 'pr_idle',
      label: 'PR idle',
      can_merge: true,
      reason: cleanText(m.note) || `PR #${m.pr.number} open · no active agent`,
    };
  }
  if (m.waiting) {
    return {
      kind: 'attention',
      label: 'Waiting for you',
      can_merge: hasPr && (m.stage === 'ready' || m.stage === 'pr'),
      reason: attentionReason(m) || cleanText(m.note) || 'Waiting for your input',
    };
  }
  return null;
}

export function missionView(m) {
  const stages = m.stages && typeof m.stages === 'object' ? m.stages : {};
  const status = stages[m.stage]?.status ?? null;
  const pr = stages.pr && stages.pr.number && stages.pr.url ? { number: stages.pr.number, url: stages.pr.url } : null;
  const stages_summary = {};
  for (const [k, v] of Object.entries(stages)) {
    if (!v || typeof v !== 'object') continue;
    stages_summary[k] = {
      status: v.status ?? null,
      verdict: v.verdict ?? null,
      risk: v.risk ?? null,
      gate: v.gate ?? null,
      rounds: typeof v.rounds === 'number' ? v.rounds : null,
      score: v.score ?? null,
    };
  }
  return {
    repo_slug: m.repo_slug || m.__slug,
    id: m.id,
    ticket: m.ticket ?? null,
    tickets: Array.isArray(m.tickets) && m.tickets.length
      ? m.tickets.filter((x) => typeof x === 'string' && x.trim())
      : (typeof m.ticket === 'string' && m.ticket.trim() ? [m.ticket.trim()] : []),
    dropped_tickets: Array.isArray(m.dropped_tickets) ? m.dropped_tickets : [],
    title: m.title ?? null,
    stage: m.stage ?? null,
    status,
    waiting: Boolean(m.attention) || status === 'waiting_user',
    attention: m.attention ?? null,
    note: m.note ?? null,
    updated: m.updated ?? null,
    pr,
    run_id: m.run_id ?? null,
    stages_order: Object.keys(stages),
    stages_summary,
    terminal: TERMINAL.includes(m.stage),
    created: m.created ?? null,
    greptile: typeof stages.pr?.greptile === 'string' && stages.pr.greptile ? stages.pr.greptile : null,
    epic: typeof m.epic === 'string' && m.epic ? m.epic : null,
    waits_for: Array.isArray(m.waits_for) ? m.waits_for.filter((x) => typeof x === 'string') : [],
    merged: m.merged === true,
    autopilot: m.autopilot === true,
    // dropped with nothing frozen (live-cases.md "Drop") = this mission has none
    live_cases: m.flow?.live_cases === true && !(stages.build?.live === 'skipped' && !m.cases_hash),
  };
}

// Same folding as scripts/state.py read_notices: a line with "kind" adds a notice,
// a line {id, cleared:true} without "kind" clears it. Bad lines are skipped (state.py exits 3 instead).
async function readOpenNotices(home) {
  let text;
  try {
    text = await readFile(join(home, 'notices.jsonl'), 'utf8');
  } catch {
    return [];
  }
  const byId = new Map();
  for (const line of text.split('\n')) {
    if (!line.trim()) continue;
    let e;
    try {
      e = JSON.parse(line);
    } catch {
      continue;
    }
    if (!e || typeof e !== 'object' || Array.isArray(e)) continue;
    if ('kind' in e) byId.set(e.id, e);
    else if (e.cleared && byId.has(e.id)) byId.set(e.id, { ...byId.get(e.id), cleared: true });
  }
  return [...byId.values()].filter((n) => !n.cleared);
}

/** Append a clear line to notices.jsonl (same format as state.py notice clear). */
export async function clearNotice(home, id) {
  if (typeof id !== 'string' || !/^[A-Za-z0-9][A-Za-z0-9_.-]*$/.test(id)) {
    throw Object.assign(new Error('bad notice id'), { code: 'BAD_VALUE' });
  }
  const open = await readOpenNotices(home);
  if (!open.some((n) => n.id === id)) {
    throw Object.assign(new Error('notice not found'), { code: 'NOT_FOUND' });
  }
  const line = JSON.stringify({ id, cleared: true, at: new Date().toISOString() }) + '\n';
  await appendFile(join(home, 'notices.jsonl'), line, 'utf8');
  return { id, cleared: true };
}

/** Coordinator telemetry from coordinator.json, heartbeat, and watchdog.json (best-effort, never throws). */
export async function readCoordinatorHealth(home, nowMs = Date.now()) {
  const coord = await readJson(join(home, 'coordinator.json'));
  const hb = await readJson(join(home, 'heartbeat'));
  const wd = await readJson(join(home, 'watchdog.json'));
  const hbAt = typeof hb?.at === 'string' ? hb.at : null;
  const hbMs = hbAt ? Date.parse(hbAt) : NaN;
  const ageSec = Number.isFinite(hbMs) ? Math.max(0, Math.round((nowMs - hbMs) / 1000)) : null;
  const paused = Boolean(wd?.paused);
  let status = 'unknown';
  if (paused) status = 'paused';
  else if (ageSec !== null) status = ageSec <= 300 ? 'live' : 'stale';
  return {
    run_id: typeof coord?.run_id === 'string' ? coord.run_id : null,
    terminal: typeof coord?.terminal === 'string' ? coord.terminal : (typeof hb?.terminal === 'string' ? hb.terminal : null),
    provider: typeof coord?.provider === 'string' && coord.provider ? coord.provider : 'claude',
    heartbeat_at: hbAt,
    heartbeat_age_sec: ageSec,
    watchdog_paused: paused,
    watchdog_failures: Number(wd?.failures || 0),
    watchdog_last_launch_ms: typeof wd?.last_launch_ms === 'number' ? wd.last_launch_ms : null,
    status,
  };
}

/** Resume a paused watchdog (same semantics as `watchdog.py resume`) and clear open watchdog notices. */
export async function resumeWatchdog(home = pipelineHome()) {
  await mkdir(home, { recursive: true });
  const file = join(home, 'watchdog.json');
  const existing = (await readJson(file)) || {};
  const next = { ...existing, paused: false, failures: 0 };
  const tmp = file + '.tmp-' + process.pid + '-' + crypto.randomBytes(4).toString('hex');
  try {
    await writeFile(tmp, JSON.stringify(next, null, 2) + '\n', { encoding: 'utf8', flag: 'wx' });
    await rename(tmp, file);
  } catch (err) {
    await rm(tmp, { force: true });
    throw err;
  }
  const open = await readOpenNotices(home);
  let cleared = 0;
  for (const n of open) {
    if ((n.kind === 'watchdog' || n.source === 'watchdog') && n.id) {
      await appendFile(join(home, 'notices.jsonl'), JSON.stringify({ id: n.id, cleared: true, at: new Date().toISOString() }) + '\n', 'utf8');
      cleared++;
    }
  }
  return { ok: true, paused: false, failures: 0, cleared_notices: cleared };
}

async function workersFor(runId, workerList, nowMs) {
  const hit = cache.get(runId);
  if (hit && nowMs - hit.at < CACHE_MS) return hit.workers;
  const workers = await workerList(runId);
  if (!Array.isArray(workers)) throw new Error(`worker list for ${runId} is not an array`);
  cache.set(runId, { at: nowMs, workers });
  return workers;
}

/**
 * overview({workerList, listItems, home, now}) -> { generated, missions, workers, workers_error, notices, items, epics }
 * workerList(runId) -> raw worker rows (Orca concise view: dispatchId, state, liveness, terminal).
 * listItems defaults to ./items.mjs listItems.
 */
export async function overview({ workerList = defaultWorkerList, listItems, home = pipelineHome(), now = Date.now } = {}) {
  const raw = await readMissions(home, now());
  const missions = raw.map(missionView);

  const runIds = [...new Set(missions.filter((m) => !m.terminal).map((m) => m.run_id).filter((r) => typeof r === 'string' && r))];
  let workers = [];
  let workers_error = null;
  try {
    const nowMs = now();
    const lists = await Promise.all(runIds.map((r) => workersFor(r, workerList, nowMs)));
    lists.forEach((rows, i) => {
      const runId = runIds[i];
      for (const w of rows) {
        const dispatchId = w.dispatchId ?? w.dispatch_id ?? null;
        const owner = raw.find((m) => m.run_id === runId && Array.isArray(m.dispatches) && dispatchId && m.dispatches.includes(dispatchId));
        workers.push({
          run_id: runId,
          dispatch_id: dispatchId,
          state: w.state ?? null,
          liveness: w.liveness ?? null,
          agent: w.agent ?? null,
          terminal: w.terminal ?? null,
          mission_id: owner ? owner.id : null,
          role: null,
        });
      }
    });
  } catch (e) {
    workers = [];
    workers_error = String(e?.message || e);
  }

  const notices = await readOpenNotices(home);
  const li = listItems || (await import('./items.mjs')).listItems;
  const rawItems = await li();

  // Best-effort checklist progress enrichment for Markdown detail artifacts inside allowed roots.
  const filesRoot = await realpath(join(home, 'files')).catch(() => null);
  const brainRoot = await realpath(join(homedir(), 'brain')).catch(() => null);
  const wsRoot = await realpath(join(homedir(), 'orca', 'workspaces')).catch(() => null);
  const isInsideRoot = (child, parent) => {
    if (!child || !parent) return false;
    const rel = relative(parent, child);
    return rel === '' || (!rel.startsWith('..') && !isAbsolute(rel));
  };
  const items = await Promise.all(rawItems.map(async (it) => {
    if (!it || typeof it.detail_path !== 'string' || !isEditableMarkdownPath(it.detail_path)) return it;
    const real = await realpath(it.detail_path).catch(() => null);
    if (!real) return it;
    let allowed = isInsideRoot(real, filesRoot) || isInsideRoot(real, brainRoot);
    if (!allowed && it.mission?.id) {
      const m = raw.find((rm) => (rm.repo_slug || rm.__slug) === it.mission.repo_slug && rm.id === it.mission.id);
      if (m) {
        if (typeof m.repo === 'string' && m.repo) {
          const rRepo = await realpath(m.repo).catch(() => null);
          if (isInsideRoot(real, rRepo)) allowed = true;
        }
        if (!allowed && typeof m.stages?.worktree?.path === 'string' && m.stages.worktree.path) {
          const rWt = await realpath(m.stages.worktree.path).catch(() => null);
          if (rWt && wsRoot && isInsideRoot(rWt, wsRoot) && rWt !== wsRoot && isInsideRoot(real, rWt)) allowed = true;
        }
      }
    }
    if (!allowed) return it;
    try {
      const st = await stat(real);
      if (!st.isFile() || st.size > 512 * 1024) return it;
      const text = await readFile(real, 'utf8');
      const cl = parseChecklist(text);
      if (cl.total > 0) return { ...it, checklist: { done: cl.done, total: cl.total } };
    } catch {
      // ignore unreadable detail files
    }
    return it;
  }));

  const { readEpics, epicView } = await import('./epic.mjs');
  const rawEpics = await readEpics(home, now());
  // a child closed more than 14 days ago is not in `missions`; read it so the epic counts it right
  const extra = [];
  for (const e of rawEpics) {
    const slug = e.repo_slug || e.__slug;
    for (const id of e.children) {
      if (typeof id !== 'string' || !/^[A-Za-z0-9][A-Za-z0-9_.-]*$/.test(id) || id.includes('..')) continue;
      if (missions.some((m) => m.repo_slug === slug && m.id === id)) continue;
      const m = await readJson(join(home, slug, id + '.json'));
      if (m && typeof m === 'object' && !Array.isArray(m)) extra.push(missionView({ ...m, __slug: slug }));
    }
  }
  const epics = rawEpics.map((e) => epicView(e, [...missions, ...extra]));
  const { listSchedules } = await import('./schedules.mjs');
  const schedules = await listSchedules({ home, now });
  const { readProvider } = await import('./provider.mjs');
  const providerInfo = await readProvider(home);
  const coordinator = await readCoordinatorHealth(home, now());
  const activeWorkers = workers.filter((w) => w.liveness === 'live' || w.state === 'running' || w.state === 'waiting').length;
  coordinator.active_workers = activeWorkers;
  coordinator.safe_to_restart = !workers_error && activeWorkers === 0;

  const { readCoordinatorChat } = await import('./coordinator_chat.mjs');
  const coordinator_chat = await readCoordinatorChat(home);

  for (const m of missions) {
    m.awaiting_command = computeAwaitingCommand(m, { items, workers });
  }

  return {
    generated: new Date(now()).toISOString(),
    missions, workers, workers_error, notices, items, epics, schedules, coordinator, coordinator_chat,
    provider: providerInfo.provider,
    providers: providerInfo.providers,
  };
}
