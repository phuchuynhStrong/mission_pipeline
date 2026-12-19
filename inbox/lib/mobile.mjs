// Hub-side mobile pairing, revocable per-device auth store & OTA APK release store. Node 24 built-ins only.
import fs from 'node:fs';
import fsp from 'node:fs/promises';
import path from 'node:path';
import crypto from 'node:crypto';

export const API_VERSION = 1;
export const DEVICES_FILE = 'devices.json';
export const RELEASES_DIR = 'releases';
export const RELEASE_META_FILE = 'latest.json';
export const RELEASE_APK_FILE = 'latest.apk';
export const MAX_APK_BYTES = 150 * 1024 * 1024; // 150 MB
export const DEFAULT_PAIR_TTL_MS = 60_000;
export const DEFAULT_LAST_SEEN_THROTTLE_MS = 60_000;

export const DEFAULT_DEVICE_PREFS = Object.freeze({
  escalations: true,
  notices: true,
  coordinator_chat: true,
  machine_offline: true,
  mission_failed: true,
  mission_done: false,
  watchdog_paused: true,
});

const PREF_KEYS = Object.keys(DEFAULT_DEVICE_PREFS);
// Unambiguous uppercase alphanumeric alphabet (no 0/O, 1/I) for manual entry & QR codes.
const CODE_ALPHABET = 'ABCDEFGHJKLMNPQRSTUVWXYZ23456789';
const CODE_LEN = 8;

// In-memory short-lived single-use pairing codes: code -> { code, hubUrl, createdAtMs, expiresAtMs }
const pairingCodes = new Map();
// Throttle last_seen disk writes per hubHome::deviceId
const lastSeenWriteAt = new Map();

function sha256Hex(value) {
  return crypto.createHash('sha256').update(String(value), 'utf8').digest('hex');
}

function timingSafeHexEqual(a, b) {
  if (typeof a !== 'string' || typeof b !== 'string') return false;
  const ba = Buffer.from(a, 'utf8');
  const bb = Buffer.from(b, 'utf8');
  return ba.length === bb.length && crypto.timingSafeEqual(ba, bb);
}

function generatePairingCode() {
  const bytes = crypto.randomBytes(CODE_LEN);
  let out = '';
  for (let i = 0; i < CODE_LEN; i++) {
    out += CODE_ALPHABET[bytes[i] % CODE_ALPHABET.length];
  }
  return out;
}

function pruneExpiredCodes(nowMs) {
  for (const [code, entry] of pairingCodes.entries()) {
    if (nowMs > entry.expiresAtMs) pairingCodes.delete(code);
  }
}

export function clearPairingCodes() {
  pairingCodes.clear();
  lastSeenWriteAt.clear();
}

export function sanitizeDevice(dev) {
  if (!dev || typeof dev !== 'object') return null;
  const { token_hash: _omitted, ...safe } = dev;
  return {
    ...safe,
    prefs: { ...DEFAULT_DEVICE_PREFS, ...(safe.prefs || {}) },
  };
}

function devicesPath(hubHome) {
  return path.join(hubHome, DEVICES_FILE);
}

async function readDevicesStore(hubHome) {
  try {
    const raw = JSON.parse(await fsp.readFile(devicesPath(hubHome), 'utf8'));
    if (raw && typeof raw === 'object' && Array.isArray(raw.devices)) {
      return raw.devices;
    }
    return [];
  } catch (err) {
    if (err?.code === 'ENOENT') return [];
    throw err;
  }
}

async function writeDevicesStore(hubHome, devices) {
  const file = devicesPath(hubHome);
  await fsp.mkdir(path.dirname(file), { recursive: true });
  const tmp = file + '.tmp-' + process.pid + '-' + crypto.randomBytes(4).toString('hex');
  const text = JSON.stringify({ devices }, null, 2) + '\n';
  try {
    await fsp.writeFile(tmp, text, { encoding: 'utf8', mode: 0o600, flag: 'wx' });
    await fsp.chmod(tmp, 0o600);
    await fsp.rename(tmp, file);
    await fsp.chmod(file, 0o600);
  } catch (err) {
    await fsp.rm(tmp, { force: true });
    throw err;
  }
}

function normalizeName(name, fallback = 'Mobile Device') {
  if (name === undefined || name === null) return fallback;
  if (typeof name !== 'string') {
    throw Object.assign(new Error('name must be a string'), { code: 'BAD_VALUE' });
  }
  const trimmed = name.trim();
  if (!trimmed) return fallback;
  if (trimmed.length > 120) {
    throw Object.assign(new Error('name too long (max 120 chars)'), { code: 'BAD_VALUE' });
  }
  return trimmed;
}

