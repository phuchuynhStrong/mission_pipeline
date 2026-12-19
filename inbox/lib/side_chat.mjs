// Side chat: discuss an inbox item with a separate, local, read-only agent instead of
// the coordinator. Nothing is sent to the orchestration run, so the coordinator's context
// stays clean. Messages live in `item.side_thread` (never in `item.thread`, so they are not
// included in the final decision body). Node built-ins only.
import fsp from 'node:fs/promises';
import os from 'node:os';
import path from 'node:path';
import { execFileRunner } from './deliver.mjs';
import { getItem, updateItem } from './items.mjs';
import { readProvider, normalizeProvider } from './provider.mjs';

const TIMEOUT_MS = Number(process.env.SIDE_CHAT_TIMEOUT_MS || 10 * 60_000);
const MAX_DETAIL_CHARS = 40_000;
const running = new Set();

function home() {
  return process.env.PIPELINE_HOME || path.join(os.homedir(), '.claude', 'pipeline');
}

function newId() {
  return 'side-' + Math.random().toString(16).slice(2, 8);
}

async function readText(file, max = MAX_DETAIL_CHARS) {
  try {
    const t = await fsp.readFile(file, 'utf8');
    return t.length > max ? t.slice(0, max) + '\n…[truncated]' : t;
  } catch {
    return '';
  }
}

/** Mission worktree, if the mission state file records one; used as the agent's cwd. */
export async function missionCwd(item, h = home()) {
  const m = item?.mission || {};
  if (!m.repo_slug || !m.id) return null;
  try {
    const st = JSON.parse(await fsp.readFile(path.join(h, m.repo_slug, m.id + '.json'), 'utf8'));
    const p = st?.worktree?.path;
    if (typeof p === 'string' && p) {
      await fsp.access(p);
      return p;
    }
  } catch { /* no worktree */ }
  return null;
}

/** Full prompt; used for the first turn, or every turn for CLIs that cannot resume. */
export function sidePrompt(item, userText, { detail = '', history = [] } = {}) {
  const m = item.mission || {};
  const lines = [
    'You are a side advisor helping a human review one pipeline inbox item.',
    'You are NOT the pipeline coordinator. Do not message the coordinator, workers or any orchestration run,',
    'do not run `orca orchestration` commands, and do not edit files, commit or push. Read code and docs only.',
    'Answer the human directly and concisely in Markdown.',
    '',
    `Inbox item: ${item.id}`,
    m.id ? `Mission: ${m.repo_slug ? m.repo_slug + '/' : ''}${m.id} (${m.ticket ?? ''}) ${m.title ?? ''}` : 'Scope: coordinator (no mission)',
    `Station: ${item.station}  Status: ${item.status}`,
    `Question from the pipeline: ${item.question}`,
  ];
  if (item.recommendation) lines.push(`Recommendation: ${typeof item.recommendation === 'string' ? item.recommendation : JSON.stringify(item.recommendation)}`);
  if (item.answer?.text) lines.push(`Human's final answer: ${item.answer.text}`);
  if (item.detail_path) lines.push(`Detail file: ${item.detail_path}`);
  const coord = (Array.isArray(item.thread) ? item.thread : []).filter((t) => t?.text && t.status !== 'failed');
  if (coord.length) {
    lines.push('', 'Discussion with the coordinator so far:');
    for (const t of coord) lines.push(`[${t.role || 'user'}] ${t.text}`);
  }
  if (detail) lines.push('', '--- Detail file content ---', detail, '--- end ---');
  if (history.length) {
    lines.push('', 'Side chat so far:');
    for (const t of history) lines.push(`[${t.role === 'user' ? 'human' : 'you'}] ${t.text}`);
  }
  lines.push('', 'Human: ' + userText);
  return lines.join('\n');
}

/** Build the CLI invocation for a provider. Override with SIDE_CHAT_CMD (prompt is appended). */
export function sideCommand(provider, prompt, { session = null } = {}) {
  if (process.env.SIDE_CHAT_CMD) {
    const [cmd, ...args] = process.env.SIDE_CHAT_CMD.split(/\s+/).filter(Boolean);
    return { cmd, args: [...args, prompt], resumable: false, json: false };
  }
  if (provider === 'codex') {
    return { cmd: 'codex', args: ['exec', '--sandbox', 'read-only', '--skip-git-repo-check', prompt], resumable: false, json: false };
  }
  if (provider === 'antigravity') {
    return { cmd: 'agy', args: ['-p', prompt], resumable: false, json: false };
  }
  const args = ['-p', prompt, '--output-format', 'json', '--permission-mode', 'plan'];
  if (session) args.push('--resume', session);
  return { cmd: 'claude', args, resumable: true, json: true };
}

