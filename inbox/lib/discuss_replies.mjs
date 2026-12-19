// Pick up coordinator `orca orchestration reply` messages to inbox Discuss asks
// and append them to the item's thread so they reach the card. Node built-ins only.
import { readdir, readFile } from 'node:fs/promises';
import { join } from 'node:path';
import { execFileRunner } from './deliver.mjs';
import { listItems, appendThreadReply } from './items.mjs';
import { pipelineHome } from './overview.mjs';
import { appendMissionThreadReply } from './mission.mjs';
import { readCoordinatorChat, appendCoordinatorReply } from './coordinator_chat.mjs';

const NOT_SLUGS = new Set(['files', 'escalations', 'proposals', 'epics', 'schedules', 'machines']);

export const DEFAULT_DISCUSS_POLL_MS = 5_000;
const FETCH_TIMEOUT_MS = 10_000;
const ACTIVE_STATUSES = new Set(['open', 'delivery_failed']);

function orcaCmd() {
  return process.env.ORCA_CLI_COMMAND || 'orca';
}

/**
 * True when a coordinator reply is only the immediate step-1 acknowledgement
 * (`discussing <item id>`) sent before spawning the async `discuss` worker.
 * We ignore that placeholder so `item.discussing` stays true until the real
 * answer arrives via `escalate-reply` or a substantive reply.
 */
export function isDiscussAck(body, itemId) {
  const norm = String(body || '').trim().toLowerCase().replace(/[.!]+$/, '');
  const id = String(itemId || '').trim().toLowerCase();
  return Boolean(id) && norm === 'discussing ' + id;
}

export function isMissionDiscussAck(body, slug, id) {
  const norm = String(body || '').trim().toLowerCase().replace(/[.!]+$/, '');
  const key = `${String(slug || '').trim().toLowerCase()}/${String(id || '').trim().toLowerCase()}`;
  return Boolean(slug && id) && (norm === 'discussing mission ' + key || norm === 'discussing ' + key);
}

export function isCoordinatorChatAck(body) {
  const norm = String(body || '').trim().toLowerCase().replace(/[.!]+$/, '');
  return norm === 'received' || norm === 'working on it' || norm === 'discussing coordinator chat';
}

async function listDiscussingMissions(home) {
  const root = home || pipelineHome();
  const out = [];
  let dirs;
  try {
    dirs = await readdir(root, { withFileTypes: true });
  } catch {
    return out;
  }
  for (const d of dirs) {
    if (!d.isDirectory() || NOT_SLUGS.has(d.name) || d.name.startsWith('.')) continue;
    const slug = d.name;
    let files;
    try {
      files = await readdir(join(root, slug));
    } catch {
      continue;
    }
    for (const f of files) {
      if (!f.endsWith('.json')) continue;
      try {
        const m = JSON.parse(await readFile(join(root, slug, f), 'utf8'));
        if (!m || typeof m !== 'object' || Array.isArray(m)) continue;
        if (m.stage === 'done' || m.stage === 'aborted') continue;
        if (m.discussing !== true) continue;
        out.push({ slug, id: f.slice(0, -5), mission: m });
      } catch {
        // ignore bad json
      }
    }
  }
  return out;
}

/**
 * Read recent messages from an Orca mailbox without marking them read.
 * Uses `orca orchestration inbox` (non-consuming) with `--full --json`.
 */
export async function fetchInboxMessages({ terminal = null, runId = null, limit = 50, run = execFileRunner } = {}) {
  const args = ['orchestration', 'inbox', '--limit', String(limit)];
  if (typeof terminal === 'string' && terminal.trim()) {
    args.push('--terminal', terminal.trim());
  } else if (typeof runId === 'string' && runId.trim()) {
    args.push('--run', runId.trim());
  }
  args.push('--full', '--json');

  const out = await run(orcaCmd(), args, { timeout: FETCH_TIMEOUT_MS });
  const stdout = typeof out === 'string' ? out : String(out?.stdout ?? '');
  let parsed;
  try {
    parsed = JSON.parse(stdout);
  } catch {
    return [];
  }
  if (parsed?.ok === false || parsed?.error) return [];
  const list = parsed?.result?.messages ?? parsed?.result?.delivery?.messages;
  return Array.isArray(list) ? list : [];
}

