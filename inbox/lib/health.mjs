// Phase 2 data for the factory inbox: metrics log, factory health numbers, eval scores, proposals.
// Contract: inbox/CONTRACT.md "inbox/lib/health.mjs". Plan: inbox/PLAN-phase2.md. Node built-ins only.
import { appendFile, open, readdir, readFile, rename, stat, unlink, writeFile } from 'node:fs/promises';
import { homedir } from 'node:os';
import { join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { randomBytes } from 'node:crypto';
import { pipelineHome } from './overview.mjs';

export const WINDOW_DAYS = 30;
export const ENOUGH_LINES = 20; // trends mean something after about 20 lines (decisions.md)
const DAY = 24 * 60 * 60 * 1000;

// Same table as scripts/state.py METRIC_FIELDS.
export const METRIC_FIELDS = {
  'risk.agent': ['Low', 'Medium', 'High', null],
  'risk.phuc': ['Low', 'Medium', 'High', null],
  'validate.result': ['clear', 'paused', null],
  'validate.phuc_verdict': ['right', 'wrong', null],
  reverted: 'object',
  tokens: 'int',
  'precheck.qa_escapes': 'int',
};

export function evalsDir() {
  return process.env.EVALS_DIR || join(homedir(), 'brain', 'evals');
}

export function checkMetricValue(field, value) {
  if (!Object.hasOwn(METRIC_FIELDS, field)) return false;
  const rule = METRIC_FIELDS[field];
  if (rule === 'object') {
    return value === null || (typeof value === 'object' && !Array.isArray(value) && Object.hasOwn(value, 'at') && Object.keys(value).every((k) => ['at', 'sha', 'note'].includes(k)));
  }
  if (rule === 'int') return value === null || (Number.isInteger(value) && value >= 0);
  return rule.includes(value);
}

function setPath(obj, dotted, value) {
  const keys = dotted.split('.');
  let node = obj;
  for (const k of keys.slice(0, -1)) {
    if (!node[k] || typeof node[k] !== 'object') node[k] = {};
    node = node[k];
  }
  node[keys.at(-1)] = value;
}

/** Folded metric lines, oldest first. Bad rows and unknown fields are skipped (as state.py read_metrics). */
export async function readMetrics(home = pipelineHome()) {
  let text;
  try {
    text = await readFile(join(home, 'metrics.jsonl'), 'utf8');
  } catch {
    return [];
  }
  const byId = new Map();
  for (const raw of text.split('\n')) {
    if (!raw.trim()) continue;
    let e;
    try {
      e = JSON.parse(raw);
    } catch {
      continue;
    }
    if (!e || typeof e !== 'object' || Array.isArray(e)) continue;
    if (typeof e.id !== 'string' || !e.id) continue; // same rule as state.py read_metrics
    if (e.kind === 'line') byId.set(e.id, e);
    else if (e.kind === 'set' && byId.has(e.id) && typeof e.field === 'string' && Object.hasOwn(METRIC_FIELDS, e.field)) setPath(byId.get(e.id), e.field, e.value ?? null);
  }
  return [...byId.values()];
}

/** Append one 'set' row. Throws {code:'NOT_FOUND'|'BAD_VALUE'}. */
export async function setMetric(home, id, field, value) {
  const lines = await readMetrics(home);
  if (!lines.some((l) => l.id === id)) throw Object.assign(new Error('no metric line ' + id), { code: 'NOT_FOUND' });
  if (!checkMetricValue(field, value)) throw Object.assign(new Error(field + ' cannot be ' + JSON.stringify(value)), { code: 'BAD_VALUE' });
  await appendFile(join(home, 'metrics.jsonl'), JSON.stringify({ kind: 'set', id, at: new Date().toISOString(), field, value }) + '\n');
  return (await readMetrics(home)).find((l) => l.id === id);
}

const t = (iso) => {
  const v = typeof iso === 'string' ? Date.parse(iso) : NaN;
  return Number.isNaN(v) ? null : v;
};
const num = (v) => (typeof v === 'number' && Number.isFinite(v) ? v : null);
function median(xs) {
  if (!xs.length) return null;
  const s = [...xs].sort((a, b) => a - b);
  const m = Math.floor(s.length / 2);
  return s.length % 2 ? s[m] : (s[m - 1] + s[m]) / 2;
}
const round1 = (v) => (v === null ? null : Math.round(v * 10) / 10);
// "N/M" text; a bare number is read as N/5 (state.py greptile_text writes it that way).
const greptileScore = (g) => {
  const s = String(g ?? '').trim();
  const m = /^(\d+)\s*\/\s*(\d+)$/.exec(s) || (/^\d+$/.test(s) ? [s, s, '5'] : null);
  return m && Number(m[2]) > 0 ? Number(m[1]) / Number(m[2]) : null;
};
const RISK_RANK = { Low: 1, Medium: 2, High: 3 };

/** Why a line counts as a failure or a disagreement: [{station, cause}] (empty when fine). */
export function failuresOf(l) {
  const out = [];
  const ra = l.risk?.agent ?? null;
  const rp = l.risk?.phuc ?? null;
  if (ra && rp && ra !== rp) {
    out.push({ station: 'risk gate', cause: RISK_RANK[ra] < RISK_RANK[rp] ? 'agent level lower than Phuc' : 'agent level higher than Phuc', detail: 'agent ' + ra + ', Phuc ' + rp });
  }
  if (l.reverted) out.push({ station: 'merge', cause: 'reverted after merge' });
  if (l.validate?.phuc_verdict === 'wrong') {
    const r = l.validate.result;
    out.push({ station: 'validate', cause: r === 'paused' ? 'paused a clear ticket' : r === 'clear' ? 'missed an unclear ticket' : 'verdict wrong, no result recorded' });
  }
  if ((num(l.review_fix_rounds) ?? 0) >= 2) out.push({ station: 'review', cause: '2 or more fix rounds' });
  const pg = typeof l.precheck_gate === 'string' ? l.precheck_gate : null;
  if (pg && !['GREEN', 'skipped'].includes(pg)) out.push({ station: 'precheck', cause: 'gate ' + pg });
  const g = greptileScore(l.greptile);
  if (g !== null && g < 0.8) out.push({ station: 'greptile', cause: 'score below 4/5' });
  return out;
}

/** summarize(lines, nowMs) -> {n, total, enough, window_days, strip:[...], failures:[...]} for the last WINDOW_DAYS. */
export function summarize(lines, nowMs = Date.now()) {
  const inWin = lines.filter((l) => {
    const at = t(l.at);
    return at !== null && nowMs - at <= WINDOW_DAYS * DAY;
  }).sort((a, b) => t(a.at) - t(b.at));
  const vals = (f) => inWin.map(f).filter((v) => v !== null);
  const openH = vals((l) => (num(l.pr_open_to_merge_min) === null ? null : l.pr_open_to_merge_min / 60));
  const both = inWin.filter((l) => l.risk?.agent && l.risk?.phuc);
  const agree = both.filter((l) => l.risk.agent === l.risk.phuc).length;
  const reverted = inWin.filter((l) => l.reverted).length;
  const fixes = vals((l) => num(l.review_fix_rounds));
  const agentMin = vals((l) => (num(l.agent_minutes) > 0 ? l.agent_minutes : null));
  const tokens = vals((l) => num(l.tokens));
  const paused = inWin.filter((l) => l.validate?.result === 'paused');
  const pausedRight = paused.filter((l) => l.validate?.phuc_verdict === 'right').length;
  const pausedWrong = paused.filter((l) => l.validate?.phuc_verdict === 'wrong').length;
  const firstPass = inWin.filter((l) => (num(l.review_fix_rounds) ?? 0) === 0 && !l.reverted &&
    (!l.precheck_gate || ['GREEN', 'skipped'].includes(l.precheck_gate))).length;
  const strip = [
    { key: 'open_to_merge', label: 'PR open → merge', value: round1(median(openH)), unit: 'h', detail: 'median of ' + openH.length, series: openH.map(round1) },
    { key: 'first_pass', label: 'First-pass yield', value: inWin.length ? Math.round((firstPass / inWin.length) * 100) : null, unit: '%',
      detail: inWin.length ? firstPass + ' of ' + inWin.length + ' clean merges' : 'no merges yet',
      series: inWin.map((l) => ((num(l.review_fix_rounds) ?? 0) === 0 && !l.reverted ? 1 : 0)) },
    { key: 'risk_agreement', label: 'Risk agreement', value: both.length ? Math.round((agree / both.length) * 100) : null, unit: '%',
      detail: both.length ? 'agent vs Phuc, ' + agree + '/' + both.length : 'no risk levels yet', series: both.map((l) => (l.risk.agent === l.risk.phuc ? 1 : 0)) },
    { key: 'revert_rate', label: 'Revert rate', value: inWin.length ? Math.round((reverted / inWin.length) * 100) : null, unit: '%',
      detail: reverted + ' of ' + inWin.length + ' merges', series: inWin.map((l) => (l.reverted ? 1 : 0)) },
    { key: 'fix_rounds', label: 'Review fix rounds', value: fixes.length ? round1(fixes.reduce((a, b) => a + b, 0) / fixes.length) : null, unit: '',
      detail: 'mean per mission', series: fixes },
    tokens.length
      ? { key: 'tokens', label: 'Tokens / mission', value: Math.round(median(tokens)), unit: '', detail: 'median of ' + tokens.length, series: tokens }
      : { key: 'agent_minutes', label: 'Agent minutes / mission', value: round1(median(agentMin)), unit: 'm', detail: 'median of ' + agentMin.length + ' (from lanes)', series: agentMin.map(round1) },
    { key: 'validate_pauses', label: 'Validate pauses', value: paused.length || null, unit: '',
      detail: paused.length ? pausedRight + ' right, ' + pausedWrong + ' wrong, ' + (paused.length - pausedRight - pausedWrong) + ' not graded' : 'no validate station yet', series: [] },
  ];
  const groups = new Map();
  for (const l of inWin) {
    for (const f of failuresOf(l)) {
      const k = f.station + '|' + f.cause;
      const g = groups.get(k) || { station: f.station, cause: f.cause, count: 0, line_ids: [], last: null };
      g.count += 1;
      g.line_ids.push(l.id);
      g.last = { line_id: l.id, ticket: l.mission?.ticket ?? null, mission: l.mission ?? null, at: l.at, detail: f.detail ?? null };
      groups.set(k, g);
    }
  }
  const failures = [...groups.values()].sort((a, b) => b.count - a.count || (t(b.last.at) ?? 0) - (t(a.last.at) ?? 0));
  return { n: inWin.length, total: lines.length, enough: inWin.length >= ENOUGH_LINES, window_days: WINDOW_DAYS, strip, failures };
}

/** Eval scores: every <dir>/<eval>/results/*.md; the score of a run is its last "X/Y = N%" line. */
export async function readEvals(dir = evalsDir()) {
  let names;
  try {
    names = (await readdir(dir, { withFileTypes: true })).filter((d) => d.isDirectory()).map((d) => d.name).sort();
  } catch {
    return [];
  }
  const out = [];
  for (const name of names) {
    let files;
    try {
      files = (await readdir(join(dir, name, 'results'))).filter((f) => f.endsWith('.md')).sort();
    } catch {
      continue;
    }
    const runs = [];
    for (const f of files) {
      let text;
      try {
        text = await readFile(join(dir, name, 'results', f), 'utf8');
      } catch {
        continue;
      }
      const all = [...text.matchAll(/(\d+)\s*\/\s*(\d+)\s*=\s*(\d+(?:\.\d+)?)%/g)];
      if (!all.length) continue;
      const m = all.at(-1);
      runs.push({ run: f.replace(/\.md$/, ''), passed: Number(m[1]), total: Number(m[2]), pct: Number(m[3]) });
    }
    // Sort by run name without ".md" ("2026-12-09" < "2026-12-09-r2" < "2026-12-16"), newest first.
    runs.sort((a, b) => (a.run < b.run ? 1 : a.run > b.run ? -1 : 0));
    if (runs.length) out.push({ name, runs });
  }
  return out;
}

const SAFE = /^[A-Za-z0-9][A-Za-z0-9_.-]*$/;

export async function listProposals(home = pipelineHome()) {
  const d = join(home, 'proposals');
  let files;
  try {
    files = (await readdir(d)).filter((f) => f.endsWith('.json')).sort().reverse();
  } catch {
    return [];
  }
  const out = [];
  for (const f of files) {
    try {
      const p = JSON.parse(await readFile(join(d, f), 'utf8'));
      if (p && typeof p === 'object' && !Array.isArray(p) && p.id) out.push(p);
    } catch {
      // half-written or bad file: skip
    }
  }
  return out;
}

const LOCK_STALE_MS = 30_000; // same rule as state.py lock_item / items.mjs

// <id>.lock with O_EXCL, shared with state.py lock_item. Returns the lock path or null after ~3 s.
async function lockFile(p) {
  const lock = p.replace(/\.json$/, '.lock');
  for (let i = 0; i < 30; i++) {
    try {
      await (await open(lock, 'wx')).close();
      return lock;
    } catch (err) {
      if (err?.code !== 'EEXIST') throw err;
      try {
        if (Date.now() - (await stat(lock)).mtimeMs > LOCK_STALE_MS) {
          await unlink(lock).catch(() => {});
          continue;
        }
      } catch {
        continue; // released between the open and the stat
      }
      await new Promise((r) => setTimeout(r, 100));
    }
  }
  return null;
}

/** decideProposal -> proposal. Throws {code:'NOT_FOUND'|'NOT_DECIDABLE'|'BAD_VALUE'|'LOCKED'}. */
export async function decideProposal(home, id, decision, note = null) {
  if (!['approved', 'rejected'].includes(decision)) throw Object.assign(new Error('decision must be approved or rejected'), { code: 'BAD_VALUE' });
  if (!SAFE.test(String(id)) || String(id).includes('..')) throw Object.assign(new Error('not found'), { code: 'NOT_FOUND' });
  const p = join(home, 'proposals', id + '.json');
  try {
    await stat(p);
  } catch {
    throw Object.assign(new Error('not found'), { code: 'NOT_FOUND' });
  }
  const lock = await lockFile(p);
  if (!lock) throw Object.assign(new Error('proposal is locked'), { code: 'LOCKED' });
  try {
    let prop;
    try {
      prop = JSON.parse(await readFile(p, 'utf8'));
    } catch {
      prop = null;
    }
    if (!prop || typeof prop !== 'object' || Array.isArray(prop)) throw Object.assign(new Error('not found'), { code: 'NOT_FOUND' });
    if (prop.status !== 'needs_review') throw Object.assign(new Error('already ' + prop.status), { code: 'NOT_DECIDABLE', proposal: prop });
    const at = new Date().toISOString();
    prop.status = decision;
    prop.updated = at;
    prop.decision = { at, note: typeof note === 'string' && note.trim() ? note.trim() : null };
    const tmp = p + '.tmp-' + process.pid + '-' + randomBytes(3).toString('hex');
    await writeFile(tmp, JSON.stringify(prop, null, 2));
    await rename(tmp, p);
    return prop;
  } finally {
    await unlink(lock).catch(() => {});
  }
}

export function defaultSelfRepo() {
  if (process.env.MISSION_PIPELINE_REPO && process.env.MISSION_PIPELINE_REPO.trim()) {
    return process.env.MISSION_PIPELINE_REPO.trim();
  }
  return resolve(fileURLToPath(new URL('../..', import.meta.url)));
}

/** Compose a self-mission prompt for an approved factory improvement proposal. */
export function buildProposalMissionPrompt(prop) {
  const lines = [
    `Apply approved factory improvement proposal ${prop.id}: ${prop.title || '(untitled)'}`,
  ];
  if (prop.why) lines.push('', 'Why:', String(prop.why));
  if (prop.target) lines.push('', `Target file: ${prop.target}`);
  if (prop.diff_path) lines.push(`Proposed diff: ${prop.diff_path}`);
  if (prop.draft_eval_path) lines.push(`Draft eval fixture: ${prop.draft_eval_path}`);
  if (Array.isArray(prop.evidence) && prop.evidence.length) {
    lines.push(`Evidence metric lines: ${prop.evidence.join(', ')}`);
  }
  if (prop.decision?.note) lines.push('', `Reviewer note: ${prop.decision.note}`);
  lines.push('', 'Verify with the existing test suite and open a PR for human review.');
  return lines.join('\n');
}

/** Record mission dispatch metadata on a proposal. Throws {code:'NOT_FOUND'|'LOCKED'}. */
export async function recordProposalDispatch(home, id, dispatch) {
  if (!SAFE.test(String(id)) || String(id).includes('..')) throw Object.assign(new Error('not found'), { code: 'NOT_FOUND' });
  const p = join(home, 'proposals', id + '.json');
  try {
    await stat(p);
  } catch {
    throw Object.assign(new Error('not found'), { code: 'NOT_FOUND' });
  }
  const lock = await lockFile(p);
  if (!lock) throw Object.assign(new Error('proposal is locked'), { code: 'LOCKED' });
  try {
    let prop;
    try {
      prop = JSON.parse(await readFile(p, 'utf8'));
    } catch {
      prop = null;
    }
    if (!prop || typeof prop !== 'object' || Array.isArray(prop)) throw Object.assign(new Error('not found'), { code: 'NOT_FOUND' });
    const at = new Date().toISOString();
    prop.updated = at;
    prop.dispatch = {
      at,
      ok: Boolean(dispatch?.ok),
      repo: dispatch?.repo || null,
      mode: dispatch?.mode || null,
      message_id: dispatch?.message_id || null,
      error: dispatch?.error || null,
    };
    const tmp = p + '.tmp-' + process.pid + '-' + randomBytes(3).toString('hex');
    await writeFile(tmp, JSON.stringify(prop, null, 2));
    await rename(tmp, p);
    return prop;
  } finally {
    await unlink(lock).catch(() => {});
  }
}

/** Every readable row of gate-blocks.jsonl, oldest first ([] when there is no file). */
async function gateBlockRows(home) {
  let text;
  try {
    text = await readFile(join(home, 'gate-blocks.jsonl'), 'utf8');
  } catch {
    return [];
  }
  const rows = [];
  for (const raw of text.split('\n')) {
    if (!raw.trim()) continue;
    try {
      const r = JSON.parse(raw);
      if (r && typeof r === 'object' && !Array.isArray(r)) rows.push(r);
    } catch {
      // skip bad row
    }
  }
  return rows;
}

/**
 * Metric lines written before `gate_blocks` existed always say review_fix_rounds 0. Count their rounds
 * from gate-blocks.jsonl on read, so the health numbers are right without a change to the log.
 */
export function withGateBlocks(lines, rows) {
  const by = new Map();
  for (const r of rows) {
    if (typeof r.gate !== 'string' || !r.gate) continue;
    const k = r.slug + '/' + r.id;
    const c = by.get(k) || {};
    c[r.gate] = (c[r.gate] || 0) + 1;
    by.set(k, c);
  }
  return lines.map((l) => {
    const c = l.gate_blocks ? null : by.get(l.mission?.repo_slug + '/' + l.mission?.id);
    return c ? { ...l, gate_blocks: c, review_fix_rounds: Math.max(num(l.review_fix_rounds) ?? 0, c.review || 0) } : l;
  });
}

/** Read gate-blocks.jsonl in the 30-day window -> {total, by_gate:[{gate,count}], recent:[...]} */
export async function readGateBlocks(home = pipelineHome(), nowMs = Date.now()) {
  const rows = (await gateBlockRows(home)).filter((r) => {
    const at = t(r.at);
    return at === null || nowMs - at <= WINDOW_DAYS * DAY;
  });
  const counts = new Map();
  for (const r of rows) {
    const g = typeof r.gate === 'string' && r.gate ? r.gate : 'unknown';
    counts.set(g, (counts.get(g) || 0) + 1);
  }
  const by_gate = [...counts.entries()].map(([gate, count]) => ({ gate, count })).sort((a, b) => b.count - a.count || a.gate.localeCompare(b.gate));
  const recent = [...rows].reverse().slice(0, 12);
  return { total: rows.length, by_gate, recent };
}

// ---------- precheck A/B: autogate vs wb-ai-check (same numbers as state.py precheck_method_summary) ----------
export const PRECHECK_METHODS = ['autogate', 'wb-ai-check'];
export const PRECHECK_SURFACES = ['field', 'web', 'both'];
export const PRECHECK_KINDS = ['bug', 'feature'];
const PRECHECK_PHASES = ['setup_build', 'unit_tdd', 'e2e_walk', 'report'];
const nonNeg = (v) => (num(v) !== null && v >= 0 ? v : null);
const pcOf = (l) => (l.precheck && typeof l.precheck === 'object' && !Array.isArray(l.precheck) ? l.precheck : {});
const gateWord = (l) => (typeof l.precheck_gate === 'string' ? l.precheck_gate.trim().toLowerCase() : '');

/** One method's numbers over its lines. Rates are whole percents (null with no runs). */
export function methodSummary(lines) {
  const pcs = lines.map(pcOf);
  const vals = (k) => pcs.map((p) => nonNeg(p[k])).filter((v) => v !== null);
  const sum = (xs) => xs.reduce((a, b) => a + b, 0);
  const n = lines.length;
  const gates = lines.map(gateWord);
  const rate = (ok) => (n ? Math.round((gates.filter(ok).length / n) * 100) : null);
  const bugs = vals('bugs_found');
  const timed = pcs.filter((p) => nonNeg(p.duration_sec));
  const hours = sum(timed.map((p) => p.duration_sec)) / 3600;
  const esc = vals('qa_escapes');
  const phase = {};
  for (const ph of PRECHECK_PHASES) {
    phase[ph] = round1(median(pcs.map((p) => (p.phase_sec && typeof p.phase_sec === 'object' ? nonNeg(p.phase_sec[ph]) : null)).filter((v) => v !== null)));
  }
  return {
    runs: n,
    median_duration_sec: round1(median(vals('duration_sec'))),
    median_phase_sec: phase,
    bugs_found: sum(bugs),
    avg_bugs_per_run: bugs.length ? round1(sum(bugs) / bugs.length) : null,
    ui_defects_found: sum(vals('ui_defects_found')),
    false_positives: sum(vals('false_positives')),
    qa_escapes: esc.length ? sum(esc) : null,
    median_coverage_pct: round1(median(vals('expecteds_covered_pct'))),
    green_rate: rate((g) => g === 'green' || g === 'skipped'),
    red_rate: rate((g) => g === 'red'),
    blocked_rate: rate((g) => g === 'blocked'),
    // SKILL.md 8b: every gate word but GREEN / SKIPPED stops the mission for the user
    human_interrupt_rate: rate((g) => g !== 'green' && g !== 'skipped'),
    bugs_per_hour: hours > 0 ? round1(sum(timed.map((p) => nonNeg(p.bugs_found) ?? 0)) / hours) : null,
  };
}

const byMethod = (lines) => Object.fromEntries(PRECHECK_METHODS.map((m) => [m, methodSummary(lines.filter((l) => l.precheck_method === m))]));

/**
 * precheckAbSummary(lines) -> {methods, by_surface, by_kind, by_filter, rows}. Every metric line with a
 * precheck_method of autogate or wb-ai-check counts (all time: the A/B test is slow to fill).
 * by_filter["<surface|all>|<kind|all>"] serves the page's two filter pill rows.
 */
export function precheckAbSummary(lines) {
  const runs = lines.filter((l) => PRECHECK_METHODS.includes(l.precheck_method));
  const by_surface = Object.fromEntries(PRECHECK_SURFACES.map((s) => [s, byMethod(runs.filter((l) => pcOf(l).surface === s))]));
  const by_kind = Object.fromEntries(PRECHECK_KINDS.map((k) => [k, byMethod(runs.filter((l) => pcOf(l).kind === k))]));
  const by_filter = {};
  for (const s of ['all', ...PRECHECK_SURFACES]) {
    for (const k of ['all', ...PRECHECK_KINDS]) {
      by_filter[s + '|' + k] = byMethod(runs.filter((l) => (s === 'all' || pcOf(l).surface === s) && (k === 'all' || pcOf(l).kind === k)));
    }
  }
  const rows = runs.map((l) => {
    const p = pcOf(l);
    return {
      id: l.id, at: l.at ?? null, mission: l.mission ?? null, method: l.precheck_method, gate: l.precheck_gate ?? null,
      surface: p.surface ?? null, kind: p.kind ?? null, duration_sec: nonNeg(p.duration_sec), bugs_found: nonNeg(p.bugs_found),
      ui_defects_found: nonNeg(p.ui_defects_found), false_positives: nonNeg(p.false_positives), qa_escapes: nonNeg(p.qa_escapes),
      expecteds_covered_pct: nonNeg(p.expecteds_covered_pct),
    };
  });
  return { methods: by_filter['all|all'], by_surface, by_kind, by_filter, rows };
}

// ---------- later fixes: did somebody have to fix the lines of a merged mission? ----------
const isObject = (v) => Boolean(v) && typeof v === 'object' && !Array.isArray(v);

/** later-fixes.json (written by mission_ops.py later-fixes), or null when it is missing or broken. */
export async function readLaterFixes(home = pipelineHome()) {
  try {
    const doc = JSON.parse(await readFile(join(home, 'later-fixes.json'), 'utf8'));
    return isObject(doc) ? doc : null;
  } catch {
    return null;
  }
}

export const ENOUGH_CLOSED = 10;

/**
 * Same numbers as scripts/later_fixes.py summary(). pct = share of the complete missions with a later fix, null below
 * ENOUGH_CLOSED complete missions (0 of 1 is not a perfect result); detail = the text of the tile. A commit that the owner marked as not a defect is left out. rows = the missions with a fix, newest merge first.
 */
export function laterFixesSummary(lines, doc) {
  const byId = new Map(lines.map((l) => [l.id, l]));
  const skip = new Set(Array.isArray(doc?.not_a_defect) ? doc.not_a_defect : []);
  const all = Object.entries(isObject(doc?.lines) ? doc.lines : {}).filter(([, e]) => isObject(e) && Array.isArray(e.fixes)).map(([line_id, e]) => {
    const l = byId.get(line_id);
    const repo = /^(https:\/\/github\.com\/[^/]+\/[^/]+)\/pull\/\d+/.exec(l?.pr?.url ?? '')?.[1];
    const fixes = e.fixes.filter((f) => isObject(f) && typeof f.sha === 'string' && !skip.has(f.sha))
      .map((f) => ({ ...f, url: repo ? repo + '/commit/' + f.sha : null }));
    return { line_id, mission: l?.mission ?? null, merged_at: l?.merged_at ?? e.merged_at ?? null, days: e.days, complete: e.complete === true, error: e.error || null, fixes };
  });
  const known = all.filter((r) => !r.error);
  const closed = known.filter((r) => r.complete);
  const with_fix = closed.filter((r) => r.fixes.length).length;
  const enough = closed.length >= ENOUGH_CLOSED;
  const open = known.length - closed.length;
  const unreadable = all.length - known.length;
  const detail = !doc?.updated ? 'not counted yet' : [
    enough ? with_fix + ' of ' + closed.length : 'too few closed windows (' + closed.length + ' of ' + ENOUGH_CLOSED + ')',
    open + (open === 1 ? ' window open' : ' windows open'),
    ...(unreadable ? [unreadable + ' not readable'] : []),
  ].join(' · ');
  return {
    complete: closed.length, with_fix, open, unreadable, detail,
    pct: enough ? Math.round((with_fix / closed.length) * 100) : null,
    days: num(known.at(-1)?.days), updated: doc?.updated ?? null,
    rows: known.filter((r) => r.fixes.length).sort((a, b) => (t(b.merged_at) ?? 0) - (t(a.merged_at) ?? 0))
      .map(({ line_id, mission, complete, fixes }) => ({ line_id, mission, complete, fixes })),
  };
}

/** health({home, evals, now}) -> {lines (newest first), summary, evals, gate_blocks, precheck_ab, later_fixes} */
export async function health({ home = pipelineHome(), evals = evalsDir(), now = Date.now } = {}) {
  const nowMs = now();
  const lines = withGateBlocks(await readMetrics(home), await gateBlockRows(home));
  const [ev, gate_blocks, later] = await Promise.all([readEvals(evals), readGateBlocks(home, nowMs), readLaterFixes(home)]);
  return { lines: [...lines].reverse(), summary: summarize(lines, nowMs), evals: ev, gate_blocks, precheck_ab: precheckAbSummary(lines), later_fixes: laterFixesSummary(lines, later) };
}
