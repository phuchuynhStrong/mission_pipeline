# Multi-ticket missions (bundles): several small tickets in one area, one live walk

Date: 2026-12-15. Status: draft for Phuc's approval.

## 1. Intent

Phuc sends several small, related Linear tickets in the same area of the app to the pipeline as one
mission: `/pipeline WBS-101 WBS-102 WBS-103` (optionally with a group name, e.g.
`--name "job-detail-fixes"`). The pipeline runs them in **one process**: one worktree, one branch,
one PR, and **one live walk (`precheck`)** that boots the simulator/app once and walks all tickets
in that area together. Commits, spec/plan ownership, Linear status updates, precheck ticket posts,
and QA handoffs stay separated per ticket.

Why: today `mission_pipeline` has only single-ticket missions and epics. Epics cut N worktrees,
open N PRs, serialize overlapping work via `orderer` / `queue` / `recheck`, and run N separate
live walks (`autogate` / `wb-ai-check`). For 3–5 small fixes on the same screen or flow, epics pay
both the merge-wait tax and N× simulator boot + Flutter build + login + navigation overhead.

## 2. Goals, non-goals, anti-goals

Goals
- `/pipeline <T1> <T2> ... [--name "<group>"] [--repo <repo>]` starts one multi-ticket mission.
- One shared codebase read, one worktree, one branch, one PR, one code review, one Greptile pass,
  one live walk (`precheck`), one UI/UX review, and one owner page.
- Strict per-ticket separation for commits (`#<TICKET> <type>(<scope>): ...`), spec/plan ACs,
  Linear status transitions (`In Progress` → `Dev Complete`), precheck `ticket post` comments, and
  QA handoff pages (`qa-handoff-<TICKET>.html`).
- Dropping an unclear ticket at Validate (`drop <TICKET>`) so the rest of the bundle proceeds;
  manual escape hatch post-build without brittle automated `git revert`.
- Fast Lane (`risk_tier=fast`) remains eligible when all tickets are clear/trivial and the combined
  diff stays within the existing fast-lane thresholds.