function replyParentId(msg) {
  if (!msg || typeof msg !== 'object') return null;
  const raw = msg.thread_id || msg.in_reply_to || msg.inReplyTo || msg.reply_to || null;
  return typeof raw === 'string' && raw.trim() ? raw.trim() : null;
}

function sortOldestFirst(a, b) {
  const sa = typeof a.sequence === 'number' ? a.sequence : null;
  const sb = typeof b.sequence === 'number' ? b.sequence : null;
  if (sa !== null && sb !== null && sa !== sb) return sa - sb;
  const ta = Date.parse(a.created_at || a.at || '') || 0;
  const tb = Date.parse(b.created_at || b.at || '') || 0;
  if (ta !== tb) return ta - tb;
  return String(a.id || '').localeCompare(String(b.id || ''));
}

/**
 * Poll Orca for replies to open Discuss messages and append any new substantive
 * replies to `item.thread` (deduped by reply `message_id`).
 * Spawns zero subprocesses when no item is currently `discussing`.
 */
export async function pollDiscussReplies({
  home = null,
  senderHandle = null,
  run = execFileRunner,
  limit = 50,
  log = () => {},
} = {}) {
  const all = await listItems(home ? { home } : {});
  const pendingByMsgId = new Map(); // msgId -> { kind: 'item', item } | { kind: 'mission', slug, id, mission }
  const seenReplyIdsByKey = new Map();
  const targets = new Map(); // key -> { terminal, runId }
  let discussingCount = 0;

  for (const item of all) {
    if (!item || !ACTIVE_STATUSES.has(item.status) || item.discussing !== true) continue;
    const thread = Array.isArray(item.thread) ? item.thread : [];
    const sentUserMsgs = thread.filter(
      (m) => m && m.role === 'user' && m.status === 'sent' && typeof m.message_id === 'string' && m.message_id.trim(),
    );
    if (!sentUserMsgs.length) continue;
    discussingCount++;

    const key = 'item:' + item.id;
    const seen = new Set();
    for (const m of thread) {
      if (m && typeof m.message_id === 'string' && m.message_id.trim()) seen.add(m.message_id.trim());
    }
    seenReplyIdsByKey.set(key, seen);

    for (const m of sentUserMsgs) {
      pendingByMsgId.set(m.message_id.trim(), { kind: 'item', item, key });
      const term = (typeof m.sender_handle === 'string' && m.sender_handle.trim())
        ? m.sender_handle.trim()
        : (typeof senderHandle === 'string' && senderHandle.trim() ? senderHandle.trim() : null);
      const runId = typeof item.route?.run_id === 'string' && item.route.run_id.trim()
        ? item.route.run_id.trim()
        : null;
      if (term) {
        targets.set('terminal:' + term, { terminal: term, runId: null });
      } else if (runId) {
        targets.set('run:' + runId, { terminal: null, runId });
      } else if (target.kind === 'coordinator_chat') {
        const beforeCount = Array.isArray(target.chat.thread) ? target.chat.thread.length : 0;
        const updated = await appendCoordinatorReply({
          home: home || undefined,
          role: 'agent',
          text: body,
          message_id: replyId,
          in_reply_to: parentId,
        });
        const seen = seenReplyIdsByKey.get(target.key);
        if (seen) seen.add(replyId);
        if (updated && Array.isArray(updated.thread) && updated.thread.length > beforeCount) {
          target.chat.thread = updated.thread;
          updatedCoordinatorChat = true;
          appended++;
        }
      } else {
        targets.set('all', { terminal: null, runId: null });
      }
    }
  }

  const missions = await listDiscussingMissions(home);
  for (const entry of missions) {
    const { slug, id, mission } = entry;
    const thread = Array.isArray(mission.thread) ? mission.thread : [];
    const sentUserMsgs = thread.filter(
      (m) => m && m.role === 'user' && m.status === 'sent' && typeof m.message_id === 'string' && m.message_id.trim(),
    );
    if (!sentUserMsgs.length) continue;
    discussingCount++;

    const key = `mission:${slug}/${id}`;
    const seen = new Set();
    for (const m of thread) {
      if (m && typeof m.message_id === 'string' && m.message_id.trim()) seen.add(m.message_id.trim());
    }
    seenReplyIdsByKey.set(key, seen);

    for (const m of sentUserMsgs) {
      pendingByMsgId.set(m.message_id.trim(), { kind: 'mission', slug, id, mission, key });
      const term = (typeof m.sender_handle === 'string' && m.sender_handle.trim())
        ? m.sender_handle.trim()
        : (typeof senderHandle === 'string' && senderHandle.trim() ? senderHandle.trim() : null);
      const runId = typeof mission.run_id === 'string' && mission.run_id.trim()
        ? mission.run_id.trim()
        : null;
      if (term) {
        targets.set('terminal:' + term, { terminal: term, runId: null });
      } else if (runId) {
        targets.set('run:' + runId, { terminal: null, runId });
      } else if (target.kind === 'coordinator_chat') {
        const beforeCount = Array.isArray(target.chat.thread) ? target.chat.thread.length : 0;
        const updated = await appendCoordinatorReply({
          home: home || undefined,
          role: 'agent',
          text: body,
          message_id: replyId,
          in_reply_to: parentId,
        });
        const seen = seenReplyIdsByKey.get(target.key);
        if (seen) seen.add(replyId);
        if (updated && Array.isArray(updated.thread) && updated.thread.length > beforeCount) {
          target.chat.thread = updated.thread;
          updatedCoordinatorChat = true;
          appended++;
        }
      } else {
        targets.set('all', { terminal: null, runId: null });
      }
    }
  }

  const chat = await readCoordinatorChat(home);
  if (chat.discussing === true) {
    const chatThread = Array.isArray(chat.thread) ? chat.thread : [];
    const sentUserMsgs = chatThread.filter(
      (m) => m && m.role === 'user' && m.status === 'sent' && typeof m.message_id === 'string' && m.message_id.trim(),
    );
    if (sentUserMsgs.length) {
      discussingCount++;
      const key = 'coordinator_chat';
      const seen = new Set();
      for (const m of chatThread) {
        if (m && typeof m.message_id === 'string' && m.message_id.trim()) seen.add(m.message_id.trim());
      }
      seenReplyIdsByKey.set(key, seen);
      let coordRunId = null;
      try {
        const rawCoord = JSON.parse(await readFile(join(home || pipelineHome(), 'coordinator.json'), 'utf8'));
        if (typeof rawCoord?.run_id === 'string' && rawCoord.run_id.trim()) coordRunId = rawCoord.run_id.trim();
      } catch { /* no coordinator.json */ }
      for (const m of sentUserMsgs) {
        pendingByMsgId.set(m.message_id.trim(), { kind: 'coordinator_chat', chat, key });
        const term = (typeof m.sender_handle === 'string' && m.sender_handle.trim())
          ? m.sender_handle.trim()
          : (typeof senderHandle === 'string' && senderHandle.trim() ? senderHandle.trim() : null);
        if (term) {
          targets.set('terminal:' + term, { terminal: term, runId: null });
        } else if (coordRunId) {
          targets.set('run:' + coordRunId, { terminal: null, runId: coordRunId });
        } else {
          targets.set('all', { terminal: null, runId: null });
        }
      }
    }
  }

  if (pendingByMsgId.size === 0) {
    return { checked: 0, updatedIds: [], appended: 0 };
  }

  const fetchedById = new Map();
  for (const target of targets.values()) {
    try {
      const msgs = await fetchInboxMessages({ ...target, limit, run });
      for (const msg of msgs) {
        if (msg && typeof msg.id === 'string' && msg.id.trim() && !fetchedById.has(msg.id.trim())) {
          fetchedById.set(msg.id.trim(), msg);
        }
      }
    } catch (err) {
      log('discuss reply poll error: ' + (err?.message || err));
    }
  }

  const matches = [];
  for (const msg of fetchedById.values()) {
    const parentId = replyParentId(msg);
    if (!parentId || !pendingByMsgId.has(parentId)) continue;
    const replyId = msg.id.trim();
    if (replyId === parentId) continue;
    const target = pendingByMsgId.get(parentId);
    const body = typeof msg.body === 'string' ? msg.body.trim() : '';
    if (!body) continue;
    if (target.kind === 'item' && isDiscussAck(body, target.item.id)) continue;
    if (target.kind === 'mission' && isMissionDiscussAck(body, target.slug, target.id)) continue;
    if (target.kind === 'coordinator_chat' && isCoordinatorChatAck(body)) continue;
    const seen = seenReplyIdsByKey.get(target.key);
    if (seen && seen.has(replyId)) continue;
    matches.push({ msg, replyId, parentId, target, body });
  }

  matches.sort((a, b) => sortOldestFirst(a.msg, b.msg));

  const updatedIds = new Set();
  const updatedMissions = new Set();
  let updatedCoordinatorChat = false;
  let appended = 0;
  for (const { replyId, parentId, target, body } of matches) {
    try {
      if (target.kind === 'item') {
        const { item } = target;
        const beforeCount = Array.isArray(item.thread) ? item.thread.length : 0;
        const updated = await appendThreadReply(item.id, body, 'agent', {
          message_id: replyId,
          in_reply_to: parentId,
          home,
        });
        const seen = seenReplyIdsByKey.get(target.key);
        if (seen) seen.add(replyId);
        if (Array.isArray(updated.thread) && updated.thread.length > beforeCount) {
          item.thread = updated.thread;
          updatedIds.add(item.id);
          appended++;
        }
      } else if (target.kind === 'coordinator_chat') {
        const beforeCount = Array.isArray(target.chat.thread) ? target.chat.thread.length : 0;
        const updated = await appendCoordinatorReply({
          home: home || undefined,
          role: 'agent',
          text: body,
          message_id: replyId,
          in_reply_to: parentId,
        });
        const seen = seenReplyIdsByKey.get(target.key);
        if (seen) seen.add(replyId);
        if (updated && Array.isArray(updated.thread) && updated.thread.length > beforeCount) {
          target.chat.thread = updated.thread;
          updatedCoordinatorChat = true;
          appended++;
        }
      } else {
        const { slug, id, mission } = target;
        const beforeCount = Array.isArray(mission.thread) ? mission.thread.length : 0;
        const updated = await appendMissionThreadReply(slug, id, {
          home: home || undefined,
          role: 'agent',
          text: body,
          message_id: replyId,
          in_reply_to: parentId,
        });
        const seen = seenReplyIdsByKey.get(target.key);
        if (seen) seen.add(replyId);
        if (updated && Array.isArray(updated.thread) && updated.thread.length > beforeCount) {
          mission.thread = updated.thread;
          updatedMissions.add(`${slug}/${id}.json`);
          appended++;
        }
      }
    } catch (err) {
      log('discuss reply append error (' + target.key + '): ' + (err?.message || err));
    }
  }

  const out = { checked: discussingCount, updatedIds: [...updatedIds], appended };
  if (updatedMissions.size > 0) out.updatedMissions = [...updatedMissions];
  if (updatedCoordinatorChat) out.updatedCoordinatorChat = true;
  return out;
}

