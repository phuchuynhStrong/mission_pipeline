// Pure-Node 24 FCM HTTP v1 push notification dispatcher + durable deduplication.
// Zero external npm dependencies.
import fs from 'node:fs';
import fsp from 'node:fs/promises';
import path from 'node:path';
import crypto from 'node:crypto';

import { listDevices } from './mobile.mjs';

export const PUSH_STATE_FILE = 'push-state.json';
export const MAX_NOTIFIED_IDS = 500;
const OAUTH_TOKEN_URL = 'https://oauth2.googleapis.com/token';
const FCM_SCOPE = 'https://www.googleapis.com/auth/firebase.messaging';

// Cached OAuth2 access token keyed by client_email + project_id
const tokenCache = new Map();

function base64Url(input) {
  const buf = Buffer.isBuffer(input) ? input : Buffer.from(String(input), 'utf8');
  return buf.toString('base64').replace(/=/g, '').replace(/\+/g, '-').replace(/\//g, '_');
}

/**
 * Load FCM service account config from env vars:
 *   FCM_PROJECT_ID, FCM_CLIENT_EMAIL, FCM_PRIVATE_KEY
 *   or FCM_SERVICE_ACCOUNT_JSON (file path).
 * Returns null when unconfigured.
 */
export function loadFcmConfig(env = process.env) {
  let projectId = typeof env.FCM_PROJECT_ID === 'string' ? env.FCM_PROJECT_ID.trim() : '';
  let clientEmail = typeof env.FCM_CLIENT_EMAIL === 'string' ? env.FCM_CLIENT_EMAIL.trim() : '';
  let privateKey = typeof env.FCM_PRIVATE_KEY === 'string' ? env.FCM_PRIVATE_KEY.trim() : '';

  if ((!projectId || !clientEmail || !privateKey) && typeof env.FCM_SERVICE_ACCOUNT_JSON === 'string' && env.FCM_SERVICE_ACCOUNT_JSON.trim()) {
    try {
      const raw = JSON.parse(fs.readFileSync(env.FCM_SERVICE_ACCOUNT_JSON.trim(), 'utf8'));
      projectId = projectId || String(raw.project_id || '').trim();
      clientEmail = clientEmail || String(raw.client_email || '').trim();
      privateKey = privateKey || String(raw.private_key || '').trim();
    } catch {
      // Invalid or unreadable service account file: treat as unconfigured
    }
  }

  if (!projectId || !clientEmail || !privateKey) return null;
  // Env vars commonly escape newlines as literal \n
  privateKey = privateKey.replace(/\\n/g, '\n');
  return { projectId, clientEmail, privateKey };
}

export function isPushConfigured(env = process.env) {
  return loadFcmConfig(env) !== null;
}

export function clearTokenCache() {
  tokenCache.clear();
}

/**
 * Sign a Google OAuth2 RS256 JWT assertion using node:crypto.
 */
export function signServiceAccountJwt(config, { now = Date.now } = {}) {
  const iat = Math.floor(now() / 1000);
  const exp = iat + 3600;
  const header = base64Url(JSON.stringify({ alg: 'RS256', typ: 'JWT' }));
  const claim = base64Url(JSON.stringify({
    iss: config.clientEmail,
    scope: FCM_SCOPE,
    aud: OAUTH_TOKEN_URL,
    iat,
    exp,
  }));
  const signingInput = `${header}.${claim}`;
  const signer = crypto.createSign('RSA-SHA256');
  signer.update(signingInput);
  signer.end();
  const sig = base64Url(signer.sign(config.privateKey));
  return `${signingInput}.${sig}`;
}

async function getAccessToken(config, { fetchFn = fetch, now = Date.now } = {}) {
  const cacheKey = `${config.projectId}::${config.clientEmail}`;
  const cached = tokenCache.get(cacheKey);
  const nowMs = now();
  if (cached && nowMs < cached.expiresAtMs) {
    return cached.accessToken;
  }

  const assertion = signServiceAccountJwt(config, { now });
  const body = new URLSearchParams({
    grant_type: 'urn:ietf:params:oauth:grant-type:jwt-bearer',
    assertion,
  });
  const res = await fetchFn(OAUTH_TOKEN_URL, {
    method: 'POST',
    headers: { 'content-type': 'application/x-www-form-urlencoded' },
    body: body.toString(),
  });
  if (!res.ok) {
    const text = await res.text().catch(() => '');
    throw new Error(`FCM OAuth token exchange failed (${res.status}): ${text.slice(0, 200)}`);
  }
  const data = await res.json();
  if (!data?.access_token) {
    throw new Error('FCM OAuth response missing access_token');
  }
  const ttlSec = typeof data.expires_in === 'number' && data.expires_in > 300 ? data.expires_in - 300 : 3000;
  tokenCache.set(cacheKey, {
    accessToken: data.access_token,
    expiresAtMs: nowMs + ttlSec * 1000,
  });
  return data.access_token;
}

function stringifyData(data) {
  const out = {};
  if (!data || typeof data !== 'object') return out;
  for (const [k, v] of Object.entries(data)) {
    if (v === undefined || v === null) continue;
    out[String(k)] = typeof v === 'string' ? v : String(v);
  }
  return out;
}

/**
 * Send one push notification to a paired device via FCM HTTP v1 (or injectable sendFn).
 */
export async function sendPush(device, notification, { config = null, env = process.env, fetchFn = fetch, sendFn = null, now = Date.now } = {}) {
  if (!device || !device.push_token) {
    return { ok: false, skipped: true, reason: 'no_push_token' };
  }
  const payload = {
    title: String(notification?.title || 'Fleet Hub'),
    body: String(notification?.body || ''),
    data: stringifyData(notification?.data),
  };

  if (typeof sendFn === 'function') {
    const result = await sendFn(device, payload);
    return result && typeof result === 'object' ? result : { ok: true };
  }

  const fcm = config || loadFcmConfig(env);
  if (!fcm) {
    return { ok: false, skipped: true, reason: 'push_unconfigured' };
  }

  const accessToken = await getAccessToken(fcm, { fetchFn, now });
  const endpoint = `https://fcm.googleapis.com/v1/projects/${encodeURIComponent(fcm.projectId)}/messages:send`;
  const fcmBody = {
    message: {
      token: device.push_token,
      notification: {
        title: payload.title,
        body: payload.body,
      },
      data: payload.data,
    },
  };
  const res = await fetchFn(endpoint, {
    method: 'POST',
    headers: {
      authorization: `Bearer ${accessToken}`,
      'content-type': 'application/json; charset=utf-8',
    },
    body: JSON.stringify(fcmBody),
  });
  if (!res.ok) {
    const text = await res.text().catch(() => '');
    throw new Error(`FCM send failed (${res.status}): ${text.slice(0, 200)}`);
  }
  const json = await res.json().catch(() => ({}));
  return { ok: true, name: json.name || null };
}

export function buildEscalationNotification(item) {
  const hasMission = Boolean(item?.mission?.id);
  const machine = item?.machine_name || item?.machine_id || '';
  let title;
  if (hasMission) {
    const station = item?.station ? `${item.station} stop` : 'Escalation';
    const ticket = item?.mission?.ticket || item?.mission?.id || item?.id || '';
    const titleParts = [station];
    if (ticket) titleParts.push(ticket);
    title = titleParts.join(' · ') + (machine ? ` (${machine})` : '');
  } else {
    const label = item?.title || item?.station || 'Message';
    title = `Coordinator · ${label}` + (machine ? ` (${machine})` : '');
  }
  const body = String(item?.question || item?.summary || item?.subject || 'Action needed in Fleet Hub').trim();
  return {
    title,
    body,
    data: {
      kind: 'escalation',
      item_id: item?.id || '',
      machine_id: item?.machine_id || '',
      slug: item?.mission?.repo_slug || '',
      mission_id: item?.mission?.id || '',
    },
  };
}

export function buildNoticeNotification(notice) {
  const kind = notice?.kind ? String(notice.kind).trim() : '';
  const mission = notice?.mission ? String(notice.mission).trim() : '';
  const machine = notice?.machine_name || notice?.machine_id || '';
  const parts = ['Notice'];
  if (kind) parts.push(kind);
  if (mission) parts.push(mission);
  const title = parts.join(' · ') + (machine ? ` (${machine})` : '');
  const body = String(notice?.line || 'Coordinator notice').trim();
  return {
    title,
    body,
    data: {
      kind: 'notice',
      notice_id: notice?.id || '',
      notice_kind: kind,
      mission,
      machine_id: notice?.machine_id || '',
    },
  };
}

export function buildCoordinatorChatNotification(msg) {
  const machine = msg?.machine_name || msg?.machine_id || '';
  const title = 'Coordinator' + (machine ? ` (${machine})` : '');
  const body = String(msg?.text || 'New message from coordinator').trim().slice(0, 240);
  return {
    title,
    body,
    data: {
      kind: 'coordinator_chat',
      message_id: msg?.id || '',
      machine_id: msg?.machine_id || '',
    },
  };
}

export function buildMachineOfflineNotification(machine) {
  const name = machine?.name || machine?.id || 'Machine';
  const active = Number(machine?.active_missions || 0);
  return {
    title: `Machine offline · ${name}`,
    body: active > 0
      ? `${active} active ${active === 1 ? 'mission' : 'missions'} affected`
      : 'Machine heartbeat timed out',
    data: {
      kind: 'machine_offline',
      machine_id: machine?.id || '',
    },
  };
}

export function buildMissionStatusNotification(mission, kind) {
  const ticket = mission?.ticket || mission?.id || 'Mission';
  const machine = mission?.machine_name || mission?.machine_id || '';
  const label = kind === 'mission_failed' ? 'Mission failed' : 'Mission done';
  const title = `${label} · ${ticket}` + (machine ? ` (${machine})` : '');
  const body = String(mission?.title || mission?.stage || mission?.status || label);
  return {
    title,
    body,
    data: {
      kind,
      machine_id: mission?.machine_id || '',
      slug: mission?.repo_slug || '',
      mission_id: mission?.id || '',
    },
  };
}

export function buildWatchdogPausedNotification(machine) {
  const name = machine?.name || machine?.id || 'Machine';
  const failures = Number(machine?.coordinator?.watchdog_failures || 0);
  return {
    title: `Watchdog paused · ${name}`,
    body: failures > 0 ? `Paused after ${failures} coordinator failure(s)` : 'Coordinator watchdog is paused',
    data: {
      kind: 'watchdog_paused',
      machine_id: machine?.id || '',
    },
  };
}

export async function notifyEscalation(device, item, opts = {}) {
  return sendPush(device, buildEscalationNotification(item), opts);
}

export async function notifyMachineOffline(device, machine, opts = {}) {
  return sendPush(device, buildMachineOfflineNotification(machine), opts);
}

// --- Durable push-state.json deduplication ---

function pushStatePath(hubHome) {
  return path.join(hubHome, PUSH_STATE_FILE);
}

export async function readPushState(hubHome) {
  try {
    const raw = JSON.parse(await fsp.readFile(pushStatePath(hubHome), 'utf8'));
    if (raw && typeof raw === 'object' && Array.isArray(raw.notified_ids)) {
      return { notified_ids: raw.notified_ids.filter((x) => typeof x === 'string') };
    }
    return { notified_ids: [] };
  } catch (err) {
    if (err?.code === 'ENOENT') return { notified_ids: [] };
    throw err;
  }
}

async function writePushState(hubHome, notifiedIds) {
  const file = pushStatePath(hubHome);
  await fsp.mkdir(path.dirname(file), { recursive: true });
  const capped = notifiedIds.slice(-MAX_NOTIFIED_IDS);
  const tmp = file + '.tmp-' + process.pid + '-' + crypto.randomBytes(4).toString('hex');
  const text = JSON.stringify({ notified_ids: capped }, null, 2) + '\n';
  try {
    await fsp.writeFile(tmp, text, { encoding: 'utf8', mode: 0o600, flag: 'wx' });
    await fsp.rename(tmp, file);
  } catch (err) {
    await fsp.rm(tmp, { force: true });
    throw err;
  }
  return capped;
}

/**
 * Inspect previous vs next fleet overview snapshots, deduplicate against `<hubHome>/push-state.json`,
 * respect each device's `prefs`, and dispatch push notifications.
 */
export async function dispatchFleetNotifications(
  hubHome,
  { prevOverview = null, nextOverview = null, sendFn = null, config = null, env = process.env, fetchFn = fetch, now = Date.now } = {},
) {
  if (!nextOverview || typeof nextOverview !== 'object') {
    return { sent: 0, skipped: 0, errors: [] };
  }
  if (!sendFn && !config && !isPushConfigured(env)) {
    return { sent: 0, skipped: 0, errors: [], disabled: true };
  }

  const devices = (await listDevices(hubHome, { includeRevoked: false })).filter((d) => Boolean(d.push_token));
  if (devices.length === 0) {
    return { sent: 0, skipped: 0, errors: [] };
  }

  const state = await readPushState(hubHome);
  const seen = new Set(state.notified_ids);
  const events = [];

  // 1. Open escalations (deduped by item.id so reconnects/restarts never re-fire)
  const nextItems = Array.isArray(nextOverview.items) ? nextOverview.items : [];
  for (const item of nextItems) {
    if (!item || item.status !== 'open' || typeof item.id !== 'string' || !item.id) continue;
    if (seen.has(item.id)) continue;
    events.push({
      dedupId: item.id,
      prefKey: 'escalations',
      notification: buildEscalationNotification(item),
    });
  }

  // 2. Machine online -> offline with active missions (edge-triggered)
  const prevMachines = new Map(
    (Array.isArray(prevOverview?.machines) ? prevOverview.machines : []).map((m) => [m.id, m]),
  );
  const nextMachines = Array.isArray(nextOverview.machines) ? nextOverview.machines : [];
  for (const m of nextMachines) {
    if (!m || !m.id) continue;
    const prev = prevMachines.get(m.id);
    if (prev && prev.status !== 'offline' && m.status === 'offline' && Number(m.active_missions || 0) > 0) {
      const dedupId = `machine_offline:${m.id}:${m.last_seen || 'none'}`;
      if (!seen.has(dedupId)) {
        events.push({
          dedupId,
          prefKey: 'machine_offline',
          notification: buildMachineOfflineNotification(m),
        });
      }
    }
    // 3. Watchdog paused (edge-triggered)
    const wasPaused = Boolean(prev?.coordinator?.watchdog_paused);
    const isPaused = Boolean(m.coordinator?.watchdog_paused);
    if (isPaused && !wasPaused) {
      const dedupId = `watchdog_paused:${m.id}:${m.coordinator?.watchdog_failures || 0}`;
      if (!seen.has(dedupId)) {
        events.push({
          dedupId,
          prefKey: 'watchdog_paused',
          notification: buildWatchdogPausedNotification(m),
        });
      }
    }
  }

  // 4. Mission failed / mission done (edge-triggered against prevOverview)
  const prevMissions = new Map(
    (Array.isArray(prevOverview?.missions) ? prevOverview.missions : []).map((m) => [`${m.repo_slug || ''}/${m.id}`, m]),
  );
  const nextMissions = Array.isArray(nextOverview.missions) ? nextOverview.missions : [];
  for (const m of nextMissions) {
    if (!m || !m.id) continue;
    const key = `${m.repo_slug || ''}/${m.id}`;
    const prev = prevMissions.get(key);
    const prevStatus = prev?.status || null;
    if (m.status === 'failed' && prevStatus !== 'failed') {
      const dedupId = `mission_failed:${key}`;
      if (!seen.has(dedupId)) {
        events.push({
          dedupId,
          prefKey: 'mission_failed',
          notification: buildMissionStatusNotification(m, 'mission_failed'),
        });
      }
    } else if ((m.status === 'done' || m.status === 'merged') && prev && !prev.terminal) {
      const dedupId = `mission_done:${key}:${m.status}`;
      if (!seen.has(dedupId)) {
        events.push({
          dedupId,
          prefKey: 'mission_done',
          notification: buildMissionStatusNotification(m, 'mission_done'),
        });
      }
    }
  }

  // 5. Open notices (deduped by machine_id + notice.id)
  const nextNotices = Array.isArray(nextOverview.notices) ? nextOverview.notices : [];
  for (const n of nextNotices) {
    if (!n || typeof n.id !== 'string' || !n.id) continue;
    const dedupId = `notice:${n.machine_id || 'local'}:${n.id}`;
    if (seen.has(dedupId)) continue;
    events.push({
      dedupId,
      prefKey: 'notices',
      notification: buildNoticeNotification(n),
    });
  }

  // 6. Coordinator chat agent messages (new vs prevOverview, or within last 10 min on initial boot)
  const prevChatIds = new Set(
    (Array.isArray(prevOverview?.coordinator_chat?.thread) ? prevOverview.coordinator_chat.thread : [])
      .map((m) => m?.id)
      .filter((id) => typeof id === 'string' && id),
  );
  const nextChatThread = Array.isArray(nextOverview.coordinator_chat?.thread)
    ? nextOverview.coordinator_chat.thread
    : [];
  const nowMs = now();
  const INITIAL_CHAT_WINDOW_MS = 10 * 60_000;
  for (const m of nextChatThread) {
    if (!m || m.role !== 'agent' || typeof m.id !== 'string' || !m.id) continue;
    const isNew = prevOverview !== null
      ? !prevChatIds.has(m.id)
      : (() => {
          const ts = Date.parse(m.at || '');
          return Number.isFinite(ts) && nowMs - ts <= INITIAL_CHAT_WINDOW_MS;
        })();
    if (!isNew) continue;
    const dedupId = `coord_chat:${m.machine_id || 'local'}:${m.id}`;
    if (seen.has(dedupId)) continue;
    events.push({
      dedupId,
      prefKey: 'coordinator_chat',
      notification: buildCoordinatorChatNotification(m),
    });
  }

  if (events.length === 0) {
    return { sent: 0, skipped: 0, errors: [] };
  }

  let sent = 0;
  let skipped = 0;
  const errors = [];
  const nextIds = [...state.notified_ids];
  let stateDirty = false;

  for (const ev of events) {
    const targets = devices.filter((d) => d.prefs?.[ev.prefKey] === true);
    if (targets.length === 0) {
      skipped++;
      continue;
    }
    let deliveredAny = false;
    for (const dev of targets) {
      try {
        const res = await sendPush(dev, ev.notification, { config, env, fetchFn, sendFn, now });
        if (res?.ok) {
          sent++;
          deliveredAny = true;
        } else {
          skipped++;
        }
      } catch (err) {
        errors.push({ device_id: dev.id, dedup_id: ev.dedupId, error: String(err?.message || err) });
      }
    }
    if (deliveredAny && !seen.has(ev.dedupId)) {
      seen.add(ev.dedupId);
      nextIds.push(ev.dedupId);
      stateDirty = true;
    }
  }

  if (stateDirty) {
    await writePushState(hubHome, nextIds);
  }

  return { sent, skipped, errors };
}
