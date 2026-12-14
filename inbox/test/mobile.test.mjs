import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs/promises';
import os from 'node:os';
import path from 'node:path';
import crypto from 'node:crypto';

import {
  startPairing, exchangePairing, verifyDeviceToken, listDevices,
  revokeDevice, updateDevice, clearPairingCodes,
} from '../lib/mobile.mjs';
import {
  isPushConfigured, signServiceAccountJwt, notifyEscalation,
  notifyMachineOffline, dispatchFleetNotifications, readPushState,
} from '../lib/push.mjs';
import { createRateLimiter, getClientIp } from '../lib/ratelimit.mjs';
import { createServer } from '../server.mjs';

async function mkTmp() {
  return fs.mkdtemp(path.join(os.tmpdir(), 'pipeline-mobile-test-'));
}

async function listen(server) {
  await new Promise((resolve) => server.listen(0, '127.0.0.1', resolve));
  return 'http://127.0.0.1:' + server.address().port;
}

test('mobile pairing: start, exchange, 0600 storage, single-use, expiry, verify, update, revoke', async () => {
  clearPairingCodes();
  const home = await mkTmp();
  try {
    let clock = 1_700_000_000_000;
    const now = () => clock;

    const started = startPairing({ hubUrl: 'https://hub.example.com/', now });
    assert.match(started.code, /^[A-Z0-9]{8}$/);
    assert.equal(started.qr_payload.hub_url, 'https://hub.example.com');
    assert.equal(started.qr_payload.code, started.code);

    const paired = await exchangePairing(home, {
      code: started.code.toLowerCase(),
      name: "Phuc's iPhone",
      platform: 'iOS',
      push_token: 'fcm-token-abc',
    }, { now });

    assert.match(paired.device_id, /^dev_[0-9a-f]{16}$/);
    assert.equal(paired.device_token.length, 64);
    assert.equal(paired.device.name, "Phuc's iPhone");
    assert.equal(paired.device.platform, 'ios');
    assert.equal(paired.device.push_token, 'fcm-token-abc');
    assert.equal(paired.device.revoked, false);
    assert.equal('token_hash' in paired.device, false);

    // Check devices.json permissions & hashed-only storage
    const devFile = path.join(home, 'devices.json');
    const st = await fs.stat(devFile);
    assert.equal(st.mode & 0o777, 0o600);
    const raw = await fs.readFile(devFile, 'utf8');
    assert.equal(raw.includes(paired.device_token), false);

    // Single-use: reusing the same code fails
    await assert.rejects(
      () => exchangePairing(home, { code: started.code, name: 'Clone' }, { now }),
      (err) => err.code === 'INVALID_CODE',
    );

    // Expiry: code older than TTL fails
    const expStarted = startPairing({ hubUrl: 'https://hub.example.com', ttlMs: 10_000, now });
    clock += 10_001;
    await assert.rejects(
      () => exchangePairing(home, { code: expStarted.code, name: 'Late' }, { now }),
      (err) => err.code === 'INVALID_CODE' || err.code === 'EXPIRED_CODE',
    );

    // Verify valid token + throttled last_seen update
    const v1 = await verifyDeviceToken(home, paired.device_token, { now });
    assert.equal(v1.id, paired.device_id);
    const initialLastSeen = v1.last_seen;

    clock += 30_000; // within 60s throttle
    const v2 = await verifyDeviceToken(home, paired.device_token, { now });
    assert.equal(v2.last_seen, initialLastSeen);

    clock += 40_000; // past 60s throttle
    const v3 = await verifyDeviceToken(home, paired.device_token, { now });
    assert.notEqual(v3.last_seen, initialLastSeen);

    // Bad token returns null
    assert.equal(await verifyDeviceToken(home, '0'.repeat(64), { now }), null);

    // Update device
    const updated = await updateDevice(home, paired.device_id, {
      name: 'Work iPhone',
      push_token: 'fcm-token-xyz',
      prefs: { mission_done: true, escalations: false },
    }, { now });
    assert.equal(updated.name, 'Work iPhone');
    assert.equal(updated.push_token, 'fcm-token-xyz');
    assert.equal(updated.prefs.mission_done, true);
    assert.equal(updated.prefs.escalations, false);
    assert.equal(updated.prefs.machine_offline, true);

    // List devices omits token_hash
    const listed = await listDevices(home);
    assert.equal(listed.length, 1);
    assert.equal('token_hash' in listed[0], false);

    // Revoke device immediately rejects token
    const revoked = await revokeDevice(home, paired.device_id, { now });
    assert.equal(revoked.revoked, true);
    assert.equal(await verifyDeviceToken(home, paired.device_token, { now }), null);
  } finally {
    await fs.rm(home, { recursive: true, force: true });
  }
});

