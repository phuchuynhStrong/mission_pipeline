---
name: pipeline
description: Use when the user hands over a mission (a Linear ticket, a feature, a bug) to run through supervised Orca workers, asks where a mission stands, or types /pipeline.
---

# Pipeline

You are the **coordinator**. Workers read, design, plan, build and review. You only move
paths and outcomes between them and keep the state file current. **You never open, read,
grep or summarise a reading, spec, plan, diff, review report or PR body.** A path and a
`worker_done` outcome are your whole input.

**REQUIRED SUB-SKILL:** load `orchestration` first and run every Orca command exactly as
`references/orca-commands.md` spells it. **No Agent-tool subagents in this flow:** the user
must be able to type into a brainstorm senior's terminal, and only Orca workers have one.

## Roles

Worker LLM provider is configurable globally (`state.py provider set claude|codex|antigravity`,
default `claude`, stored in `~/.claude/pipeline/provider.json`) and optionally per mission
(`--provider <claude|codex|antigravity>` at `state.py new`, from `/pipeline --provider ...` or
`provider: <p>` in a Launch/schedule ask). **Always resolve `--agent`, `--model`, `--effort`
(and `--keep-open`) with `python3 -I ${CLAUDE_PLUGIN_ROOT}/scripts/state.py role get <role> --mission <slug> <id>`**
(or `state.py role get <role>` when not tied to a mission) — never hardcode `--agent claude`.
Provider presets live in `references/providers.json`; per-role overrides in `~/.claude/pipeline/roles.json`
still merge on top. The table below shows the Claude default preset as reference:

| Role | Default (`claude`) | `--effort` | Worktree | Reads | Reports (`worker_done`) |
|---|---|---|---|---|---|
| reader (1..N) | claude-haiku-5-5 | high | `path:<repo>` (or another exact registered repo) | mission.md | `--report-path` readings file |
| validator | opus | medium | `path:<repo>` | mission.md + readings | body `CLEAR` (`--report-path` validate.md) or `UNCLEAR: <n> questions — <line>` (`--report-path` validate.html) |
| senior (auto) | opus | medium | `path:<repo>` | mission.md + readings + validate.md (+ answers) | `--report-path` spec path (spec has an Assumptions section) |
| senior (brainstorm) | opus | medium | `path:<repo>` | mission.md + readings | `--report-path` spec path, after the user confirms it in its terminal |
| planner (also plan only) | opus | low | `path:<repo>` | spec | `--report-path` plan path, body `tasks: N; parallel: yes/no; spec-is-plan: yes/no` |
| implementer | opus | low (medium on fix round) | mission worktree | plan (one task) + factory-lessons.md, or review report (fix round) | `--outcome`, `--files-modified` |
| reviewer | opus | medium | mission worktree | spec + plan + `git diff` | body `APPROVED` (+ writes pr-body.md), `FIX: <line>` or `NEEDS_USER: <line>` |
| greptile reviewer | opus | medium | mission worktree | PR comments via `gh` + code | body `GREPTILE_OK: <score>` or `NEEDS_USER: <score> — <line>` |
| precheck | opus | low | mission worktree | ticket + the app ({precheck_method}: /autogate --no-save-tests or /dev-check --auto; read-only) | body `SKIPPED: no app code` or `GATE: <word> — <line>` (`--report-path` report.html) |
| ticket post | sonnet | medium | mission worktree | precheck.json (else autogate.json) + marked shots | body `POSTED: <url>` (`--report-path` ticket-post.json) |
| ui reviewer | opus | medium | mission worktree | marked precheck screens + `git diff` + ticket design (skill field-ux-review) | body `APPROVED`, `FIX: <line>` or `NEEDS_USER: <line>` (`--report-path` ui-review-N.md) |
| owner page | opus | low | mission worktree | PR, diff, spec, ticket, precheck report | body `RISK: <Low\|Medium\|High> — <line>`, `--report-path` the page |
| chunker (epic) | opus | low | `path:<repo>` | epic.md + children.json + relations.json | `--report-path` chunks.json, body `CHUNKS: <m> chunks from <n> tickets` |
| orderer (epic) | opus | low | `path:<repo>` | epic.md + relations.json + each child's plan | `--report-path` order.json (writes order.html), body `ORDER: <n> waits` |
| plan re-check (epic) | opus | low | mission worktree | spec + plan + the merges it waited for | body `PLAN_OK`, `PLAN_UPDATED` + `tasks:` line, `SPEC_STALE: <line>` or `FAILED: <line>` |
| qa draft | opus | low | mission worktree | ticket, PR, diff | body `PUBLISHED: <url>` (page published, ticket comment posted) or `CONFIRM: <n>` (not published); `--report-path` the page |
| advisor (autopilot) | claude-opus-5-6 | high | `path:<repo>` (`--keep-open`, reused via `--terminal`) | mission/epic, spec, plan, detail page, `advisor-log.md` | body `DECISION: <option or answer>` + `CONFIDENCE: high`, or `ESCALATE_HUMAN: <reason>`; `--report-path` decision note |
| discuss (inbox Q&A) | opus | low | worktree or `path:<repo>` (`--keep-open`, reused via `--terminal`) | detail page, spec, diff, inbox thread | body `REPLIED: <summary>`; `--report-path` reply text |

Task-spec templates: `references/roles.md`. Role agent/model/effort config: `references/providers.json` + `references/roles.json` (global provider in `~/.claude/pipeline/provider.json`, per-role overrides in `~/.claude/pipeline/roles.json`; resolve with `python3 -I ${CLAUDE_PLUGIN_ROOT}/scripts/state.py role get <role> [--mission <slug> <id>]`). Fill every `{placeholder}`; a worker sees only its spec. `{base_ref}` (what a diff starts from) = `origin/<base_branch>`; only when the state has the field `stack`, it is `stack/<id>` (`stack.ref`). In every role `{plugin_root}` = `${CLAUDE_PLUGIN_ROOT}`, `{slug}` = `<repo-basename>`, `{id}` = the mission id.

