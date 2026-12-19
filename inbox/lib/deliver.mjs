// Factory inbox delivery: one Orca command per answer. Node built-ins only. See inbox/CONTRACT.md.
import { execFile } from 'node:child_process';
import fsp from 'node:fs/promises';
import os from 'node:os';
import path from 'node:path';

const TIMEOUT_MS = 30_000;
function orcaCmd() {
  return process.env.ORCA_CLI_COMMAND || 'orca';
}

export function buildCommand(item, bodyFile, { from } = {}) {
  const r = item.route || {};
  if (r.kind === 'outside_ask') {
    const label = item.mission?.ticket || item.mission?.id || item.title || (item.mission ? item.id : 'Coordinator');
    const args = ['orchestration', 'send', '--to', 'run:' + r.run_id, '--type', 'question',
      '--subject', 'Inbox ' + label + ' ' + item.station, '--body-file', bodyFile];
    if (typeof from === 'string' && from.trim()) args.push('--from', from.trim());
    args.push('--json');
    return {
      cmd: orcaCmd(),
      args,
    };
  }
  if (r.kind === 'worker_reply') {
    return {
      cmd: orcaCmd(),
      args: ['orchestration', 'reply', '--id', r.msg_id, '--run', r.run_id, '--from', r.from_handle,
        '--body-file', bodyFile, '--json'],
    };
  }
  throw new Error('buildCommand: bad route kind ' + r.kind);
}

export function formatAnnotations(annotations) {
  if (!Array.isArray(annotations) || annotations.length === 0) return '';
  const blocks = [];
  for (let i = 0; i < annotations.length; i++) {
    const a = annotations[i];
    if (!a || typeof a !== 'object' || !a.comment) continue;
    const ver = a.version === 'sent' ? ' (sent version)' : a.version === 'current' ? ' (current version)' : '';
    const file = a.file || 'artifact';
    if (a.kind === 'image_pin') {
      const pinTag = a.pin ? ` [pin #${a.pin}]` : '';
      blocks.push(`${blocks.length + 1}. ${file} @ (${a.x_pct}%, ${a.y_pct}%)${pinTag}${ver}\n   Comment: ${a.comment}`);
    } else {
      let loc = file;
      if (a.line_start) {
        loc += a.line_end && a.line_end !== a.line_start ? `:L${a.line_start}-L${a.line_end}` : `:L${a.line_start}`;
      }
      const parts = [`${blocks.length + 1}. ${loc}${ver}`];
      if (a.quote) {
        const quoted = String(a.quote).split('\n').map((l) => '   > ' + l).join('\n');
        parts.push(quoted);
      }
      parts.push(`   Comment: ${a.comment}`);
      blocks.push(parts.join('\n'));
    }
  }
  if (!blocks.length) return '';
  return `Inline annotations (${blocks.length}):\n` + blocks.join('\n');
}

export function formatDocDiff(docDiff) {
  if (typeof docDiff !== 'string' || !docDiff.trim()) return '';
  return 'Document edits (unified diff):\n```diff\n' + docDiff.trimEnd() + '\n```';
}

export function bodyText(item) {
  const answer = item.answer?.text ?? '';
  const annBlock = formatAnnotations(item.answer?.annotations);
  const diffBlock = formatDocDiff(item.answer?.doc_diff);
  if (item.route?.kind === 'worker_reply') {
    return [answer, annBlock, diffBlock].filter(Boolean).join('\n\n');
  }
  const m = item.mission || {};
  const hasMission = Boolean(m.id);
  let out = 'Inbox item: ' + item.id + '\n' +
    (hasMission
      ? 'Decision for mission ' + m.id + ' (' + (m.ticket ?? '') + '), station ' + item.station + ': ' + answer
      : 'Decision for coordinator item (station ' + item.station + '): ' + answer) +
    '\nQuestion was: ' + item.question;
  if (annBlock) {
    out += '\n\n' + annBlock;
  }
  if (diffBlock) {
    out += '\n\n' + diffBlock;
  }
  const thread = Array.isArray(item.thread) ? item.thread.filter((t) => t && t.text && t.status !== 'failed') : [];
  if (thread.length) {
    out += '\n\nDiscussion thread before final decision:\n' +
      thread.map((t) => {
        const line = '[' + (t.role || 'user') + '] ' + t.text;
        const tAnn = formatAnnotations(t.annotations);
        const tDiff = formatDocDiff(t.doc_diff);
        return [line, tAnn, tDiff].filter(Boolean).join('\n');
      }).join('\n');
  }
  return out;
}

