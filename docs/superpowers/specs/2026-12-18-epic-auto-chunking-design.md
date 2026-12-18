# Epic Auto-Chunking: Split Epic Children into Multi-Ticket Bundles

Date: 2026-12-18. Status: approved.

## 1. Intent

When an Epic with N child tickets enters `/pipeline <EPIC>`, today's `E1. Intake` spawns N separate
single-ticket missions. Each child pays the full cost of Readers, Validator, Senior, Planner,
Worktree, Build, Reviewer, Greptile, Precheck (simulator boot + live walk), UI Review, Owner Page,
and QA Draft — plus cross-PR `waits_for` chains and `plan re-check` loops when children touch the
same area.

With **Epic Auto-Chunking**, `E1. Intake` silently and automatically runs a lightweight `chunker`
worker before spawning child missions. It groups related child tickets into **2–4 ticket
Multi-ticket Bundles** (keeping large, risky, or unrelated tickets as 1-ticket solo missions). Each
chunk becomes a normal Epic child mission (`--epic <eid>`), running every existing pipeline stage
1-for-all (zero stages skipped) while preserving per-ticket commits, Linear status updates, precheck
comments, and QA handoffs.

## 2. Goals, non-goals, anti-goals

Goals
- Silent, automatic chunking at Epic intake (`E1`) whenever ≥ 2 kept unstarted children exist (no
  human approval stop, matching `orderer`).
- Co-locate tickets that touch the same screen/module or share a `blocks`/`blocked_by` relation in
  `relations.json`, capped at **4 tickets per chunk**.
- Keep genuinely large, risky, or unrelated tickets as solo (1-ticket) chunks.
- Leave already-running (`joined`) epic children untouched as solo missions.
- Reuse Multi-ticket bundles (`tickets[]`) and Epic `orderer` / `queue` / `recheck` unchanged for
  every stage after `E1`, with zero stages skipped.
- Deterministic validation and safe fallback (`--solo` after 2 chunker failures, matching `orderer`'s
  `--serial` fallback).

Non-goals
- Changing how Multi-ticket bundles execute Read, Validate, Spec, Plan, Build, Review, Greptile,
  Precheck, UI Review, Owner Page, or QA Draft.
- Re-chunking an epic after `planning` has started.
- Interactive chunk-editing UI (can be added later if needed; `--no-chunk` flag covers manual
  opt-out).

Anti-goals (a failure even if it works)
- The coordinator reads `chunks.json` or `children.json`. It acts only on paths, one-line worker
  bodies, and `state.py` exit codes / stdout.
- A kept ticket is silently dropped or duplicated across two chunks.
- An already-running (`joined`) child is merged into a new chunk.
- `orderer` fails or creates a self-wait when two tickets in a `blocked_by` pair live inside the
  same chunk.

## 3. Decisions (Phuc, 2026-12-18)

- **D1. Zero stages skipped:** Every pipeline stage stays. Savings come strictly from running
  1-for-all per chunk instead of N-for-N.
- **D2. Silent & automatic:** Chunking runs automatically during Epic intake with no human pause
  (same UX as `orderer`). `--no-chunk` on `/pipeline <EPIC> --no-chunk` opts out to 1-per-ticket.
- **D3. Chunk size:** Sweet spot 2–4 tickets; hard cap **4 tickets per chunk**. Large/risky/isolated
  tickets stay solo (1 ticket).
- **D4. Dependency co-location:** Prefer placing `blocks`/`blocked_by` pairs in the same chunk (when
  within the 4-ticket cap) so cross-PR merge waits disappear.
- **D5. Model & effort:** `chunker` uses `claude` / `opus` / `low` (matching `orderer` in
  `roles.json`). It reads only `epic.md`, `children.json`, and `relations.json` (no full codebase
  scan).

## 4. Design

### 4.1 Epic State (`scripts/state.py` & `types/index.d.ts`)

Add `"chunking"` to `Epic.status`: `chunking | planning | ordering | building | done | aborted`.

New `chunks` sub-object on the epic record (parallel to `order`):

```json
"chunks": {
  "json_path": "",
  "dispatches": [],
  "settled": [],
  "retry": 0,
  "applied_at": "",
  "count": 0,
  "ticket_count": 0,
  "kept_tickets": ["WBS-101", "WBS-102", "WBS-103", "WBS-104"],
  "joined": ["wbs-100"],
  "items": [
    {
      "id": "wbs-101-job-detail",
      "title": "Job detail fixes",
      "tickets": ["WBS-101", "WBS-102", "WBS-103"],
      "why": "Same screen; WBS-102 blocked by WBS-101"
    }
  ]
}
```