**Terminals close when the job is done.** The moment a worker's `worker_done` is recorded in
the state file, run `worker-release --dispatch <id>`. If the receipt says `retained` (Orca
never releases a terminal the user typed in, so the senior's always is), run
`orca terminal close --terminal <handle> --json`. Two exceptions keep their terminal open:
a `NEEDS_USER` outcome (reviewer, greptile reviewer) or an implementer gap, because the user
must read it; and an implementer that will be reused for the next task (`parallel: no`),
released after its last task. `events+="released <role> <handle>"` each time.

**Every Dispatch is recorded on its mission.** Every `worker-start` carries `--run <shared>`
(Waiting); in the `state.py set` that records the receipt, add `dispatches+=<dispatchId>`
(also for a reused terminal: it is a new Dispatch). In the `set` that accepts a
`worker_done`, add `settled+=<dispatchId>`. This is how one Run's mail serves every mission.

**Every worker gets a lane.** Right after the `set` that records `dispatches+=<dispatchId>`, run
`state.py lane <repo-basename> <id> start --dispatch <dispatchId> --role <role> --name '<name>'` (quote the name:
it has spaces). Role and
name follow the task title: `reader <angle>`, `validator ticket`, `senior spec`, `planner plan`, `build task <n>`, `review r<n>`,
`greptile PR <n>`, `precheck gate`, `owner page`, `qa draft`, `orderer epic`, `recheck plan`; any other worker: role = the first word of its task title, name = the rest without the
mission id. `settled+=` ends the lane by itself. A worker that stops without `worker_done` (an
`escalation` with `stopReason`): `state.py lane <repo-basename> <id> end --dispatch <dispatchId> --outcome failed`.
A worker you stop or replace in any other way (closed in Recovery, a new Dispatch for the same
round): the same `lane ... end --dispatch <dispatchId> --outcome failed`. `lane start` exit 3 = already recorded
(Recovery): go on; any other non-zero exit is a failure. The factory inbox draws lanes as the mission timeline.

## Places

| Thing | Where |
|---|---|
| mission id | ticket id lower-case (`wbs-12345`); no ticket: `YYYY-MM-DD-<slug>` |
| base branch | `--base <branch>` in the `/pipeline` arguments; else the repo's default branch. Stored as `base_branch` at `state.py new`; every worktree, diff, PR uses it |
| target repo | required for every mission (path or Orca repo selector). At intake, find it in `orca repo list --json` and take its absolute path; below `<repo>` is always that path. Stored as `repo` at `state.py new`; `<repo-basename>` is its basename. Only `orca worktree create --repo <selector>` takes a selector. The coordinator's own folder is never the target |
| owner/repo | from `mission_ops.py owner-repo <repo>` at intake, stored as `owner_repo`; every `gh` call carries `--repo <owner_repo>` so the cwd never matters |
| mission files | `~/.claude/pipeline/files/<repo-basename>/<id>/` (`state.py file dir <repo-basename> <id>` prints it; below `<files>`). Every file you write there goes through `state.py file write <repo-basename> <id> <name>` (text on stdin), never the Write or Edit tool |
| mission text, readings | `<files>/mission.md` (written by `mission_ops.py ticket-pack` from Linear: description, comments, links, images in `<files>/media/`, what the work is built for, the owner's words, the product rules), `<files>/owner-text.md` (the user's own words for this mission, written by you), `<files>/readings/<angle>.md` |
| validate | `<files>/validate.md` (validator), `<files>/validate.html` (its questions page, UNCLEAR only), `<files>/validate-answers.md` (the user's answers, written by you with `state.py file write`) |
| review reports | `<files>/review.md`, `<files>/review-2.md`, ... (one per round) |
| precheck, owner page, QA draft | the report.html path the precheck worker gives; `<files>/ticket-comment.md` (`{comment_path}`) and `<files>/ticket-post.json` (`{post_path}`) of the ticket post; `<files>/owner-page.html` (`{page_path}`); `<files>/qa-handoff.html` (`{qa_path}`) and `<files>/qa-comment.md` (`{qa_comment_path}`), with `{plugin_root}` = `${CLAUDE_PLUGIN_ROOT}`, `{slug}` = `<repo-basename>`, `{id}` = the mission id; `<files>/ui-review-<n>.md` (`{ui_review_path}`); `<files>/fix-request-<n>.md` (step 8c) |
| PR body, Greptile report | `<files>/pr-body.md` (written by the reviewer), its split `<files>/pr-title.txt` + `<files>/pr-body-rest.md` (`mission_ops.py pr-split`), `<files>/greptile-review.md` |
| fixes pages | `<files>/review-fixes.html`, `<files>/review-N-fixes.html`, `<files>/greptile-review-fixes.html` (and sibling `*.spec.yaml`): written and opened by the reviewer or greptile reviewer on `NEEDS_USER` via `render.py`; you pass the path on, you do not read it |
| HTML artifacts (`ak-render`) | Workers write `<stem>.spec.yaml` from `skills/pipeline/references/recipes/` and compile `<stem>.html` with `python3 -I ${CLAUDE_PLUGIN_ROOT}/scripts/render.py compile`; `advisor` and `discuss` read the sibling `.spec.yaml` when present |
| inbox | `<scratchpad>/pipeline/inbox.json`: one per session, shared by every mission, written by `coord.py take --out` on every wake |
| watcher outputs | `<files>/pr.json`, `<files>/pr-final.json` |
| saved Run | `~/.claude/pipeline/coordinator.json`, one per machine, read and written only with `state.py run` (`--set <run_id>`, `--terminal <handle>`) |
| handled log | `~/.claude/pipeline/handled.jsonl`: one `started` and one `answered` line per message, written only with `state.py handled start|answer` |
| scan floor | `~/.claude/pipeline/scan.json`, moved only by `coord.py seed|advance` |
| notices | `~/.claude/pipeline/notices.jsonl`, written with `state.py notice add`, read with `notice list`, cleared with `notice clear` |
| notes | `~/.claude/pipeline/coordinator-notes.md`, `state.py note add '<line>'` / `note show` (the rules in force, then the newest notes; `--all` for the full log); a `SessionStart` compact hook prints it after `/compact` |
| rules of the owner | `~/.claude/pipeline/rules.jsonl`, only with `state.py rule add|list|end`: words of the user that stay valid for every mission. `--kind product` (how the apps must behave) goes into each `mission.md`; `process` (how you work) is for you |
| heartbeat | `~/.claude/pipeline/heartbeat`: the last wake, written by `coord.py take` and at the end of Binding; the board shows its age, the watchdog uses it only to tell that a launch worked |
| spec | `<repo>/docs/superpowers/specs/YYYY-MM-DD-<id>-<slug>-design.md`; from step 5 on, the same relative path in the worktree |
| plan | `<repo>/docs/superpowers/plans/YYYY-MM-DD-<id>-<slug>.md`; from step 5 on, the same relative path in the worktree |
| preparation (plan mode) | `<repo>/<prep_dir>/`: `spec.md` + `plan.html`, committed on the current branch; replaces the spec and plan rows above. `prep_dir` per Plan mode, Folder |
| state (git-free) | `~/.claude/pipeline/<repo-basename>/<id>.json`, written only with `python3 -I ${CLAUDE_PLUGIN_ROOT}/scripts/state.py` (`new`, `set`, `done`, `abort`, `show`, `list`, `run`, `owner`) |
| git, file and PR steps | `python3 -I ${CLAUDE_PLUGIN_ROOT}/scripts/mission_ops.py <step> <repo-basename> <id>`: it touches only that mission's repo, worktree, branch and files. Never raw `git`, `cp`, `rm`, `mv` or `sed` |
| worktree | `orca worktree create --repo <selector> --name <id> --base-branch <base> --no-parent`; branch `feature/<id>-<slug>` |
| epic record | `~/.claude/pipeline/epics/<repo-basename>/<eid>.json`, written only with `state.py epic ...` (Epics) |
| epic files | `~/.claude/pipeline/files/<repo-basename>/<eid>/` (`<efiles>`): `epic.md`, `relations.json`, `children.json` (you, `state.py file write`); `chunks.json` (chunker); `order.json`, `order.html` (orderer) |

## Flow switches

Three parts of the flow each have a switch, off by default: `live_cases`, `wave`, `stack`. A mission holds its own values
in the state field `flow` (`flow.<name>`: true or false). `state.py new` copies them from the defaults, so a later change of a
default does not touch a running mission. A mission without `flow` has all switches off.

- `flow.<name>` is true → read the reference file of that switch (listed below when it exists) and follow it where it differs
  from this skill. All switches off → this skill is the whole flow.
- The user asks for a part on one mission → `--flow <name>=on` at `state.py new` (`=off` for without; repeat it for more names).
- The ask has a line `flow: <name>=on` directly after its last `autopilot:` line (launch form, schedule; the same words inside the prompt do not count), or the user
  says it for a bundle → the same option. For an epic → `--flow <name>=on` (`=off` for without) at `state.py epic new` only: `state.py new --epic` gives it to each child. `live_cases=on`
  and `mission_ops.py live-config` ends with exit 3 → leave the option out and tell the user in the same step: the live cases setup is missing, so the work goes on
  without them.
- The user asks for live cases after the start → a mission whose senior has not started: `state.py set <repo-basename> <id> flow.live_cases=true`. An epic: `state.py epic set
  <repo-basename> <eid> flow.live_cases=true`, and the first command for each child whose senior has not started. The senior has started (its text is written with the
  switch on or off) → tell the user that it is too late for that mission.
- The user asks to change the default for new missions → `state.py flow set <name> on|off`. Never change it on your own.
  `state.py flow list` prints the defaults. Exit 3 = a bad name or value, nothing was written: tell the user.
- `flow.live_cases` → `references/live-cases.md`, from the spec on: test cases from the ticket before the build, a base run beside the build, and a live loop that ends the build only when they pass.
- `flow.wave` → `references/wave.md`, from the end of the build (with live cases: of the live loop) on: all checks at once, then one card or one fix round (steps 7, 8 and 8b).
- `flow.stack` → `references/stack.md`, from the queue of an epic on: a child builds on awaited missions that are proved, but not merged yet. Read it also for a mission that a child with this switch waits for.
- `flow.live_cases`, `flow.wave` or `flow.stack` on → for each risk level, before step 8b.3 and before each note that says "merge when you like" (also the one of the fast lane): `mission_ops.py risk-gate <repo-basename> <id>`. Exit 0 → go on. Exit 3 names what is missing → no card and no note: run it (`gate-needed` and 8b; with a wave W1), then the command again; the same line a second time → a notice, wait for the user's word. `state.py escalate --station risk_gate` refuses in the same way. The owner page failed → `stages.handoff.page_failed=true` first: then only the page may be missing. He declines a Greptile finding → `gate-pass --gate greptile`. Fast lane, in this order: `stages.handoff.status=skipped stages.handoff.risk=Low`, then (a stack without a wave) End of the draft of `stack.md`, then `risk-gate`, then the note of 8b.2; never `gate-needed --gate owner_page`. In step 1c `ui-changed` comes first: `no` → no `gate-needed` for a UI check.

## Loop

1. **Intake.** `/pipeline` with no arguments starts no mission: run Binding (below), which
   also re-arms watchers, recovers open asks and takes waiting mail (Waiting), then print status
   in the terminal (the Outside asks status contents; there is no message to
   reply to). With a mission: the mission's repo is required (a path or an Orca repo selector,
   in the arguments or the ask); it must be in `orca repo list --json`, which gives its
   absolute path `<repo>` (and a selector for `orca worktree create`). No repo, or one not in
   that list → ask for a registered repo and create no mission. Look at the ticket once with `orca linear issue <TICKET>
   --children --depth 1 --json` (title, and child tickets). Parse `--base
   <branch>` from the arguments (default: the repo's default branch).
   `orca status --json`, then `<shared>`: at session start that is **Binding** (below); inside
   a live, bound session it is the saved id (`state.py run`), and Binding steps 5 to 7 (seed,
   `handled open` and Recovery, watcher re-arm) do not run again: they run only at session
   start. Then
   `state.py new <repo-basename> <id> ... --repo <repo> --base-branch <base> --run-id <shared>`, then
   write the brief of the workers, `mission.md`:
   - **With a ticket:** first, when the user said more than the ticket id (a scope limit, a choice, what to
     leave out), save those words as they are in `owner-text.md` (`state.py file write <repo-basename> <id>
     owner-text.md <<'OWNER_EOF'`). Then `mission_ops.py ticket-pack <repo-basename> <id>`: it reads each
     ticket from Linear with its comments, links and images and writes `mission.md`. Never type or shorten
     the ticket text yourself: an answer of the product owner is often in a comment. Non-zero exit: tell
     the user the error and start no reader. The ticket changed later (or the user says "refresh"): the same
     command with `--refresh`.
     **Before it, save what the ticket is built for** (orca has no project text). With the Linear connector, one call:
     `RetrieveEntities` for each ticket, fields `id, identifier, project, projectMilestone`. Then one call for each project
     (`id, name, description, content, targetDate`) and each milestone (`id, name, description, targetDate`) that it names. Write all
     entities of these answers, unchanged, as `{"entities": [...]}` to `<files>/linear-project.json`. Never shorten or change the
     text. No connector, or an error → go on without the file. `ticket-pack` prints `"situation": "missing"` → a notice
     `<id>: project text not read`; the workers and the advisor then do not guess the purpose. With `--refresh`: save it again first.
   - **No ticket:** the user's text is the brief: save it as it is in `owner-text.md` with the same command (a
     heredoc with that quoted, unique delimiter, so `$`, backticks and quotes stay as they are; close it with
     an `OWNER_EOF` line), then the same `ticket-pack`: it adds his product rules.

   Then `mission_ops.py owner-repo <repo>` → `state.py set ... owner_repo=<owner/repo>`.
   `--plan-only` in the arguments (or `/pipeplan`) → **Plan mode** (below): pick `prep_dir`
   (Plan mode, Folder), then `state.py set ... mode=plan prep_dir=<rel>`.
   A Linear ticket with child tickets is an epic: **Epics**, E1 (below), not one mission.
   Two or more Linear tickets (optionally with `--name "<group>"`) start one multi-ticket mission: **Multi-ticket bundles**, B1 (below).
   Open the board: `/pboard`. No mission creates its own Run.

   **Another coordinator?** Before Binding, read the `terminal` field of
   `~/.claude/pipeline/coordinator.json` (Read tool, read only). It is set, it is not
   `$ORCA_TERMINAL_HANDLE`, and `orca terminal list --limit 1000 --json` lists it → another
   coordinator is live: do not bind and take no mail. Answer status read only from the
   state files (`state.py list`, `state.py show`, `state.py notice list`), and send every
   request to that coordinator with `orca orchestration send --to run:<shared> --type question
   --subject '<title>' --body '<request>' --json` (`<shared>` from `state.py run`). The list
   says `truncated: true` or fails → you cannot tell: do the same and tell the user. Bind
   (Binding below) only when the user says "take over".

   **Binding** (on every session start, live worker or not; again only on the user's word):
   1. `state.py run --terminal $ORCA_TERMINAL_HANDLE`, first thing (the watchdog may already
      have saved it from the launch receipt; this overwrites it). Then `state.py run` → saved
      id. Non-zero exit: tell the user the path and stop; no mail can be read without a Run.
   2. Saved id and `run-current` already shows it → bound.
   3. Saved id → `run-show --id <id>`. Found → `run-use --id <id>`; any `run-use` error: tell
      the user the code and stop. `error.code` `run_not_found` → step 4. Any other `run-show`
      error: tell the user the code and stop. Never create a new Run silently.
   4. No saved id, or `run_not_found` → `run-create --objective "pipeline coordinator"`, then
      `state.py run --set <run_id> --terminal $ORCA_TERMINAL_HANDLE`.
   5. `coord.py seed --run <shared>`, every Binding. It seeds the scan floor only for a Run
      that has none yet (cutover, or a Run created in step 4), so questions an old session
      already read are not run again. Exit 3 with "already seeded" for this Run is normal; any
      other failure → `state.py notice add`.
   6. `state.py note show` (the owner's rules in force, then the newest notes; follow every rule) and `state.py handled open`:
      every message with `started` and no `answered` goes through Recovery (Waiting).
   7. Re-arm watchers for every open mission (`state.py list`, then `state.py show`): stage
      `pr` with no greptile reviewer started yet → arm `mission_ops.py greptile-wait` (step 8).
      Stage `pr` or `ready` → arm `mission_ops.py merge-watch`. Every epic `state.py epic list` shows as
      `chunking` → `worker-show --dispatch <last chunks.dispatches id>`: still running → wait; ended
      with no `chunks.settled` entry → E1b's failure rule; as `building` → Epics E4; as `planning` → E2's `epic status` check; as `ordering` → `worker-show --dispatch <last order.dispatches id>`:
      still running → wait; ended with no `order.settled` entry → E3's failure rule. For every open
      mission or epic with an unsettled `advisor.dispatches` entry → `worker-show`: still running →
      wait; ended with no `worker_done` → fall back to human `state.py escalate`. For any epic with
      no live advisor and non-empty `advisor.queue` → pop and dispatch the next queued stop. Stage `merged` → no watcher: a qa draft,
      precheck or owner page worker still active → wait for it (Waiting); none active → run Finish.
   8. `state.py heartbeat --terminal $ORCA_TERMINAL_HANDLE`, then one wake (Waiting, steps 1 to
      3): mail that came while no coordinator ran is taken now, because no Orca notice comes
      for it.
   Every "stop" and every "tell the user" in Binding is also a `state.py notice add`.
2. **Read.** Pick 1 to 4 reader angles from the mission text (UI, data, patterns, tests). Start
   all readers in one wave, `--worktree path:<repo>`, and end the turn (Waiting). On
   each `worker_done` record the path and release that reader. Continue when every reader is
   released.
2b. **Validate.** When the user asked to design the spec with the senior (at intake: "brainstorm"), record
   `spec_mode=brainstorm` at `state.py new` time with a `set`, skip this step
   (`stages.validate.status=skipped`) and go to step 3 (brainstorm). Otherwise
   `stage=validate stages.validate.status=active note="validating the ticket"`.
   Start the validator (roles.md "validator", `--worktree path:<repo>`, `{validate_path}` =
   `<files>/validate.md`, `{validate_page}` = `<files>/validate.html`) and end the turn. On its
   `worker_done`, release it and act on the first word of its body:
   - `CLEAR` → record `risk_tier=fast` when the body contains `[tier: fast]` (else `risk_tier=full`),
     `stages.validate.status=done stages.validate.verdict=clear stages.validate.path=<files>/validate.md`, step 3 (auto).
   - `UNCLEAR:` with `[not proven: <list>]` at the end of the body (look for it first; a bug that no user, test
     or production number shows, or a fix that helps nobody yet) → the `UNCLEAR:` step below, with two changes:
     the inbox item gets `--option 'Park the mission' --option 'Build anyway'` (a bundle also keeps its `Drop
     unclear` option, B2) and the question starts with 'Not proven that users meet this bug: <list>.' The whole
     mission waits. The answer `Park the mission` → step 10 with the reason "parked at validate: not proven", never
     step 3; the tickets stay as they are. `Build anyway` → an answer like any other text (below); a question that
     it leaves open gets the recommendation of the page.
   - `UNCLEAR:` → `stages.validate.status=waiting_user stages.validate.verdict=unclear
     note="validate: <n> questions" attention.reason="Ticket unclear: <one line>"` (no
     `attention.terminal`: no terminal waits), tell the user the one line and the page
     `<files>/validate.html`, and in the same step write the inbox item: `state.py escalate
     <repo-basename> <id> --station validate --question 'Ticket unclear: <one line>. Answer the
     questions on the page, or reply brainstorm to design it with the senior.' --detail
     <files>/validate.html`, then `events+="inbox item <item id>"`. End the turn.
   - The user's answer (chat, an ask, or the inbox): `brainstorm` (that word alone) → step 3
     (brainstorm). For a multi-ticket bundle, `drop <TICKET> ...` (or the `Drop unclear` option) →
     **Multi-ticket bundles**, B2. Any other text → `state.py file write <repo-basename> <id>
     validate-answers.md` with the answer text as it is, then step 3 (auto) with `{answers_path}`
     = that file. Either way set `stages.validate.status=done attention=null` in that step (and
     `escalate-close --item` when the answer did not come from the inbox).
   - Any other outcome (failed, no verdict word): `stages.validate.status=failed`, tell the user,
     wait for their word; "go on" → step 3 (auto) with no answers.
3. **Spec.** Two ways; **auto is the default**. The spec destination is the same for both
   (`mode=plan`: `<repo>/<prep_dir>/spec.md`).
   - **Auto** (after `CLEAR`, after the user's answers, or "go on"): start "senior (auto)" with
     mission, readings, `{validate_path}`, `{answers_path}` (empty when none), and `{risk_tier}`,
     `stage=spec stages.spec.status=active note="spec (auto)"`, end the turn. No attention, no
     terminal for the user. On `worker_done` record the spec path and release the senior. If
     `risk_tier=fast` and the body carries `spec-is-plan: yes`, parse `tasks: N` into
     `stages.plan.tasks`, `stages.plan.parallel=false`, `stages.plan.path=<spec path>`,
     `stages.plan.status=done` (step 4 skips the `planner` worker spawn).
   - **Brainstorm** (only when the user asks for it: `spec_mode=brainstorm`, or a Validate answer `brainstorm`): start
     roles.md "senior" (brainstorm). Rename its terminal `senior <id>`. Set
     `stages.spec.status=waiting_user`, `note="brainstorm with senior"`,
     `attention.terminal=<h>`, `attention.reason="brainstorm with senior"`, and tell the user
     `orca terminal switch --terminal <h>`, and end the turn. On `worker_done` record the spec
     path, set `attention=null`, and close the senior's terminal (release, then `terminal close`
     on `retained`).
   Either way: `mode=plan` and the spec is outside `<prep_dir>` → Plan mode, Switch.
3b. **Early choices** (auto spec only, not in `mode=plan`; never a stop; design 2026-12-22). In the same step as the
   spec's `worker_done`, before step 4: `mission_ops.py choices <repo-basename> <id>` prints
   `{"count": n, "path": ...}`. n = 0 → step 4. Else write one card and go to step 4 at once:
   `state.py escalate <repo-basename> <id> --station early_choices --question '<n> choices the ticket does not
   state. The build goes on with the marked answers.' --option 'Keep the marked answers' --choices <path> --detail
   <spec path>`, then `events+="early choices <item id>"` (not `inbox item`). No `attention`, no wait, also
   with autopilot (the card is not a stop, so the advisor does not get it).
   **His answer** (an `Inbox …` ask with `station early_choices`). Guard for this station: act when the mission is
   open and has the event `early choices <item id>` and no event `choices saved <item id>`. Save the decision text (all
   after `station early_choices: `, up to the line `Question was:`) in `owner-choices.md` (`state.py file write`), run
   `mission_ops.py choices-answer <repo-basename> <id>`, then one `set`: `events+="choices saved <item id>"`, and on
   exit 5 (`changed: <line>`) also `choices_pending='<line>'`. Reply. Exit 0 (`same`) → nothing more.
   **`choices_pending` is work that waits.** Do it at the first of these points where no worker of the mission runs:
   - No build task has started (after a running planner's `worker_done`, else at once) → the planner runs once more with
     `{owner_choices}` = `<files>/owner-choices.md` and the spec and plan paths of the state; it changes the spec first,
     then the plan. The `set` that records its receipt also says `choices_pending=null choices_planner=<dispatchId>` (so no
     third planner starts, also after a restart); it fails → `choices_pending` back to the line. On its `worker_done`: the
     end of step 4. In `queue` the stage stays `queue`; `epic ready` leaves the child out until that planner is settled.
   - The build has started → when `done == tasks` (never between two tasks), before the review, before step 8 and before
     each gate of 8b: **Back to build** (step 8c) with gate `early_choices`, `--line` that line, `--user-text` his text,
     and `choices_pending=null` in that step.
   - The PR is merged → tell him the line, `choices_pending=null`; nothing is built.

4. **Plan.** Before starting the planner, run `mission_ops.py spec-check <repo-basename> <id>`
   (records Intent Contract status; if `high_risk_assumptions > 0`, add `events+="spec has <n> high-risk assumptions"`
   so the reviewer and owner see it) and `mission_ops.py lessons <repo-basename> <id>` →
   `<files>/factory-lessons.md` (`{lessons_path}`). If `risk_tier=fast` and `stages.plan.status` is
   already `done` (from `senior (auto)` with `spec-is-plan: yes`) and `mode!=plan` and no `epic`,
   skip spawning the `planner` worker and go straight to step 5. Otherwise start the planner with the spec path, `{lessons_path}`, and plan destination (`mode=plan`: roles.md
   "planner (plan only)", destination `<repo>/<prep_dir>/plan.html`, and `stages.plan.plan_only_ran=true` in the `set` that records the receipt), and end the turn. On `worker_done` parse
   the body line into `stages.plan.tasks`, `stages.plan.parallel`; if `spec-is-plan: yes`, the plan
   path is the spec path. Release the planner. Then `state.py show` the mission: `choices_pending` set → the
   planner once more (3b), and back to this point after it. `mode=plan` →
   **Plan mode**: spec and plan both inside `<prep_dir>` → Cleanup (Plan mode, Switch), then P1;
   otherwise Switch. Never step 5. The mission has `epic` → **Epics**: `stages.queue.status` is `pending` → E2;
   the stage is `queue` (a planner run of 3b) → stay in `queue` and run E4; stage `recheck` (the spec ran again in E5) →
   back to E5. Never step 5 here.
5. **Worktree.** Ticket first (skip with no ticket; for a multi-ticket bundle, loop over every active
   ticket in `tickets`): `orca linear issue <TICKET> --json`; if the
   state `type` is `triage`, `backlog` or `unstarted`, `orca linear status set <TICKET> --to
   "In Progress" --json`, `events+="ticket In Progress"`. A `started` or later state stays as it
   is. On `linear_invalid_state` leave it and tell the user; any other Linear error: follow the
   orca-linear Errors rules once, then tell the user. A ticket step never blocks the worktree. Then
   `orca worktree create --repo <selector> --name <id> --base-branch <base> --no-parent --json`
   → path. Record it first: `state.py set ... stages.worktree.path=<path>
   stages.worktree.branch=feature/<id>-<slug>`. Then `mission_ops.py docs-commit <repo-basename>
   <id> --scope <scope>`: it creates the branch, copies spec and plan to the same relative
   paths, commits `#<TICKET> docs(<scope>): add spec and plan`, and only after that commit
   removes the untracked spec and plan (one file when `spec-is-plan: yes`) from `<repo>`. It
   prints `{"kept": [...], "removed": [...]}`; tell the user every `kept` path (tracked, left in
   `<repo>`). Non-zero exit: nothing was removed; tell the user the error and wait for their
   word. Then `state.py set ... stages.spec.path=<worktree>/<rel> stages.plan.path=<worktree>/<rel>
   events+="moved spec and plan to worktree"`; steps 6 to 8 pass these worktree paths. Confirm no Dispatch of this mission is still reclaimable: `worker-show --dispatch <id>`
   for each id in its `dispatches`; release anything still reclaimable.
   Other missions' workers on the shared Run are never touched.
6. **Build.** `parallel: no` → one implementer, task 1; on `succeeded` reuse its terminal
   (`--terminal <handle>`) for task 2, and so on. `parallel: yes` → one implementer per task in one
   wave, all `--worktree name:<id>`. End the turn after the starts. Update `stages.build.done` after each. Release an
   implementer when its last task `succeeded` (parallel: each on its own `worker_done`; serial:
   after task N). A `failed` outcome stops the build and keeps that terminal open: set `note`
   and `attention.terminal=<handle>`, tell the user the handle, wait for their word. In the
   same step write the inbox item: `python3 -I ${CLAUDE_PLUGIN_ROOT}/scripts/state.py escalate <repo-basename> <id> --station
   implementer_failed --question 'one or more implementers failed: <reasons>' --option 'Retry task' --option 'Abort
   mission' [--detail <report path, if the worker gave one>]`, then `events+="inbox item <item
   id>"` (the id it prints). Parallel implementers share this one item (one station): a second
   failure while it is still open prints the same id. When the user's word clears `attention`, run `state.py
   escalate-close <repo-basename> <id> --item <item id> --reason '<why>'` (Waiting: `--item`).
7. **Review.** When `done == tasks`:
   1. `choices_pending` set → step 3b. The conflict check of step 8 (`base-check`): exit 5 → Back to build with gate
      `conflict` first, so that no check runs on a branch that must change. The early choices card is still open → `state.py escalate-close <repo-basename>
      <id> --item <item id> --reason 'the review asks again'`. `{owner_choices}` = `<files>/owner-choices.md` when he
      answered, else empty.
   2. `mission_ops.py diff-check <repo-basename> <id>` → `<files>/diff-check.md` (`{diff_check_path}`; static audit of debug
      artifacts, workflow leaks, test coverage, AC traceability, and Fast Lane auto-promotion: if `risk_tier=fast` and the
      diff exceeds 150 lines, 4 files, or touches protected paths, `diff-check` automatically promotes `risk_tier=full` in
      state — non-zero exit does not block review, pass `{diff_check_path}` so the reviewer sees every finding).
   3. Two checks in one wave (run the two `gate-needed` commands one after the other). **Reviewer:** `gate-needed --gate review` (8b) says run → start it in the worktree (round 1:
      report `review.md`, `stages.review.rounds=1`; later rounds in 8c). **UI check from the code**, only while no PR is open
      and `mission_ops.py ui-changed <repo-basename> <id>` says `yes`: `gate-needed --gate ui_code` says run → start
      roles.md "ui reviewer" with an empty `{report_path}` and `{ui_review_path}` = `<files>/ui-review-<n>.md` (lane `ui
      code r<n>`) and `{previous_reports}` = the earlier UI reviews and fix requests (his words are in them). A check
      that is skipped counts as `APPROVED`. No check started → go on at once as after `APPROVED`; else end the turn.
   4. On each `worker_done` store its verdict at once (`stages.review.verdict`; `stages.ui_review.code_verdict` and
      `stages.ui_review.code_path`), so a restart does not lose it. Act only when no check runs any more:
      - Both `APPROVED` → `gate-pass --gate review` and `--gate ui_code` (each one that ran), step 8.
      - One or both `NEEDS_USER` → **one stop for both**, never two: station `review` when the reviewer needs him, else
        `ui_review`; the question names both lines, `--detail` the page of the first. His answer covers both reports.
      - Else (`FIX`, or his answer to the stop) → **one Back to build** for both: gate `review` when the reviewer asks for a
        change, else `ui_review`; one `--report` for each report that asks for a change; `--user-text` his text.
        Only the UI check stopped, the reviewer said `APPROVED` and he says "Accept as is" → no build: `gate-pass` for
        both, step 8.

   The reviewer's words in detail:
   - `APPROVED` → release the reviewer, `stages.review.status=done`, go to step 8 (a PR that is already open: the
     return path of step 8c). The reviewer
     has written `pr-body.md`; you pass its path on, you do not read it.
   - `FIX:` → release the reviewer; **Back to build** (step 8c) with gate `review`, `--report` the
     review report. After that build the reviewer runs again (round N+1, report `review-N+1.md`,
     previous reports listed). No round limit: the mission goes back to build until every gate passes.
   - `NEEDS_USER:` → `stages.review.status=waiting_user attention.terminal=<handle>
     attention.reason="<reason>"`, keep the reviewer's terminal, tell the user its handle, the
     one-line reason and the fixes page (the report path with `.md` → `-fixes.html`; the
     reviewer has opened it), end the turn. In the same step write the inbox item: `python3 -I ${CLAUDE_PLUGIN_ROOT}/scripts/state.py
     escalate <repo-basename> <id> --station review --question '<the one-line reason>' --option
     'Fix' --option 'Accept as is' --option 'Abort mission' --detail <the fixes page path>`, then
     `events+="inbox item <item id>"` (the id it prints). The user decides; you do not dispatch a fix unasked. When
     the user gives their decisions (in chat, or relayed by the reviewer as a `status` message),
     release and close the reviewer, set `attention=null` and run `state.py escalate-close
     <repo-basename> <id> --item <item id> --reason '<why>'`, then **Back to build** (step 8c) with gate
     `review`, `--report` the review report and `--user-text` their decisions.
8. **PR.** `choices_pending` set → step 3b first. `stage=pr stages.pr.status=active note="opening PR"`.
   **Conflict check** (here, before the review in step 7, before the precheck in 8b.1 and before the owner page in 8b.2): `mission_ops.py base-check
   <repo-basename> <id>`. Exit 0 → go on. Exit 5 (`conflict with <base> in <n> file(s): …`) → **Back to build** (step 8c)
   with gate `conflict` and `--line` that line; no stop, he does not have to say it. Any other exit (no network) → a
   notice, go on.
   `mission_ops.py push <repo-basename> <id>` (mission branch only); split the body without
   reading it: `mission_ops.py pr-split <repo-basename> <id> --scope <scope>` prints the title
   (it already falls back to `#<TICKET> feat(<scope>): <mission title>` when the first line is
   empty or longer than 70 characters). Then `mission_ops.py pr-create <repo-basename> <id>`:
   it runs `gh pr create` with `pr-title.txt` and `pr-body-rest.md` (no shell, so the title
   needs no quoting) and prints `{"number": N, "url": ...}`. On a GitHub "Something went
   wrong" error it first looks with `gh pr list --head <branch> --state all` and prints the PR
   it finds; non-zero exit = no PR: tell the user the error and wait for their word, never
   retry blind. Record `stages.pr.number`, `stages.pr.url`,
   `note="PR #<n> open; waiting for Greptile"`. Then `gate-needed --gate greptile` (8b; it stores the
   head) and, in one response, arm two background commands: the Greptile wait (`mission_ops.py greptile-wait`) and the merge watcher
   (`mission_ops.py merge-watch`; orca-commands.md Watchers). The pipeline opens the PR itself: the user's request to run
   the mission is the authorisation to push this branch and open this one PR; nothing else is
   ever pushed.
   - When the Greptile wait wakes you: exit 4 (`GREPTILE none` or `GREPTILE skip`: it wrote nothing) → start
     no reviewer; `stage=ready stages.pr.status=done note="ready: PR #<n> open, no new Greptile rating; closes
     on merge"`, then step 8b. In the same `set`, only when `stages.pr.greptile` is empty (the first round):
     `stages.pr.greptile=none`; with `none` recorded, every later round of this mission skips the wait by
     itself (Phuc, 2026-12-20). A score of an earlier round stays. Exit 0 (Greptile wrote) → start the greptile
     reviewer (roles.md), end the turn. Exit 6 or any other (GitHub gave no answer) → arm the wait one more
     time; the second time → a notice, then as exit 4 without the `none`.
     `GREPTILE_OK` and exit 4 both → `mission_ops.py gate-pass <repo-basename> <id> --gate greptile`.
     `GREPTILE_OK` → release it, `stages.pr.greptile=<score>` (`<score>` as `N/5`; no number → `none`, only when the field is empty), `stage=ready
     stages.pr.status=done note="ready: PR #<n> open, Greptile <score>; closes on merge"`, then step 8b.
     `NEEDS_USER:` → `stages.pr.greptile=<score> stages.pr.status=waiting_user attention.terminal=<handle>
     attention.reason="Greptile <score>: <line>"`, keep its terminal, tell the user the handle,
     the score, the one line and the fixes page `<files>/greptile-review-fixes.html` (the
     greptile reviewer has opened it). In the same step write the inbox item: `python3 -I ${CLAUDE_PLUGIN_ROOT}/scripts/state.py
     escalate <repo-basename> <id> --station greptile --question '<Greptile score: the one line>'
     --option 'Fix' --option 'Accept as is' --option 'Abort mission' --detail
     <files>/greptile-review-fixes.html`, then `events+="inbox item <item id>"` (the id it
     prints). The user decides whether to fix. Their word closes the stop at once, before any fix
     work: release and close the greptile reviewer's terminal, set `attention=null` and run
     `state.py escalate-close <repo-basename> <id> --item <item id> --reason '<why>'` in the same
     step (an Inbox answer skips the `escalate-close`). Then, on fix:
     **Back to build** (step 8c) with gate `greptile`, `--report` the Greptile report and
     `--user-text` their word. If the user declines: `stage=ready
     stages.pr.status=done`, then step 8b.
   - When the merge watcher wakes you with `MERGED` (the **merged path**): `stage=merged
     note="merged; QA draft"`, `attention=null` (with `epic`: also `merged=true merge_sha=<sha>`, then
     Epics E4 right after this step), and `state.py escalate-close <repo-basename> <id>
     --reason 'merged'` in that step. A precheck or owner page worker still running is not released:
     let it finish (a precheck stopped mid-run leaves the simulator and its run worktree behind) and
     only release it on its `worker_done`. With a ticket, start the qa draft worker (roles.md "qa
     draft", `--worktree name:<id>`, `{qa_path}` = `<files>/qa-handoff.html`),
     `stages.qa.status=active`; with no ticket, `stages.qa.status=skipped`. End the turn. On the qa draft's
     `worker_done`, release it and record `stages.qa.path`:
     - `PUBLISHED: <url>` → `stages.qa.status=done` `events+="QA handoff published, ticket comment posted"`.
       Tell the user the url and "open the link → Share → your organization" (the tool cannot share it).
     - `CONFIRM: <n>` → `stages.qa.status=waiting_user attention.reason="QA handoff: <n> CONFIRM boxes open"`
       and the inbox item `state.py escalate <repo-basename> <id> --station qa_confirm --question 'QA handoff
       has <n> open CONFIRM boxes. Answer them, then publish.' --option 'Publish' --option 'Skip publish'
       --detail <page>`. Their answers (text) or "Publish" → start the qa draft worker again in finish mode
       (`{answers}` = their text), handle its `worker_done` the same way; "Skip publish" →
       `stages.qa.status=done`, nothing is published.
     - `failed` or an `escalation` from it → `stages.qa.status=failed`, tell the user.
     Run **Finish** (step 9) with `--reason "MERGED into <base>: PR #<n> (<sha>, <mergedAt>)"` once no
     precheck, UI/UX review, owner page or qa draft worker of this mission is active and the QA stop (if
     any) is answered. `CLOSED` without merge: `note="PR #<n> closed
     unmerged"`, `attention=null` (with `epic`: also `pr_closed=true`, then Epics E4), and in the same step `state.py escalate-close <repo-basename>
     <id> --reason 'PR #<n> closed unmerged'` (a Greptile item may still be open), tell the user
     and wait for their word. They go on and the PR is open again → `state.py pr-reopened <repo-basename> <id>` (with `epic`, then Epics E4), and arm the watcher again. Exit 2 (6 h without a
     result): re-arm the watcher.
8b. **Precheck, UI/UX review, owner page, risk gate** (stage `ready`, one after the other; the merge
   watcher keeps running). A mission with no ticket skips 1 (both precheck methods need a ticket) and starts at 1c.
   **Does this gate run?** Before each start of a check (review, ui_code, greptile, precheck, ui_review, owner_page; also a
   retry): `mission_ops.py gate-needed <repo-basename> <id> --gate <gate>`.
   - Exit 0 → start it. `run changed: …` (precheck only) → pass the printed file as `{changed_path}` and the last report
     as `{last_report}`.
   - Exit 4 (`skip: <why>`) → do not start it. **A skip counts as a pass:** its last result stays valid,
     `events+="<gate> not run again: <why>"`, and you go on as after its pass, with the same stage and note.
   - Any other exit → start it in full.
   After a pass (or his "Continue" or "Accept as is"): `mission_ops.py gate-pass <repo-basename> <id> --gate <gate>`. It stores
   the head that the gate started on, so a commit that came during the gate runs it again. In doubt a gate runs.
   1. Pick the method first: `state.py precheck-pick <repo-basename> <id>` prints `autogate` or
      `wb-ai-check` (round-robin over missions through `precheck_rr` in coordinator.json; a mission that
      already has a method keeps it, so a restart or a second precheck round prints the same word). Start
      the precheck worker (roles.md "precheck", `--worktree name:<id>`, `{precheck_method}` = that word,
      `{fixes_path}` = `<files>/precheck-fixes.diff`, `{changed_path}` and `{last_report}` from `gate-needed` or empty,
      `{setup_gap}` empty), `stages.precheck.status=active note="ready: dev
      precheck running (<method>)"`, end the turn. On its `worker_done`, release it, then:
      - **A/B metrics (1a)**, first, for every gate word except `SKIPPED` and only when a report path came
        back: `state.py precheck-metrics <repo-basename> <id> --from <json> --duration-sec <sec>`, where
        `<json>` = `precheck.json` in the report's folder, else `autogate.json` there, and `<sec>` = the
        seconds from the precheck lane's start event to this `worker_done`. Non-zero exit (no JSON file, bad
        JSON): a notice with its line; go on. It never blocks the steps below.
      - **Ticket post (1b)**, in the same step as the gate branch below, for every gate word except `SKIPPED`
        and only when a report path came back: start roles.md "ticket post" (`{report_path}` = that report,
        `{comment_path}`, `{post_path}` from Places, `{plugin_root}` = `${CLAUDE_PLUGIN_ROOT}`, `{slug}` =
        `<repo-basename>`, `{id}` = the mission id) and set `stages.precheck.post=active`. It never blocks:
        the gate branch goes on at once. On its `worker_done`: release it; `POSTED: <url>` →
        `stages.precheck.post=<url>` `events+="results posted to the ticket"`; `failed` →
        `stages.precheck.post=failed`, a notice with its line; never retry on your own.
      - `SKIPPED` → `stages.precheck.status=done stages.precheck.gate=skipped`, `gate-pass --gate precheck`, go to 1c.
      - any other gate word, also `GREEN`, with a JSON file: `mission_ops.py precheck-verdict <repo-basename> <id> --from <json>` prints
        `go|retry|stop: <counts>` and writes `<files>/not-checked.md`:
        - exit 0 (`go`: no defect; the list can be empty) → no stop. `stages.precheck.status=done
          stages.precheck.gate=<word> stages.precheck.path=<report path>`, `events+="precheck: <counts>"`,
          `gate-pass --gate precheck`, go to 1c. He reads the list at the risk gate.
        - exit 6 (`retry`: not one live case ran, so the setup is broken) and `stages.precheck.retried` is not set →
          `stages.precheck.retried=true stages.precheck.method=""`, `state.py precheck-pick <repo-basename> <id> --method
          <the other method>`, and start the precheck once more with `{setup_gap}` = the printed line.
        - exit 5 (`stop`: a defect, or nothing was checked), or `retry` for the second time → the stop below.
      - **The stop** (`stop`, a second `retry`, `failed`, no JSON file, or no gate word: use `failed` as the word):
        `<line>` = the printed line when there is one →
        `stages.precheck.status=waiting_user stages.precheck.gate=<word> stages.precheck.path=<report path>
        attention.reason="precheck <word>: <line>"` (no `attention.terminal`), tell the user the line,
        the report and `<files>/precheck-fixes.diff`, and write the inbox item `state.py escalate
        <repo-basename> <id> --station precheck --question 'Dev precheck <word>: <line>' --option 'Continue'
        --option 'Fix' --option 'Check again' --option 'Abort mission' --detail <report path>`, then `events+="inbox item <item id>"`.
      - The user's word, in one step: `stages.precheck.status=done attention=null` and `state.py
        escalate-close <repo-basename> <id> --item <item id> --reason '<their word>'` (an Inbox answer
        skips the `escalate-close`). Then: Continue → `gate-pass --gate precheck`, 1c. Check again (with or without text) → start
        the precheck again with `{setup_gap}` = his text or the line, and `{last_report}` = this report. Fix (with or without text) → `state.py count
        <repo-basename> <id> fix_precheck` (A/B metric `fix_rounds_triggered`; no limit), then **Back to build** (step 8c)
        with gate `precheck`, `--report` the report, `--line 'dev precheck <word>: <line>; fixes diff <files>/precheck-fixes.diff'`
        and `--user-text` their text. Abort → Abort.
   1c. **UI/UX review on the screenshots** (only when the diff changes UI files; Phuc, 2026-12-10). The precheck left no
      screenshot (skipped, or no live case) and `gate-needed --gate ui_code` says skip → there is nothing new to see:
      `stages.ui_review.status=done`, go to 2. Run `mission_ops.py
      ui-changed <repo-basename> <id>`. `no` → `stages.ui_review.status=skipped`, go to 2. `yes` → start
      roles.md "ui reviewer" (`--worktree name:<id>`, `{report_path}` = the precheck report or empty,
      `{ui_files}` = the files it printed, `{ui_review_path}` = `<files>/ui-review-<n>.md`, n = 1 + the
      ui-review files that exist), `stages.ui_review.status=active note="ready: UI/UX review"`, end the turn.
      On its `worker_done`, release it, record `stages.ui_review.path` and `stages.ui_review.verdict`, then:
      - `APPROVED` → `stages.ui_review.status=done`, `gate-pass --gate ui_review`, go to 2.
      - `FIX:` → **Back to build** (step 8c) with gate `ui_review`, `--report` the review.
      - `NEEDS_USER:` (a taste or product call) → `stages.ui_review.status=waiting_user
        attention.reason="UI/UX: <line>"`, tell the user the line and the review, and write the inbox item
        `state.py escalate <repo-basename> <id> --station ui_review --question 'UI/UX review: <line>' --option
        'Fix' --option 'Accept as is' --detail <review path>`, then `events+="inbox item <item id>"`. Their
        word: `stages.ui_review.status=done attention=null` and `escalate-close` (skipped for an Inbox
        answer); "Accept as is" → 2; "Fix" or other text → **Back to build** with gate `ui_review` and
        `--user-text` their text.
   2. If `risk_tier=fast` (never promoted by `diff-check` or any gate block), skip the owner page
      worker: `stages.handoff.status=skipped stages.handoff.risk=Low note="ready: fast lane (Low); merge when you like"` and skip step 3
      (cases not checked: add the count to the note and write the notice, as in step 3).
      Otherwise start the owner page worker (roles.md "owner page", `{page_path}` = `<files>/owner-page.html`,
      `{precheck_path}` = the report or empty, `{not_checked_path}` = `<files>/not-checked.md` or empty), `stages.handoff.decision=null` (his word was for the old page) `stages.handoff.status=active note="ready: owner page"`, end
      the turn. On its `worker_done` release it, record `stages.handoff.path=<page>
      stages.handoff.risk=<Low|Medium|High>` and `gate-pass --gate owner_page`; no `RISK:` word or `failed` →
      `stages.handoff.risk=High`, no `gate-pass`, and tell the user the page failed. Score the page (a script, no model): `node
      ~/brain/evals/agent-work-handoff/grade.mjs <page> - -` prints JSON; record
      `stages.handoff.score=<its score>` (no `score` key or a failure: leave it empty).
   3. **Risk gate.** (`autopilot=true` and Low or Medium: Auto-pilot (Advisor) first.) `<k>` = the number in the first line of `<files>/not-checked.md` (0 when there is no file). Low →
      `stages.handoff.status=done note="ready: risk Low; merge when you like"`; k > 0 → add `; <k> not checked` to the
      note, and a notice with the path of the list.
      Medium or High → `stages.handoff.status=waiting_user attention.reason="risk <level>: <line>"` (no
      `attention.terminal`), tell the user the level, the line and the page, and write the inbox item
      `state.py escalate <repo-basename> <id> --station risk_gate --question 'Risk <level>: <line>. Not checked by
      the precheck: <k> (list on the page). Read the owner page, then merge or ask for a fix.' --option 'I will merge' --option 'Fix first' --detail <page>`,
      then `events+="inbox item <item id>"`. The user's word, in one step: `stages.handoff.status=done
      attention=null stages.handoff.decision=<merge|fix>` and `escalate-close --item` (skipped for an Inbox answer); then "I will merge" →
      `note="ready: risk <level> reviewed; merge when you like"`; "Fix first" or other text → **Back to build**
      (step 8c) with gate `risk_gate`, `--report` the owner page and `--user-text` their text. You never merge, except with `advisor-merge` in Auto-pilot.
8c. **Back to build** (any gate's FIX: reviewer, Greptile, precheck, UI/UX reviewer, risk gate, a merge conflict,
   a changed early choice, or "Request fix"; Phuc, 2026-12-10). In one step:
   1. `mission_ops.py gate-block <repo-basename> <id> --gate <gate> --line '<the one line>' [--report <path>]...
      [--user-text '<their text>']` writes `<files>/fix-request-<n>.md` and logs the block to
      `gate-blocks.jsonl` (it prints `{"round": n, "path": ...}`). The log shows which gate stops the build
      most, so the build step can be improved (`/factory-weekly`).
   2. `stage=build stages.build.status=active note="back to build: <gate> #<n>"`
      `events+="back to build: <gate> #<n>"`, `attention=null`.
   3. Start a fix-round implementer (roles.md "implementer (fix round)", `--worktree name:<id>` plus the
      flags from `state.py role get implementer_fix --mission <repo-basename> <id>`, `{review_path}` = the fix request, `{decisions}` = their text or empty,
      `{round}` = n). End the turn.
   On its `succeeded`: release it, `stages.build.status=done`, then step 7 (when the reviewer runs again: round N+1,
   report `review-N+1.md`, all earlier reports and fix requests listed as previous reports). After its `APPROVED` or a
   skip: no PR yet → step 8. PR open → `mission_ops.py push` (same PR; skip `pr-split` and `pr-create`; also when
   every gate is skipped), then Greptile: run → `stage=pr stages.pr.status=active` and arm its wait; skip → `stage=ready
   stages.pr.status=done`. Then 8b. Each gate runs only when `gate-needed` says so (Phuc, 2026-12-22: a fix sends the
   mission back only through the gates that it can change). No precheck → no ticket post. **Risk gate after a fix:** the
   owner page was skipped and `stages.handoff.decision=merge` → his word stays valid, `note="ready: risk <level>
   reviewed; merge when you like"`; any other case → the stop of step 3 again. There is no round limit. An implementer
   `failed` follows step 6's rule. The merge watcher stays armed throughout.
9. **Close.** A `ready` mission stays on the board until its PR is merged. The merge watcher
   normally closes it; whenever the user says a mission is done or asks where missions stand,
   also run for every `pr`/`ready` mission:
   `gh pr list --repo <owner_repo> --head <branch> --state merged --json number,mergeCommit,mergedAt`. A merged PR →
   the merged path in step 8 (QA draft, then Finish). The user's word without a merged PR → **Finish** with
   `--reason "user: <their words>"`.
   **Finish**, in this order:
   1. Release any worker the mission still holds: `worker-show --dispatch <id>` for each id in
      its `dispatches`, release what is still reclaimable (`terminal close` on `retained`); stop
      its watchers (`TaskStop`).
   2. Ticket (skip with no ticket; for a multi-ticket bundle, loop over every active ticket in
      `tickets`; dropped tickets stay untouched): `orca linear issue <TICKET> --json`; only when the state name
      is `In Progress`, `orca linear status set <TICKET> --to "Dev Complete" --json`,
      `events+="ticket Dev Complete"`. Any other state stays as it is; tell the user its name. On
      `linear_invalid_state` leave it and tell the user; any other Linear error: follow the
      orca-linear Errors rules once, then tell the user. A ticket step never blocks Finish.
   3. `flow.live_cases` on: first `mission_ops.py base-worktree <repo-basename> <id> --remove`. `flow.wave` on: first `mission_ops.py precheck-worktree-remove <repo-basename> <id>`. Exit 5 (`kept: <path>`) → a notice with the path, go on.
      `orca worktree rm --worktree name:<id> --json`, never `--force`. Orca also deletes the
      local branch when it can prove it merged; otherwise the branch stays. On failure (e.g.
      uncommitted files) keep the worktree, add `; worktree kept: <error.code>` to the reason
      (the code only, no message text) and tell the user the full error.
   4. `state.py escalate-close <repo-basename> <id> --reason '<reason>'`, so no stale item stays
      in the factory inbox.
   5. Metrics line, only when the PR merged (not on the user's word alone): `gh pr view <n> --repo
      <owner_repo> --json createdAt,mergedAt,mergeCommit`, then `state.py metrics add <repo-basename> <id>
      --merged-at <mergedAt> --merge-sha <mergeCommit.oid> --pr-created-at <createdAt>` and
      `events+="metrics line <printed id>"`. It runs before `done`, so the lanes are still in the file.
      Running it again for the same merge prints the same id and writes nothing. A failure never
      blocks Finish: tell the user the error. Validate, risk and revert fields stay empty; Phuc fills
      them on the Health screen of the factory inbox.
   6. `state.py done <repo-basename> <id> --reason "<reason>"`. `done` hides the row.
   7. Only when step 5 wrote or printed a line: `mission_ops.py later-fixes` in background Bash. It counts for all merged missions the
      later fixes on their lines (Health page). Do not wait for it. Its end needs no action; a non-zero exit → a notice with the error.
10. **Abort** (only when the user says stop). Release every worker of the mission: for each
   id in its `dispatches`, `worker-show --dispatch <id>`, then `worker-release`, or
   `worker-stop` then `worker-abandon` when stop fails (active workers too), stop its
   watchers (`TaskStop`), then `state.py escalate-close <repo-basename> <id> --reason '<one
   line>'`, then `state.py abort <repo-basename> <id> --reason "<one line>"`.
   `flow.live_cases` on: last `mission_ops.py base-worktree <repo-basename> <id> --remove`. `flow.wave` on: last `mission_ops.py precheck-worktree-remove <repo-basename> <id>`. Exit 5 (`kept: <path>`) → name the path with what was left behind.
   `flow.stack` on: then `mission_ops.py stack-drop <repo-basename> <id>`.
   Tell the user what was left behind: untracked spec/plan files (if step 5 did not remove them), a worktree,
   a branch, an open PR. You delete nothing.

State vocabulary: `stage` is one of `read validate spec plan queue worktree recheck build review pr ready merged done aborted`
(`queue` and `recheck`: epic children only, Epics E2 and E5)
(`pr` = PR open, Greptile check running or waiting on the user; `ready` = Greptile done,
waiting for the merge; `merged` = PR merged, QA draft and Finish still to run; `done` and `aborted` are terminal: the board hides them and stops
auto-opening); every
`stages.<name>.status` is one of `pending active waiting_user done failed`. Create with
`state.py new <repo-basename> <id> --ticket <TICKET> --title "<title>" --repo <repo> --base-branch <base> --run-id <shared>`.
Every stage change is one `state.py set <repo-basename> <id> stage=<name> stages.<name>.status=<status> note="<board line>" events+="<what happened>"`,
plus the ids and paths the receipt gave (`dispatches+=`, `settled+=`, `stages.spec.path=`, `stages.build.workers+=`,
`stages.pr.number=`). The board polls the file; nothing else updates it.

**Attention = a terminal the user should open.** Whenever you tell the user a terminal handle
(senior brainstorm, implementer `failed`, reviewer or greptile `NEEDS_USER`, an `escalation`),
set it in the same `state.py set`: `attention.terminal=<handle> attention.reason="<one line>"`.
The board turns that into a switch button (hotkeys 1..9 down the switch rows) that runs `orca terminal
switch`. Clear it with `attention=null` in the `set` that records the stage moving on or the
user's answer. For an implementer `failed`, reviewer or greptile `NEEDS_USER` or an
`escalation`, that step also writes or closes its factory inbox item: `state.py escalate` when
`attention` is set, `state.py escalate-close <repo-basename> <id> --item <item id> --reason '<why>'`
when it is cleared (Outside asks, Inbox answers). `<item id>` is the id of the mission's latest
`inbox item <id>` event: `--item` closes that one item only, so an answer for one stop leaves the
items of other stations open. Finish, Abort, P2 and PR closed
unmerged run it without `--item` (every open item of the mission). `escalate` keeps one item per
mission and station: an open item with no answer is reused (it prints that id and writes
nothing); a sending or failed one is closed ("replaced by a new stop") and a new item is
written. Record the printed id in `events+=` as usual. `escalate-close` exit 4 prints the count, then `skipped <item id>` per item
it could not lock (the inbox server is sending it): tell the user (and a notice); the Inbox
answers guard covers the answer that may still arrive.

**Every "tell the user" is also a notice.** The coordinator terminal may have nobody watching
it, so each time this skill says "tell the user", also run `state.py notice add --kind <kind>
--mission <id> --line '<the one line>'` (no `--mission` when no mission is involved). This
covers dropped messages, Binding failures, `consumer_fenced`, Linear errors and kept files or
worktrees. The board shows open notices; every status reply lists them; clear one with
`state.py notice clear <id>` only when an ask or the user says so.

**Free text goes in single quotes.** The text you put in `reply --body`, `notice add --line`,
`note add`, `send --body` and every `--summary` comes from tickets, asks and workers: write it as
`'<text>'`, and write each `'` inside it as `'\''`. Double quotes would let `$`, backticks and
`\` in that text expand in the shell.

## Plan mode

`mode=plan` runs steps 1 to 4 only. The output is `spec.md` + `plan.html` in `<repo>/<prep_dir>`,
committed on the current branch of `<repo>`. No worktree, no build, no PR, no ticket status
change, nothing pushed. The user's request for plan mode is the authorisation for this one
commit.

- **Folder.** `prep_dir` is `docs/preparation/<id>-<slug>` (no ticket: `docs/preparation/<id>`,
  the id already holds the slug). Pick it once, store it with `state.py set ... prep_dir=<rel>`,
  and build every plan-mode path from the stored value, never from the slug again. Before
  storing it, look for `<repo>/docs/preparation/<id>`, and with a ticket also
  `<repo>/docs/preparation/<id>-*` (a no-ticket id checks the exact folder only). One
  exists → tell the user its path and the two choices: reuse it as `prep_dir` (its `spec.md` and
  `plan.html` are replaced and the commit updates them), or Abort. Wait for their word.
- **P1. Commit.** Both `stages.spec.path` and `stages.plan.path` must be under
  `<repo>/<prep_dir>`; otherwise go to Switch, never commit a full-flow path.
  `mission_ops.py prep-commit <repo-basename> <id> --scope <scope>` prints `<sha>`. It refuses
  (exit 3) on a path outside `<prep_dir>`, a detached HEAD, or a merge, cherry-pick, revert or
  rebase in progress; otherwise it commits only `<spec> <plan>` (`#<TICKET> docs(<scope>): add
  spec and plan`, no ticket: no `#<TICKET> `), so the user's other staged work stays out. Never
  `--no-verify`, never `--amend`. On any refusal or failure (e.g. a pre-commit hook) both files
  are unstaged again; `stages.plan.status=failed note="commit: <one line>"`, tell the user the
  full error, wait for their word. On it: `mission_ops.py prep-status <repo-basename> <id>`
  exit 0 prints the sha the user committed: that is `<sha>`, go to P2. Exit 1 (not committed)
  → run P1 again.
- **P2. Finish.** Release any worker the mission still holds (Finish step 1), then
  `state.py set ... stages.plan.status=done attention=null`, `state.py escalate-close
  <repo-basename> <id> --reason 'planned: <sha>'` (Finish step 4) and
  `state.py done <repo-basename> <id> --reason "planned: <sha> <prep_dir>/"`. Skip Finish steps
  2 and 3.
- **Switch.** When the user says "switch <id> to plan mode": `state.py show` it. Stage `worktree`
  or later → refuse, tell the user Abort is the way out. Stage `read`, `validate`, `spec` or `plan` → pick
  `prep_dir` as in Folder, then `state.py set ... mode=plan prep_dir=<rel>
  events+="switched to plan mode"` (when step 3 or 4 routes back here, `mode` and `prep_dir`
  are already stored: skip this). Apply these in order:
  1. Spec. Already inside `<prep_dir>` → go to 2. Senior not started → step 3 as written for `mode=plan`. Senior running → wait for its
     `worker_done` (step 3), then move. Senior done → move, but only while no planner of this
     mission is running; a running planner reads the spec, so wait for its `worker_done` first. Move =
     `mission_ops.py move-doc <repo-basename> <id> --to <prep_dir>/spec.md`, which prints
     `{"path", "action"}`: `moved` (was untracked) or `copied` (tracked: tell the user); then
     `stages.spec.path=<path>`.
  2. Plan, only after the spec sits in `<prep_dir>`. Plan already inside `<prep_dir>` → Cleanup,
     then P1. Planner not started → step 4 as written for `mode=plan`. Planner running → wait for
     its `worker_done` (step 4 routes back here). Planner done with a plan outside `<prep_dir>`:
     `stages.plan.plan_only_ran` is true → do not start another planner;
     `stages.plan.status=failed note="plan-only planner wrote outside <prep_dir>"`, tell the user,
     wait for their word. Otherwise `stages.plan.old_path=<its plan path>` (empty when
     `spec-is-plan: yes`: that path was the spec, already moved), then start "planner (plan
     only)" with `{existing_plan}` = the old path (empty when `spec-is-plan: yes`) and
     `stages.plan.plan_only_ran=true`; its `worker_done` goes through step 4.
  - **Cleanup.** `stages.plan.old_path` set → `mission_ops.py remove-old-plan <repo-basename>
    <id>`: untracked → removed; tracked → listed under `kept`, tell the user; then
    `stages.plan.old_path=""`. Not set → nothing.
  - Never switch back to the full flow.
- **Abort** in plan mode leaves `<prep_dir>` behind, untracked or modified; tell the user.

## Multi-ticket bundles

Design: `docs/superpowers/specs/2026-12-15-multi-ticket-mission-design.md`. Several small, related
tickets in the same app area run in **one mission**: one worktree, one branch, one PR, and **one
shared live walk (`precheck`)**. Commits, spec/plan ownership, Linear transitions, precheck ticket
posts, and QA handoffs (`qa-handoff-<TICKET>.html`) stay separated per ticket. A bundle is a normal
mission record with `tickets: [...]` and `dropped_tickets: []` (not an epic).

**B1. Intake.** `/pipeline <T1> <T2> ... [--name "<group>"] [--repo <repo>]` (or multi-ticket Inbox
Launch ask):
1. Fetch every ticket with `orca linear issue <T> --children --depth 1 --json`. Any ticket with
   children (an epic) → refuse with a notice and create nothing. Skip `completed`, `canceled`, or
   `duplicate` tickets with a notice; if 1 remains → normal single-ticket Intake; if 0 → refuse.
2. Mission id & branch: with `--name "<group>"`, `id` = slugified group name, `title` = `<group>`;
   without `--name`, `id` = `<first-ticket-lower>-bundle`, `title` = short area title synthesized from
   the tickets. Branch is `feature/<id>`.
3. `state.py new <repo-basename> <id> --tickets <T1,T2,...> --title '<title>' --repo <repo>
   --base-branch <base> --run-id <shared> [--flow <name>=on]` (plus `--autopilot` if requested).
4. Write `mission.md` with `mission_ops.py ticket-pack <repo-basename> <id>` (step 1, With a ticket: also its `linear-project.json`): a bundle
   header with all active tickets, then one `## <TICKET>: <title>` section per ticket with its description,
   comments, links and images. Then run step 2 (Read) once across the shared area.

**B2. Validate & drop.** The validator emits per-ticket verdicts (`CLEAR [tier: fast|full]` or
`UNCLEAR`) in `validate.md` / `validate.html`. `risk_tier=fast` only when **every** ticket is
`CLEAR [tier: fast]`. When some tickets are `UNCLEAR`, include a `Drop unclear (<list>)` option on
the `validate` inbox item. If the user chooses drop (or replies `drop <TICKET> ...`):
1. Run `state.py drop-ticket <repo-basename> <id> <TICKET> --reason 'unclear at validate'` for each
   dropped ticket (refused if it would leave 0 tickets → abort instead).
2. Write `validate-answers.md` noting which tickets were dropped (plus any answers for kept tickets),
   clear `attention`, and proceed to step 3 (Spec) with the remaining `tickets`.
Post-build drops (at Review, Precheck, or UI review) use the normal `Fix` path: the user's text tells
the fix-round implementer to revert `<TICKET>`'s changes, and the coordinator runs
`state.py drop-ticket <repo-basename> <id> <TICKET> --reason '<why>'` so Linear/QA skip it.

**B3. Spec, Plan, Build, Review, PR.**
- `senior` writes one `spec.md` with shared area context + one `## <TICKET>` section per active
  ticket. `planner` tags every task with exactly one `ticket: <TICKET>` (no mixed-ticket tasks).
- Implementers commit with `#<TASK_TICKET> <type>(<scope>): <what>` (one ticket per commit).
- `mission_ops.py diff-check` automatically checks bundle commit prefixes and per-ticket coverage.
- `reviewer` writes `pr-body.md` with PR title `<type>(<scope>): <group title> (#T1 #T2 ...)` and
  `Closes T1, Closes T2, ...` in the body. 1 PR, 1 Greptile pass.

**B4. Shared Precheck (1 live walk), Per-Ticket Posts & N QA Handoffs.**
- **Precheck (step 8b.1):** Pass `{TICKETS}` = comma-separated active `tickets` and `{spec_path}` to
  the precheck worker so `autogate` / `wb-ai-check` boots the simulator/app **once**, walks all
  active tickets in one session, and tags each walked case in `precheck.json` / `autogate.json` with
  `ticket`.
- **Ticket post (step 8b.1b):** Start **1** `ticket post` worker with `{TICKETS}` = active `tickets`.
  It filters `precheck.json` per ticket, checks each with `mission_ops.py comment-check <slug> <id>
  --name ticket-comment-<T>.md`, posts each ticket's own comment, and returns per-ticket URLs
  recorded in `stages.precheck.posts.<T>`.
- **QA draft (step 8 merged path):** Start **1** `qa draft` worker with `{TICKETS}` = active
  `tickets`. It generates N separate `<files>/qa-handoff-<T>.html` pages from the shared walk + diff,
  checks each with `mission_ops.py confirm-count <slug> <id> --name qa-handoff-<T>.html`, publishes
  and comments on every ticket with 0 open CONFIRM boxes, and raises at most one `qa_confirm` stop
  listing any tickets still holding open CONFIRM boxes. Record per-ticket results in
  `stages.qa.pages.<T>`.

## Epics

Design: `docs/superpowers/specs/2026-12-10-epic-missions-design.md` and `docs/superpowers/specs/2026-12-18-epic-auto-chunking-design.md`. An epic is a Linear ticket with
child tickets. When ≥ 2 kept unstarted children exist (unless `--no-chunk` is passed), E1b silently
chunks them into 2–4 ticket Multi-ticket Bundles (or solo 1-ticket missions for large/isolated items).
Each chunk is a normal mission with `epic=<eid>`; the epic record (`state.py epic ...`) holds the
children and the order. You never read `epic.md`, `children.json`, `relations.json`, `chunks.json`,
`order.json` or `order.html`: paths, one-line bodies and `state.py` exit codes only. `<eid>` = the
epic ticket lower-case; `<efiles>` = `state.py file dir <repo-basename> <eid>`.

**E1. Intake.** In step 1, after the repo check and before `state.py new`: `orca linear issue <TICKET>
--children --depth 1 --json`. No children → a normal mission. Children → an epic:
`--plan-only` or `/pipeplan` → refuse, a notice, create nothing.
1. Keep each child whose `state.type` is `triage`, `backlog` or `unstarted`. Skip `completed`,
   `canceled`, `duplicate`. A `started` child: `state.py list <repo-basename>` shows an open mission
   with its id → it joins (`state.py set <repo-basename> <child id> epic=<eid>`; at stage `merged`
   also `merged=true merge_sha=<sha>`, the sha from `gh pr view <n> --repo <owner_repo> --json
   mergeCommit`; it keeps its own `flow`: with `--flow <name>=on` for this epic, and not true in the child → a notice `<child id>: joined, without <name>`); else skip it with a notice `epic <eid>: <TICKET> started with no mission; skipped`.
   Nothing kept or joined → a notice, create nothing.
2. Tie-break order: the order in which the children's ticket ids first appear in the epic
   description (its "In this epic" table); children it does not name follow in Linear's order.
3. Write `<efiles>/epic.md` (the epic text), `<efiles>/relations.json` (for each kept child,
   `orca linear issue <child> --relations --json` → `{"<TICKET>": {"blocked_by": [...], "blocks": [...]}}`),
   and `<efiles>/children.json` (JSON array of `{ticket, title, description, comments, labels, tie_break, joined}`
   for all kept + joined children), all via `state.py file write`.
4. Epic ticket: the step 5 ticket rule now (`triage`/`backlog`/`unstarted` → In Progress).
5. **Auto-chunking vs direct:**
   - If `len(kept) >= 2` and `--no-chunk` was NOT passed:
     `state.py epic new <repo-basename> <eid> --run-id <shared> --ticket <TICKET> --title '<title>'
     --repo <repo> --base-branch <base> --kept-tickets <T1,T2,...> [--joined <id,...>] [--autopilot] [--flow <name>=on|off]`,
     then go to **E1b (Chunk)**.
   - Otherwise (`len(kept) <= 1` or `--no-chunk`): a kept child whose id a closed mission already
     holds (`state.py list --all`) gets `<id>-r<n>` (first free `n` from 2). Run
     `state.py epic new <repo-basename> <eid> --run-id <shared> --ticket <TICKET> --title '<title>'
     --repo <repo> --base-branch <base> --children <id,...> [--autopilot] [--flow <name>=on|off]`, spawn each kept child
     as a normal mission with `--epic <eid>` + step 2, and record `events+="<n> missions, <k> skipped: <tickets>"`.

**E1b. Chunk.** Silent and automatic (no user stop). Start `chunker` (roles.md "chunker",
`--worktree path:<repo>`, `{epic_md}` = `<efiles>/epic.md`, `{children_json}` = `<efiles>/children.json`,
`{relations}` = `<efiles>/relations.json`, `{chunks_json}` = `<efiles>/chunks.json`). Record
`epic set ... chunks.dispatches+=<id>` (no lane, no mission `dispatches`). End the turn. Routing:
`state.py owner <dispatchId>` prints `<repo-basename> <eid> epic-chunk-live` → this step;
`epic-chunk-settled` → no action. On its `worker_done`: `epic set ... chunks.settled+=<id>`, release
it, then `state.py epic apply-chunks <repo-basename> <eid> <efiles>/chunks.json`:
- exit 0 → prints `{"chunks": [{"id", "title", "tickets", "why"}, ...]}`. Post notice
  `epic <eid>: chunked <n> tickets into <m> missions`. For each chunk in the printed JSON:
  - 1 ticket → normal Intake (`state.py new <repo-basename> <id> --ticket <T> --title '<title>' --epic <eid> ...`) + `mission_ops.py ticket-pack` + step 2.
  - ≥ 2 tickets → bundle Intake (`state.py new <repo-basename> <id> --tickets <T1,T2,...> --title '<title>' --epic <eid> ...`) + `mission_ops.py ticket-pack` (one `## <T>: <title>` section per ticket) + step 2.
  All chunk missions read, validate, spec and plan in parallel.
- exit 3, or the chunker `failed` / escalated / gone (Binding: `worker-show` of the last
  `chunks.dispatches` id shows it ended with no `worker_done`): first time, retry once
  (`epic set chunks.retry=1`). Second time: `state.py epic apply-chunks <repo-basename> <eid> --solo`,
  post notice `epic <eid>: chunking failed twice, running 1 mission per ticket`, then spawn each
  printed solo chunk as above.

**E2. Queue.** Step 4 of a mission with `epic` ends here, never in step 5:
`stage=queue stages.queue.status=active note="waits for epic order"`. Then `state.py epic status
<repo-basename> <eid>`: `chunking` or `waiting <n>` → end the turn; `missing <ids>` (intake stopped early) → E1b
spawn step for each id, then end the turn; `all-planned` and the epic `status` is `planning` (`epic
show`) → E3. A joined child counts as planned at any stage.

**E3. Order.** `state.py epic set ... status=ordering`. Start the orderer (roles.md "orderer",
`--worktree path:<repo>`; `{children}` one line per open child in tie-break order: `<id> <T1,T2,...>
<plan path>` using `mission_tickets(m)`, plus ` running` for a joined child (closed children are left out); `{order_json}` =
`<efiles>/order.json`, `{order_html}` = `<efiles>/order.html`). It belongs to the epic, not to a
child, so Finish or Abort of a child never stops it: `epic set ... order.dispatches+=<id>
order.path=<efiles>/order.html` (no lane, no mission `dispatches`). End the turn. Routing:
`state.py owner <dispatchId>` prints `<repo-basename> <eid> epic-live` → this step;
`epic-settled` → a re-sent message, no action. On its `worker_done`: `epic set ...
order.settled+=<id>`, release it, then `state.py epic apply-order <repo-basename> <eid> <efiles>/order.json`
(run again after a restart, it prints the stored result and changes nothing):
- exit 0 → for each child with waits: `note="waits <TICKET>, ..."`. A notice `epic <eid>: order
  ready, <printed line>; page <efiles>/order.html`. No stop (Phuc, D2). Then E4.
- exit 3, or the orderer `failed` / escalated / gone (Binding: `worker-show` of the last
  `order.dispatches` id shows it ended with no `worker_done`): the first time, start the orderer once more
  (`epic set order.retry=1`). The second time: `state.py epic apply-order <repo-basename> <eid>
  --serial`, a notice `epic <eid>: order failed twice, building one by one`, then E4.

**E4. Release.** `state.py epic ready <repo-basename> <eid>` prints the children that may build now.
For each:
- `waits_for` empty → `stages.queue.status=done stages.recheck.status=skipped`, step 5.
- `waits_for` set → `stages.queue.status=done`, `mission_ops.py fetch-base <repo-basename> <id>` →
  `<ref>`, step 5 with `orca worktree create ... --base-branch <ref>` (diff and PR still use
  `base_branch`), then E5 before step 6.
Then `state.py epic blocked <repo-basename> <eid>` (`<stage>` is `aborted`, `done`, `pr-closed` or
`missing`): each line `<waiter> <awaited> <stage>` whose
waiter has no event `epic wait <awaited>` yet (one that is older than `epic wait over <awaited>` or `started again on …` does not count) → `events+="epic wait <awaited>"`,
`attention.reason="waits for <TICKET>, which is <stage> without a merge"`, a notice, and the inbox item
`state.py escalate <repo-basename> <waiter> --station epic_wait --question '<the reason>' --option
'Drop the wait' --option 'Abort mission'` (`events+="inbox item <id>"`). "Drop the wait" →
`waits_for=<the list without it>` `attention=null`, then E4; "Abort mission" → step 10.
E4 runs: after `apply-order`; in the merged path (step 8) of a mission with `epic`; after Finish
or Abort of a child; at Binding step 7 for every epic `state.py epic list` shows as `building`.

**E5. Re-check.** `stage=recheck stages.recheck.status=active note="plan re-check"`. Start "plan
re-check" (roles.md, `--worktree name:<id>`; `{merged}` one line per awaited mission: `<TICKET> PR
#<n> <merge_sha>` from its state). End the turn. First word of its body:
- `PLAN_OK` → `stages.recheck.status=done stages.recheck.verdict=ok`, step 6.
- `PLAN_UPDATED` → parse its second line as in step 4, `verdict=updated`, step 6.
- `SPEC_STALE: <line>` → `stages.recheck.status=waiting_user attention.terminal=<h>
  attention.reason="spec stale after merge: <line>"`, keep its terminal, the inbox item
  (`--station recheck --option 'Run spec again' --option 'Build as planned' --option 'Abort
  mission'`). "Run spec again" → step 3 (auto) and step 4 with `--worktree name:<id>` and the
  worktree spec and plan paths as destinations, then E5 again (it commits them). "Build as
  planned" → step 6. "Abort mission" → step 10.
- `FAILED: <line>` or `failed` → `stages.recheck.status=failed`, tell the user, wait for their word.

**E6. End.** After E4 in Finish or Abort of a child of an epic that is not `aborted`: `state.py epic
status` prints `all-closed merged=<n>`: `n` ≥ 1 → `epic set ... status=done events+="all children
closed"`, epic ticket by Finish step 2's rule (In Progress → Dev Complete), a notice; `n` = 0 →
`epic set ... status=aborted`, the ticket stays, a notice. Close `epic.advisor.terminal` if set. "Stop <epic>" from the user →
`epic set ... status=aborted` FIRST, then Abort (step 10) every open child, stop the chunker or orderer if
either runs, and close `epic.advisor.terminal` if set; the ticket stays. Aborting one child of a `planning` epic → E2's `epic status` check
(the order may now run).

## Auto-pilot (Advisor)

Design: `docs/superpowers/specs/2026-12-10-scheduled-start-and-autopilot-advisor-design.md`. Opt-in
per mission or epic from the Factory Inbox (`autopilot: true` in the launch or schedule ask; pass
`--autopilot` to `state.py new` or `state.py epic new`; epic children inherit the epic's flag).
Mid-flight toggle ask (`Set autopilot on|off for mission|epic <slug>/<id>`): update `autopilot`
with `state.py set` (for an epic, also update all its open children) and reply.

- **Who decides (Phuc, 2026-12-30, after the backtest):** the Advisor follows
  `skills/pipeline/references/advisor-profile.md` and decides alone only at `review`, `qa_confirm` and
  `risk_gate` (Low and Medium, base `VNEXT_DEV`), and only with high confidence. `state.py` enforces it
  (`ADVISOR_SOLO`). Every other stop goes to Phuc with the normal `state.py escalate`, also with autopilot
  on: do not start the Advisor for it. This includes a High `risk_gate`.
- **Interception (`review`, `qa_confirm`, `risk_gate`):** Whenever a mission with `autopilot=true` reaches a stop
  that would call `state.py escalate` with one of these stations. At `risk_gate` this is step 8b.3 for Medium **and**
  Low (also the fast lane), when `base_branch` is `VNEXT_DEV`: options `I will merge` and `Fix first`.
  1. Check loop caps: `state.py count <slug> <id> advisor_station:<station>` (limit 2) and
     `state.py count <slug> <id> advisor_total` (limit 8). Either exits 5 → fall back to normal
     human `state.py escalate` + notice `"autopilot loop cap reached at <station>"`.
  2. Resolve the Advisor owner: the epic (if `m.epic` is set) or the mission (if standalone).
     If the epic's Advisor already has an unsettled dispatch in `advisor.dispatches`, append the
     stop `{slug, id, station, question, options, detail_path}` to `epic.advisor.queue` and wait.
  3. **Lazy spawn / reuse:** If `advisor.terminal` is empty, start `roles.md` "advisor" with
     `--worktree path:<repo>` plus the flags from `state.py role get advisor --mission <slug> <id>`
     (which includes `--keep-open`) and `--run <shared>`, rename it `advisor <id-or-eid>`, and record `advisor.terminal=<handle>`.
     Otherwise reuse it with `--terminal <advisor.terminal> --run <shared>` (omit `--agent`,
     `--model`, `--effort`, `--worktree`); if the terminal is gone, clear `advisor.terminal` and
     spawn a fresh one. Record `advisor.dispatches+=<dispatchId>` and a lane `advisor <station>`.
- **Verdict (`worker_done`):** Settle `advisor.settled+=<dispatchId>`. Do **not** close the
  Advisor terminal (keep it open for reuse until Finish/Abort or Epic E6). Act on the first word:
  - `DECISION: <text>` with the line `CONFIDENCE: high` → first
    write a closed audit item (`state.py escalate <slug> <id> --station <station> --question ...
    --detail <decision_path> --resolved-by advisor --decision '<text>' --confidence high`). Exit 3 → it is not
    a decision: treat it as `ESCALATE_HUMAN` with the printed reason. Exit 0 →
    append one summary line to `advisor-log.md` (`state.py file append`), log
    `events+="advisor (<station>): <text>"`, and execute the exact branch as if Phuc answered
    `<text>`.
    At `risk_gate` (`I will merge`): `stages.handoff.status=done stages.handoff.decision=merge stage=ready
    attention=null`, then **Merge without Phuc**: `mission_ops.py advisor-merge <slug> <id>`. Phuc gave this
    permission on 2026-12-30 for autopilot missions: no new yes is needed. It is the only merge you do without his word;
    never use `gh pr merge` for it. Exit 0 → `events+="advisor merged PR #<n>"`, a notice, and the merge watcher does
    the rest (QA draft, Finish). Exit 3 → it is not allowed or something changed: put the printed reason in a normal
    `state.py escalate` for `risk_gate` (GitHub says `mergeable=UNKNOWN` or a check still runs → once more after 2 minutes
    first; `CONFLICTING` → **Back to build** with gate `conflict`). Any other exit → a notice and the normal escalate.
  - `DECISION: <text>` with another confidence, or with no `CONFIDENCE:` line → as `ESCALATE_HUMAN`, reason
    `<level> confidence, it would answer: <text>`.
  - `ESCALATE_HUMAN: <reason>` at a Low `risk_gate` → no card: the note of step 8b.3 ("merge when you like") and a notice with
    the reason. At any other stop → fall back to normal human `state.py escalate`, prefixing the
    question with `[Advisor escalated: <reason>]` and noting the decision file in `events+=`.
  - `failed` or missing verdict word → mark lane failed, post a notice, fall back to human `state.py escalate`.
  - If epic and `epic.advisor.queue` is non-empty, pop and dispatch the next queued stop.
- **Teardown:** On standalone mission Finish (step 9) or Abort (step 10), if `advisor.terminal` is
  set, release any live advisor dispatch and run `orca terminal close --terminal <handle> --json`.
  For an epic, teardown happens at E6 End / Stop epic.

## Waiting

Never block the turn on a worker, and never wait for mail. Every mission and every outside ask
shares one Run (`<shared>`, from Binding). When mail lands for that Run, Orca types a notice
into this idle terminal ("You have N orchestration message(s). Run `orca orchestration check
--run <shared> --terminal <handle>`"), which starts a turn; a notice that lands mid-turn is
shown inside the turn. That notice is the wake. Do not run the `check` it names: run the wake
below, whose step 1 is the same consuming check plus the heartbeat.

**Wake**, on every Orca notice and once at the end of Binding:

1. Take the mail:

   ```text
   python3 -I ${CLAUDE_PLUGIN_ROOT}/scripts/coord.py take --run <shared> --out <scratchpad>/pipeline/inbox.json
   ```

   Exit 0 → read `inbox.json` and route every message in the batch, oldest first (Routing).
   An empty batch is normal (a second notice for mail already taken). Non-zero exit → nothing
   was written: `state.py notice add --kind wait --line "<code and one line>"`, and follow the
   `consumer_fenced` rule below when the code says so (never rebind on your own).
2. `coord.py scan --run <shared>` → JSON list of inbox rows above the floor with no `answered`
   line, oldest first. Route each (Routing). Exit 5: the window was too short; run it once
   more with `--limit 500`, and only when that also exits 5, `state.py notice add --kind scan
   --line 'inbox window short: 500 rows all above the floor'`. Exit 3 (scan file missing, bad,
   or for another Run): notice, tell the user, skip the scan; the next Binding seeds it.
3. `coord.py advance --run <shared>` moves the floor up as far as every row is `answered`.
   Exit 5 (window too short, floor kept): the same rule as scan, run it once more with
   `--limit 500`, and only when that also exits 5, `state.py notice add --kind scan --line
   'advance window short: floor kept'`. Exit 3: as above.
4. End the turn. Nothing to arm.

**Routing**, for each message, in this order. The message record (from the `check --full`
batch or a `scan` row) carries `id`, `sequence`, `type`, `from_handle` and `payload`:

1. `state.py handled get <id> --seq <sequence>` prints `answered` → skip it: no action, no
   notice (answered is sticky, and a `sequence` at or below the scan floor counts as
   answered, so a message the scan already handled is not run again when a take delivers it).
2. Prints `started` → **Recovery** (below).
3. Otherwise `state.py handled start <id> --seq <sequence> --type <type> --from <from_handle>
   --kind outside|mission --summary '<one line>'` **before any action** (`--seq` is the
   record's `sequence`; exit 3 = refused (no or bad `sequence`, or at or below the floor):
   no action and no notice, leave the message to the scan). Then take the
   Dispatch id from `JSON.parse(message.payload).dispatchId` (never `from_handle`):
   - no `dispatchId` (or payload missing / not JSON), type `question` → **outside ask**
     (Outside asks); any other type → notice, no action.
   - `dispatchId` → `state.py owner <dispatchId>`: exit 0 `… live` → act on that mission as
     the Loop says; exit 0 `… settled` → a re-sent message, no action; `… epic-chunk-live` → the
     epic's chunker (Epics E1b); `… epic-chunk-settled` → no action; `… epic-live` → the
     epic's orderer (Epics E3); `… epic-settled` → no action; `… advisor-live` / `… epic-advisor-live` →
     Auto-pilot (Advisor); `… advisor-settled` / `… epic-advisor-settled` → no action; exit 3 (no owner), 4
     or any other code → notice with the message type, Dispatch id and task title, no action.
     A late message from a worker of a done or aborted mission never gets the user's
     authority.
4. After the action (and the `reply` for an outside ask): `state.py handled answer <id>
   --summary '<one line>'`. Every message ends `answered`, also those that only got a
   notice; otherwise the floor never moves past it.

**Recovery** (routing step 2, and at Binding for every line `state.py handled open` prints):
check whether the action happened (e.g. `state.py show`, `state.py notice list`). A
`kind=mission` line: re-check the mission state, finish the Loop step if it did not happen,
no reply. When that step is a `worker-start`, first run `worker-list --run <shared>
--include-remote --json` (following `page.nextCursor`): a Dispatch with the expected task
title whose id is in no mission's `dispatches` was started before the restart; record it
(`dispatches+=<dispatchId>`) instead of starting another. A `kind=outside` line: done → reply with the result; not done → do it now, then
reply; cannot tell (free-text action with no trace) → reply "I may have done this before a
restart; check <what>". Then `handled answer`. A crash between `reply` and `answered` can send a second answer; that is accepted.

Rules:

- **Never wait for mail.** No `check --wait`, no background wait, no loop: a waiting `check`
  takes the mail, so Orca has nothing to type a notice for and the wake never comes. Any read
  you need between wakes is `--peek`.
- **No mail without a Run.** The exceptions where you take no mail: a Binding failure (no Run),
  `consumer_fenced` (another terminal holds the Run), and another live coordinator (Intake,
  Another coordinator?); each also gets a notice.
- **Live worker** = a Dispatch id in an open mission's `dispatches` that is not in its
  `settled` (`state.py show` on each open mission from `state.py list`).
- **A stop is per mission.** "Stop", "wait for their word" and "end the turn" in the Loop
  (implementer `failed`, `NEEDS_USER`, escalation, senior brainstorm, PR closed unmerged) hold
  that mission only.
- **`consumer_fenced`** on `check`, `coord.py take` or `worker-start`: another terminal took
  the Run. Tell the user (and a notice); never rebind on your own (two sessions would fence
  each other over and over). Rebind with Binding only on the user's word.
- A worker that stops without `worker_done` arrives as an `escalation` with `stopReason`
  (orchestration skill, "When Orca wakes you"); route it like any escalation. There is no
  timeout to count empty wakes on.
- A notice is not the user's reply. It can land while they type in a worker's terminal; their
  word still arrives as a user message, a `status` message the worker relays, or an outside ask.
- If no notice comes (a permission prompt was open, or the session was busy and the notice was
  lost), the mail stays unread; the watchdog writes "coordinator: mail unread" after 5 min and
  the next wake or Binding takes it.
- Watchers (Greptile wait, merge watcher) are background Bash; the harness wakes you when one
  exits. They do not touch the Orca mailbox. No `timeout` binary exists on this Mac: a
  `timeout gh ...` fails silently and the watcher never fires.

## Outside asks

An outside ask is a `question` with no `dispatchId`, sent by a tool or another Claude session
with `orca orchestration send --to run:<shared> --type question`. It is free text: read it
and do what it asks, as if the user typed it, then `orca orchestration reply --id <id>
--body '<answer>' --json` (Orca adds `Re: <subject>`), then `handled answer`.

- **Same wake.** Every outside ask is answered in the wake that routed it. A long request
  ("start X and tell me when the spec is done") gets an immediate reply ("started X; ask for
  status") and is never held open.
- **Predefined actions:** status of all missions; details of one mission; start a mission
  (same as `/pipeline <args>`, repo required, Intake; an epic ticket starts an epic, Epics E1); stop a
  mission (Abort); stop an epic (Epics E6); **regroup an existing epic into chunks** (subject
  `Regroup epic <eid>`, body `Regroup epic <slug>/<eid> into chunks`): reply immediately
  (`regrouping epic <slug>/<eid>`) and `handled answer`, stop any running `orderer` dispatch if
  `status=ordering`, run `state.py epic regroup <slug> <eid>` (exit 3 → post notice with the reason
  and stop; exit 0 → prints `{"replace_ids", "kept_tickets", "joined"}`), Abort (step 10) every
  mission in `replace_ids` (releasing their workers and closing their inbox items), ensure
  `<efiles>/epic.md`, `<efiles>/relations.json`, and `<efiles>/children.json` exist for
  `kept_tickets` + `joined` (fetching any missing ticket details via `orca linear issue`), and run
  **E1b (Chunk)** so the chunker groups them into 2–4 ticket bundles and starts working. Anything else is
  handled like a request the user types.
- **Status reply** lists every open epic (`state.py epic list`: id, status, children; for a `building` epic
  the waits not met: each child at `queue` with its `waits_for`, and every `state.py epic blocked` line) and every open mission (id, stage, note), every pending decision (mission
  id, `attention.reason`, and the report path the decider needs, e.g. `<files>/review.md` or
  `<files>/greptile-review.md`), the senior's terminal handle for a brainstorm (the tool talks
  to the senior directly; you do not relay it), and every open notice (`state.py notice list`).
- **Decisions.** A later ask can give the user's word on `NEEDS_USER` (reviewer, Greptile), fix
  or decline, implementer `failed`, `escalation`, an existing plan-mode folder, or Abort. Act on
  it exactly as on the user's chat reply. An ask is also the user's approval for a push, a PR
  and a Linear or GitHub call, the same way "run this mission" is.
- **Inbox discussions.** An ask whose subject starts with `Discuss ` and whose body starts with
  `Discuss inbox item: <item id>` is a multi-turn follow-up on an open stop. Do **not** close the
  inbox item, do **not** clear `attention`, and do **not** advance the mission stage.
  **`orca orchestration reply` alone does NOT reach the inbox card** — it only delivers to the
  sender terminal's mailbox. You **must** write every substantive answer with
  `python3 -I ${CLAUDE_PLUGIN_ROOT}/scripts/state.py escalate-reply <item id> --role agent ...`
  (even if you answer directly without spawning a `discuss` worker) so the reply appends to
  `item.thread`, clears `discussing`, and syncs to the card.
  1. Reply immediately to the ask (`discussing <item id>`) and `handled answer`.
  2. Start or reuse the mission's read-only `discuss` worker (`roles.md "discuss"`, `--keep-open`;
     reuse `discuss.terminal` via `--terminal <handle>` if still live, else spawn fresh in the
     worktree or `path:<repo>` and record `discuss.terminal=<handle>`). Pass `{reply_path}` =
     `<files>/discuss-reply-<n>.md`, `{detail_path}`, `{thread}`, and `{user_message}`. Record
     `dispatches+=<dispatchId>` and a lane `discuss <station>`.
  3. On its `worker_done` (body starts `REPLIED:`): settle `settled+=<dispatchId>`, keep the
     `discuss` terminal open for follow-up turns (close it on Finish or Abort), and write the reply
     straight into the inbox item so SSE pushes it live to the user's card:
     `python3 -I ${CLAUDE_PLUGIN_ROOT}/scripts/state.py escalate-reply <item id> --role agent --file <reply_path>`,
     plus `events+="discussed <station>"`. On `failed`: run `escalate-reply <item id> --role agent
     --text 'Could not answer: <error line>'`.
- **Mission interactions (from the Mission page / mobile app).** A user can interact with any open
  mission (especially `ready` / "merge when you like" missions with no open escalation) via these
  outside asks:
  1. **Request fix** (subject `Fix mission <id>`, body starts `Request fix for mission <slug>/<id>`):
     reply immediately (`fix requested for <slug>/<id>`) and `handled answer`, then run step **8c
     (Back to build)** with `--gate user_review --line 'User requested fix' --user-text '<feedback>'`.
  2. **Mission discussion** (subject `Discuss mission <id>`, body starts `Discuss mission: <slug>/<id>`):
     do **not** change `stage` or start a build. Reply immediately (`discussing mission <slug>/<id>`)
     and `handled answer`, then start or reuse the mission's read-only `discuss` worker (`roles.md
     "discuss"`, `--keep-open`, in `--worktree name:<id>` or `path:<repo>`, recording
     `discuss.terminal=<handle>`). On `worker_done` (`REPLIED:`): write the reply straight into the
     mission thread so SSE pushes it live to the Mission page:
     `python3 -I ${CLAUDE_PLUGIN_ROOT}/scripts/state.py mission-reply <slug> <id> --role agent --file <reply_path>`,
     plus `events+="discussed mission"`. On `failed`: run `mission-reply <slug> <id> --role agent
     --text 'Could not answer: <error line>'`.
  3. **Mission instruction** (subject `Message mission <id>`, body starts `Mission instruction for <slug>/<id>`):
     treat the text as a direct user instruction scoped to `<slug>/<id>`. Act on it, reply via
     `orca orchestration reply`, AND record the summary with `state.py mission-reply <slug> <id>
     --role agent --text '<summary>'` so it appears in the mission thread.
  4. **Explicit user-triggered Merge PR** (subject `Merge PR for <id>`, body starts `Merge PR for
     mission <slug>/<id>`): this is an explicit user merge command from the dashboard (you still
     never merge autonomously, except with `advisor-merge` in Auto-pilot). Reply immediately (`merging PR for <slug>/<id>`) and `handled answer`,
     then merge the PR with `gh pr merge <number> --repo <owner_repo> --<method> --delete-branch`
     (default `--merge`). Method `squash` → do not merge yet: his rule is never to squash, so ask once with
     `state.py escalate <slug> <id> --station question --question 'Squash PR #<n>? Your rule is a merge commit.'
     --option 'Merge commit' --option 'Squash'`, `attention.reason="squash PR #<n>?"` and `events+="inbox item
     <item id>"` (Inbox answers needs both), and do what he answers. On success, run the merged path (QA draft, then step 9 **Finish**). On
     failure, record the error with `state.py mission-reply <slug> <id> --role agent --text 'Merge
     failed: <error>'` and leave the mission in `ready`.
  5. **Close / Abort** (subject `Close mission <id>` or `Abort mission <id>`): run step **9 (Close)**
     or step **10 (Abort)** with the given reason and reply with the outcome.
- **Inbox answers.** An ask whose subject starts with `Inbox ` comes from the factory inbox
  page. `station early_choices` in its body → step 3b, not the guard below. Its body starts with the line `Inbox item: <item id>`, then names the mission, the
  station and the user's decision (plus any `Discussion thread before final decision:` block —
  pass that thread context into `--user-text` when dispatching a fix round so the implementer
  follows what was agreed). **Already decided guard**, before any action: `state.py show`
  the mission. Act only when the mission still has `attention` set AND the latest `events`
  entry of the form `inbox item <id>` names this same item id. Otherwise (attention cleared, a
  newer item, the mission done or aborted, or no item id in the body) do nothing and reply
  `already decided: <what was done>` (from `events` and `note`); a second tab, a retry after a
  timeout or a chat answer that came first ends here. When the guard passes, act on it exactly as
  on the user's chat reply (Decisions, above), clearing `attention` in that step, then reply. In
  the Loop step that acts on it, skip its `state.py escalate-close`: the server has marked the
  item answered. Run `escalate-close` only when the stop ends another way (chat reply, another
  ask, Finish, Abort).
- **Coordinator chat (no mission).** An ask whose subject is `Coordinator chat` (body starts
  `Coordinator chat message (no mission)`) is a general message from the Web Inbox or Mobile app
  not tied to any mission. Answer directly with `orca orchestration reply --id <id> --body
  '<answer>' --json` AND write the reply into the persistent chat thread with
  `python3 -I ${CLAUDE_PLUGIN_ROOT}/scripts/state.py chat reply --text '<answer>'` (or `--file
  <path>`), then `handled answer`.
- **Reaching the user without a mission.**
  - When you need a **decision or answer** without a mission (intake ambiguity, missing repo,
    binding/recovery stop, general question): run
    `python3 -I ${CLAUDE_PLUGIN_ROOT}/scripts/state.py escalate --general --question '<question>'
    [--title '<short title>'] [--option '<o>']...` (station defaults to `coordinator`; `run_id`
    is read from `coordinator.json`). Close later with `state.py escalate-close --general --item
    <id> --reason '<why>'` if answered outside the inbox.
  - When sending a **conversational update** without a mission: run
    `python3 -I ${CLAUDE_PLUGIN_ROOT}/scripts/state.py chat post --text '<message>'`.
  - Status/error notices (`state.py notice add`) are also pushed to paired mobile devices.
- When an ask leads to a decision or a pending item, `state.py note add '<one line>'` before
  `handled answer`.
- **Words that stay valid** ("always", "never", "from now on", "on all missions", or the same answer given for a
  second time) are a rule, not a note: `state.py rule add '<his words, one line>' [--kind product]`, and tell him
  the rule id. `product` = how the apps must behave (for example "do as the web does"); every later `mission.md`
  carries it, so no worker asks it again. He takes a rule back → `state.py rule end <id> --reason '<why>'`. Words
  for one mission or one day stay a note. Never write a rule he did not say.
- Never answer an outside ask with "Decide yourself…"; that is for mission workers only.

## Worker questions

A `question` from a reader, planner or implementer about code: reply `Decide yourself and record the
assumption in your report.` A question about what the user sees or how the product must behave goes to the
inbox (Phuc, 2026-12-20): `state.py escalate <repo-basename> <id> --station question --msg-id <message id>
--from-handle $ORCA_TERMINAL_HANDLE --question '<the question>' --option '<choice>'...`, then
`events+="worker question <item id>"` (not `inbox item`: that form is for the stops you act on) and `handled
answer`. With `--msg-id` the inbox sends his answer straight to the worker, which waits for it; you do nothing
more and the other workers go on. An `escalation`: set `note` and `attention.terminal=<handle>`, tell
the user the handle, wait (that mission only; Waiting). In the same step write the inbox item:
`python3 -I ${CLAUDE_PLUGIN_ROOT}/scripts/state.py escalate <repo-basename> <id> --station escalation --question '<the one-line
reason>'` (no `--option`), then `events+="inbox item <item id>"` (the id it prints). Clear
`attention` when they have answered, and in that step run `state.py escalate-close
<repo-basename> <id> --item <item id> --reason '<why>'`. The
senior never asks you; the user is in its terminal. A `question` from the senior that relays a
user request (e.g. "spawn readers on the backend repo") is the user's word: do it, reply with
the paths.

## Red flags, stop

- "I'll skim the spec so the implementer prompt is better." → The planner's body line is all you need.
- "Readings are small, I'll paste them into the senior prompt." → Paths only.
- "The reviewer found something small, I'll dispatch a fix." → Only a `FIX:` verdict sends the mission back to build (step 8c). `NEEDS_USER` waits for the user.
- "I'll write the PR body myself from the commit list." → The reviewer wrote `pr-body.md`; split it, do not read it.
- "Greptile flagged a real bug, I'll fix and push." → Notify; the user decides.
- "Agent tool is quicker for the readers." → No terminal for the user; Orca only.
- "Worktree first, it saves a step." → After the plan, never before.
- "I'll run a `check --wait` (background or foreground) so I don't miss mail." → Never wait: it hides the mail from Orca's notice. End the turn; Orca wakes you (Waiting).
- "The notice says run `orca orchestration check …`, I'll run that." → Run the Wake: `coord.py take` is the same check plus the heartbeat.
- "`timeout 30 gh ...` is safer." → No such binary here; the watcher dies silently.
- "This ask has no owner, I'll skip it." → A `question` with no `dispatchId` is an outside ask; answer it (Outside asks).
- "I'll read order.json to tell the user the order." → Give the path of `order.html`; the page is for the user.
- "This child's merge is close, I'll start its build now." → Only `state.py epic ready` releases a child.
- "The description is enough, I'll write mission.md myself." → `mission_ops.py ticket-pack`: the comments and the images are part of the ticket.
- "I'll write mission.md with the Write tool." → `state.py file write`; the Write tool prompts under `~/.claude/pipeline` and stalls the session.

## Board

`/pboard` opens the pane this skill ships (`hooks/`). One line per mission: a status glyph (`?`
asks, `!` failed, `✓` merge-ready, `»` working, `·` idle), the ticket, the stage word (`read`,
`spec`, `plan`, `tree`, `build`, `review`, `pr`), then `attention.reason`, else `note`, cut to the
line. Rows that need the user come first: `!` when a stage `failed`, `?` or `✓` while it waits on
the user (`waiting_user`, `attention`, `ready`), then running rows with the time since `updated` at
the right edge. A legend line sits under the rows. A row with `attention` carries a switch button
(`1: ⏎`, its hotkey digit then Enter). A `ready` mission stays
listed until `state.py done` (PR merged or the user's word). The children of an epic sit under one
header line (`▸ <TICKET> epic  <m>/<n> merged · <k> waits · <state>`), indented. Done and aborted missions are
hidden; `state.py list --all` still shows them. Orca's own app shows
the Run, Tasks and Dispatches; the board shows the mission stages.
