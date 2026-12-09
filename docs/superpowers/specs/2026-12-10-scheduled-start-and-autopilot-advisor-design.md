# Scheduled start & auto-pilot advisor

Date: 2026-12-10. Status: draft for Phuc's approval.

## 1. Intent

Today every mission or epic starts immediately when sent to the pipeline, and every keypoint
(`validate` UNCLEAR, `review` / `greptile` / `ui_review` NEEDS_USER, `precheck` non-GREEN,
`risk_gate` Medium/High, `implementer_failed`, `recheck` SPEC_STALE, `epic_wait`, `qa_confirm`)
stops the mission until Phuc answers in the Factory Inbox or terminal.

When Phuc wants to queue a mission or epic to run later (e.g. overnight) or let it clear
routine stops without waking him, he should be able to—from the Factory Inbox, opt-in per
mission or epic:

1. **Schedule a start time** instead of starting immediately.
2. **Enable auto-pilot**, which routes keypoints to a dedicated **Advisor** terminal (Claude
   Fable 5.2, medium effort) scoped to that mission or epic, with a clean fallback to Phuc when
   the Advisor is unsure or hits a loop cap.

## 2. Goals, non-goals, anti-goals

Goals
- Send a mission (ticket or free-text) or epic (Linear ticket with children) from the Factory
  Inbox UI with `Now` or `Start at <datetime>` and an `Auto-pilot` toggle (off by default).
- Scheduled items fire via `watchdog.py` even when the Factory Inbox server is stopped.
- One Advisor terminal per epic (shared by all its children) or per standalone mission,
  spawned lazily on the first keypoint and reused across subsequent keypoints until Finish/Abort.
- Auto-pilot covers **all** keypoint stations, with an explicit `ESCALATE_HUMAN` verdict and
  per-station / per-mission loop caps.
- Full audit trail of Advisor decisions in the Factory Inbox and mid-flight auto-pilot toggle.

Non-goals (v1)
- Recurring / cron schedules. One-shot `start_at` only.
- A single global Advisor shared across unrelated missions.
- Auto-merging PRs. Merges always stay with Phuc; at `risk_gate`, an Advisor decision of
  `I will merge` only clears the stop into Phuc's ready-to-merge queue.
- CLI flags on `/pipeline` for scheduling. Both features are configured in the Factory Inbox
  (though the coordinator accepts `autopilot: true` in outside asks).

Anti-goals (a failure even if it works)
- The coordinator reads a detail HTML page, review report, spec, or Advisor rationale. It still
  acts only on file paths, one-line verdicts, and script exit codes (`SKILL.md` intro rule).
- A scheduled item fires twice (duplicate missions/epics).
- An auto-pilot mission loops forever on `Fix` / `Retry` while unattended.
- The coordinator uses `orca terminal send` to talk to the Advisor (denied by coordinator
  settings; all communication uses `orca orchestration worker-start` / `worker_done`).

## 3. Constraints

- All mission/epic state goes through `state.py`; no Write or Edit tool under `~/.claude/pipeline`.
- `schedules` joins the non-repo directory skip list everywhere `~/.claude/pipeline` is scanned:
  `scripts/state.py` (`NOT_SLUGS`), `inbox/lib/overview.mjs` (`NOT_MISSION_DIRS`),
  `inbox/lib/mission.mjs`, and `hooks/register.tsx`.
- Factory Inbox stays Node built-ins only (`inbox/server.mjs`), atomic file writes + lock files
  matching `inbox/lib/items.mjs`.
- Advisor runs in a plain Claude terminal with Fable 5.2 and `medium` effort (no custom agent
  wrapper; just `--agent claude --model <fable-5.2-id> --effort medium --keep-open`).

## 4. Decisions (Phuc, 2026-12-10)

- **D1. Advisor scope:** One Advisor terminal per epic (shared by its children) or per standalone
  mission.
- **D2. Station coverage:** All keypoints are routed to the Advisor when `autopilot` is on,
  with `ESCALATE_HUMAN` + loop caps as safety rails.
