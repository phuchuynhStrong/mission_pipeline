// Mac Bridge daemon: syncs local ~/.claude/pipeline + heartbeats to a central Fleet Hub,
// and executes remote commands (answer escalations, manual dispatch, retry, autopilot, etc.).
// Pure Node 24 built-ins only.
// Run: HUB_URL=https://hub.example.com HUB_BRIDGE_TOKEN=... node inbox/bridge.mjs
import fs from 'node:fs';
import fsp from 'node:fs/promises';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

import { isValidMachineId, isValidSyncRelPath } from './lib/hub.mjs';
import { defaultWorkerList, clearNotice, resumeWatchdog } from './lib/overview.mjs';
import { getItem, claimAnswer, recordDelivery, closeItem, appendDiscuss, recordDiscussDelivery } from './lib/items.mjs';
import { deliver, deliverDiscuss } from './lib/deliver.mjs';
import { createSchedule, launchBody, sendOutsideAsk, defaultRepoList } from './lib/schedules.mjs';

const DEFAULT_HEARTBEAT_MS = 15_000;
const DEFAULT_DEBOUNCE_MS = 500;
const STREAM_RECONNECT_MS = 2_000;
const TERMINAL = new Set(['done', 'aborted']);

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
      if (e.name === 'inbox-token' || e.name === 'bridge-token') continue;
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

export function createBridge({
  hubUrl,
  bridgeToken,
  machineId = sanitizeMachineId(process.env.MACHINE_ID || os.hostname()),
  machineName = process.env.MACHINE_NAME || os.hostname(),
  home = defaultHome(),
  heartbeatMs = Number(process.env.BRIDGE_HEARTBEAT_MS || DEFAULT_HEARTBEAT_MS),
  debounceMs = Number(process.env.BRIDGE_DEBOUNCE_MS || DEFAULT_DEBOUNCE_MS),
  maxMissions = process.env.BRIDGE_MAX_MISSIONS ? Number(process.env.BRIDGE_MAX_MISSIONS) : null,
  repos = null,
  repoList = defaultRepoList,
  workerList = defaultWorkerList,
  deliverRun = null,
  fetchImpl = globalThis.fetch,
  enableCommandStream = true,
  log = () => {},
} = {}) {
  if (!hubUrl) throw new Error('hubUrl is required');
  if (!bridgeToken) throw new Error('bridgeToken is required');
  if (!isValidMachineId(machineId)) throw new Error('invalid machineId: ' + machineId);

  const baseUrl = String(hubUrl).replace(/\/+$/, '');
  const resolvedHome = path.resolve(home);
  const deliverOpts = deliverRun ? { run: deliverRun } : {};
  let needsFullSync = true;
  let lastRunIds = [];
  let lastCoordinatorRunId = null;
  let cachedRepos = Array.isArray(repos) ? repos : [];
  let stopped = false;
  let watcher = null;
  let hbTimer = null;
  let debounceTimer = null;
  let streamAbort = null;
  let streamReconnectTimer = null;
  const pendingPaths = new Set();
  const seenCommands = new Set();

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
    };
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
        const claim = await claimAnswer(p.id, p.text);
        if (!claim.ok) {
          error = claim.reason;
          result = { statusCode: claim.reason === 'not_found' ? 404 : 409, reason: claim.reason, item: await getItem(p.id) };
        } else {
          const del = await deliver(claim.item, deliverOpts);
          const item = await recordDelivery(p.id, del);
          await syncDelta(['escalations/' + p.id + '.json']).catch(() => {});
          ok = true;
          result = { item };
        }
      } else if (cmd.type === 'discuss_escalation') {
        const app = await appendDiscuss(p.id, p.text);
        if (!app.ok) {
          error = app.reason;
          result = { statusCode: app.reason === 'not_found' ? 404 : 409, reason: app.reason, item: app.item || await getItem(p.id) };
        } else {
          const del = await deliverDiscuss(app.item, p.text, deliverOpts);
          const item = await recordDiscussDelivery(p.id, app.message.id, del);
          await syncDelta(['escalations/' + p.id + '.json']).catch(() => {});
          ok = true;
          result = { item, message: app.message };
        }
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
            mode: p.mode || 'normal',
          });
          await syncDelta(['schedules/' + schedule.id + '.json']).catch(() => {});
          ok = true;
          result = { mode: 'scheduled', schedule };
        } else {
          const label = p.ticket || String(p.prompt || '').slice(0, 40);
          const res = await sendOutsideAsk({
            home: resolvedHome,
            subject: 'Launch ' + label,
            body: launchBody({
              ticket: p.ticket || '',
              prompt: p.prompt || '',
              repo: localRepo,
              base_branch: p.base_branch || '',
              autopilot: p.autopilot === true,
              mode: p.mode || 'normal',
            }),
            ...deliverOpts,
          });
          if (!res.ok) {
            error = res.error || 'launch_failed';
          } else {
            ok = true;
            result = { mode: 'now', message_id: res.message_id };
          }
        }
      } else if (cmd.type === 'set_autopilot') {
        const flag = p.autopilot ? 'on' : 'off';
        const res = await sendOutsideAsk({
          home: resolvedHome,
          subject: `Autopilot ${flag} ${p.kind} ${p.id}`,
          body: `Set autopilot ${flag} for ${p.kind} ${p.slug}/${p.id}`,
          ...deliverOpts,
        });
        if (!res.ok) error = res.error || 'autopilot_failed';
        else { ok = true; result = { message_id: res.message_id, autopilot: p.autopilot }; }
      } else if (cmd.type === 'retry_mission') {
        const stage = p.stage || 'current';
        const res = await sendOutsideAsk({
          home: resolvedHome,
          subject: `Retry ${stage} for ${p.id}`,
          body: `Retry stage ${stage} for mission ${p.slug}/${p.id}.`,
          ...deliverOpts,
        });
        if (!res.ok) error = res.error || 'retry_failed';
        else { ok = true; result = { message_id: res.message_id, stage }; }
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
  }

  return { start, stop, syncFull, syncDelta, heartbeat, executeCommand, machineId };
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
  const hubUrl = cli.hubUrl || process.env.HUB_URL;
  const bridgeToken = cli.bridgeToken || process.env.HUB_BRIDGE_TOKEN;
  if (!hubUrl || !bridgeToken) {
    console.error('Usage: HUB_URL=https://hub.example.com HUB_BRIDGE_TOKEN=<token> node inbox/bridge.mjs [--id <id>] [--name <name>]');
    process.exit(2);
  }
  const bridge = createBridge({
    hubUrl,
    bridgeToken,
    machineId: cli.machineId || sanitizeMachineId(process.env.MACHINE_ID || os.hostname()),
    machineName: cli.machineName || process.env.MACHINE_NAME || os.hostname(),
    home: cli.home || defaultHome(),
    log: (msg) => console.log('[' + new Date().toISOString() + '] ' + msg),
  });
  console.log('Starting Mac Bridge "' + bridge.machineId + '" -> ' + hubUrl);
  await bridge.start();
  process.on('SIGINT', () => { bridge.stop(); process.exit(0); });
  process.on('SIGTERM', () => { bridge.stop(); process.exit(0); });
}
