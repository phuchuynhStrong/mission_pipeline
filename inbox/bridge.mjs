// Mac Bridge daemon: syncs local ~/.claude/pipeline + heartbeats to a central Fleet Hub,
// and executes remote commands (answer escalations, manual dispatch, retry, autopilot, etc.).
// Pure Node 24 built-ins only.
// Run: HUB_URL=https://hub.example.com HUB_BRIDGE_TOKEN=... node inbox/bridge.mjs
import { execFile } from 'node:child_process';
import crypto from 'node:crypto';
import fs from 'node:fs';
import fsp from 'node:fs/promises';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

import { isValidMachineId, isValidSyncRelPath } from './lib/hub.mjs';
import { defaultWorkerList, clearNotice, resumeWatchdog } from './lib/overview.mjs';
import { getItem, listItems, claimAnswer, recordDelivery, closeItem, appendDiscuss, recordDiscussDelivery } from './lib/items.mjs';
import { deliver, deliverDiscuss, resolveSenderTerminal } from './lib/deliver.mjs';
import { createDiscussReplyPoller, DEFAULT_DISCUSS_POLL_MS } from './lib/discuss_replies.mjs';
import { startSideChat, resetSideChat } from './lib/side_chat.mjs';
import { createSchedule, launchBody, sendOutsideAsk, defaultRepoList } from './lib/schedules.mjs';
import { writeProvider, restartCoordinator } from './lib/provider.mjs';
import {
  missionDetail, appendMissionMessage, recordMissionMessageDelivery, missionMessageBody,
} from './lib/mission.mjs';
import {
  appendCoordinatorUserMessage, recordCoordinatorMessageDelivery, coordinatorMessageBody,
} from './lib/coordinator_chat.mjs';
import { epicDetail } from './lib/epic.mjs';
import { fetchLinearIssue, fetchLinearList, fetchLinearSearch } from './lib/linear.mjs';
import { parseGuidedReview, verifyGuidedReviewCoverage } from './lib/guided_review.mjs';

const DEFAULT_HEARTBEAT_MS = 15_000;
const DEFAULT_DEBOUNCE_MS = 500;
const STREAM_RECONNECT_MS = 2_000;
const MAX_FETCH_FILE_BYTES = 2 * 1024 * 1024;
const TERMINAL = new Set(['done', 'aborted']);
const PLUGIN_ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const IMAGE_MIME = {
  '.png': 'image/png',
  '.jpg': 'image/jpeg',
  '.jpeg': 'image/jpeg',
  '.webp': 'image/webp',
  '.gif': 'image/gif',
  '.svg': 'image/svg+xml',
};

function imageMimeFor(filePath) {
  const ext = path.extname(String(filePath || '')).toLowerCase();
  return IMAGE_MIME[ext] || null;
}

function artifactKindFor(filePath) {
  const s = String(filePath || '');
  if (/\.html?$/i.test(s)) return 'html';
  if (imageMimeFor(s)) return 'image';
  if (/guided_review\.json$/i.test(s)) return 'guided_review';
  if (/\.(diff|patch)$/i.test(s)) return 'diff';
  if (/\.md$/i.test(s)) return 'markdown';
  if (/\.json$/i.test(s)) return 'json';
  return 'text';
}

function sha256Hex(buf) {
  return crypto.createHash('sha256').update(buf).digest('hex');
}

async function readSnapshotSafe(home, item) {
  const snap = item?.detail_snapshot;
  if (!snap || typeof snap !== 'object' || typeof snap.file !== 'string' || !snap.file) return null;
  if (snap.file.includes('/') || snap.file.includes('\\') || snap.file.includes('..')) return null;
  const escDir = await realOrNull(path.join(home, 'escalations'));
  if (!escDir) return null;
  const snapReal = await realOrNull(path.join(escDir, snap.file));
  if (!snapReal || !isInside(snapReal, escDir)) return null;
  try {
    const st = await fsp.stat(snapReal);
    if (!st.isFile() || st.size > MAX_FETCH_FILE_BYTES) return null;
    const data = await fsp.readFile(snapReal);
    return { data, sha256: typeof snap.sha256 === 'string' ? snap.sha256 : sha256Hex(data), captured_at: snap.captured_at ?? null };
  } catch {
    return null;
  }
}

async function resolveDiffForGuidedReview(review, reviewDir, roots) {
  const candidates = [];
  if (review.diff_path) {
    candidates.push(path.isAbsolute(review.diff_path) ? review.diff_path : path.resolve(reviewDir, review.diff_path));
  } else if (reviewDir) {
    for (const name of ['changes.diff', 'review.diff', 'precheck-fixes.diff', 'diff.patch']) {
      candidates.push(path.join(reviewDir, name));
    }
    try {
      const names = (await fsp.readdir(reviewDir)).sort();
      for (const n of names) {
        if (/\.(diff|patch)$/i.test(n)) candidates.push(path.join(reviewDir, n));
      }
    } catch {
      // ignore
    }
  }
  const seen = new Set();
  for (const c of candidates) {
    if (seen.has(c)) continue;
    seen.add(c);
    const real = await realOrNull(c);
    if (!real) continue;
    if (!roots.some((r) => isInside(real, r))) {
      if (review.diff_path && c === (path.isAbsolute(review.diff_path) ? review.diff_path : path.resolve(reviewDir, review.diff_path))) {
        return { forbidden: true };
      }
      continue;
    }
    try {
      const st = await fsp.stat(real);
      if (!st.isFile() || st.size > MAX_FETCH_FILE_BYTES) continue;
      const text = await fsp.readFile(real, 'utf8');
      return { found: true, diff_path: real, text };
    } catch {
      continue;
    }
  }
  return { found: false, diff_path: null, text: '' };
}

function isInside(child, parent) {
  const rel = path.relative(parent, child);
  return rel === '' || (!rel.startsWith('..') && !path.isAbsolute(rel));
}

async function realOrNull(p) {
  try {
    return await fsp.realpath(p);
  } catch {
    return null;
  }
}

async function allowedMissionRoots(home, slug, mid) {
  const homedir = os.homedir();
  const roots = [
    path.join(home, 'files'),
    path.join(homedir, 'brain'),
    path.join(homedir, 'orca', 'workspaces', 'a-tester', 'runs'),
    path.join(homedir, 'orca', 'WB_AI_DevCheck', 'runs'),
  ];
  const safe = (s) => typeof s === 'string' && /^[A-Za-z0-9][A-Za-z0-9_.-]*$/.test(s) && !s.includes('..');
  if (safe(slug) && safe(mid)) {
    try {
      const m = JSON.parse(await fsp.readFile(path.join(home, slug, mid + '.json'), 'utf8'));
      const wt = m?.stages?.worktree?.path;
      const repo = m?.repo;
      const precheckPath = m?.stages?.precheck?.path;
      if (typeof wt === 'string' && wt) {
        const realWt = await realOrNull(wt);
        const realWs = await realOrNull(path.join(homedir, 'orca', 'workspaces'));
        if (realWt && realWs && isInside(realWt, realWs) && realWt !== realWs) roots.push(realWt);
      }
      if (typeof repo === 'string' && repo) {
        const realRepo = await realOrNull(repo);
        if (realRepo) roots.push(realRepo);
      }
      if (typeof precheckPath === 'string' && precheckPath) {
        const realPre = await realOrNull(path.dirname(precheckPath));
        const realOrca = await realOrNull(path.join(homedir, 'orca'));
        if (realPre && realOrca && isInside(realPre, realOrca) && realPre !== realOrca) roots.push(realPre);
      }
    } catch {
      // no mission file
    }
  }
  const out = [];
  for (const r of roots) {
    const real = await realOrNull(r);
    if (real) out.push(real);
  }
  return out;
}

