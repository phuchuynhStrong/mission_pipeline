// Mission page data for the factory inbox: one mission, its events, agent lanes, waits and timeline layout.
// Contract: inbox/CONTRACT.md "inbox/lib/mission.mjs". Plan: inbox/PLAN-missions.md. Node built-ins only.
import { randomBytes } from 'node:crypto';
import { readdir, readFile, rename, stat, unlink, writeFile } from 'node:fs/promises';
import { join } from 'node:path';
import { pipelineHome, missionView } from './overview.mjs';

export const SAFE_NAME = /^[A-Za-z0-9][A-Za-z0-9_.-]*$/;
// The page shows these roles first, in this order; other roles follow in order of first start.
export const ROLE_ORDER = ['reader', 'validator', 'senior', 'planner', 'build', 'review', 'verify', 'greptile', 'autogate'];
const QUIET_MIN = 20; // a quiet stretch longer than this (minutes) becomes a fixed band
const LONG_MIN = 60; // an active stretch longer than this (minutes) is drawn shortened, as a "skip" band
const SKIP_PX = 48;
const BAND_PX = 36;
const MIN_BAR = 6;
const TICK_GAP = 24;
const TICK_EVERY = 120; // px between ticks inside a long linear stretch
const PAD = 8;

const ms = (iso) => {
  const t = typeof iso === 'string' ? Date.parse(iso) : NaN;
  return Number.isNaN(t) ? null : t;
};

export function fmtDuration(msLen) {
  const m = Math.max(0, Math.round(msLen / 60000));
  if (m < 60) return m + ' m';
  const h = Math.floor(m / 60);
  if (h < 24) return h + ' h' + (m % 60 ? ' ' + (m % 60) + ' m' : '');
  const d = Math.floor(h / 24);
  return d + ' d' + (h % 24 ? ' ' + (h % 24) + ' h' : '');
}

function hhmm(t) {
  const d = new Date(t);
  return String(d.getHours()).padStart(2, '0') + ':' + String(d.getMinutes()).padStart(2, '0');
}

/** Pair lane start/end events (by dispatch, else role+name). An end with no open start is ignored. */
export function lanesFrom(events) {
  const open = new Map();
  const out = [];
  for (const e of Array.isArray(events) ? events : []) {
    const l = e && typeof e === 'object' ? e.lane : null;
    if (!l || typeof l !== 'object') continue;
    const key = l.dispatch ? 'd:' + l.dispatch : 'rn:' + JSON.stringify([l.role, l.name]);
    if (l.phase === 'start') {
      const lane = { role: String(l.role ?? ''), name: String(l.name ?? ''), dispatch: l.dispatch || null,
        start: e.at ?? null, end: null, outcome: null };
      open.set(key, lane);
      out.push(lane);
    } else if (l.phase === 'end' && open.has(key)) {
      const lane = open.get(key);
      lane.end = e.at ?? null;
      lane.outcome = l.outcome ?? null;
      open.delete(key);
    }
  }
  return out;
}

/** Waits for the user: the mission's inbox items, created -> answered (or closed), open when neither. */
export function waitsFrom(items, slug, id) {
  return (Array.isArray(items) ? items : [])
    .filter((it) => it && it.mission && it.mission.repo_slug === slug && it.mission.id === id)
    .map((it) => ({
      item_id: it.id,
      station: it.station ?? null,
      start: it.created ?? null,
      end: it.status === 'answered' ? it.answer?.at ?? it.updated ?? null : it.status === 'closed' ? it.updated ?? null : null,
    }))
    .sort((a, b) => (ms(a.start) ?? 0) - (ms(b.start) ?? 0));
}

/**
 * layoutTimeline({lanes, waits, to}) -> {height, columns:[{role, slots}], bars, bands, ticks}
 * Bands: "wait" / "idle" for a quiet stretch over 20 min (36 px), "skip" for an active stretch over 60 min (48 px).
 * to: epoch ms for open lanes and open waits (now for an open mission, else the last event).
 */
