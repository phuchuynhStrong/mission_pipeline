// Factory inbox HTTP server. Node built-ins only. See inbox/PLAN.md task 4 and inbox/CONTRACT.md.
// Run: node inbox/server.mjs   (env PIPELINE_HOME, INBOX_PORT)
import http from 'node:http';
import fs from 'node:fs';
import fsp from 'node:fs/promises';
import os from 'node:os';
import path from 'node:path';
import crypto from 'node:crypto';
import { fileURLToPath } from 'node:url';

import { getItem, listItems, claimAnswer, recordDelivery, closeItem } from './lib/items.mjs';
import { deliver } from './lib/deliver.mjs';
import { overview, defaultWorkerList } from './lib/overview.mjs';
import { missionDetail } from './lib/mission.mjs';
import { epicDetail } from './lib/epic.mjs';
import { health, setMetric, listProposals, decideProposal, evalsDir } from './lib/health.mjs';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const INDEX_HTML = path.join(HERE, 'public', 'index.html');
const MAX_BODY = 64 * 1024;
const STUCK_SENDING_MS = 60_000;
const DEBOUNCE_MS = 300;
const DEFAULT_PORT = 47380;
// connect-src 'none' and default-src 'none' stop a detail page from sending the ?t= token out.
export const DETAIL_CSP = "sandbox allow-scripts; default-src 'none'; script-src 'unsafe-inline'; " +
  "style-src 'unsafe-inline'; img-src data:; connect-src 'none'";
// "orca orchestration send" needs a sender terminal (no_active_sender_terminal otherwise).
export const NO_SENDER_ERROR = 'not running in an Orca terminal (ORCA_TERMINAL_HANDLE is not set): ' +
  'start it with /inbox so it runs in its own Orca terminal; answers to the coordinator will fail';
export const RECOVERED_ERROR = 'server stopped during send; it may have been delivered';

function defaultHome() {
  return process.env.PIPELINE_HOME || path.join(os.homedir(), '.claude', 'pipeline');
}

async function ensureToken(home) {
  const file = path.join(home, 'inbox-token');
  try {
    const t = (await fsp.readFile(file, 'utf8')).trim();
    if (/^[0-9a-f]{32,}$/i.test(t)) return t;
  } catch (err) {
    if (err.code !== 'ENOENT') throw err;
  }
  const token = crypto.randomBytes(16).toString('hex'); // 32 hex chars
  await fsp.writeFile(file, token + '\n', { mode: 0o600 });
  await fsp.chmod(file, 0o600);
  return token;
}

function tokenEquals(a, b) {
  if (typeof a !== 'string' || typeof b !== 'string') return false;
  const x = Buffer.from(a);
  const y = Buffer.from(b);
  return x.length === y.length && crypto.timingSafeEqual(x, y);
}

function hostOk(hostHeader) {
  if (typeof hostHeader !== 'string') return false;
  const h = hostHeader.toLowerCase().replace(/:\d+$/, '');
  return h === '127.0.0.1' || h === 'localhost';
}

function originOk(origin) {
  if (origin === undefined) return true; // same-origin GET or a non-browser client
  try {
    const u = new URL(origin);
    return u.protocol === 'http:' && (u.hostname === '127.0.0.1' || u.hostname === 'localhost');
  } catch {
    return false;
  }
}

function sendJson(res, code, obj) {
  const body = JSON.stringify(obj);
  res.writeHead(code, { 'content-type': 'application/json; charset=utf-8', 'cache-control': 'no-store' });
  res.end(body);
}

function readBody(req) {
  return new Promise((resolve, reject) => {
    let size = 0;
    const chunks = [];
    let failed = false;
    req.on('data', (c) => {
      if (failed) return;
      size += c.length;
      if (size > MAX_BODY) {
        failed = true;
        const e = new Error('body too large');
        e.status = 413;
        reject(e);
        return;
      }
      chunks.push(c);
    });
    req.on('end', () => {
      if (failed) return;
      const text = Buffer.concat(chunks).toString('utf8');
      if (!text.trim()) return resolve({});
      try {
        const v = JSON.parse(text);
        if (!v || typeof v !== 'object' || Array.isArray(v)) throw new Error('not an object');
        resolve(v);
      } catch {
        const e = new Error('body is not a JSON object');
        e.status = 400;
        reject(e);
      }
    });
    req.on('error', reject);
  });
}

