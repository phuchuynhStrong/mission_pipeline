# Epic missions: one epic in, the pipeline decides the build order

Date: 2026-12-10. Status: draft for Phuc's approval. Example epic: WBS-15461.

## 1. Intent

Phuc sends one epic (a Linear ticket with child tickets) to the pipeline. The pipeline makes one
mission per child and decides, without asking, which children build at the same time and which
wait. Today Phuc must start each child with its own `/pipeline` call and pick the timing himself.

Why: an epic can hold many children. Some change the same files and conflict when they build at
the same time; others are independent. The ticket author does not always mark this (WBS-15461 has
no "blocked by" links, and its text says "E1-01, E1-02 and E1-04 can be built at the same time").
The real overlap shows only in the plans.

## 2. Goals, non-goals, anti-goals

Goals
- `/pipeline <epic> --repo <repo>` starts the whole epic.
- The order comes from two sources: Linear "blocked by" links (always kept) and file overlap
  between the children's plans.
- No stop for the order. Phuc sees it as a notice and an HTML page, and can change it later.
- A waiting child starts by itself when every mission it waits for is merged.
- A waiting child checks its plan again on the new base before it builds.

Non-goals (v1)
- Stacked branches. A child never starts from another child's branch.
- Plan mode (`--plan-only`, `/pipeplan`) for an epic. It is refused with a notice.
- A cap on how many children run at the same time.
- An epic row or epic page in the board or the factory inbox. Child rows carry the epic.
- Epics across more than one repo. One epic = one repo, one base branch.

Anti-goals (a failure even if it works)
- The coordinator reads a spec, a plan or the order content. It must still act only on paths,
  one-line results and script exit codes (SKILL.md intro rule).
- A child builds on a base that does not hold the merge it waits for.
- A failure in one child stops children that do not wait for it.

## 3. Constraints

- All state goes through `state.py`; no Write or Edit tool under `~/.claude/pipeline`.
- Mission files and state stay per mission. Existing missions (no `epic` field) work as today.
- Merges stay with Phuc (me.md, Autonomy). So "waits for merge" also waits for Phuc.
- The worktree is still cut after the plan (SKILL.md step 5).

## 4. Approaches considered

| Option | What it is | Trade-off | Result |
|---|---|---|---|
| A. Ticket signals only | Order from Linear links and epic text | Cheap; free text is a guess; misses overlap | Not chosen |
| **B. Ticket signals + file overlap** | All children plan at once; an order worker compares file maps and links | Order from real code; one extra worker per epic; plans can go stale, so a re-check | **Chosen by Phuc** |
| C. One epic plan first | One senior writes an epic spec + order; children follow | Best epic view; slowest start; most new skill text | Not chosen |

Within B, "wait" means: start after the earlier mission is **merged** into the base branch
(not when its PR opens). Stacked branches were rejected: they change what every gate reviews.

## 5. Decisions (Phuc, 2026-12-10)

- D1. Option B.
- D2. The order does not stop for Phuc's yes. It goes on, with a notice and a page.

## 6. Design

### 6.1 Intake

1. `orca linear issue <TICKET> --children --depth 1 --json`. One or more children → epic.
   No children → a normal mission, as today. Each child carries `state.type` (VERIFIED on
   WBS-15461, 2026-12-10). The epic call returns only the epic's own relations, so get each kept
   child's links with `orca linear issue <child> --relations --json`. Only direct children count;
   a child that has children of its own is still one mission (my call).
2. Children kept: state type `triage`, `backlog`, `unstarted`. Skipped: `completed`,
   `canceled`, `duplicate` (WBS-15464 is skipped). A `started` child with an open mission
   of the same id → that mission joins the epic (`state.py set ... epic=<epic-id>`). It counts as
   planned whatever its stage, its `waits_for` is always empty (it already runs), and other
   children may wait for it. The order worker reads its plan at its current path. A `started`
   child with no mission → skipped, with a notice. (My call.)