export function layoutTimeline({ lanes = [], waits = [], to }) {
  const empty = { height: 0, columns: [], bars: [], bands: [], ticks: [] };
  const L = lanes
    .map((l) => ({ ...l, s: ms(l.start), e: ms(l.end) }))
    .filter((l) => l.s !== null)
    .map((l) => ({ ...l, open: l.e === null, e: l.e === null ? Math.max(to ?? l.s, l.s) : Math.max(l.e, l.s) }));
  if (!L.length) return empty;
  const W = waits
    .map((w) => ({ s: ms(w.start), e: ms(w.end) }))
    .filter((w) => w.s !== null)
    .map((w) => ({ s: w.s, e: w.e === null ? Math.max(to ?? w.s, w.s) : Math.max(w.e, w.s) }));
  const from = Math.min(...L.map((l) => l.s), ...W.map((w) => w.s));
  const end = Math.max(...L.map((l) => l.e), ...W.map((w) => w.e));
  const edges = [...new Set([from, end, ...L.flatMap((l) => [l.s, l.e]), ...W.flatMap((w) => [w.s, w.e])])]
    .filter((t) => t >= from && t <= end)
    .sort((a, b) => a - b);

  const segs = [];
  for (let i = 0; i + 1 < edges.length; i++) {
    const a = edges[i];
    const b = edges[i + 1];
    const active = L.some((l) => l.s < b && l.e > a);
    const mins = (b - a) / 60000;
    const quietLong = !active && mins > QUIET_MIN;
    const band = quietLong ? (W.some((w) => w.s < b && w.e > a) ? 'wait' : 'idle') : active && mins > LONG_MIN ? 'skip' : null;
    segs.push({ a, b, mins, active, band });
  }
  const linearMin = segs.filter((s) => !s.band).reduce((n, s) => n + s.mins, 0);
  const k = Math.min(12, Math.max(0.5, linearMin > 0 ? 480 / linearMin : 12));

  let y = PAD;
  for (const s of segs) {
    s.y0 = y;
    s.px = s.band === 'skip' ? SKIP_PX : s.band ? BAND_PX : s.mins * k;
    y += s.px;
  }
  const height = Math.ceil(y + PAD);
  const map = (t) => {
    if (t <= from) return PAD;
    for (const s of segs) {
      if (t <= s.b) return s.y0 + (s.b === s.a ? 0 : ((t - s.a) / (s.b - s.a)) * s.px);
    }
    return y;
  };

  const roles = [];
  for (const r of ROLE_ORDER) if (L.some((l) => l.role === r)) roles.push(r);
  for (const l of [...L].sort((a, b) => a.s - b.s)) if (!roles.includes(l.role)) roles.push(l.role);

  const bars = [];
  const columns = roles.map((role) => {
    const slotsEnd = [];
    for (const l of L.filter((x) => x.role === role).sort((a, b) => a.s - b.s)) {
      let slot = slotsEnd.findIndex((e) => e <= l.s);
      if (slot < 0) slot = slotsEnd.length;
      slotsEnd[slot] = l.e;
      const y1 = Math.round(map(l.s));
      const y2 = Math.max(Math.round(map(l.e)), y1 + MIN_BAR);
      bars.push({ role, slot, name: l.name, dispatch: l.dispatch, start: l.start, end: l.open ? null : l.end,
        y1, y2, open: l.open, outcome: l.outcome, duration: fmtDuration(l.e - l.s) });
    }
    return { role, slots: Math.max(1, slotsEnd.length) };
  });

  const bands = segs.filter((s) => s.band).map((s) => ({
    kind: s.band, y1: Math.round(s.y0), y2: Math.round(s.y0 + s.px),
    label: (s.band === 'wait' ? 'waiting for you' : s.band === 'skip' ? 'shortened' : 'idle') + ' · ' + fmtDuration(s.b - s.a),
  }));

  const ticks = [];
  let last = -Infinity;
  const tick = (yy, t) => {
    if (yy - last < TICK_GAP) return;
    ticks.push({ y: Math.round(yy), label: hhmm(t) });
    last = yy;
  };
  for (const s of segs) {
    tick(s.y0, s.a);
    if (!s.band) for (let yy = s.y0 + TICK_EVERY; yy < s.y0 + s.px - TICK_GAP; yy += TICK_EVERY) tick(yy, s.a + ((yy - s.y0) / s.px) * (s.b - s.a));
  }
  tick(y, end);
  return { height, columns, bars, bands, ticks };
}

