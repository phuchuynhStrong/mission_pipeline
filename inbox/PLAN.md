# Factory inbox — light plan (2026-12-09)

Owner: Phuc. Status: DRAFT, waiting for approval. Nothing built.
Design page: ~/brain/projects/software-factory/factory-inbox-design.html

## Goal
One local page, served by a small localhost server, that:
1. lists every escalation (a stop that waits for Phuc) and lets him answer each one in the page, many at the same time;
2. sends each answer back to the waiting agent through Orca;
3. shows an overview of the line, Runway style: which mission is at which station, which agents run now, open notices.

## Facts this plan rests on (checked 2026-12-09)
- A process outside any terminal can answer a worker question: `orca orchestration reply --id <msg> --body-file <f> --run <run> --from <coordinator handle>` — tested with a haiku worker on run_0478ae1b8737; the worker received "pineapple". VERIFIED.
- The pipeline coordinator acts on an **outside ask**: `orca orchestration send --to run:<shared> --type question` with free text; a decision on reviewer/Greptile NEEDS_USER, fix or decline, implementer failed, escalation is acted on "exactly as on the user's chat reply" (pipeline SKILL.md 0.6.0, "Outside asks"). VERIFIED.
- Mission state: `~/.claude/pipeline/<repo>/<id>.json` (stage, stages.*, attention, note, events, run_id); notices: `~/.claude/pipeline/notices.jsonl`; shared run: `~/.claude/pipeline/coordinator.json`. VERIFIED (files read).
- Live workers: `orca orchestration worker-list --environment local --run <run> --json` (state, liveness, agent, terminal). VERIFIED.

## File map
| File | Task | Purpose |
|---|---|---|
| `inbox/lib/items.mjs` (new) | 1 | Item store: create, list, get, claimAnswer, recordDelivery. Atomic writes. |
| `inbox/lib/deliver.mjs` (new) | 2 | Build and run the Orca command for one answer (execFile, no shell). |
| `inbox/lib/overview.mjs` (new) | 3 | Read missions, notices, workers into one overview object. |
| `inbox/server.mjs` (new) | 4 | HTTP on 127.0.0.1, routes, token check, SSE on file changes. |
| `inbox/public/index.html` (new) | 5 | The page: Inbox, Line, Agents, Notices. No build step. |
| `inbox/test/*.test.mjs` (new) | 1–3 | node:test unit tests. |
| `scripts/state.py` (change) | 6 | New `escalate` and `escalate-close` subcommands. |
| `scripts/state_test.py` (change) | 6 | Tests for those. |
| `skills/pipeline/SKILL.md` (change) | 7 | Every place that sets `attention` also runs `state.py escalate`; clearing attention runs `escalate-close`. |
| `commands/inbox.md` (new) | 8 | `/inbox` starts the server (by hand) and prints the URL. |
Not touched: `skills/pipeline/references/roles.md` (it has someone's uncommitted change), Orca, the app repos.

## Interfaces between tasks
Item file `~/.claude/pipeline/escalations/<item_id>.json`:
```
{ id, created, updated,
  station: "review" | "greptile" | "implementer_failed" | "escalation" | "validate" | "risk_gate" | "question",
  mission: { repo_slug, id, ticket, title },
  question, options: [string], recommendation, detail_path,
  route: { kind: "outside_ask", run_id } | { kind: "worker_reply", run_id, msg_id, from_handle },
  status: "open" | "sending" | "answered" | "delivery_failed" | "closed",
  answer: { text, at } | null,
  delivery: { ok, message_id, error, at } | null }
```
- `items.claimAnswer(id, text)` → moves open|delivery_failed → sending under a per-item lock; returns false if not claimable (double click, second tab).
- `deliver(item)` → `{ok, message_id}` or `{ok:false, error}`; never retries by itself (Orca rule: never retry on your own).
- `overview()` → `{ missions:[{id,ticket,title,stage,status,attention,note,updated,pr}], workers:[...], notices:[...], items:[...] }`.
- `state.py escalate <repo> <id> --station <s> --question <q> [--option ...] [--recommendation r] [--detail <path>] [--msg-id <m>]` prints the item id.

## Task order
1 → 2 → 3 (independent of 2) → 4 → 5; 6 → 7 after 4 works end to end; 8 last.
Parallel-safe: 2 and 3 (disjoint files). 6 can start any time.

## Answer flow
Page Send → POST /api/items/:id/answer {text} → claimAnswer → write answer → deliver:
- outside_ask: `send --to run:<run> --type question --subject "Inbox <ticket> <station>" --body-file <tmp>`, body = "Decision for <mission> (<station>): <answer>".
- worker_reply: `reply --id <msg> --run <run> --from <handle> --body-file <tmp>`.
→ status answered (or delivery_failed with the error and a Retry button). Each item runs on its own; many sends can run at once.

## Overview (Runway style)
- **Line:** the pipeline stations in order (read, validate, spec, plan, build, review, precheck, pr, risk gate, merge). Each open mission is a token at its current stage; a token that waits on Phuc has the accent ring; done missions leave the line.
- **Agents:** live workers from worker-list for the shared run: role (from the mission's dispatches), agent/model, state, age.
- **Notices:** open lines from notices.jsonl.
- Updates: fs.watch on the pipeline and escalations folders pushes an SSE event; the page then reloads /api/state. Worker list is read on each reload, cached 5 s. No timer loop in the server.

## Review focus (inputs the plan does not fix)
1. Two tabs answer the same item → only one claim wins; the other shows "already answered".
2. Orca not running or the run is gone → delivery_failed, answer kept, Retry by hand.
3. Mission done or attention cleared in chat before the answer → item closed by escalate-close; the page hides Send.
4. Other local sites POSTing to localhost → random token in ~/.claude/pipeline/inbox-token, required on every POST; bind 127.0.0.1 only.
5. Shell injection → execFile with an argument array; bodies always through --body-file.
6. Coordinator run id changes (new Binding) → item keeps its own run_id; a gone run → delivery_failed.
7. Large state folder (170+ mission files) → overview reads only open missions (stage not done/aborted).

## Test list (node:test + pytest, no UI tests)
- items: create/list; atomic write survives a crash between write and rename; claimAnswer twice → second false; two different items claimed at once → both true; delivery_failed → claimable again.
- deliver: argument arrays for both routes (no shell string); body file written and removed; Orca error → {ok:false}.
- overview: done/aborted missions skipped; attention → waiting flag; worker-list failure → workers [] and an error field.
- state.py escalate: writes a valid item; escalate-close closes open items of a mission.
- Manual end-to-end (once): a test run + haiku worker asks; answer in the page; worker reports the answer (same as the 2026-12-09 CLI test).

## Spec coverage
| Ask | Where |
|---|---|
| Answer in the page, no tab or terminal switch | Answer flow, Task 4–5 |
| Many items at the same time | claimAnswer per item, parallel deliver |
| Pipeline stops go into the inbox | Tasks 6–7 |
| Overview of agents and missions, Runway style | Overview, Task 3 and 5 |
| Start by hand, nothing runs in the background | Task 8; no timer loop |
