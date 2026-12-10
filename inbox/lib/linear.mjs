// Linear ticket reader and list/search wrapper for the factory inbox.
// Uses Orca's connected Linear integration (`orca linear ... --json`). Node built-ins only.
import { execFile } from 'node:child_process';

export const LINEAR_KEY_RE = /^[A-Za-z][A-Za-z0-9_-]{0,30}-\d+$/;
export const LINEAR_UUID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
export const ALLOWED_FILTERS = new Set(['assigned', 'created', 'all', 'completed', 'open']);
const TEAM_RE = /^[A-Za-z0-9_-]{1,64}$/;

const ISSUE_CACHE_MS = 60_000;
const LIST_CACHE_MS = 30_000;
const CLI_TIMEOUT_MS = 25_000;

const issueCache = new Map();
const listCache = new Map();

export function resetLinearCache() {
  issueCache.clear();
  listCache.clear();
}

export function isValidLinearId(id) {
  return typeof id === 'string' && (LINEAR_KEY_RE.test(id) || LINEAR_UUID_RE.test(id));
}

function orcaCmd() {
  return process.env.ORCA_CLI_COMMAND || 'orca';
}

export function defaultLinearRun(args) {
  return new Promise((resolve, reject) => {
    execFile(orcaCmd(), args, { timeout: CLI_TIMEOUT_MS, maxBuffer: 16 * 1024 * 1024 }, (err, stdout, stderr) => {
      if (err) {
        const detail = String(stdout || stderr || err.message || err).trim();
        let parsed = null;
        try { parsed = JSON.parse(stdout || ''); } catch { /* ignore */ }
        const msg = parsed?.error?.message || detail.slice(0, 400);
        const e = new Error(msg || 'orca linear command failed');
        e.code = parsed?.error?.code || 'CLI_ERROR';
        return reject(e);
      }
      try {
        const out = JSON.parse(stdout);
        if (!out || out.ok === false) {
          const e = new Error(out?.error?.message || 'orca linear returned an error');
          e.code = out?.error?.code || 'CLI_ERROR';
          return reject(e);
        }
        resolve(out.result);
      } catch (parseErr) {
        const e = new Error(`orca linear output is not JSON: ${parseErr.message}`);
        e.code = 'BAD_JSON';
        reject(e);
      }
    });
  });
}

/** Fetch one Linear issue with comments, children, attachments and relations. */
export async function fetchLinearIssue(rawId, { refresh = false, run = defaultLinearRun, now = Date.now() } = {}) {
  const id = typeof rawId === 'string' ? rawId.trim() : '';
  if (!isValidLinearId(id)) {
    const e = new Error('invalid Linear issue id');
    e.code = 'BAD_ID';
    throw e;
  }
  const cacheKey = LINEAR_KEY_RE.test(id) ? id.toUpperCase() : id.toLowerCase();
  if (!refresh) {
    const hit = issueCache.get(cacheKey);
    if (hit && now - hit.at < ISSUE_CACHE_MS) return hit.data;
  }
  const result = await run([
    'linear', 'issue', id,
    '--comments', '--children', '--attachments', '--relations', '--json',
  ]);
  if (!result || !result.issue) {
    const e = new Error('Linear issue not found');
    e.code = 'NOT_FOUND';
    throw e;
  }
  const data = {
    issue: result.issue,
    comments: Array.isArray(result.comments) ? result.comments : [],
    children: Array.isArray(result.children) ? result.children : [],
    attachments: Array.isArray(result.attachments) ? result.attachments : [],
    relations: Array.isArray(result.relations) ? result.relations : [],
    meta: result.meta || null,
    fetched_at: new Date(now).toISOString(),
  };
  issueCache.set(cacheKey, { at: now, data });
  return data;
}

/** List Linear issues for triage / launch picker. */
export async function fetchLinearList({
  filter = 'assigned',
  team = '',
  limit = 30,
  refresh = false,
  run = defaultLinearRun,
  now = Date.now(),
} = {}) {
  const f = ALLOWED_FILTERS.has(filter) ? filter : 'assigned';
  const t = typeof team === 'string' && TEAM_RE.test(team.trim()) ? team.trim() : '';
  const n = Math.min(50, Math.max(1, Number.isFinite(Number(limit)) ? Math.floor(Number(limit)) : 30));
  const cacheKey = `${f}|${t}|${n}`;
  if (!refresh) {
    const hit = listCache.get(cacheKey);
    if (hit && now - hit.at < LIST_CACHE_MS) return hit.data;
  }
  const args = ['linear', 'list', '--filter', f, '--limit', String(n), '--json'];
  if (t) args.splice(args.length - 1, 0, '--team', t);
  const result = await run(args);
  const data = {
    issues: Array.isArray(result?.issues) ? result.issues : [],
    truncated: Boolean(result?.truncated),
    meta: result?.meta || null,
    fetched_at: new Date(now).toISOString(),
  };
  listCache.set(cacheKey, { at: now, data });
  return data;
}

/** Search Linear issues by query string. */
export async function fetchLinearSearch(rawQuery, { limit = 20, run = defaultLinearRun, now = Date.now() } = {}) {
  const q = typeof rawQuery === 'string' ? rawQuery.trim() : '';
  if (!q) {
    const e = new Error('query required');
    e.code = 'BAD_QUERY';
    throw e;
  }
  const n = Math.min(50, Math.max(1, Number.isFinite(Number(limit)) ? Math.floor(Number(limit)) : 20));
  const result = await run(['linear', 'search', q, '--limit', String(n), '--json']);
  return {
    issues: Array.isArray(result?.issues) ? result.issues : (Array.isArray(result?.results) ? result.results : []),
    meta: result?.meta || null,
    fetched_at: new Date(now).toISOString(),
  };
}

export function isLinearWebUrl(rawUrl) {
  if (typeof rawUrl !== 'string' || !rawUrl.trim()) return false;
  try {
    const u = new URL(rawUrl.trim());
    return u.protocol === 'https:' && (u.hostname === 'linear.app' || u.hostname.endsWith('.linear.app'));
  } catch {
    return false;
  }
}

/** Open a linear.app URL inside Orca's built-in browser tab. */
export async function openLinearInOrcaBrowser(rawUrl, { run = defaultLinearRun } = {}) {
  const url = typeof rawUrl === 'string' ? rawUrl.trim() : '';
  if (!isLinearWebUrl(url)) {
    const e = new Error('only https://linear.app URLs are allowed');
    e.code = 'BAD_URL';
    throw e;
  }
  const result = await run(['tab', 'create', '--url', url, '--focus', '--json']);
  return { ok: true, url, result };
}
