// Phase 4 QoL helpers: Linear-prefix defaults & stale worktree cleanup. Node built-ins only.
import { execFile } from 'node:child_process';
import crypto from 'node:crypto';
import fsp from 'node:fs/promises';
import os from 'node:os';
import path from 'node:path';

export const PREFIX_RE = /^[A-Za-z][A-Za-z0-9_-]{0,20}$/;
const NOT_MISSION_DIRS = new Set(['files', 'escalations', 'proposals', 'epics', 'schedules']);
const TERMINAL_STAGES = new Set(['done', 'aborted']);

function orcaCmd() {
  return process.env.ORCA_CLI_COMMAND || 'orca';
}

function defaultHome() {
  return process.env.PIPELINE_HOME || path.join(os.homedir(), '.claude', 'pipeline');
}

function defaultsFile(home = defaultHome()) {
  return path.join(home, 'defaults.json');
}

async function readJson(file) {
  try {
    return JSON.parse(await fsp.readFile(file, 'utf8'));
  } catch {
    return null;
  }
}

async function writeAtomic(file, obj) {
  await fsp.mkdir(path.dirname(file), { recursive: true });
  const tmp = file + '.tmp-' + process.pid + '-' + crypto.randomBytes(4).toString('hex');
  try {
    await fsp.writeFile(tmp, JSON.stringify(obj, null, 2) + '\n', { encoding: 'utf8', flag: 'wx' });
    await fsp.rename(tmp, file);
  } catch (err) {
    await fsp.rm(tmp, { force: true });
    throw err;
  }
}

/** Read saved Linear-prefix -> { repo, base_branch } defaults. */
export async function readDefaults(home = defaultHome()) {
  const data = await readJson(defaultsFile(home));
  const raw = data && typeof data.prefixes === 'object' && !Array.isArray(data.prefixes) ? data.prefixes : {};
  const prefixes = {};
  for (const [k, v] of Object.entries(raw)) {
    if (!PREFIX_RE.test(k) || !v || typeof v !== 'object') continue;
    const repo = typeof v.repo === 'string' ? v.repo.trim() : '';
    const base_branch = typeof v.base_branch === 'string' ? v.base_branch.trim() : '';
    if (repo) prefixes[k.toUpperCase()] = { repo, base_branch };
  }
  return { prefixes };
}

/** Upsert or delete one prefix default. */
export async function updateDefault({ prefix, repo = '', base_branch = '', remove = false }, home = defaultHome()) {
  const p = typeof prefix === 'string' ? prefix.trim().toUpperCase() : '';
  if (!PREFIX_RE.test(p)) {
    const e = new Error('invalid prefix');
    e.code = 'BAD_VALUE';
    throw e;
  }
  const cur = await readDefaults(home);
  if (remove) {
    delete cur.prefixes[p];
  } else {
    const r = typeof repo === 'string' ? repo.trim() : '';
    const b = typeof base_branch === 'string' ? base_branch.trim() : '';
    if (!r) {
      const e = new Error('repo is required');
      e.code = 'BAD_VALUE';
      throw e;
    }
    cur.prefixes[p] = { repo: r, base_branch: b };
  }
  await writeAtomic(defaultsFile(home), cur);
  return cur;
}

function isInside(child, parent) {
  const rel = path.relative(parent, child);
  return rel !== '' && !rel.startsWith('..') && !path.isAbsolute(rel);
}

async function realOrNull(p) {
  try {
    return await fsp.realpath(p);
  } catch {
    return null;
  }
}

/** List worktrees on disk belonging to finished/aborted missions (safe subset inside workspacesRoot). */
export async function listStaleWorktrees({
  home = defaultHome(),
  workspacesRoot = path.join(os.homedir(), 'orca', 'workspaces'),
} = {}) {
  const realWs = await realOrNull(workspacesRoot);
  if (!realWs) return [];
  let slugs;
  try {
    slugs = (await fsp.readdir(home, { withFileTypes: true }))
      .filter((d) => d.isDirectory() && !NOT_MISSION_DIRS.has(d.name) && !d.name.startsWith('.'))
      .map((d) => d.name)
      .sort();
  } catch {
    return [];
  }
  const out = [];
  const seen = new Set();
  for (const slug of slugs) {
    let names;
    try {
      names = (await fsp.readdir(path.join(home, slug))).filter((n) => n.endsWith('.json')).sort();
    } catch {
      continue;
    }
    for (const name of names) {
      const m = await readJson(path.join(home, slug, name));
      if (!m || !TERMINAL_STAGES.has(m.stage)) continue;
      const wt = m?.stages?.worktree?.path;
      if (typeof wt !== 'string' || !wt.trim()) continue;
      const realWt = await realOrNull(wt);
      if (!realWt || seen.has(realWt) || !isInside(realWt, realWs)) continue;
      seen.add(realWt);
      out.push({
        repo_slug: m.repo_slug || slug,
        id: m.id || name.replace(/\.json$/, ''),
        ticket: m.ticket || null,
        title: m.title || '',
        stage: m.stage,
        updated: m.updated || null,
        worktree_path: realWt,
      });
    }
  }
  out.sort((a, b) => String(b.updated || '').localeCompare(String(a.updated || '')));
  return out;
}

export function defaultWorktreeRmRun(args) {
  return new Promise((resolve, reject) => {
    execFile(orcaCmd(), args, { timeout: 25_000, maxBuffer: 4 * 1024 * 1024 }, (err, stdout, stderr) => {
      if (err) {
        let parsed = null;
        try { parsed = JSON.parse(stdout || ''); } catch { /* ignore */ }
        const msg = parsed?.error?.message || String(stdout || stderr || err.message || err).trim().slice(0, 300);
        const e = new Error(msg || 'orca worktree rm failed');
        e.code = parsed?.error?.code || 'CLI_ERROR';
        return reject(e);
      }
      try {
        const out = JSON.parse(stdout);
        if (!out || out.ok === false) {
          const e = new Error(out?.error?.message || 'orca worktree rm returned an error');
          e.code = out?.error?.code || 'CLI_ERROR';
          return reject(e);
        }
        resolve(out.result || {});
      } catch (parseErr) {
        reject(new Error(`orca worktree rm output is not JSON: ${parseErr.message}`));
      }
    });
  });
}

/** Safely remove one stale worktree (only if it is listed as a stale finished-mission worktree). */
export async function removeStaleWorktree(wtPath, {
  home = defaultHome(),
  workspacesRoot = path.join(os.homedir(), 'orca', 'workspaces'),
  run = defaultWorktreeRmRun,
} = {}) {
  const realTarget = await realOrNull(wtPath);
  if (!realTarget) {
    const e = new Error('worktree path does not exist');
    e.code = 'NOT_FOUND';
    throw e;
  }
  const stale = await listStaleWorktrees({ home, workspacesRoot });
  if (!stale.some((s) => s.worktree_path === realTarget)) {
    const e = new Error('path is not a stale finished-mission worktree');
    e.code = 'FORBIDDEN';
    throw e;
  }
  await run(['worktree', 'rm', '--worktree', 'path:' + realTarget, '--json']);
  return { ok: true, removed: realTarget };
}
