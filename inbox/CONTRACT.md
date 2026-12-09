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
  "station": "review" | "greptile" | "implementer_failed" | "escalation" | "validate" | "risk_gate" | "question" | "precheck",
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
- `overview({workerList = default}) → { generated, missions:[...], workers:[...], workers_error, notices:[...], items:[...], epics:[...] }`
  - missions: every mission file whose stage is not "done"/"aborted", plus done/aborted ones whose `updated` is at most 14 days old (RECENT_MS): `{repo_slug,id,ticket,title,stage,status:stages[stage].status,waiting:Boolean(attention)||status==="waiting_user", attention, note, updated, pr:{number,url}|null, run_id, stages_order:[keys of stages in file order], terminal, created, greptile:string|null, epic:string|null, waits_for:[ids], merged:boolean}`
  - epics: `inbox/lib/epic.mjs` epicView of each `epics/<slug>/<id>.json` (open, plus done/aborted ones updated within RECENT_MS); the `epics` folder is never a mission repo.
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

## inbox/lib/epic.mjs (design docs/superpowers/specs/2026-12-10-epic-missions-design.md, 6.8)
- `readEpics(home, nowMs) → raw epic records` (open + closed within RECENT_MS; bad JSON skipped).
- `epicView(e, missionViews) → {repo_slug, id, ticket, title, status, children:[{id, ticket, title, stage, merged, waits_for, waiting, terminal}] (epic order; a missing mission has stage null), merged, waits (children at queue with waits), updated, terminal}`.
- `wavesOf(children) → {id: wave}`: 1 + the longest chain of waits_for inside the epic; unknown ids ignored; a loop is capped.
- `epicDetail(slug, id, {home}) → null | {epic, events:[{at,text}], order:{ready (status building|done), waits:[{from, to, why (order.json[from].why or "")}]}, waves, artifacts:[{label, kind:"path", value}]}`. Reads only `epics/<slug>/<id>.json`, the children's mission files and `files/<slug>/<id>/order.json`.

## Route
- `GET /api/epics/<slug>/<id>` (token like the other GETs) → 200 epicDetail | 404 | 405 for other methods.
- `GET /api/missions/<slug>/<id>` (token like the other GETs) → 200 missionDetail | 404 | 405 for other methods. No local file is served; artifact paths are text.

## Metrics log (phase 2) — plan: inbox/PLAN-phase2.md
- File: `<PIPELINE_HOME>/metrics.jsonl`, append-only. Writers: `state.py metrics add|set` and the server (`set` rows only).
- Line row (written by `state.py metrics add <slug> <id> --merged-at --merge-sha [--pr-created-at]` in Finish step 5):
  `{"kind":"line","id":"<YYYYMMDDTHHMMSS>-<mission id>","at",mission:{repo_slug,id,ticket,title},pr:{number,url},merged_at,merge_sha,pr_created_at,pr_open_to_merge_min,wall_minutes,agent_minutes (closed lanes),review_fix_rounds (counters.fix_review),greptile,validate:{result (from stages.validate.verdict),phuc_verdict},risk:{agent (from stages.handoff.risk),phuc},handoff_score (stages.handoff.score),precheck_gate (stages.precheck.gate),reverted,tokens,trace:{mission_file,files_dir}}`.
  The same mission and merge_sha again prints the existing id and writes nothing.
- Set row: `{"kind":"set","id":<line id>,"at","field","value"}`. Fields and values (both writers check them):
  `risk.agent`, `risk.phuc`: Low|Medium|High|null · `validate.result`: clear|paused|null · `validate.phuc_verdict`: right|wrong|null ·
  `reverted`: {at, sha, note} or null · `tokens`: integer ≥ 0 or null. Readers fold rows in file order and skip bad rows.

## Proposals
- `<PIPELINE_HOME>/proposals/<id>.json`: `{id, created, updated, title, why, evidence:[line ids], target, diff_path, status: needs_review|approved|rejected, decision:{at, note}|null}`.
- Written by `state.py proposal add` (from `/factory-weekly`, started by hand). Decided once: `state.py proposal decide` or the page. Approving records the decision only.

## inbox/lib/health.mjs
- `readMetrics(home) → lines` (oldest first), `setMetric(home, id, field, value) → line` (NOT_FOUND / BAD_VALUE), `failuresOf(line) → [{station, cause}]`,
  `summarize(lines, nowMs) → {n, total, enough (n ≥ 20), window_days: 30, strip:[{key,label,value|null,unit,detail,series}], failures:[{station,cause,count,line_ids,last}]}`,
  `readEvals(dir = EVALS_DIR or ~/brain/evals) → [{name, runs:[{run,passed,total,pct}]}]` (newest run first; a run's score is its last "X/Y = N%"),
  `listProposals(home)`, `decideProposal(home, id, decision, note)` (NOT_FOUND / NOT_DECIDABLE / BAD_VALUE), `health({home, evals, now}) → {lines (newest first), summary, evals}`.

## Routes (phase 2)
- `GET /api/health`, `GET /api/proposals` (token like other GETs).
- `POST /api/metrics/<id>/set {field, value}` → 200 {line} | 400 | 404. `POST /api/proposals/<id>/decide {decision, note}` → 200 {proposal} | 400 | 404 | 409.
