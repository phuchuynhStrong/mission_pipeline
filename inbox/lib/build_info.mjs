// Build/version metadata for Factory Inbox & Fleet Hub. Node built-ins only.
import fs from 'node:fs';
import path from 'node:path';
import { execFileSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const REPO_ROOT = path.resolve(HERE, '..', '..');

const COMMIT_ENV_KEYS = [
  'APP_COMMIT',
  'FACTORY_COMMIT',
  'RAILWAY_GIT_COMMIT_SHA',
  'RENDER_GIT_COMMIT',
  'VERCEL_GIT_COMMIT_SHA',
  'GITHUB_SHA',
  'GIT_COMMIT',
  'SOURCE_COMMIT',
];

const VERSION_ENV_KEYS = [
  'APP_VERSION',
  'FACTORY_VERSION',
];

export function normalizeCommit(raw) {
  const s = typeof raw === 'string' ? raw.trim() : '';
  if (!s) return null;
  if (/^[0-9a-f]{7,40}$/i.test(s)) return s.slice(0, 7).toLowerCase();
  return s.slice(0, 24);
}

export function normalizeVersion(raw) {
  const s = typeof raw === 'string' ? raw.trim().replace(/^v/i, '') : '';
  return s || null;
}

function readPluginVersion(repoRoot) {
  const candidates = [
    path.join(repoRoot, '.claude-plugin', 'plugin.json'),
    path.join(repoRoot, 'package.json'),
  ];
  for (const file of candidates) {
    try {
      const raw = fs.readFileSync(file, 'utf8');
      const parsed = JSON.parse(raw);
      const v = normalizeVersion(parsed && parsed.version);
      if (v) return v;
    } catch {
      // ignore missing/unparseable metadata file
    }
  }
  return null;
}

function readGitShortCommit(repoRoot) {
  try {
    const out = execFileSync('git', ['rev-parse', '--short=7', 'HEAD'], {
      cwd: repoRoot,
      encoding: 'utf8',
      stdio: ['ignore', 'pipe', 'ignore'],
      timeout: 2000,
    });
    return normalizeCommit(out);
  } catch {
    return null;
  }
}

export function resolveBuildInfo({
  env = process.env,
  repoRoot = REPO_ROOT,
  gitCommitFn = readGitShortCommit,
} = {}) {
  let version = null;
  for (const k of VERSION_ENV_KEYS) {
    version = normalizeVersion(env[k]);
    if (version) break;
  }
  if (!version) version = readPluginVersion(repoRoot) || '0.0.0';

  let commit = null;
  for (const k of COMMIT_ENV_KEYS) {
    commit = normalizeCommit(env[k]);
    if (commit) break;
  }
  if (!commit && typeof gitCommitFn === 'function') {
    commit = normalizeCommit(gitCommitFn(repoRoot));
  }

  return { version, commit };
}
