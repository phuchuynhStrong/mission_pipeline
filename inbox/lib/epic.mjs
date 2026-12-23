// Epic data for the factory inbox (design docs/superpowers/specs/2026-12-10-epic-missions-design.md, 6.8).
// Contract: inbox/CONTRACT.md "inbox/lib/epic.mjs". Node built-ins only.
import { readdir, readFile, stat } from 'node:fs/promises';
import { join } from 'node:path';
import { pipelineHome, missionView, RECENT_MS } from './overview.mjs';

const SAFE_NAME = /^[A-Za-z0-9][A-Za-z0-9_.-]*$/; // same rule as mission.mjs
const CLOSED = ['done', 'aborted'];

async function readJson(p) {
  try {
    const v = JSON.parse(await readFile(p, 'utf8'));
    return v && typeof v === 'object' && !Array.isArray(v) ? v : null;
  } catch {
    return null; // missing, unreadable or half-written: skip it
  }
}

const safe = (s) => SAFE_NAME.test(String(s)) && !String(s).includes('..');

/** readEpics(home, nowMs) -> raw epic records: open ones, plus done/aborted ones updated within RECENT_MS. */
export async function readEpics(home, nowMs) {
  const base = join(home, 'epics');
  let slugs;
  try {
    slugs = (await readdir(base, { withFileTypes: true })).filter((d) => d.isDirectory() && safe(d.name)).map((d) => d.name).sort();
  } catch {
    return [];
  }
  const out = [];
  for (const slug of slugs) {
    let names;
    try {
      names = (await readdir(join(base, slug))).filter((n) => n.endsWith('.json')).sort();
    } catch {
      continue;
    }
    for (const name of names) {
      const e = await readJson(join(base, slug, name));
      if (!e || !Array.isArray(e.children)) continue;
      if (CLOSED.includes(e.status)) {
        const u = typeof e.updated === 'string' ? Date.parse(e.updated) : NaN;
        if (Number.isNaN(u) || nowMs - u > RECENT_MS) continue;
      }
      e.__slug = slug;
      out.push(e);
    }
  }
  return out;
}

/** epicView(e, missionViews) -> the epic as the page shows it; children in the epic's order. */
export function epicView(e, missionViews) {
  const slug = e.repo_slug || e.__slug;
  const children = e.children.map((id) => {
    const m = missionViews.find((x) => x.repo_slug === slug && x.id === id && x.epic === e.id);
    return m
      ? { id, ticket: m.ticket, title: m.title, stage: m.stage, merged: m.merged === true, waits_for: m.waits_for || [], waiting: m.waiting, terminal: m.terminal }
      : { id, ticket: null, title: null, stage: null, merged: false, waits_for: [], waiting: false, terminal: false };
  });
  return {
    repo_slug: slug,
    id: e.id,
    ticket: e.ticket || null,
    title: e.title || null,
    status: e.status || null,
    children,
    merged: children.filter((c) => c.merged).length,
    waits: children.filter((c) => c.stage === 'queue' && c.waits_for.length > 0).length,
    updated: e.updated || null,
    terminal: CLOSED.includes(e.status),
    autopilot: e.autopilot === true,
    live_cases: e.flow?.live_cases === true,
  };
}

/** wavesOf(children) -> {id: wave}; wave = 1 + the longest chain of waits_for inside the epic. Unknown ids are ignored; a loop stops at children.length. */
export function wavesOf(children) {
  const by = new Map(children.map((c) => [c.id, c.waits_for || []]));
  const memo = new Map();
  const cap = children.length;
  function wave(id, depth) {
    if (memo.has(id)) return memo.get(id);
    if (depth > cap) return cap;
    let w = 1;
    for (const x of by.get(id) || []) if (by.has(x) && x !== id) w = Math.max(w, 1 + wave(x, depth + 1));
    w = Math.min(w, cap || 1);
    memo.set(id, w);
    return w;
  }
  const out = {};
  for (const c of children) out[c.id] = wave(c.id, 0);
  return out;
}

/** epicDetail(slug, id, {home}) -> null | {epic, events, order:{ready, waits:[{from,to,why}]}, waves, artifacts}. */
export async function epicDetail(slug, id, { home = pipelineHome() } = {}) {
  if (!safe(slug) || !safe(id)) return null;
  const e = await readJson(join(home, 'epics', slug, id + '.json'));
  if (!e || !Array.isArray(e.children)) return null;
  e.__slug = slug;
  const views = [];
  for (const c of e.children) {
    if (!safe(c)) continue;
    const m = await readJson(join(home, slug, c + '.json'));
    if (m) views.push(missionView({ ...m, __slug: slug }));
  }
  const view = epicView(e, views);
  const filesDir = join(home, 'files', slug, id);
  const order = await readJson(join(filesDir, 'order.json'));
  const waits = [];
  for (const c of view.children) {
    for (const to of c.waits_for) {
      const why = order && order[c.id] && typeof order[c.id].why === 'string' ? order[c.id].why : '';
      waits.push({ from: c.id, to, why });
    }
  }
  const artifacts = [];
  for (const [label, name, fmt] of [['chunks data', 'chunks.json', 'text'], ['order page', 'order.html', 'html'], ['order data', 'order.json', 'text']]) {
    try {
      if ((await stat(join(filesDir, name))).isFile()) {
        artifacts.push({ label, kind: 'path', value: join(filesDir, name), previewable: true, format: fmt });
      }
    } catch {
      // not written yet
    }
  }
  try {
    if ((await stat(filesDir)).isDirectory()) artifacts.push({ label: 'epic files', kind: 'path', value: filesDir });
  } catch {
    // no files yet
  }
  const events = (Array.isArray(e.events) ? e.events : [])
    .filter((x) => x && typeof x === 'object')
    .map((x) => ({ at: x.at ?? null, text: String(x.text ?? '') }));
  return {
    epic: view,
    events,
    order: { ready: e.status === 'building' || e.status === 'done', waits },
    waves: wavesOf(view.children),
    artifacts,
  };
}
