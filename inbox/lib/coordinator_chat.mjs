// Persistent two-way Coordinator Chat store (no mission required).
// Stored at <PIPELINE_HOME>/coordinator-chat.json. Node built-ins only.
import fsp from 'node:fs/promises';
import os from 'node:os';
import path from 'node:path';
import crypto from 'node:crypto';

export const COORDINATOR_CHAT_FILE = 'coordinator-chat.json';
export const MAX_CHAT_MESSAGES = 200;

function pipelineHome() {
  return process.env.PIPELINE_HOME || path.join(os.homedir(), '.claude', 'pipeline');
}

function chatPath(home = null) {
  return path.join(home || pipelineHome(), COORDINATOR_CHAT_FILE);
}

function isoNow(d = new Date()) {
  const p = (n) => String(n).padStart(2, '0');
  const off = -d.getTimezoneOffset();
  const sign = off >= 0 ? '+' : '-';
  const a = Math.abs(off);
  return d.getFullYear() + '-' + p(d.getMonth() + 1) + '-' + p(d.getDate()) +
    'T' + p(d.getHours()) + ':' + p(d.getMinutes()) + ':' + p(d.getSeconds()) +
    sign + p(Math.floor(a / 60)) + ':' + p(a % 60);
}

async function writeAtomic(file, obj) {
  const dir = path.dirname(file);
  await fsp.mkdir(dir, { recursive: true });
  const tmp = file + '.tmp-' + process.pid + '-' + crypto.randomBytes(4).toString('hex');
  try {
    await fsp.writeFile(tmp, JSON.stringify(obj, null, 2) + '\n', { encoding: 'utf8', flag: 'wx' });
    await fsp.rename(tmp, file);
  } catch (err) {
    await fsp.rm(tmp, { force: true });
    throw err;
  }
}

export function emptyCoordinatorChat() {
  return { updated: null, discussing: false, thread: [] };
}

export async function readCoordinatorChat(home = null) {
  try {
    const raw = JSON.parse(await fsp.readFile(chatPath(home), 'utf8'));
    if (!raw || typeof raw !== 'object' || Array.isArray(raw)) return emptyCoordinatorChat();
    return {
      updated: typeof raw.updated === 'string' ? raw.updated : null,
      discussing: Boolean(raw.discussing),
      thread: Array.isArray(raw.thread) ? raw.thread : [],
    };
  } catch {
    return emptyCoordinatorChat();
  }
}

// Per-file in-memory lock to serialize concurrent updates in the same process.
const locks = new Map();
async function withChatLock(file, fn) {
  const prev = locks.get(file) || Promise.resolve();
  let release;
  const mine = new Promise((r) => { release = r; });
  const chain = prev.then(() => mine);
  locks.set(file, chain);
  await prev;
  try {
    return await fn();
  } finally {
    release();
    if (locks.get(file) === chain) locks.delete(file);
  }
}

export async function appendCoordinatorUserMessage(text, { home = null } = {}) {
  const msgText = String(text || '').trim();
  if (!msgText) return { ok: false, reason: 'empty_text' };
  const file = chatPath(home);
  return withChatLock(file, async () => {
    const chat = await readCoordinatorChat(home);
    const at = isoNow();
    const message = {
      id: 'cc-' + crypto.randomBytes(4).toString('hex'),
      role: 'user',
      text: msgText,
      at,
      status: 'sending',
      message_id: null,
      error: null,
    };
    const thread = [...chat.thread, message].slice(-MAX_CHAT_MESSAGES);
    const next = { updated: at, discussing: true, thread };
    await writeAtomic(file, next);
    return { ok: true, message, chat: next };
  });
}

export async function recordCoordinatorMessageDelivery(msgId, {
  home = null,
  ok = false,
  message_id = null,
  error = null,
  sender_handle = null,
} = {}) {
  const file = chatPath(home);
  return withChatLock(file, async () => {
    const chat = await readCoordinatorChat(home);
    const at = isoNow();
    const thread = chat.thread.map((m) => {
      if (!m || m.id !== msgId) return m;
      return {
        ...m,
        status: ok ? 'sent' : 'failed',
        message_id: message_id ?? m.message_id ?? null,
        error: ok ? null : (error ? String(error) : 'delivery_failed'),
        ...(sender_handle ? { sender_handle: String(sender_handle) } : {}),
      };
    });
    const next = {
      updated: at,
      discussing: ok ? true : false,
      thread,
    };
    await writeAtomic(file, next);
    return next;
  });
}

export async function appendCoordinatorReply({
  home = null,
  text,
  role = 'agent',
  message_id = null,
  in_reply_to = null,
} = {}) {
  const msgText = String(text || '').trim();
  if (!msgText) return readCoordinatorChat(home);
  const file = chatPath(home);
  return withChatLock(file, async () => {
    const chat = await readCoordinatorChat(home);
    if (message_id && chat.thread.some((m) => m && m.message_id === message_id)) {
      return chat;
    }
    const at = isoNow();
    const entry = {
      id: 'cc-' + crypto.randomBytes(4).toString('hex'),
      role: role === 'user' ? 'user' : 'agent',
      text: msgText,
      at,
      message_id: message_id || null,
      in_reply_to: in_reply_to || null,
    };
    const thread = [...chat.thread, entry].slice(-MAX_CHAT_MESSAGES);
    const next = {
      updated: at,
      discussing: entry.role === 'agent' ? false : chat.discussing,
      thread,
    };
    await writeAtomic(file, next);
    return next;
  });
}

export function coordinatorMessageBody(userText, { thread = [] } = {}) {
  const lines = ['Coordinator chat message (no mission)'];
  const prior = Array.isArray(thread)
    ? thread.filter((t) => t && t.text && t.status !== 'failed')
    : [];
  // Exclude the message being sent if it is already at the tail.
  const history = prior.length && prior[prior.length - 1].role === 'user' && prior[prior.length - 1].text === String(userText).trim()
    ? prior.slice(0, -1)
    : prior;
  const recent = history.slice(-10);
  if (recent.length) {
    lines.push('', 'Thread so far:');
    for (const t of recent) {
      lines.push(`[${t.role || 'user'}] ${t.text}`);
    }
  }
  lines.push('', 'Latest user message: ' + String(userText || '').trim());
  return lines.join('\n');
}