CLI changes in `scripts/state.py`:
- `state.py epic new`:
  - Existing `--children a,b` stays 100% backwards-compatible (sets `status: "planning"`).
  - New `--kept-tickets T1,T2,...` (optional `--joined id1,id2`): when `--kept-tickets` has ≥ 2
    tickets and `--children` is omitted, creates the epic with `status: "chunking"`, `children: []`,
    and stores `chunks.kept_tickets` and `chunks.joined`.
- `state.py epic set`:
  - Add `"chunks.dispatches"` and `"chunks.settled"` to `raw_list` (Orca IDs kept verbatim).
- `state.py owner <dispatchId>`:
  - Check `epic["chunks"]["dispatches"]`: print `<slug> <eid> epic-chunk-live` or
    `<slug> <eid> epic-chunk-settled`.
- `state.py epic apply-chunks <slug> <eid> (<chunks.json> | --solo)`:
  - **Idempotent:** if `epic.status` is already `planning`, `ordering`, `building`, `done`, or
    `aborted`, print the stored `chunks.items` JSON and exit 0 without modifying state.
  - **Validation (`<chunks.json>`):** exits 3 with a one-line reason on any violation:
    - Not an object with a non-empty `chunks` list.
    - Any chunk missing `id`, `title`, or non-empty `tickets` list.
    - Any chunk has `len(tickets) > 4`.
    - Any ticket is unknown (not in `chunks.kept_tickets`), duplicated across chunks, or omitted
      (missing from union of chunks).
    - Duplicate chunk IDs within the file, or invalid slug characters.
  - **ID collision handling:** if a chunk `id` already exists in `list --all` (a closed mission) or
    collides with a `joined` ID, suffix it with `-r<n>` (first free `n` from 2), matching `E1`'s
    existing collision rule.
  - **`--solo` fallback:** creates one 1-ticket chunk per kept ticket (`id` = `<ticket-lower>`,
    auto-suffixed `-r<n>` if taken) in `kept_tickets` tie-break order.
  - **Apply:** sets `epic.children` = chunk IDs + joined IDs (ordered by earliest tie-break position
    of each item), populates `epic.chunks.{items, count, ticket_count, json_path, applied_at}`, sets
    `epic.status = "planning"`, appends event `chunked <n> tickets into <m> missions` (or `(solo)`),
    and prints JSON `{"chunks": [...]}` to stdout so the coordinator can spawn each chunk mission
    without reading `chunks.json`.
- `state.py epic status`:
  - When `epic.status == "chunking"`, print `chunking`.

### 4.2 Chunker Worker (`skills/pipeline/references/roles.md` & `roles.json`)

Add `"chunker": { "agent": "claude", "model": "opus", "effort": "low" }` to `roles.json`.

Task spec (`## chunker` in `roles.md`):
- Target: `{repo}`, read only (no codebase edits; only lightweight inspection if ticket text is
  ambiguous, never full-repo scanning).
- Inputs: `{epic_md}`, `{children_json}`, `{relations}`.
- Output: `{chunks_json}` (`<efiles>/chunks.json`).
- Rules:
  1. Cover every kept ticket in `{children_json}` exactly once. Exclude `joined` tickets.
  2. Group tickets sharing the same screen/feature/module or connected by `blocks`/`blocked_by` in
     `{relations}` into chunks of **2–4 tickets** (hard max 4).
  3. Keep large architectural changes, migrations, or unrelated tickets as **solo (1-ticket)** chunks.
  4. Preserve earliest tie-break order from `{children_json}` across chunks and within each chunk.
  5. Chunk IDs: 1-ticket chunk → `<ticket-lower>`; multi-ticket chunk → `<first-ticket-lower>-<short-slug>`
     (lowercase `a-z0-9-`, max 40 chars, unique).
- Observable acceptance: `worker_done --outcome succeeded --report-path {chunks_json}`, first body
  line: `CHUNKS: <m> chunks from <n> tickets`.

### 4.3 Coordinator Loop (`skills/pipeline/SKILL.md`)

