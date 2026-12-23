// Multi-machine Hub state store & fleet aggregator. Node 24 built-ins only.
// Mirrors each connected Mac's ~/.claude/pipeline under <hubHome>/machines/<machineId>/
// so overview, missionDetail, epicDetail, health, and listProposals are reused directly.
import fsp from 'node:fs/promises';
import path from 'node:path';
import crypto from 'node:crypto';

import { listItems } from './items.mjs';
import { overview } from './overview.mjs';
import { missionDetail } from './mission.mjs';
import { epicDetail } from './epic.mjs';
import { readMetrics, summarize, listProposals } from './health.mjs';

export const DEFAULT_OFFLINE_AFTER_MS = 45_000;
const MACHINE_ID_RE = /^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$/;
const SEG_RE = /^[A-Za-z0-9][A-Za-z0-9_.-]*$/;
const TOP_LEVEL_SYNC_FILES = new Set(['notices.jsonl', 'metrics.jsonl', 'coordinator.json', 'coordinator-chat.json', 'heartbeat', 'watchdog.json']);
const RESERVED_DIRS = new Set(['files', 'escalations', 'proposals', 'epics', 'schedules']);
const META_FILE = '_machine.json';
const COMMANDS_FILE = '_commands.json';
const TRANSFERS_FILE = 'transfers.json';
const QUEUE_FILE = 'queue.json';
const SCHEDULER_FILE = 'scheduler.json';
const MAX_STORED_COMMANDS = 200;
const MAX_STORED_QUEUE = 200;
export const SCHEDULER_POLICIES = ['least_loaded', 'round_robin', 'prefer_machine'];
export const DEFAULT_SCHEDULER = {
  enabled: false,
  policy: 'least_loaded',
  default_max_missions: 3,
  preferred_machine_id: null,
};
export const ALLOWED_COMMAND_TYPES = [
  'answer_escalation', 'discuss_escalation', 'close_escalation',
  'dispatch_mission', 'set_autopilot', 'regroup_epic', 'retry_mission',
  'fix_mission', 'message_mission', 'message_coordinator', 'mission_action',
  'resume_watchdog', 'clear_notice', 'import_mission', 'set_drain', 'fetch_file',
  'linear_query',
];

export function isValidMachineId(id) {
  return typeof id === 'string' && MACHINE_ID_RE.test(id) && !id.includes('..');
}

/**
 * Validates relative paths accepted by the Hub sync endpoint.
 * Allowed shapes:
 *   - notices.jsonl | metrics.jsonl | coordinator.json | heartbeat | watchdog.json
 *   - <repo_slug>/<mission_id>.json
 *   - epics/<repo_slug>/<epic_id>.json
 *   - escalations/<item_id>.json
 *   - schedules/<schedule_id>.json
 *   - proposals/<proposal_id>.json
 *   - files/<repo_slug>/<id>/order.json
 */
export function isValidSyncRelPath(rel) {
  if (typeof rel !== 'string' || !rel || rel.startsWith('/') || rel.includes('\\') || rel.includes('..')) {
    return false;
  }
  const parts = rel.split('/');
  if (parts.some((p) => !p || !SEG_RE.test(p))) return false;
  if (parts.length === 1) return TOP_LEVEL_SYNC_FILES.has(parts[0]);
  if (parts.length === 2) {
    const [dir, file] = parts;
    if (!file.endsWith('.json')) return false;
    if (dir === 'escalations' || dir === 'schedules' || dir === 'proposals') return true;
    if (!RESERVED_DIRS.has(dir)) return true; // <repo_slug>/<mission_id>.json
    return false;
  }
  if (parts.length === 3) {
    const [root, slug, file] = parts;
    return root === 'epics' && !RESERVED_DIRS.has(slug) && file.endsWith('.json');
  }
  if (parts.length === 4) {
    const [root, slug, _id, file] = parts;
    return root === 'files' && !RESERVED_DIRS.has(slug) && file === 'order.json';
  }
  return false;
}

export function machinesRoot(hubHome) {
  return path.join(hubHome, 'machines');
}

export function machineDir(hubHome, machineId) {
  return path.join(machinesRoot(hubHome), machineId);
}

async function writeAtomicText(file, text) {
  const dir = path.dirname(file);
  await fsp.mkdir(dir, { recursive: true });
  const tmp = file + '.tmp-' + process.pid + '-' + crypto.randomBytes(4).toString('hex');
  try {
    await fsp.writeFile(tmp, text, { encoding: 'utf8', flag: 'wx' });
    await fsp.rename(tmp, file);
  } catch (err) {
    await fsp.rm(tmp, { force: true });
    throw err;
  }
}

async function readJson(file) {
  try {
    return JSON.parse(await fsp.readFile(file, 'utf8'));
  } catch {
    return null;
  }
}

export async function readTransfers(hubHome) {
  const obj = await readJson(path.join(hubHome, TRANSFERS_FILE));
  return obj && typeof obj === 'object' && !Array.isArray(obj) ? obj : {};
}

async function writeTransfers(hubHome, transfers) {
  await writeAtomicText(path.join(hubHome, TRANSFERS_FILE), JSON.stringify(transfers, null, 2) + '\n');
}

function missionKeyFromRel(rel) {
  const parts = String(rel || '').split('/');
  if (parts.length !== 2) return null;
  const [dir, file] = parts;
  if (RESERVED_DIRS.has(dir) || !file.endsWith('.json')) return null;
  return dir + '/' + file.slice(0, -5);
}

export async function revokedMissionsFor(hubHome, machineId) {
  const transfers = await readTransfers(hubHome);
  const out = [];
  for (const [key, t] of Object.entries(transfers)) {
    if (!t || typeof t !== 'object' || t.owner_machine_id === machineId) continue;
    if (t.from_machine_id === machineId) {
      const [slug, id] = key.split('/');
      out.push({ key, slug, id, owner_machine_id: t.owner_machine_id, lease_epoch: t.lease_epoch || 1 });
    }
  }
  return out;
}

function normalizeWorkersMap(workers) {
  if (!workers || typeof workers !== 'object' || Array.isArray(workers)) return null;
  const out = {};
  for (const [runId, list] of Object.entries(workers)) {
    if (typeof runId === 'string' && runId && Array.isArray(list)) {
      out[runId] = list;
    }
  }
  return out;
}

