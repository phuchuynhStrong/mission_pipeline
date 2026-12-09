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
  return 'Inbox item: ' + item.id + '\n' +
    'Decision for mission ' + m.id + ' (' + (m.ticket ?? '') + '), station ' + item.station + ': ' + answer +
    '\nQuestion was: ' + item.question;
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