- **E1. Intake:**
  1. Fetch children, filter kept / skipped / joined, determine tie-break order (unchanged).
  2. Write `epic.md`, `relations.json`, and `children.json` (array of `{ticket, title, description,
     comments, labels, tie_break, joined}` via `state.py file write`).
  3. If `--no-chunk` OR `len(kept) <= 1`: keep existing direct path (`epic new --children ...`,
     create 0 or 1 mission directly).
  4. Otherwise (`len(kept) >= 2`):
     - `state.py epic new <slug> <eid> --run-id <shared> --ticket <TICKET> --title '<title>'
       --repo <repo> --base-branch <base> --kept-tickets <T1,T2,...> [--joined <id,...>] [--autopilot]`
     - Move epic ticket to `In Progress` (same as today).
     - Go to **E1b (Chunk)**.
- **E1b. Chunk:**
  - Start `chunker` (`--worktree path:<repo>`, `--run <shared>`), record `chunks.dispatches+=<id>`
    on the epic (no mission lane), end the turn.
  - Routing: `state.py owner <dispatchId>` prints `<slug> <eid> epic-chunk-live` → handle here;
    `epic-chunk-settled` → no action.
  - On `worker_done`: `epic set ... chunks.settled+=<id>`, release worker, run
    `state.py epic apply-chunks <slug> <eid> <efiles>/chunks.json`:
    - exit 0 → post notice `epic <eid>: chunked <n> tickets into <m> missions`, then for each chunk
      in the printed JSON:
      - 1 ticket → normal Intake (`state.py new ... --ticket <T> --epic <eid>`) + `mission.md` + step 2.
      - ≥ 2 tickets → bundle Intake (`state.py new ... --tickets <T1,T2,...> --title '<title>' --epic <eid>`)
        + bundle `mission.md` + step 2.
    - exit 3, or chunker `failed` / escalated / gone: retry once (`epic set chunks.retry=1`). On
      second failure: `state.py epic apply-chunks <slug> <eid> --solo`, post notice
      `epic <eid>: chunking failed twice, running 1 mission per ticket`, then spawn each solo chunk.
- **Binding step 7:** For every epic with `status == "chunking"`, check `worker-show --dispatch
  <last chunks.dispatches id>`: still running → wait; ended with no `chunks.settled` entry → run
  E1b's failure/retry rule.
- **E3. Order (`orderer`):**
  - Pass `{children}` with `<id> <T1,T2,...> <plan path>` (using `mission_tickets(m)`).
  - Update `roles.md` `## orderer` rule 1: resolve ticket-level `blocked_by` in `{relations}` to the
    owning chunk IDs. Ignore intra-chunk links; emit a cross-chunk wait when blocker and blocked live
    in different chunks.
- **E5. Re-check (`plan re-check`):**
  - Pass `{merged}` with `<T1,T2,...> PR #<n> <merge_sha>`; commit message uses `#<TICKET> docs(...)`
    for solo or `docs(<scope>): re-check plan after ... (#T1 #T2)` for bundles.
- **E6. Stop epic:** If stopped while `status == "chunking"`, also release/close any live chunker
  dispatch.
- **B1. Multi-ticket bundles:** Allow `--epic <eid>` on bundle missions (epics themselves are still
  refused as bundle *input* tickets, since an epic is chunked via `E1`/`E1b`).

### 4.4 Board & Types (`hooks/register.tsx`, `types/index.d.ts`)

- `hooks/register.tsx`: add `chunking: 'chunking'` to `EPIC_WORD`. (Multi-ticket child rows already
  render `WBS-101 +2` via `ticketLabelOf(m)`.)
- `types/index.d.ts`: add `'chunking'` to `Epic['status']` and optional `chunks` field.

## 5. Verification Plan

- `scripts/state_test.py`:
  - `epic new --kept-tickets` starts in `status=chunking` with `epic status` → `chunking`.
  - `owner` returns `epic-chunk-live` and `epic-chunk-settled` for `chunks.dispatches`.
  - `epic apply-chunks` happy path (mixed solo + multi-ticket chunks + joined children, tie-break
    order, ID collision `-r2` suffix, idempotency on re-run).
  - `epic apply-chunks` exit 3 on missing ticket, duplicate ticket, unknown ticket, >4 tickets in
    one chunk, duplicate chunk ID.
  - `epic apply-chunks --solo` fallback creates 1-ticket chunks in tie-break order.
  - `epic apply-order` works seamlessly when epic children are multi-ticket bundle missions.
- `hooks/board.test.ts`:
  - `epicHeaderOf` displays `chunking` when `epic.status === 'chunking'`.