function computeMachineStatus(meta, nowMs, offlineAfterMs) {
  const lastMs = typeof meta.last_seen === 'string' ? Date.parse(meta.last_seen) : NaN;
  const ageSec = Number.isFinite(lastMs) ? Math.max(0, Math.round((nowMs - lastMs) / 1000)) : null;
  const online = Number.isFinite(lastMs) && (nowMs - lastMs) <= offlineAfterMs;
  const status = !online ? 'offline' : (meta.status_hint === 'draining' ? 'draining' : 'online');
  return { status, last_seen_age_sec: ageSec };
}

function machineView(meta, nowMs, offlineAfterMs) {
  const { status, last_seen_age_sec } = computeMachineStatus(meta, nowMs, offlineAfterMs);
  return {
    id: meta.id,
    name: meta.name || meta.id,
    hostname: meta.hostname || null,
    platform: meta.platform || null,
    status,
    status_hint: meta.status_hint || 'online',
    last_seen: meta.last_seen || null,
    last_seen_age_sec,
    max_missions: typeof meta.max_missions === 'number' ? meta.max_missions : null,
    repos: Array.isArray(meta.repos) ? meta.repos : [],
    coordinator_run_id: meta.coordinator_run_id || null,
  };
}

function normalizeRepos(repos) {
  if (!Array.isArray(repos)) return null;
  const out = [];
  for (const r of repos) {
    if (typeof r === 'string' && r.trim()) {
      out.push({ name: path.basename(r.trim()), path: r.trim() });
    } else if (r && typeof r === 'object' && typeof r.name === 'string' && r.name.trim()) {
      out.push({ name: r.name.trim(), path: typeof r.path === 'string' && r.path.trim() ? r.path.trim() : r.name.trim() });
    }
  }
  return out;
}

/** Record a machine heartbeat (and optional metadata / live workers map). */
export async function ingestHeartbeat(hubHome, payload = {}, { now = Date.now, offlineAfterMs = DEFAULT_OFFLINE_AFTER_MS } = {}) {
  const id = typeof payload.machine_id === 'string' ? payload.machine_id.trim() : '';
  if (!isValidMachineId(id)) {
    throw Object.assign(new Error('invalid machine_id'), { code: 'BAD_VALUE' });
  }
  const dir = machineDir(hubHome, id);
  await fsp.mkdir(dir, { recursive: true });
  const metaPath = path.join(dir, META_FILE);
  const existing = (await readJson(metaPath)) || { id };
  const nowMs = now();
  const prevStatus = existing.last_seen ? computeMachineStatus(existing, nowMs, offlineAfterMs).status : null;

  const workersMap = normalizeWorkersMap(payload.workers);
  const normRepos = normalizeRepos(payload.repos);
  const next = {
    ...existing,
    id,
    name: typeof payload.name === 'string' && payload.name.trim() ? payload.name.trim() : (existing.name || id),
    hostname: typeof payload.hostname === 'string' && payload.hostname.trim() ? payload.hostname.trim() : (existing.hostname || null),
    platform: typeof payload.platform === 'string' && payload.platform.trim() ? payload.platform.trim() : (existing.platform || null),
    max_missions: typeof payload.max_missions === 'number' && payload.max_missions > 0 ? payload.max_missions : (existing.max_missions ?? null),
    repos: normRepos !== null ? normRepos : (existing.repos || []),
    coordinator_run_id: typeof payload.coordinator_run_id === 'string' ? payload.coordinator_run_id : (existing.coordinator_run_id || null),
    status_hint: payload.status_hint === 'draining' ? 'draining' : (payload.status_hint === 'online' ? 'online' : (existing.status_hint || 'online')),
    workers: workersMap !== null ? workersMap : (existing.workers || {}),
    last_seen: new Date(nowMs).toISOString(),
  };
  await writeAtomicText(metaPath, JSON.stringify(next, null, 2) + '\n');
  const view = machineView(next, nowMs, offlineAfterMs);
  const changed = prevStatus !== view.status || workersMap !== null;
  const revoked_missions = await revokedMissionsFor(hubHome, id);
  return { ok: true, machine: view, changed, revoked_missions };
}

/** Walk a machine mirror directory and return all syncable relative paths currently on disk. */
async function listMirroredFiles(dir, prefix = '') {
  let entries;
  try {
    entries = await fsp.readdir(dir, { withFileTypes: true });
  } catch {
    return [];
  }
  const out = [];
  for (const e of entries) {
    if (e.name === META_FILE || e.name === COMMANDS_FILE || e.name.includes('.tmp-')) continue;
    const rel = prefix ? prefix + '/' + e.name : e.name;
    const full = path.join(dir, e.name);
    if (e.isDirectory()) {
      out.push(...(await listMirroredFiles(full, rel)));
    } else if (e.isFile() && isValidSyncRelPath(rel)) {
      out.push(rel);
    }
  }
  return out;
}

/**
 * Ingest a full or incremental state sync from a Mac Bridge.
 * payload: { machine_id, name?, hostname?, platform?, max_missions?, repos?, status_hint?,
 *            coordinator_run_id?, workers?, full?: boolean, files?: { [relPath]: string }, deletes?: string[] }
 */
export async function ingestSync(hubHome, payload = {}, { now = Date.now, offlineAfterMs = DEFAULT_OFFLINE_AFTER_MS } = {}) {
  const id = typeof payload.machine_id === 'string' ? payload.machine_id.trim() : '';
  if (!isValidMachineId(id)) {
    throw Object.assign(new Error('invalid machine_id'), { code: 'BAD_VALUE' });
  }
  const files = payload.files && typeof payload.files === 'object' && !Array.isArray(payload.files) ? payload.files : {};
  const deletes = Array.isArray(payload.deletes) ? payload.deletes : [];

  for (const rel of Object.keys(files)) {
    if (!isValidSyncRelPath(rel)) {
      throw Object.assign(new Error('invalid sync path: ' + rel), { code: 'BAD_VALUE' });
    }
    if (typeof files[rel] !== 'string') {
      throw Object.assign(new Error('sync file content must be a string: ' + rel), { code: 'BAD_VALUE' });
    }
  }
  for (const rel of deletes) {
    if (!isValidSyncRelPath(rel)) {
      throw Object.assign(new Error('invalid delete path: ' + rel), { code: 'BAD_VALUE' });
    }
  }

  const dir = machineDir(hubHome, id);
  await fsp.mkdir(dir, { recursive: true });
  const transfers = await readTransfers(hubHome);

  let written = 0;
  let deleted = 0;
  let fenced = 0;
  const keptRel = new Set();
  for (const [rel, content] of Object.entries(files)) {
    const mk = missionKeyFromRel(rel);
    if (mk && transfers[mk] && transfers[mk].owner_machine_id !== id) {
      // Ownership fenced: ignore stale mission file from previous owner
      fenced++;
      continue;
    }
    await writeAtomicText(path.join(dir, rel), content);
    keptRel.add(rel);
    written++;
  }
  for (const rel of deletes) {
    try {
      await fsp.rm(path.join(dir, rel), { force: true });
      deleted++;
    } catch {
      // ignore missing
    }
  }
  if (payload.full === true) {
    const existing = await listMirroredFiles(dir);
    for (const rel of existing) {
      if (!keptRel.has(rel)) {
        await fsp.rm(path.join(dir, rel), { force: true });
        deleted++;
      }
    }
  }

  const hb = await ingestHeartbeat(hubHome, payload, { now, offlineAfterMs });
  return { ok: true, machine: hb.machine, written, deleted, fenced, revoked_missions: hb.revoked_missions };
}