test('ratelimit: sliding window and TRUST_PROXY X-Forwarded-For handling', () => {
  let clock = 1_700_000_000_000;
  const rl = createRateLimiter({ windowMs: 60_000, maxAttempts: 3, now: () => clock, trustProxy: false });

  const req = {
    headers: { 'x-forwarded-for': '203.0.113.5, 10.0.0.1' },
    socket: { remoteAddress: '127.0.0.1' },
  };
  assert.equal(getClientIp(req, { trustProxy: false }), '127.0.0.1');
  assert.equal(getClientIp(req, { trustProxy: true }), '203.0.113.5');

  assert.equal(rl.consume('1.2.3.4').allowed, true);
  assert.equal(rl.consume('1.2.3.4').allowed, true);
  assert.equal(rl.consume('1.2.3.4').allowed, true);
  const blocked = rl.consume('1.2.3.4');
  assert.equal(blocked.allowed, false);
  assert.equal(blocked.limited, true);
  assert.ok(blocked.retryAfterSec >= 1);

  clock += 61_000;
  assert.equal(rl.consume('1.2.3.4').allowed, true);
});

test('push: RS256 JWT signing, notification builders, prefs filtering, and durable deduplication', async () => {
  clearPairingCodes();
  assert.equal(isPushConfigured({}), false);

  // Generate ephemeral RSA keypair to verify RS256 JWT signing
  const { privateKey, publicKey } = crypto.generateKeyPairSync('rsa', {
    modulusLength: 2048,
    publicKeyEncoding: { type: 'spki', format: 'pem' },
    privateKeyEncoding: { type: 'pkcs8', format: 'pem' },
  });
  const cfg = {
    projectId: 'test-proj',
    clientEmail: 'fcm@test-proj.iam.gserviceaccount.com',
    privateKey,
  };
  assert.equal(isPushConfigured({
    FCM_PROJECT_ID: cfg.projectId,
    FCM_CLIENT_EMAIL: cfg.clientEmail,
    FCM_PRIVATE_KEY: cfg.privateKey,
  }), true);

  const jwt = signServiceAccountJwt(cfg, { now: () => 1_700_000_000_000 });
  const parts = jwt.split('.');
  assert.equal(parts.length, 3);
  const verifier = crypto.createVerify('RSA-SHA256');
  verifier.update(`${parts[0]}.${parts[1]}`);
  verifier.end();
  const sigBuf = Buffer.from(parts[2].replace(/-/g, '+').replace(/_/g, '/'), 'base64');
  assert.equal(verifier.verify(publicKey, sigBuf), true);

  // Test direct notifyEscalation / notifyMachineOffline + dispatchFleetNotifications dedup & prefs
  const home = await mkTmp();
  try {
    const p1 = startPairing({ hubUrl: 'https://hub.example.com' });
    const d1 = await exchangePairing(home, { code: p1.code, name: 'Phone 1', platform: 'ios', push_token: 'tok-1' });
    const p2 = startPairing({ hubUrl: 'https://hub.example.com' });
    const d2 = await exchangePairing(home, { code: p2.code, name: 'Phone 2', platform: 'android', push_token: 'tok-2' });
    await updateDevice(home, d2.device_id, { prefs: { escalations: false, machine_offline: true } });

    const sent = [];
    const sendFn = async (device, payload) => {
      sent.push({ device_id: device.id, token: device.push_token, payload });
      return { ok: true };
    };

    await notifyEscalation(d1.device, {
      id: 'esc-direct',
      station: 'Review',
      question: 'Approve?',
      machine_id: 'mac-1',
      machine_name: 'MacBook Pro',
      mission: { id: 'm1', repo_slug: 'app', ticket: 'WBS-1' },
    }, { sendFn });
    assert.equal(sent.length, 1);
    assert.equal(sent[0].payload.data.kind, 'escalation');
    assert.equal(sent[0].payload.data.item_id, 'esc-direct');

    await notifyMachineOffline(d1.device, { id: 'mac-1', name: 'MacBook Pro', active_missions: 2 }, { sendFn });
    assert.equal(sent.length, 2);
    assert.equal(sent[1].payload.data.kind, 'machine_offline');

    sent.length = 0;

    const prevOverview = {
      machines: [{ id: 'mac-1', name: 'MacBook Pro', status: 'online', active_missions: 2, last_seen: '2026-12-10T10:00:00.000Z' }],
      items: [],
      missions: [],
    };
    const nextOverview = {
      machines: [{ id: 'mac-1', name: 'MacBook Pro', status: 'offline', active_missions: 2, last_seen: '2026-12-10T10:00:00.000Z' }],
      items: [{
        id: 'esc-1',
        status: 'open',
        station: 'Review',
        question: 'Ship auth refactor?',
        machine_id: 'mac-1',
        machine_name: 'MacBook Pro',
        mission: { id: 'm1', repo_slug: 'app', ticket: 'WBS-15469' },
      }],
      missions: [],
    };

    const r1 = await dispatchFleetNotifications(home, { prevOverview, nextOverview, sendFn });
    // Phone 1 gets escalation + machine_offline (2), Phone 2 has escalations=false so gets only machine_offline (1)
    assert.equal(r1.sent, 3);
    assert.equal(sent.filter((x) => x.device_id === d1.device_id).length, 2);
    assert.equal(sent.filter((x) => x.device_id === d2.device_id).length, 1);

    // Durable push-state.json contains esc-1
    const ps = await readPushState(home);
    assert.ok(ps.notified_ids.includes('esc-1'));

    // Re-running with same snapshot sends 0 (deduplicated!)
    const r2 = await dispatchFleetNotifications(home, { prevOverview, nextOverview, sendFn });
    assert.equal(r2.sent, 0);
  } finally {
    await fs.rm(home, { recursive: true, force: true });
  }
});