export function discussBody(item, userText, annotations = null, docDiff = null) {
  const m = item.mission || {};
  const hasMission = Boolean(m.id);
  const lines = [
    'Discuss inbox item: ' + item.id,
    hasMission
      ? 'Mission: ' + (m.repo_slug ? m.repo_slug + '/' : '') + (m.id ?? '') + ' (' + (m.ticket ?? '') + '), station ' + item.station
      : 'Scope: coordinator (no mission), station ' + item.station,
  ];
  if (item.detail_path) lines.push('Detail file: ' + item.detail_path);
  lines.push('Question was: ' + item.question);
  const prior = Array.isArray(item.thread) ? item.thread.filter((t) => t && t.text && t.status !== 'failed') : [];
  if (prior.length > 1) {
    lines.push('', 'Thread so far:');
    for (const t of prior.slice(0, -1)) {
      lines.push('[' + (t.role || 'user') + '] ' + t.text);
      const tAnn = formatAnnotations(t.annotations);
      if (tAnn) lines.push(tAnn);
      const tDiff = formatDocDiff(t.doc_diff);
      if (tDiff) lines.push(tDiff);
    }
  }
  lines.push('', 'Latest user message: ' + userText);
  const activeAnn = annotations ?? (prior.length ? prior[prior.length - 1]?.annotations : null);
  const annBlock = formatAnnotations(activeAnn);
  if (annBlock) lines.push('', annBlock);
  const activeDiff = docDiff ?? (prior.length ? prior[prior.length - 1]?.doc_diff : null);
  const diffBlock = formatDocDiff(activeDiff);
  if (diffBlock) lines.push('', diffBlock);
  return lines.join('\n');
}

// Default runner: execFile with an argument array (no shell). Resolves {stdout, stderr}; rejects on failure.
export function execFileRunner(cmd, args, opts = {}) {
  return new Promise((resolve, reject) => {
    execFile(cmd, args, { timeout: TIMEOUT_MS, maxBuffer: 4 * 1024 * 1024, ...opts }, (err, stdout, stderr) => {
      if (err) {
        err.stdout = stdout;
        err.stderr = stderr;
        reject(err);
      } else resolve({ stdout, stderr });
    });
  });
}

function errorText(err) {
  const parts = [err?.message || String(err)];
  const se = typeof err?.stderr === 'string' ? err.stderr.trim() : '';
  if (se && !parts[0].includes(se)) parts.push(se);
  return parts.join(': ');
}

async function readJsonQuiet(file) {
  try {
    return JSON.parse(await fsp.readFile(file, 'utf8'));
  } catch {
    return null;
  }
}

/**
 * Pick a live Orca terminal handle for `--from` when running headless (e.g., launchd bridge)
 * without `ORCA_TERMINAL_HANDLE` in the environment. Mirrors `scripts/watchdog.py:pick_sender`.
 * Returns `null` if `ORCA_TERMINAL_HANDLE` is already set or no live terminal can be found.
 */
export async function resolveSenderTerminal({ home, run = execFileRunner } = {}) {
  if (process.env.ORCA_TERMINAL_HANDLE && process.env.ORCA_TERMINAL_HANDLE.trim()) {
    return null;
  }
  let parsed;
  try {
    const out = await run(orcaCmd(), ['terminal', 'list', '--json'], { timeout: 10_000 });
    const stdout = typeof out === 'string' ? out : String(out?.stdout ?? '');
    parsed = JSON.parse(stdout);
  } catch {
    return null;
  }
  const raw = parsed?.result?.terminals;
  if (!Array.isArray(raw) || raw.length === 0) return null;
  const connected = raw.filter((t) => t && typeof t.handle === 'string' && t.handle.trim() && t.connected !== false);
  if (connected.length === 0) return null;
  const liveHandles = new Set(connected.map((t) => t.handle.trim()));
  const baseHome = home || process.env.PIPELINE_HOME || path.join(os.homedir(), '.claude', 'pipeline');

  const coord = await readJsonQuiet(path.join(baseHome, 'coordinator.json'));
  const coordHandle = coord && typeof coord.terminal === 'string' ? coord.terminal.trim() : '';

  const inboxTerm = await readJsonQuiet(path.join(baseHome, 'inbox-terminal.json'));
  if (inboxTerm && typeof inboxTerm.terminal === 'string') {
    const h = inboxTerm.terminal.trim();
    if (liveHandles.has(h) && h !== coordHandle) return h;
  }

  // Prefer plain shell terminals (no agentIdentity) so we never pick a worker dispatch
  // bound to a different orchestration run (which fails with dispatch_run_mismatch).
  const plainShell = connected
    .filter((t) => t.orphaned !== true && !t.agentIdentity && t.handle.trim() !== coordHandle)
    .map((t) => t.handle.trim())
    .sort();
  if (plainShell.length > 0) return plainShell[0];

  const nonOrphaned = connected
    .filter((t) => t.orphaned !== true && t.handle.trim() !== coordHandle)
    .map((t) => t.handle.trim())
    .sort();
  if (nonOrphaned.length > 0) return nonOrphaned[0];

  const nonCoord = [...liveHandles].filter((h) => h !== coordHandle).sort();
  if (nonCoord.length > 0) return nonCoord[0];

  if (coordHandle && liveHandles.has(coordHandle)) return coordHandle;
  return [...liveHandles].sort()[0] || null;
}