async function readAllMachineMetas(hubHome) {
  let entries;
  try {
    entries = await fsp.readdir(machinesRoot(hubHome), { withFileTypes: true });
  } catch {
    return [];
  }
  const out = [];
  for (const e of entries) {
    if (!e.isDirectory() || !isValidMachineId(e.name)) continue;
    const meta = await readJson(path.join(machinesRoot(hubHome), e.name, META_FILE));
    if (meta && typeof meta === 'object') {
      out.push({ id: e.name, ...meta });
    }
  }
  out.sort((a, b) => String(a.name || a.id).localeCompare(String(b.name || b.id)));
  return out;
}

export async function listMachines(hubHome, { now = Date.now, offlineAfterMs = DEFAULT_OFFLINE_AFTER_MS } = {}) {
  const nowMs = now();
  const metas = await readAllMachineMetas(hubHome);
  return metas.map((m) => machineView(m, nowMs, offlineAfterMs));
}

function tag(obj, m) {
  return { ...obj, machine_id: m.id, machine_name: m.name, machine_status: m.status };
}

/**
 * Aggregated fleet overview across all registered machines (or filtered to one machine).
 * Returns the same top-level shape as overview() plus `mode: 'hub'` and `machines: [...]`.
 */
export async function hubOverview(hubHome, { now = Date.now, offlineAfterMs = DEFAULT_OFFLINE_AFTER_MS, machineFilter = null } = {}) {
  const nowMs = now();
  const metas = await readAllMachineMetas(hubHome);
  const transfers = await readTransfers(hubHome);
  const machines = [];
  const missions = [];
  const workers = [];
  const notices = [];
  const items = [];
  const epics = [];
  const schedules = [];
  const coordChatThread = [];
  let coordChatUpdated = null;
  let coordChatDiscussing = false;
  let onlineMachines = 0;

  for (const meta of metas) {
    const mv = machineView(meta, nowMs, offlineAfterMs);
    const dir = machineDir(hubHome, meta.id);
    const workersByRun = meta.workers && typeof meta.workers === 'object' ? meta.workers : {};
    const ov = await overview({
      home: dir,
      workerList: async (runId) => (mv.status === 'offline' ? [] : (workersByRun[runId] || [])),
      listItems: (opts) => listItems({ ...opts, home: dir }),
      now: () => nowMs,
    });
    const activeCount = ov.missions.filter((m) => !m.terminal).length;
    const openEscalations = ov.items.filter((i) => i.status === 'open' || i.status === 'delivery_failed').length;
    const enrichedMachine = {
      ...mv,
      active_missions: activeCount,
      open_escalations: openEscalations,
      coordinator: ov.coordinator,
    };
    machines.push(enrichedMachine);
    if (mv.status !== 'offline') onlineMachines++;

    if (machineFilter && machineFilter !== meta.id) continue;

    for (const m of ov.missions) {
      const t = transfers[m.repo_slug + '/' + m.id];
      if (t && t.owner_machine_id !== meta.id) continue;
      missions.push(tag(m, mv));
    }
    for (const w of ov.workers) workers.push(tag(w, mv));
    for (const n of ov.notices) notices.push(tag(n, mv));
    for (const it of ov.items) items.push(tag(it, mv));
    for (const ep of ov.epics) epics.push(tag(ep, mv));
    for (const sc of ov.schedules) schedules.push(tag(sc, mv));
    const cc = ov.coordinator_chat;
    if (cc && typeof cc === 'object') {
      if (cc.discussing) coordChatDiscussing = true;
      if (typeof cc.updated === 'string' && (!coordChatUpdated || Date.parse(cc.updated) > Date.parse(coordChatUpdated))) {
        coordChatUpdated = cc.updated;
      }
      if (Array.isArray(cc.thread)) {
        for (const msg of cc.thread) {
          if (msg && typeof msg === 'object') coordChatThread.push(tag(msg, mv));
        }
      }
    }
  }

  missions.sort((a, b) => (Date.parse(b.updated || '') || 0) - (Date.parse(a.updated || '') || 0));
  items.sort((a, b) => (Date.parse(b.created || '') || 0) - (Date.parse(a.created || '') || 0));
  notices.sort((a, b) => (Date.parse(b.at || '') || 0) - (Date.parse(a.at || '') || 0));
  coordChatThread.sort((a, b) => (Date.parse(a.at || '') || 0) - (Date.parse(b.at || '') || 0));
  const coordinator_chat = {
    updated: coordChatUpdated,
    discussing: coordChatDiscussing,
    thread: coordChatThread,
  };

  const activeWorkers = workers.filter((w) => w.liveness === 'live' || w.state === 'running' || w.state === 'waiting').length;
  const coordinator = {
    run_id: null,
    terminal: null,
    heartbeat_at: machines.length ? machines.map((m) => m.last_seen).filter(Boolean).sort().at(-1) || null : null,
    heartbeat_age_sec: machines.length
      ? Math.min(...machines.map((m) => m.last_seen_age_sec).filter((x) => typeof x === 'number'))
      : null,
    watchdog_paused: machines.some((m) => m.coordinator?.watchdog_paused),
    watchdog_failures: machines.reduce((s, m) => s + (m.coordinator?.watchdog_failures || 0), 0),
    watchdog_last_launch_ms: null,
    status: machines.length === 0 ? 'unknown' : (onlineMachines > 0 ? 'live' : 'stale'),
    active_workers: activeWorkers,
    safe_to_restart: activeWorkers === 0,
    online_machines: onlineMachines,
    total_machines: machines.length,
  };

  const queueAll = await readJson(path.join(hubHome, QUEUE_FILE));
  const queue = Array.isArray(queueAll) ? queueAll.filter((q) => q && (q.status === 'queued' || q.status === 'dispatching')) : [];
  const schedRaw = await readJson(path.join(hubHome, SCHEDULER_FILE));
  const scheduler = {
    ...DEFAULT_SCHEDULER,
    ...(schedRaw && typeof schedRaw === 'object' ? schedRaw : {}),
  };

  return {
    mode: 'hub',
    generated: new Date(nowMs).toISOString(),
    machines,
    missions,
    workers,
    workers_error: null,
    notices,
    items,
    epics,
    schedules,
    coordinator,
    coordinator_chat,
    queue,
    scheduler,
  };
}