Non-goals (v1)
- Multiple PRs or stacked branches per ticket. One bundle = one PR.
- Automated `git revert` when dropping a ticket after Build has started.
- Bundles spanning more than one repo or base branch.
- Mixing a multi-ticket bundle inside an Epic (an epic's children remain single-ticket missions).

Anti-goals (a failure even if it works)
- The coordinator reads a spec, plan, or precheck report body. It still acts only on paths,
  one-line results, and script exit codes.
- Commits mix changes from two different tickets, breaking per-ticket git history and traceability.
- A ticket's Linear comment or QA handoff leaks walked cases or screenshots belonging to another
  ticket in the bundle.
- Existing single-ticket missions (no `tickets` array, only `ticket`) change behaviour.

## 3. Constraints

- All state goes through `state.py`; no Write or Edit under `~/.claude/pipeline`.
- A multi-ticket bundle is a **normal mission record** (not a new top-level entity like `epics`).
  Existing board, Factory Inbox, Fleet Hub, merge-watch, and Advisor flows reuse the same record.
- `autogate` and `wb-ai-check` skills will be updated to accept multiple tickets (`--tickets`) and
  tag walked cases with `ticket` in `precheck.json` / `autogate.json`.
- Merges stay with Phuc.

## 4. Decisions (Phuc, 2026-12-15)

- **D1. Invocation**: `/pipeline <T1> <T2> ...` with an optional group name (`--name "<group>"`),
  and multi-ticket support in the Factory Inbox Launch modal.
- **D2. PR topology**: 1 single PR with separate commits per ticket.
- **D3. Precheck (live walk)**: Update `autogate` and `wb-ai-check` to accept multiple tickets in
  one session and emit per-ticket tagged results.
- **D4. QA Handoff**: N separate QA handoff pages (`qa-handoff-<TICKET>.html`), each published and
  commented on its own Linear ticket, generated from the single combined walk + diff.
- **D5. Dropping a ticket**: Supported natively at **Validate** (`state.py drop-ticket`, clean and
  zero git risk). Post-build drops use the normal `Fix` / `NEEDS_USER` path (human tells the
  fix-round implementer to revert `<TICKET>`'s changes, and coordinator runs `state.py drop-ticket`
  so Linear/QA skip it).
- **D6. PR title / Linear linking**: `<type>(<scope>): <group title> (#T1 #T2 ...)` with
  `Closes T1, Closes T2, ...` in the PR body.
- **D7. Fast Lane**: Still allowed when every ticket is trivial and the combined diff stays under
  `diff-check`'s existing fast-lane limits (≤150 lines, ≤4 files, no protected paths).

## 5. Design

### 5.1 State (`scripts/state.py` & `types/index.d.ts`)

Mission record additions (absent or 1-element for legacy single-ticket missions):
- `tickets`: `string[]` — ordered list of active Linear ticket IDs (e.g. `["WBS-101", "WBS-102"]`).
- `dropped_tickets`: `{ ticket: string, at: string, reason: string }[]` — tickets removed mid-flight.
- `ticket`: stays populated as `tickets[0]` for single-ticket missions and `""` (or primary
  `tickets[0]`) for multi-ticket bundles; helper `mission_tickets(m)` returns `m["tickets"]` if
  non-empty, else `[m["ticket"]]` if `m["ticket"]` is set, else `[]`.
- `stages.precheck.posts`: `{ [ticket: string]: "active" | "failed" | "<comment_url>" }` (replaces
  single `stages.precheck.post` for multi-ticket missions; single-ticket keeps `post`).
- `stages.qa.pages`: `{ [ticket: string]: { status, path, url, confirm_open } }` (single-ticket
  keeps `stages.qa.path` / `status`).

New / updated CLI commands in `state.py`:
- `state.py new <slug> <id> --tickets WBS-101,WBS-102 ...`: populates `tickets` (and sets `ticket`
  to the first ticket when len == 1, or `tickets[0]` for compat).
- `state.py drop-ticket <slug> <id> <TICKET> --reason '<why>'`: removes `<TICKET>` from `tickets`,
  appends to `dropped_tickets`, logs event `dropped <TICKET>: <why>`. Exits non-zero if `<TICKET>`
  is not in `tickets` or if dropping it would leave 0 tickets (use `abort` instead).
- `state.py metrics add`: records `tickets: [...]` alongside `ticket`.

Mission ID & branch naming:
- With `--name "<group>"`: `id = slugify(group)` (e.g. `job-detail-fixes`), branch
  `feature/job-detail-fixes`, title = `<group>`.
- Without `--name`: `id = f"{first_ticket.lower()}-bundle"` (e.g. `wbs-101-bundle`), branch
  `feature/wbs-101-bundle`, title = synthesized short area title from the tickets.

### 5.2 Intake & Read

1. Parse all ticket IDs and optional `--name` from the `/pipeline` command or Inbox Launch ask.
2. Fetch each ticket with `orca linear issue <TICKET> --json`.
   - If any ticket is an epic (has children), refuse with a notice (bundles are for leaf tickets).
   - Skip already `completed`/`canceled`/`duplicate` tickets with a notice; if <2 remain, fall
     back to normal single-ticket Intake (or refuse if 0).
3. Write `<files>/mission.md` with a bundle header (group name + ticket list) followed by one
   `## <TICKET>: <title>` section per ticket containing its full description and comments.
4. Run **1 `reader`** pass over the repo using `mission.md` (same as single-ticket).

### 5.3 Validate (per-ticket verdicts & drop)

1. `validator` checks each ticket in `mission.md` independently and writes `validate.md` /
   `validate.html` with a **per-ticket verdict table**:
   - `WBS-101: CLEAR [tier: fast]`
   - `WBS-102: UNCLEAR — <questions>`
   - `WBS-103: CLEAR [tier: full]`
2. Overall verdict:
   - All `CLEAR` → `CLEAR` (`risk_tier=fast` only if **every** ticket is `[tier: fast]`, else
     `full`).
   - One or more `UNCLEAR` → `UNCLEAR: <k>/<n> tickets need answers (<list>)`.
3. Inbox escalation options when partially unclear:
   - Answer the questions (free text), `brainstorm`, or **`Drop unclear (<list>)`** (or user
     replies `drop WBS-102`).
   - On drop: coordinator runs `state.py drop-ticket <slug> <id> <TICKET> --reason 'unclear at validate'`
     for each dropped ticket, records the drop in `validate-answers.md` so `senior` ignores dropped
     tickets, and proceeds to Spec with the remaining tickets.

### 5.4 Spec & Plan

- `senior` writes one `spec.md` with:
  - Shared Area Context (files, patterns, shared state/models).
  - One `## <TICKET>: <title>` section per active ticket, each with its own Acceptance Criteria
    (`AC-WBS-101-1`, ...) and Assumptions.
  - `spec-is-plan: yes` is still allowed when `risk_tier=fast` and tasks are tagged per ticket.
- `planner` writes `plan.html` / `plan.spec.yaml` where **every task belongs to exactly one
  `ticket: <TICKET>`** (no mixed-ticket tasks).
  - Tasks for different tickets that touch disjoint files may run `parallel: yes`.
  - Tasks touching overlapping files run serially in the same worktree (`parallel: no`).

### 5.5 Worktree & Build

1. Linear: for every active ticket in `tickets`, if state `type` is `triage`/`backlog`/`unstarted`,
   move it to `In Progress`.
2. Create one worktree (`name:<id>`) and branch (`feature/<id>`).
3. `mission_ops.py docs-commit`: commits `docs(<scope>): add spec and plan (#T1 #T2 ...)` (single
   ticket keeps `#<TICKET> docs(<scope>): add spec and plan`).
4. Implementers execute tasks as today, with one strict rule added to `roles.md`:
   - Every commit for a task MUST start with that task's `#<TICKET>` prefix (e.g.
     `#WBS-101 fix(job-detail): ...`).
   - Never combine two tickets into one commit.