- **D3. Entry point:** Configured per mission/epic in the Factory Inbox (opt-in; not default for
  every mission).
- **D4. Advisor runtime:** Plain Claude terminal running Fable 5.2, medium effort (no custom agent).

## 5. Design

### 5.1 Scheduled start (`~/.claude/pipeline/schedules/<id>.json`)

Schedules live in their own folder instead of pre-creating a mission/epic JSON because at
schedule time we do not yet know whether a Linear ticket has children (epic vs. single mission),
and ticket text or children may still be edited before `start_at`.

Record schema:

```json
{
  "id": "sched-20261210T230000-a1b2",
  "ticket": "WBS-15461",
  "prompt": "",
  "repo": "/abs/path/to/repo",
  "repo_slug": "field-app",
  "base_branch": "",
  "autopilot": true,
  "start_at": "2026-12-10T23:00:00+07:00",
  "status": "scheduled",
  "created": "2026-12-10T02:35:00+07:00",
  "updated": "2026-12-10T02:35:00+07:00",
  "sent_at": null,
  "message_id": null,
  "error": null
}
```

Status values: `scheduled` | `sending` | `sent` | `failed` | `missed` | `canceled`.

Triggering in `scripts/watchdog.py` (which already runs every 60s via `launchd`):
1. On each tick (after verifying the coordinator is alive and not paused), scan
   `~/.claude/pipeline/schedules/*.json` for `status == "scheduled"` and `start_at <= now`.
2. **Mac sleep grace window:** If `now - start_at > 5 hours` (configurable `SCHEDULE_GRACE_MS`),
   do not fire unexpectedly; transition `status` → `missed` and add a board notice
   (`schedule <id> (<ticket>) missed start_at <time>; click Start now in Inbox`).