async function resolveMachineFor(hubHome, machineId, relPath, { now = Date.now, offlineAfterMs = DEFAULT_OFFLINE_AFTER_MS } = {}) {
  const nowMs = now();
  const metas = await readAllMachineMetas(hubHome);
  if (machineId) {
    const meta = metas.find((m) => m.id === machineId);
    if (!meta) return null;
    return { meta, view: machineView(meta, nowMs, offlineAfterMs), dir: machineDir(hubHome, meta.id) };
  }
  // No machineId specified: check transfers registry first for mission paths, then scan mirrors
  const mk = missionKeyFromRel(relPath.split(path.sep).join('/'));
  if (mk) {
    const transfers = await readTransfers(hubHome);
    const ownerId = transfers[mk]?.owner_machine_id;
    if (ownerId) {
      const meta = metas.find((m) => m.id === ownerId);
      if (meta) {
        const dir = machineDir(hubHome, meta.id);
        try {
          await fsp.access(path.join(dir, relPath));
          return { meta, view: machineView(meta, nowMs, offlineAfterMs), dir };
        } catch {
          // fall through to scan
        }
      }
    }
  }
  for (const meta of metas) {
    const dir = machineDir(hubHome, meta.id);
    try {
      await fsp.access(path.join(dir, relPath));
      return { meta, view: machineView(meta, nowMs, offlineAfterMs), dir };
    } catch {
      // continue
    }
  }
  return null;
}

export async function hubMissionDetail(hubHome, slug, id, { machineId = null, now = Date.now, offlineAfterMs = DEFAULT_OFFLINE_AFTER_MS } = {}) {
  const hit = await resolveMachineFor(hubHome, machineId, path.join(slug, id + '.json'), { now, offlineAfterMs });
  if (!hit) return null;
  const d = await missionDetail(slug, id, {
    home: hit.dir,
    listItems: (opts) => listItems({ ...opts, home: hit.dir }),
    now,
  });
  if (!d) return null;
  return {
    ...d,
    mission: tag(d.mission, hit.view),
    machine_id: hit.view.id,
    machine_name: hit.view.name,
    machine_status: hit.view.status,
  };
}

export async function hubEpicDetail(hubHome, slug, id, { machineId = null, now = Date.now, offlineAfterMs = DEFAULT_OFFLINE_AFTER_MS } = {}) {
  const hit = await resolveMachineFor(hubHome, machineId, path.join('epics', slug, id + '.json'), { now, offlineAfterMs });
  if (!hit) return null;
  const d = await epicDetail(slug, id, { home: hit.dir });
  if (!d) return null;
  return {
    ...d,
    epic: tag(d.epic, hit.view),
    machine_id: hit.view.id,
    machine_name: hit.view.name,
    machine_status: hit.view.status,
  };
}

export async function hubHealth(hubHome, { machineId = null, now = Date.now, offlineAfterMs = DEFAULT_OFFLINE_AFTER_MS } = {}) {
  const nowMs = now();
  const metas = await readAllMachineMetas(hubHome);
  const allLines = [];
  for (const meta of metas) {
    if (machineId && meta.id !== machineId) continue;
    const mv = machineView(meta, nowMs, offlineAfterMs);
    const lines = await readMetrics(machineDir(hubHome, meta.id));
    for (const line of lines) allLines.push(tag(line, mv));
  }
  allLines.sort((a, b) => (Date.parse(a.merged_at || a.at || '') || 0) - (Date.parse(b.merged_at || b.at || '') || 0));
  return {
    lines: [...allLines].reverse(),
    summary: summarize(allLines, nowMs),
    evals: [],
  };
}

export async function hubProposals(hubHome, { machineId = null, now = Date.now, offlineAfterMs = DEFAULT_OFFLINE_AFTER_MS } = {}) {
  const nowMs = now();
  const metas = await readAllMachineMetas(hubHome);
  const all = [];
  for (const meta of metas) {
    if (machineId && meta.id !== machineId) continue;
    const mv = machineView(meta, nowMs, offlineAfterMs);
    const props = await listProposals(machineDir(hubHome, meta.id));
    for (const p of props) all.push(tag(p, mv));
  }
  all.sort((a, b) => (Date.parse(b.created || '') || 0) - (Date.parse(a.created || '') || 0));
  return all;
}

/** Deduplicated repo list across registered machines (online machines preferred). */
export async function hubRepos(hubHome, { now = Date.now, offlineAfterMs = DEFAULT_OFFLINE_AFTER_MS } = {}) {
  const nowMs = now();
  const metas = await readAllMachineMetas(hubHome);
  // Sort online machines first so their paths win if both exist
  metas.sort((a, b) => {
    const sa = computeMachineStatus(a, nowMs, offlineAfterMs).status === 'offline' ? 1 : 0;
    const sb = computeMachineStatus(b, nowMs, offlineAfterMs).status === 'offline' ? 1 : 0;
    return sa - sb;
  });
  const byName = new Map();
  for (const meta of metas) {
    for (const r of (Array.isArray(meta.repos) ? meta.repos : [])) {
      const name = typeof r === 'string' ? path.basename(r) : r?.name;
      const p = typeof r === 'string' ? r : (r?.path || r?.name);
      if (name && !byName.has(name)) byName.set(name, { name, path: p });
    }
  }
  return [...byName.values()].sort((a, b) => a.name.localeCompare(b.name));
}

export async function findMachineForItem(hubHome, itemId, opts = {}) {
  if (typeof itemId !== 'string' || !SEG_RE.test(itemId)) return null;
  const hit = await resolveMachineFor(hubHome, null, path.join('escalations', itemId + '.json'), opts);
  return hit ? hit.view : null;
}

export async function findMachineForMission(hubHome, slug, missionId, opts = {}) {
  if (!SEG_RE.test(String(slug || '')) || !SEG_RE.test(String(missionId || ''))) return null;
  const hit = await resolveMachineFor(hubHome, null, path.join(slug, missionId + '.json'), opts);
  return hit ? hit.view : null;
}