### 5.6 Review, Diff-Check & PR

- `mission_ops.py diff-check`:
  - Runs existing static checks + Fast Lane auto-promotion on the combined diff (≤150 lines, ≤4
    files, no protected paths).
  - New bundle check: inspects `git log <base>..HEAD --format=%s` and flags (a) any active ticket
    in `tickets` with zero commits, and (b) any non-docs commit missing a `#<TICKET>` prefix from
    `tickets`.
- `reviewer`:
  - Reviews the full diff against every active ticket's ACs and verifies commit separation.
  - Writes `pr-body.md`:
    - Line 1 (PR title): `<type>(<scope>): <group title> (#WBS-101 #WBS-102 #WBS-103)` (trimmed
      to 70 chars if needed by `pr-split`, falling back to `feat(<scope>): <title> (#T1 ...)`).
    - Body: per-ticket summary sections + `Closes WBS-101, Closes WBS-102, ...` so Linear links
      and tracks all tickets on the PR.
- 1 Greptile check on the PR.

### 5.7 Precheck (1 Shared Live Walk) & Ticket Post

1. **Precheck worker** (`roles.md "precheck"`):
   - Passes `--tickets <T1,T2,...>` (and `--spec <spec_path>`) to `autogate` or `wb-ai-check`.
   - External skill contract for `autogate` / `wb-ai-check`:
     - Boot simulator/emulator and build/launch the app **once**.
     - Plan a single navigation walk covering all tickets' scenarios in the area.
     - Emit `precheck.json` / `autogate.json` where every case/walk entry includes
       `"ticket": "WBS-101"` (plus per-ticket gate summary and overall gate).
   - Overall gate: `GREEN` only if every active ticket's cases pass; otherwise stops with
     `precheck` inbox item showing per-ticket pass/fail breakdown.
   - If a ticket fails and Phuc chooses to drop it post-build: Phuc replies with `Fix` + text
     `"Drop WBS-102: revert its changes"`, coordinator runs `state.py drop-ticket` and sends the
     fix-round implementer to cleanly remove `WBS-102`'s changes before re-running review/precheck.
