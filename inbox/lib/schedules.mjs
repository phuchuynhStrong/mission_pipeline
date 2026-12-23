// Scheduled starts, immediate launches, repo listing, and mid-flight autopilot toggles.
// Node built-ins only. Uses the same atomic write + lock protocol as inbox/lib/items.mjs.
import fsp from 'node:fs/promises';
import os from 'node:os';
import path from 'node:path';
import crypto from 'node:crypto';
import { execFileRunner } from './deliver.mjs';

const ID_RE = /^[A-Za-z0-9][A-Za-z0-9_.-]*$/;
const STALE_LOCK_MS = 30_000;
const LOCK_WAIT_MS = 2_000;
const LOCK_POLL_MS = 20;
const RECENT_DONE_MS = 7 * 24 * 60 * 60 * 1000;
const REPO_CACHE_MS = 5_000;
const SEND_TIMEOUT_MS = 30_000;
const EDITABLE = new Set(['scheduled', 'missed', 'failed']);

function orcaCmd() {
  return process.env.ORCA_CLI_COMMAND || 'orca';
}

function defaultHome() {
  return process.env.PIPELINE_HOME || path.join(os.homedir(), '.claude', 'pipeline');
}

function schedulesDir(home = defaultHome()) {
  return path.join(home, 'schedules');
}

function schedPath(id, home = defaultHome()) {
  return path.join(schedulesDir(home), id + '.json');
}

function validId(id) {
  return typeof id === 'string' && ID_RE.test(id) && !id.includes('..');
}

function isoNow(d = new Date()) {
  const p = (n) => String(n).padStart(2, '0');
  const off = -d.getTimezoneOffset();
  const sign = off >= 0 ? '+' : '-';
  const a = Math.abs(off);
  return d.getFullYear() + '-' + p(d.getMonth() + 1) + '-' + p(d.getDate()) +
    'T' + p(d.getHours()) + ':' + p(d.getMinutes()) + ':' + p(d.getSeconds()) +
    sign + p(Math.floor(a / 60)) + ':' + p(a % 60);
}

function compactStamp(d = new Date()) {
  const p = (n) => String(n).padStart(2, '0');
  return '' + d.getFullYear() + p(d.getMonth() + 1) + p(d.getDate()) +
    'T' + p(d.getHours()) + p(d.getMinutes()) + p(d.getSeconds());
}