export async function findMachineForEpic(hubHome, slug, epicId, opts = {}) {
  if (!SEG_RE.test(String(slug || '')) || !SEG_RE.test(String(epicId || ''))) return null;
  const hit = await resolveMachineFor(hubHome, null, path.join('epics', slug, epicId + '.json'), opts);
  return hit ? hit.view : null;
}

export async function findMachineForNotice(hubHome, noticeId, { now = Date.now, offlineAfterMs = DEFAULT_OFFLINE_AFTER_MS } = {}) {
  if (!SEG_RE.test(String(noticeId || ''))) return null;
  const nowMs = now();
  const metas = await readAllMachineMetas(hubHome);
  for (const meta of metas) {
    const dir = machineDir(hubHome, meta.id);
    try {
      const text = await fsp.readFile(path.join(dir, 'notices.jsonl'), 'utf8');
      if (text.includes(JSON.stringify(noticeId))) {
        return machineView(meta, nowMs, offlineAfterMs);
      }
    } catch {
      // no notices.jsonl
    }
  }
  return null;
}

// --- Phase 2: Durable per-machine command queue & live SSE relay ---

export function createCommandRelay(hubHome, { now = Date.now, offlineAfterMs = DEFAULT_OFFLINE_AFTER_MS } = {}) {
  const streams = new Map(); // machineId -> Set<http.ServerResponse>
  const waiters = new Map(); // commandId -> { resolve, timer }
  const ephemeralResults = new Map(); // commandId -> { result, timer } for large fetch_file payloads
  const locks = new Map(); // machineId -> Promise chain

  function withMachineLock(machineId, fn) {
    const prev = locks.get(machineId) || Promise.resolve();
    const next = prev.then(fn, fn);
    locks.set(machineId, next);
    next.finally(() => { if (locks.get(machineId) === next) locks.delete(machineId); });
    return next;
  }

  async function readCommands(machineId) {
    const arr = await readJson(path.join(machineDir(hubHome, machineId), COMMANDS_FILE));
    return Array.isArray(arr) ? arr : [];
  }

  async function writeCommands(machineId, cmds) {
    const trimmed = cmds.length > MAX_STORED_COMMANDS ? cmds.slice(-MAX_STORED_COMMANDS) : cmds;
    await writeAtomicText(path.join(machineDir(hubHome, machineId), COMMANDS_FILE), JSON.stringify(trimmed, null, 2) + '\n');
  }

  async function claimPending(machineId) {
    if (!isValidMachineId(machineId)) return [];
    return withMachineLock(machineId, async () => {
      const cmds = await readCommands(machineId);
      const claimed = [];
      const at = new Date(now()).toISOString();
      for (const c of cmds) {
        if (c.status === 'pending') {
          c.status = 'claimed';
          c.claimed_at = at;
          claimed.push(c);
        }
      }
      if (claimed.length) await writeCommands(machineId, cmds);
      return claimed;
    });
  }

  async function flushStream(machineId) {
    const set = streams.get(machineId);
    if (!set || set.size === 0) return;
    const claimed = await claimPending(machineId);
    if (!claimed.length) return;
    // Send each claimed command to one active stream on that machine (the newest live one)
    const target = [...set].at(-1);
    for (const cmd of claimed) {
      try {
        target.write('event: command\ndata: ' + JSON.stringify(cmd) + '\n\n');
      } catch {
        // stream closed mid-write
      }
    }
  }

  async function enqueue({ machine_id, type, payload = {}, allowDraining = true } = {}) {
    if (!isValidMachineId(machine_id)) {
      throw Object.assign(new Error('invalid machine_id'), { code: 'BAD_VALUE' });
    }
    if (!ALLOWED_COMMAND_TYPES.includes(type)) {
      throw Object.assign(new Error('unsupported command type: ' + type), { code: 'BAD_VALUE' });
    }
    const machines = await listMachines(hubHome, { now, offlineAfterMs });
    const m = machines.find((x) => x.id === machine_id);
    if (!m) throw Object.assign(new Error('machine not found: ' + machine_id), { code: 'NOT_FOUND' });
    if (m.status === 'offline') {
      throw Object.assign(new Error('machine is offline: ' + m.name), { code: 'MACHINE_OFFLINE' });
    }
    if (!allowDraining && m.status === 'draining') {
      throw Object.assign(new Error('machine is draining: ' + m.name), { code: 'MACHINE_DRAINING' });
    }

    const cmd = {
      id: 'cmd_' + now() + '_' + crypto.randomBytes(4).toString('hex'),
      machine_id,
      type,
      payload,
      status: 'pending',
      created_at: new Date(now()).toISOString(),
      claimed_at: null,
      completed_at: null,
      result: null,
      error: null,
    };

    await withMachineLock(machine_id, async () => {
      const cmds = await readCommands(machine_id);
      cmds.push(cmd);
      await writeCommands(machine_id, cmds);
    });

    // Wake any connected SSE Bridge stream immediately
    await flushStream(machine_id);
    return cmd;
  }

  async function ack(machineId, commandId, { ok, result = null, error = null } = {}) {
    if (!isValidMachineId(machineId)) {
      throw Object.assign(new Error('invalid machine_id'), { code: 'BAD_VALUE' });
    }
    const updated = await withMachineLock(machineId, async () => {
      const cmds = await readCommands(machineId);
      const c = cmds.find((x) => x.id === commandId);
      if (!c) return null;
      c.status = ok ? 'succeeded' : 'failed';
      c.completed_at = new Date(now()).toISOString();
      // Keep commands.json compact: don't persist multi-MB fetch_file bodies on disk;
      // the full result is handed directly to the in-memory waiter (or ephemeral cache).
      if (c.type === 'fetch_file' && ok && result && typeof result.content === 'string') {
        c.result = {
          html: result.html === true,
          filename: result.filename ?? null,
          bytes: Buffer.byteLength(result.content, 'utf8'),
        };
      } else {
        c.result = result;
      }
      c.error = ok ? null : (typeof error === 'string' && error ? error : 'command failed');
      await writeCommands(machineId, cmds);
      return c;
    });
    if (!updated) throw Object.assign(new Error('command not found'), { code: 'NOT_FOUND' });
    const fullCommand = updated.type === 'fetch_file' && ok && result && typeof result.content === 'string'
      ? { ...updated, result }
      : updated;
    const w = waiters.get(commandId);
    if (w) {
      clearTimeout(w.timer);
      waiters.delete(commandId);
      w.resolve({ settled: true, command: fullCommand });
    } else if (fullCommand !== updated) {
      const timer = setTimeout(() => { ephemeralResults.delete(commandId); }, 60_000);
      if (typeof timer.unref === 'function') timer.unref();
      ephemeralResults.set(commandId, { result, timer });
    }
    return updated;
  }

  function waitFor(commandId, timeoutMs = 15_000) {
    return new Promise((resolve) => {
      const timer = setTimeout(() => {
        waiters.delete(commandId);
        resolve({ settled: false, command: null });
      }, timeoutMs);
      if (typeof timer.unref === 'function') timer.unref();
      waiters.set(commandId, { resolve, timer });
    });
  }

  async function enqueueAndWait(spec, { timeoutMs = 15_000 } = {}) {
    // Register waiter BEFORE enqueueing so fast acks are never missed — we do this by
    // checking after enqueue if it already settled, or waiting on the command id.
    const cmd = await enqueue(spec);
    // Check if already completed synchronously (unlikely, but safe)
    const existing = (await readCommands(cmd.machine_id)).find((x) => x.id === cmd.id);
    if (existing && (existing.status === 'succeeded' || existing.status === 'failed')) {
      const eph = ephemeralResults.get(cmd.id);
      if (eph) {
        clearTimeout(eph.timer);
        ephemeralResults.delete(cmd.id);
        return { settled: true, command: { ...existing, result: eph.result } };
      }
      return { settled: true, command: existing };
    }
    const res = await waitFor(cmd.id, timeoutMs);
    if (!res.settled) {
      const latest = (await readCommands(cmd.machine_id)).find((x) => x.id === cmd.id) || cmd;
      return { settled: false, command: latest };
    }
    return res;
  }

  function attachStream(machineId, res) {
    let set = streams.get(machineId);
    if (!set) { set = new Set(); streams.set(machineId, set); }
    set.add(res);
    flushStream(machineId).catch(() => {});
    return () => {
      set.delete(res);
      if (set.size === 0) streams.delete(machineId);
    };
  }

  async function listCommands({ machineId = null, limit = 50 } = {}) {
    const metas = await readAllMachineMetas(hubHome);
    const out = [];
    for (const meta of metas) {
      if (machineId && meta.id !== machineId) continue;
      const cmds = await readCommands(meta.id);
      out.push(...cmds);
    }
    out.sort((a, b) => (Date.parse(b.created_at || '') || 0) - (Date.parse(a.created_at || '') || 0));
    return out.slice(0, limit);
  }

  function closeAll() {
    for (const set of streams.values()) {
      for (const res of set) {
        try { res.end(); } catch { /* ignore */ }
      }
    }
    streams.clear();
    for (const w of waiters.values()) {
      clearTimeout(w.timer);
      w.resolve({ settled: false, command: null });
    }
    waiters.clear();
    for (const eph of ephemeralResults.values()) {
      clearTimeout(eph.timer);
    }
    ephemeralResults.clear();
  }

  return { enqueue, enqueueAndWait, claimPending, ack, attachStream, listCommands, closeAll };
}