3. Otherwise acquire an exclusive file lock (`<id>.lock`), re-read to confirm
   `status == "scheduled"`, atomically set `status = "sending"`, and run:
   ```text
   orca orchestration send --to run:<shared> --type question \
     --subject 'Scheduled start <ticket-or-id>' --body-file <tmp> --json
   ```
   Body format:
   ```text
   Start pipeline from schedule <id>:
   ticket: <ticket> (or prompt: <text>)
   repo: <repo>
   base_branch: <base_branch or default>
   autopilot: true|false
   ```
   *(Note: `watchdog.py` runs outside an Orca terminal, so `orca orchestration send` must pass
   `--from` or use a valid sender; verify during implementation whether `watchdog.py` should
   pass `--from <coordinator_or_inbox_handle>` or whether Orca accepts `--from` from launchd.
   Fallback if launchd cannot send without a terminal: `watchdog.py` writes a trigger file or
   uses `orca` CLI's non-terminal sender flag—verified before coding.)*
4. On exit 0 + `messageId`: set `status = "sent"`, `sent_at = now`, `message_id = <id>`.
   On failure: set `status = "failed"`, `error = <msg>`, and add a board notice.
5. **Epic timing:** Child discovery (`SKILL.md` E1) runs at **start time** when the coordinator
   handles the ask, so edits made in Linear before `start_at` are picked up.

### 5.2 Factory Inbox UI & API (`inbox/`)

New endpoints in `inbox/server.mjs` (all protected by the existing `x-inbox-token` header and
localhost origin check):

- `GET /api/repos` — runs `orca repo list --json` (5s cache) and returns registered repos
  (`[{ name, path, default_branch }]`).
- `POST /api/launch` — body `{ ticket?, prompt?, repo, base_branch?, start_at?, autopilot? }`:
  - Validates `repo` is in registered repos and either `ticket` or `prompt` is non-empty.
  - If `start_at` is omitted/null (**Start now**): sends `orca orchestration send --to run:<shared>`
    directly from the Inbox server's Orca terminal (same path as `deliver.mjs`), returning
    `{ ok: true, mode: "now", message_id }`.
  - If `start_at` is set (**Schedule**): validates ISO timestamp is in the future, writes
    `schedules/<id>.json` with `status: "scheduled"`, returning `{ ok: true, mode: "scheduled", schedule }`.
- `POST /api/schedules/:id/start-now` — locks schedule (`scheduled` | `missed` | `failed`),
  delivers immediately via `deliver.mjs`, marks `sent`.
- `POST /api/schedules/:id/cancel` — locks schedule (`scheduled` | `missed`), marks `canceled`.
- `POST /api/schedules/:id/update` — updates `start_at` and/or `autopilot` while `scheduled` or `missed`.
- `POST /api/missions/:slug/:id/autopilot` and `POST /api/epics/:slug/:eid/autopilot` — body
  `{ autopilot: boolean }`; sends an `outside_ask` to the coordinator to toggle `autopilot`
  mid-flight (so the coordinator remains the sole writer of mission/epic state).
- `GET /api/state` — gains `schedules`: all `scheduled` / `sending` / `missed` / `failed` items
  plus `sent` / `canceled` items from the last 7 days.

UI additions in `inbox/public/index.html`:
- **"New" button** in the top bar opening a launch modal:
  - Ticket ID or free-text mission description
  - Repo dropdown + optional base branch
  - Start mode: `Now` (default) or `Schedule` (local datetime picker)
  - `Auto-pilot (Advisor)` checkbox (off by default)
- **Scheduled section** at the top of the Missions view showing queued items with countdown,
  `autopilot` chip, and `Start now` / `Cancel` / toggle buttons.
- **Auto-pilot chip & toggle** on open mission and epic detail pages.
- **Advisor audit trail** in the Mission detail view (and an "Advisor" filter/badge on closed
  escalation items) showing every keypoint the Advisor resolved, its decision, and a link to
  `advisor-decision-<n>.md`.

### 5.3 Advisor state & lifecycle

New fields (absent or `false` = normal human mode, existing missions untouched):

On an **epic** (`epics/<slug>/<eid>.json`):
```json
"autopilot": true,
"advisor": {
  "terminal": "",
  "dispatches": [],
  "settled": [],
  "queue": []
}
```

On a **mission** (`<slug>/<id>.json`):
```json
"autopilot": true,
"advisor": {
  "terminal": "",
  "dispatches": [],
  "settled": [],
  "rounds": {}
}
```
*(When a mission has `epic`, `autopilot` is inherited from the epic at E1 intake—and toggling
the epic toggles all its open children—and the mission uses the **epic's** `advisor.terminal`,
`advisor.dispatches`, `advisor.settled`, and `advisor.queue`. Per-station loop counts `rounds`
stay per mission.)*

State script (`scripts/state.py`) updates:
- `owner <dispatchId>` also checks `advisor.dispatches` on open missions and epics, printing:
  - `<slug> <id> advisor-live|advisor-settled` (standalone mission)
  - `<slug> <eid> epic-advisor-live|epic-advisor-settled` (epic)
- `LIMITS` gains `"advisor_station": 2` (max 2 Advisor decisions at the same station per mission)
  and `"advisor_total": 8` (max 8 Advisor decisions per mission).
- `escalate` gains optional `--resolved-by advisor --decision '<text>' --detail <path>` (or a
  dedicated `escalate-audit` subcommand) to write a pre-closed audit item in `escalations/` so
  Factory Inbox displays Advisor decisions without raising `attention`.

Terminal lifecycle:
1. **Lazy spawn (first keypoint only):** If a mission/epic completes with zero keypoints, no
   Advisor terminal is ever spawned. On the first keypoint:
   ```text
   orca orchestration worker-start --spec-file <tmp> --task-title "advisor <id-or-eid> #<n>" \
     --worktree path:<repo> --agent claude --model <fable-5.2-id> --effort medium \
     --keep-open --run <shared> --json
   ```
   Rename terminal to `advisor <id-or-eid>`. Record `advisor.terminal = <handle>` and
   `advisor.dispatches += <dispatchId>`. Record a mission lane `advisor <station>`.
2. **Reuse (subsequent keypoints):**
   ```text
   orca orchestration worker-start --spec-file <tmp> --task-title "advisor <id-or-eid> #<n>" \
     --terminal <advisor.terminal> --run <shared> --json
   ```
   *(Omit `--agent`, `--model`, `--effort`, and `--worktree` when reusing `--terminal`.)*
   If the terminal is gone (`terminal_not_found` or closed), clear `advisor.terminal`, spawn a
   fresh one with step 1, and include `<files>/advisor-log.md` so it has prior context.
3. **Parallel epic children (queueing):** If an epic's Advisor already has a live dispatch
   (`dispatches` minus `settled` is non-empty), append the second child's stop payload to
   `epic.advisor.queue` and keep the child's stage in `waiting_advisor`. As soon as the active
   Advisor's `worker_done` is handled, pop the next item from `epic.advisor.queue` and dispatch it.
4. **Teardown:** On standalone mission Finish/Abort—or on Epic E6 End / Epic Abort—release any
   live Advisor dispatch and run `orca terminal close --terminal <advisor.terminal> --json`.

### 5.4 Keypoint interception & Advisor contract

Interception applies at **every** station in `SKILL.md` that calls `state.py escalate`:
`validate`, `implementer_failed`, `review`, `greptile`, `precheck`, `ui_review`, `risk_gate`,
`recheck`, `epic_wait`, `qa_confirm`, `escalation`, `question`.

When a mission reaches a stop:
1. Check `autopilot` (mission's flag, or its epic's flag). If `false` → normal human escalation
   (unchanged).
2. Check loop caps via `state.py count <slug> <id> advisor:<station>` (limit 2) and
   `state.py count <slug> <id> advisor:total` (limit 8).
   - If either exits 5 (over limit) → fall back to normal human escalation with notice
     `"autopilot loop cap reached at <station>; waiting for Phuc"`.
3. Otherwise dispatch (or queue, for a busy epic Advisor) the **advisor** role (`references/roles.md`).

Advisor task spec inputs (paths only; coordinator never reads them):
- Mission / epic context: `{mission_path}`, `{epic_path}` (if epic), `{spec_path}`, `{plan_path}`
- Station & stop: `{station}`, `{question}`, `{options}` (exact allowed option labels),
  `{detail_path}` (e.g. `validate.html`, `review-fixes.html`, `owner-page.html`, `report.html`)
- History: `{advisor_log_path}` (`<files>/advisor-log.md`, or `<efiles>/advisor-log.md` for an epic)
- Output path: `{decision_path}` (`<files>/advisor-decision-<n>.md`)

Advisor decision rules (in `references/roles.md`):
- Read `{detail_path}`, `{mission_path}`, and any needed spec/plan/code files to make a
  grounded call.
- Pick `DECISION:` when the evidence in the ticket, codebase, and detail page makes one option
  clearly right.
- Pick `ESCALATE_HUMAN:` when:
  - The ticket has genuine product/business ambiguity that cannot be inferred from the codebase
    or epic context (`validate` UNCLEAR).
  - A `risk_gate` is `High` with an unmitigated regression or data-loss risk.
  - Fixing requires changing product scope or abandoning a dependency (`epic_wait`) without
    clear evidence.
- Never fabricate user answers or claim Phuc approved something; write concise rationale in
  `{decision_path}`.

Advisor `worker_done` body contract (first line):
- `DECISION: <exact option or answer text>` (with `--report-path {decision_path}`, `--outcome succeeded`):
  1. Settle dispatch (`advisor.settled += <dispatchId>`). Do **not** close the terminal (it stays
     open via `--keep-open` for reuse).
  2. Append one summary line to `advisor-log.md` via `state.py file append`.
  3. Write a closed audit item (`resolved_by: "advisor"`) in `escalations/` and log
     `events+="advisor (<station>): <decision>"`.
  4. Execute the exact same transition in `SKILL.md` as if Phuc had sent `<decision>` from the
     Factory Inbox (e.g. at `validate`, write `validate-answers.md` and start `senior (auto)`;
     at `review`/`greptile`/`precheck`/`ui_review`, run `Back to build` or continue; at
     `risk_gate`, clear `attention` and leave PR ready for Phuc to merge).
  5. If this is an epic and `epic.advisor.queue` is non-empty, dispatch the next queued stop.
- `ESCALATE_HUMAN: <one-line reason>` (with `--report-path {decision_path}`, `--outcome succeeded`):
  1. Settle dispatch (`advisor.settled += <dispatchId>`).
  2. Proceed with the normal human `state.py escalate` stop, prefixing the question with
     `[Advisor escalated: <reason>]` and keeping `{detail_path}` (plus noting `{decision_path}`
     in events).
  3. Drain `epic.advisor.queue` if non-empty.
- `failed`, missing verdict word, or Advisor escalation:
  1. Mark lane failed, post a notice, and fall back to normal human `state.py escalate`.

### 5.5 Binding & recovery

At `SKILL.md` Binding step 7:
- For every open mission/epic with a live `advisor.dispatches` entry not in `advisor.settled`,
  run `worker-show --dispatch <id>`: still running → wait; ended without `worker_done` →
  fall back to human `state.py escalate` for that stop.
- For any epic with no live Advisor dispatch and a non-empty `advisor.queue`, pop and dispatch
  the next queued stop.

## 6. Flow

```text
Factory Inbox ("New")
  ├── Start now ──► orca orchestration send ──► Coordinator Intake (autopilot=on|off)
  └── Schedule  ──► schedules/<id>.json
                      └── watchdog.py (60s tick, start_at <= now)
                            └── orca orchestration send ──► Coordinator Intake

Keypoint stop (any station)
  ├── autopilot=off ──► state.py escalate ──► Factory Inbox (Phuc)
  └── autopilot=on
        ├── over loop cap ──► state.py escalate (Phuc + notice)
        └── under cap ──► Advisor terminal (Fable 5.2 medium, lazy spawn / reuse)
                            ├── DECISION: <opt> ──► audit log + execute option
                            └── ESCALATE_HUMAN  ──► state.py escalate (Phuc)
```

## 7. Tests (unit only)

- `scripts/state_test.py`:
  - `NOT_SLUGS` excludes `schedules`.
  - `owner` resolves mission and epic `advisor.dispatches` (`advisor-live`, `advisor-settled`,
    `epic-advisor-live`, `epic-advisor-settled`).
  - `count` enforces `advisor_station` (2) and `advisor_total` (8).
  - Closed audit escalation item (`resolved_by: "advisor"`).
- `scripts/watchdog_test.py`:
  - Due schedule triggers once (`scheduled` → `sending` → `sent`); already `sent`/`canceled` skipped.
  - Schedule older than grace window transitions to `missed` + notice without sending.
  - Failed send transitions to `failed` + notice.
- `inbox/test/`:
  - `POST /api/launch` validates repo/ticket/prompt; `Now` calls runner; `start_at` writes
    schedule file.
  - `POST /api/schedules/:id/{start-now,cancel,update}` state transitions and 409 conflicts.
  - `GET /api/state` returns `schedules` and excludes `schedules/` from mission scan.
  - `POST /api/missions/.../autopilot` and `/api/epics/.../autopilot` deliver outside_ask.

## 8. Pre-implementation checks

Two small runtime checks to verify on this Mac before writing code:
1. Exact `--model` id string accepted by `orca orchestration worker-start --agent claude --effort medium`
   for Claude Fable 5.2 (confirm `launch.effective` keeps both model and `medium` effort).
2. `orca orchestration send` from `watchdog.py` under `launchd` (no `ORCA_TERMINAL_HANDLE` env):
   verify whether `--from` is required and which handle/flag Orca accepts for headless sends.
