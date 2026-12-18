import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';

test('side chat stores replies in side_thread, never in thread, and resumes the claude session', async () => {
  const home = fs.mkdtempSync(path.join(os.tmpdir(), 'side-chat-'));
  process.env.PIPELINE_HOME = home;
  const { createItem, getItem } = await import('../lib/items.mjs');
  const { startSideChat, resetSideChat } = await import('../lib/side_chat.mjs');
  const item = await createItem({
    station: 'validate', question: 'Q?',
    mission: { repo_slug: 'r', id: 'm1', ticket: 'WBS-1' },
    route: { kind: 'outside_ask', run_id: 'run-1' },
  });
  const calls = [];
  const run = async (cmd, args) => { calls.push({ cmd, args }); return { stdout: JSON.stringify({ result: 'answer ' + calls.length, session_id: 'S1' }) }; };
  const waitIdle = async () => { for (let i = 0; i < 100; i++) { const it = await getItem(item.id); if (!it.side_busy) return it; await new Promise((r) => setTimeout(r, 10)); } throw new Error('timeout'); };

  const r1 = await startSideChat(item.id, 'first', { run, provider: 'claude' });
  assert.equal(r1.ok, true);
  let it = await waitIdle();
  assert.deepEqual(it.side_thread.map((m) => [m.role, m.text]), [['user', 'first'], ['agent', 'answer 1']]);
  assert.equal(it.thread, undefined);
  assert.equal(it.side_session, 'S1');
  assert.ok(!calls[0].args.includes('--resume'));
  assert.match(calls[0].args[1], /NOT the pipeline coordinator/);

  await startSideChat(item.id, 'second', { run, provider: 'claude' });
  it = await waitIdle();
  assert.deepEqual(calls[1].args.slice(0, 2), ['-p', 'second']);
  assert.ok(calls[1].args.includes('--resume') && calls[1].args.includes('S1'));
  assert.equal(it.side_thread.length, 4);

  const rr = await resetSideChat(item.id);
  assert.equal(rr.ok, true);
  assert.equal(rr.item.side_thread, undefined);
});