export async function loadBridgeConfig(home = defaultHome()) {
  try {
    const raw = JSON.parse(await fsp.readFile(path.join(home, 'bridge-config.json'), 'utf8'));
    return raw && typeof raw === 'object' && !Array.isArray(raw) ? raw : {};
  } catch {
    return {};
  }
}

async function writeAtomicText(file, text) {
  await fsp.mkdir(path.dirname(file), { recursive: true });
  const tmp = file + '.tmp-' + process.pid + '-' + crypto.randomBytes(4).toString('hex');
  try {
    await fsp.writeFile(tmp, text, { encoding: 'utf8', flag: 'wx' });
    await fsp.rename(tmp, file);
  } catch (err) {
    await fsp.rm(tmp, { force: true });
    throw err;
  }
}

function defaultGitFetch(repoPath, branch) {
  return new Promise((resolve) => {
    execFile('git', ['-C', repoPath, 'fetch', 'origin', branch], { timeout: 30_000 }, (err) => {
      resolve(!err);
    });
  });
}

function defaultCheckpointRun(slug, id, home) {
  const script = path.join(PLUGIN_ROOT, 'scripts', 'mission_ops.py');
  return new Promise((resolve) => {
    execFile('python3', ['-I', script, 'checkpoint', slug, id], {
      timeout: 60_000,
      env: { ...process.env, PIPELINE_HOME: home },
    }, (err, stdout, stderr) => {
      if (err) return resolve({ slug, id, ok: false, error: (stderr || err.message || '').trim() });
      try {
        resolve({ slug, id, ok: true, ...JSON.parse(stdout) });
      } catch {
        resolve({ slug, id, ok: true });
      }
    });
  });
}

export function sanitizeMachineId(raw) {
  const s = String(raw || 'mac')
    .trim()
    .replace(/\.local$/i, '')
    .replace(/[^A-Za-z0-9_.-]+/g, '-')
    .replace(/^[^A-Za-z0-9]+/, '')
    .slice(0, 64);
  return isValidMachineId(s) ? s : 'mac';
}

function defaultHome() {
  return process.env.PIPELINE_HOME || path.join(os.homedir(), '.claude', 'pipeline');
}

function toPosixRel(rel) {
  return String(rel || '').split(path.sep).join('/');
}

/** Collect all syncable pipeline files under `home`, plus open mission run IDs. */
export async function collectSnapshot(home) {
  const files = {};
  const runIds = new Set();
  let coordinatorRunId = null;

  async function walk(dir, prefix = '') {
    let entries;
    try {
      entries = await fsp.readdir(dir, { withFileTypes: true });
    } catch {
      return;
    }
    for (const e of entries) {
      if (e.name.startsWith('.') || e.name.endsWith('.lock') || e.name.includes('.tmp-')) continue;
      if (e.name === 'inbox-token' || e.name === 'bridge-token' || e.name === 'bridge-config.json' || e.name === 'ota-config.json') continue;
      const rel = prefix ? prefix + '/' + e.name : e.name;
      const full = path.join(dir, e.name);
      if (e.isDirectory()) {
        if (rel.split('/').length < 4) await walk(full, rel);
      } else if (e.isFile() && isValidSyncRelPath(rel)) {
        try {
          const text = await fsp.readFile(full, 'utf8');
          files[rel] = text;
          if (rel === 'coordinator.json') {
            try {
              const c = JSON.parse(text);
              if (typeof c?.run_id === 'string' && c.run_id) coordinatorRunId = c.run_id;
            } catch {
              // ignore bad json
            }
          } else if (rel.endsWith('.json') && rel.split('/').length === 2 &&
            !rel.startsWith('escalations/') && !rel.startsWith('schedules/') && !rel.startsWith('proposals/')) {
            try {
              const m = JSON.parse(text);
              if (m && typeof m.run_id === 'string' && m.run_id && !TERMINAL.has(m.stage)) {
                runIds.add(m.run_id);
              }
            } catch {
              // ignore bad json
            }
          }
        } catch {
          // file vanished mid-read
        }
      }
    }
  }

  await walk(home);
  if (coordinatorRunId) runIds.add(coordinatorRunId);
  return { files, runIds: [...runIds], coordinatorRunId };
}

async function collectWorkers(runIds, workerList) {
  const out = {};
  if (!workerList || !runIds.length) return out;
  await Promise.all(runIds.map(async (runId) => {
    try {
      const list = await workerList(runId);
      if (Array.isArray(list)) out[runId] = list;
    } catch {
      // best-effort: Orca may not be running
    }
  }));
  return out;
}

function isPidAlive(pid) {
  if (!Number.isInteger(pid) || pid <= 0) return false;
  try {
    process.kill(pid, 0);
    return true;
  } catch (err) {
    return err?.code === 'EPERM';
  }
}

/**
 * Acquire a per-machine PID lock file (`bridge-<machineId>.lock`) under `home`.
 * Refuses to start (throws code `BRIDGE_ALREADY_RUNNING`) when another live bridge
 * owns the lock, and reclaims stale locks left by dead PIDs.
 */
export async function acquireBridgeLock(home, machineId) {
  await fsp.mkdir(home, { recursive: true });
  const lockFile = path.join(home, 'bridge-' + machineId + '.lock');
  const instanceId = crypto.randomBytes(6).toString('hex');
  const payload = JSON.stringify({
    pid: process.pid,
    instance_id: instanceId,
    machine_id: machineId,
    started_at: new Date().toISOString(),
  }) + '\n';

  for (let attempt = 0; attempt < 3; attempt++) {
    try {
      const fh = await fsp.open(lockFile, 'wx');
      await fh.writeFile(payload, 'utf8');
      await fh.close();
      let released = false;
      return function release() {
        if (released) return;
        released = true;
        try {
          const cur = JSON.parse(fs.readFileSync(lockFile, 'utf8'));
          if (cur && cur.instance_id === instanceId) {
            fs.unlinkSync(lockFile);
          }
        } catch {
          // already gone or unreadable
        }
      };
    } catch (err) {
      if (err.code !== 'EEXIST') throw err;
    }

    let existing = null;
    try {
      existing = JSON.parse(await fsp.readFile(lockFile, 'utf8'));
    } catch (readErr) {
      if (readErr.code === 'ENOENT') continue;
    }

    if (existing && isPidAlive(existing.pid)) {
      const busy = new Error(`Bridge for machine "${machineId}" is already running (pid ${existing.pid})`);
      busy.code = 'BRIDGE_ALREADY_RUNNING';
      busy.pid = existing.pid;
      busy.lockFile = lockFile;
      throw busy;
    }

    const moved = lockFile + '.stale-' + process.pid + '-' + crypto.randomBytes(4).toString('hex');
    try {
      await fsp.rename(lockFile, moved);
    } catch (renErr) {
      if (renErr.code === 'ENOENT') continue;
      throw renErr;
    }
    await fsp.rm(moved, { force: true });
  }

  const busy = new Error(`Bridge for machine "${machineId}" lock contention (${lockFile})`);
  busy.code = 'BRIDGE_ALREADY_RUNNING';
  busy.lockFile = lockFile;
  throw busy;
}