export async function deliver(item, { run = execFileRunner, from } = {}) {
  let dir;
  try {
    dir = await fsp.mkdtemp(path.join(os.tmpdir(), 'inbox-body-'));
    const bodyFile = path.join(dir, 'body.txt');
    await fsp.writeFile(bodyFile, bodyText(item), 'utf8');
    const { cmd, args } = buildCommand(item, bodyFile, { from });
    let out;
    try {
      // The env is inherited as it is: "send" (outside_ask) takes its sender from
      // ORCA_TERMINAL_HANDLE, so the server must run in its own Orca terminal (see server.mjs).
      out = await run(cmd, args, { timeout: TIMEOUT_MS });
    } catch (err) {
      return { ok: false, message_id: null, error: errorText(err) };
    }
    const stdout = typeof out === 'string' ? out : String(out?.stdout ?? '');
    let parsed = null;
    try {
      parsed = JSON.parse(stdout);
    } catch {
      return { ok: false, message_id: null, error: 'orca output is not JSON: ' + stdout.slice(0, 500) };
    }
    if (parsed?.ok === false || parsed?.error) {
      const e = parsed.error;
      return { ok: false, message_id: null, error: typeof e === 'string' ? e : JSON.stringify(e ?? parsed) };
    }
    return { ok: true, message_id: parsed?.result?.messageId ?? null, error: null };
  } catch (err) {
    return { ok: false, message_id: null, error: errorText(err) };
  } finally {
    if (dir) await fsp.rm(dir, { recursive: true, force: true });
  }
}

/** Send a multi-turn discussion follow-up to the coordinator without closing the escalation item. */
export async function deliverDiscuss(item, userText, { run = execFileRunner, from, annotations = null, doc_diff = null } = {}) {
  const r = item.route || {};
  const runId = r.run_id;
  if (!runId) return { ok: false, message_id: null, error: 'item has no run_id' };
  const label = item.mission?.ticket || item.mission?.id || item.title || (item.mission ? item.id : 'Coordinator');
  let dir;
  try {
    dir = await fsp.mkdtemp(path.join(os.tmpdir(), 'inbox-discuss-'));
    const bodyFile = path.join(dir, 'body.txt');
    await fsp.writeFile(bodyFile, discussBody(item, userText, annotations, doc_diff), 'utf8');
    const args = ['orchestration', 'send', '--to', 'run:' + runId, '--type', 'question',
      '--subject', 'Discuss ' + label + ' ' + item.station, '--body-file', bodyFile];
    if (typeof from === 'string' && from.trim()) args.push('--from', from.trim());
    args.push('--json');
    let out;
    try {
      out = await run(orcaCmd(), args, { timeout: TIMEOUT_MS });
    } catch (err) {
      return { ok: false, message_id: null, error: errorText(err) };
    }
    const stdout = typeof out === 'string' ? out : String(out?.stdout ?? '');
    let parsed = null;
    try {
      parsed = JSON.parse(stdout);
    } catch {
      return { ok: false, message_id: null, error: 'orca output is not JSON: ' + stdout.slice(0, 500) };
    }
    if (parsed?.ok === false || parsed?.error) {
      const e = parsed.error;
      return { ok: false, message_id: null, error: typeof e === 'string' ? e : JSON.stringify(e ?? parsed) };
    }
    return { ok: true, message_id: parsed?.result?.messageId ?? null, error: null };
  } catch (err) {
    return { ok: false, message_id: null, error: errorText(err) };
  } finally {
    if (dir) await fsp.rm(dir, { recursive: true, force: true });
  }
}
