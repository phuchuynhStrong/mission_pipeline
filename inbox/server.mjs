// Factory inbox HTTP server. Node built-ins only. See inbox/PLAN.md task 4 and inbox/CONTRACT.md.
// Run: node inbox/server.mjs   (env PIPELINE_HOME, INBOX_PORT)
import http from 'node:http';
import fs from 'node:fs';
import fsp from 'node:fs/promises';
import os from 'node:os';
import path from 'node:path';
import crypto from 'node:crypto';
import { fileURLToPath } from 'node:url';

import {
  getItem, listItems, claimAnswer, recordDelivery, closeItem,
  appendDiscuss, recordDiscussDelivery, normalizeAnnotations, updateItemTriage,
} from './lib/items.mjs';
import {
  isEditableMarkdownPath, writeFileAtomicUtf8, saveRevisionCopy,
  computeUnifiedDiff, parseChecklist, toggleChecklistLine, parseOwnerMetadata,
} from './lib/doc_edit.mjs';
import { searchWorkspace } from './lib/search.mjs';
import { deliver, deliverDiscuss, resolveSenderTerminal } from './lib/deliver.mjs';
import { createDiscussReplyPoller, DEFAULT_DISCUSS_POLL_MS } from './lib/discuss_replies.mjs';
import { startSideChat, resetSideChat } from './lib/side_chat.mjs';
import { parseGuidedReview, verifyGuidedReviewCoverage } from './lib/guided_review.mjs';
import { overview, defaultWorkerList, clearNotice, resumeWatchdog } from './lib/overview.mjs';
import {
  missionDetail, appendMissionMessage, recordMissionMessageDelivery, missionMessageBody,
} from './lib/mission.mjs';
import {
  readCoordinatorChat, appendCoordinatorUserMessage, recordCoordinatorMessageDelivery, coordinatorMessageBody,
} from './lib/coordinator_chat.mjs';
import { epicDetail } from './lib/epic.mjs';
import {
  health, setMetric, listProposals, decideProposal, evalsDir,
  defaultSelfRepo, buildProposalMissionPrompt, recordProposalDispatch,
} from './lib/health.mjs';
import {
  createSchedule, claimStartNow, recordScheduleDelivery, cancelSchedule, updateSchedule,
  launchBody, sendOutsideAsk, defaultRepoList,
} from './lib/schedules.mjs';
import { fetchLinearIssue, fetchLinearList, fetchLinearSearch } from './lib/linear.mjs';
import { focusTerminal, peekTerminalScreen, openWorktreeTerminal } from './lib/terminals.mjs';
import { readDefaults, updateDefault, listStaleWorktrees, removeStaleWorktree, defaultWorktreeRmRun } from './lib/qol.mjs';
import { readProvider, writeProvider, restartCoordinator, normalizeProvider, isSupportedProvider, providerList } from './lib/provider.mjs';
import {
  DEFAULT_OFFLINE_AFTER_MS, ingestHeartbeat, ingestSync, listMachines,
  hubOverview, hubMissionDetail, hubEpicDetail, hubHealth, hubProposals,
  hubRepos, findMachineForItem, findMachineForMission, findMachineForEpic,
  findMachineForNotice, createCommandRelay, isValidMachineId,
  prepareMissionTransfer, readTransfers, createFleetScheduler,
} from './lib/hub.mjs';
import {
  API_VERSION, startPairing, exchangePairing, verifyDeviceToken,
  listDevices, revokeDevice, updateDevice,
  getLatestRelease, getReleaseApkPath, saveReleaseStream,
} from './lib/mobile.mjs';
import { isPushConfigured, dispatchFleetNotifications } from './lib/push.mjs';
import { createRateLimiter } from './lib/ratelimit.mjs';
import { resolveBuildInfo } from './lib/build_info.mjs';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const PUBLIC_DIR = path.join(HERE, 'public');
const INDEX_HTML = path.join(PUBLIC_DIR, 'index.html');
const STATIC_ASSETS = {
  '/icon.svg': { file: 'icon.svg', contentType: 'image/svg+xml; charset=utf-8' },
  '/icon-192.png': { file: 'icon-192.png', contentType: 'image/png' },
  '/icon-512.png': { file: 'icon-512.png', contentType: 'image/png' },
  '/apple-touch-icon.png': { file: 'apple-touch-icon.png', contentType: 'image/png' },
};
const MAX_BODY = 64 * 1024;
const MAX_DOC_EDIT_BODY = 2 * 1024 * 1024;
const MAX_ACK_BODY = 4 * 1024 * 1024;
const MAX_SYNC_BODY = 4 * 1024 * 1024;
const MAX_IMAGE_BYTES = 10 * 1024 * 1024;
const MAX_TEXT_ARTIFACT_BYTES = 5 * 1024 * 1024;
const STUCK_SENDING_MS = 60_000;
const DEBOUNCE_MS = 300;
const DEFAULT_SSE_KEEPALIVE_MS = 25_000;
const DEFAULT_PORT = 47380;
const IMAGE_MIME = {
  '.png': 'image/png',
  '.jpg': 'image/jpeg',
  '.jpeg': 'image/jpeg',
  '.webp': 'image/webp',
  '.gif': 'image/gif',
  '.svg': 'image/svg+xml',
};
const IMAGE_CSP = "default-src 'none'; sandbox";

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
// connect-src 'none' and default-src 'none' stop a detail page from sending the ?t= token out.
export const DETAIL_CSP = "sandbox allow-scripts; default-src 'none'; script-src 'unsafe-inline'; " +
  "style-src 'unsafe-inline'; font-src data:; img-src data:; connect-src 'none'";
// "orca orchestration send" needs a sender terminal (no_active_sender_terminal otherwise).
export const NO_SENDER_ERROR = 'not running in an Orca terminal (ORCA_TERMINAL_HANDLE is not set): ' +
  'start it with /inbox so it runs in its own Orca terminal; answers to the coordinator will fail';
export const RECOVERED_ERROR = 'server stopped during send; it may have been delivered';

function defaultHome() {
  return process.env.PIPELINE_HOME || path.join(os.homedir(), '.claude', 'pipeline');
}

async function ensureToken(home, filename = 'inbox-token', envValue = null) {
  if (typeof envValue === 'string' && envValue.trim().length >= 16) return envValue.trim();
  const file = path.join(home, filename);
  try {
    const t = (await fsp.readFile(file, 'utf8')).trim();
    if (/^[0-9a-f]{32,}$/i.test(t)) return t;
  } catch (err) {
    if (err.code !== 'ENOENT') throw err;
  }
  const token = crypto.randomBytes(16).toString('hex'); // 32 hex chars
  await fsp.writeFile(file, token + '\n', { mode: 0o600 });
  await fsp.chmod(file, 0o600);
  return token;
}

function tokenEquals(a, b) {
  if (typeof a !== 'string' || typeof b !== 'string') return false;
  const x = Buffer.from(a);
  const y = Buffer.from(b);
  return x.length === y.length && crypto.timingSafeEqual(x, y);
}

function bearerOrHeader(req, headerName) {
  const h = req.headers[headerName];
  if (typeof h === 'string' && h.trim()) return h.trim();
  const auth = req.headers.authorization;
  if (typeof auth === 'string' && /^Bearer\s+/i.test(auth)) return auth.replace(/^Bearer\s+/i, '').trim();
  return null;
}

function hostOk(hostHeader, { mode = 'local', allowedHosts = null } = {}) {
  if (typeof hostHeader !== 'string' || !hostHeader.trim()) return false;
  const h = hostHeader.toLowerCase().replace(/:\d+$/, '');
  if (mode !== 'hub') return h === '127.0.0.1' || h === 'localhost';
  if (Array.isArray(allowedHosts) && allowedHosts.length > 0) return allowedHosts.includes(h);
  return true;
}

function originOk(origin, { mode = 'local', hostHeader = '' } = {}) {
  if (origin === undefined) return true; // same-origin GET or a non-browser client
  try {
    const u = new URL(origin);
    if (mode !== 'hub') {
      return u.protocol === 'http:' && (u.hostname === '127.0.0.1' || u.hostname === 'localhost');
    }
    if (u.protocol !== 'http:' && u.protocol !== 'https:') return false;
    const reqHost = String(hostHeader || '').toLowerCase().replace(/:\d+$/, '');
    return Boolean(reqHost) && u.hostname.toLowerCase() === reqHost;
  } catch {
    return false;
  }
}

function sendJson(res, code, obj, extraHeaders = null) {
  const body = JSON.stringify(obj);
  res.writeHead(code, {
    'content-type': 'application/json; charset=utf-8',
    'cache-control': 'no-store',
    ...(extraHeaders || {}),
  });
  res.end(body);
}

function computeStateEtag(state) {
  const stable = JSON.stringify(state, (k, v) => {
    if (k === 'generated' || k === 'last_seen_age_sec' || k === 'heartbeat_age_sec') return undefined;
    return v;
  });
  const hash = crypto.createHash('sha256').update(stable, 'utf8').digest('hex').slice(0, 16);
  return `W/"${hash}"`;
}