function isInside(child, parent) {
  const rel = path.relative(parent, child);
  return rel === '' || (!rel.startsWith('..') && !path.isAbsolute(rel));
}

async function realOrNull(p) {
  try {
    return await fsp.realpath(p);
  } catch {
    return null;
  }
}

// Allowed roots for an item's detail file: <home>/files, ~/brain, and the mission worktree
// (stages.worktree.path in the mission file) when it is under ~/orca/workspaces.
async function allowedRoots(home, item) {
  const roots = [path.join(home, 'files'), path.join(os.homedir(), 'brain')];
  const slug = item.mission?.repo_slug;
  const mid = item.mission?.id;
  const safe = (s) => typeof s === 'string' && /^[A-Za-z0-9][A-Za-z0-9_.-]*$/.test(s) && !s.includes('..');
  if (safe(slug) && safe(mid)) {
    try {
      const m = JSON.parse(await fsp.readFile(path.join(home, slug, mid + '.json'), 'utf8'));
      const wt = m?.stages?.worktree?.path;
      if (typeof wt === 'string' && wt) {
        const realWt = await realOrNull(wt);
        const realWs = await realOrNull(path.join(os.homedir(), 'orca', 'workspaces'));
        if (realWt && realWs && isInside(realWt, realWs) && realWt !== realWs) roots.push(realWt);
      }
    } catch {
      // no mission file: no worktree root
    }
  }
  const out = [];
  for (const r of roots) {
    const real = await realOrNull(r);
    if (real) out.push(real);
  }
  return out;
}

// Items left in "sending" by a server that stopped mid-send.
export async function recoverStuck({ now = Date.now() } = {}) {
  const recovered = [];
  for (const it of await listItems({ status: 'sending' })) {
    const t = Date.parse(it.updated);
    if (Number.isNaN(t) || now - t > STUCK_SENDING_MS) {
      try {
        await recordDelivery(it.id, { ok: false, message_id: null, error: RECOVERED_ERROR });
        recovered.push(it.id);
      } catch {
        // locked by another process right now: leave it
      }
    }
  }
  return recovered;
}