function normalizePlatform(platform) {
  if (platform === undefined || platform === null || platform === '') return 'unknown';
  if (typeof platform !== 'string') {
    throw Object.assign(new Error('platform must be a string'), { code: 'BAD_VALUE' });
  }
  const clean = platform.trim().toLowerCase();
  if (!/^[a-z0-9_-]{1,32}$/.test(clean)) {
    throw Object.assign(new Error('invalid platform'), { code: 'BAD_VALUE' });
  }
  return clean;
}

function normalizePushToken(pushToken) {
  if (pushToken === undefined) return undefined;
  if (pushToken === null || pushToken === '') return null;
  if (typeof pushToken !== 'string') {
    throw Object.assign(new Error('push_token must be a string or null'), { code: 'BAD_VALUE' });
  }
  const trimmed = pushToken.trim();
  if (trimmed.length > 4096) {
    throw Object.assign(new Error('push_token too long'), { code: 'BAD_VALUE' });
  }
  return trimmed || null;
}

function mergePrefs(existing, patch) {
  const next = { ...DEFAULT_DEVICE_PREFS, ...(existing || {}) };
  if (patch === undefined) return next;
  if (!patch || typeof patch !== 'object' || Array.isArray(patch)) {
    throw Object.assign(new Error('prefs must be an object'), { code: 'BAD_VALUE' });
  }
  for (const key of PREF_KEYS) {
    if (key in patch) {
      if (typeof patch[key] !== 'boolean') {
        throw Object.assign(new Error(`prefs.${key} must be a boolean`), { code: 'BAD_VALUE' });
      }
      next[key] = patch[key];
    }
  }
  return next;
}

/**
 * Start a short-lived, single-use pairing session (60s TTL by default).
 * Returns `{ code, expires_at, qr_payload: { hub_url, code } }`.
 */
export function startPairing({ hubUrl = '', ttlMs = DEFAULT_PAIR_TTL_MS, now = Date.now } = {}) {
  const nowMs = now();
  pruneExpiredCodes(nowMs);
  let code = generatePairingCode();
  while (pairingCodes.has(code)) {
    code = generatePairingCode();
  }
  const effectiveTtl = Number.isFinite(ttlMs) && ttlMs > 0 ? ttlMs : DEFAULT_PAIR_TTL_MS;
  const expiresAtMs = nowMs + effectiveTtl;
  const cleanUrl = typeof hubUrl === 'string' ? hubUrl.trim().replace(/\/+$/, '') : '';
  pairingCodes.set(code, { code, hubUrl: cleanUrl, createdAtMs: nowMs, expiresAtMs });
  return {
    code,
    expires_at: new Date(expiresAtMs).toISOString(),
    qr_payload: {
      hub_url: cleanUrl,
      code,
    },
  };
}

/**
 * Verify & consume a pairing code, mint a 32-byte per-device token, persist its SHA-256 hash
 * in `<hubHome>/devices.json` (0600, atomic), and return `{ device_id, device_token, device, api_version }`.
 */
export async function exchangePairing(hubHome, { code, name, platform, push_token } = {}, { now = Date.now } = {}) {
  const nowMs = now();
  pruneExpiredCodes(nowMs);
  const normCode = typeof code === 'string' ? code.trim().toUpperCase() : '';
  if (!normCode) {
    throw Object.assign(new Error('pairing code is required'), { code: 'INVALID_CODE' });
  }
  const entry = pairingCodes.get(normCode);
  if (!entry) {
    throw Object.assign(new Error('invalid or expired pairing code'), { code: 'INVALID_CODE' });
  }
  // Consume immediately so a code can never be used twice.
  pairingCodes.delete(normCode);
  if (nowMs > entry.expiresAtMs) {
    throw Object.assign(new Error('pairing code expired'), { code: 'EXPIRED_CODE' });
  }

  const deviceName = normalizeName(name, 'Mobile Device');
  const devicePlatform = normalizePlatform(platform);
  const pushToken = normalizePushToken(push_token) ?? null;

  const deviceId = 'dev_' + crypto.randomBytes(8).toString('hex');
  const deviceToken = crypto.randomBytes(32).toString('hex');
  const tokenHash = sha256Hex(deviceToken);
  const iso = new Date(nowMs).toISOString();

  const record = {
    id: deviceId,
    name: deviceName,
    platform: devicePlatform,
    token_hash: tokenHash,
    push_token: pushToken,
    prefs: { ...DEFAULT_DEVICE_PREFS },
    created_at: iso,
    last_seen: iso,
    revoked: false,
  };

  const devices = await readDevicesStore(hubHome);
  devices.push(record);
  await writeDevicesStore(hubHome, devices);

  return {
    device_id: deviceId,
    device_token: deviceToken,
    device: sanitizeDevice(record),
    api_version: API_VERSION,
  };
}