export function createBridge({
  hubUrl,
  bridgeToken,
  machineId = sanitizeMachineId(process.env.MACHINE_ID || os.hostname()),
  machineName = process.env.MACHINE_NAME || os.hostname(),
  home = defaultHome(),
  heartbeatMs = Number(process.env.BRIDGE_HEARTBEAT_MS || DEFAULT_HEARTBEAT_MS),
  debounceMs = Number(process.env.BRIDGE_DEBOUNCE_MS || DEFAULT_DEBOUNCE_MS),
  discussPollMs = Number(process.env.DISCUSS_REPLY_POLL_MS || DEFAULT_DISCUSS_POLL_MS),
  maxMissions = process.env.BRIDGE_MAX_MISSIONS ? Number(process.env.BRIDGE_MAX_MISSIONS) : null,
  repos = null,
  repoList = defaultRepoList,
  workerList = defaultWorkerList,
  deliverRun = null,
  discussReplyRun = null,
  resolveSender = null,
  linearRun = null,
  gitFetchRun = defaultGitFetch,
  checkpointRun = defaultCheckpointRun,
  fetchImpl = globalThis.fetch,
  enableCommandStream = true,
  singleInstance = true,
  log = () => {},
} = {}) {
  if (!hubUrl) throw new Error('hubUrl is required');
  if (!bridgeToken) throw new Error('bridgeToken is required');
  if (!isValidMachineId(machineId)) throw new Error('invalid machineId: ' + machineId);

  const baseUrl = String(hubUrl).replace(/\/+$/, '');
  const resolvedHome = path.resolve(home);
  const deliverOpts = deliverRun ? { run: deliverRun } : {};
  const linearOpts = linearRun ? { run: linearRun } : {};

  async function getDeliverOpts() {
    if (process.env.ORCA_TERMINAL_HANDLE && process.env.ORCA_TERMINAL_HANDLE.trim()) {
      return deliverOpts;
    }
    if (resolveSender) {
      const from = await resolveSender();
      return from ? { ...deliverOpts, from } : deliverOpts;
    }
    if (deliverRun) return deliverOpts;
    const from = await resolveSenderTerminal({ home: resolvedHome });
    return from ? { ...deliverOpts, from } : deliverOpts;
  }
  let needsFullSync = true;
  let statusHint = 'online';
  let lastRunIds = [];
  let lastCoordinatorRunId = null;
  let cachedRepos = Array.isArray(repos) ? repos : [];
  let stopped = false;
  let watcher = null;
  let hbTimer = null;
  let debounceTimer = null;
  let streamAbort = null;
  let streamReconnectTimer = null;
  let releaseLock = null;
  const pendingPaths = new Set();
  const seenCommands = new Set();

  const replyRun = discussReplyRun || (deliverRun ? null : undefined);
  const discussPoller = replyRun === null ? null : createDiscussReplyPoller({
    home: resolvedHome,
    senderHandle: (process.env.ORCA_TERMINAL_HANDLE || '').trim() || null,
    ...(replyRun ? { run: replyRun } : {}),
    intervalMs: discussPollMs,
    onUpdated: async (updatedIds, res) => {
      const rels = [
        ...updatedIds.map((id) => 'escalations/' + id + '.json'),
        ...((res && Array.isArray(res.updatedMissions)) ? res.updatedMissions : []),
        ...(res?.updatedCoordinatorChat ? ['coordinator-chat.json'] : []),
      ];
      if (rels.length) await syncDelta(rels).catch(() => {});
    },
    log,
  });

  async function refreshRepos() {
    if (Array.isArray(repos)) return cachedRepos;
    if (!repoList) return cachedRepos;
    try {
      const list = await repoList();
      if (Array.isArray(list)) cachedRepos = list;
    } catch {
      // best-effort
    }
    return cachedRepos;
  }

  function resolveLocalRepoPath(requestedRepo) {
    if (!requestedRepo) return requestedRepo;
    const reqBase = path.basename(requestedRepo);
    for (const r of cachedRepos) {
      const name = typeof r === 'string' ? path.basename(r) : r?.name;
      const p = typeof r === 'string' ? r : r?.path;
      if (p === requestedRepo || name === requestedRepo || name === reqBase) return p || requestedRepo;
    }
    return requestedRepo;
  }

  async function postJson(endpoint, body) {
    const res = await fetchImpl(baseUrl + endpoint, {
      method: 'POST',
      headers: {
        'content-type': 'application/json',
        authorization: 'Bearer ' + bridgeToken,
      },
      body: JSON.stringify(body),
    });
    const text = await res.text();
    let parsed = null;
    try {
      parsed = JSON.parse(text);
    } catch {
      // non-json error
    }
    if (!res.ok) {
      const msg = parsed?.error || text.slice(0, 200) || ('HTTP ' + res.status);
      throw new Error(endpoint + ' failed (' + res.status + '): ' + msg);
    }
    return parsed;
  }

  function baseMeta() {
    return {
      machine_id: machineId,
      name: machineName,
      hostname: os.hostname(),
      platform: process.platform,
      max_missions: maxMissions,
      repos: cachedRepos,
      coordinator_run_id: lastCoordinatorRunId,
      status_hint: statusHint,
    };
  }

  async function applyRevocations(revoked) {
    if (!Array.isArray(revoked) || !revoked.length) return;
    for (const r of revoked) {
      if (!r || !r.slug || !r.id) continue;
      const rel = r.slug + '/' + r.id + '.json';
      if (!isValidSyncRelPath(rel)) continue;
      const full = path.join(resolvedHome, rel);
      try {
        const m = JSON.parse(await fsp.readFile(full, 'utf8'));
        if (!m || typeof m !== 'object') continue;
        if (m.stage === 'aborted' && m.transferred_to === r.owner_machine_id) continue;
        const at = new Date().toISOString();
        m.stage = 'aborted';
        m.transferred_to = r.owner_machine_id;
        m.note = 'Transferred to ' + r.owner_machine_id;
        m.updated = at;
        m.attention = null;
        if (!Array.isArray(m.events)) m.events = [];
        m.events.push({ at, text: 'Ownership fenced: transferred to ' + r.owner_machine_id });
        await writeAtomicText(full, JSON.stringify(m, null, 2) + '\n');
        log('fenced revoked mission ' + r.key + ' -> owned by ' + r.owner_machine_id);
      } catch {
        // file not present locally
      }
    }
  }

  async function syncFull() {
    await refreshRepos();
    const snap = await collectSnapshot(resolvedHome);
    lastRunIds = snap.runIds;
    lastCoordinatorRunId = snap.coordinatorRunId;
    const workers = await collectWorkers(snap.runIds, workerList);
    const out = await postJson('/api/fleet/sync', {
      ...baseMeta(),
      full: true,
      files: snap.files,
      workers,
    });
    needsFullSync = false;
    await applyRevocations(out?.revoked_missions);
    log('full sync ok: written=' + out.written + ' deleted=' + out.deleted);
    return out;
  }

  async function syncDelta(relPaths) {
    if (needsFullSync) return syncFull();
    const files = {};
    const deletes = [];
    for (const raw of relPaths) {
      const rel = toPosixRel(raw);
      if (!isValidSyncRelPath(rel)) continue;
      const full = path.join(resolvedHome, rel);
      try {
        files[rel] = await fsp.readFile(full, 'utf8');
      } catch (err) {
        if (err.code === 'ENOENT') deletes.push(rel);
      }
    }
    if (Object.keys(files).length === 0 && deletes.length === 0) return { ok: true, skipped: true };
    const workers = await collectWorkers(lastRunIds, workerList);
    try {
      const out = await postJson('/api/fleet/sync', {
        ...baseMeta(),
        full: false,
        files,
        deletes,
        workers,
      });
      await applyRevocations(out?.revoked_missions);
      log('delta sync ok: written=' + out.written + ' deleted=' + out.deleted);
      return out;
    } catch (err) {
      needsFullSync = true;
      throw err;
    }
  }

  async function executeCommand(cmd) {
    if (!cmd || !cmd.id || seenCommands.has(cmd.id)) return;
    seenCommands.add(cmd.id);
    if (seenCommands.size > 500) {
      const first = seenCommands.values().next().value;
      seenCommands.delete(first);
    }

    const prevHome = process.env.PIPELINE_HOME;
    process.env.PIPELINE_HOME = resolvedHome;
    let ok = false;
    let result = null;
    let error = null;

    try {
      const p = cmd.payload || {};
      if (cmd.type === 'answer_escalation') {
        const claim = await claimAnswer(p.id, p.text, { annotations: p.annotations });
        if (!claim.ok) {
          error = claim.reason;
          result = { statusCode: claim.reason === 'not_found' ? 404 : 409, reason: claim.reason, item: await getItem(p.id) };
        } else {
          const del = await deliver(claim.item, await getDeliverOpts());
          const item = await recordDelivery(p.id, del);
          await syncDelta(['escalations/' + p.id + '.json']).catch(() => {});
          ok = true;
          result = { item };
        }
      } else if (cmd.type === 'discuss_escalation') {
        const app = await appendDiscuss(p.id, p.text, { annotations: p.annotations });
        if (!app.ok) {
          error = app.reason;
          result = { statusCode: app.reason === 'not_found' ? 404 : 409, reason: app.reason, item: app.item || await getItem(p.id) };
        } else {
          const dOpts = await getDeliverOpts();
          const del = await deliverDiscuss(app.item, p.text, { ...dOpts, annotations: p.annotations });
          const sender = dOpts.from || (process.env.ORCA_TERMINAL_HANDLE || '').trim() || null;
          const item = await recordDiscussDelivery(p.id, app.message.id, { ...del, sender_handle: sender });
          await syncDelta(['escalations/' + p.id + '.json']).catch(() => {});
          ok = true;
          result = { item, message: app.message };
        }
      } else if (cmd.type === 'side_chat') {
        const r = await startSideChat(p.id, p.text, {
          provider: p.provider || '',
          onDone: (sid) => syncDelta(['escalations/' + sid + '.json']).catch(() => {}),
        });
        await syncDelta(['escalations/' + p.id + '.json']).catch(() => {});
        if (!r.ok) { error = r.reason; result = { statusCode: r.reason === 'not_found' ? 404 : 409, reason: r.reason }; }
        else { ok = true; result = { item: r.item, message: r.message }; }
      } else if (cmd.type === 'side_chat_reset') {
        const r = await resetSideChat(p.id);
        await syncDelta(['escalations/' + p.id + '.json']).catch(() => {});
        if (!r.ok) { error = r.reason; result = { statusCode: 409, reason: r.reason }; }
        else { ok = true; result = { item: r.item }; }
      } else if (cmd.type === 'close_escalation') {
        const item = await closeItem(p.id, p.reason || null, { onlyClaimable: true });
        await syncDelta(['escalations/' + p.id + '.json']).catch(() => {});
        ok = true;
        result = { item };
      } else if (cmd.type === 'dispatch_mission') {
        await refreshRepos();
        const localRepo = resolveLocalRepoPath(p.repo);
        if (p.start_at) {
          const schedule = await createSchedule({
            home: resolvedHome,
            ticket: p.ticket || '',
            prompt: p.prompt || '',
            repo: localRepo,
            base_branch: p.base_branch || '',
            start_at: p.start_at,
            autopilot: p.autopilot === true,
            live_cases: p.live_cases === true,
            mode: p.mode || 'normal',
            provider: p.provider || '',
          });
          await syncDelta(['schedules/' + schedule.id + '.json']).catch(() => {});
          ok = true;
          result = { mode: 'scheduled', schedule };
        } else {
          const label = p.group_name || p.ticket || String(p.prompt || '').slice(0, 40);
          const res = await sendOutsideAsk({
            home: resolvedHome,
            subject: 'Launch ' + label,
            body: launchBody({
              ticket: p.ticket || '',
              group_name: p.group_name || '',
              prompt: p.prompt || '',
              repo: localRepo,
              base_branch: p.base_branch || '',
              autopilot: p.autopilot === true,
              live_cases: p.live_cases === true,
              mode: p.mode || 'normal',
              provider: p.provider || '',
            }),
            ...(await getDeliverOpts()),
          });
          if (!res.ok) {
            error = res.error || 'launch_failed';
          } else {
            ok = true;
            result = { mode: 'now', message_id: res.message_id, ...(p.live_cases === true ? { live_cases: true } : {}) };
          }
        }
      } else if (cmd.type === 'set_provider') {
        const next = await writeProvider(p.provider, resolvedHome);
        if (p.restart_coordinator === true) {
          const rr = await restartCoordinator({ home: resolvedHome, provider: next.provider, force: p.force === true });
          ok = Boolean(rr.ok);
          result = { ...next, restart: rr };
          if (!ok) error = rr.error || 'restart_failed';
        } else {
          ok = true;
          result = next;
        }
      } else if (cmd.type === 'restart_coordinator') {
        const rr = await restartCoordinator({ home: resolvedHome, provider: p.provider || '', force: p.force === true });
        ok = Boolean(rr.ok);
        result = rr;
        if (!ok) error = rr.error || 'restart_failed';
      } else if (cmd.type === 'set_autopilot') {
        const flag = p.autopilot ? 'on' : 'off';
        const res = await sendOutsideAsk({
          home: resolvedHome,
          subject: `Autopilot ${flag} ${p.kind} ${p.id}`,
          body: `Set autopilot ${flag} for ${p.kind} ${p.slug}/${p.id}`,
          ...(await getDeliverOpts()),
        });
        if (!res.ok) error = res.error || 'autopilot_failed';
        else { ok = true; result = { message_id: res.message_id, autopilot: p.autopilot }; }
      } else if (cmd.type === 'regroup_epic') {
        const res = await sendOutsideAsk({
          home: resolvedHome,
          subject: `Regroup epic ${p.id}`,
          body: `Regroup epic ${p.slug}/${p.id} into chunks`,
          ...(await getDeliverOpts()),
        });
        if (!res.ok) error = res.error || 'regroup_failed';
        else { ok = true; result = { message_id: res.message_id }; }
      } else if (cmd.type === 'retry_mission') {
        const stage = p.stage || 'current';
        const res = await sendOutsideAsk({
          home: resolvedHome,
          subject: `Retry ${stage} for ${p.id}`,
          body: `Retry stage ${stage} for mission ${p.slug}/${p.id}.`,
          ...(await getDeliverOpts()),
        });
        if (!res.ok) error = res.error || 'retry_failed';
        else { ok = true; result = { message_id: res.message_id, stage }; }
      } else if (cmd.type === 'fix_mission') {
        const text = String(p.text || '').trim();
        if (!text) {
          error = 'feedback_required';
        } else {
          const res = await sendOutsideAsk({
            home: resolvedHome,
            subject: `Fix mission ${p.id}`,
            body: `Request fix for mission ${p.slug}/${p.id}\n\nFeedback:\n${text}`,
            ...(await getDeliverOpts()),
          });
          if (!res.ok) error = res.error || 'fix_failed';
          else { ok = true; result = { message_id: res.message_id }; }
        }
      } else if (cmd.type === 'message_mission') {
        const text = String(p.text || '').trim();
        const mode = p.mode === 'instruct' ? 'instruct' : 'ask';
        const app = await appendMissionMessage(p.slug, p.id, text, { home: resolvedHome, mode });
        if (!app.ok) {
          error = app.reason;
          result = { statusCode: app.reason === 'not_found' ? 404 : 409, reason: app.reason };
        } else {
          const dOpts = await getDeliverOpts();
          const res = await sendOutsideAsk({
            home: resolvedHome,
            subject: mode === 'instruct' ? `Message mission ${p.id}` : `Discuss mission ${p.id}`,
            body: missionMessageBody(p.slug, p.id, text, { mode, thread: app.mission.thread }),
            ...dOpts,
          });
          const sender = dOpts.from || (process.env.ORCA_TERMINAL_HANDLE || '').trim() || null;
          const updated = await recordMissionMessageDelivery(p.slug, p.id, app.message.id, {
            home: resolvedHome,
            ok: res.ok,
            message_id: res.message_id || null,
            error: res.error || null,
            sender_handle: sender,
          });
          await syncDelta([`${p.slug}/${p.id}.json`]).catch(() => {});
          if (!res.ok) {
            error = res.error || 'message_failed';
            result = { message: app.message, thread: updated?.thread || [], discussing: Boolean(updated?.discussing) };
          } else {
            ok = true;
            result = { message_id: res.message_id, message: app.message, thread: updated?.thread || [], discussing: Boolean(updated?.discussing) };
          }
        }
      } else if (cmd.type === 'message_coordinator') {
        const text = String(p.text || '').trim();
        const app = await appendCoordinatorUserMessage(text, { home: resolvedHome });
        if (!app.ok) {
          error = app.reason;
          result = { statusCode: 400, reason: app.reason };
        } else {
          const dOpts = await getDeliverOpts();
          const res = await sendOutsideAsk({
            home: resolvedHome,
            subject: 'Coordinator chat',
            body: coordinatorMessageBody(text, { thread: app.chat.thread }),
            ...dOpts,
          });
          const sender = dOpts.from || (process.env.ORCA_TERMINAL_HANDLE || '').trim() || null;
          const updated = await recordCoordinatorMessageDelivery(app.message.id, {
            home: resolvedHome,
            ok: res.ok,
            message_id: res.message_id || null,
            error: res.error || null,
            sender_handle: sender,
          });
          await syncDelta(['coordinator-chat.json']).catch(() => {});
          if (!res.ok) {
            error = res.error || 'message_failed';
            result = { message: app.message, chat: updated };
          } else {
            ok = true;
            result = { message_id: res.message_id, message: app.message, chat: updated };
          }
        }
      } else if (cmd.type === 'mission_action') {
        const action = String(p.action || '').trim();
        const reason = String(p.reason || '').trim();
        const method = ['squash', 'merge', 'rebase'].includes(p.method) ? p.method : 'merge';
        let subject = '';
        let bodyText = '';
        if (action === 'merge') {
          subject = `Merge PR for ${p.id}`;
          bodyText = `Merge PR for mission ${p.slug}/${p.id} (method: ${method}). User explicitly requested merge from dashboard.`;
        } else if (action === 'close') {
          subject = `Close mission ${p.id}`;
          bodyText = `Close mission ${p.slug}/${p.id}. Reason: ${reason || 'closed from dashboard'}`;
        } else if (action === 'abort') {
          subject = `Abort mission ${p.id}`;
          bodyText = `Abort mission ${p.slug}/${p.id}. Reason: ${reason || 'aborted from dashboard'}`;
        } else {
          error = 'bad_action';
        }
        if (!error) {
          const res = await sendOutsideAsk({
            home: resolvedHome,
            subject,
            body: bodyText,
            ...(await getDeliverOpts()),
          });
          if (!res.ok) error = res.error || 'action_failed';
          else { ok = true; result = { message_id: res.message_id, action, method: action === 'merge' ? method : undefined }; }
        }
      } else if (cmd.type === 'resume_watchdog') {
        const res = await resumeWatchdog(resolvedHome);
        await syncDelta(['watchdog.json', 'notices.jsonl']).catch(() => {});
        ok = true;
        result = res;
      } else if (cmd.type === 'clear_notice') {
        const res = await clearNotice(resolvedHome, p.id);
        await syncDelta(['notices.jsonl']).catch(() => {});
        ok = true;
        result = res;
      } else if (cmd.type === 'import_mission') {
        await refreshRepos();
        const slug = String(p.slug || '');
        const id = String(p.id || '');
        const rel = slug + '/' + id + '.json';
        if (!isValidSyncRelPath(rel) || !p.mission || typeof p.mission !== 'object') {
          error = 'invalid_import_payload';
        } else {
          let localRunId = lastCoordinatorRunId;
          if (!localRunId) {
            try {
              const c = JSON.parse(await fsp.readFile(path.join(resolvedHome, 'coordinator.json'), 'utf8'));
              if (typeof c?.run_id === 'string' && c.run_id) localRunId = c.run_id;
            } catch {
              // ignore
            }
          }
          const localRepo = resolveLocalRepoPath(p.mission.repo || slug);
          const at = new Date().toISOString();
          const imported = {
            ...p.mission,
            repo: localRepo,
            repo_slug: slug,
            run_id: localRunId || p.mission.run_id || null,
            dispatches: [],
            attention: null,
            transferred_from: p.from_machine_id || null,
            lease_epoch: p.lease_epoch || 1,
            updated: at,
          };
          if (imported.stages?.worktree && typeof imported.stages.worktree === 'object') {
            imported.stages = {
              ...imported.stages,
              worktree: { ...imported.stages.worktree, path: null },
            };
          }
          if (!Array.isArray(imported.events)) imported.events = [];
          imported.events.push({ at, text: 'Transferred from ' + (p.from_machine_id || 'unknown') + ' to ' + machineId });

          await writeAtomicText(path.join(resolvedHome, rel), JSON.stringify(imported, null, 2) + '\n');
          const syncedPaths = [rel];
          if (p.files && typeof p.files === 'object') {
            for (const [fRel, content] of Object.entries(p.files)) {
              if (isValidSyncRelPath(fRel) && typeof content === 'string') {
                await writeAtomicText(path.join(resolvedHome, fRel), content);
                syncedPaths.push(fRel);
              }
            }
          }

          let fetched = false;
          if (p.branch && localRepo && gitFetchRun) {
            fetched = Boolean(await gitFetchRun(localRepo, p.branch));
          }

          const resumeLines = [
            `Transferred mission ${slug}/${id} from ${p.from_machine_id || 'another Mac'}.`,
            `Repo: ${localRepo}`,
            `Current stage: ${imported.stage || 'unknown'}`,
            p.branch ? `Remote branch: origin/${p.branch} (fetched=${fetched})` : 'No worktree branch yet.',
            `Resume this mission on this Mac from its current stage.`,
          ];
          const askRes = await sendOutsideAsk({
            home: resolvedHome,
            subject: `Resume transferred mission ${imported.ticket || id}`,
            body: resumeLines.join('\n'),
            ...(await getDeliverOpts()),
          });
          await syncDelta(syncedPaths).catch(() => {});
          if (!askRes.ok) {
            error = askRes.error || 'resume_notify_failed';
            result = { slug, id, fetched, imported: true };
          } else {
            ok = true;
            result = {
              slug,
              id,
              from_machine_id: p.from_machine_id || null,
              to_machine_id: machineId,
              branch: p.branch || null,
              fetched,
              message_id: askRes.message_id,
            };
          }
        }
      } else if (cmd.type === 'set_drain') {
        statusHint = p.draining ? 'draining' : 'online';
        const checkpoints = [];
        if (p.draining && p.checkpoint && checkpointRun) {
          const snap = await collectSnapshot(resolvedHome);
          for (const [rel, text] of Object.entries(snap.files)) {
            const parts = rel.split('/');
            if (parts.length !== 2 || !parts[1].endsWith('.json')) continue;
            if (parts[0] === 'escalations' || parts[0] === 'schedules' || parts[0] === 'proposals') continue;
            try {
              const m = JSON.parse(text);
              if (m && !TERMINAL.has(m.stage) && m.stages?.worktree?.branch && m.stages?.worktree?.path) {
                checkpoints.push(await checkpointRun(parts[0], parts[1].slice(0, -5), resolvedHome));
              }
            } catch {
              // skip bad json
            }
          }
        }
        await postJson('/api/fleet/heartbeat', baseMeta()).catch(() => {});
        ok = true;
        result = { draining: p.draining, status: statusHint, checkpoints };
      } else if (cmd.type === 'fetch_file') {
        const kind = String(p.kind || '');
        let targetPath = null;
        let roots = [];
        let missingCode = 'artifact_missing';

        if (kind === 'item_detail') {
          const item = await getItem(p.id);
          if (!item) { error = 'not_found'; result = { statusCode: 404 }; }
          else if (typeof item.detail_path !== 'string' || !item.detail_path) { error = 'no_detail'; result = { statusCode: 404 }; }
          else {
            const wantVersion = p.version === 'sent' ? 'sent' : 'current';
            const wantMeta = p.meta === true;
            const itemRoots = await allowedMissionRoots(resolvedHome, item.mission?.repo_slug, item.mission?.id);
            const real = await realOrNull(item.detail_path);
            let live = { ok: false, error: 'detail_missing', status: 404 };
            if (real) {
              if (!itemRoots.some((r) => isInside(real, r))) {
                live = { ok: false, error: 'forbidden_path', status: 403 };
              } else {
                try {
                  const st = await fsp.stat(real);
                  if (st.isFile() && st.size <= MAX_FETCH_FILE_BYTES) {
                    const data = await fsp.readFile(real);
                    live = { ok: true, real, data, sha256: sha256Hex(data) };
                  }
                } catch {
                  // missing
                }
              }
            }
            if (live.error === 'forbidden_path') {
              error = 'forbidden_path';
              result = { statusCode: 403 };
            } else {
              const snap = await readSnapshotSafe(resolvedHome, item);
              const sentSha = item.detail_snapshot?.sha256 || snap?.sha256 || null;
              const currentSha = live.ok ? live.sha256 : null;
              const snapshotAvailable = Boolean(snap);
              const stale = Boolean(sentSha && (!live.ok || (currentSha && currentSha !== sentSha)));
              const filename = path.basename(item.detail_path);
              const artKind = artifactKindFor(item.detail_path);
              const imgMime = imageMimeFor(item.detail_path);
              const isHtml = artKind === 'html';
              const contentType = imgMime || (isHtml ? 'text/html; charset=utf-8' : 'text/plain; charset=utf-8');

              if (wantMeta) {
                ok = true;
                result = {
                  meta: {
                    detail_path: item.detail_path,
                    filename,
                    kind: artKind,
                    content_type: contentType,
                    stale,
                    snapshot_available: snapshotAvailable,
                    live_exists: Boolean(live.ok),
                    sent_sha256: sentSha,
                    current_sha256: currentSha,
                    captured_at: item.detail_snapshot?.captured_at ?? null,
                    version: wantVersion,
                  },
                };
              } else {
                let data = null;
                if (wantVersion === 'sent') {
                  if (!snap) { error = 'no_snapshot'; result = { statusCode: 404 }; }
                  else data = snap.data;
                } else {
                  if (!live.ok) { error = live.error || 'detail_missing'; result = { statusCode: live.status || 404, snapshot_available: snapshotAvailable }; }
                  else data = live.data;
                }
                if (!error && data) {
                  const headers = {
                    'x-detail-version': wantVersion,
                    'x-detail-stale': stale ? '1' : '0',
                    'x-detail-snapshot-available': snapshotAvailable ? '1' : '0',
                    'x-detail-filename': filename,
                  };
                  if (currentSha) headers['x-detail-current-sha256'] = currentSha;
                  if (sentSha) headers['x-detail-sent-sha256'] = sentSha;
                  if (item.detail_snapshot?.captured_at) headers['x-detail-captured-at'] = String(item.detail_snapshot.captured_at);
                  if (!live.ok) headers['x-detail-live-missing'] = '1';
                  ok = true;
                  result = imgMime
                    ? { content: data.toString('base64'), encoding: 'base64', content_type: imgMime, html: false, filename, headers }
                    : { content: data.toString('utf8'), content_type: contentType, html: isHtml, filename, headers };
                }
              }
            }
          }
        } else if (kind === 'item_option_image') {
          const item = await getItem(p.id);
          if (!item) { error = 'not_found'; result = { statusCode: 404 }; }
          else {
            const idx = Number(p.idx);
            const opts = Array.isArray(item.options) ? item.options : [];
            const opt = Number.isInteger(idx) && idx >= 0 && idx < opts.length ? opts[idx] : null;
            if (!opt) { error = 'no_option'; result = { statusCode: 404 }; }
            else if (typeof opt !== 'object' || typeof opt.image_path !== 'string' || !opt.image_path) {
              error = 'no_option_image'; result = { statusCode: 404 };
            } else {
              const real = await realOrNull(opt.image_path);
              const itemRoots = await allowedMissionRoots(resolvedHome, item.mission?.repo_slug, item.mission?.id);
              if (!real) { error = 'image_missing'; result = { statusCode: 404 }; }
              else if (!itemRoots.some((r) => isInside(real, r))) { error = 'forbidden_path'; result = { statusCode: 403 }; }
              else {
                const mime = imageMimeFor(real);
                if (!mime) { error = 'unsupported_media_type'; result = { statusCode: 415 }; }
                else {
                  try {
                    const st = await fsp.stat(real);
                    if (!st.isFile() || st.size > MAX_FETCH_FILE_BYTES) {
                      error = 'image_missing'; result = { statusCode: 404 };
                    } else {
                      const data = await fsp.readFile(real);
                      ok = true;
                      result = { content: data.toString('base64'), encoding: 'base64', content_type: mime, html: false, filename: path.basename(real) };
                    }
                  } catch {
                    error = 'image_missing'; result = { statusCode: 404 };
                  }
                }
              }
            }
          }
        } else if (kind === 'item_guided_review') {
          const item = await getItem(p.id);
          if (!item) { error = 'not_found'; result = { statusCode: 404 }; }
          else if (typeof item.detail_path !== 'string' || !item.detail_path) { error = 'no_detail'; result = { statusCode: 404 }; }
          else {
            const wantVersion = p.version === 'sent' ? 'sent' : 'current';
            const itemRoots = await allowedMissionRoots(resolvedHome, item.mission?.repo_slug, item.mission?.id);
            let rawText = null;
            let reviewDir = path.dirname(item.detail_path);
            if (wantVersion === 'sent') {
              const snap = await readSnapshotSafe(resolvedHome, item);
              if (!snap) { error = 'no_snapshot'; result = { statusCode: 404 }; }
              else rawText = snap.data.toString('utf8');
            } else {
              const real = await realOrNull(item.detail_path);
              if (!real) { error = 'detail_missing'; result = { statusCode: 404 }; }
              else if (!itemRoots.some((r) => isInside(real, r))) { error = 'forbidden_path'; result = { statusCode: 403 }; }
              else {
                try {
                  const st = await fsp.stat(real);
                  if (!st.isFile() || st.size > MAX_FETCH_FILE_BYTES) { error = 'detail_missing'; result = { statusCode: 404 }; }
                  else {
                    rawText = await fsp.readFile(real, 'utf8');
                    reviewDir = path.dirname(real);
                  }
                } catch {
                  error = 'detail_missing'; result = { statusCode: 404 };
                }
              }
            }
            if (!error && rawText != null) {
              const parsed = parseGuidedReview(rawText);
              if (!parsed.ok) { error = 'invalid_guided_review'; result = { statusCode: 400 }; }
              else {
                const diffRes = await resolveDiffForGuidedReview(parsed.review, reviewDir, itemRoots);
                if (diffRes.forbidden) { error = 'forbidden_path'; result = { statusCode: 403 }; }
                else {
                  const coverage = verifyGuidedReviewCoverage(parsed.review, diffRes.text);
                  ok = true;
                  result = {
                    json: {
                      review: parsed.review,
                      coverage,
                      diff_found: diffRes.found,
                      diff_path: diffRes.diff_path,
                      version: wantVersion,
                    },
                  };
                }
              }
            }
          }
        } else if (kind === 'mission_artifact') {
          const d = await missionDetail(p.slug, p.id, { home: resolvedHome, listItems: (o) => listItems({ ...o, home: resolvedHome }) });
          if (!d) { error = 'not_found'; result = { statusCode: 404 }; }
          else {
            const idx = Number(p.idx);
            const art = Number.isInteger(idx) && idx >= 0 && idx < d.artifacts.length ? d.artifacts[idx] : null;
            if (!art) { error = 'no_artifact'; result = { statusCode: 404 }; }
            else if (art.kind !== 'path' || !art.previewable) { error = 'not_previewable'; result = { statusCode: 404 }; }
            else {
              targetPath = art.value;
              roots = await allowedMissionRoots(resolvedHome, p.slug, p.id);
            }
          }
        } else if (kind === 'epic_artifact') {
          const d = await epicDetail(p.slug, p.id, { home: resolvedHome });
          if (!d) { error = 'not_found'; result = { statusCode: 404 }; }
          else {
            const idx = Number(p.idx);
            const art = Number.isInteger(idx) && idx >= 0 && idx < d.artifacts.length ? d.artifacts[idx] : null;
            if (!art) { error = 'no_artifact'; result = { statusCode: 404 }; }
            else if (art.kind !== 'path' || !art.previewable) { error = 'not_previewable'; result = { statusCode: 404 }; }
            else {
              targetPath = art.value;
              const fr = await realOrNull(path.join(resolvedHome, 'files'));
              roots = fr ? [fr] : [];
            }
          }
        } else {
          error = 'bad_fetch_kind';
          result = { statusCode: 400 };
        }

        if (!error && targetPath) {
          const real = await realOrNull(targetPath);
          if (!real) {
            error = missingCode;
            result = { statusCode: 404 };
          } else if (!roots.some((r) => isInside(real, r))) {
            error = 'forbidden_path';
            result = { statusCode: 403 };
          } else {
            try {
              const st = await fsp.stat(real);
              if (!st.isFile() || st.size > MAX_FETCH_FILE_BYTES) {
                error = missingCode;
                result = { statusCode: 404 };
              } else {
                const content = await fsp.readFile(real, 'utf8');
                ok = true;
                result = { content, html: /\.html?$/i.test(real), filename: path.basename(real) };
              }
            } catch {
              error = missingCode;
              result = { statusCode: 404 };
            }
          }
        }
      } else if (cmd.type === 'linear_query') {
        const op = String(p.op || '');
        try {
          if (op === 'list') {
            result = await fetchLinearList({
              filter: p.filter || 'assigned',
              team: p.team || '',
              limit: p.limit,
              refresh: p.refresh === true,
              ...linearOpts,
            });
            ok = true;
          } else if (op === 'search') {
            result = await fetchLinearSearch(p.query || '', {
              limit: p.limit,
              ...linearOpts,
            });
            ok = true;
          } else if (op === 'issue') {
            result = await fetchLinearIssue(p.id || '', {
              refresh: p.refresh === true,
              ...linearOpts,
            });
            ok = true;
          } else {
            error = 'bad_linear_op';
            result = { statusCode: 400 };
          }
        } catch (linErr) {
          if (linErr?.code === 'BAD_ID') {
            error = 'invalid_linear_id';
            result = { statusCode: 400 };
          } else if (linErr?.code === 'BAD_QUERY') {
            error = 'query_required';
            result = { statusCode: 400 };
          } else if (linErr?.code === 'NOT_FOUND') {
            error = 'not_found';
            result = { statusCode: 404 };
          } else {
            error = String(linErr?.message || linErr);
            result = { statusCode: 502 };
          }
        }
      } else {
        error = 'unknown_command_type: ' + cmd.type;
      }
    } catch (err) {
      error = String(err?.message || err);
      if (err?.code === 'NOT_CLOSABLE') result = { statusCode: 409, reason: 'not_closable', item: err.item };
    } finally {
      if (prevHome === undefined) delete process.env.PIPELINE_HOME;
      else process.env.PIPELINE_HOME = prevHome;
    }

    try {
      await postJson('/api/fleet/commands/' + encodeURIComponent(cmd.id) + '/ack', {
        machine_id: machineId,
        ok,
        result,
        error,
      });
      log('cmd ' + cmd.type + ' (' + cmd.id + '): ' + (ok ? 'ok' : 'failed: ' + error));
    } catch (ackErr) {
      log('cmd ack error (' + cmd.id + '): ' + (ackErr?.message || ackErr));
      if (ok) {
        try {
          await postJson('/api/fleet/commands/' + encodeURIComponent(cmd.id) + '/ack', {
            machine_id: machineId,
            ok: false,
            result: { statusCode: 502 },
            error: 'ack_failed: ' + String(ackErr?.message || ackErr),
          });
        } catch {
          // best-effort fallback ack
        }
      }
    }
  }

  async function heartbeat() {
    if (needsFullSync) {
      return syncFull();
    }
    const workers = await collectWorkers(lastRunIds, workerList);
    try {
      const out = await postJson('/api/fleet/heartbeat', {
        ...baseMeta(),
        workers,
      });
      await applyRevocations(out?.revoked_missions);
      if (Array.isArray(out?.pending_commands) && out.pending_commands.length) {
        for (const cmd of out.pending_commands) {
          executeCommand(cmd).catch((err) => log('cmd error: ' + (err?.message || err)));
        }
      }
      return out;
    } catch (err) {
      needsFullSync = true;
      throw err;
    }
  }

  function startCommandStream() {
    if (stopped || !enableCommandStream) return;
    streamAbort = new AbortController();
    const url = baseUrl + '/api/fleet/commands/stream?machine_id=' + encodeURIComponent(machineId);
    (async () => {
      try {
        const res = await fetchImpl(url, {
          headers: { authorization: 'Bearer ' + bridgeToken, accept: 'text/event-stream' },
          signal: streamAbort.signal,
        });
        if (!res.ok || !res.body) throw new Error('stream HTTP ' + res.status);
        const reader = res.body.getReader();
        const decoder = new TextDecoder();
        let buf = '';
        while (!stopped) {
          const { value, done } = await reader.read();
          if (done) break;
          buf += decoder.decode(value, { stream: true });
          let idx;
          while ((idx = buf.indexOf('\n\n')) >= 0) {
            const frame = buf.slice(0, idx);
            buf = buf.slice(idx + 2);
            const dataLines = frame.split('\n').filter((l) => l.startsWith('data:')).map((l) => l.slice(5).trim());
            if (!dataLines.length) continue;
            try {
              const cmd = JSON.parse(dataLines.join('\n'));
              if (cmd && cmd.id && cmd.type) {
                executeCommand(cmd).catch((err) => log('stream cmd error: ' + (err?.message || err)));
              }
            } catch {
              // ignore non-json frame
            }
          }
        }
      } catch (err) {
        if (!stopped && err?.name !== 'AbortError') {
          log('command stream disconnected: ' + (err?.message || err));
        }
      } finally {
        if (!stopped && enableCommandStream) {
          streamReconnectTimer = setTimeout(() => { startCommandStream(); }, STREAM_RECONNECT_MS);
          if (typeof streamReconnectTimer.unref === 'function') streamReconnectTimer.unref();
        }
      }
    })();
  }

  async function flushPending() {
    debounceTimer = null;
    if (stopped || pendingPaths.size === 0) return;
    const batch = [...pendingPaths];
    pendingPaths.clear();
    try {
      await syncDelta(batch);
    } catch (err) {
      log('delta sync error: ' + (err?.message || err));
    }
  }

  async function start() {
    await fsp.mkdir(resolvedHome, { recursive: true });
    if (singleInstance) {
      releaseLock = await acquireBridgeLock(resolvedHome, machineId);
    }
    try {
      await syncFull();
    } catch (err) {
      needsFullSync = true;
      log('initial sync failed (will retry on heartbeat): ' + (err?.message || err));
    }

    watcher = fs.watch(resolvedHome, { recursive: true }, (_type, name) => {
      if (stopped || !name) return;
      const rel = toPosixRel(name);
      if (!isValidSyncRelPath(rel)) return;
      pendingPaths.add(rel);
      if (debounceTimer) clearTimeout(debounceTimer);
      debounceTimer = setTimeout(() => { flushPending(); }, debounceMs);
    });
    watcher.on('error', () => {});

    startCommandStream();
    if (discussPoller) discussPoller.start();

    hbTimer = setInterval(() => {
      if (stopped) return;
      heartbeat().catch((err) => log('heartbeat error: ' + (err?.message || err)));
    }, heartbeatMs);
    if (typeof hbTimer.unref === 'function') hbTimer.unref();

    return { stop };
  }

  function stop() {
    stopped = true;
    if (watcher) { watcher.close(); watcher = null; }
    if (hbTimer) { clearInterval(hbTimer); hbTimer = null; }
    if (debounceTimer) { clearTimeout(debounceTimer); debounceTimer = null; }
    if (streamReconnectTimer) { clearTimeout(streamReconnectTimer); streamReconnectTimer = null; }
    if (streamAbort) { streamAbort.abort(); streamAbort = null; }
    if (discussPoller) discussPoller.stop();
    if (releaseLock) { releaseLock(); releaseLock = null; }
  }

  const pollDiscussReplies = () => (discussPoller ? discussPoller.pollOnce() : Promise.resolve({ checked: 0, updatedIds: [], appended: 0 }));
  return { start, stop, syncFull, syncDelta, heartbeat, executeCommand, pollDiscussReplies, machineId };
}

