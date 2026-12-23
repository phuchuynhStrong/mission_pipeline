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
  "station": one of STATIONS in inbox/lib/items.mjs (the same list as scripts/state.py),
  "mission": { "repo_slug": "...", "id": "...", "ticket": "..." | null, "title": "..." },
  "question": "...", "options": ["..."], "recommendation": "..." | null, "detail_path": "<abs path>" | null,
  "route": { "kind": "outside_ask", "run_id": "run_..." }
         | { "kind": "worker_reply", "run_id": "run_...", "msg_id": "msg_...", "from_handle": "term_..." },
  "status": "open" | "sending" | "answered" | "delivery_failed" | "closed",
  "answer": { "text": "...", "at": "<ISO>" } | null,
  "delivery": { "ok": true|false, "message_id": "..." | null, "error": "..." | null, "at": "<ISO>" } | null,
  "closed_reason": "..." | null,
  "choices": [{ "id": "A3", "topic": "...", "marked": "...", "others": ["..."], "why": "..." }]   // station early_choices only
}
```
Answer text of an `early_choices` item: one line `A3: <answer>` for each choice that differs from `marked`, then free
words; `Keep the marked answers` when nothing differs. `scripts/flow_rules.py compare_answer` reads it.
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
  `{"kind":"line","id":"<YYYYMMDDTHHMMSS>-<mission id>","at",mission:{repo_slug,id,ticket,title},pr:{number,url},merged_at,merge_sha,pr_created_at,pr_open_to_merge_min,wall_minutes,agent_minutes (closed lanes),review_fix_rounds (review rows of gate-blocks.jsonl; counters.fix_review on old missions),gate_blocks ({<gate>: blocks}),risk_tier ("fast"|"full"),greptile,validate:{result (from stages.validate.verdict),phuc_verdict},risk:{agent (from stages.handoff.risk),phuc},handoff_score (stages.handoff.score),precheck_gate (stages.precheck.gate),precheck_method (stages.precheck.method: "autogate"|"wb-ai-check"|null),precheck:{...},reverted,tokens,trace:{mission_file,files_dir}}`.
  `precheck` is the normalized A/B metrics object (stages.precheck.metrics, written by `state.py precheck-metrics`), always with every key:
  `{method, surface: field|web|both|null, kind: bug|feature|null, duration_sec, phase_sec:{setup_build, unit_tdd, e2e_walk, report}, cases_planned, cases_run (passed+failed), cases_passed, cases_failed, cases_blocked, cases_not_covered (result not-run/skipped), expecteds_covered_pct, platforms:[...], defect_patterns_checked, ui_audit_suspects, bugs_found (failed cases with class bug-app), ui_defects_found, false_positives (failed cases with class test-drift or flaky), blocked_reason, fix_rounds_triggered (counters.fix_precheck), qa_escapes (null at add time)}`.
  A number we could not read is null. Older lines have no `precheck_method` / `precheck` keys.
  Older lines have no `gate_blocks`: `health()` counts them from gate-blocks.jsonl on read and takes the larger `review_fix_rounds` (the log is not changed).
  A gate-blocks.jsonl row is `{at, slug, id, ticket, gate, round, line, report, fix_request, user_text, findings:[...]}`; `findings` = the open FIX and DECISION findings of the report (rows before 2026-12-22 have neither of the last two).
  The same mission and merge_sha again prints the existing id and writes nothing.
- Set row: `{"kind":"set","id":<line id>,"at","field","value"}`. Fields and values (both writers check them):
  `risk.agent`, `risk.phuc`: Low|Medium|High|null · `validate.result`: clear|paused|null · `validate.phuc_verdict`: right|wrong|null ·
  `reverted`: {at, sha, note} or null · `tokens`: integer ≥ 0 or null · `precheck.qa_escapes`: integer ≥ 0 or null (bugs QA found after the merge that the precheck missed; the fold creates `precheck` on an older line). Readers fold rows in file order and skip bad rows.

## Later fixes — scripts/later_fixes.py
- File: `<PIPELINE_HOME>/later-fixes.json`, written only by `mission_ops.py later-fixes [--days 14] [--no-fetch] | --not-a-defect <sha>` (under `later-fixes.lock`, by replace):
  `{"updated", "not_a_defect":[sha], "lines":{<metrics line id>:{days, merged_at, complete, error: null|text, fixes:[{sha, title, at (time it landed on the base), lines, mission: id|null (outside the factory)}]}}}`.
- The fixes come from `origin/<base>` and the default branch, for each of them that has the merge; a cherry-pick to both is one fix. `at` = its first landing.
  The command fetches into `refs/later-fixes/<branch>` of the clone and changes no other ref.
- `complete` = the window has passed and both branches are new enough; such a line is not read again (only when `--days` differs). `error` = the mission cannot be read now; it is in no count.
- `readLaterFixes(home) → doc|null`, `laterFixesSummary(lines, doc) → {complete, with_fix, open, unreadable, detail (the text of the tile), pct|null (null below 10 complete missions), days|null, updated|null, rows:[{line_id, mission|null, complete, fixes:[... + url|null]}]}`.
  `not_a_defect` commits are in no count and in no row. All merges count, no 30-day window. The hub has no `later_fixes`: the page then shows no tile.

## Precheck A/B — scripts/state.py
- Mission `stages.precheck`: `{status, method: ""|"autogate"|"wb-ai-check", worker, path, gate, post, metrics: {}}`.
- `state.py precheck-pick <slug> <id> [--method M]`: prints the method. A mission with a method keeps it (no cursor move). Else `--method`, or the round-robin cursor `precheck_rr` in coordinator.json (unset → autogate, then it flips each pick). `--method` never moves the cursor. Exit 3: no mission.
- `state.py precheck-metrics <slug> <id> --from <json> [--duration-sec N] [--surface S] [--kind K]`: reads precheck.json (`schema: "precheck/v1"`) or autogate.json, prints and stores the `precheck` object above in `stages.precheck.metrics`. Both files: `cases[]` with `result` passed|failed|blocked|not-run and `class`; `expecteds[]` with `cases` (or a case `expectedId`); `gate`, `gateReasons`. Optional keys read in snake_case or camelCase: `method`, `surface`, `kind`, `duration_sec`, `phase_sec`, `platforms`, `expecteds_covered_pct`, `defect_patterns_checked`, `ui_audit_suspects`, `ui_defects` / `ui_defects_found`, `blocked_reason` (a list counts its items). With no `surface` it comes from the case surfaces (flutter → field, web → web, both → both); no `kind` → the mission kind. Exit 3: no mission, unreadable JSON.
- `state.py metrics precheck-compare [--surface] [--kind] [--json]`: the method summary below, per method, all lines.

## Proposals
- `<PIPELINE_HOME>/proposals/<id>.json`: `{id, created, updated, title, why, evidence:[line ids], target, diff_path, draft_eval_path|null, status: needs_review|approved|rejected, decision:{at, note}|null, dispatch:{at, ok, repo, mode, message_id, error}|null}`.
- Written by `state.py proposal add` (from `/factory-weekly`, started by hand or via `POST /api/health/weekly-audit`). Decided once: `state.py proposal decide` or `POST /api/proposals/<id>/decide`. Passing `dispatch: true` with `decision: "approved"` also dispatches a self-mission PR via the `/api/launch` path and records `dispatch`.

## inbox/lib/health.mjs
- `readMetrics(home) → lines` (oldest first), `setMetric(home, id, field, value) → line` (NOT_FOUND / BAD_VALUE), `failuresOf(line) → [{station, cause}]`,
  `summarize(lines, nowMs) → {n, total, enough (n ≥ 20), window_days: 30, strip:[{key,label,value|null,unit,detail,series}], failures:[{station,cause,count,line_ids,last}]}`,
  `readEvals(dir = EVALS_DIR or ~/brain/evals) → [{name, runs:[{run,passed,total,pct}]}]` (newest run first; a run's score is its last "X/Y = N%"),
  `listProposals(home)`, `decideProposal(home, id, decision, note)` (NOT_FOUND / NOT_DECIDABLE / BAD_VALUE), `health({home, evals, now}) → {lines (newest first), summary, evals, gate_blocks, precheck_ab, later_fixes}`.
- `precheckAbSummary(lines) → {methods, by_surface:{field|web|both: methods}, by_kind:{bug|feature: methods}, by_filter:{"<all|field|web|both>|<all|bug|feature>": methods}, rows:[{id, at, mission, method, gate, surface, kind, duration_sec, bugs_found, ui_defects_found, false_positives, qa_escapes, expecteds_covered_pct}]}`.
  Every line whose `precheck_method` is autogate or wb-ai-check counts (all time, no 30-day window). `methods` = `{autogate: S, "wb-ai-check": S}`; `methodSummary(lines) → S` =
  `{runs, median_duration_sec, median_phase_sec:{setup_build, unit_tdd, e2e_walk, report}, bugs_found, avg_bugs_per_run, ui_defects_found, false_positives, qa_escapes (null when no line has one), median_coverage_pct, green_rate, red_rate, blocked_rate, human_interrupt_rate, bugs_per_hour}`.
  Rates are whole percents of runs from `precheck_gate` (GREEN or skipped = green; human interrupt = any gate but GREEN/skipped, as SKILL.md 8b stops the mission then). `bugs_per_hour` = bugs of the timed runs / their hours. Same numbers as `state.py precheck-compare`.

## Routes (phase 2)
- `GET /api/health` (adds `precheck_ab` and `later_fixes`; the older keys are unchanged), `GET /api/proposals` (token like other GETs).
- `POST /api/metrics/<id>/set {field, value}` → 200 {line} | 400 | 404. `POST /api/proposals/<id>/decide {decision, note, dispatch?, repo?, base_branch?, autopilot?, machine_id?, queue?}` → 200 {proposal, dispatch?} | 400 | 404 | 409. `POST /api/health/weekly-audit {days?, repo?, machine_id?}` → 200 {ok, days, message_id} | 409 | 502.

## Review UX Extensions (Plannotator-inspired)
All extensions are 100% backwards-compatible with existing item JSON files and Flutter mobile clients.

### 1. Detail Snapshots & Stale-Artifact Detection
- On `createItem()` or `scripts/state.py escalate ... --detail <path>`, when `detail_path` points to a readable regular file (`<= 5 MB`), a binary-safe frozen copy is atomically written to `<PIPELINE_HOME>/escalations/<id>.snapshot` and recorded on the item JSON as optional:
  `detail_snapshot: { "sha256": "<64 hex>", "size": <bytes>, "file": "<id>.snapshot", "captured_at": "<ISO>" }`.
- `GET /api/items/<id>/detail`:
  - Query `?version=current` (default) serves the live `detail_path`; `?version=sent` serves the frozen snapshot (`404 no_snapshot` if unavailable).
  - Query `?meta=1` returns JSON `{ detail_path, filename, kind, content_type, stale, snapshot_available, live_exists, sent_sha256, current_sha256, captured_at, version }`.
  - Response headers on content responses: `X-Detail-Version`, `X-Detail-Stale` (`"1"`|`"0"`), `X-Detail-Snapshot-Available` (`"1"`|`"0"`), `X-Detail-Filename`, and when available `X-Detail-Current-Sha256`, `X-Detail-Sent-Sha256`, `X-Detail-Captured-At`, `X-Detail-Live-Missing`.
  - Supports image MIME types (`.png`, `.jpg`, `.jpeg`, `.webp`, `.gif`, `.svg`) with `Content-Security-Policy: default-src 'none'; sandbox` and `X-Content-Type-Options: nosniff`.

### 2. Draft Inline Annotations (Line-Anchored & Image Pins)
- `POST /api/items/<id>/answer` and `POST /api/items/<id>/discuss` accept optional `annotations: [...]`:
  - Line-anchored: `{ "kind": "line", "file": "...", "line_start": 12, "line_end": 15, "quote": "...", "comment": "...", "version": "sent"|"current" }`.
  - Image pin: `{ "kind": "image_pin", "file": "...", "x_pct": 42.5, "y_pct": 68.2, "pin": 1, "comment": "...", "version": "sent"|"current" }`.
- Persisted on `item.answer.annotations` (for answer) or `item.thread[i].annotations` (for discuss) only when non-empty.
- Formatted into delivered message bodies via `deliver.mjs` `formatAnnotations()` in both `bodyText()` and `discussBody()`.

### 3. Guided Review Artifact (`guided_review.json`, schema `guided-review/v1`)
```json
{
  "schema": "guided-review/v1",
  "title": "Optional title",
  "summary": "Optional summary",
  "diff_path": "optional/path/to/changes.diff",
  "sections": [
    {
      "id": "sec-1",
      "title": "1. Core changes",
      "summary": "Why these files changed together",
      "files": [
        { "path": "src/foo.mjs", "hunks": ["@@ -1,4 +1,6 @@"], "note": "Optional walkthrough note" }
      ]
    }
  ]
}
```
- Helper: `inbox/lib/guided_review.mjs` (`parseUnifiedDiff`, `parseGuidedReview`, `verifyGuidedReviewCoverage`).
  - `verifyGuidedReviewCoverage(review, diffText)` returns `{ total_diff_files, covered_files, uncovered_files, unknown_files, verified, sections, uncovered_diffs }` where `verified` is `true` iff `uncovered_files.length === 0 && unknown_files.length === 0`.
- Routes (token-protected, enforcing `allowedMissionRoots`):
  - `GET /api/items/<id>/guided-review[?version=sent|current]` → `200 { review, coverage, diff_found, diff_path, version }`.
  - `GET /api/missions/<slug>/<id>/guided-review[?idx=<n>]` → `200 { review, coverage, diff_found, diff_path }`.

### 4. Structured / Visual Options & Option Images
- `item.options` accepts plain strings (`string[]`) AND/OR structured option objects `{ "label": "...", "image_path": "<abs path>", "caption": "..." }`.
- `scripts/state.py escalate` supports `--option-json '<json object or array>'` alongside `--option`.
- `GET /api/items/<id>/option-image?idx=<n>` serves option `n`'s image enforcing `allowedRoots`, image MIME allowlist (`415` otherwise), size limit (`<= 10 MB`), `nosniff`, and strict sandbox CSP.

### 5. Auto-Start Inbox Server (Disabled)
- `scripts/state.py escalate` no longer auto-starts a local `inbox/server.mjs` (`maybe_autostart_inbox()` returns `False`); Fleet Hub + Mac Bridge is used instead.
- When `INBOX_AUTOSTART=1` is passed explicitly to `inbox/server.mjs`, it still uses `deliver.mjs` `resolveSenderTerminal()` as a fallback for headless `outside_ask` sends.

### 6. Missionless Escalations, Notice Pushes & Coordinator Chat
- **Missionless escalations**: `station: "coordinator"` (added to `STATIONS` in both `scripts/state.py` and `inbox/lib/items.mjs`), `mission: null`, optional `title: string`.
  - Created via `state.py escalate --general --question <q> [--title <t>] [--station <s>] [--option <o>]...` (reads `run_id` from `coordinator.json`; dedups only identical open questions with no answer).
  - Closed via `state.py escalate-close --general [--item <id>] [--reason <r>]`.
- **Coordinator chat**: persistent file `<PIPELINE_HOME>/coordinator-chat.json` with `{ updated, discussing, thread: [{ id, role: "user"|"agent", text, at, status?, message_id?, in_reply_to?, error? }] }` (capped to 200 messages).
  - CLI: `state.py chat post|reply (--text <t> | --file <p> | --stdin) [--role agent|user]` and `state.py chat show [--limit <n>]`.
  - HTTP: `GET /api/coordinator/chat[?machine=<id>]` and `POST /api/coordinator/chat { text, machine_id? }` (local send or hub relay command `message_coordinator`).
  - Synced by Mac Bridge (`TOP_LEVEL_SYNC_FILES` includes `coordinator-chat.json`); reply polling handled by `inbox/lib/discuss_replies.mjs`.
  - Included in `overview()` and aggregated across machines in `hubOverview()` as `coordinator_chat`.
- **Push notification prefs**: `DEFAULT_DEVICE_PREFS` adds `notices: true` and `coordinator_chat: true`. `dispatchFleetNotifications()` dispatches pushes for new open `notices.jsonl` entries (`kind: "notice"`) and new/recent `coordinator_chat` agent messages (`kind: "coordinator_chat"`).

## Inkdrop-Inspired UX Extensions (Phases 1–4)
All extensions are 100% backwards-compatible with existing item JSON files, `scripts/state.py`, `deliver.mjs`, and Flutter mobile clients.

### 1. Direct-Edit + Auto-Diff Handoff (`inbox/lib/doc_edit.mjs`)
- Editable-doc allowlist: only Markdown files (`.md`, `.markdown`, `.mdx`) inside `allowedMissionRoots` (never `.diff`, `.patch`, raw code, HTML, or images).
- `GET /api/items/<id>/detail?meta=1` adds `editable: true|false`, `checklist: { done, total, items } | null`, and `owner_meta: { risk?, verdict? } | null`. Content responses include header `X-Detail-Editable: "1"|"0"`.
- `POST /api/items/<id>/detail-edit` (token-protected via `X-Inbox-Token`) accepts `{ content, base_sha256, note?, action: "save" | "answer" | "discuss", annotations? }`:
  - Rejects non-Markdown (`403 not_editable`), paths outside `allowedMissionRoots` (`403 forbidden_path`), and stale `base_sha256` (`409 conflict` with `current_sha256`).
  - Atomically writes the updated Markdown file and saves `<PIPELINE_HOME>/escalations/<id>.rev-<n>.md`.
  - Computes a unified diff (`detail_snapshot` → edited doc) and, for `answer` / `discuss`, persists `doc_diff` and formats it via `deliver.mjs` `formatDocDiff()` in `bodyText()` / `discussBody()`.

### 2. Triage Status & Pinning (`inbox/lib/items.mjs`)
- Optional item JSON fields (defaulting cleanly when absent, leaving `status` untouched):
  - `triage_status`: `"active"` (default) | `"on_hold"`
  - `pinned`: `boolean` (`listItems()` sorts pinned items first, then newest `created` first).
- `PATCH /api/items/<id>/triage` (token-protected via `X-Inbox-Token`) accepts `{ triage_status?, pinned? }` → `200 { item }` | `400` | `404`.

### 3. Interactive Owner Page Checklists (`inbox/lib/doc_edit.mjs`, `inbox/lib/overview.mjs`)
- `overview()` enriches Markdown-backed items inside allowed roots with `checklist: { done, total }` when `total > 0`.
- `POST /api/items/<id>/checklist-toggle` (token-protected via `X-Inbox-Token`) accepts `{ line_index, checked, base_sha256 }`:
  - Verifies `base_sha256` (`409` on mismatch) and exact GFM task line outside fenced code blocks (`400` otherwise), flipping only `[ ]` ↔ `[x]` without reformatting the rest of the file.

### 4. Workspace Search & Qualifiers (`inbox/lib/search.mjs`)
- `GET /api/search?q=...` (token-protected) parses Inkdrop-style qualifiers (`station:<name>`, `repo:<slug>`, `status:<open|active|on_hold|answered|closed|delivery_failed>`) plus free-text terms across items, missions, and Markdown artifact headings strictly inside `allowedMissionRoots`.