/**
 * Verify a Bearer device token against non-revoked device hashes in `<hubHome>/devices.json`.
 * Updates `last_seen` throttled to once per `throttleMs` (default 60s).
 * Returns the sanitized device record or null.
 */
export async function verifyDeviceToken(hubHome, token, { now = Date.now, throttleMs = DEFAULT_LAST_SEEN_THROTTLE_MS } = {}) {
  if (typeof token !== 'string' || token.trim().length < 16) return null;
  const candidateHash = sha256Hex(token.trim());
  const devices = await readDevicesStore(hubHome);

  let matchedIdx = -1;
  for (let i = 0; i < devices.length; i++) {
    const d = devices[i];
    if (!d || typeof d.token_hash !== 'string') continue;
    if (timingSafeHexEqual(candidateHash, d.token_hash)) {
      matchedIdx = i;
      // Do not break early to keep timing uniform across device entries.
    }
  }
  if (matchedIdx < 0) return null;
  const device = devices[matchedIdx];
  if (device.revoked) return null;

  const nowMs = now();
  const key = hubHome + '::' + device.id;
  const prevWrite = lastSeenWriteAt.get(key) || 0;
  const lastSeenMs = typeof device.last_seen === 'string' ? Date.parse(device.last_seen) : NaN;
  const staleOnDisk = !Number.isFinite(lastSeenMs) || (nowMs - lastSeenMs) >= throttleMs;
  if (staleOnDisk && (nowMs - prevWrite) >= throttleMs) {
    lastSeenWriteAt.set(key, nowMs);
    device.last_seen = new Date(nowMs).toISOString();
    try {
      await writeDevicesStore(hubHome, devices);
    } catch {
      // Non-fatal: auth still succeeds if last_seen touch fails.
    }
  }

  return sanitizeDevice(device);
}

/**
 * List all paired devices (tokens and token_hashes are never returned).
 */
export async function listDevices(hubHome, { includeRevoked = true } = {}) {
  const devices = await readDevicesStore(hubHome);
  return devices
    .filter((d) => includeRevoked || !d.revoked)
    .map(sanitizeDevice);
}

/**
 * Immediately revoke a paired device by ID.
 */
export async function revokeDevice(hubHome, deviceId, { now = Date.now } = {}) {
  if (typeof deviceId !== 'string' || !deviceId.trim()) {
    throw Object.assign(new Error('invalid device id'), { code: 'BAD_VALUE' });
  }
  const devices = await readDevicesStore(hubHome);
  const dev = devices.find((d) => d && d.id === deviceId.trim());
  if (!dev) {
    throw Object.assign(new Error('device not found'), { code: 'NOT_FOUND' });
  }
  dev.revoked = true;
  dev.revoked_at = new Date(now()).toISOString();
  await writeDevicesStore(hubHome, devices);
  return sanitizeDevice(dev);
}

/**
 * Update a device's mutable fields (`name`, `push_token`, `prefs`).
 */
export async function updateDevice(hubHome, deviceId, patch = {}, { now = Date.now } = {}) {
  if (typeof deviceId !== 'string' || !deviceId.trim()) {
    throw Object.assign(new Error('invalid device id'), { code: 'BAD_VALUE' });
  }
  if (!patch || typeof patch !== 'object' || Array.isArray(patch)) {
    throw Object.assign(new Error('patch must be an object'), { code: 'BAD_VALUE' });
  }
  const devices = await readDevicesStore(hubHome);
  const dev = devices.find((d) => d && d.id === deviceId.trim());
  if (!dev) {
    throw Object.assign(new Error('device not found'), { code: 'NOT_FOUND' });
  }
  if (dev.revoked) {
    throw Object.assign(new Error('device is revoked'), { code: 'REVOKED' });
  }

  if ('name' in patch) {
    if (typeof patch.name !== 'string' || !patch.name.trim()) {
      throw Object.assign(new Error('name must be a non-empty string'), { code: 'BAD_VALUE' });
    }
    dev.name = normalizeName(patch.name, dev.name);
  }
  if ('push_token' in patch) {
    dev.push_token = normalizePushToken(patch.push_token);
  }
  if ('prefs' in patch) {
    dev.prefs = mergePrefs(dev.prefs, patch.prefs);
  }
  dev.last_seen = new Date(now()).toISOString();
  await writeDevicesStore(hubHome, devices);
  return sanitizeDevice(dev);
}