3. `state.py epic new <repo-basename> <epic-id> --ticket ... --repo ... --base-branch ... --children <id,...>`.
   The order of `--children` is the epic table order when the description has one, else the
   Linear order. This order breaks ties (6.3).
4. Write `epic.md` (epic text) and `relations.json` (the Linear blocks/blockedBy of each child)
   with `state.py file write`, under the epic's files folder.
5. For each child: the normal Intake (`state.py new` ... with `--epic <epic-id>`), then step 2
   (Read). All children read, validate, spec and plan at the same time.
6. Epic ticket: `backlog`/`unstarted`/`triage` → In Progress. Children keep the normal rule
   (In Progress at their own worktree step).

### 6.2 New state

Epic record: `~/.claude/pipeline/epics/<repo-basename>/<epic-id>.json`, written only by
`state.py epic ...`. `epics` joins `NOT_SLUGS`.

```
{ id, ticket, title, repo, repo_slug, base_branch, run_id,
  children: [mission ids, tie-break order],
  status: planning | ordering | building | done | aborted,
  order: { path, json_path, dispatch, applied_at },
  events: [...] }
```

Mission (new fields; absent = not in an epic):
- `epic`: epic id.
- `waits_for`: mission ids. Filled only by `epic apply-order`.
- `stages.queue`: `{status, note}`. `pending` until the plan is done; `active` while it waits
  for the order or for merges; `done` when it may build.
- `stages.recheck`: `{status, worker, path, verdict}`. `skipped` when `waits_for` is empty.

Stage vocabulary gains `queue` and `recheck` (state.py `STAGES`, board `STAGES`, SKILL.md
State vocabulary). Board word: `queue`, `chk`.

### 6.3 Order

After a child's plan (step 4): if it has `epic`, set `stage=queue stages.queue.status=active
note="waits for epic order"` and do not go to step 5. When every child of the epic is at `queue`
or terminal (`state.py epic status` prints `all-planned`), start the **order worker** once.

Order worker (new role `orderer`, claude, opus, effort medium, `path:<repo>`):
- Reads: `epic.md`, `relations.json`, the plan path of each child (and spec when
  `spec-is-plan`), the tie-break order.
- Rules, in this order (my calls):
  1. Linear "A blocked by B", both children of this epic → A waits for B. A blocker that is not a
     child of this epic (skipped, done, another epic) is dropped; `why` says so and the notice
     lists it.
  2. Two plans that change the same file → the later one in tie-break order waits for the earlier
     one, unless that wait would make a loop with rule 1. Linear wins; the overlap wait is dropped.
     No wait is added when rule 1 already orders the pair (directly or through others).
  3. "Same file" ignores generated files (`*.g.dart`, `*.freezed.dart`, `*.mocks.dart`) and
     lockfiles (`pubspec.lock`, `package-lock.json`, `yarn.lock`): they are rebuilt, not merged.
     Every other shared file counts, also `.arb`, `pubspec.yaml`, routes and barrels. Quality
     first: an extra wait costs time; a missed one costs a conflict.
  4. Only direct waits are written.
- Writes `order.json` (`{"<mission id>": {"waits_for": [...], "why": "<one line>"}}` for every
  child) and `order.html` (one page: the groups, each wait with the shared files or the link).
- `worker_done --report-path order.json`, body first line `ORDER: <n> waits`.

Coordinator on its `worker_done`: `state.py epic apply-order <slug> <epic> <order.json>`. The
script checks: every child listed, no unknown id, no self wait, no loop. Then it writes
`waits_for` into each mission. Exit 0 → `epic.status=building`, a notice
`epic <id>: order ready, <n> waits, <order.html>`, then 6.4 for every child. Non-zero, or the
order worker failed → start the order worker once more. A second failure →
`state.py epic apply-order --serial`: each child waits for the one before it in tie-break order
(safe: no conflicts, slowest), with a notice `epic <id>: order failed twice, building one by one`.
No inbox item and no new station: the order never stops for Phuc (D2). (My call.)

### 6.4 Release a child

`state.py epic ready <slug> <epic>` prints the children at `queue` whose every `waits_for` mission
is merged (6.6): `stage` is `merged`, or `done` with `merged: true`. The QA draft and its
CONFIRM stop happen after the merge and do not hold a waiter. (My call.) For each:
- `waits_for` empty → `stages.queue.status=done stages.recheck.status=skipped`, step 5 as today.
- `waits_for` not empty → `stages.queue.status=done`, step 5 (worktree from the base branch, so
  it holds the merges), then the re-check (6.5) before step 6.

Children not printed keep `note="waits <ticket>, <ticket>"` (the board shows it).

`epic ready` runs: after `apply-order`; on every child's merged path, in the step that sets
`stage=merged` (SKILL.md 8); at Binding step 7 for every epic in `building` (a lost
trigger is found again).

### 6.5 Plan re-check

New role `plan re-check` (claude, opus, effort medium, mission worktree). Reads the spec, the plan,
and the merged diffs of the missions it waited for (PR numbers from their state, passed as a list).
Body first word:
- `PLAN_OK` → step 6.
- `PLAN_UPDATED` → it rewrote the plan at the same path and committed it
  (`#<TICKET> docs(<scope>): re-check plan after <tickets>`); the second body line is the usual
  `tasks: N; parallel: yes|no; spec-is-plan: no`, parsed as in step 4; then step 6.
