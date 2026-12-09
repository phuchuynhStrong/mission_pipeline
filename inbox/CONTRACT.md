# Factory inbox — contract shared by all tasks

Read inbox/PLAN.md first. This file fixes the exact interfaces. Do not change them without saying so in your report.

## Paths
- PIPELINE_HOME = env `PIPELINE_HOME` or `~/.claude/pipeline`. Tests MUST set it to a temp dir; never write to the real ~/.claude/pipeline in tests.
- Items: `<PIPELINE_HOME>/escalations/<item_id>.json`. Token: `<PIPELINE_HOME>/inbox-token`.
- Missions: `<PIPELINE_HOME>/<repo_slug>/<mission_id>.json` (existing files written by scripts/state.py). Notices: `<PIPELINE_HOME>/notices.jsonl`. Shared run: `<PIPELINE_HOME>/coordinator.json` (read the run id and the coordinator terminal handle through `python3 -I scripts/state.py run` semantics: look at that script for the field names; do not guess).

## Item JSON (one file per item, UTF-8, 2-space indent)
```
{
  "id": "<YYYYMMDDTHHMMSS>-<mission_id>-<station>-<4 hex>",
  "created": "<ISO 8601 with offset>", "updated": "<ISO>",
  "station": "review" | "greptile" | "implementer_failed" | "escalation" | "validate" | "risk_gate" | "question",
  "mission": { "repo_slug": "...", "id": "...", "ticket": "..." | null, "title": "..." },
  "question": "...", "options": ["..."], "recommendation": "..." | null, "detail_path": "<abs path>" | null,
  "route": { "kind": "outside_ask", "run_id": "run_..." }
         | { "kind": "worker_reply", "run_id": "run_...", "msg_id": "msg_...", "from_handle": "term_..." },
  "status": "open" | "sending" | "answered" | "delivery_failed" | "closed",
  "answer": { "text": "...", "at": "<ISO>" } | null,
  "delivery": { "ok": true|false, "message_id": "..." | null, "error": "..." | null, "at": "<ISO>" } | null,
  "closed_reason": "..." | null
}
```
Writes are atomic: write `<file>.tmp-<pid>-<rand>` in the same folder, then rename.

## inbox/lib/items.mjs (ES module, Node 24 built-ins only)
- `createItem(fields) → item` (fills id, created, updated, status "open", answer/delivery null)
- `listItems({status?}) → item[]` newest first; skips unreadable files (no throw)
- `getItem(id) → item | null`
- `claimAnswer(id, text) → {ok:true,item} | {ok:false, reason:"not_found"|"not_claimable"}` — only from open or delivery_failed; sets status "sending" and answer. Must be safe when called twice at the same time for the same id in one process (in-memory per-id lock) AND across processes (use an exclusive lock file `<id>.lock` created with flag "wx"; remove it after; a lock older than 30 s may be broken).
- `recordDelivery(id, {ok, message_id, error}) → item` → status answered or delivery_failed
- `closeItem(id, reason) → item`; `closeMissionItems(repo_slug, mission_id, reason) → count` (open/delivery_failed only)

## inbox/lib/deliver.mjs
- `buildCommand(item, bodyFile) → {cmd:"orca", args:[...]}` (pure, no shell):
  - outside_ask: `orchestration send --to run:<run_id> --type question --subject "Inbox <ticket or id> <station>" --body-file <bodyFile> --json`
  - worker_reply: `orchestration reply --id <msg_id> --run <run_id> --from <from_handle> --body-file <bodyFile> --json`
- `bodyText(item) → string`: outside_ask: "Decision for mission <id> (<ticket>), station <station>: <answer text>" + a second line "Question was: <question>"; worker_reply: the answer text only.
- `deliver(item, {run = execFile wrapper}) → {ok, message_id, error}`: writes the body to a temp file, runs the command (timeout 30 s), parses JSON `result.messageId`, deletes the temp file. Never retries. The ORCA executable is env `ORCA_CLI_COMMAND` or "orca".

## inbox/lib/overview.mjs
- `overview({workerList = default}) → { generated, missions:[...], workers:[...], workers_error, notices:[...], items:[...] }`
  - missions: every mission file whose stage is not "done"/"aborted", plus done/aborted ones whose `updated` is at most 14 days old (RECENT_MS): `{repo_slug,id,ticket,title,stage,status:stages[stage].status,waiting:Boolean(attention)||status==="waiting_user", attention, note, updated, pr:{number,url}|null, run_id, stages_order:[keys of stages in file order], terminal, created, greptile:string|null}`
  - workers: from `orca orchestration worker-list --environment local --run <run> --json` for each distinct run_id of open (not terminal) missions; each `{run_id, dispatch_id, state, liveness, agent, terminal, mission_id (match dispatch_id against mission.dispatches), role:null}`; cache 5 s; on failure workers [] and workers_error set.
  - notices: open notices from notices.jsonl (look at state.py cmd_notice for the format; do not guess).
  - items: listItems().

## scripts/state.py (Python, stdlib)
- `state.py escalate <slug> <id> --station <s> --question <q> [--option <o>]... [--recommendation <r>] [--detail <path>] [--msg-id <m> --from-handle <h>]` → writes one item (route outside_ask with the mission's run_id; worker_reply when --msg-id given) in exactly the JSON above, prints the item id. Same PIPELINE_HOME rule (state.py already has a home setting: reuse it).
- `state.py escalate-close <slug> <id> [--reason r]` → closes every open/delivery_failed item of that mission, prints the count.

## Lane events (scripts/state.py lane) — plan: inbox/PLAN-missions.md
A lane event is a mission event with a `lane` key:
`{"at": ISO, "text": "lane start reader stopjob", "lane": {"phase": "start"|"end", "role", "name", "dispatch": id|null, "outcome": null|"succeeded"|"failed"|"closed"}}`
- `state.py lane <slug> <id> start --role R --name N [--dispatch D]`: exit 3 when the same lane (same dispatch, else same role+name) is open.
- `state.py lane <slug> <id> end (--dispatch D | --role R --name N) [--outcome succeeded|failed]`: exit 4 when no open lane matches.
- `set ... settled+=D` ends the open lane of D (succeeded). `done` / `abort` end every open lane (closed).

## inbox/lib/mission.mjs
- `missionDetail(slug, id, {home, listItems, now}) → null | { mission (overview mission view), events:[{at,text,lane?:true}], lanes:[{role,name,dispatch,start,end|null,outcome}], waits:[{item_id,station,start,end|null}], items:[items of this mission], artifacts:[{label, kind:"url"|"path", value}], timeline }`. null for a slug/id outside `^[A-Za-z0-9][A-Za-z0-9_.-]*$`, the `files`/`escalations` folders, a missing file or bad JSON.
- `layoutTimeline({lanes, waits, to}) → {height, columns:[{role, slots}], bars:[{role,slot,name,dispatch,start,end|null,y1,y2,open,outcome,duration}], bands:[{kind:"wait"|"idle"|"skip", y1, y2, label}], ticks:[{y,label}]}`. Quiet stretch over 20 min → 36 px band (wait when an inbox item was open, else idle); active stretch over 60 min → 48 px "skip" band; bars at least 6 px.

## Route
- `GET /api/missions/<slug>/<id>` (token like the other GETs) → 200 missionDetail | 404 | 405 for other methods. No local file is served; artifact paths are text.