// ---------------------------------------------------------------------------
// Self-hosted Android OTA APK releases
// ---------------------------------------------------------------------------

function releasesDir(hubHome) {
  return path.join(hubHome, RELEASES_DIR);
}

export function getReleaseApkPath(hubHome) {
  return path.join(releasesDir(hubHome), RELEASE_APK_FILE);
}

function releaseMetaPath(hubHome) {
  return path.join(releasesDir(hubHome), RELEASE_META_FILE);
}

/**
 * Read the latest published Android APK release metadata, or null if none.
 */
export async function getLatestRelease(hubHome) {
  try {
    const raw = JSON.parse(await fsp.readFile(releaseMetaPath(hubHome), 'utf8'));
    if (!raw || typeof raw !== 'object') return null;
    await fsp.access(getReleaseApkPath(hubHome), fs.constants.R_OK);
    return {
      ...raw,
      download_path: '/api/mobile/release/download',
    };
  } catch (err) {
    if (err?.code === 'ENOENT') return null;
    throw err;
  }
}

/**
 * Stream an incoming APK upload atomically into `<hubHome>/releases/latest.apk`,
 * computing SHA-256 and byte length on the fly, then atomically write `latest.json`.
 */
export async function saveReleaseStream(
  hubHome,
  readable,
  { version, buildNumber, notes = '', maxBytes = MAX_APK_BYTES, now = Date.now } = {},
) {
  const cleanVersion = typeof version === 'string' ? version.trim() : '';
  if (!cleanVersion || !/^[0-9]+\.[0-9]+\.[0-9]+([a-zA-Z0-9.-]*)?$/.test(cleanVersion)) {
    throw Object.assign(new Error('valid X-App-Version (e.g. 1.2.0) is required'), { code: 'BAD_VALUE' });
  }
  const parsedBuild = Number.parseInt(String(buildNumber ?? ''), 10);
  if (!Number.isFinite(parsedBuild) || parsedBuild <= 0) {
    throw Object.assign(new Error('positive integer X-App-Build is required'), { code: 'BAD_VALUE' });
  }
  const cleanNotes = typeof notes === 'string' ? notes.trim().slice(0, 500) : '';

  const dir = releasesDir(hubHome);
  await fsp.mkdir(dir, { recursive: true });
  const apkFile = getReleaseApkPath(hubHome);
  const tmpApk = apkFile + '.tmp-' + process.pid + '-' + crypto.randomBytes(4).toString('hex');

  const hash = crypto.createHash('sha256');
  let totalBytes = 0;

  try {
    const ws = fs.createWriteStream(tmpApk, { flags: 'wx', mode: 0o600 });
    await new Promise((resolve, reject) => {
      let settled = false;
      const fail = (err) => {
        if (settled) return;
        settled = true;
        ws.destroy();
        reject(err);
      };
      ws.on('error', fail);
      readable.on('error', fail);
      readable.on('data', (chunk) => {
        totalBytes += chunk.length;
        if (totalBytes > maxBytes) {
          readable.pause();
          fail(Object.assign(new Error('APK exceeds max allowed size'), { code: 'TOO_LARGE' }));
          return;
        }
        hash.update(chunk);
        if (!ws.write(chunk)) {
          readable.pause();
          ws.once('drain', () => readable.resume());
        }
      });
      readable.on('end', () => {
        if (settled) return;
        ws.end(() => {
          if (!settled) {
            settled = true;
            resolve();
          }
        });
      });
    });

    if (totalBytes === 0) {
      throw Object.assign(new Error('empty APK upload'), { code: 'BAD_VALUE' });
    }

    await fsp.rename(tmpApk, apkFile);
  } catch (err) {
    await fsp.rm(tmpApk, { force: true });
    throw err;
  }

  const meta = {
    version: cleanVersion,
    build_number: parsedBuild,
    filename: `pactory-${cleanVersion}+${parsedBuild}.apk`,
    size_bytes: totalBytes,
    sha256: hash.digest('hex'),
    notes: cleanNotes,
    uploaded_at: new Date(now()).toISOString(),
  };

  const metaFile = releaseMetaPath(hubHome);
  const tmpMeta = metaFile + '.tmp-' + process.pid + '-' + crypto.randomBytes(4).toString('hex');
  try {
    await fsp.writeFile(tmpMeta, JSON.stringify(meta, null, 2) + '\n', { encoding: 'utf8', mode: 0o600, flag: 'wx' });
    await fsp.rename(tmpMeta, metaFile);
  } catch (err) {
    await fsp.rm(tmpMeta, { force: true });
    throw err;
  }

  return {
    ...meta,
    download_path: '/api/mobile/release/download',
  };
}