/**
 * Phase 3: Prepare a cross-Mac mission transfer with ownership lease fencing.
 * Records the new owner in transfers.json, removes the stale mirror file on the old owner,
 * and returns the import_mission command spec to enqueue on the target Mac.
 */
export async function prepareMissionTransfer(hubHome, { slug, id, toMachineId, fromMachineId = null } = {}, { now = Date.now, offlineAfterMs = DEFAULT_OFFLINE_AFTER_MS } = {}) {
  if (!SEG_RE.test(String(slug || '')) || !SEG_RE.test(String(id || ''))) {
    throw Object.assign(new Error('invalid mission slug or id'), { code: 'BAD_VALUE' });
  }
  if (!isValidMachineId(toMachineId)) {
    throw Object.assign(new Error('invalid to_machine_id'), { code: 'BAD_VALUE' });
  }
  const nowMs = now();
  const machines = await listMachines(hubHome, { now: () => nowMs, offlineAfterMs });
  const target = machines.find((m) => m.id === toMachineId);
  if (!target) throw Object.assign(new Error('target machine not found: ' + toMachineId), { code: 'NOT_FOUND' });
  if (target.status === 'offline') throw Object.assign(new Error('target machine is offline: ' + target.name), { code: 'MACHINE_OFFLINE' });
  if (target.status === 'draining') throw Object.assign(new Error('target machine is draining: ' + target.name), { code: 'MACHINE_DRAINING' });

  const rel = path.join(slug, id + '.json');
  const hit = await resolveMachineFor(hubHome, fromMachineId, rel, { now: () => nowMs, offlineAfterMs });
  if (!hit) throw Object.assign(new Error('mission not found: ' + slug + '/' + id), { code: 'NOT_FOUND' });
  if (hit.view.id === toMachineId) {
    throw Object.assign(new Error('mission is already owned by ' + toMachineId), { code: 'BAD_VALUE' });
  }

  const mission = await readJson(path.join(hit.dir, rel));
  if (!mission || typeof mission !== 'object') {
    throw Object.assign(new Error('mission file unreadable'), { code: 'NOT_FOUND' });
  }

  const files = {};
  const orderRel = path.posix.join('files', slug, id, 'order.json');
  try {
    files[orderRel] = await fsp.readFile(path.join(hit.dir, orderRel), 'utf8');
  } catch {
    // optional
  }

  const key = slug + '/' + id;
  const transfers = await readTransfers(hubHome);
  const prevEpoch = Number(transfers[key]?.lease_epoch || 0);
  const transfer = {
    key,
    slug,
    id,
    owner_machine_id: toMachineId,
    from_machine_id: hit.view.id,
    transferred_at: new Date(nowMs).toISOString(),
    lease_epoch: prevEpoch + 1,
  };
  transfers[key] = transfer;
  await writeTransfers(hubHome, transfers);

  // Clean old mirror copy so Hub immediately reflects the transfer
  await fsp.rm(path.join(hit.dir, rel), { force: true }).catch(() => {});

  const branch = mission?.stages?.worktree?.branch || null;
  const base_branch = mission?.base_branch || null;

  return {
    transfer,
    commandSpec: {
      machine_id: toMachineId,
      type: 'import_mission',
      allowDraining: false,
      payload: {
        slug,
        id,
        from_machine_id: hit.view.id,
        lease_epoch: transfer.lease_epoch,
        mission,
        files,
        branch,
        base_branch,
      },
    },
  };
}

// --- Phase 4: Pending Fleet Queue & Pluggable Auto-Dispatch Scheduler ---