async function writeAtomic(file, obj) {
  const dir = path.dirname(file);
  await fsp.mkdir(dir, { recursive: true });
  const tmp = file + '.tmp-' + process.pid + '-' + crypto.randomBytes(4).toString('hex');
  try {
    await fsp.writeFile(tmp, JSON.stringify(obj, null, 2) + '\n', { encoding: 'utf8', flag: 'wx' });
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

async function breakStaleLock(lockFile) {
  const moved = lockFile + '.stale-' + process.pid + '-' + crypto.randomBytes(4).toString('hex');
  try {
    await fsp.rename(lockFile, moved);
  } catch (err) {
    if (err.code === 'ENOENT') return;
    throw err;
  }
  try {
    const st = await fsp.stat(moved);
    if (Date.now() - st.mtimeMs <= STALE_LOCK_MS) {
      try {
        await fsp.link(moved, lockFile);
      } catch {
        // fresh lock already present
      }
    }
  } catch {
    // ignore
  }
  await fsp.rm(moved, { force: true });
}

async function acquireLock(id, home) {
  const dir = schedulesDir(home);
  const lockFile = path.join(dir, id + '.lock');
  await fsp.mkdir(dir, { recursive: true });
  const deadline = Date.now() + LOCK_WAIT_MS;
  for (;;) {
    try {
      const fh = await fsp.open(lockFile, 'wx');
      await fh.writeFile(JSON.stringify({ pid: process.pid, at: isoNow() }));
      await fh.close();
      return lockFile;
    } catch (err) {
      if (err.code !== 'EEXIST') throw err;
    }
    try {
      const st = await fsp.stat(lockFile);
      if (Date.now() - st.mtimeMs > STALE_LOCK_MS) {
        await breakStaleLock(lockFile);
        continue;
      }
    } catch (err) {
      if (err.code === 'ENOENT') continue;
      throw err;
    }
    if (Date.now() >= deadline) return null;
    await new Promise((r) => setTimeout(r, LOCK_POLL_MS));
  }
}

async function withLock(id, home, fn) {
  if (!validId(id)) {
    const e = new Error('bad schedule id');
    e.code = 'NOT_FOUND';
    throw e;
  }
  const lock = await acquireLock(id, home);
  if (!lock) {
    const e = new Error('schedule is locked');
    e.code = 'LOCKED';
    throw e;
  }
  try {
    return await fn();
  } finally {
    await fsp.rm(lock, { force: true });
  }
}

export async function getSchedule(id, { home = defaultHome() } = {}) {
  if (!validId(id)) return null;
  const s = await readJson(schedPath(id, home));
  return s && typeof s === 'object' && !Array.isArray(s) ? s : null;
}

export async function listSchedules({ home = defaultHome(), now = Date.now } = {}) {
  let names;
  try {
    names = (await fsp.readdir(schedulesDir(home))).filter((n) => n.endsWith('.json')).sort();
  } catch {
    return [];
  }
  const nowMs = typeof now === 'function' ? now() : Number(now);
  const out = [];
  for (const name of names) {
    const s = await readJson(path.join(schedulesDir(home), name));
    if (!s || typeof s !== 'object' || Array.isArray(s)) continue;
    if (s.status === 'sent' || s.status === 'canceled') {
      const u = typeof s.updated === 'string' ? Date.parse(s.updated) : NaN;
      if (Number.isNaN(u) || nowMs - u > RECENT_DONE_MS) continue;
    }
    out.push(s);
  }
  const rank = (st) => (st === 'scheduled' || st === 'sending' ? 0 : st === 'missed' || st === 'failed' ? 1 : 2);
  out.sort((a, b) => {
    const d = rank(a.status) - rank(b.status);
    if (d !== 0) return d;
    if (rank(a.status) < 2) {
      return (Date.parse(a.start_at) || 0) - (Date.parse(b.start_at) || 0);
    }
    return (Date.parse(b.updated) || 0) - (Date.parse(a.updated) || 0);
  });
  return out;
}

export async function createSchedule({
  home = defaultHome(), ticket = '', group_name = '', prompt = '', repo, base_branch = '', start_at, autopilot = false, live_cases = false, mode = 'normal', provider = '',
}) {
  const at = isoNow();
  const id = `sched-${compactStamp()}-${crypto.randomBytes(2).toString('hex')}`;
  const validMode = ['normal', 'plan', 'brainstorm'].includes(mode) ? mode : 'normal';
  const cleanProvider = typeof provider === 'string' ? provider.trim().toLowerCase() : '';
  const sched = {
    id,
    ticket: String(ticket || '').trim(),
    ...(String(group_name || '').trim() ? { group_name: String(group_name).trim() } : {}),
    prompt: String(prompt || '').trim(),
    repo: String(repo || '').trim(),
    repo_slug: path.basename(String(repo || '').trim()),
    base_branch: String(base_branch || '').trim(),
    autopilot: Boolean(autopilot),
    ...(live_cases === true ? { live_cases: true } : {}),
    mode: validMode,
    ...(cleanProvider ? { provider: cleanProvider } : {}),
    start_at: String(start_at),
    status: 'scheduled',
    created: at,
    updated: at,
    sent_at: null,
    message_id: null,
    error: null,
  };
  await writeAtomic(schedPath(id, home), sched);
  return sched;
}

export async function claimStartNow(id, { home = defaultHome() } = {}) {
  return withLock(id, home, async () => {
    const p = schedPath(id, home);
    const s = await readJson(p);
    if (!s) return { ok: false, reason: 'not_found' };
    if (!EDITABLE.has(s.status)) return { ok: false, reason: 'not_startable', schedule: s };
    s.status = 'sending';
    s.updated = isoNow();
    await writeAtomic(p, s);
    return { ok: true, schedule: s };
  });
}

export async function recordScheduleDelivery(id, result, { home = defaultHome() } = {}) {
  return withLock(id, home, async () => {
    const p = schedPath(id, home);
    const s = await readJson(p);
    if (!s) return null;
    const at = isoNow();
    if (result?.ok) {
      s.status = 'sent';
      s.sent_at = at;
      s.message_id = result.message_id ?? null;
      s.error = null;
    } else {
      s.status = 'failed';
      s.error = result?.error || 'send failed';
    }
    s.updated = at;
    await writeAtomic(p, s);
    return s;
  });
}

export async function cancelSchedule(id, { home = defaultHome() } = {}) {
  return withLock(id, home, async () => {
    const p = schedPath(id, home);
    const s = await readJson(p);
    if (!s) {
      const e = new Error('not found');
      e.code = 'NOT_FOUND';
      throw e;
    }
    if (!EDITABLE.has(s.status)) {
      const e = new Error('not cancelable');
      e.code = 'CONFLICT';
      e.schedule = s;
      throw e;
    }
    s.status = 'canceled';
    s.updated = isoNow();
    await writeAtomic(p, s);
    return s;
  });
}

export async function updateSchedule(id, patch, { home = defaultHome(), now = Date.now } = {}) {
  return withLock(id, home, async () => {
    const p = schedPath(id, home);
    const s = await readJson(p);
    if (!s) {
      const e = new Error('not found');
      e.code = 'NOT_FOUND';
      throw e;
    }
    if (!EDITABLE.has(s.status)) {
      const e = new Error('not editable');
      e.code = 'CONFLICT';
      e.schedule = s;
      throw e;
    }
    if ('start_at' in patch && patch.start_at !== undefined) {
      const ms = Date.parse(patch.start_at);
      if (Number.isNaN(ms)) {
        const e = new Error('bad start_at');
        e.code = 'BAD_VALUE';
        throw e;
      }
      s.start_at = String(patch.start_at);
      const nowMs = typeof now === 'function' ? now() : Number(now);
      if ((s.status === 'missed' || s.status === 'failed') && ms > nowMs) {
        s.status = 'scheduled';
        s.error = null;
      }
    }
    if ('autopilot' in patch && typeof patch.autopilot === 'boolean') {
      s.autopilot = patch.autopilot;
    }
    s.updated = isoNow();
    await writeAtomic(p, s);
    return s;
  });
}

export function parseTicketList(rawTicket = '', rawTickets = null) {
  const tokens = [];
  if (Array.isArray(rawTickets)) {
    for (const t of rawTickets) if (typeof t === 'string') tokens.push(...t.split(/[\s,]+/));
  } else if (typeof rawTickets === 'string' && rawTickets.trim()) {
    tokens.push(...rawTickets.split(/[\s,]+/));
  }
  if (typeof rawTicket === 'string' && rawTicket.trim()) {
    tokens.push(...rawTicket.split(/[\s,]+/));
  }
  const seen = new Set();
  const out = [];
  for (const tok of tokens) {
    const clean = tok.trim();
    if (!clean) continue;
    const key = clean.toUpperCase();
    if (!seen.has(key)) {
      seen.add(key);
      out.push(clean);
    }
  }
  return out;
}

export function launchBody({ id = '', ticket = '', tickets = null, group_name = '', prompt = '', repo = '', base_branch = '', autopilot = false, live_cases = false, mode = 'normal', provider = '' }) {
  const lines = [id ? `Start pipeline from schedule ${id}:` : 'Start pipeline from Factory Inbox:'];
  const list = parseTicketList(ticket, tickets);
  if (list.length > 1) {
    lines.push(`tickets: ${list.join(', ')}`);
    if (typeof group_name === 'string' && group_name.trim()) lines.push(`group_name: ${group_name.trim()}`);
  } else if (list.length === 1) {
    lines.push(`ticket: ${list[0]}`);
  }
  if (prompt) lines.push(`prompt: ${prompt}`);
  if (repo) lines.push(`repo: ${repo}`);
  if (base_branch) lines.push(`base_branch: ${base_branch}`);
  if (mode === 'plan') lines.push('mode: plan-only (--plan-only)');
  else if (mode === 'brainstorm') lines.push('spec_mode: brainstorm');
  if (typeof provider === 'string' && provider.trim()) lines.push(`provider: ${provider.trim().toLowerCase()}`);
  lines.push(`autopilot: ${autopilot ? 'true' : 'false'}`);
  if (live_cases === true) lines.push('flow: live_cases=on'); // as schedule_body in scripts/watchdog.py
  return lines.join('\n');
}

export async function readSharedRun(home = defaultHome()) {
  const c = await readJson(path.join(home, 'coordinator.json'));
  const rid = c && typeof c.run_id === 'string' && c.run_id.trim() ? c.run_id.trim() : null;
  return rid;
}

export async function sendOutsideAsk({ home = defaultHome(), subject, body, run = execFileRunner, from } = {}) {
  const runId = await readSharedRun(home);
  if (!runId) return { ok: false, message_id: null, error: 'coordinator.json has no run_id' };
  let dir;
  try {
    dir = await fsp.mkdtemp(path.join(os.tmpdir(), 'inbox-launch-'));
    const bodyFile = path.join(dir, 'body.txt');
    await fsp.writeFile(bodyFile, body, 'utf8');
    const args = ['orchestration', 'send', '--to', 'run:' + runId, '--type', 'question',
      '--subject', subject, '--body-file', bodyFile];
    if (typeof from === 'string' && from.trim()) args.push('--from', from.trim());
    args.push('--json');
    let out;
    try {
      out = await run(orcaCmd(), args, { timeout: SEND_TIMEOUT_MS });
    } catch (err) {
      const se = typeof err?.stderr === 'string' && err.stderr.trim() ? ': ' + err.stderr.trim() : '';
      return { ok: false, message_id: null, error: (err?.message || String(err)) + se };
    }
    const stdout = typeof out === 'string' ? out : String(out?.stdout ?? '');
    let parsed;
    try {
      parsed = JSON.parse(stdout);
    } catch {
      return { ok: false, message_id: null, error: 'orca output is not JSON: ' + stdout.slice(0, 400) };
    }
    if (parsed?.ok === false || parsed?.error) {
      const e = parsed.error;
      return { ok: false, message_id: null, error: typeof e === 'string' ? e : JSON.stringify(e ?? parsed) };
    }
    return { ok: true, message_id: parsed?.result?.messageId ?? null, error: null };
  } finally {
    if (dir) await fsp.rm(dir, { recursive: true, force: true });
  }
}

let repoCache = null;
export function resetRepoCache() {
  repoCache = null;
}

export async function defaultRepoList({ run = execFileRunner } = {}) {
  if (repoCache && Date.now() - repoCache.at < REPO_CACHE_MS) return repoCache.repos;
  const out = await run(orcaCmd(), ['repo', 'list', '--json'], { timeout: 15_000 });
  const stdout = typeof out === 'string' ? out : String(out?.stdout ?? '');
  const parsed = JSON.parse(stdout);
  const raw = parsed?.result?.repos || parsed?.result || [];
  const list = Array.isArray(raw) ? raw : [];
  const repos = list
    .filter((r) => r && typeof r.path === 'string' && r.path)
    .map((r) => ({
      name: r.name || path.basename(r.path),
      path: r.path,
      default_branch: r.defaultBranch || r.default_branch || '',
    }));
  repoCache = { at: Date.now(), repos };
  return repos;
}