test('E2E Hub mobile: QR pairing, Bearer auth, detail fetch, revoke 403, ETag 304, rate limit 429, and push dedup', async () => {
  clearPairingCodes();
  const home = await mkTmp();
  let clock = 1_700_000_000_000;
  const now = () => clock;
  const pushed = [];

  const { server, token, bridgeToken } = await createServer({
    home,
    mode: 'hub',
    now,
    trustProxy: true,
    rateLimitMaxAttempts: 3,
    rateLimitWindowMs: 60_000,
    pushSendFn: async (device, payload) => {
      pushed.push({ device_id: device.id, payload });
      return { ok: true };
    },
  });

  try {
    const base = await listen(server);

    // 1. Start pairing with dashboard token
    const startRes = await fetch(base + '/api/mobile/pair/start', {
      method: 'POST',
      headers: { 'x-inbox-token': token, 'content-type': 'application/json' },
      body: JSON.stringify({ hub_url: 'https://hub.test' }),
    });
    assert.equal(startRes.status, 200);
    const startBody = await startRes.json();
    assert.match(startBody.code, /^[A-Z0-9]{8}$/);
    assert.equal(startBody.qr_payload.hub_url, 'https://hub.test');

    // 2. Exchange pairing code (unauthenticated)
    const exRes = await fetch(base + '/api/mobile/pair/exchange', {
      method: 'POST',
      headers: { 'content-type': 'application/json', 'x-forwarded-for': '198.51.100.10' },
      body: JSON.stringify({
        code: startBody.code,
        name: 'Test iPhone',
        platform: 'ios',
        push_token: 'fcm-live-tok',
      }),
    });
    assert.equal(exRes.status, 200);
    const { device_id, device_token } = await exRes.json();
    assert.ok(device_id && device_token);

    // 3. Bootstrap with device Bearer token
    const bootRes = await fetch(base + '/api/mobile/bootstrap', {
      headers: { authorization: 'Bearer ' + device_token },
    });
    assert.equal(bootRes.status, 200);
    const boot = await bootRes.json();
    assert.equal(boot.api_version, 1);
    assert.equal(boot.mode, 'hub');
    assert.equal(boot.features.push, true);
    assert.equal(boot.features.transfer, true);
    assert.equal(boot.features.queue, true);
    assert.equal(boot.features.artifacts, true);
    assert.equal(boot.device.id, device_id);

    // 4. Device Bearer token cannot access dashboard-only device admin routes
    const adminBlocked = await fetch(base + '/api/mobile/devices', {
      headers: { authorization: 'Bearer ' + device_token },
    });
    assert.equal(adminBlocked.status, 403);

    // 5. Device can update itself via POST /api/mobile/devices/me
    const meRes = await fetch(base + '/api/mobile/devices/me', {
      method: 'POST',
      headers: { authorization: 'Bearer ' + device_token, 'content-type': 'application/json' },
      body: JSON.stringify({ name: 'Renamed iPhone' }),
    });
    assert.equal(meRes.status, 200);
    const meBody = await meRes.json();
    assert.equal(meBody.device.name, 'Renamed iPhone');

    // 6. GET /api/state with Bearer token + weak ETag / 304 Not Modified
    const s1 = await fetch(base + '/api/state', {
      headers: { authorization: 'Bearer ' + device_token },
    });
    assert.equal(s1.status, 200);
    const etag1 = s1.headers.get('etag');
    assert.match(etag1, /^W\/"[0-9a-f]{16}"$/);

    clock += 5_000; // time advances, state unchanged -> still 304
    const s2 = await fetch(base + '/api/state', {
      headers: { authorization: 'Bearer ' + device_token, 'if-none-match': etag1 },
    });
    assert.equal(s2.status, 304);

    // 7. Sync a Mac with an open escalation -> triggers push once, changes ETag
    const escItem = {
      id: '20261210T205800-m1-review-a1b2',
      status: 'open',
      station: 'Review',
      question: 'Approve approach?',
      detail_path: '/tmp/plan.html',
      mission: { id: 'm1', repo_slug: 'app', ticket: 'WBS-15469' },
      created: new Date(clock).toISOString(),
      updated: new Date(clock).toISOString(),
    };
    const syncPayload = {
      machine_id: 'mac-1',
      name: 'MacBook Pro',
      full: true,
      files: {
        'escalations/20261210T205800-m1-review-a1b2.json': JSON.stringify(escItem),
      },
    };
    const sync1 = await fetch(base + '/api/fleet/sync', {
      method: 'POST',
      headers: { 'x-bridge-token': bridgeToken, 'content-type': 'application/json' },
      body: JSON.stringify(syncPayload),
    });
    assert.equal(sync1.status, 200);

    // Wait briefly for async push chain to settle
    await new Promise((r) => setTimeout(r, 50));
    assert.equal(pushed.length, 1);
    assert.equal(pushed[0].device_id, device_id);
    assert.equal(pushed[0].payload.data.item_id, escItem.id);

    // Resyncing the exact same escalation must NOT re-fire push (deduplicated)
    const sync2 = await fetch(base + '/api/fleet/sync', {
      method: 'POST',
      headers: { 'x-bridge-token': bridgeToken, 'content-type': 'application/json' },
      body: JSON.stringify(syncPayload),
    });
    assert.equal(sync2.status, 200);
    await new Promise((r) => setTimeout(r, 50));
    assert.equal(pushed.length, 1);

    // State ETag changed after sync -> 200 with new ETag
    const s3 = await fetch(base + '/api/state', {
      headers: { authorization: 'Bearer ' + device_token, 'if-none-match': etag1 },
    });
    assert.equal(s3.status, 200);
    assert.notEqual(s3.headers.get('etag'), etag1);

    // 8. Device Bearer auth works on GET /api/items/:id/detail (simulate Bridge ack)
    const detailPromise = fetch(base + `/api/items/${escItem.id}/detail`, {
      headers: { authorization: 'Bearer ' + device_token },
    });
    // Bridge polls heartbeat to claim the fetch_file command and acks it
    let claimed = [];
    for (let i = 0; i < 10 && claimed.length === 0; i++) {
      await new Promise((r) => setTimeout(r, 15));
      const hb = await fetch(base + '/api/fleet/heartbeat', {
        method: 'POST',
        headers: { 'x-bridge-token': bridgeToken, 'content-type': 'application/json' },
        body: JSON.stringify({ machine_id: 'mac-1' }),
      });
      const hbJson = await hb.json();
      claimed = hbJson.pending_commands || [];
    }
    assert.equal(claimed.length, 1);
    assert.equal(claimed[0].type, 'fetch_file');
    await fetch(base + `/api/fleet/commands/${claimed[0].id}/ack`, {
      method: 'POST',
      headers: { 'x-bridge-token': bridgeToken, 'content-type': 'application/json' },
      body: JSON.stringify({
        machine_id: 'mac-1',
        ok: true,
        result: { html: true, content: '<h1>Plan</h1>' },
      }),
    });
    const detailRes = await detailPromise;
    assert.equal(detailRes.status, 200);
    assert.equal(await detailRes.text(), '<h1>Plan</h1>');

    // 9. List & revoke device with dashboard token -> subsequent Bearer auth gets 403
    const listRes = await fetch(base + '/api/mobile/devices', {
      headers: { 'x-inbox-token': token },
    });
    assert.equal(listRes.status, 200);
    const listJson = await listRes.json();
    assert.equal(listJson.devices.length, 1);
    assert.equal(listJson.devices[0].id, device_id);

    const revRes = await fetch(base + `/api/mobile/devices/${device_id}/revoke`, {
      method: 'POST',
      headers: { 'x-inbox-token': token },
    });
    assert.equal(revRes.status, 200);
    assert.equal((await revRes.json()).device.revoked, true);

    const afterRevoke = await fetch(base + '/api/state', {
      headers: { authorization: 'Bearer ' + device_token, 'x-forwarded-for': '198.51.100.11' },
    });
    assert.equal(afterRevoke.status, 403);

    // 10. Rate limit 429 on /api/mobile/pair/exchange (limit is 3 per IP)
    for (let i = 0; i < 3; i++) {
      const r = await fetch(base + '/api/mobile/pair/exchange', {
        method: 'POST',
        headers: { 'content-type': 'application/json', 'x-forwarded-for': '198.51.100.99' },
        body: JSON.stringify({ code: 'BADCODE1', name: 'Attacker' }),
      });
      assert.equal(r.status, 401);
    }
    const rl429 = await fetch(base + '/api/mobile/pair/exchange', {
      method: 'POST',
      headers: { 'content-type': 'application/json', 'x-forwarded-for': '198.51.100.99' },
      body: JSON.stringify({ code: 'BADCODE1', name: 'Attacker' }),
    });
    assert.equal(rl429.status, 429);
    assert.ok(Number(rl429.headers.get('retry-after')) >= 1);

    // 11. Rate limit 429 on repeated failed auth (limit is 3 per IP)
    for (let i = 0; i < 3; i++) {
      const r = await fetch(base + '/api/state', {
        headers: { authorization: 'Bearer wrong-token-00000000', 'x-forwarded-for': '198.51.100.77' },
      });
      assert.equal(r.status, 403);
    }
    const auth429 = await fetch(base + '/api/state', {
      headers: { authorization: 'Bearer wrong-token-00000000', 'x-forwarded-for': '198.51.100.77' },
    });
    assert.equal(auth429.status, 429);
  } finally {
    await new Promise((r) => server.close(r));
    await fs.rm(home, { recursive: true, force: true });
  }
});