function machineHasRepo(machine, repo) {
  if (!repo || !Array.isArray(machine.repos) || machine.repos.length === 0) return true;
  const wantBase = path.basename(String(repo));
  return machine.repos.some((r) => {
    const name = typeof r === 'string' ? path.basename(r) : r?.name;
    const p = typeof r === 'string' ? r : r?.path;
    return p === repo || name === repo || name === wantBase;
  });
}

/**
 * Pure machine selector for auto-dispatch.
 * `machines`: enriched machine views with `{ id, name, status, active_missions, max_missions, repos }`.
 * Returns `{ machine, nextRrIndex }` or `{ machine: null, nextRrIndex }`.
 */
export function selectMachine(machines, item = {}, config = DEFAULT_SCHEDULER, { rrIndex = 0 } = {}) {
  const defaultMax = Number(config.default_max_missions || DEFAULT_SCHEDULER.default_max_missions) || 3;
  const eligible = (Array.isArray(machines) ? machines : []).filter((m) => {
    if (!m || m.status !== 'online') return false;
    const cap = typeof m.max_missions === 'number' && m.max_missions > 0 ? m.max_missions : defaultMax;
    const active = Number(m.active_missions || 0);
    if (active >= cap) return false;
    return machineHasRepo(m, item.repo);
  });
  if (!eligible.length) return { machine: null, nextRrIndex: rrIndex };

  const policy = SCHEDULER_POLICIES.includes(config.policy) ? config.policy : 'least_loaded';

  if (policy === 'prefer_machine' && config.preferred_machine_id) {
    const pref = eligible.find((m) => m.id === config.preferred_machine_id);
    if (pref) return { machine: pref, nextRrIndex: rrIndex };
  }

  if (policy === 'round_robin') {
    const sorted = [...eligible].sort((a, b) => String(a.id).localeCompare(String(b.id)));
    const idx = ((rrIndex % sorted.length) + sorted.length) % sorted.length;
    return { machine: sorted[idx], nextRrIndex: idx + 1 };
  }

  // Default: least_loaded (lowest active_missions, then lowest utilization ratio, then id)
  const sorted = [...eligible].sort((a, b) => {
    const aa = Number(a.active_missions || 0);
    const ab = Number(b.active_missions || 0);
    if (aa !== ab) return aa - ab;
    const ca = typeof a.max_missions === 'number' && a.max_missions > 0 ? a.max_missions : defaultMax;
    const cb = typeof b.max_missions === 'number' && b.max_missions > 0 ? b.max_missions : defaultMax;
    const ra = aa / ca;
    const rb = ab / cb;
    if (ra !== rb) return ra - rb;
    return String(a.id).localeCompare(String(b.id));
  });
  return { machine: sorted[0], nextRrIndex: rrIndex };
}

