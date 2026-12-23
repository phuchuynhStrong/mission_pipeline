// Factory inbox item store. Node built-ins only. See inbox/CONTRACT.md.
import fs from 'node:fs';
import fsp from 'node:fs/promises';
import os from 'node:os';
import path from 'node:path';
import crypto from 'node:crypto';

export const STATIONS = ['review', 'greptile', 'implementer_failed', 'escalation', 'validate', 'risk_gate', 'question', 'precheck', 'ui_review', 'qa_confirm',
  'recheck', 'epic_wait', 'coordinator', 'early_choices', 'bench']; // scripts/state.py STATIONS, same order
export const TRIAGE_STATUSES = ['active', 'on_hold'];
const CLAIMABLE = new Set(['open', 'delivery_failed']);
const STALE_LOCK_MS = 30_000;
const STUCK_SENDING_MS = 60_000; // a "sending" item older than this is closable (server stopped mid-send)
const LOCK_WAIT_MS = 2_000;
const LOCK_POLL_MS = 20;
const ID_RE = /^[A-Za-z0-9][A-Za-z0-9_.-]*$/;
export const MAX_SNAPSHOT_BYTES = 5 * 1024 * 1024;
const MAX_ANNOTATIONS = 200;
const MAX_ANNOTATION_TEXT = 4000;

function pipelineHome() {
  return process.env.PIPELINE_HOME || path.join(os.homedir(), '.claude', 'pipeline');
}

function itemsDir(home = null) {
  return path.join(home || pipelineHome(), 'escalations');
}

function validId(id) {
  return typeof id === 'string' && ID_RE.test(id) && !id.includes('..');
}

function itemPath(id, home = null) {
  return path.join(itemsDir(home), id + '.json');
}

// ISO 8601 in local time with the UTC offset, e.g. 2026-12-09T11:38:58+07:00.
function isoNow(d = new Date()) {
  const p = (n) => String(n).padStart(2, '0');
  const off = -d.getTimezoneOffset();
  const sign = off >= 0 ? '+' : '-';
  const a = Math.abs(off);
  return d.getFullYear() + '-' + p(d.getMonth() + 1) + '-' + p(d.getDate()) +
    'T' + p(d.getHours()) + ':' + p(d.getMinutes()) + ':' + p(d.getSeconds()) +
    sign + p(Math.floor(a / 60)) + ':' + p(a % 60);
}

function compactStamp(d) {
  const p = (n) => String(n).padStart(2, '0');
  return '' + d.getFullYear() + p(d.getMonth() + 1) + p(d.getDate()) +
    'T' + p(d.getHours()) + p(d.getMinutes()) + p(d.getSeconds());
}