function etagMatches(ifNoneMatch, etag) {
  if (typeof ifNoneMatch !== 'string' || !ifNoneMatch.trim()) return false;
  if (ifNoneMatch.trim() === '*') return true;
  const norm = (s) => s.trim().replace(/^W\//i, '');
  const target = norm(etag);
  return ifNoneMatch.split(',').some((part) => norm(part) === target);
}

function readBody(req, maxBytes = MAX_BODY) {
  return new Promise((resolve, reject) => {
    let size = 0;
    const chunks = [];
    let failed = false;
    req.on('data', (c) => {
      if (failed) return;
      size += c.length;
      if (size > maxBytes) {
        failed = true;
        const e = new Error('body too large');
        e.status = 413;
        reject(e);
        return;
      }
      chunks.push(c);
    });
    req.on('end', () => {
      if (failed) return;
      const text = Buffer.concat(chunks).toString('utf8');
      if (!text.trim()) return resolve({});
      try {
        const v = JSON.parse(text);
        if (!v || typeof v !== 'object' || Array.isArray(v)) throw new Error('not an object');
        resolve(v);
      } catch {
        const e = new Error('body is not a JSON object');
        e.status = 400;
        reject(e);
      }
    });
    req.on('error', reject);
  });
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

// Allowed roots for a mission's files/artifacts: <home>/files, ~/brain, precheck run folders,
// the mission repo, the mission worktree (when under ~/orca/workspaces), and the mission
// precheck folder (when under ~/orca).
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

async function allowedRoots(home, item) {
  return allowedMissionRoots(home, item.mission?.repo_slug, item.mission?.id);
}

// Items left in "sending" by a server that stopped mid-send.
export async function recoverStuck({ now = Date.now() } = {}) {
  const recovered = [];
  for (const it of await listItems({ status: 'sending' })) {
    const t = Date.parse(it.updated);
    if (Number.isNaN(t) || now - t > STUCK_SENDING_MS) {
      try {
        await recordDelivery(it.id, { ok: false, message_id: null, error: RECOVERED_ERROR });
        recovered.push(it.id);
      } catch {
        // locked by another process right now: leave it
      }
    }
  }
  return recovered;
}

// senderHandle: the Orca terminal outside_ask sends go out from; empty means those sends fail at once.
export async function createServer({ home = defaultHome(), mode = (process.env.INBOX_MODE === 'hub' ? 'hub' : 'local'),
  hubToken = process.env.HUB_TOKEN, bridgeToken: bridgeTokenOpt = process.env.HUB_BRIDGE_TOKEN,
  allowedHosts = process.env.HUB_HOSTS ? process.env.HUB_HOSTS.split(',').map((s) => s.trim().toLowerCase()).filter(Boolean) : null,
  offlineAfterMs = DEFAULT_OFFLINE_AFTER_MS, now = Date.now,
  deliverRun, discussReplyRun = null, discussPollMs = Number(process.env.DISCUSS_REPLY_POLL_MS || DEFAULT_DISCUSS_POLL_MS),
  workerList = defaultWorkerList,
  repoList = defaultRepoList, linearIssue = fetchLinearIssue, linearList = fetchLinearList,
  linearSearch = fetchLinearSearch, terminalFocus = focusTerminal, terminalPeek = peekTerminalScreen,
  terminalOpen = openWorktreeTerminal,
  worktreeRmRun = defaultWorktreeRmRun, workspacesRoot,
  senderHandle = process.env.ORCA_TERMINAL_HANDLE, autoResolveSender = process.env.INBOX_AUTOSTART === '1', evals = evalsDir(),
  trustProxy = process.env.TRUST_PROXY === '1',
  pushSendFn = null, pushConfig = null,
  rateLimitMaxAttempts = 10, rateLimitWindowMs = 5 * 60 * 1000,
  sseKeepaliveMs = DEFAULT_SSE_KEEPALIVE_MS,
  restartCoordinatorFn = restartCoordinator,
  buildInfo = null } = {}) {
  const isHub = mode === 'hub';
  const build = buildInfo || resolveBuildInfo();
  const hasSender = !isHub && typeof senderHandle === 'string' && senderHandle.trim() !== '';
  home = path.resolve(home);
  if (!isHub) {
    // lib/items.mjs reads PIPELINE_HOME from the environment on every call in local mode.
    process.env.PIPELINE_HOME = home;
  }
  await fsp.mkdir(home, { recursive: true });
  if (hasSender) {
    try {
      await fsp.writeFile(path.join(home, 'inbox-terminal.json'),
        JSON.stringify({ terminal: senderHandle.trim(), updated: new Date().toISOString() }, null, 2) + '\n', 'utf8');
    } catch {
      // non-fatal
    }
  }
  const token = await ensureToken(home, 'inbox-token', isHub ? hubToken : null);
  const bridgeToken = isHub ? await ensureToken(home, 'bridge-token', bridgeTokenOpt) : null;
  const recovered = isHub ? [] : await recoverStuck();
  const relay = isHub ? createCommandRelay(home, { now, offlineAfterMs }) : null;
  const hubOpts = { now, offlineAfterMs };
  const scheduler = isHub ? createFleetScheduler(home, relay, { ...hubOpts, onChange: () => scheduleChange() }) : null;
  const pairLimiter = isHub ? createRateLimiter({ maxAttempts: rateLimitMaxAttempts, windowMs: rateLimitWindowMs, now, trustProxy }) : null;
  const authLimiter = isHub ? createRateLimiter({ maxAttempts: rateLimitMaxAttempts, windowMs: rateLimitWindowMs, now, trustProxy }) : null;
  const pushEnabled = isHub && Boolean(pushSendFn || pushConfig || isPushConfigured());
  let lastPushOverview = null;
  let pushChain = Promise.resolve();

  function triggerPushCheck() {
    if (!pushEnabled) return;
    pushChain = pushChain.then(async () => {
      const nextOverview = await hubOverview(home, hubOpts);
      await dispatchFleetNotifications(home, {
        prevOverview: lastPushOverview,
        nextOverview,
        sendFn: pushSendFn,
        config: pushConfig,
        now,
      });
      lastPushOverview = nextOverview;
    }).catch(() => {});
  }

  const pushInterval = pushEnabled ? setInterval(() => triggerPushCheck(), 30_000) : null;
  if (pushInterval) pushInterval.unref();

  async function dispatchHubCommand(res, spec, { timeoutMs = 15_000 } = {}) {
    try {
      const { settled, command } = await relay.enqueueAndWait(spec, { timeoutMs });
      if (!settled) {
        return sendJson(res, 202, { ok: true, queued: true, command_id: command.id, machine_id: command.machine_id });
      }
      if (command.status === 'succeeded') {
        scheduleChange();
        return sendJson(res, 200, { ok: true, machine_id: command.machine_id, command_id: command.id, ...(command.result || {}) });
      }
      const code = command.result?.statusCode || 502;
      return sendJson(res, code, { ok: false, error: command.error || 'remote_command_failed', machine_id: command.machine_id, ...(command.result || {}) });
    } catch (err) {
      if (err?.code === 'NOT_FOUND') return sendJson(res, 404, { error: String(err.message) });
      if (err?.code === 'BAD_VALUE') return sendJson(res, 400, { error: String(err.message) });
      if (err?.code === 'MACHINE_OFFLINE' || err?.code === 'MACHINE_DRAINING') {
        return sendJson(res, 409, { error: err.code.toLowerCase(), message: String(err.message) });
      }
      throw err;
    }
  }

  async function fetchHubFile(res, { machine_id, payload, wantMeta = false }) {
    try {
      const { settled, command } = await relay.enqueueAndWait({
        machine_id,
        type: 'fetch_file',
        allowDraining: true,
        payload,
      }, { timeoutMs: 15_000 });
      if (!settled) return sendJson(res, 504, { error: 'bridge_timeout' });
      if (command.status !== 'succeeded' || !command.result || typeof command.result !== 'object') {
        const code = command.result?.statusCode || 502;
        return sendJson(res, code, { error: command.error || 'fetch_failed' });
      }
      const r = command.result;
      if (wantMeta) {
        if (r.meta && typeof r.meta === 'object') return sendJson(res, 200, r.meta);
        // Backwards-compatible fallback when talking to an older bridge that ignored meta=1.
        if (typeof r.content === 'string') {
          const fname = typeof r.filename === 'string' && r.filename ? r.filename : 'artifact';
          const kind = r.html === true ? 'html' : artifactKindFor(fname);
          const imgMime = imageMimeFor(fname);
          const contentType = imgMime || (kind === 'html' ? 'text/html; charset=utf-8' : 'text/plain; charset=utf-8');
          return sendJson(res, 200, {
            detail_path: fname,
            filename: fname,
            kind,
            content_type: contentType,
            stale: false,
            snapshot_available: false,
            live_exists: true,
            sent_sha256: null,
            current_sha256: null,
            captured_at: null,
            version: payload?.version === 'sent' ? 'sent' : 'current',
          });
        }
        return sendJson(res, r.statusCode || 502, { error: command.error || 'fetch_failed' });
      }
      if (r.json && typeof r.json === 'object') {
        return sendJson(res, 200, r.json);
      }
      if (typeof r.content !== 'string') {
        const code = r.statusCode || 502;
        return sendJson(res, code, { error: command.error || 'fetch_failed' });
      }
      const isBase64 = r.encoding === 'base64';
      const html = r.html === true;
      const contentType = typeof r.content_type === 'string' && r.content_type
        ? r.content_type
        : ((html ? 'text/html' : 'text/plain') + '; charset=utf-8');
      const isImage = contentType.startsWith('image/');
      const headers = {
        'content-type': contentType,
        'cache-control': 'no-store',
        'x-content-type-options': 'nosniff',
        'content-security-policy': isImage ? IMAGE_CSP : DETAIL_CSP,
        'referrer-policy': 'no-referrer',
      };
      if (r.headers && typeof r.headers === 'object') {
        for (const [k, v] of Object.entries(r.headers)) {
          if (/^x-detail-[a-z0-9-]+$/i.test(k) && typeof v === 'string') headers[k.toLowerCase()] = v;
        }
      }
      res.writeHead(200, headers);
      return res.end(isBase64 ? Buffer.from(r.content, 'base64') : r.content);
    } catch (err) {
      if (err?.code === 'NOT_FOUND') return sendJson(res, 404, { error: String(err.message) });
      if (err?.code === 'MACHINE_OFFLINE') return sendJson(res, 409, { error: 'machine_offline', message: String(err.message) });
      throw err;
    }
  }

  async function relayHubLinear(res, payload, { machineId = null, timeoutMs = 25_000 } = {}) {
    let targetId = typeof machineId === 'string' && machineId.trim() ? machineId.trim() : null;
    if (!targetId) {
      const machines = await listMachines(home, hubOpts);
      const reachable = machines
        .filter((m) => m.status === 'online' || m.status === 'draining')
        .sort((a, b) => {
          if (a.status !== b.status) return a.status === 'online' ? -1 : 1;
          return (a.last_seen_age_sec ?? Infinity) - (b.last_seen_age_sec ?? Infinity);
        });
      if (!reachable.length) {
        return sendJson(res, 503, { error: 'no_online_machine', message: 'No online Mac bridge available to query Linear' });
      }
      targetId = reachable[0].id;
    }
    try {
      const { settled, command } = await relay.enqueueAndWait({
        machine_id: targetId,
        type: 'linear_query',
        allowDraining: true,
        payload,
      }, { timeoutMs });
      if (!settled) return sendJson(res, 504, { error: 'bridge_timeout' });
      if (command.status === 'succeeded' && command.result && typeof command.result === 'object') {
        return sendJson(res, 200, command.result);
      }
      const code = command.result?.statusCode || 502;
      return sendJson(res, code, { error: command.error || 'linear_query_failed' });
    } catch (err) {
      if (err?.code === 'NOT_FOUND') return sendJson(res, 404, { error: String(err.message) });
      if (err?.code === 'BAD_VALUE') return sendJson(res, 400, { error: String(err.message) });
      if (err?.code === 'MACHINE_OFFLINE') return sendJson(res, 409, { error: 'machine_offline', message: String(err.message) });
      throw err;
    }
  }

  // --- SSE: debounced change fan-out to connected dashboards.
  const clients = new Set();
  const sseStreams = new Set();
  const sseKeepaliveTimer = sseKeepaliveMs > 0 ? setInterval(() => {
    for (const res of sseStreams) {
      if (res.writableEnded || res.destroyed) { sseStreams.delete(res); continue; }
      try { res.write(': ping\n\n'); } catch { sseStreams.delete(res); }
    }
  }, sseKeepaliveMs) : null;
  if (sseKeepaliveTimer && typeof sseKeepaliveTimer.unref === 'function') sseKeepaliveTimer.unref();
  let debounce = null;
  const fire = () => {
    debounce = null;
    for (const res of clients) res.write('event: change\ndata: {}\n\n');
  };
  const scheduleChange = () => {
    if (clients.size === 0) return;
    if (debounce) clearTimeout(debounce);
    debounce = setTimeout(fire, DEBOUNCE_MS);
  };
  const watcher = isHub ? null : fs.watch(home, { recursive: true }, (_type, name) => {
    if (name && (String(name).endsWith('.lock') || path.basename(String(name)) === 'inbox-token')) return;
    scheduleChange();
  });
  if (watcher) watcher.on('error', () => {});

  const deliverOpts = deliverRun ? { run: deliverRun } : {};
  const replyRun = discussReplyRun || (deliverRun ? null : undefined);
  const discussPoller = (!isHub && replyRun !== null && (hasSender || discussReplyRun))
    ? createDiscussReplyPoller({
        home,
        senderHandle: hasSender ? senderHandle.trim() : null,
        ...(replyRun ? { run: replyRun } : {}),
        intervalMs: discussPollMs,
        onUpdated: () => scheduleChange(),
      })
    : null;
  if (discussPoller) discussPoller.start();

  async function resolveDeliverOpts() {
    if (hasSender) return deliverOpts;
    if (!autoResolveSender) return null;
    const from = await resolveSenderTerminal({ home, ...(deliverRun ? { run: deliverRun } : {}) });
    if (!from) return null;
    return { ...deliverOpts, from };
  }

  async function handleAnswer(id, req, res) {
    const body = await readBody(req);
    const annotations = normalizeAnnotations(body.annotations);
    const rawText = typeof body.text === 'string' ? body.text.trim() : '';
    const text = rawText || (annotations.length ? `See ${annotations.length} inline annotation${annotations.length === 1 ? '' : 's'}` : '');
    if (!text) return sendJson(res, 400, { error: 'empty_text' });
    const claim = await claimAnswer(id, text, { annotations });
    if (!claim.ok) {
      if (claim.reason === 'not_found') return sendJson(res, 404, { error: 'not_found' });
      return sendJson(res, 409, { reason: 'not_claimable', item: await getItem(id) });
    }
    let result;
    if (claim.item.route?.kind === 'outside_ask') {
      const effOpts = await resolveDeliverOpts();
      if (!effOpts) {
        result = { ok: false, message_id: null, error: NO_SENDER_ERROR }; // orca is not called
      } else {
        try {
          result = await deliver(claim.item, effOpts);
        } catch (err) {
          result = { ok: false, message_id: null, error: String(err?.message || err) };
        }
      }
    } else {
      try {
        result = await deliver(claim.item, deliverOpts);
      } catch (err) {
        result = { ok: false, message_id: null, error: String(err?.message || err) };
      }
    }
    const item = await recordDelivery(id, result);
    return sendJson(res, 200, { item });
  }

  async function handleSideChat(id, req, res, method) {
    if (method === 'DELETE') {
      const r = await resetSideChat(id).catch((e) => ({ ok: false, reason: String(e?.message || e) }));
      return sendJson(res, r.ok ? 200 : 409, r);
    }
    const body = await readBody(req);
    const text = typeof body.text === 'string' ? body.text.trim() : '';
    if (!text) return sendJson(res, 400, { error: 'empty_text' });
    const r = await startSideChat(id, text, { provider: typeof body.provider === 'string' ? body.provider : '' });
    if (!r.ok) return sendJson(res, r.reason === 'not_found' ? 404 : 409, r);
    return sendJson(res, 200, r);
  }

  async function handleClose(id, req, res) {
    const body = await readBody(req);
    if (!(await getItem(id))) return sendJson(res, 404, { error: 'not_found' });
    const reason = typeof body.reason === 'string' && body.reason.trim() ? body.reason.trim() : null;
    try {
      const item = await closeItem(id, reason, { onlyClaimable: true });
      return sendJson(res, 200, { item });
    } catch (err) {
      if (err?.code === 'NOT_CLOSABLE') return sendJson(res, 409, { reason: 'not_closable', item: err.item });
      throw err;
    }
  }

  async function handleDiscuss(id, req, res) {
    const body = await readBody(req);
    const annotations = normalizeAnnotations(body.annotations);
    const rawText = typeof body.text === 'string' ? body.text.trim() : '';
    const text = rawText || (annotations.length ? `See ${annotations.length} inline annotation${annotations.length === 1 ? '' : 's'}` : '');
    if (!text) return sendJson(res, 400, { error: 'empty_text' });
    const app = await appendDiscuss(id, text, { annotations });
    if (!app.ok) {
      if (app.reason === 'not_found') return sendJson(res, 404, { error: 'not_found' });
      return sendJson(res, 409, { reason: app.reason, item: app.item || await getItem(id) });
    }
    let result;
    const effOpts = await resolveDeliverOpts();
    if (!effOpts) {
      result = { ok: false, message_id: null, error: NO_SENDER_ERROR };
    } else {
      try {
        result = await deliverDiscuss(app.item, text, { ...effOpts, annotations });
      } catch (err) {
        result = { ok: false, message_id: null, error: String(err?.message || err) };
      }
    }
    const item = await recordDiscussDelivery(id, app.message.id, {
      ...result,
      sender_handle: hasSender ? senderHandle.trim() : null,
    });
    return sendJson(res, 200, { item, message: app.message });
  }

  async function readSnapshotSafe(item) {
    const snap = item?.detail_snapshot;
    if (!snap || typeof snap !== 'object' || typeof snap.file !== 'string' || !snap.file) return null;
    if (snap.file.includes('/') || snap.file.includes('\\') || snap.file.includes('..')) return null;
    const escDir = await realOrNull(path.join(home, 'escalations'));
    if (!escDir) return null;
    const snapReal = await realOrNull(path.join(escDir, snap.file));
    if (!snapReal || !isInside(snapReal, escDir)) return null;
    try {
      const st = await fsp.stat(snapReal);
      if (!st.isFile() || st.size > MAX_IMAGE_BYTES) return null;
      const data = await fsp.readFile(snapReal);
      return { data, sha256: typeof snap.sha256 === 'string' ? snap.sha256 : sha256Hex(data), captured_at: snap.captured_at ?? null };
    } catch {
      return null;
    }
  }

  async function readLiveDetail(item) {
    if (typeof item.detail_path !== 'string' || !item.detail_path) return { error: 'no_detail', status: 404 };
    const real = await realOrNull(item.detail_path);
    if (!real) return { error: 'detail_missing', status: 404 };
    const roots = await allowedRoots(home, item);
    if (!roots.some((r) => isInside(real, r))) return { error: 'forbidden_path', status: 403 };
    try {
      const st = await fsp.stat(real);
      const isImg = Boolean(imageMimeFor(real));
      const maxLen = isImg ? MAX_IMAGE_BYTES : MAX_TEXT_ARTIFACT_BYTES;
      if (!st.isFile() || st.size > maxLen) return { error: 'detail_missing', status: 404 };
      const data = await fsp.readFile(real);
      return { ok: true, real, data, sha256: sha256Hex(data) };
    } catch {
      return { error: 'detail_missing', status: 404 };
    }
  }

  async function handleDetail(id, url, res) {
    const item = await getItem(id);
    if (!item) return sendJson(res, 404, { error: 'not_found' });
    if (typeof item.detail_path !== 'string' || !item.detail_path) return sendJson(res, 404, { error: 'no_detail' });
    const wantVersion = url.searchParams.get('version') === 'sent' ? 'sent' : 'current';
    const wantMeta = url.searchParams.get('meta') === '1';

    const live = await readLiveDetail(item);
    if (live.error === 'forbidden_path') return sendJson(res, 403, { error: 'forbidden_path' });
    const snap = await readSnapshotSafe(item);

    const sentSha = item.detail_snapshot?.sha256 || snap?.sha256 || null;
    const currentSha = live.ok ? live.sha256 : null;
    const snapshotAvailable = Boolean(snap);
    const stale = Boolean(sentSha && (!live.ok || (currentSha && currentSha !== sentSha)));
    const filename = path.basename(item.detail_path);
    const kind = artifactKindFor(item.detail_path);
    const imgMime = imageMimeFor(item.detail_path);
    const isHtml = kind === 'html';
    const contentType = imgMime || (isHtml ? 'text/html; charset=utf-8' : 'text/plain; charset=utf-8');
    const editable = Boolean(live.ok && isEditableMarkdownPath(item.detail_path));

    if (wantMeta) {
      let checklist = null;
      let owner_meta = null;
      if (editable && live.ok) {
        const text = live.data.toString('utf8');
        checklist = parseChecklist(text);
        owner_meta = parseOwnerMetadata(text);
      }
      return sendJson(res, 200, {
        detail_path: item.detail_path,
        filename,
        kind,
        content_type: contentType,
        editable,
        checklist,
        owner_meta,
        stale,
        snapshot_available: snapshotAvailable,
        live_exists: Boolean(live.ok),
        sent_sha256: sentSha,
        current_sha256: currentSha,
        captured_at: item.detail_snapshot?.captured_at ?? null,
        version: wantVersion,
      });
    }

    let data;
    if (wantVersion === 'sent') {
      if (!snap) return sendJson(res, 404, { error: 'no_snapshot' });
      data = snap.data;
    } else {
      if (!live.ok) {
        return sendJson(res, live.status || 404, { error: live.error || 'detail_missing', snapshot_available: snapshotAvailable });
      }
      data = live.data;
    }

    const headers = {
      'content-type': contentType,
      'cache-control': 'no-store',
      'x-content-type-options': 'nosniff',
      // Untrusted page content: run it in an opaque origin so its scripts cannot call the API.
      'content-security-policy': imgMime ? IMAGE_CSP : DETAIL_CSP,
      'referrer-policy': 'no-referrer',
      'x-detail-version': wantVersion,
      'x-detail-stale': stale ? '1' : '0',
      'x-detail-snapshot-available': snapshotAvailable ? '1' : '0',
      'x-detail-editable': editable ? '1' : '0',
      'x-detail-filename': filename,
    };
    if (currentSha) headers['x-detail-current-sha256'] = currentSha;
    if (sentSha) headers['x-detail-sent-sha256'] = sentSha;
    if (item.detail_snapshot?.captured_at) headers['x-detail-captured-at'] = String(item.detail_snapshot.captured_at);
    if (!live.ok) headers['x-detail-live-missing'] = '1';

    res.writeHead(200, headers);
    res.end(data);
  }

  async function handleDetailEdit(id, req, res) {
    const body = await readBody(req, MAX_DOC_EDIT_BODY);
    if (typeof body.content !== 'string') return sendJson(res, 400, { error: 'invalid_content' });
    const baseSha = typeof body.base_sha256 === 'string' ? body.base_sha256.trim() : '';
    if (!baseSha) return sendJson(res, 400, { error: 'missing_base_sha256' });
    const action = body.action === undefined ? 'save' : String(body.action);
    if (!['save', 'answer', 'discuss'].includes(action)) {
      return sendJson(res, 400, { error: 'invalid_action' });
    }
    const item = await getItem(id);
    if (!item) return sendJson(res, 404, { error: 'not_found' });
    if (typeof item.detail_path !== 'string' || !item.detail_path) {
      return sendJson(res, 404, { error: 'no_detail' });
    }
    if (!isEditableMarkdownPath(item.detail_path)) {
      return sendJson(res, 403, { error: 'not_editable' });
    }
    const live = await readLiveDetail(item);
    if (live.error === 'forbidden_path') return sendJson(res, 403, { error: 'forbidden_path' });
    if (!live.ok) return sendJson(res, live.status || 404, { error: live.error || 'detail_missing' });
    if (live.sha256 !== baseSha) {
      return sendJson(res, 409, {
        error: 'conflict',
        current_sha256: live.sha256,
        expected_sha256: baseSha,
      });
    }

    const snap = await readSnapshotSafe(item);
    const baselineText = snap ? snap.data.toString('utf8') : live.data.toString('utf8');
    const filename = path.basename(item.detail_path);
    const diff = computeUnifiedDiff(baselineText, body.content, {
      fromLabel: 'a/' + filename,
      toLabel: 'b/' + filename,
    });

    await writeFileAtomicUtf8(live.real, body.content);
    const revision = await saveRevisionCopy(home, id, body.content);
    const nextSha = sha256Hex(Buffer.from(body.content, 'utf8'));
    const checklist = parseChecklist(body.content);

    if (action === 'save') {
      return sendJson(res, 200, {
        ok: true,
        sha256: nextSha,
        revision: revision.file,
        rev: revision.rev,
        diff,
        checklist,
      });
    }

    const annotations = normalizeAnnotations(body.annotations);
    const rawNote = typeof body.note === 'string' ? body.note.trim() : '';
    const text = rawNote || `Updated ${filename} (see attached diff)`;

    if (action === 'answer') {
      const claim = await claimAnswer(id, text, { annotations, doc_diff: diff });
      if (!claim.ok) {
        if (claim.reason === 'not_found') return sendJson(res, 404, { error: 'not_found' });
        return sendJson(res, 409, { reason: 'not_claimable', item: await getItem(id), sha256: nextSha, revision: revision.file, diff });
      }
      let result;
      if (claim.item.route?.kind === 'outside_ask') {
        const effOpts = await resolveDeliverOpts();
        if (!effOpts) {
          result = { ok: false, message_id: null, error: NO_SENDER_ERROR };
        } else {
          try {
            result = await deliver(claim.item, effOpts);
          } catch (err) {
            result = { ok: false, message_id: null, error: String(err?.message || err) };
          }
        }
      } else {
        try {
          result = await deliver(claim.item, deliverOpts);
        } catch (err) {
          result = { ok: false, message_id: null, error: String(err?.message || err) };
        }
      }
      const updatedItem = await recordDelivery(id, result);
      return sendJson(res, 200, {
        ok: true,
        item: updatedItem,
        sha256: nextSha,
        revision: revision.file,
        rev: revision.rev,
        diff,
        checklist,
      });
    }

    // action === 'discuss'
    const app = await appendDiscuss(id, text, { annotations, doc_diff: diff });
    if (!app.ok) {
      if (app.reason === 'not_found') return sendJson(res, 404, { error: 'not_found' });
      return sendJson(res, 409, { reason: app.reason, item: app.item || await getItem(id), sha256: nextSha, revision: revision.file, diff });
    }
    let result;
    const effOpts = await resolveDeliverOpts();
    if (!effOpts) {
      result = { ok: false, message_id: null, error: NO_SENDER_ERROR };
    } else {
      try {
        result = await deliverDiscuss(app.item, text, { ...effOpts, annotations, doc_diff: diff });
      } catch (err) {
        result = { ok: false, message_id: null, error: String(err?.message || err) };
      }
    }
    const updatedItem = await recordDiscussDelivery(id, app.message.id, {
      ...result,
      sender_handle: hasSender ? senderHandle.trim() : null,
    });
    return sendJson(res, 200, {
      ok: true,
      item: updatedItem,
      message: app.message,
      sha256: nextSha,
      revision: revision.file,
      rev: revision.rev,
      diff,
      checklist,
    });
  }

  async function handleChecklistToggle(id, req, res) {
    const body = await readBody(req);
    const lineIndex = body.line_index;
    const checked = body.checked;
    const baseSha = typeof body.base_sha256 === 'string' ? body.base_sha256.trim() : '';
    if (!Number.isInteger(lineIndex) || lineIndex < 0) return sendJson(res, 400, { error: 'bad_line_index' });
    if (typeof checked !== 'boolean') return sendJson(res, 400, { error: 'bad_checked' });
    if (!baseSha) return sendJson(res, 400, { error: 'missing_base_sha256' });

    const item = await getItem(id);
    if (!item) return sendJson(res, 404, { error: 'not_found' });
    if (typeof item.detail_path !== 'string' || !item.detail_path) {
      return sendJson(res, 404, { error: 'no_detail' });
    }
    if (!isEditableMarkdownPath(item.detail_path)) {
      return sendJson(res, 403, { error: 'not_editable' });
    }
    const live = await readLiveDetail(item);
    if (live.error === 'forbidden_path') return sendJson(res, 403, { error: 'forbidden_path' });
    if (!live.ok) return sendJson(res, live.status || 404, { error: live.error || 'detail_missing' });
    if (live.sha256 !== baseSha) {
      return sendJson(res, 409, {
        error: 'conflict',
        current_sha256: live.sha256,
        expected_sha256: baseSha,
      });
    }

    const toggled = toggleChecklistLine(live.data.toString('utf8'), lineIndex, checked);
    if (!toggled.ok) return sendJson(res, 400, { error: toggled.error });

    await writeFileAtomicUtf8(live.real, toggled.content);
    const nextSha = sha256Hex(Buffer.from(toggled.content, 'utf8'));
    return sendJson(res, 200, {
      ok: true,
      sha256: nextSha,
      line_index: lineIndex,
      checked,
      changed: toggled.changed,
      checklist: toggled.checklist,
    });
  }

  async function handleTriage(id, req, res) {
    const body = await readBody(req);
    try {
      const item = await updateItemTriage(id, {
        triage_status: body.triage_status,
        pinned: body.pinned,
      });
      return sendJson(res, 200, { item });
    } catch (err) {
      if (err?.code === 'NOT_FOUND') return sendJson(res, 404, { error: 'not_found' });
      if (err?.code === 'BAD_VALUE') return sendJson(res, 400, { error: err.message });
      throw err;
    }
  }

  async function handleOptionImage(id, url, res) {
    const item = await getItem(id);
    if (!item) return sendJson(res, 404, { error: 'not_found' });
    const idx = Number(url.searchParams.get('idx'));
    const opts = Array.isArray(item.options) ? item.options : [];
    if (!Number.isInteger(idx) || idx < 0 || idx >= opts.length) return sendJson(res, 404, { error: 'no_option' });
    const opt = opts[idx];
    if (!opt || typeof opt !== 'object' || typeof opt.image_path !== 'string' || !opt.image_path) {
      return sendJson(res, 404, { error: 'no_option_image' });
    }
    const real = await realOrNull(opt.image_path);
    if (!real) return sendJson(res, 404, { error: 'image_missing' });
    const roots = await allowedRoots(home, item);
    if (!roots.some((r) => isInside(real, r))) return sendJson(res, 403, { error: 'forbidden_path' });
    const mime = imageMimeFor(real);
    if (!mime) return sendJson(res, 415, { error: 'unsupported_media_type' });
    let data;
    try {
      const st = await fsp.stat(real);
      if (!st.isFile() || st.size > MAX_IMAGE_BYTES) return sendJson(res, 404, { error: 'image_missing' });
      data = await fsp.readFile(real);
    } catch {
      return sendJson(res, 404, { error: 'image_missing' });
    }
    res.writeHead(200, {
      'content-type': mime,
      'cache-control': 'no-store',
      'x-content-type-options': 'nosniff',
      'content-security-policy': IMAGE_CSP,
      'referrer-policy': 'no-referrer',
    });
    res.end(data);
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
        if (!st.isFile() || st.size > MAX_TEXT_ARTIFACT_BYTES) continue;
        const text = await fsp.readFile(real, 'utf8');
        return { found: true, diff_path: real, text };
      } catch {
        continue;
      }
    }
    return { found: false, diff_path: null, text: '' };
  }

  async function handleItemGuidedReview(id, url, res) {
    const item = await getItem(id);
    if (!item) return sendJson(res, 404, { error: 'not_found' });
    if (typeof item.detail_path !== 'string' || !item.detail_path) return sendJson(res, 404, { error: 'no_detail' });
    const wantVersion = url.searchParams.get('version') === 'sent' ? 'sent' : 'current';
    const roots = await allowedRoots(home, item);
    let rawText;
    let reviewDir = path.dirname(item.detail_path);
    if (wantVersion === 'sent') {
      const snap = await readSnapshotSafe(item);
      if (!snap) return sendJson(res, 404, { error: 'no_snapshot' });
      rawText = snap.data.toString('utf8');
    } else {
      const live = await readLiveDetail(item);
      if (!live.ok) return sendJson(res, live.status || 404, { error: live.error || 'detail_missing' });
      rawText = live.data.toString('utf8');
      reviewDir = path.dirname(live.real);
    }
    const parsed = parseGuidedReview(rawText);
    if (!parsed.ok) return sendJson(res, 400, { error: 'invalid_guided_review', message: parsed.error });
    const diffRes = await resolveDiffForGuidedReview(parsed.review, reviewDir, roots);
    if (diffRes.forbidden) return sendJson(res, 403, { error: 'forbidden_path' });
    const coverage = verifyGuidedReviewCoverage(parsed.review, diffRes.text);
    return sendJson(res, 200, {
      review: parsed.review,
      coverage,
      diff_found: diffRes.found,
      diff_path: diffRes.diff_path,
      version: wantVersion,
    });
  }

  async function handleMissionGuidedReview(slug, mid, url, res) {
    const d = await missionDetail(slug, mid, { home, listItems });
    if (!d) return sendJson(res, 404, { error: 'not_found' });
    const idxParam = url.searchParams.get('idx');
    let art;
    if (idxParam !== null) {
      const idx = Number(idxParam);
      if (!Number.isInteger(idx) || idx < 0 || idx >= d.artifacts.length) return sendJson(res, 404, { error: 'no_artifact' });
      art = d.artifacts[idx];
    } else {
      art = d.artifacts.find((a) => a.kind === 'path' && /guided_review\.json$/i.test(String(a.value || '')));
    }
    if (!art || art.kind !== 'path') return sendJson(res, 404, { error: 'no_guided_review' });
    const real = await realOrNull(art.value);
    if (!real) return sendJson(res, 404, { error: 'artifact_missing' });
    const roots = await allowedMissionRoots(home, slug, mid);
    if (!roots.some((r) => isInside(real, r))) return sendJson(res, 403, { error: 'forbidden_path' });
    let rawText;
    try {
      const st = await fsp.stat(real);
      if (!st.isFile() || st.size > MAX_TEXT_ARTIFACT_BYTES) return sendJson(res, 404, { error: 'artifact_missing' });
      rawText = await fsp.readFile(real, 'utf8');
    } catch {
      return sendJson(res, 404, { error: 'artifact_missing' });
    }
    const parsed = parseGuidedReview(rawText);
    if (!parsed.ok) return sendJson(res, 400, { error: 'invalid_guided_review', message: parsed.error });
    const diffRes = await resolveDiffForGuidedReview(parsed.review, path.dirname(real), roots);
    if (diffRes.forbidden) return sendJson(res, 403, { error: 'forbidden_path' });
    const coverage = verifyGuidedReviewCoverage(parsed.review, diffRes.text);
    return sendJson(res, 200, {
      review: parsed.review,
      coverage,
      diff_found: diffRes.found,
      diff_path: diffRes.diff_path,
    });
  }

  function handleEvents(req, res) {
    res.writeHead(200, {
      'content-type': 'text/event-stream; charset=utf-8',
      'cache-control': 'no-store',
      connection: 'keep-alive',
      'x-accel-buffering': 'no',
    });
    res.write(': connected\n\n');
    clients.add(res);
    sseStreams.add(res);
    req.on('close', () => {
      clients.delete(res);
      sseStreams.delete(res);
    });
  }

  async function route(req, res) {
    const url = new URL(req.url, 'http://127.0.0.1');
    const p = url.pathname;
    const method = req.method;

    if (method === 'GET' && p === '/healthz') {
      return sendJson(res, 200, { ok: true, mode, version: build.version, commit: build.commit });
    }

    if (!hostOk(req.headers.host, { mode, allowedHosts }) || !originOk(req.headers.origin, { mode, hostHeader: req.headers.host })) {
      return sendJson(res, 403, { error: 'bad_origin' });
    }

    // Bridge-authenticated fleet ingestion & command routes (Hub mode only).
    if (isHub && (p === '/api/fleet/heartbeat' || p === '/api/fleet/sync' || p === '/api/fleet/commands/stream' || /^\/api\/fleet\/commands\/[^/]+\/ack$/.test(p))) {
      const bTok = bearerOrHeader(req, 'x-bridge-token');
      if (!tokenEquals(bTok, bridgeToken)) return sendJson(res, 403, { error: 'bad_bridge_token' });
      try {
        if (p === '/api/fleet/commands/stream') {
          if (method !== 'GET') return sendJson(res, 405, { error: 'method_not_allowed' });
          const mid = (url.searchParams.get('machine_id') || '').trim();
          if (!isValidMachineId(mid)) return sendJson(res, 400, { error: 'invalid_machine_id' });
          res.writeHead(200, {
            'content-type': 'text/event-stream; charset=utf-8',
            'cache-control': 'no-store',
            connection: 'keep-alive',
            'x-accel-buffering': 'no',
          });
          res.write(': connected\n\n');
          sseStreams.add(res);
          const detach = relay.attachStream(mid, res);
          req.on('close', () => {
            sseStreams.delete(res);
            detach();
          });
          return;
        }
        if (method !== 'POST') return sendJson(res, 405, { error: 'method_not_allowed' });
        const ackM = /^\/api\/fleet\/commands\/([^/]+)\/ack$/.exec(p);
        if (ackM) {
          const cmdId = decodeURIComponent(ackM[1]);
          const body = await readBody(req, MAX_ACK_BODY);
          const cmd = await relay.ack(body.machine_id, cmdId, { ok: body.ok === true, result: body.result ?? null, error: body.error ?? null });
          scheduleChange();
          return sendJson(res, 200, { ok: true, command: cmd });
        }
        if (p === '/api/fleet/heartbeat') {
          const body = await readBody(req, MAX_BODY);
          const out = await ingestHeartbeat(home, body, hubOpts);
          if (out.changed) {
            scheduleChange();
            scheduler.runAutoDispatch().catch(() => {});
            triggerPushCheck();
          }
          const pending_commands = await relay.claimPending(out.machine.id);
          return sendJson(res, 200, { ...out, pending_commands });
        }
        const body = await readBody(req, MAX_SYNC_BODY);
        const out = await ingestSync(home, body, hubOpts);
        scheduleChange();
        scheduler.runAutoDispatch().catch(() => {});
        triggerPushCheck();
        return sendJson(res, 200, out);
      } catch (err) {
        if (err?.code === 'BAD_VALUE') return sendJson(res, 400, { error: String(err.message) });
        if (err?.code === 'NOT_FOUND') return sendJson(res, 404, { error: String(err.message) });
        throw err;
      }
    }

    if (method === 'GET' && p === '/manifest.webmanifest') {
      const qTok = url.searchParams.get('t');
      const hasValidTok = Boolean(qTok && tokenEquals(qTok, token));
      const manifest = {
        name: 'Factory Mission Control',
        short_name: 'Factory',
        description: 'Mission Pipeline control plane for Orca',
        start_url: hasValidTok ? `/?t=${encodeURIComponent(qTok)}` : '/',
        scope: '/',
        display: 'standalone',
        background_color: '#090b10',
        theme_color: '#4f46e5',
        icons: [
          { src: '/icon-192.png', sizes: '192x192', type: 'image/png', purpose: 'any maskable' },
          { src: '/icon-512.png', sizes: '512x512', type: 'image/png', purpose: 'any maskable' },
          { src: '/icon.svg', sizes: 'any', type: 'image/svg+xml', purpose: 'any' },
        ],
      };
      res.writeHead(200, {
        'content-type': 'application/manifest+json; charset=utf-8',
        'cache-control': hasValidTok ? 'no-store' : 'public, max-age=3600',
        'referrer-policy': 'no-referrer',
      });
      return res.end(JSON.stringify(manifest, null, 2));
    }

    if (method === 'GET' && Object.prototype.hasOwnProperty.call(STATIC_ASSETS, p)) {
      const asset = STATIC_ASSETS[p];
      let bytes;
      try {
        bytes = await fsp.readFile(path.join(PUBLIC_DIR, asset.file));
      } catch {
        return sendJson(res, 404, { error: 'not_found' });
      }
      res.writeHead(200, {
        'content-type': asset.contentType,
        'cache-control': 'public, max-age=86400',
        'referrer-policy': 'no-referrer',
      });
      return res.end(bytes);
    }

    if (method === 'GET' && p === '/') {
      if (!tokenEquals(url.searchParams.get('t'), token)) {
        res.writeHead(403, { 'content-type': 'text/plain; charset=utf-8' });
        return res.end('forbidden: open the URL with ?t=<token>\n');
      }
      let html;
      try {
        html = await fsp.readFile(INDEX_HTML);
      } catch {
        res.writeHead(500, { 'content-type': 'text/plain; charset=utf-8' });
        return res.end('inbox/public/index.html is missing\n');
      }
      res.writeHead(200, { 'content-type': 'text/html; charset=utf-8', 'cache-control': 'no-store', 'referrer-policy': 'no-referrer' });
      return res.end(html);
    }

    if (!p.startsWith('/api/')) return sendJson(res, 404, { error: 'not_found' });

    // Unauthenticated mobile pairing exchange (Hub mode only, rate-limited per IP).
    if (p === '/api/mobile/pair/exchange') {
      if (!isHub) return sendJson(res, 501, { error: 'hub_mode_only' });
      if (method !== 'POST') return sendJson(res, 405, { error: 'method_not_allowed' });
      const ip = pairLimiter.getKey(req);
      const rl = pairLimiter.consume(ip);
      if (!rl.allowed) {
        return sendJson(res, 429, { error: 'rate_limited', retry_after: rl.retryAfterSec }, { 'retry-after': String(rl.retryAfterSec) });
      }
      const body = await readBody(req);
      try {
        const result = await exchangePairing(home, body, { now });
        return sendJson(res, 200, result);
      } catch (err) {
        if (err?.code === 'INVALID_CODE' || err?.code === 'EXPIRED_CODE') {
          return sendJson(res, 401, { error: err.code.toLowerCase(), message: String(err.message) });
        }
        if (err?.code === 'BAD_VALUE') {
          return sendJson(res, 400, { error: String(err.message) });
        }
        throw err;
      }
    }

    // Auth rate-limit check in Hub mode (blocks brute-force token guessing).
    const clientIp = isHub ? authLimiter.getKey(req) : null;
    if (isHub) {
      const authRl = authLimiter.check(clientIp);
      if (authRl.limited) {
        return sendJson(res, 429, { error: 'rate_limited', retry_after: authRl.retryAfterSec }, { 'retry-after': String(authRl.retryAfterSec) });
      }
    }

    // Token: X-Inbox-Token header (or ?t= on GET/HEAD), plus Authorization: Bearer <device_token> in Hub mode.
    const headerTok = req.headers['x-inbox-token'];
    const isMutating = method === 'POST' || method === 'PATCH' || method === 'PUT' || method === 'DELETE';
    const isDashboardAuth = isMutating
      ? tokenEquals(headerTok, token)
      : tokenEquals(headerTok, token) || tokenEquals(url.searchParams.get('t'), token);
    let authedDevice = null;
    if (!isDashboardAuth && isHub) {
      const authHdr = req.headers.authorization;
      const bearer = typeof authHdr === 'string' && /^Bearer\s+/i.test(authHdr)
        ? authHdr.replace(/^Bearer\s+/i, '').trim()
        : null;
      if (bearer) {
        authedDevice = await verifyDeviceToken(home, bearer, { now });
      }
    }
    if (!isDashboardAuth && !authedDevice) {
      if (isHub) authLimiter.record(clientIp);
      return sendJson(res, 403, { error: 'bad_token' });
    }

    // Mobile pairing, bootstrap & device management routes (Hub mode).
    if (p === '/api/mobile/bootstrap') {
      if (!isHub) return sendJson(res, 501, { error: 'hub_mode_only' });
      if (method !== 'GET') return sendJson(res, 405, { error: 'method_not_allowed' });
      return sendJson(res, 200, {
        api_version: API_VERSION,
        mode: 'hub',
        build,
        features: { push: pushEnabled, transfer: true, queue: true, artifacts: true, ota: true },
        device: authedDevice,
      });
    }
    if (p === '/api/mobile/release') {
      if (!isHub) return sendJson(res, 501, { error: 'hub_mode_only' });
      if (method === 'GET') {
        const release = await getLatestRelease(home);
        return sendJson(res, 200, { release });
      }
      if (method === 'POST') {
        if (!isDashboardAuth) return sendJson(res, 403, { error: 'dashboard_token_required' });
        const version = String(req.headers['x-app-version'] || url.searchParams.get('version') || '');
        const buildNumber = String(req.headers['x-app-build'] || url.searchParams.get('build') || '');
        const notes = String(req.headers['x-app-notes'] || url.searchParams.get('notes') || '');
        try {
          const release = await saveReleaseStream(home, req, { version, buildNumber, notes, now });
          return sendJson(res, 200, { ok: true, release });
        } catch (err) {
          if (err?.code === 'BAD_VALUE') return sendJson(res, 400, { error: String(err.message) });
          if (err?.code === 'TOO_LARGE') return sendJson(res, 413, { error: String(err.message) });
          throw err;
        }
      }
      return sendJson(res, 405, { error: 'method_not_allowed' });
    }
    if (p === '/api/mobile/release/download') {
      if (!isHub) return sendJson(res, 501, { error: 'hub_mode_only' });
      if (method !== 'GET') return sendJson(res, 405, { error: 'method_not_allowed' });
      const release = await getLatestRelease(home);
      if (!release) return sendJson(res, 404, { error: 'no_release' });
      const apkPath = getReleaseApkPath(home);
      res.writeHead(200, {
        'Content-Type': 'application/vnd.android.package-archive',
        'Content-Length': String(release.size_bytes),
        'Content-Disposition': `attachment; filename="${release.filename}"`,
        'X-App-Version': release.version,
        'X-App-Build': String(release.build_number),
        'X-App-Sha256': release.sha256,
        'Cache-Control': 'no-store',
      });
      const rs = fs.createReadStream(apkPath);
      rs.on('error', () => {
        if (!res.headersSent) sendJson(res, 500, { error: 'read_failed' });
        else res.destroy();
      });
      rs.pipe(res);
      return;
    }
    if (p === '/api/mobile/pair/start') {
      if (!isHub) return sendJson(res, 501, { error: 'hub_mode_only' });
      if (method !== 'POST') return sendJson(res, 405, { error: 'method_not_allowed' });
      if (!isDashboardAuth) return sendJson(res, 403, { error: 'dashboard_token_required' });
      const body = await readBody(req);
      const fwdProto = trustProxy && typeof req.headers['x-forwarded-proto'] === 'string'
        ? req.headers['x-forwarded-proto'].split(',')[0].trim()
        : '';
      const proto = fwdProto === 'https' || fwdProto === 'http' ? fwdProto : 'http';
      const defaultHubUrl = req.headers.host ? `${proto}://${req.headers.host}` : '';
      const hubUrl = typeof body.hub_url === 'string' && body.hub_url.trim() ? body.hub_url.trim() : defaultHubUrl;
      const ttlMs = typeof body.ttl_ms === 'number' && body.ttl_ms > 0 ? body.ttl_ms : undefined;
      return sendJson(res, 200, startPairing({ hubUrl, ttlMs, now }));
    }
    if (p === '/api/mobile/devices') {
      if (!isHub) return sendJson(res, 501, { error: 'hub_mode_only' });
      if (method !== 'GET') return sendJson(res, 405, { error: 'method_not_allowed' });
      if (!isDashboardAuth) return sendJson(res, 403, { error: 'dashboard_token_required' });
      return sendJson(res, 200, { devices: await listDevices(home) });
    }
    if (p === '/api/mobile/devices/me') {
      if (!isHub) return sendJson(res, 501, { error: 'hub_mode_only' });
      if (method !== 'POST') return sendJson(res, 405, { error: 'method_not_allowed' });
      if (!authedDevice) return sendJson(res, 403, { error: 'device_token_required' });
      const body = await readBody(req);
      try {
        const device = await updateDevice(home, authedDevice.id, body, { now });
        return sendJson(res, 200, { ok: true, device });
      } catch (err) {
        if (err?.code === 'NOT_FOUND') return sendJson(res, 404, { error: String(err.message) });
        if (err?.code === 'REVOKED') return sendJson(res, 403, { error: 'device_revoked' });
        if (err?.code === 'BAD_VALUE') return sendJson(res, 400, { error: String(err.message) });
        throw err;
      }
    }
    const devRevoke = /^\/api\/mobile\/devices\/([^/]+)\/revoke$/.exec(p);
    if (devRevoke) {
      if (!isHub) return sendJson(res, 501, { error: 'hub_mode_only' });
      if (method !== 'POST') return sendJson(res, 405, { error: 'method_not_allowed' });
      if (!isDashboardAuth) return sendJson(res, 403, { error: 'dashboard_token_required' });
      let deviceId;
      try {
        deviceId = decodeURIComponent(devRevoke[1]);
      } catch {
        return sendJson(res, 404, { error: 'not_found' });
      }
      try {
        const device = await revokeDevice(home, deviceId, { now });
        return sendJson(res, 200, { ok: true, device });
      } catch (err) {
        if (err?.code === 'NOT_FOUND') return sendJson(res, 404, { error: String(err.message) });
        if (err?.code === 'BAD_VALUE') return sendJson(res, 400, { error: String(err.message) });
        throw err;
      }
    }

    if (method === 'GET' && p === '/api/fleet/machines') {
      if (!isHub) return sendJson(res, 200, { mode: 'local', machines: [] });
      return sendJson(res, 200, { mode: 'hub', machines: await listMachines(home, hubOpts) });
    }
    if (method === 'GET' && p === '/api/fleet/commands') {
      if (!isHub) return sendJson(res, 200, { commands: [] });
      const machineId = url.searchParams.get('machine') || null;
      return sendJson(res, 200, { commands: await relay.listCommands({ machineId }) });
    }
    if (method === 'GET' && p === '/api/fleet/transfers') {
      if (!isHub) return sendJson(res, 200, { transfers: {} });
      return sendJson(res, 200, { transfers: await readTransfers(home) });
    }
    if (p === '/api/fleet/scheduler') {
      if (!isHub) return sendJson(res, 501, { error: 'hub_mode_only' });
      if (method === 'GET') return sendJson(res, 200, { scheduler: await scheduler.getConfig() });
      if (method === 'POST') {
        const body = await readBody(req);
        try {
          const next = await scheduler.updateConfig(body);
          let dispatched = [];
          if (next.enabled || body.sweep === true) {
            const sweep = await scheduler.runAutoDispatch({ force: body.sweep === true, wait: body.wait === true });
            dispatched = sweep.dispatched || [];
          }
          return sendJson(res, 200, { ok: true, scheduler: next, dispatched });
        } catch (err) {
          if (err?.code === 'BAD_VALUE') return sendJson(res, 400, { error: String(err.message) });
          throw err;
        }
      }
      return sendJson(res, 405, { error: 'method_not_allowed' });
    }
    if (p === '/api/fleet/queue') {
      if (!isHub) return sendJson(res, 501, { error: 'hub_mode_only' });
      if (method === 'GET') {
        const includeClosed = url.searchParams.get('all') === '1';
        return sendJson(res, 200, {
          scheduler: await scheduler.getConfig(),
          queue: await scheduler.listQueue({ includeClosed }),
        });
      }
      if (method === 'POST') {
        const body = await readBody(req);
        try {
          const item = await scheduler.enqueueItem(body);
          const sweep = await scheduler.runAutoDispatch({ wait: true });
          const updated = (await scheduler.listQueue({ includeClosed: true })).find((x) => x.id === item.id) || item;
          return sendJson(res, 200, { ok: true, item: updated, auto_dispatched: sweep.dispatched || [] });
        } catch (err) {
          if (err?.code === 'BAD_VALUE') return sendJson(res, 400, { error: String(err.message) });
          throw err;
        }
      }
      return sendJson(res, 405, { error: 'method_not_allowed' });
    }
    const qAct = /^\/api\/fleet\/queue\/([^/]+)\/(assign|cancel)$/.exec(p);
    if (qAct) {
      if (method !== 'POST') return sendJson(res, 405, { error: 'method_not_allowed' });
      if (!isHub) return sendJson(res, 501, { error: 'hub_mode_only' });
      let qid;
      try {
        qid = decodeURIComponent(qAct[1]);
      } catch {
        return sendJson(res, 404, { error: 'not_found' });
      }
      try {
        if (qAct[2] === 'cancel') {
          return sendJson(res, 200, { ok: true, item: await scheduler.cancelItem(qid) });
        }
        const body = await readBody(req);
        const machineId = typeof body.machine_id === 'string' && body.machine_id.trim() ? body.machine_id.trim() : null;
        const resAssign = await scheduler.assignItem(qid, { machineId, wait: true });
        return sendJson(res, 200, { ok: true, item: resAssign.item, command_id: resAssign.command.id });
      } catch (err) {
        if (err?.code === 'NOT_FOUND') return sendJson(res, 404, { error: String(err.message) });
        if (err?.code === 'BAD_VALUE') return sendJson(res, 400, { error: String(err.message) });
        if (err?.code === 'CONFLICT' || err?.code === 'NO_CAPACITY' || err?.code === 'MACHINE_OFFLINE' || err?.code === 'MACHINE_DRAINING') {
          return sendJson(res, 409, { error: err.code.toLowerCase(), message: String(err.message) });
        }
        throw err;
      }
    }
    const mdDrain = /^\/api\/fleet\/machines\/([^/]+)\/drain$/.exec(p);
    if (mdDrain) {
      if (method !== 'POST') return sendJson(res, 405, { error: 'method_not_allowed' });
      if (!isHub) return sendJson(res, 501, { error: 'hub_mode_only' });
      let mid;
      try {
        mid = decodeURIComponent(mdDrain[1]);
      } catch {
        return sendJson(res, 404, { error: 'not_found' });
      }
      const body = await readBody(req);
      if (typeof body.draining !== 'boolean') return sendJson(res, 400, { error: 'draining_boolean_required' });
      return dispatchHubCommand(res, {
        machine_id: mid,
        type: 'set_drain',
        allowDraining: true,
        payload: { draining: body.draining, checkpoint: body.checkpoint === true },
      });
    }
    if (method === 'GET' && p === '/api/state') {
      const state = isHub
        ? await hubOverview(home, { ...hubOpts, machineFilter: url.searchParams.get('machine') || null })
        : await overview({ workerList, listItems, home });
      state.build = build;
      const etag = computeStateEtag(state);
      if (etagMatches(req.headers['if-none-match'], etag)) {
        res.writeHead(304, { etag, 'cache-control': 'no-cache' });
        return res.end();
      }
      return sendJson(res, 200, state, { etag });
    }
    if (method === 'POST' && p === '/api/watchdog/resume') {
      if (isHub) {
        const body = await readBody(req);
        const mid = typeof body.machine_id === 'string' ? body.machine_id.trim() : '';
        if (!mid) return sendJson(res, 400, { error: 'machine_id_required' });
        return dispatchHubCommand(res, { machine_id: mid, type: 'resume_watchdog', payload: {} });
      }
      return sendJson(res, 200, await resumeWatchdog(home));
    }
    if (p === '/api/provider') {
      if (method === 'GET') {
        if (isHub) return sendJson(res, 200, { provider: 'claude', source: 'hub', updated: null, providers: providerList() });
        return sendJson(res, 200, await readProvider(home));
      }
      if (method === 'POST') {
        const body = await readBody(req);
        const prov = normalizeProvider(body.provider);
        if (!isSupportedProvider(prov)) return sendJson(res, 400, { error: 'unsupported_provider' });
        const wantRestart = body.restart_coordinator === true;
        const force = body.force === true;
        if (isHub) {
          const mid = typeof body.machine_id === 'string' ? body.machine_id.trim() : '';
          if (mid && mid !== '__all__') {
            return dispatchHubCommand(res, {
              machine_id: mid,
              type: 'set_provider',
              payload: { provider: prov, restart_coordinator: wantRestart, force },
            });
          }
          const online = (await listMachines(home, hubOpts)).filter((m) => m.status === 'online');
          if (!online.length) return sendJson(res, 409, { error: 'no_online_machines' });
          if (online.length === 1) {
            return dispatchHubCommand(res, {
              machine_id: online[0].id,
              type: 'set_provider',
              payload: { provider: prov, restart_coordinator: wantRestart, force },
            });
          }
          const results = [];
          for (const m of online) {
            const cmd = await relay.dispatch({
              machine_id: m.id,
              type: 'set_provider',
              payload: { provider: prov, restart_coordinator: wantRestart, force },
              wait: true,
            });
            results.push({ machine_id: m.id, name: m.name, ok: cmd.status === 'acked', error: cmd.error || null });
          }
          return sendJson(res, 200, { ok: results.every((r) => r.ok), provider: prov, results });
        }
        try {
          const next = await writeProvider(prov, home);
          if (wantRestart) {
            const restart = await restartCoordinatorFn({ home, provider: prov, force });
            return sendJson(res, restart.ok ? 200 : 409, { ...next, restart });
          }
          return sendJson(res, 200, next);
        } catch (err) {
          if (err?.code === 'BAD_VALUE') return sendJson(res, 400, { error: String(err.message) });
          throw err;
        }
      }
      return sendJson(res, 405, { error: 'method_not_allowed' });
    }
    if (p === '/api/coordinator/chat') {
      if (method === 'GET') {
        if (isHub) {
          const ov = await hubOverview(home, { ...hubOpts, machineFilter: url.searchParams.get('machine') || null });
          return sendJson(res, 200, ov.coordinator_chat);
        }
        return sendJson(res, 200, await readCoordinatorChat(home));
      }
      if (method === 'POST') {
        const body = await readBody(req);
        const text = typeof body.text === 'string' ? body.text.trim() : '';
        if (!text) return sendJson(res, 400, { error: 'text_required' });
        if (isHub) {
          let targetMachine = typeof body.machine_id === 'string' ? body.machine_id.trim() : '';
          if (!targetMachine) {
            const machines = await listMachines(home, hubOpts);
            const online = machines.filter((m) => m.status !== 'offline');
            if (online.length === 1) targetMachine = online[0].id;
            else if (online.length === 0) return sendJson(res, 503, { error: 'no_online_machine' });
            else return sendJson(res, 400, { error: 'machine_id_required' });
          }
          return dispatchHubCommand(res, {
            machine_id: targetMachine,
            type: 'message_coordinator',
            payload: { text },
          });
        }
        const effOpts = await resolveDeliverOpts();
        if (!effOpts) return sendJson(res, 409, { error: NO_SENDER_ERROR });
        const app = await appendCoordinatorUserMessage(text, { home });
        if (!app.ok) return sendJson(res, 400, { error: app.reason });
        const dRes = await sendOutsideAsk({
          home,
          subject: 'Coordinator chat',
          body: coordinatorMessageBody(text, { thread: app.chat.thread }),
          ...effOpts,
        });
        const sender = effOpts.from || (hasSender ? senderHandle.trim() : null);
        const chat = await recordCoordinatorMessageDelivery(app.message.id, {
          home,
          ok: dRes.ok,
          message_id: dRes.message_id || null,
          error: dRes.error || null,
          sender_handle: sender,
        });
        scheduleChange();
        if (!dRes.ok) {
          return sendJson(res, 502, { ok: false, error: dRes.error || 'message_failed', message: app.message, chat });
        }
        return sendJson(res, 200, { ok: true, message_id: dRes.message_id, message: app.message, chat });
      }
      return sendJson(res, 405, { error: 'method_not_allowed' });
    }
    if (method === 'POST' && p === '/api/coordinator/restart') {
      const body = await readBody(req);
      const force = body.force === true;
      const rawProv = typeof body.provider === 'string' ? body.provider.trim() : '';
      const prov = rawProv ? normalizeProvider(rawProv) : '';
      if (rawProv && !isSupportedProvider(prov)) return sendJson(res, 400, { error: 'unsupported_provider' });
      if (isHub) {
        const mid = typeof body.machine_id === 'string' ? body.machine_id.trim() : '';
        if (!mid) return sendJson(res, 400, { error: 'machine_id_required' });
        return dispatchHubCommand(res, {
          machine_id: mid,
          type: 'restart_coordinator',
          payload: { provider: prov, force },
        });
      }
      const r = await restartCoordinatorFn({ home, provider: prov, force });
      return sendJson(res, r.ok ? 200 : 409, r);
    }
    if (p === '/api/defaults') {
      if (isHub) return sendJson(res, 200, { prefixes: {} });
      if (method === 'GET') return sendJson(res, 200, await readDefaults(home));
      if (method === 'POST') {
        const body = await readBody(req);
        try {
          const next = await updateDefault({
            prefix: body.prefix,
            repo: body.repo,
            base_branch: body.base_branch,
            remove: body.remove === true,
          }, home);
          return sendJson(res, 200, next);
        } catch (err) {
          if (err?.code === 'BAD_VALUE') return sendJson(res, 400, { error: String(err.message) });
          throw err;
        }
      }
      return sendJson(res, 405, { error: 'method_not_allowed' });
    }
    if (method === 'GET' && p === '/api/worktrees/stale') {
      const opts = workspacesRoot ? { home, workspacesRoot } : { home };
      return sendJson(res, 200, { worktrees: await listStaleWorktrees(opts) });
    }
    if (method === 'POST' && p === '/api/worktrees/cleanup') {
      if (isHub) return sendJson(res, 501, { error: 'not_supported_in_hub_mode' });
      const body = await readBody(req);
      const wtPath = typeof body.path === 'string' ? body.path.trim() : '';
      if (!wtPath) return sendJson(res, 400, { error: 'path_required' });
      try {
        const opts = workspacesRoot ? { home, workspacesRoot, run: worktreeRmRun } : { home, run: worktreeRmRun };
        return sendJson(res, 200, await removeStaleWorktree(wtPath, opts));
      } catch (err) {
        if (err?.code === 'NOT_FOUND') return sendJson(res, 404, { error: String(err.message) });
        if (err?.code === 'FORBIDDEN') return sendJson(res, 403, { error: String(err.message) });
        return sendJson(res, 502, { error: String(err?.message || err) });
      }
    }
    if (method === 'GET' && p === '/api/repos') {
      if (isHub) return sendJson(res, 200, { repos: await hubRepos(home, hubOpts) });
      try {
        return sendJson(res, 200, { repos: await repoList() });
      } catch (err) {
        return sendJson(res, 502, { error: String(err?.message || err) });
      }
    }
    if (method === 'GET' && p === '/api/linear/list') {
      try {
        const filter = url.searchParams.get('filter') || 'assigned';
        const team = url.searchParams.get('team') || '';
        const limit = Number(url.searchParams.get('limit') || 30);
        const refresh = url.searchParams.get('refresh') === '1';
        if (isHub) {
          return relayHubLinear(res, { op: 'list', filter, team, limit, refresh }, { machineId: url.searchParams.get('machine') || null });
        }
        return sendJson(res, 200, await linearList({ filter, team, limit, refresh }));
      } catch (err) {
        return sendJson(res, 502, { error: String(err?.message || err) });
      }
    }
    if (method === 'GET' && p === '/api/linear/search') {
      const q = (url.searchParams.get('q') || '').trim();
      if (!q) return sendJson(res, 400, { error: 'query_required' });
      try {
        const limit = Number(url.searchParams.get('limit') || 20);
        if (isHub) {
          return relayHubLinear(res, { op: 'search', query: q, limit }, { machineId: url.searchParams.get('machine') || null });
        }
        return sendJson(res, 200, await linearSearch(q, { limit }));
      } catch (err) {
        return sendJson(res, 502, { error: String(err?.message || err) });
      }
    }
    const li = /^\/api\/linear\/issue\/([^/]+)$/.exec(p);
    if (li) {
      if (method !== 'GET') return sendJson(res, 405, { error: 'method_not_allowed' });
      let lid;
      try {
        lid = decodeURIComponent(li[1]);
      } catch {
        return sendJson(res, 404, { error: 'not_found' });
      }
      try {
        const refresh = url.searchParams.get('refresh') === '1';
        if (isHub) {
          return relayHubLinear(res, { op: 'issue', id: lid, refresh }, { machineId: url.searchParams.get('machine') || null });
        }
        return sendJson(res, 200, await linearIssue(lid, { refresh }));
      } catch (err) {
        if (err?.code === 'BAD_ID') return sendJson(res, 400, { error: 'invalid_linear_id' });
        if (err?.code === 'NOT_FOUND') return sendJson(res, 404, { error: 'not_found' });
        return sendJson(res, 502, { error: String(err?.message || err) });
      }
    }
    const tm = /^\/api\/terminals\/([^/]+)\/(focus|screen)$/.exec(p);
    if (tm) {
      if (isHub) return sendJson(res, 501, { error: 'not_supported_in_hub_mode' });
      let handle;
      try {
        handle = decodeURIComponent(tm[1]);
      } catch {
        return sendJson(res, 404, { error: 'not_found' });
      }
      if (tm[2] === 'focus') {
        if (method !== 'POST') return sendJson(res, 405, { error: 'method_not_allowed' });
        try {
          return sendJson(res, 200, await terminalFocus(handle));
        } catch (err) {
          if (err?.code === 'BAD_HANDLE') return sendJson(res, 400, { error: 'invalid_handle' });
          return sendJson(res, 502, { error: String(err?.message || err) });
        }
      }
      if (tm[2] === 'screen') {
        if (method !== 'GET') return sendJson(res, 405, { error: 'method_not_allowed' });
        try {
          return sendJson(res, 200, await terminalPeek(handle));
        } catch (err) {
          if (err?.code === 'BAD_HANDLE') return sendJson(res, 400, { error: 'invalid_handle' });
          return sendJson(res, 502, { error: String(err?.message || err) });
        }
      }
    }
    if (method === 'POST' && p === '/api/launch') {
      const body = await readBody(req);
      const ticket = typeof body.ticket === 'string' ? body.ticket.trim() : '';
      const group_name = typeof body.group_name === 'string' ? body.group_name.trim() : '';
      const prompt = typeof body.prompt === 'string' ? body.prompt.trim() : '';
      const repo = typeof body.repo === 'string' ? body.repo.trim() : '';
      const base_branch = typeof body.base_branch === 'string' ? body.base_branch.trim() : '';
      const autopilot = body.autopilot === true;
      const live_cases = body.live_cases === true;
      const mode = ['normal', 'plan', 'brainstorm'].includes(body.mode) ? body.mode : 'normal';
      const rawProvider = typeof body.provider === 'string' ? body.provider.trim() : '';
      const provider = rawProvider ? normalizeProvider(rawProvider) : '';
      if (rawProvider && !isSupportedProvider(provider)) return sendJson(res, 400, { error: 'unsupported_provider' });
      const start_at = typeof body.start_at === 'string' && body.start_at.trim() ? body.start_at.trim() : null;
      if (!ticket && !prompt) return sendJson(res, 400, { error: 'ticket_or_prompt_required' });
      if (!repo) return sendJson(res, 400, { error: 'repo_required' });
      if (isHub) {
        let targetId = typeof body.machine_id === 'string' ? body.machine_id.trim() : '';
        if (body.queue === true || targetId === '__queue__') {
          const item = await scheduler.enqueueItem({ ticket, group_name, prompt, repo, base_branch, autopilot, live_cases, mode, provider, priority: body.priority });
          const sweep = await scheduler.runAutoDispatch({ wait: true });
          const updated = (await scheduler.listQueue({ includeClosed: true })).find((x) => x.id === item.id) || item;
          return sendJson(res, 200, { ok: true, mode: updated.status === 'dispatched' ? 'auto_dispatched' : 'queued', item: updated, auto_dispatched: sweep.dispatched || [] });
        }
        if (!targetId) {
          const online = (await listMachines(home, hubOpts)).filter((m) => m.status === 'online');
          if (online.length === 1) targetId = online[0].id;
          else return sendJson(res, 400, { error: 'machine_id_required', online_machines: online.map((m) => ({ id: m.id, name: m.name })) });
        }
        return dispatchHubCommand(res, {
          machine_id: targetId,
          type: 'dispatch_mission',
          allowDraining: false,
          payload: { ticket, group_name, prompt, repo, base_branch, start_at, autopilot, live_cases, mode, provider },
        });
      }
      if (start_at) {
        const ms = Date.parse(start_at);
        if (Number.isNaN(ms)) return sendJson(res, 400, { error: 'bad_start_at' });
        const schedule = await createSchedule({ home, ticket, group_name, prompt, repo, base_branch, start_at, autopilot, live_cases, mode, provider });
        return sendJson(res, 200, { ok: true, mode: 'scheduled', schedule });
      }
      if (!hasSender) return sendJson(res, 409, { error: NO_SENDER_ERROR });
      const label = group_name || ticket || prompt.slice(0, 40);
      const result = await sendOutsideAsk({
        home,
        subject: 'Launch ' + label,
        body: launchBody({ ticket, group_name, prompt, repo, base_branch, autopilot, live_cases, mode, provider }),
        ...deliverOpts,
      });
      if (!result.ok) return sendJson(res, 502, { ok: false, error: result.error });
      return sendJson(res, 200, { ok: true, mode: 'now', message_id: result.message_id, ...(live_cases ? { live_cases: true } : {}) });
    }
    const nc = /^\/api\/notices\/([^/]+)\/clear$/.exec(p);
    if (nc) {
      if (method !== 'POST') return sendJson(res, 405, { error: 'method_not_allowed' });
      let nid;
      try {
        nid = decodeURIComponent(nc[1]);
      } catch {
        return sendJson(res, 404, { error: 'not_found' });
      }
      if (isHub) {
        const body = await readBody(req);
        const owner = body.machine_id ? { id: String(body.machine_id) } : await findMachineForNotice(home, nid, hubOpts);
        if (!owner) return sendJson(res, 404, { error: 'not_found' });
        return dispatchHubCommand(res, { machine_id: owner.id, type: 'clear_notice', payload: { id: nid } });
      }
      try {
        return sendJson(res, 200, await clearNotice(home, nid));
      } catch (err) {
        if (err?.code === 'NOT_FOUND') return sendJson(res, 404, { error: 'not_found' });
        if (err?.code === 'BAD_VALUE') return sendJson(res, 400, { error: String(err.message) });
        throw err;
      }
    }
    const sc = /^\/api\/schedules\/([^/]+)\/(start-now|cancel|update)$/.exec(p);
    if (sc) {
      if (method !== 'POST') return sendJson(res, 405, { error: 'method_not_allowed' });
      let sid;
      try {
        sid = decodeURIComponent(sc[1]);
      } catch {
        return sendJson(res, 404, { error: 'not_found' });
      }
      try {
        if (sc[2] === 'start-now') {
          if (!hasSender) return sendJson(res, 409, { error: NO_SENDER_ERROR });
          const claim = await claimStartNow(sid, { home });
          if (!claim.ok) {
            if (claim.reason === 'not_found') return sendJson(res, 404, { error: 'not_found' });
            return sendJson(res, 409, { reason: claim.reason, schedule: claim.schedule });
          }
          const s = claim.schedule;
          const label = s.ticket || s.prompt.slice(0, 40) || s.id;
          const result = await sendOutsideAsk({
            home,
            subject: 'Scheduled start ' + label,
            body: launchBody(s),
            ...deliverOpts,
          });
          const schedule = await recordScheduleDelivery(sid, result, { home });
          return sendJson(res, result.ok ? 200 : 502, { ok: result.ok, schedule, error: result.error });
        }
        if (sc[2] === 'cancel') {
          return sendJson(res, 200, { schedule: await cancelSchedule(sid, { home }) });
        }
        if (sc[2] === 'update') {
          const body = await readBody(req);
          return sendJson(res, 200, { schedule: await updateSchedule(sid, body, { home }) });
        }
      } catch (err) {
        if (err?.code === 'NOT_FOUND') return sendJson(res, 404, { error: 'not_found' });
        if (err?.code === 'BAD_VALUE') return sendJson(res, 400, { error: String(err.message) });
        if (err?.code === 'CONFLICT') return sendJson(res, 409, { reason: 'conflict', schedule: err.schedule });
        if (err?.code === 'LOCKED') return sendJson(res, 409, { reason: 'locked' });
        throw err;
      }
    }
    const ap = /^\/api\/(missions|epics)\/([^/]+)\/([^/]+)\/autopilot$/.exec(p);
    if (ap) {
      if (method !== 'POST') return sendJson(res, 405, { error: 'method_not_allowed' });
      const body = await readBody(req);
      if (typeof body.autopilot !== 'boolean') return sendJson(res, 400, { error: 'autopilot_boolean_required' });
      let slug, tid;
      try {
        slug = decodeURIComponent(ap[2]);
        tid = decodeURIComponent(ap[3]);
      } catch {
        return sendJson(res, 404, { error: 'not_found' });
      }
      const kind = ap[1] === 'epics' ? 'epic' : 'mission';
      if (isHub) {
        const owner = body.machine_id
          ? { id: String(body.machine_id) }
          : (kind === 'epic' ? await findMachineForEpic(home, slug, tid, hubOpts) : await findMachineForMission(home, slug, tid, hubOpts));
        if (!owner) return sendJson(res, 404, { error: 'not_found' });
        return dispatchHubCommand(res, { machine_id: owner.id, type: 'set_autopilot', payload: { kind, slug, id: tid, autopilot: body.autopilot } });
      }
      if (!hasSender) return sendJson(res, 409, { error: NO_SENDER_ERROR });
      const flag = body.autopilot ? 'on' : 'off';
      const result = await sendOutsideAsk({
        home,
        subject: `Autopilot ${flag} ${kind} ${tid}`,
        body: `Set autopilot ${flag} for ${kind} ${slug}/${tid}`,
        ...deliverOpts,
      });
      if (!result.ok) return sendJson(res, 502, { ok: false, error: result.error });
      return sendJson(res, 200, { ok: true, message_id: result.message_id, autopilot: body.autopilot });
    }
    const erg = /^\/api\/epics\/([^/]+)\/([^/]+)\/regroup$/.exec(p);
    if (erg) {
      if (method !== 'POST') return sendJson(res, 405, { error: 'method_not_allowed' });
      const body = await readBody(req);
      let slug, eid;
      try {
        slug = decodeURIComponent(erg[1]);
        eid = decodeURIComponent(erg[2]);
      } catch {
        return sendJson(res, 404, { error: 'not_found' });
      }
      if (isHub) {
        const owner = body.machine_id
          ? { id: String(body.machine_id) }
          : await findMachineForEpic(home, slug, eid, hubOpts);
        if (!owner) return sendJson(res, 404, { error: 'not_found' });
        return dispatchHubCommand(res, { machine_id: owner.id, type: 'regroup_epic', payload: { slug, id: eid } });
      }
      if (!hasSender) return sendJson(res, 409, { error: NO_SENDER_ERROR });
      const result = await sendOutsideAsk({
        home,
        subject: `Regroup epic ${eid}`,
        body: `Regroup epic ${slug}/${eid} into chunks`,
        ...deliverOpts,
      });
      if (!result.ok) return sendJson(res, 502, { ok: false, error: result.error });
      return sendJson(res, 200, { ok: true, message_id: result.message_id });
    }
    const mt = /^\/api\/missions\/([^/]+)\/([^/]+)\/transfer$/.exec(p);
    if (mt) {
      if (method !== 'POST') return sendJson(res, 405, { error: 'method_not_allowed' });
      if (!isHub) return sendJson(res, 501, { error: 'hub_mode_only' });
      let slug, tid;
      try {
        slug = decodeURIComponent(mt[1]);
        tid = decodeURIComponent(mt[2]);
      } catch {
        return sendJson(res, 404, { error: 'not_found' });
      }
      const body = await readBody(req);
      const toMachineId = typeof body.to_machine_id === 'string' ? body.to_machine_id.trim() : '';
      const fromMachineId = typeof body.from_machine_id === 'string' && body.from_machine_id.trim() ? body.from_machine_id.trim() : null;
      if (!toMachineId) return sendJson(res, 400, { error: 'to_machine_id_required' });
      try {
        const { transfer, commandSpec } = await prepareMissionTransfer(home, { slug, id: tid, toMachineId, fromMachineId }, hubOpts);
        scheduleChange();
        return dispatchHubCommand(res, commandSpec);
      } catch (err) {
        if (err?.code === 'NOT_FOUND') return sendJson(res, 404, { error: String(err.message) });
        if (err?.code === 'BAD_VALUE') return sendJson(res, 400, { error: String(err.message) });
        if (err?.code === 'MACHINE_OFFLINE' || err?.code === 'MACHINE_DRAINING') {
          return sendJson(res, 409, { error: err.code.toLowerCase(), message: String(err.message) });
        }
        throw err;
      }
    }
    const rt = /^\/api\/missions\/([^/]+)\/([^/]+)\/retry$/.exec(p);
    if (rt) {
      if (method !== 'POST') return sendJson(res, 405, { error: 'method_not_allowed' });
      let slug, tid;
      try {
        slug = decodeURIComponent(rt[1]);
        tid = decodeURIComponent(rt[2]);
      } catch {
        return sendJson(res, 404, { error: 'not_found' });
      }
      const body = await readBody(req);
      const stage = typeof body.stage === 'string' && body.stage.trim() ? body.stage.trim() : 'current';
      if (isHub) {
        const owner = body.machine_id ? { id: String(body.machine_id) } : await findMachineForMission(home, slug, tid, hubOpts);
        if (!owner) return sendJson(res, 404, { error: 'not_found' });
        return dispatchHubCommand(res, { machine_id: owner.id, type: 'retry_mission', payload: { slug, id: tid, stage } });
      }
      if (!hasSender) return sendJson(res, 409, { error: NO_SENDER_ERROR });
      const result = await sendOutsideAsk({
        home,
        subject: `Retry ${stage} for ${tid}`,
        body: `Retry stage ${stage} for mission ${slug}/${tid}.`,
        ...deliverOpts,
      });
      if (!result.ok) return sendJson(res, 502, { ok: false, error: result.error });
      return sendJson(res, 200, { ok: true, message_id: result.message_id, stage });
    }
    const fx = /^\/api\/missions\/([^/]+)\/([^/]+)\/fix$/.exec(p);
    if (fx) {
      if (method !== 'POST') return sendJson(res, 405, { error: 'method_not_allowed' });
      let slug, tid;
      try {
        slug = decodeURIComponent(fx[1]);
        tid = decodeURIComponent(fx[2]);
      } catch {
        return sendJson(res, 404, { error: 'not_found' });
      }
      const body = await readBody(req);
      const text = typeof body.text === 'string' ? body.text.trim() : '';
      if (!text) return sendJson(res, 400, { error: 'feedback_required' });
      if (isHub) {
        const owner = body.machine_id ? { id: String(body.machine_id) } : await findMachineForMission(home, slug, tid, hubOpts);
        if (!owner) return sendJson(res, 404, { error: 'not_found' });
        return dispatchHubCommand(res, { machine_id: owner.id, type: 'fix_mission', payload: { slug, id: tid, text } });
      }
      const effOpts = await resolveDeliverOpts();
      if (!effOpts) return sendJson(res, 409, { error: NO_SENDER_ERROR });
      const result = await sendOutsideAsk({
        home,
        subject: `Fix mission ${tid}`,
        body: `Request fix for mission ${slug}/${tid}\n\nFeedback:\n${text}`,
        ...effOpts,
      });
      if (!result.ok) return sendJson(res, 502, { ok: false, error: result.error });
      return sendJson(res, 200, { ok: true, message_id: result.message_id });
    }
    const mmsg = /^\/api\/missions\/([^/]+)\/([^/]+)\/message$/.exec(p);
    if (mmsg) {
      if (method !== 'POST') return sendJson(res, 405, { error: 'method_not_allowed' });
      let slug, tid;
      try {
        slug = decodeURIComponent(mmsg[1]);
        tid = decodeURIComponent(mmsg[2]);
      } catch {
        return sendJson(res, 404, { error: 'not_found' });
      }
      const body = await readBody(req);
      const text = typeof body.text === 'string' ? body.text.trim() : '';
      if (!text) return sendJson(res, 400, { error: 'text_required' });
      const mode = body.mode === 'instruct' ? 'instruct' : 'ask';
      if (isHub) {
        const owner = body.machine_id ? { id: String(body.machine_id) } : await findMachineForMission(home, slug, tid, hubOpts);
        if (!owner) return sendJson(res, 404, { error: 'not_found' });
        return dispatchHubCommand(res, { machine_id: owner.id, type: 'message_mission', payload: { slug, id: tid, text, mode } });
      }
      const effOpts = await resolveDeliverOpts();
      if (!effOpts) return sendJson(res, 409, { error: NO_SENDER_ERROR });
      const app = await appendMissionMessage(slug, tid, text, { home, mode });
      if (!app.ok) {
        return sendJson(res, app.reason === 'not_found' ? 404 : 409, { ok: false, error: app.reason });
      }
      const result = await sendOutsideAsk({
        home,
        subject: mode === 'instruct' ? `Message mission ${tid}` : `Discuss mission ${tid}`,
        body: missionMessageBody(slug, tid, text, { mode, thread: app.mission.thread }),
        ...effOpts,
      });
      const updated = await recordMissionMessageDelivery(slug, tid, app.message.id, {
        home,
        ok: result.ok,
        message_id: result.message_id || null,
        error: result.error || null,
        sender_handle: effOpts.from || (hasSender ? senderHandle.trim() : null),
      });
      scheduleChange();
      if (!result.ok) return sendJson(res, 502, { ok: false, error: result.error, thread: updated?.thread || [], discussing: Boolean(updated?.discussing) });
      return sendJson(res, 200, { ok: true, message_id: result.message_id, message: app.message, thread: updated?.thread || [], discussing: Boolean(updated?.discussing) });
    }
    const mact = /^\/api\/missions\/([^/]+)\/([^/]+)\/action$/.exec(p);
    if (mact) {
      if (method !== 'POST') return sendJson(res, 405, { error: 'method_not_allowed' });
      let slug, tid;
      try {
        slug = decodeURIComponent(mact[1]);
        tid = decodeURIComponent(mact[2]);
      } catch {
        return sendJson(res, 404, { error: 'not_found' });
      }
      const body = await readBody(req);
      const action = typeof body.action === 'string' ? body.action.trim() : '';
      if (!['merge', 'close', 'abort'].includes(action)) {
        return sendJson(res, 400, { error: 'bad_action', allowed: ['merge', 'close', 'abort'] });
      }
      const methodName = ['squash', 'merge', 'rebase'].includes(body.method) ? body.method : 'merge';
      const reason = typeof body.reason === 'string' ? body.reason.trim() : '';
      if (isHub) {
        const owner = body.machine_id ? { id: String(body.machine_id) } : await findMachineForMission(home, slug, tid, hubOpts);
        if (!owner) return sendJson(res, 404, { error: 'not_found' });
        return dispatchHubCommand(res, { machine_id: owner.id, type: 'mission_action', payload: { slug, id: tid, action, method: methodName, reason } });
      }
      const effOpts = await resolveDeliverOpts();
      if (!effOpts) return sendJson(res, 409, { error: NO_SENDER_ERROR });
      let subject = '';
      let bodyText = '';
      if (action === 'merge') {
        subject = `Merge PR for ${tid}`;
        bodyText = `Merge PR for mission ${slug}/${tid} (method: ${methodName}). User explicitly requested merge from dashboard.`;
      } else if (action === 'close') {
        subject = `Close mission ${tid}`;
        bodyText = `Close mission ${slug}/${tid}. Reason: ${reason || 'closed from dashboard'}`;
      } else {
        subject = `Abort mission ${tid}`;
        bodyText = `Abort mission ${slug}/${tid}. Reason: ${reason || 'aborted from dashboard'}`;
      }
      const result = await sendOutsideAsk({
        home,
        subject,
        body: bodyText,
        ...effOpts,
      });
      if (!result.ok) return sendJson(res, 502, { ok: false, error: result.error });
      return sendJson(res, 200, { ok: true, message_id: result.message_id, action, method: action === 'merge' ? methodName : undefined });
    }
    const ow = /^\/api\/missions\/([^/]+)\/([^/]+)\/open-worktree$/.exec(p);
    if (ow) {
      if (method !== 'POST') return sendJson(res, 405, { error: 'method_not_allowed' });
      if (isHub) return sendJson(res, 501, { error: 'local_only' });
      let slug, tid;
      try {
        slug = decodeURIComponent(ow[1]);
        tid = decodeURIComponent(ow[2]);
      } catch {
        return sendJson(res, 404, { error: 'not_found' });
      }
      const det = await missionDetail(slug, tid, { home });
      if (!det) return sendJson(res, 404, { error: 'not_found' });
      try {
        const opened = await terminalOpen({
          worktreePath: det.git?.worktree_path || null,
          missionId: tid,
          title: det.mission?.ticket || tid,
        });
        return sendJson(res, 200, opened);
      } catch (err) {
        const code = err?.code === 'BAD_WORKTREE' ? 400 : 502;
        return sendJson(res, code, { ok: false, error: err?.code || 'open_failed', message: String(err?.message || err) });
      }
    }
    if (method === 'GET' && p === '/api/events') return handleEvents(req, res);

    if (method === 'GET' && p === '/api/health') {
      if (isHub) {
        const machineId = url.searchParams.get('machine') || null;
        return sendJson(res, 200, await hubHealth(home, { machineId, now, offlineAfterMs }));
      }
      return sendJson(res, 200, await health({ home, evals }));
    }
    if (method === 'POST' && p === '/api/health/weekly-audit') {
      const body = await readBody(req);
      const rawDays = Number(body.days ?? 7);
      const days = Number.isInteger(rawDays) && rawDays >= 1 && rawDays <= 365 ? rawDays : 7;
      const repo = typeof body.repo === 'string' && body.repo.trim() ? body.repo.trim() : defaultSelfRepo();
      const prompt = `/factory-weekly ${days}`;
      if (isHub) {
        let targetId = typeof body.machine_id === 'string' ? body.machine_id.trim() : '';
        if (!targetId) {
          const online = (await listMachines(home, hubOpts)).filter((m) => m.status === 'online');
          if (online.length === 1) targetId = online[0].id;
          else return sendJson(res, 400, { error: 'machine_id_required', online_machines: online.map((m) => ({ id: m.id, name: m.name })) });
        }
        return dispatchHubCommand(res, {
          machine_id: targetId,
          type: 'dispatch_mission',
          allowDraining: false,
          payload: { ticket: '', prompt, repo, base_branch: '', autopilot: false, mode: 'normal' },
        });
      }
      if (!hasSender) return sendJson(res, 409, { error: NO_SENDER_ERROR });
      const result = await sendOutsideAsk({
        home,
        subject: `Run /factory-weekly (${days}d)`,
        body: prompt,
        ...deliverOpts,
      });
      if (!result.ok) return sendJson(res, 502, { ok: false, error: result.error });
      return sendJson(res, 200, { ok: true, days, message_id: result.message_id });
    }
    if (method === 'GET' && p === '/api/proposals') {
      if (isHub) {
        const machineId = url.searchParams.get('machine') || null;
        return sendJson(res, 200, { proposals: await hubProposals(home, { machineId, now, offlineAfterMs }) });
      }
      return sendJson(res, 200, { proposals: await listProposals(home) });
    }
    const pd = /^\/api\/proposals\/([^/]+)\/diff$/.exec(p);
    if (pd) {
      if (method !== 'GET') return sendJson(res, 405, { error: 'method_not_allowed' });
      let pid;
      try {
        pid = decodeURIComponent(pd[1]);
      } catch {
        return sendJson(res, 404, { error: 'not_found' });
      }
      const prop = (await listProposals(home)).find((x) => x.id === pid);
      if (!prop) return sendJson(res, 404, { error: 'not_found' });
      if (typeof prop.diff_path !== 'string' || !prop.diff_path) return sendJson(res, 404, { error: 'no_diff' });
      const real = await realOrNull(prop.diff_path);
      if (!real) return sendJson(res, 404, { error: 'diff_missing' });
      const roots = [];
      for (const r of [path.join(home, 'files'), path.join(os.homedir(), 'brain')]) {
        const rr = await realOrNull(r);
        if (rr) roots.push(rr);
      }
      if (!roots.some((r) => isInside(real, r))) return sendJson(res, 403, { error: 'forbidden_path' });
      let data;
      try {
        const st = await fsp.stat(real);
        if (!st.isFile() || st.size > 2 * 1024 * 1024) return sendJson(res, 404, { error: 'diff_missing' });
        data = await fsp.readFile(real);
      } catch {
        return sendJson(res, 404, { error: 'diff_missing' });
      }
      const html = /\.html?$/i.test(real);
      res.writeHead(200, {
        'content-type': (html ? 'text/html' : 'text/plain') + '; charset=utf-8',
        'cache-control': 'no-store',
        'x-content-type-options': 'nosniff',
        'content-security-policy': DETAIL_CSP,
        'referrer-policy': 'no-referrer',
      });
      return res.end(data);
    }

    const ph = /^\/api\/(metrics|proposals)\/([^/]+)\/(set|decide)$/.exec(p);
    if (ph) {
      if (method !== 'POST') return sendJson(res, 405, { error: 'method_not_allowed' });
      let pid;
      try {
        pid = decodeURIComponent(ph[2]);
      } catch {
        return sendJson(res, 404, { error: 'not_found' });
      }
      const body = await readBody(req);
      try {
        if (ph[1] === 'metrics' && ph[3] === 'set') {
          if (typeof body.field !== 'string' || !('value' in body)) return sendJson(res, 400, { error: 'field_and_value_required' });
          return sendJson(res, 200, { line: await setMetric(home, pid, body.field, body.value) });
        }
        if (ph[1] === 'proposals' && ph[3] === 'decide') {
          let proposal = await decideProposal(home, pid, body.decision, body.note);
          if (body.decision === 'approved' && body.dispatch === true) {
            const repo = typeof body.repo === 'string' && body.repo.trim() ? body.repo.trim() : defaultSelfRepo();
            const base_branch = typeof body.base_branch === 'string' ? body.base_branch.trim() : '';
            const autopilot = body.autopilot === true;
            const prompt = buildProposalMissionPrompt(proposal);
            if (isHub) {
              let targetId = typeof body.machine_id === 'string' ? body.machine_id.trim() : '';
              if (body.queue === true || targetId === '__queue__') {
                const item = await scheduler.enqueueItem({ ticket: '', prompt, repo, base_branch, autopilot, mode: 'normal', priority: body.priority });
                const sweep = await scheduler.runAutoDispatch({ wait: true });
                const updated = (await scheduler.listQueue({ includeClosed: true })).find((x) => x.id === item.id) || item;
                const dispatch = { ok: true, mode: updated.status === 'dispatched' ? 'auto_dispatched' : 'queued', repo, message_id: updated.id, error: null };
                proposal = await recordProposalDispatch(home, pid, dispatch);
                return sendJson(res, 200, { proposal, dispatch, item: updated, auto_dispatched: sweep.dispatched || [] });
              }
              if (!targetId) {
                const online = (await listMachines(home, hubOpts)).filter((m) => m.status === 'online');
                if (online.length === 1) targetId = online[0].id;
              }
              if (!targetId) {
                const dispatch = { ok: false, mode: 'hub', repo, message_id: null, error: 'machine_id_required' };
                proposal = await recordProposalDispatch(home, pid, dispatch);
                return sendJson(res, 200, { proposal, dispatch });
              }
              const dispatch = { ok: true, mode: 'hub', repo, message_id: targetId, error: null };
              proposal = await recordProposalDispatch(home, pid, dispatch);
              return dispatchHubCommand(res, {
                machine_id: targetId,
                type: 'dispatch_mission',
                allowDraining: false,
                payload: { ticket: '', prompt, repo, base_branch, start_at: null, autopilot, mode: 'normal' },
              });
            }
            if (!hasSender) {
              const dispatch = { ok: false, mode: 'now', repo, message_id: null, error: NO_SENDER_ERROR };
              proposal = await recordProposalDispatch(home, pid, dispatch);
              return sendJson(res, 200, { proposal, dispatch });
            }
            const result = await sendOutsideAsk({
              home,
              subject: 'Launch proposal ' + pid,
              body: launchBody({ ticket: '', prompt, repo, base_branch, autopilot, mode: 'normal' }),
              ...deliverOpts,
            });
            const dispatch = {
              ok: Boolean(result.ok),
              mode: 'now',
              repo,
              message_id: result.message_id || null,
              error: result.ok ? null : (result.error || 'dispatch_failed'),
            };
            proposal = await recordProposalDispatch(home, pid, dispatch);
            return sendJson(res, 200, { proposal, dispatch });
          }
          return sendJson(res, 200, { proposal });
        }
      } catch (err) {
        if (err?.code === 'NOT_FOUND') return sendJson(res, 404, { error: 'not_found' });
        if (err?.code === 'BAD_VALUE') return sendJson(res, 400, { error: String(err.message) });
        if (err?.code === 'NOT_DECIDABLE') return sendJson(res, 409, { reason: 'not_decidable', proposal: err.proposal });
        if (err?.code === 'LOCKED') return sendJson(res, 409, { reason: 'locked' });
        throw err;
      }
      return sendJson(res, 404, { error: 'not_found' });
    }

    const mgr = /^\/api\/missions\/([^/]+)\/([^/]+)\/guided-review$/.exec(p);
    if (mgr) {
      if (method !== 'GET') return sendJson(res, 405, { error: 'method_not_allowed' });
      if (isHub) return sendJson(res, 501, { error: 'not_supported_in_hub_mode' });
      let slug, mid;
      try {
        slug = decodeURIComponent(mgr[1]);
        mid = decodeURIComponent(mgr[2]);
      } catch {
        return sendJson(res, 404, { error: 'not_found' });
      }
      return handleMissionGuidedReview(slug, mid, url, res);
    }

    const ma = /^\/api\/missions\/([^/]+)\/([^/]+)\/artifact$/.exec(p);
    if (ma) {
      if (method !== 'GET') return sendJson(res, 405, { error: 'method_not_allowed' });
      let slug, mid;
      try {
        slug = decodeURIComponent(ma[1]);
        mid = decodeURIComponent(ma[2]);
      } catch {
        return sendJson(res, 404, { error: 'not_found' });
      }
      if (isHub) {
        const idx = Number(url.searchParams.get('idx'));
        if (!Number.isInteger(idx) || idx < 0) return sendJson(res, 404, { error: 'no_artifact' });
        const explicitM = url.searchParams.get('machine');
        const owner = explicitM ? { id: explicitM } : await findMachineForMission(home, slug, mid, hubOpts);
        if (!owner) return sendJson(res, 404, { error: 'not_found' });
        return fetchHubFile(res, { machine_id: owner.id, payload: { kind: 'mission_artifact', slug, id: mid, idx } });
      }
      const d = await missionDetail(slug, mid, { home, listItems });
      if (!d) return sendJson(res, 404, { error: 'not_found' });
      const idx = Number(url.searchParams.get('idx'));
      if (!Number.isInteger(idx) || idx < 0 || idx >= d.artifacts.length) return sendJson(res, 404, { error: 'no_artifact' });
      const art = d.artifacts[idx];
      if (!art || art.kind !== 'path' || !art.previewable) return sendJson(res, 404, { error: 'not_previewable' });
      const real = await realOrNull(art.value);
      if (!real) return sendJson(res, 404, { error: 'artifact_missing' });
      const roots = await allowedMissionRoots(home, slug, mid);
      if (!roots.some((r) => isInside(real, r))) return sendJson(res, 403, { error: 'forbidden_path' });
      const imgMime = imageMimeFor(real);
      const maxLen = imgMime ? MAX_IMAGE_BYTES : MAX_TEXT_ARTIFACT_BYTES;
      let data;
      try {
        const st = await fsp.stat(real);
        if (!st.isFile() || st.size > maxLen) return sendJson(res, 404, { error: 'artifact_missing' });
        data = await fsp.readFile(real);
      } catch {
        return sendJson(res, 404, { error: 'artifact_missing' });
      }
      const html = /\.html?$/i.test(real);
      res.writeHead(200, {
        'content-type': imgMime || ((html ? 'text/html' : 'text/plain') + '; charset=utf-8'),
        'cache-control': 'no-store',
        'x-content-type-options': 'nosniff',
        'content-security-policy': imgMime ? IMAGE_CSP : DETAIL_CSP,
        'referrer-policy': 'no-referrer',
      });
      return res.end(data);
    }

    const mm = /^\/api\/missions\/([^/]+)\/([^/]+)$/.exec(p);
    if (mm) {
      if (method !== 'GET') return sendJson(res, 405, { error: 'method_not_allowed' });
      let slug, mid;
      try {
        slug = decodeURIComponent(mm[1]);
        mid = decodeURIComponent(mm[2]);
      } catch {
        return sendJson(res, 404, { error: 'not_found' });
      }
      const d = isHub
        ? await hubMissionDetail(home, slug, mid, { machineId: url.searchParams.get('machine') || null, now, offlineAfterMs })
        : await missionDetail(slug, mid, { home, listItems });
      return d ? sendJson(res, 200, d) : sendJson(res, 404, { error: 'not_found' });
    }

    const ea = /^\/api\/epics\/([^/]+)\/([^/]+)\/artifact$/.exec(p);
    if (ea) {
      if (method !== 'GET') return sendJson(res, 405, { error: 'method_not_allowed' });
      let slug, eid;
      try {
        slug = decodeURIComponent(ea[1]);
        eid = decodeURIComponent(ea[2]);
      } catch {
        return sendJson(res, 404, { error: 'not_found' });
      }
      if (isHub) {
        const idx = Number(url.searchParams.get('idx'));
        if (!Number.isInteger(idx) || idx < 0) return sendJson(res, 404, { error: 'no_artifact' });
        const explicitM = url.searchParams.get('machine');
        const owner = explicitM ? { id: explicitM } : await findMachineForEpic(home, slug, eid, hubOpts);
        if (!owner) return sendJson(res, 404, { error: 'not_found' });
        return fetchHubFile(res, { machine_id: owner.id, payload: { kind: 'epic_artifact', slug, id: eid, idx } });
      }
      const d = await epicDetail(slug, eid, { home });
      if (!d) return sendJson(res, 404, { error: 'not_found' });
      const idx = Number(url.searchParams.get('idx'));
      if (!Number.isInteger(idx) || idx < 0 || idx >= d.artifacts.length) return sendJson(res, 404, { error: 'no_artifact' });
      const art = d.artifacts[idx];
      if (!art || art.kind !== 'path' || !art.previewable) return sendJson(res, 404, { error: 'not_previewable' });
      const real = await realOrNull(art.value);
      if (!real) return sendJson(res, 404, { error: 'artifact_missing' });
      const filesRoot = await realOrNull(path.join(home, 'files'));
      if (!filesRoot || !isInside(real, filesRoot)) return sendJson(res, 403, { error: 'forbidden_path' });
      const imgMime = imageMimeFor(real);
      const maxLen = imgMime ? MAX_IMAGE_BYTES : MAX_TEXT_ARTIFACT_BYTES;
      let data;
      try {
        const st = await fsp.stat(real);
        if (!st.isFile() || st.size > maxLen) return sendJson(res, 404, { error: 'artifact_missing' });
        data = await fsp.readFile(real);
      } catch {
        return sendJson(res, 404, { error: 'artifact_missing' });
      }
      const html = /\.html?$/i.test(real);
      res.writeHead(200, {
        'content-type': imgMime || ((html ? 'text/html' : 'text/plain') + '; charset=utf-8'),
        'cache-control': 'no-store',
        'x-content-type-options': 'nosniff',
        'content-security-policy': imgMime ? IMAGE_CSP : DETAIL_CSP,
        'referrer-policy': 'no-referrer',
      });
      return res.end(data);
    }

    const em = /^\/api\/epics\/([^/]+)\/([^/]+)$/.exec(p);
    if (em) {
      if (method !== 'GET') return sendJson(res, 405, { error: 'method_not_allowed' });
      let slug, eid;
      try {
        slug = decodeURIComponent(em[1]);
        eid = decodeURIComponent(em[2]);
      } catch {
        return sendJson(res, 404, { error: 'not_found' });
      }
      const d = isHub
        ? await hubEpicDetail(home, slug, eid, { machineId: url.searchParams.get('machine') || null, now, offlineAfterMs })
        : await epicDetail(slug, eid, { home });
      return d ? sendJson(res, 200, d) : sendJson(res, 404, { error: 'not_found' });
    }

    if (p === '/api/search') {
      if (method !== 'GET') return sendJson(res, 405, { error: 'method_not_allowed' });
      const q = url.searchParams.get('q') || '';
      const overviewData = isHub
        ? await hubOverview(home, hubOpts)
        : await overview({ home, workerList, now });
      const result = await searchWorkspace({
        query: q,
        overviewData,
        home,
        allowedMissionRootsFn: allowedMissionRoots,
      });
      return sendJson(res, 200, result);
    }

    const m = /^\/api\/items\/([^/]+)\/(answer|close|detail|detail-edit|checklist-toggle|triage|discuss|side|option-image|guided-review)$/.exec(p);
    if (m) {
      let id;
      try {
        id = decodeURIComponent(m[1]);
      } catch {
        return sendJson(res, 404, { error: 'not_found' });
      }
      if (isHub && method === 'POST' && (m[2] === 'answer' || m[2] === 'discuss' || m[2] === 'close')) {
        const body = await readBody(req);
        const owner = body.machine_id ? { id: String(body.machine_id) } : await findMachineForItem(home, id, hubOpts);
        if (!owner) return sendJson(res, 404, { error: 'not_found' });
        if (m[2] === 'answer' || m[2] === 'discuss') {
          const annotations = normalizeAnnotations(body.annotations);
          const rawText = typeof body.text === 'string' ? body.text.trim() : '';
          const text = rawText || (annotations.length ? `See ${annotations.length} inline annotation${annotations.length === 1 ? '' : 's'}` : '');
          if (!text) return sendJson(res, 400, { error: 'empty_text' });
          const type = m[2] === 'answer' ? 'answer_escalation' : 'discuss_escalation';
          const payload = annotations.length ? { id, text, annotations } : { id, text };
          return dispatchHubCommand(res, { machine_id: owner.id, type, payload });
        }
        const reason = typeof body.reason === 'string' && body.reason.trim() ? body.reason.trim() : null;
        return dispatchHubCommand(res, { machine_id: owner.id, type: 'close_escalation', payload: { id, reason } });
      }
      if (isHub && method === 'GET' && m[2] === 'detail') {
        const explicitM = url.searchParams.get('machine');
        const owner = explicitM ? { id: explicitM } : await findMachineForItem(home, id, hubOpts);
        if (!owner) return sendJson(res, 404, { error: 'not_found' });
        const wantVersion = url.searchParams.get('version') === 'sent' ? 'sent' : 'current';
        const wantMeta = url.searchParams.get('meta') === '1';
        return fetchHubFile(res, {
          machine_id: owner.id,
          payload: { kind: 'item_detail', id, version: wantVersion, meta: wantMeta },
          wantMeta,
        });
      }
      if (isHub && method === 'GET' && m[2] === 'option-image') {
        const explicitM = url.searchParams.get('machine');
        const owner = explicitM ? { id: explicitM } : await findMachineForItem(home, id, hubOpts);
        if (!owner) return sendJson(res, 404, { error: 'not_found' });
        const idx = Number(url.searchParams.get('idx'));
        if (!Number.isInteger(idx) || idx < 0) return sendJson(res, 404, { error: 'no_option' });
        return fetchHubFile(res, { machine_id: owner.id, payload: { kind: 'item_option_image', id, idx } });
      }
      if (isHub && method === 'GET' && m[2] === 'guided-review') {
        const explicitM = url.searchParams.get('machine');
        const owner = explicitM ? { id: explicitM } : await findMachineForItem(home, id, hubOpts);
        if (!owner) return sendJson(res, 404, { error: 'not_found' });
        const wantVersion = url.searchParams.get('version') === 'sent' ? 'sent' : 'current';
        return fetchHubFile(res, { machine_id: owner.id, payload: { kind: 'item_guided_review', id, version: wantVersion } });
      }
      if (isHub && m[2] === 'side' && (method === 'POST' || method === 'DELETE')) {
        const body = method === 'POST' ? await readBody(req) : {};
        const owner = body.machine_id ? { id: String(body.machine_id) } : await findMachineForItem(home, id, hubOpts);
        if (!owner) return sendJson(res, 404, { error: 'not_found' });
        if (method === 'DELETE') return dispatchHubCommand(res, { machine_id: owner.id, type: 'side_chat_reset', payload: { id } });
        const text = typeof body.text === 'string' ? body.text.trim() : '';
        if (!text) return sendJson(res, 400, { error: 'empty_text' });
        return dispatchHubCommand(res, { machine_id: owner.id, type: 'side_chat', payload: { id, text, provider: body.provider || '' } });
      }
      if (m[2] === 'side' && (method === 'POST' || method === 'DELETE')) return handleSideChat(id, req, res, method);
      if (method === 'POST' && m[2] === 'answer') return handleAnswer(id, req, res);
      if (method === 'POST' && m[2] === 'discuss') return handleDiscuss(id, req, res);
      if (method === 'POST' && m[2] === 'close') return handleClose(id, req, res);
      if (method === 'POST' && m[2] === 'detail-edit') return handleDetailEdit(id, req, res);
      if (method === 'POST' && m[2] === 'checklist-toggle') return handleChecklistToggle(id, req, res);
      if (method === 'PATCH' && m[2] === 'triage') return handleTriage(id, req, res);
      if (method === 'GET' && m[2] === 'detail') return handleDetail(id, url, res);
      if (method === 'GET' && m[2] === 'option-image') return handleOptionImage(id, url, res);
      if (method === 'GET' && m[2] === 'guided-review') return handleItemGuidedReview(id, url, res);
      return sendJson(res, 405, { error: 'method_not_allowed' });
    }
    if (isHub && method === 'POST') {
      return sendJson(res, 501, { error: 'not_supported_in_hub_mode' });
    }
    return sendJson(res, 404, { error: 'not_found' });
  }

  const server = http.createServer((req, res) => {
    route(req, res).catch((err) => {
      if (res.headersSent) return res.destroy();
      sendJson(res, err?.status || 500, { error: String(err?.message || err) });
    });
  });
  server.on('close', () => {
    if (watcher) watcher.close();
    if (debounce) clearTimeout(debounce);
    if (pushInterval) clearInterval(pushInterval);
    if (discussPoller) discussPoller.stop();
    if (sseKeepaliveTimer) clearInterval(sseKeepaliveTimer);
  });
  const origClose = server.close.bind(server);
  server.close = (cb) => {
    for (const res of clients) res.end();
    clients.clear();
    sseStreams.clear();
    if (relay) relay.closeAll();
    if (pushInterval) clearInterval(pushInterval);
    if (discussPoller) discussPoller.stop();
    if (sseKeepaliveTimer) clearInterval(sseKeepaliveTimer);
    return origClose(cb);
  };

  const pollDiscussReplies = () => (discussPoller ? discussPoller.pollOnce() : Promise.resolve({ checked: 0, updatedIds: [], appended: 0 }));
  return { server, token, bridgeToken, mode, home, recovered, hasSender, pushEnabled, pollDiscussReplies };
}