export function createFleetScheduler(hubHome, relay, { now = Date.now, offlineAfterMs = DEFAULT_OFFLINE_AFTER_MS, onChange = () => {} } = {}) {
  let queueLock = Promise.resolve();
  let rrIndex = 0;

  function withQueueLock(fn) {
    const next = queueLock.then(fn, fn);
    queueLock = next.catch(() => {});
    return next;
  }

  async function readQueue() {
    const arr = await readJson(path.join(hubHome, QUEUE_FILE));
    return Array.isArray(arr) ? arr : [];
  }

  async function writeQueue(items) {
    const trimmed = items.length > MAX_STORED_QUEUE ? items.slice(-MAX_STORED_QUEUE) : items;
    await writeAtomicText(path.join(hubHome, QUEUE_FILE), JSON.stringify(trimmed, null, 2) + '\n');
  }

  async function getConfig() {
    const raw = await readJson(path.join(hubHome, SCHEDULER_FILE));
    return { ...DEFAULT_SCHEDULER, ...(raw && typeof raw === 'object' ? raw : {}) };
  }

  async function updateConfig(patch = {}) {
    const cur = await getConfig();
    const next = { ...cur };
    if ('enabled' in patch) {
      if (typeof patch.enabled !== 'boolean') throw Object.assign(new Error('enabled must be boolean'), { code: 'BAD_VALUE' });
      next.enabled = patch.enabled;
    }
    if ('policy' in patch) {
      if (!SCHEDULER_POLICIES.includes(patch.policy)) {
        throw Object.assign(new Error('policy must be one of: ' + SCHEDULER_POLICIES.join(', ')), { code: 'BAD_VALUE' });
      }
      next.policy = patch.policy;
    }
    if ('default_max_missions' in patch) {
      const n = Number(patch.default_max_missions);
      if (!Number.isInteger(n) || n < 1 || n > 50) {
        throw Object.assign(new Error('default_max_missions must be an integer 1..50'), { code: 'BAD_VALUE' });
      }
      next.default_max_missions = n;
    }
    if ('preferred_machine_id' in patch) {
      if (patch.preferred_machine_id === null || patch.preferred_machine_id === '') {
        next.preferred_machine_id = null;
      } else if (isValidMachineId(patch.preferred_machine_id)) {
        next.preferred_machine_id = patch.preferred_machine_id;
      } else {
        throw Object.assign(new Error('invalid preferred_machine_id'), { code: 'BAD_VALUE' });
      }
    }
    await writeAtomicText(path.join(hubHome, SCHEDULER_FILE), JSON.stringify(next, null, 2) + '\n');
    onChange();
    return next;
  }

  async function listQueue({ includeClosed = false } = {}) {
    const items = await readQueue();
    const filtered = includeClosed ? items : items.filter((x) => x.status === 'queued' || x.status === 'dispatching');
    return filtered.sort((a, b) => (Number(b.priority || 0) - Number(a.priority || 0)) || ((Date.parse(a.created_at || '') || 0) - (Date.parse(b.created_at || '') || 0)));
  }

  async function enqueueItem(spec = {}) {
    const ticket = typeof spec.ticket === 'string' ? spec.ticket.trim() : '';
    const group_name = typeof spec.group_name === 'string' ? spec.group_name.trim() : '';
    const prompt = typeof spec.prompt === 'string' ? spec.prompt.trim() : '';
    const repo = typeof spec.repo === 'string' ? spec.repo.trim() : '';
    const base_branch = typeof spec.base_branch === 'string' ? spec.base_branch.trim() : '';
    const autopilot = spec.autopilot === true;
    const mode = ['normal', 'plan', 'brainstorm'].includes(spec.mode) ? spec.mode : 'normal';
    const priority = Number.isFinite(Number(spec.priority)) ? Number(spec.priority) : 0;
    if (!ticket && !prompt) throw Object.assign(new Error('ticket_or_prompt_required'), { code: 'BAD_VALUE' });
    if (!repo) throw Object.assign(new Error('repo_required'), { code: 'BAD_VALUE' });

    const item = {
      id: 'q_' + now() + '_' + crypto.randomBytes(4).toString('hex'),
      ticket,
      ...(group_name ? { group_name } : {}),
      prompt,
      repo,
      base_branch,
      autopilot,
      ...(spec.live_cases === true ? { live_cases: true } : {}),
      mode,
      priority,
      status: 'queued',
      assigned_machine_id: null,
      command_id: null,
      message_id: null,
      error: null,
      created_at: new Date(now()).toISOString(),
      updated_at: new Date(now()).toISOString(),
    };

    await withQueueLock(async () => {
      const items = await readQueue();
      items.push(item);
      await writeQueue(items);
    });
    onChange();
    return item;
  }

  async function cancelItem(id) {
    return withQueueLock(async () => {
      const items = await readQueue();
      const it = items.find((x) => x.id === id);
      if (!it) throw Object.assign(new Error('queue item not found'), { code: 'NOT_FOUND' });
      if (it.status !== 'queued') throw Object.assign(new Error('only queued items can be cancelled'), { code: 'CONFLICT' });
      it.status = 'cancelled';
      it.updated_at = new Date(now()).toISOString();
      await writeQueue(items);
      onChange();
      return it;
    });
  }

  async function dispatchOne(itemId, targetMachineId, { wait = true, timeoutMs = 15_000 } = {}) {
    // Claim queued -> dispatching under lock
    const claimed = await withQueueLock(async () => {
      const items = await readQueue();
      const it = items.find((x) => x.id === itemId);
      if (!it) throw Object.assign(new Error('queue item not found'), { code: 'NOT_FOUND' });
      if (it.status !== 'queued') throw Object.assign(new Error('queue item is not queued'), { code: 'CONFLICT' });
      it.status = 'dispatching';
      it.assigned_machine_id = targetMachineId;
      it.updated_at = new Date(now()).toISOString();
      await writeQueue(items);
      return { ...it };
    });

    const spec = {
      machine_id: targetMachineId,
      type: 'dispatch_mission',
      allowDraining: false,
      payload: {
        ticket: claimed.ticket,
        ...(claimed.group_name ? { group_name: claimed.group_name } : {}),
        prompt: claimed.prompt,
        repo: claimed.repo,
        base_branch: claimed.base_branch,
        start_at: null,
        autopilot: claimed.autopilot,
        live_cases: claimed.live_cases === true,
        mode: claimed.mode,
      },
    };

    try {
      let cmd;
      let settled = false;
      if (wait) {
        const res = await relay.enqueueAndWait(spec, { timeoutMs });
        settled = res.settled;
        cmd = res.command;
      } else {
        cmd = await relay.enqueue(spec);
      }

      const finalItem = await withQueueLock(async () => {
        const items = await readQueue();
        const it = items.find((x) => x.id === itemId);
        if (!it) return claimed;
        it.command_id = cmd.id;
        it.updated_at = new Date(now()).toISOString();
        if (!wait || !settled || cmd.status === 'succeeded') {
          it.status = 'dispatched';
          it.message_id = cmd.result?.message_id || null;
          it.error = null;
          // a bridge from before this choice sends the work without it, and does not send the choice back
          if (it.live_cases && settled && cmd.result?.live_cases !== true) it.live_cases_lost = true;
        } else {
          it.status = 'failed';
          it.error = cmd.error || 'dispatch_failed';
        }
        await writeQueue(items);
        return it;
      });
      onChange();
      return { item: finalItem, command: cmd, settled };
    } catch (err) {
      // Revert to queued if target machine was offline/draining; otherwise mark failed
      await withQueueLock(async () => {
        const items = await readQueue();
        const it = items.find((x) => x.id === itemId);
        if (!it) return;
        it.updated_at = new Date(now()).toISOString();
        if (err?.code === 'MACHINE_OFFLINE' || err?.code === 'MACHINE_DRAINING') {
          it.status = 'queued';
          it.assigned_machine_id = null;
        } else {
          it.status = 'failed';
          it.error = String(err?.message || err);
        }
        await writeQueue(items);
      });
      onChange();
      throw err;
    }
  }

  async function assignItem(id, { machineId = null, wait = true, timeoutMs = 15_000 } = {}) {
    let targetId = machineId;
    if (!targetId) {
      const ov = await hubOverview(hubHome, { now, offlineAfterMs });
      const items = await readQueue();
      const it = items.find((x) => x.id === id);
      if (!it) throw Object.assign(new Error('queue item not found'), { code: 'NOT_FOUND' });
      const cfg = await getConfig();
      const pick = selectMachine(ov.machines, it, cfg, { rrIndex });
      if (!pick.machine) throw Object.assign(new Error('no eligible online machine with capacity'), { code: 'NO_CAPACITY' });
      rrIndex = pick.nextRrIndex;
      targetId = pick.machine.id;
    }
    return dispatchOne(id, targetId, { wait, timeoutMs });
  }

  let sweeping = false;
  async function runAutoDispatch({ force = false, wait = false } = {}) {
    if (sweeping) return { dispatched: [], skipped: true };
    const cfg = await getConfig();
    if (!force && !cfg.enabled) return { dispatched: [], enabled: false };
    sweeping = true;
    const dispatched = [];
    try {
      const queued = (await listQueue({ includeClosed: false })).filter((x) => x.status === 'queued');
      if (!queued.length) return { dispatched, enabled: cfg.enabled };
      const ov = await hubOverview(hubHome, { now, offlineAfterMs });
      // Clone machine loads so multiple items in one sweep respect capacity
      const machines = ov.machines.map((m) => ({ ...m }));
      for (const item of queued) {
        const pick = selectMachine(machines, item, cfg, { rrIndex });
        if (!pick.machine) continue;
        rrIndex = pick.nextRrIndex;
        pick.machine.active_missions = Number(pick.machine.active_missions || 0) + 1;
        try {
          const res = await dispatchOne(item.id, pick.machine.id, { wait });
          dispatched.push({ queue_id: item.id, machine_id: pick.machine.id, command_id: res.command.id, status: res.item.status });
        } catch {
          // revert virtual load bump on error
          pick.machine.active_missions = Math.max(0, Number(pick.machine.active_missions || 1) - 1);
        }
      }
      return { dispatched, enabled: cfg.enabled };
    } finally {
      sweeping = false;
    }
  }

  return { getConfig, updateConfig, listQueue, enqueueItem, cancelItem, assignItem, runAutoDispatch };
}
