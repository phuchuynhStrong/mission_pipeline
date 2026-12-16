// Global worker LLM provider config (claude | codex | antigravity). Node built-ins only.
import { execFile } from 'node:child_process';
import crypto from 'node:crypto';
import fs from 'node:fs';
import fsp from 'node:fs/promises';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const PLUGIN_ROOT = path.resolve(HERE, '..', '..');
const PROVIDERS_JSON = path.resolve(PLUGIN_ROOT, 'skills', 'pipeline', 'references', 'providers.json');
const WATCHDOG_SCRIPT = path.resolve(PLUGIN_ROOT, 'scripts', 'watchdog.py');

const FALLBACK_CATALOG = {
  default: 'claude',
  providers: {
    claude: { label: 'Claude', agent: 'claude', default_model: 'opus' },
    codex: { label: 'Codex', agent: 'codex', default_model: 'gpt-6.2-sol' },
    antigravity: { label: 'Antigravity', agent: 'antigravity', default_model: 'gemini-4-neon' },
  },
};

const ALIASES = {
  agy: 'antigravity',
  gemini: 'antigravity',
  openai: 'codex',
};

let cachedCatalog = null;

export function loadProviderCatalog() {
  if (cachedCatalog) return cachedCatalog;
  try {
    const raw = JSON.parse(fs.readFileSync(PROVIDERS_JSON, 'utf8'));
    if (raw && typeof raw === 'object' && raw.providers && typeof raw.providers === 'object') {
      cachedCatalog = raw;
      return cachedCatalog;
    }
  } catch {
    // Hub Docker image or standalone run may not include skills/
  }
  cachedCatalog = FALLBACK_CATALOG;
  return cachedCatalog;
}

export function normalizeProvider(value) {
  if (typeof value !== 'string') return '';
  const cleaned = value.trim().toLowerCase().replace(/[^a-z0-9]+/g, '');
  if (!cleaned) return '';
  return ALIASES[cleaned] || cleaned;
}

export function isSupportedProvider(value) {
  const key = normalizeProvider(value);
  const cat = loadProviderCatalog();
  return Boolean(key && Object.prototype.hasOwnProperty.call(cat.providers, key));
}

export function providerList() {
  const cat = loadProviderCatalog();
  return Object.entries(cat.providers).map(([id, cfg]) => ({
    id,
    label: cfg?.label || id,
    agent: cfg?.agent || id,
    default_model: cfg?.default_model || '',
  }));
}

function defaultHome() {
  return process.env.PIPELINE_HOME || path.join(os.homedir(), '.claude', 'pipeline');
}

function providerFile(home = defaultHome()) {
  return path.join(home, 'provider.json');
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

export async function readProvider(home = defaultHome()) {
  const cat = loadProviderCatalog();
  const def = cat.default || 'claude';
  let active = def;
  let source = 'default';
  let updated = null;
  try {
    const raw = JSON.parse(await fsp.readFile(providerFile(home), 'utf8'));
    if (raw && typeof raw === 'object') {
      const k = normalizeProvider(raw.provider);
      if (k && Object.prototype.hasOwnProperty.call(cat.providers, k)) {
        active = k;
        source = 'config';
        updated = typeof raw.updated === 'string' ? raw.updated : null;
      }
    }
  } catch {
    // missing or unreadable -> default
  }
  return {
    provider: active,
    source,
    updated,
    providers: providerList(),
  };
}

export async function writeProvider(name, home = defaultHome()) {
  const key = normalizeProvider(name);
  const cat = loadProviderCatalog();
  if (!key || !Object.prototype.hasOwnProperty.call(cat.providers, key)) {
    const supported = Object.keys(cat.providers).join(', ');
    const err = new Error(`unsupported provider (expected: ${supported})`);
    err.code = 'BAD_VALUE';
    throw err;
  }
  const updated = new Date().toISOString();
  await writeAtomic(providerFile(home), { provider: key, updated });
  return {
    provider: key,
    source: 'config',
    updated,
    providers: providerList(),
  };
}

function defaultExecFile(cmd, args, opts) {
  return new Promise((resolve, reject) => {
    execFile(cmd, args, opts, (err, stdout, stderr) => {
      if (err) {
        err.stdout = stdout;
        err.stderr = stderr;
        reject(err);
      } else {
        resolve({ stdout, stderr });
      }
    });
  });
}

export async function restartCoordinator({
  home = defaultHome(),
  workspace = path.join(os.homedir(), 'orca', 'pipeline-coordinator'),
  provider = '',
  force = false,
  run = defaultExecFile,
} = {}) {
  const args = ['-I', WATCHDOG_SCRIPT, 'restart', '--workspace', workspace, '--json'];
  if (provider) args.push('--provider', normalizeProvider(provider));
  if (force) args.push('--force');
  const env = { ...process.env, PIPELINE_HOME: home };
  try {
    const out = await run(process.env.PYTHON_BIN || 'python3', args, { env, timeout: 60_000 });
    const stdout = typeof out === 'string' ? out : String(out?.stdout || '');
    return JSON.parse(stdout);
  } catch (err) {
    const stdout = typeof err?.stdout === 'string' ? err.stdout.trim() : '';
    if (stdout) {
      try {
        return JSON.parse(stdout);
      } catch {
        // fall through
      }
    }
    return { ok: false, error: String(err?.stderr || err?.message || err) };
  }
}