/**
 * Non-overlapping periodic poller for coordinator Discuss replies.
 * Safe to call `pollOnce()` manually or `start()` / `stop()`.
 */
export function createDiscussReplyPoller({
  home = null,
  senderHandle = null,
  run = execFileRunner,
  intervalMs = DEFAULT_DISCUSS_POLL_MS,
  onUpdated = null,
  log = () => {},
} = {}) {
  let timer = null;
  let stopped = false;
  let inFlight = null;

  async function pollOnce() {
    if (stopped) return { checked: 0, updatedIds: [], appended: 0 };
    if (inFlight) return inFlight;
    inFlight = (async () => {
      try {
        const res = await pollDiscussReplies({ home, senderHandle, run, log });
        if ((res.updatedIds.length > 0 || (res.updatedMissions && res.updatedMissions.length > 0) || res.updatedCoordinatorChat) && typeof onUpdated === 'function') {
          await onUpdated(res.updatedIds, res);
        }
        return res;
      } catch (err) {
        log('discuss reply poller error: ' + (err?.message || err));
        return { checked: 0, updatedIds: [], appended: 0 };
      } finally {
        inFlight = null;
      }
    })();
    return inFlight;
  }

  function start() {
    if (stopped || timer || !intervalMs || intervalMs <= 0) return;
    timer = setInterval(() => {
      if (stopped) return;
      pollOnce().catch(() => {});
    }, intervalMs);
    if (typeof timer.unref === 'function') timer.unref();
  }

  function stop() {
    stopped = true;
    if (timer) {
      clearInterval(timer);
      timer = null;
    }
  }

  return { start, stop, pollOnce };
}
