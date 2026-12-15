// Orca terminal focus & screen peek helpers for the factory inbox. Node built-ins only.
import { execFile } from 'node:child_process';

export const HANDLE_RE = /^[A-Za-z0-9][A-Za-z0-9_.:-]{1,128}$/;
const CLI_TIMEOUT_MS = 15_000;

function orcaCmd() {
  return process.env.ORCA_CLI_COMMAND || 'orca';
}

export function isValidHandle(handle) {
  return typeof handle === 'string' && HANDLE_RE.test(handle.trim());
}

export function defaultTerminalRun(args) {
  return new Promise((resolve, reject) => {
    execFile(orcaCmd(), args, { timeout: CLI_TIMEOUT_MS, maxBuffer: 8 * 1024 * 1024 }, (err, stdout, stderr) => {
      if (err) {
        let parsed = null;
        try { parsed = JSON.parse(stdout || ''); } catch { /* ignore */ }
        const msg = parsed?.error?.message || String(stdout || stderr || err.message || err).trim().slice(0, 300);
        const e = new Error(msg || 'orca terminal command failed');
        e.code = parsed?.error?.code || 'CLI_ERROR';
        return reject(e);
      }
      try {
        const out = JSON.parse(stdout);
        if (!out || out.ok === false) {
          const e = new Error(out?.error?.message || 'orca terminal returned an error');
          e.code = out?.error?.code || 'CLI_ERROR';
          return reject(e);
        }
        resolve(out.result || {});
      } catch (parseErr) {
        const e = new Error(`orca terminal output is not JSON: ${parseErr.message}`);
        e.code = 'BAD_JSON';
        reject(e);
      }
    });
  });
}

/** Switch Orca's active window to a worker terminal. */
export async function focusTerminal(rawHandle, { run = defaultTerminalRun } = {}) {
  const handle = typeof rawHandle === 'string' ? rawHandle.trim() : '';
  if (!isValidHandle(handle)) {
    const e = new Error('invalid terminal handle');
    e.code = 'BAD_HANDLE';
    throw e;
  }
  const result = await run(['terminal', 'switch', '--terminal', handle, '--json']);
  return { ok: true, handle, result };
}

/** Read the current rendered screen of a worker terminal. */
export async function peekTerminalScreen(rawHandle, { run = defaultTerminalRun, now = Date.now() } = {}) {
  const handle = typeof rawHandle === 'string' ? rawHandle.trim() : '';
  if (!isValidHandle(handle)) {
    const e = new Error('invalid terminal handle');
    e.code = 'BAD_HANDLE';
    throw e;
  }
  const result = await run(['terminal', 'read', '--terminal', handle, '--screen', '--json']);
  const screen = typeof result?.screen === 'string'
    ? result.screen
    : (typeof result?.output === 'string' ? result.output : (typeof result?.text === 'string' ? result.text : ''));
  return {
    handle,
    screen,
    fetched_at: new Date(now).toISOString(),
  };
}

/** Open a new interactive Orca shell terminal inside a mission's worktree. */
export async function openWorktreeTerminal({ worktreePath = null, missionId = null, title = null, run = defaultTerminalRun } = {}) {
  const selector = (typeof worktreePath === 'string' && worktreePath.trim())
    ? 'path:' + worktreePath.trim()
    : (typeof missionId === 'string' && missionId.trim() ? 'name:' + missionId.trim() : '');
  if (!selector) {
    const e = new Error('worktree selector missing');
    e.code = 'BAD_WORKTREE';
    throw e;
  }
  const args = ['terminal', 'create', '--worktree', selector];
  if (typeof title === 'string' && title.trim()) {
    args.push('--title', title.trim());
  }
  args.push('--focus', '--keep-open', '--json');
  const result = await run(args);
  const handle = typeof result?.handle === 'string'
    ? result.handle
    : (typeof result?.terminal === 'string' ? result.terminal : null);
  return { ok: true, selector, handle, result };
}
