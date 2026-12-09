// Mission page data for the factory inbox: one mission, its events, agent lanes, waits and timeline layout.
// Contract: inbox/CONTRACT.md "inbox/lib/mission.mjs". Plan: inbox/PLAN-missions.md. Node built-ins only.
import { readFile, stat } from 'node:fs/promises';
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

function artifactsOf(m, filesDir) {
  const out = [];
  const st = m.stages && typeof m.stages === 'object' ? m.stages : {};
  const str = (v) => typeof v === 'string' && v.trim() !== '';
  if (str(st.pr?.url) && /^https?:\/\//.test(st.pr.url)) out.push({ label: 'PR #' + (st.pr.number || ''), kind: 'url', value: st.pr.url });
  const readings = st.read?.readings;
  if (readings && typeof readings === 'object') {
    for (const [k, v] of Object.entries(readings)) if (str(v)) out.push({ label: 'reading ' + k, kind: 'path', value: v });
  }
  for (const [label, v] of [['spec', st.spec?.path], ['plan', st.plan?.path], ['worktree', st.worktree?.path]]) {
    if (str(v)) out.push({ label, kind: 'path', value: v });
  }
  if (filesDir) out.push({ label: 'mission files', kind: 'path', value: filesDir });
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
  return {
    mission: view, events, lanes, waits, items,
    artifacts: artifactsOf(m, filesDir),
    timeline: layoutTimeline({ lanes, waits, to }),
  };
}
