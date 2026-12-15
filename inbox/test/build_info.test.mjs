import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs/promises';
import os from 'node:os';
import path from 'node:path';

import { resolveBuildInfo, normalizeCommit, normalizeVersion } from '../lib/build_info.mjs';
import { createServer } from '../server.mjs';

test('normalizeCommit shortens hex SHAs to 7 lowercase chars and trims text', () => {
  assert.equal(normalizeCommit('C4829BCF1716824690A09A21D9551B56A5774618'), 'c4829bc');
  assert.equal(normalizeCommit('  deadbeef  '), 'deadbee');
  assert.equal(normalizeCommit(''), null);
  assert.equal(normalizeCommit(null), null);
});

test('normalizeVersion strips leading v', () => {
  assert.equal(normalizeVersion('v0.8.0'), '0.8.0');
  assert.equal(normalizeVersion(' 1.2.3 '), '1.2.3');
  assert.equal(normalizeVersion(''), null);
});

test('resolveBuildInfo prefers env vars over plugin.json and git', async () => {
  const info = resolveBuildInfo({
    env: { APP_VERSION: 'v2.3.4', RAILWAY_GIT_COMMIT_SHA: 'ABCDEF1234567890' },
    gitCommitFn: () => '9999999',
  });
  assert.deepEqual(info, { version: '2.3.4', commit: 'abcdef1' });
});

test('resolveBuildInfo falls back to plugin.json and gitCommitFn', async () => {
  const tmp = await fs.mkdtemp(path.join(os.tmpdir(), 'build-info-'));
  try {
    await fs.mkdir(path.join(tmp, '.claude-plugin'), { recursive: true });
    await fs.writeFile(path.join(tmp, '.claude-plugin', 'plugin.json'), JSON.stringify({ version: '0.8.0' }));
    const info = resolveBuildInfo({
      env: {},
      repoRoot: tmp,
      gitCommitFn: () => 'c4829bc',
    });
    assert.deepEqual(info, { version: '0.8.0', commit: 'c4829bc' });
  } finally {
    await fs.rm(tmp, { recursive: true, force: true });
  }
});

test('server exposes build info on /healthz, /api/state, and /api/mobile/bootstrap', async () => {
  const home = await fs.mkdtemp(path.join(os.tmpdir(), 'inbox-build-info-'));
  const created = await createServer({
    home,
    mode: 'hub',
    hubToken: 'test-tok',
    bridgeToken: 'bridge-tok',
    buildInfo: { version: '0.8.0', commit: 'c4829bc' },
  });
  await new Promise((r) => created.server.listen(0, '127.0.0.1', r));
  const { port } = created.server.address();
  const base = `http://127.0.0.1:${port}`;
  try {
    const hRes = await fetch(`${base}/healthz`);
    assert.equal(hRes.status, 200);
    const hJson = await hRes.json();
    assert.equal(hJson.ok, true);
    assert.equal(hJson.version, '0.8.0');
    assert.equal(hJson.commit, 'c4829bc');

    const sRes = await fetch(`${base}/api/state`, { headers: { 'x-inbox-token': created.token } });
    assert.equal(sRes.status, 200);
    const sJson = await sRes.json();
    assert.deepEqual(sJson.build, { version: '0.8.0', commit: 'c4829bc' });

    const bRes = await fetch(`${base}/api/mobile/bootstrap`, { headers: { 'x-inbox-token': created.token } });
    assert.equal(bRes.status, 200);
    const bJson = await bRes.json();
    assert.deepEqual(bJson.build, { version: '0.8.0', commit: 'c4829bc' });
  } finally {
    await new Promise((r) => created.server.close(r));
    await fs.rm(home, { recursive: true, force: true });
  }
});