// Run directly: node inbox/server.mjs [--mode hub]
if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const args = process.argv.slice(2);
  const modeIdx = args.indexOf('--mode');
  const cliMode = modeIdx >= 0 ? args[modeIdx + 1] : null;
  const mode = cliMode === 'hub' || process.env.INBOX_MODE === 'hub' ? 'hub' : 'local';
  const port = Number(process.env.INBOX_PORT || process.env.PORT || DEFAULT_PORT);
  const host = mode === 'hub' ? (process.env.INBOX_HOST || '0.0.0.0') : '127.0.0.1';
  // The server never reads stdin: keys typed into its terminal do nothing.
  const { server, token, bridgeToken, home, recovered, hasSender, pushEnabled } = await createServer({ mode });
  server.listen(port, host, () => {
    const { port: p } = server.address();
    console.log('Mode: ' + mode);
    console.log('Pipeline home: ' + home);
    if (mode === 'hub') {
      console.log('Bridge token: ' + bridgeToken);
      console.log('Push notifications: ' + (pushEnabled ? 'enabled (FCM HTTP v1)' : 'disabled (set FCM_PROJECT_ID, FCM_CLIENT_EMAIL, FCM_PRIVATE_KEY to enable)'));
      console.log('Fleet Hub: http://' + (host === '0.0.0.0' ? '127.0.0.1' : host) + ':' + p + '/?t=' + token);
    } else {
      if (!hasSender) {
        console.log('WARNING: ORCA_TERMINAL_HANDLE is not set. Start it with /inbox so it runs in its own Orca terminal; ' +
          'answers to the coordinator will fail.');
      }
      if (recovered.length) console.log('recovered ' + recovered.length + ' item(s) stuck in sending');
      console.log('Factory inbox: http://127.0.0.1:' + p + '/?t=' + token);
    }
  });
}