const ARTIFACT_FILES = [
  ['mission.md', 'mission brief'],
  ['validate.html', 'validate page'],
  ['validate.md', 'validate report'],
  ['factory-lessons.md', 'factory lessons'],
  ['spec-check.json', 'spec check'],
  ['diff-check.md', 'diff check'],
  ['owner-page.html', 'owner page'],
  ['qa-handoff.html', 'QA handoff'],
  ['greptile-review.md', 'greptile review'],
  ['greptile-review-fixes.html', 'greptile fixes'],
  ['precheck-fixes.diff', 'precheck fixes'],
  ['guided_review.json', 'guided review'],
  ['changes.diff', 'changes diff'],
  ['review.diff', 'review diff'],
  ['pr-body.md', 'PR body'],
];

function isHtmlPath(p) {
  return /\.html?$/i.test(String(p || ''));
}

function isImagePath(p) {
  return /\.(png|jpe?g|webp|gif|svg)$/i.test(String(p || ''));
}

function formatOf(p) {
  const s = String(p || '');
  if (isHtmlPath(s)) return 'html';
  if (isImagePath(s)) return 'image';
  if (/guided_review\.json$/i.test(s)) return 'guided_review';
  return 'text';
}

async function artifactsOf(m, filesDir) {
  const out = [];
  const seen = new Set();
  const add = (label, kind, value, previewable = false) => {
    if (!value || seen.has(value)) return;
    seen.add(value);
    out.push({
      label,
      kind,
      value,
      previewable,
      format: previewable ? formatOf(value) : null,
    });
  };
  const st = m.stages && typeof m.stages === 'object' ? m.stages : {};
  const str = (v) => typeof v === 'string' && v.trim() !== '';
  if (str(st.pr?.url) && /^https?:\/\//.test(st.pr.url)) add('PR #' + (st.pr.number || ''), 'url', st.pr.url, false);
  const readings = st.read?.readings;
  if (readings && typeof readings === 'object') {
    for (const [k, v] of Object.entries(readings)) if (str(v)) add('reading ' + k, 'path', v, true);
  }
  for (const [label, v, prev] of [
    ['spec', st.spec?.path, true],
    ['plan', st.plan?.path, true],
    ['precheck report', st.precheck?.path, true],
    ['UI/UX review', st.ui_review?.path, true],
    ['owner page', st.handoff?.path, true],
    ['QA handoff', st.qa?.path, true],
    ['worktree', st.worktree?.path, false],
  ]) {
    if (str(v)) add(label, 'path', v, prev);
  }
  if (st.qa?.pages && typeof st.qa.pages === 'object') {
    for (const [tk, info] of Object.entries(st.qa.pages)) {
      if (info && str(info.path)) add(`QA handoff (${tk})`, 'path', info.path, true);
      if (info && str(info.url) && /^https?:\/\//.test(info.url)) add(`QA handoff URL (${tk})`, 'url', info.url, false);
    }
  }
  if (st.precheck?.posts && typeof st.precheck.posts === 'object') {
    for (const [tk, val] of Object.entries(st.precheck.posts)) {
      if (str(val) && /^https?:\/\//.test(val)) add(`Precheck comment (${tk})`, 'url', val, false);
    }
  }
  if (filesDir) {
    try {
      const names = (await readdir(filesDir)).sort();
      const set = new Set(names);
      for (const [fname, label] of ARTIFACT_FILES) {
        if (set.has(fname)) add(label, 'path', join(filesDir, fname), true);
      }
      for (const fname of names) {
        if (/^review(?:-\d+)?\.md$/.test(fname)) add(fname.replace(/\.md$/, ''), 'path', join(filesDir, fname), true);
        else if (/^review(?:-\d+)?-fixes\.html$/.test(fname)) add(fname.replace(/\.html$/, ''), 'path', join(filesDir, fname), true);
        else if (/^ui-review-\d+\.md$/.test(fname)) add(fname.replace(/\.md$/, ''), 'path', join(filesDir, fname), true);
        else if (/^precheck-fixes-\d+\.diff$/.test(fname)) add('precheck fixes ' + fname.match(/\d+/)[0], 'path', join(filesDir, fname), true);
        else if (/^fix-request-\d+\.md$/.test(fname)) add(fname.replace(/\.md$/, ''), 'path', join(filesDir, fname), true);
        else if (/^qa-handoff-[A-Za-z0-9_-]+\.html$/.test(fname)) {
          const tk = fname.slice('qa-handoff-'.length, -'.html'.length);
          add(`QA handoff (${tk})`, 'path', join(filesDir, fname), true);
        } else if (/^ticket-comment-[A-Za-z0-9_-]+\.md$/.test(fname)) {
          const tk = fname.slice('ticket-comment-'.length, -'.md'.length);
          add(`Precheck comment (${tk})`, 'path', join(filesDir, fname), true);
        }
      }
    } catch {
      // ignore
    }
    add('mission files', 'path', filesDir, false);
  }
  return out;
}

async function readJsonOrNull(p) {
  try {
    return JSON.parse(await readFile(p, 'utf8'));
  } catch {
    return null;
  }
}

async function readMissionGateBlocks(home, slug, id) {
  let text;
  try {
    text = await readFile(join(home, 'gate-blocks.jsonl'), 'utf8');
  } catch {
    return [];
  }
  const out = [];
  for (const raw of text.split('\n')) {
    if (!raw.trim()) continue;
    try {
      const row = JSON.parse(raw);
      if (row && row.slug === slug && row.id === id) out.push(row);
    } catch {
      // skip bad row
    }
  }
  return out;
}

/** missionDetail(slug, id, {home, listItems, now}) -> detail | null (bad name, no file, bad JSON). */
export async function missionDetail(slug, id, { home = pipelineHome(), listItems, now = Date.now } = {}) {
  if (!SAFE_NAME.test(String(slug)) || !SAFE_NAME.test(String(id)) || String(slug).includes('..') || String(id).includes('..')) return null;
  if (slug === 'files' || slug === 'escalations' || slug === 'proposals' || slug === 'epics' || slug === 'schedules') return null;
  let m;
  try {
    m = JSON.parse(await readFile(join(home, slug, id + '.json'), 'utf8'));
  } catch {
    return null;
  }
  if (!m || typeof m !== 'object' || Array.isArray(m)) return null;
  m.__slug = slug;
  const view = missionView(m);
  const events = (Array.isArray(m.events) ? m.events : [])
    .filter((e) => e && typeof e === 'object')
    .map((e) => ({ at: e.at ?? null, text: String(e.text ?? ''), lane: e.lane ? true : undefined }));
  const lanes = lanesFrom(m.events);
  const li = listItems || (await import('./items.mjs')).listItems;
  const allItems = await li();
  const waits = waitsFrom(allItems, slug, id);
  const items = allItems.filter((it) => it?.mission?.repo_slug === slug && it?.mission?.id === id);
  let filesDir = join(home, 'files', slug, id);
  try {
    if (!(await stat(filesDir)).isDirectory()) filesDir = null;
  } catch {
    filesDir = null;
  }
  const lastEvent = Math.max(...events.map((e) => ms(e.at) ?? 0), 0);
  const to = view.terminal ? lastEvent || now() : now();
  const st = m.stages && typeof m.stages === 'object' ? m.stages : {};
  const [artifacts, specCheck, diffCheck, gateBlocks] = await Promise.all([
    artifactsOf(m, filesDir),
    filesDir ? readJsonOrNull(join(filesDir, 'spec-check.json')) : null,
    filesDir ? readJsonOrNull(join(filesDir, 'diff-check.json')) : null,
    readMissionGateBlocks(home, slug, id),
  ]);
  const quality = {
    review_rounds: typeof st.review?.rounds === 'number' ? st.review.rounds : null,
    greptile: typeof st.pr?.greptile === 'string' && st.pr.greptile ? st.pr.greptile : null,
    precheck_gate: typeof st.precheck?.gate === 'string' && st.precheck.gate ? st.precheck.gate : null,
    ui_review_verdict: typeof st.ui_review?.verdict === 'string' && st.ui_review.verdict ? st.ui_review.verdict : null,
    handoff_risk: typeof st.handoff?.risk === 'string' && st.handoff.risk ? st.handoff.risk : null,
    handoff_score: st.handoff?.score ?? null,
    spec_check: specCheck ? {
      ok: Boolean(specCheck.ok),
      ac_count: Array.isArray(specCheck.ac_ids) ? specCheck.ac_ids.length : 0,
      high_risk_assumptions: Array.isArray(specCheck.high_risk_assumptions) ? specCheck.high_risk_assumptions.length : 0,
      warnings: Array.isArray(specCheck.warnings) ? specCheck.warnings.length : 0,
    } : null,
    diff_check: diffCheck ? {
      ok: Boolean(diffCheck.ok),
      errors: Array.isArray(diffCheck.errors) ? diffCheck.errors.length : 0,
      warnings: Array.isArray(diffCheck.warnings) ? diffCheck.warnings.length : 0,
      stats: diffCheck.stats || null,
    } : null,
    gate_blocks: gateBlocks,
  };
  const git = {
    branch: typeof st.worktree?.branch === 'string' && st.worktree.branch ? st.worktree.branch : null,
    base_branch: typeof m.base_branch === 'string' && m.base_branch ? m.base_branch : null,
    worktree_path: typeof st.worktree?.path === 'string' && st.worktree.path ? st.worktree.path : null,
    repo: typeof m.repo === 'string' && m.repo ? m.repo : null,
  };
  const thread = Array.isArray(m.thread) ? m.thread : [];
  const discussing = Boolean(m.discussing);
  const discuss_terminal = typeof m.discuss?.terminal === 'string' && m.discuss.terminal ? m.discuss.terminal : null;
  return {
    mission: view, events, lanes, waits, items,
    artifacts,
    quality,
    git,
    thread,
    discussing,
    discuss_terminal,
    timeline: layoutTimeline({ lanes, waits, to }),
  };
}

function missionFilePath(home, slug, id) {
  if (!SAFE_NAME.test(String(slug)) || !SAFE_NAME.test(String(id)) || String(slug).includes('..') || String(id).includes('..')) return null;
  if (slug === 'files' || slug === 'escalations' || slug === 'proposals' || slug === 'epics' || slug === 'schedules') return null;
  return join(home, slug, id + '.json');
}

async function atomicWriteJson(p, data) {
  const tmp = p + '.tmp-' + process.pid + '-' + randomBytes(4).toString('hex');
  await writeFile(tmp, JSON.stringify(data, null, 2));
  try {
    await rename(tmp, p);
  } catch (err) {
    await unlink(tmp).catch(() => {});
    throw err;
  }
}

async function mutateMissionFile(slug, id, fn, { home = pipelineHome() } = {}) {
  const p = missionFilePath(home, slug, id);
  if (!p) return null;
  let m;
  try {
    m = JSON.parse(await readFile(p, 'utf8'));
  } catch {
    return null;
  }
  if (!m || typeof m !== 'object' || Array.isArray(m)) return null;
  const next = fn(m);
  if (!next) return null;
  await atomicWriteJson(p, next);
  return next;
}

/** Append a user message to a mission's thread and mark it discussing. */
export async function appendMissionMessage(slug, id, text, { home = pipelineHome(), mode = 'ask' } = {}) {
  const clean = String(text ?? '').trim();
  if (!clean) return { ok: false, reason: 'empty_text' };
  const normMode = mode === 'instruct' ? 'instruct' : 'ask';
  const at = new Date().toISOString();
  const msg = {
    id: 'msg-' + randomBytes(3).toString('hex'),
    role: 'user',
    mode: normMode,
    text: clean,
    at,
    status: 'pending',
  };
  let found = false;
  let terminal = false;
  const updated = await mutateMissionFile(slug, id, (m) => {
    found = true;
    if (m.stage === 'done' || m.stage === 'aborted') {
      terminal = true;
      return null;
    }
    if (!Array.isArray(m.thread)) m.thread = [];
    m.thread.push(msg);
    m.discussing = true;
    m.updated = at;
    return m;
  }, { home });
  if (!found) return { ok: false, reason: 'not_found' };
  if (terminal) return { ok: false, reason: 'mission_terminal' };
  return { ok: true, mission: updated, message: msg };
}

/** Record delivery outcome for a user message in mission.thread. */
export async function recordMissionMessageDelivery(slug, id, msgId, { home = pipelineHome(), ok, message_id = null, error = null, sender_handle = null } = {}) {
  return mutateMissionFile(slug, id, (m) => {
    const thread = Array.isArray(m.thread) ? m.thread : [];
    const msg = thread.find((x) => x && x.id === msgId);
    if (!msg) return null;
    msg.status = ok ? 'sent' : 'failed';
    if (ok) {
      msg.message_id = message_id || null;
      if (sender_handle) msg.sender_handle = sender_handle;
      delete msg.error;
    } else {
      msg.error = error || 'delivery failed';
      m.discussing = false;
    }
    m.updated = new Date().toISOString();
    return m;
  }, { home });
}

/** Append an agent (or user) reply directly to mission.thread. Deduplicates by message_id when provided. */
export async function appendMissionThreadReply(slug, id, { home = pipelineHome(), role = 'agent', text, message_id = null, in_reply_to = null } = {}) {
  const clean = String(text ?? '').trim();
  if (!clean) return null;
  return mutateMissionFile(slug, id, (m) => {
    if (!Array.isArray(m.thread)) m.thread = [];
    if (message_id && m.thread.some((x) => x && x.message_id === message_id)) {
      return m;
    }
    const at = new Date().toISOString();
    const entry = {
      id: 'msg-' + randomBytes(3).toString('hex'),
      role: role === 'user' ? 'user' : 'agent',
      text: clean,
      at,
      status: 'sent',
    };
    if (message_id) entry.message_id = message_id;
    if (in_reply_to) entry.in_reply_to = in_reply_to;
    m.thread.push(entry);
    if (entry.role === 'agent') m.discussing = false;
    m.updated = at;
    return m;
  }, { home });
}

/** Format outside_ask body for a mission-level ask or instruction. */
export function missionMessageBody(slug, id, text, { mode = 'ask', thread = [] } = {}) {
  const clean = String(text ?? '').trim();
  const prior = (Array.isArray(thread) ? thread : [])
    .filter((t) => t && t.text && t.status !== 'failed')
    .slice(-10);
  const priorBlock = prior.length > 1
    ? '\n\nPrior mission thread:\n' + prior.slice(0, -1).map((t) => `${t.role === 'agent' ? 'Agent' : 'User'}: ${t.text}`).join('\n')
    : '';
  if (mode === 'instruct') {
    return `Mission instruction for ${slug}/${id}:${priorBlock}\n\nInstruction:\n${clean}`;
  }
  return `Discuss mission: ${slug}/${id}${priorBlock}\n\nUser question:\n${clean}`;
}