2. **Ticket post** (`roles.md "ticket post"`):
   - Single worker invoked with the full `tickets` list + `precheck.json`.
   - Loops over each active ticket, filters `precheck.json` cases to `case.ticket == T`, writes
     `<files>/ticket-comment-<T>.md`, runs `mission_ops.py comment-check <slug> <id> --name ticket-comment-<T>.md`,
     and posts to Linear ticket `T`.
   - Returns per-ticket results (`POSTED WBS-101: <url>`, ...) recorded in `stages.precheck.posts`.

### 5.8 UI/UX Review, Owner Page & Risk Gate

- `ui reviewer`: 1 pass on the combined diff + combined precheck report.
- `owner page`: 1 `owner-page.html` with a per-ticket section summarizing what changed, what was
  walked, and risk per ticket (still skipped on `risk_tier=fast`).
- `risk_gate`: 1 gate decision on the combined owner page.

### 5.9 Merged → N Separate QA Handoffs & Finish

1. On `MERGED`:
   - **1 `qa draft` worker** runs in the worktree with the full `tickets` list, diff, and
     `precheck.json`.
   - For each active ticket `T`:
     - Filters the diff, spec ACs, and precheck walk artifacts to `T`.
     - Compiles `<files>/qa-handoff-<T>.spec.yaml` → `<files>/qa-handoff-<T>.html` (`--public`).
     - If `T` has 0 open `CONFIRM` boxes: publishes `qa-handoff-<T>.html`, writes
       `qa-comment-<T>.md`, runs `comment-check`, and posts the comment to Linear ticket `T`.
     - If `T` has open `CONFIRM` boxes: records them in the worker summary without publishing `T`
       yet.
   - If any tickets have open `CONFIRM` boxes, raise **1 `qa_confirm` inbox stop** listing the
     pending tickets and their page links; once answered, re-run `qa draft` in finish mode for
     only the pending tickets.
2. **Finish**:
   - Loop over every active ticket in `tickets`: if Linear state is `In Progress`, transition to
     `Dev Complete` (dropped tickets are untouched).
   - Remove worktree, close escalations, write metrics line.

### 5.10 Board (`/pboard`) & Factory Inbox (`inbox/`)

- **Board (`hooks/register.tsx`)**: display `<id>` (group name) + `<T1> +<k>` badge when
  `tickets.length > 1`.
- **Factory Inbox (`inbox/`)**:
  - Launch modal: Ticket input accepts space/comma-separated ticket IDs; when ≥2 tickets are
    entered, show an optional **Group name** field.
  - Mission list & detail page: render all active ticket pills (linking to Linear) and show
    dropped tickets struck-through; show per-ticket links for `qa-handoff-<T>.html` and
    `stages.precheck.posts`.

## 6. Phased implementation order

1. **Phase 1 — State & Ops**: `state.py` (`--tickets`, `drop-ticket`, metrics), `types/index.d.ts`,
   `mission_ops.py` (`docs-commit`, `pr-split`, `diff-check` bundle commit check) + unit tests.
2. **Phase 2 — Coordinator & Roles**: `skills/pipeline/SKILL.md` and
   `skills/pipeline/references/roles.md` (Intake, Validate per-ticket/drop, Spec/Plan/Implementer
   commit tags, Precheck multi-ticket args, Ticket Post loop, QA Draft N-page loop, Finish loop).
3. **Phase 3 — External Precheck Skills**: Update `autogate` and `wb-ai-check` to accept
   `--tickets` and tag walked cases with `ticket` in `precheck.json` / `autogate.json`.
4. **Phase 4 — UI**: `hooks/register.tsx` and `inbox/` (Launch modal + mission detail ticket pills
   and per-ticket QA handoff links).