function safePart(s) {
  return String(s).replace(/[^A-Za-z0-9_.-]/g, '-').replace(/\.{2,}/g, '-');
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

async function writeAtomicBytes(file, buf) {
  const dir = path.dirname(file);
  await fsp.mkdir(dir, { recursive: true });
  const tmp = file + '.tmp-' + process.pid + '-' + crypto.randomBytes(4).toString('hex');
  try {
    await fsp.writeFile(tmp, buf, { flag: 'wx' });
    await fsp.rename(tmp, file);
  } catch (err) {
    await fsp.rm(tmp, { force: true });
    throw err;
  }
}

async function captureDetailSnapshot(id, detailPath, capturedAt) {
  if (typeof detailPath !== 'string' || !detailPath.trim()) return null;
  try {
    const st = await fsp.stat(detailPath);
    if (!st.isFile() || st.size > MAX_SNAPSHOT_BYTES) return null;
    const data = await fsp.readFile(detailPath);
    if (data.length > MAX_SNAPSHOT_BYTES) return null;
    const sha256 = crypto.createHash('sha256').update(data).digest('hex');
    const file = id + '.snapshot';
    await writeAtomicBytes(path.join(itemsDir(), file), data);
    return { sha256, size: data.length, file, captured_at: capturedAt };
  } catch {
    return null;
  }
}

/**
 * Normalize escalation options: preserves plain strings and structured objects
 * `{ label, image_path?, caption? }` for 100% backwards compatibility with string[].
 */
export function normalizeOptions(raw) {
  if (!Array.isArray(raw)) return [];
  const out = [];
  for (const entry of raw) {
    if (typeof entry === 'string') {
      out.push(entry);
    } else if (entry && typeof entry === 'object' && !Array.isArray(entry)) {
      const label = typeof entry.label === 'string' ? entry.label.trim() : '';
      if (!label) continue;
      const opt = { label };
      if (typeof entry.image_path === 'string' && entry.image_path.trim()) {
        opt.image_path = entry.image_path.trim();
      }
      if (typeof entry.caption === 'string' && entry.caption.trim()) {
        opt.caption = entry.caption.trim();
      }
      out.push(opt);
    } else if (entry !== null && entry !== undefined) {
      out.push(String(entry));
    }
  }
  return out;
}

/**
 * Normalize draft annotations attached to an answer or discuss message.
 * Supports line-anchored comments and screenshot image_pin comments.
 */
export function normalizeAnnotations(raw) {
  if (!Array.isArray(raw) || raw.length === 0) return [];
  const out = [];
  for (const a of raw) {
    if (out.length >= MAX_ANNOTATIONS) break;
    if (!a || typeof a !== 'object' || Array.isArray(a)) continue;
    const comment = typeof a.comment === 'string' ? a.comment.trim().slice(0, MAX_ANNOTATION_TEXT) : '';
    if (!comment) continue;
    const kind = a.kind === 'image_pin' ? 'image_pin' : 'line';
    const file = typeof a.file === 'string' && a.file.trim() ? a.file.trim().slice(0, 500) : null;
    const version = a.version === 'sent' ? 'sent' : a.version === 'current' ? 'current' : null;
    if (kind === 'image_pin') {
      const x = Number(a.x_pct);
      const y = Number(a.y_pct);
      if (!Number.isFinite(x) || !Number.isFinite(y)) continue;
      const x_pct = Math.round(Math.min(100, Math.max(0, x)) * 10) / 10;
      const y_pct = Math.round(Math.min(100, Math.max(0, y)) * 10) / 10;
      const pin = Number.isInteger(a.pin) && a.pin > 0 ? a.pin : out.filter((i) => i.kind === 'image_pin').length + 1;
      const entry = { kind: 'image_pin', file, x_pct, y_pct, pin, comment };
      if (version) entry.version = version;
      out.push(entry);
    } else {
      const ls = Number(a.line_start);
      const le = a.line_end !== undefined && a.line_end !== null ? Number(a.line_end) : ls;
      const line_start = Number.isInteger(ls) && ls > 0 ? ls : null;
      const line_end = Number.isInteger(le) && le > 0 ? (line_start && le < line_start ? line_start : le) : line_start;
      const quote = typeof a.quote === 'string' && a.quote.trim() ? a.quote.trim().slice(0, 1000) : null;
      const entry = { kind: 'line', file, line_start, line_end, quote, comment };
      if (version) entry.version = version;
      out.push(entry);
    }
  }
  return out;
}

async function readItem(id, dir = itemsDir()) {
  try {
    return JSON.parse(await fsp.readFile(path.join(dir, id + '.json'), 'utf8'));
  } catch {
    return null;
  }
}

// --- locking: in-memory chain per id (same process) + "wx" lock file (other processes).
const memLocks = new Map();

async function acquireFileLock(id, home = null) {
  const dir = itemsDir(home);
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

// Break a stale lock: rename it to a unique name (atomic, only one breaker wins), delete the
// renamed file, then the caller retries the exclusive create. If the renamed file turns out to be
// fresh (another breaker already replaced the stale lock between our stat and our rename), put it
// back with link(), which fails when a lock exists again, so a live holder keeps its lock.
async function breakStaleLock(lockFile) {
  const moved = lockFile + '.stale-' + process.pid + '-' + crypto.randomBytes(4).toString('hex');
  try {
    await fsp.rename(lockFile, moved);
  } catch (err) {
    if (err.code === 'ENOENT') return; // another process broke it first
    throw err;
  }
  try {
    const st = await fsp.stat(moved);
    if (Date.now() - st.mtimeMs <= STALE_LOCK_MS) {
      try {
        await fsp.link(moved, lockFile);
      } catch (err) {
        if (err.code !== 'EEXIST') throw err;
      }
    }
  } finally {
    await fsp.rm(moved, { force: true });
  }
}

// Runs fn() while holding both locks. Resolves {locked:false} when the file lock stays busy.
async function withLock(id, fn, home = null) {
  const key = (home ? path.resolve(home) + ':' : '') + id;
  const prev = memLocks.get(key) || Promise.resolve();
  let release;
  const mine = new Promise((r) => { release = r; });
  const chain = prev.then(() => mine);
  memLocks.set(key, chain);
  await prev;
  try {
    const lockFile = await acquireFileLock(id, home);
    if (!lockFile) return { locked: false };
    try {
      return { locked: true, value: await fn() };
    } finally {
      await fsp.rm(lockFile, { force: true });
    }
  } finally {
    release();
    if (memLocks.get(key) === chain) memLocks.delete(key);
  }
}

// --- public API

export async function createItem(fields = {}) {
  if (!STATIONS.includes(fields.station)) throw new Error('createItem: bad station ' + fields.station);
  const hasMission = fields.mission !== null && fields.mission !== undefined;
  let missionMeta = null;
  let idPart = 'coordinator';
  if (hasMission) {
    const m = fields.mission;
    if (!m || !m.repo_slug || !m.id) throw new Error('createItem: mission.repo_slug and mission.id are required');
    missionMeta = { repo_slug: m.repo_slug, id: m.id, ticket: m.ticket ?? null, title: m.title ?? '' };
    idPart = safePart(m.id);
  }
  const r = fields.route;
  if (!r || !r.run_id) throw new Error('createItem: route.run_id is required');
  let route;
  if (r.kind === 'outside_ask') route = { kind: 'outside_ask', run_id: r.run_id };
  else if (r.kind === 'worker_reply') {
    if (!r.msg_id || !r.from_handle) throw new Error('createItem: worker_reply needs msg_id and from_handle');
    route = { kind: 'worker_reply', run_id: r.run_id, msg_id: r.msg_id, from_handle: r.from_handle };
  } else throw new Error('createItem: bad route kind ' + r.kind);
  if (typeof fields.question !== 'string' || !fields.question) throw new Error('createItem: question is required');

  const now = new Date();
  const at = isoNow(now);
  const title = !hasMission && typeof fields.title === 'string' && fields.title.trim() ? fields.title.trim() : null;
  for (;;) {
    const id = compactStamp(now) + '-' + idPart + '-' + fields.station + '-' + crypto.randomBytes(2).toString('hex');
    if (fs.existsSync(itemPath(id))) continue; // 4-hex clash in the same second: pick again
    const detail_path = fields.detail_path ?? null;
    const detail_snapshot = detail_path ? await captureDetailSnapshot(id, detail_path, at) : null;
    const item = {
      id,
      created: at,
      updated: at,
      station: fields.station,
      mission: missionMeta,
      question: fields.question,
      options: normalizeOptions(fields.options),
      recommendation: fields.recommendation ?? null,
      detail_path,
      route,
      status: 'open',
      answer: null,
      delivery: null,
      closed_reason: null,
    };
    if (title) item.title = title;
    if (detail_snapshot) item.detail_snapshot = detail_snapshot;
    await writeAtomic(itemPath(id), item);
    return item;
  }
}

export async function listItems({ status, home } = {}) {
  const dir = home ? path.join(home, 'escalations') : itemsDir();
  let names;
  try {
    names = await fsp.readdir(dir);
  } catch {
    return [];
  }
  const out = [];
  for (const name of names) {
    if (!name.endsWith('.json')) continue;
    const item = await readItem(name.slice(0, -5), dir);
    if (!item || typeof item !== 'object' || !item.id) continue;
    if (status && item.status !== status) continue;
    out.push(item);
  }
  out.sort((a, b) => {
    const pa = a.pinned === true ? 1 : 0;
    const pb = b.pinned === true ? 1 : 0;
    if (pb !== pa) return pb - pa;
    const ta = Date.parse(a.created) || 0;
    const tb = Date.parse(b.created) || 0;
    return tb - ta || String(b.id).localeCompare(String(a.id));
  });
  return out;
}

export async function getItem(id) {
  if (!validId(id)) return null;
  return readItem(id);
}

export async function claimAnswer(id, text, { annotations, doc_diff } = {}) {
  if (!validId(id) || !fs.existsSync(itemPath(id))) return { ok: false, reason: 'not_found' };
  const normAnn = normalizeAnnotations(annotations);
  const normDiff = typeof doc_diff === 'string' && doc_diff.trim() ? doc_diff : null;
  const res = await withLock(id, async () => {
    const item = await readItem(id);
    if (!item) return { ok: false, reason: 'not_found' };
    if (!CLAIMABLE.has(item.status)) return { ok: false, reason: 'not_claimable' };
    const at = isoNow();
    item.status = 'sending';
    const ans = { text: String(text), at };
    if (normAnn.length) ans.annotations = normAnn;
    if (normDiff) ans.doc_diff = normDiff;
    item.answer = ans;
    item.updated = at;
    await writeAtomic(itemPath(id), item);
    return { ok: true, item };
  });
  if (!res.locked) return { ok: false, reason: 'not_claimable' };
  return res.value;
}

async function mutate(id, fn) {
  if (!validId(id)) throw new Error('item not found: ' + id);
  const res = await withLock(id, async () => {
    const item = await readItem(id);
    if (!item) throw new Error('item not found: ' + id);
    fn(item);
    item.updated = isoNow();
    await writeAtomic(itemPath(id), item);
    return item;
  });
  if (!res.locked) throw new Error('item is locked: ' + id);
  return res.value;
}

/** Locked read-modify-write for side features (e.g. side chat) that must not touch delivery state. */
export async function updateItem(id, fn) {
  return mutate(id, fn);
}

export async function recordDelivery(id, { ok, message_id = null, error = null } = {}) {
  return mutate(id, (item) => {
    item.delivery = { ok: Boolean(ok), message_id: message_id ?? null, error: error ?? null, at: isoNow() };
    // Only a send in flight changes status; a closed item stays closed.
    if (item.status === 'sending') item.status = ok ? 'answered' : 'delivery_failed';
    if (ok) item.discussing = false;
  });
}

/** Append a user follow-up message to an open item's thread without closing the stop. */
export async function appendDiscuss(id, text, { annotations, doc_diff } = {}) {
  if (!validId(id) || !fs.existsSync(itemPath(id))) return { ok: false, reason: 'not_found' };
  const normAnn = normalizeAnnotations(annotations);
  const normDiff = typeof doc_diff === 'string' && doc_diff.trim() ? doc_diff : null;
  const res = await withLock(id, async () => {
    const item = await readItem(id);
    if (!item) return { ok: false, reason: 'not_found' };
    if (!CLAIMABLE.has(item.status)) return { ok: false, reason: 'not_discussable', item };
    const at = isoNow();
    const msg = { id: 'msg-' + crypto.randomBytes(3).toString('hex'), role: 'user', text: String(text), at, status: 'sending', error: null };
    if (normAnn.length) msg.annotations = normAnn;
    if (normDiff) msg.doc_diff = normDiff;
    if (!Array.isArray(item.thread)) item.thread = [];
    item.thread.push(msg);
    item.discussing = true;
    item.updated = at;
    await writeAtomic(itemPath(id), item);
    return { ok: true, item, message: msg };
  });
  if (!res.locked) return { ok: false, reason: 'locked' };
  return res.value;
}

/**
 * Update optional Inkdrop-style triage metadata (`triage_status`, `pinned`) on an item
 * without touching its delivery lifecycle `status`.
 */
export async function updateItemTriage(id, { triage_status, pinned } = {}) {
  const hasTriage = triage_status !== undefined;
  const hasPinned = pinned !== undefined;
  if (!hasTriage && !hasPinned) {
    throw Object.assign(new Error('triage_status or pinned is required'), { code: 'BAD_VALUE' });
  }
  if (hasTriage && !TRIAGE_STATUSES.includes(triage_status)) {
    throw Object.assign(new Error('invalid triage_status: ' + triage_status), { code: 'BAD_VALUE' });
  }
  if (hasPinned && typeof pinned !== 'boolean') {
    throw Object.assign(new Error('pinned must be a boolean'), { code: 'BAD_VALUE' });
  }
  if (!validId(id) || !fs.existsSync(itemPath(id))) {
    throw Object.assign(new Error('item not found: ' + id), { code: 'NOT_FOUND' });
  }
  return mutate(id, (item) => {
    if (hasTriage) item.triage_status = triage_status;
    if (hasPinned) item.pinned = pinned;
  });
}

/** Record delivery outcome for a specific user follow-up message in item.thread. */
export async function recordDiscussDelivery(id, msgId, { ok, message_id = null, error = null, sender_handle = null } = {}) {
  return mutate(id, (item) => {
    const thread = Array.isArray(item.thread) ? item.thread : [];
    const msg = thread.find((m) => m && m.id === msgId);
    if (msg) {
      msg.status = ok ? 'sent' : 'failed';
      msg.message_id = message_id ?? null;
      msg.error = error ?? null;
      if (typeof sender_handle === 'string' && sender_handle.trim()) {
        msg.sender_handle = sender_handle.trim();
      }
    }
    if (!ok) item.discussing = false;
  });
}

/** Append an agent (or user) reply directly to an item's thread. Deduplicates by message_id when provided. */
export async function appendThreadReply(id, text, role = 'agent', { message_id = null, in_reply_to = null, home = null } = {}) {
  if (!validId(id)) throw new Error('item not found: ' + id);
  const dir = itemsDir(home);
  const res = await withLock(id, async () => {
    const item = await readItem(id, dir);
    if (!item) throw new Error('item not found: ' + id);
    if (!Array.isArray(item.thread)) item.thread = [];
    if (message_id && item.thread.some((m) => m && m.message_id === message_id)) {
      return item;
    }
    const at = isoNow();
    const entry = { id: 'msg-' + crypto.randomBytes(3).toString('hex'), role, text: String(text), at, status: 'sent' };
    if (message_id) entry.message_id = message_id;
    if (in_reply_to) entry.in_reply_to = in_reply_to;
    item.thread.push(entry);
    if (role === 'agent') item.discussing = false;
    item.updated = at;
    await writeAtomic(itemPath(id, home), item);
    return item;
  }, home);
  if (!res.locked) throw new Error('item is locked: ' + id);
  return res.value;
}

// onlyClaimable: refuse unless the item is open or delivery_failed (throws code NOT_CLOSABLE, err.item).
export async function closeItem(id, reason, { onlyClaimable = false } = {}) {
  return mutate(id, (item) => {
    if (onlyClaimable && !CLAIMABLE.has(item.status)) {
      const e = new Error('item is not closable in status ' + item.status + ': ' + id);
      e.code = 'NOT_CLOSABLE';
      e.item = item;
      throw e;
    }
    item.status = 'closed';
    item.closed_reason = reason ?? null;
  });
}

// Open and delivery_failed items close; a "sending" item closes too when its updated time is
// more than 60 s old (a server that stopped mid-send left it there).
function closableByMission(item, now) {
  if (CLAIMABLE.has(item.status)) return true;
  if (item.status !== 'sending') return false;
  const t = Date.parse(item.updated);
  return Number.isNaN(t) || now - t > STUCK_SENDING_MS;
}

export async function closeMissionItems(repo_slug, mission_id, reason, { now = Date.now() } = {}) {
  let count = 0;
  for (const it of await listItems()) {
    if (it.mission?.repo_slug !== repo_slug || it.mission?.id !== mission_id) continue;
    if (!closableByMission(it, now)) continue;
    let closed = false;
    try {
      await mutate(it.id, (item) => {
        if (!closableByMission(item, now)) return; // changed since listing
        item.status = 'closed';
        item.closed_reason = reason ?? null;
        closed = true;
      });
    } catch {
      continue;
    }
    if (closed) count++;
  }
  return count;
}