test('local mode keeps backwards compatibility and returns 501 for mobile endpoints', async () => {
  const home = await mkTmp();
  const { server, token } = await createServer({ home, mode: 'local', workerList: async () => [] });
  try {
    const base = await listen(server);
    const boot = await fetch(base + '/api/mobile/bootstrap', {
      headers: { 'x-inbox-token': token },
    });
    assert.equal(boot.status, 501);
    const ex = await fetch(base + '/api/mobile/pair/exchange', {
      method: 'POST',
      headers: { 'content-type': 'application/json' },
      body: JSON.stringify({ code: 'ABCD1234' }),
    });
    assert.equal(ex.status, 501);
  } finally {
    await new Promise((r) => server.close(r));
    await fs.rm(home, { recursive: true, force: true });
  }
});

test('E2E Hub OTA release: upload APK with dashboard token, query and download with paired device token', async () => {
  clearPairingCodes();
  const home = await mkTmp();
  const { server, token } = await createServer({ home, mode: 'hub' });
  try {
    const base = await listen(server);

    // Pair a mobile device
    const start = await (await fetch(base + '/api/mobile/pair/start', {
      method: 'POST',
      headers: { 'x-inbox-token': token, 'content-type': 'application/json' },
      body: JSON.stringify({ hub_url: base }),
    })).json();
    const { device_token } = await (await fetch(base + '/api/mobile/pair/exchange', {
      method: 'POST',
      headers: { 'content-type': 'application/json' },
      body: JSON.stringify({ code: start.code, name: 'Pixel 9', platform: 'android' }),
    })).json();

    // Initially no release exists
    const emptyRes = await fetch(base + '/api/mobile/release', {
      headers: { authorization: 'Bearer ' + device_token },
    });
    assert.equal(emptyRes.status, 200);
    assert.equal((await emptyRes.json()).release, null);

    // Device token cannot upload releases (dashboard token required)
    const fakeApk = Buffer.from('PK\x03\x04fake-android-apk-bytes-v1.2.1');
    const forbiddenUpload = await fetch(base + '/api/mobile/release', {
      method: 'POST',
      headers: {
        authorization: 'Bearer ' + device_token,
        'content-type': 'application/vnd.android.package-archive',
        'x-app-version': '1.2.1',
        'x-app-build': '5',
      },
      body: fakeApk,
    });
    assert.equal(forbiddenUpload.status, 403);

    // Dashboard token uploads APK release
    const uploadRes = await fetch(base + '/api/mobile/release', {
      method: 'POST',
      headers: {
        'x-inbox-token': token,
        'content-type': 'application/vnd.android.package-archive',
        'x-app-version': '1.2.1',
        'x-app-build': '5',
        'x-app-notes': 'Compact Inbox & OTA',
      },
      body: fakeApk,
    });
    assert.equal(uploadRes.status, 200);
    const uploaded = await uploadRes.json();
    assert.equal(uploaded.ok, true);
    assert.equal(uploaded.release.version, '1.2.1');
    assert.equal(uploaded.release.build_number, 5);
    assert.equal(uploaded.release.size_bytes, fakeApk.length);
    assert.equal(uploaded.release.notes, 'Compact Inbox & OTA');
    assert.match(uploaded.release.sha256, /^[0-9a-f]{64}$/);

    // Device token queries latest release
    const latestRes = await fetch(base + '/api/mobile/release', {
      headers: { authorization: 'Bearer ' + device_token },
    });
    assert.equal(latestRes.status, 200);
    const latest = (await latestRes.json()).release;
    assert.equal(latest.version, '1.2.1');
    assert.equal(latest.build_number, 5);
    assert.equal(latest.download_path, '/api/mobile/release/download');

    // Device token downloads APK bytes with matching SHA-256 header
    const dlRes = await fetch(base + latest.download_path, {
      headers: { authorization: 'Bearer ' + device_token },
    });
    assert.equal(dlRes.status, 200);
    assert.equal(dlRes.headers.get('content-type'), 'application/vnd.android.package-archive');
    assert.equal(dlRes.headers.get('x-app-sha256'), latest.sha256);
    const downloaded = Buffer.from(await dlRes.arrayBuffer());
    assert.deepEqual(downloaded, fakeApk);
  } finally {
    await new Promise((r) => server.close(r));
    await fs.rm(home, { recursive: true, force: true });
  }
});