function parseCliArgs(argv) {
  const out = {};
  for (let i = 0; i < argv.length; i++) {
    const k = argv[i];
    if (k === '--hub') out.hubUrl = argv[++i];
    else if (k === '--token') out.bridgeToken = argv[++i];
    else if (k === '--id') out.machineId = argv[++i];
    else if (k === '--name') out.machineName = argv[++i];
    else if (k === '--home') out.home = argv[++i];
  }
  return out;
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const cli = parseCliArgs(process.argv.slice(2));
  const home = cli.home || defaultHome();
  const cfg = await loadBridgeConfig(home);
  const hubUrl = cli.hubUrl || process.env.HUB_URL || cfg.hub_url;
  const bridgeToken = cli.bridgeToken || process.env.HUB_BRIDGE_TOKEN || cfg.bridge_token;
  if (!hubUrl || !bridgeToken) {
    console.error('Usage: HUB_URL=https://hub.example.com HUB_BRIDGE_TOKEN=<token> node inbox/bridge.mjs [--id <id>] [--name <name>]');
    console.error('Or save { "hub_url": "...", "bridge_token": "..." } in ' + path.join(home, 'bridge-config.json'));
    process.exit(2);
  }
  const bridge = createBridge({
    hubUrl,
    bridgeToken,
    machineId: cli.machineId || process.env.MACHINE_ID || cfg.machine_id || sanitizeMachineId(os.hostname()),
    machineName: cli.machineName || process.env.MACHINE_NAME || cfg.machine_name || os.hostname(),
    maxMissions: process.env.BRIDGE_MAX_MISSIONS ? Number(process.env.BRIDGE_MAX_MISSIONS) : (cfg.max_missions ?? null),
    home,
    log: (msg) => console.log('[' + new Date().toISOString() + '] ' + msg),
  });
  console.log('Starting Mac Bridge "' + bridge.machineId + '" -> ' + hubUrl);
  if (!process.env.ORCA_TERMINAL_HANDLE || !process.env.ORCA_TERMINAL_HANDLE.trim()) {
    console.log('Running headless (no ORCA_TERMINAL_HANDLE); will auto-select a live Orca terminal for --from.');
  }
  try {
    await bridge.start();
  } catch (err) {
    if (err?.code === 'BRIDGE_ALREADY_RUNNING') {
      console.error(err.message);
      process.exit(1);
    }
    throw err;
  }
  process.on('SIGINT', () => { bridge.stop(); process.exit(0); });
  process.on('SIGTERM', () => { bridge.stop(); process.exit(0); });
}