export function parseOutput(stdout, json) {
  const s = String(stdout || '').trim();
  if (!json) return { text: s, session: null };
  try {
    const o = JSON.parse(s);
    if (o?.is_error) return { text: '', session: o.session_id || null, error: String(o.result || 'agent error') };
    return { text: String(o?.result ?? ''), session: o?.session_id || null };
  } catch {
    return { text: s, session: null };
  }
}

/**
 * Append the user's message and start the side agent in the background.
 * Returns immediately with the updated item; the reply lands in side_thread later.
 */
export async function startSideChat(id, text, { run = execFileRunner, provider: forced = '', onDone = null } = {}) {
  const msg = String(text || '').trim();
  if (!msg) return { ok: false, reason: 'empty_text' };
  const item0 = await getItem(id);
  if (!item0) return { ok: false, reason: 'not_found' };
  // side_busy without a live run means a crashed server left it set; allow a new turn.
  if (running.has(id)) return { ok: false, reason: 'busy', item: item0 };
  let provider = normalizeProvider(forced);
  if (!provider) {
    try { provider = normalizeProvider((await readProvider(home()))?.provider || ''); } catch { /* default */ }
  }
  if (!['claude', 'codex', 'antigravity'].includes(provider)) provider = 'claude';

  const history = Array.isArray(item0.side_thread) ? item0.side_thread.filter((t) => t?.text && !t.error) : [];
  const userMsg = { id: newId(), role: 'user', text: msg, at: new Date().toISOString() };
  const item = await updateItem(id, (it) => {
    if (!Array.isArray(it.side_thread)) it.side_thread = [];
    it.side_thread.push(userMsg);
    it.side_busy = true;
    it.side_provider = provider;
  });

  running.add(id);
  (async () => {
    let reply;
    try {
      const session = item0.side_provider === provider ? item0.side_session || null : null;
      const firstTurn = !session;
      const detail = firstTurn && item0.detail_path ? await readText(item0.detail_path) : '';
      const probe = sideCommand(provider, '', { session });
      const prompt = probe.resumable && session ? msg : sidePrompt(item0, msg, { detail, history });
      const { cmd, args, json } = sideCommand(provider, prompt, { session });
      const cwd = (await missionCwd(item0)) || home();
      const out = await run(cmd, args, { timeout: TIMEOUT_MS, cwd });
      const stdout = typeof out === 'string' ? out : String(out?.stdout ?? '');
      reply = parseOutput(stdout, json);
      if (!reply.text && !reply.error) reply.error = 'empty reply';
    } catch (err) {
      const se = typeof err?.stderr === 'string' ? err.stderr.trim().slice(0, 500) : '';
      reply = { text: '', session: null, error: (err?.message || String(err)) + (se ? ': ' + se : '') };
    }
    try {
      await updateItem(id, (it) => {
        if (!Array.isArray(it.side_thread)) it.side_thread = [];
        const entry = { id: newId(), role: 'agent', text: reply.text || '', at: new Date().toISOString(), provider };
        if (reply.error) entry.error = reply.error;
        it.side_thread.push(entry);
        if (reply.session) it.side_session = reply.session;
        it.side_busy = false;
      });
    } catch { /* item vanished */ }
    running.delete(id);
    if (typeof onDone === 'function') { try { await onDone(id); } catch { /* ignore */ } }
  })();

  return { ok: true, item, message: userMsg };
}

/** Clear the side chat (start a fresh agent session). */
export async function resetSideChat(id) {
  if (running.has(id)) return { ok: false, reason: 'busy' };
  const item = await updateItem(id, (it) => {
    delete it.side_thread;
    delete it.side_session;
    delete it.side_provider;
    it.side_busy = false;
  });
  return { ok: true, item };
}

export function isSideRunning(id) {
  return running.has(id);
}