// senderHandle: the Orca terminal outside_ask sends go out from; empty means those sends fail at once.
export async function createServer({ home = defaultHome(), deliverRun, workerList = defaultWorkerList,
  senderHandle = process.env.ORCA_TERMINAL_HANDLE, evals = evalsDir() } = {}) {
  const hasSender = typeof senderHandle === 'string' && senderHandle.trim() !== '';
  home = path.resolve(home);
  // lib/items.mjs reads PIPELINE_HOME from the environment on every call.
  process.env.PIPELINE_HOME = home;
  await fsp.mkdir(home, { recursive: true });
  const token = await ensureToken(home);
  const recovered = await recoverStuck();

  // --- SSE: one recursive watch on PIPELINE_HOME, debounced, fanned out to clients.
  const clients = new Set();
  let debounce = null;
  const fire = () => {
    debounce = null;
    for (const res of clients) res.write('event: change\ndata: {}\n\n');
  };
  const watcher = fs.watch(home, { recursive: true }, (_type, name) => {
    if (name && (String(name).endsWith('.lock') || path.basename(String(name)) === 'inbox-token')) return;
    if (clients.size === 0) return;
    if (debounce) clearTimeout(debounce);
    debounce = setTimeout(fire, DEBOUNCE_MS);
  });
  watcher.on('error', () => {});

  const deliverOpts = deliverRun ? { run: deliverRun } : {};

  async function handleAnswer(id, req, res) {
    const body = await readBody(req);
    const text = typeof body.text === 'string' ? body.text.trim() : '';
    if (!text) return sendJson(res, 400, { error: 'empty_text' });
    const claim = await claimAnswer(id, text);
    if (!claim.ok) {
      if (claim.reason === 'not_found') return sendJson(res, 404, { error: 'not_found' });
      return sendJson(res, 409, { reason: 'not_claimable', item: await getItem(id) });
    }
    let result;
    if (claim.item.route?.kind === 'outside_ask' && !hasSender) {
      result = { ok: false, message_id: null, error: NO_SENDER_ERROR }; // orca is not called
    } else {
      try {
        result = await deliver(claim.item, deliverOpts);
      } catch (err) {
        result = { ok: false, message_id: null, error: String(err?.message || err) };
      }
    }
    const item = await recordDelivery(id, result);
    return sendJson(res, 200, { item });
  }

  async function handleClose(id, req, res) {
    const body = await readBody(req);
    if (!(await getItem(id))) return sendJson(res, 404, { error: 'not_found' });
    const reason = typeof body.reason === 'string' && body.reason.trim() ? body.reason.trim() : null;
    try {
      const item = await closeItem(id, reason, { onlyClaimable: true });
      return sendJson(res, 200, { item });
    } catch (err) {
      if (err?.code === 'NOT_CLOSABLE') return sendJson(res, 409, { reason: 'not_closable', item: err.item });
      throw err;
    }
  }

  async function handleDetail(id, res) {
    const item = await getItem(id);
    if (!item) return sendJson(res, 404, { error: 'not_found' });
    if (typeof item.detail_path !== 'string' || !item.detail_path) return sendJson(res, 404, { error: 'no_detail' });
    const real = await realOrNull(item.detail_path);
    if (!real) return sendJson(res, 404, { error: 'detail_missing' });
    const roots = await allowedRoots(home, item);
    if (!roots.some((r) => isInside(real, r))) return sendJson(res, 403, { error: 'forbidden_path' });
    let data;
    try {
      const st = await fsp.stat(real);
      if (!st.isFile()) return sendJson(res, 404, { error: 'detail_missing' });
      data = await fsp.readFile(real);
    } catch {
      return sendJson(res, 404, { error: 'detail_missing' });
    }
    const html = /\.html?$/i.test(real);
    res.writeHead(200, {
      'content-type': (html ? 'text/html' : 'text/plain') + '; charset=utf-8',
      'cache-control': 'no-store',
      'x-content-type-options': 'nosniff',
      // Untrusted page content: run it in an opaque origin so its scripts cannot call the API.
      'content-security-policy': DETAIL_CSP,
      'referrer-policy': 'no-referrer',
    });
    res.end(data);
  }

  function handleEvents(req, res) {
    res.writeHead(200, {
      'content-type': 'text/event-stream; charset=utf-8',
      'cache-control': 'no-store',
      connection: 'keep-alive',
    });
    res.write(': connected\n\n');
    clients.add(res);
    req.on('close', () => clients.delete(res));
  }

  async function route(req, res) {
    const url = new URL(req.url, 'http://127.0.0.1');
    const p = url.pathname;
    const method = req.method;

    if (!hostOk(req.headers.host) || !originOk(req.headers.origin)) return sendJson(res, 403, { error: 'bad_origin' });

    if (method === 'GET' && p === '/') {
      if (!tokenEquals(url.searchParams.get('t'), token)) {
        res.writeHead(403, { 'content-type': 'text/plain; charset=utf-8' });
        return res.end('forbidden: open the URL with ?t=<token>\n');
      }
      let html;
      try {
        html = await fsp.readFile(INDEX_HTML);
      } catch {
        res.writeHead(500, { 'content-type': 'text/plain; charset=utf-8' });
        return res.end('inbox/public/index.html is missing\n');
      }
      res.writeHead(200, { 'content-type': 'text/html; charset=utf-8', 'cache-control': 'no-store', 'referrer-policy': 'no-referrer' });
      return res.end(html);
    }

    if (!p.startsWith('/api/')) return sendJson(res, 404, { error: 'not_found' });

    // Token: header on every /api call; GETs may use ?t= instead (EventSource and opened links cannot set headers).
    const headerTok = req.headers['x-inbox-token'];
    const authed = method === 'POST'
      ? tokenEquals(headerTok, token)
      : tokenEquals(headerTok, token) || tokenEquals(url.searchParams.get('t'), token);
    if (!authed) return sendJson(res, 403, { error: 'bad_token' });

    if (method === 'GET' && p === '/api/state') {
      return sendJson(res, 200, await overview({ workerList, listItems, home }));
    }
    if (method === 'GET' && p === '/api/events') return handleEvents(req, res);

    if (method === 'GET' && p === '/api/health') return sendJson(res, 200, await health({ home, evals }));
    if (method === 'GET' && p === '/api/proposals') return sendJson(res, 200, { proposals: await listProposals(home) });
    const ph = /^\/api\/(metrics|proposals)\/([^/]+)\/(set|decide)$/.exec(p);
    if (ph) {
      if (method !== 'POST') return sendJson(res, 405, { error: 'method_not_allowed' });
      let pid;
      try {
        pid = decodeURIComponent(ph[2]);
      } catch {
        return sendJson(res, 404, { error: 'not_found' });
      }
      const body = await readBody(req);
      try {
        if (ph[1] === 'metrics' && ph[3] === 'set') {
          if (typeof body.field !== 'string' || !('value' in body)) return sendJson(res, 400, { error: 'field_and_value_required' });
          return sendJson(res, 200, { line: await setMetric(home, pid, body.field, body.value) });
        }
        if (ph[1] === 'proposals' && ph[3] === 'decide') {
          return sendJson(res, 200, { proposal: await decideProposal(home, pid, body.decision, body.note) });
        }
      } catch (err) {
        if (err?.code === 'NOT_FOUND') return sendJson(res, 404, { error: 'not_found' });
        if (err?.code === 'BAD_VALUE') return sendJson(res, 400, { error: String(err.message) });
        if (err?.code === 'NOT_DECIDABLE') return sendJson(res, 409, { reason: 'not_decidable', proposal: err.proposal });
        if (err?.code === 'LOCKED') return sendJson(res, 409, { reason: 'locked' });
        throw err;
      }
      return sendJson(res, 404, { error: 'not_found' });
    }

    const mm = /^\/api\/missions\/([^/]+)\/([^/]+)$/.exec(p);
    if (mm) {
      if (method !== 'GET') return sendJson(res, 405, { error: 'method_not_allowed' });
      let slug, mid;
      try {
        slug = decodeURIComponent(mm[1]);
        mid = decodeURIComponent(mm[2]);
      } catch {
        return sendJson(res, 404, { error: 'not_found' });
      }
      const d = await missionDetail(slug, mid, { home, listItems });
      return d ? sendJson(res, 200, d) : sendJson(res, 404, { error: 'not_found' });
    }

    const em = /^\/api\/epics\/([^/]+)\/([^/]+)$/.exec(p);
    if (em) {
      if (method !== 'GET') return sendJson(res, 405, { error: 'method_not_allowed' });
      let slug, eid;
      try {
        slug = decodeURIComponent(em[1]);
        eid = decodeURIComponent(em[2]);
      } catch {
        return sendJson(res, 404, { error: 'not_found' });
      }
      const d = await epicDetail(slug, eid, { home });
      return d ? sendJson(res, 200, d) : sendJson(res, 404, { error: 'not_found' });
    }

    const m = /^\/api\/items\/([^/]+)\/(answer|close|detail)$/.exec(p);
    if (m) {
      let id;
      try {
        id = decodeURIComponent(m[1]);
      } catch {
        return sendJson(res, 404, { error: 'not_found' });
      }
      if (method === 'POST' && m[2] === 'answer') return handleAnswer(id, req, res);
      if (method === 'POST' && m[2] === 'close') return handleClose(id, req, res);
      if (method === 'GET' && m[2] === 'detail') return handleDetail(id, res);
      return sendJson(res, 405, { error: 'method_not_allowed' });
    }
    return sendJson(res, 404, { error: 'not_found' });
  }

  const server = http.createServer((req, res) => {
    route(req, res).catch((err) => {
      if (res.headersSent) return res.destroy();
      sendJson(res, err?.status || 500, { error: String(err?.message || err) });
    });
  });
  server.on('close', () => {
    watcher.close();
    if (debounce) clearTimeout(debounce);
  });
  const origClose = server.close.bind(server);
  server.close = (cb) => {
    for (const res of clients) res.end();
    clients.clear();
    return origClose(cb);
  };

  return { server, token, home, recovered, hasSender };
}

// Run directly: node inbox/server.mjs
if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const port = Number(process.env.INBOX_PORT || DEFAULT_PORT);
  // The server never reads stdin: keys typed into its terminal do nothing.
  const { server, token, home, recovered, hasSender } = await createServer();
  server.listen(port, '127.0.0.1', () => {
    const { port: p } = server.address();
    console.log('Pipeline home: ' + home);
    if (!hasSender) {
      console.log('WARNING: ORCA_TERMINAL_HANDLE is not set. Start it with /inbox so it runs in its own Orca terminal; ' +
        'answers to the coordinator will fail.');
    }
    if (recovered.length) console.log('recovered ' + recovered.length + ' item(s) stuck in sending');
    console.log('Factory inbox: http://127.0.0.1:' + p + '/?t=' + token);
  });
}
