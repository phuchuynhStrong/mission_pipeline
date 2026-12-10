// Factory inbox delivery: one Orca command per answer. Node built-ins only. See inbox/CONTRACT.md.
import { execFile } from 'node:child_process';
import fsp from 'node:fs/promises';
import os from 'node:os';
import path from 'node:path';

const TIMEOUT_MS = 30_000;
function orcaCmd() {
  return process.env.ORCA_CLI_COMMAND || 'orca';
}

export function buildCommand(item, bodyFile) {
  const r = item.route || {};
  if (r.kind === 'outside_ask') {
    const label = item.mission?.ticket || item.mission?.id || item.id;
    return {
      cmd: orcaCmd(),
      args: ['orchestration', 'send', '--to', 'run:' + r.run_id, '--type', 'question',
        '--subject', 'Inbox ' + label + ' ' + item.station, '--body-file', bodyFile, '--json'],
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

export function bodyText(item) {
  const answer = item.answer?.text ?? '';
  if (item.route?.kind === 'worker_reply') return answer;
  const m = item.mission || {};
  let out = 'Inbox item: ' + item.id + '\n' +
    'Decision for mission ' + m.id + ' (' + (m.ticket ?? '') + '), station ' + item.station + ': ' + answer +
    '\nQuestion was: ' + item.question;
  const thread = Array.isArray(item.thread) ? item.thread.filter((t) => t && t.text && t.status !== 'failed') : [];
  if (thread.length) {
    out += '\n\nDiscussion thread before final decision:\n' +
      thread.map((t) => '[' + (t.role || 'user') + '] ' + t.text).join('\n');
  }
  return out;
}

export function discussBody(item, userText) {
  const m = item.mission || {};
  const lines = [
    'Discuss inbox item: ' + item.id,
    'Mission: ' + (m.repo_slug ? m.repo_slug + '/' : '') + (m.id ?? '') + ' (' + (m.ticket ?? '') + '), station ' + item.station,
  ];
  if (item.detail_path) lines.push('Detail file: ' + item.detail_path);
  lines.push('Question was: ' + item.question);
  const prior = Array.isArray(item.thread) ? item.thread.filter((t) => t && t.text && t.status !== 'failed') : [];
  if (prior.length > 1) {
    lines.push('', 'Thread so far:');
    for (const t of prior.slice(0, -1)) lines.push('[' + (t.role || 'user') + '] ' + t.text);
  }
  lines.push('', 'Latest user message: ' + userText);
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

export async function deliver(item, { run = execFileRunner } = {}) {
  let dir;
  try {
    dir = await fsp.mkdtemp(path.join(os.tmpdir(), 'inbox-body-'));
    const bodyFile = path.join(dir, 'body.txt');
    await fsp.writeFile(bodyFile, bodyText(item), 'utf8');
    const { cmd, args } = buildCommand(item, bodyFile);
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
export async function deliverDiscuss(item, userText, { run = execFileRunner } = {}) {
  const r = item.route || {};
  const runId = r.run_id;
  if (!runId) return { ok: false, message_id: null, error: 'item has no run_id' };
  const label = item.mission?.ticket || item.mission?.id || item.id;
  let dir;
  try {
    dir = await fsp.mkdtemp(path.join(os.tmpdir(), 'inbox-discuss-'));
    const bodyFile = path.join(dir, 'body.txt');
    await fsp.writeFile(bodyFile, discussBody(item, userText), 'utf8');
    const args = ['orchestration', 'send', '--to', 'run:' + runId, '--type', 'question',
      '--subject', 'Discuss ' + label + ' ' + item.station, '--body-file', bodyFile, '--json'];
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