- `SPEC_STALE: <line>` → `stages.recheck.status=waiting_user`, `attention`, inbox item (station
  `recheck`, options `Run spec again`, `Build as planned`, `Abort mission`). "Run spec again" =
  step 2 for that mission in its worktree path, then the normal flow; no new order run. Accepted
  risk: the new plan can share files with a sibling that is building at that time. The PR shows the
  conflict and Phuc decides there. `recheck` and `epic_wait` (6.6) join `STATIONS` in state.py and in
  `inbox/lib/items.mjs` (the inbox server keeps its own copy of the list).

### 6.6 Waits and failures

- A wait is met only when the awaited mission's PR is merged. The merged path sets a new field
  `merged: true` in the same `set` as `stage=merged`; `epic ready` reads that field only.
- Awaited mission aborted, finished by the user's word without a merge, or its PR closed unmerged
  → its waiters stay at `queue`, a notice per waiter, and an inbox item (station `epic_wait`,
  options `Drop the wait`, `Abort mission`). Children that do not wait for it go on.
- A child that stops (Validate UNCLEAR, failed, NEEDS_USER) before its plan holds the order for
  the whole epic. This is accepted (6.3 waits for all plans). Aborting that child lets the order run.
- Abort epic (Phuc: "stop <epic>"): Abort every open child, then `epic.status=aborted`.
- Epic done: every child terminal → `epic.status=done`; epic ticket `In Progress` → Dev Complete.

### 6.7 Outside asks and status

Status lists each building epic: id, children with stage, waits not met. Predefined actions gain
"start an epic" (same as Intake) and "stop an epic".

## 7. Flow

```
/pipeline WBS-15461
  → children 15462, 15463, 15465 (15464 duplicate: skipped)
  → each: read → validate → spec → plan → queue
  → all planned → order worker → apply-order → notice + order.html
  → no waits: worktree → build → ... → PR → merge (Phuc)
  → waits: queue until merges → worktree → re-check → build → ...
  → all children done → epic done, ticket Dev Complete
```

## 8. Tests (unit only)

- state_test.py: `epic new`; `apply-order` rejects unknown id, self wait, loop, missing child;
  `epic ready` with met, unmet, and aborted waits; `epic status` all-planned with an aborted child;
  `list` skips `epics`; a mission with no `epic` keeps today's fields.
- board.test.ts: stage words `queue` and `chk`; a waiting row shows its note.

## 9. Left to the builder

- Script names and flags inside `state.py epic` (one sub-command group is the intent).
- The exact roles.md text for `orderer` and `plan re-check`, in the style of the planner role.
- UNKNOWN: whether `orca worktree create --base-branch` fetches the remote first. If it does not,
  step 5 for a released child must fetch first, or the worktree misses the merge (anti-goal 2).
  Check before building 6.4.
