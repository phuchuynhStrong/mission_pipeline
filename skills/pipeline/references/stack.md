# Stacked builds (`flow.stack`, epic children only)

A child builds on awaited missions that are proved (every gate passed) but not merged yet. The local branch `stack/<id>`
holds the awaited branches, merged, and nothing else. The child merges only that branch. `mission_ops.py` writes the state
field `stack` (`{"ref", "on", "head", "base"}`) and the branch; you never write them and you run no raw git.
**Stacked** = the mission's state has the field `stack`. It goes away by itself after all awaited missions are merged.

This file changes Epics E4 to E6 and steps 5 to 10 of SKILL.md. What it does not name stays as it is there.

```text
python3 -I ${CLAUDE_PLUGIN_ROOT}/scripts/mission_ops.py stack-start <slug> <id>      # before the worktree: prints the ref to start from
python3 -I ${CLAUDE_PLUGIN_ROOT}/scripts/mission_ops.py stack-sync <slug> <id>       # bring in what is new; leave the stack after the last merge
python3 -I ${CLAUDE_PLUGIN_ROOT}/scripts/mission_ops.py stack-pr <slug> <id> [--ready]   # point the PR to its right base; --ready ends the draft
python3 -I ${CLAUDE_PLUGIN_ROOT}/scripts/mission_ops.py stack-restart <slug> <id>    # an awaited mission is closed: start again without it
python3 -I ${CLAUDE_PLUGIN_ROOT}/scripts/mission_ops.py stack-drop <slug> <id>       # after an abort: delete stack/<id>
python3 -I ${CLAUDE_PLUGIN_ROOT}/scripts/state.py epic stacked <slug> <eid>          # the open children that are stacked
```

| Exit | Meaning | You do |
|---|---|---|
| 0 | done, or nothing to do | go on |
| 3 | refused, one line on stderr (uncommitted files, wrong branch, a merge in progress, GitHub error) | a notice with the line; the child stays where it is |
| 4 | not now: a worker of the child runs, or an awaited mission is not proved | nothing; run it again at the next point |
| 5 | `stack-sync`: conflict in the child. `stack-start`, `stack-restart`: the awaited missions conflict with each other | **A conflict** / **Release** / **Closed** below |
| 6 | `stack-sync`: a new commit of an awaited mission conflicts with another awaited one | a notice once; go on with the old commit |
| 7 | `stack-sync`: `closed: <awaited> <stage>` | **Closed** below |

## Release (E4, step 5, E5)

E4 also runs when a mission with `epic` becomes **proved**: right after `gate-pass --gate owner_page` in 8b.2, or when 8b.2 skips the
owner page (fast lane). With `flow.stack` on for a child, `state.py epic ready` prints it when each awaited mission is merged or
proved. For each printed child with `flow.stack` on and `waits_for` set, in place of `fetch-base`: `stack-start`.
- Exit 0 prints `<ref>` (`stack/<id>`, or `origin/<base>` when all are merged) → `stages.queue.status=done`, step 5 with `orca worktree create ...
  --base-branch <ref>`, then E5 before step 6. In E5 `{merged}` has one line for each awaited mission: `<TICKET> PR #<n> <sha>`,
  `<sha>` = `merge_sha` when it is merged, else `stack.on.<awaited id>` and after it `(not merged: read git diff origin/<base>...<sha>)`.
- Exit 4 or 5 → the child waits as today: it stays at `stage=queue`, `stages.queue.status=active`, `note="waits: <line>"`. The next E4 tries again.

**In every prompt of a stacked mission** write `stack/<id>` where a role template says `origin/{base_branch}` (reviewer, precheck, ui
reviewer, fix round). For gate `conflict` leave out the `git fetch`. Else the worker sees the work of the awaited missions as the child's.

## The point: before the next step of a stacked mission

Each time a worker of the child has ended and is in `settled`, before you start the next worker or gate: `stack-sync`. Also in E4 for every id
that `epic stacked` prints. A child with a live worker gives exit 4: its own `worker_done` is the next point.
- Exit 0, line `built on stack/<id> at <sha>` → go on. A new commit can have come in; `gate-needed` then runs only the review again.
- Exit 0, line `all awaited missions are merged: ...` → **After the last merge** below.
- At a point where no gate runs and the PR is open: the return path of 8c (`gate-needed --gate review`; after its pass or a skip `push`).

## A new commit of an awaited mission, or back to build

- An awaited mission goes back to build after it was proved → nothing for a released child: it keeps the proved commit that it has.
  `epic ready` prints no other child of it until it is proved again.
- It is proved again → E4 → `stack-sync` of each stacked child brings the new commit in. Only a proved commit ever comes in.

## A conflict (`stack-sync` exit 5)

The worktree is unchanged and `stack/<id>` already holds the new commit. **Back to build** (8c) with gate `conflict`, `--line` the printed line.
The fix round merges `stack/<id>` (a plain `git merge stack/<id>`), never `origin/<base>`. On its `succeeded`: `stack-sync` again, then step 7.
`base-check` compares a stacked mission with `stack/<id>`, so its exit 5 goes the same way.

## The pull request (step 8, 8b)

- `pr-create` opens a draft: against the branch of the one awaited mission that is open, else against the base. Record
  `stages.pr.draft=true` with the number.
- **Hold before the risk gate.** After 8b.2 (page passed or skipped) and the mission is stacked → do not run 8b.3, for any risk level:
  `stages.handoff.status=pending note="ready: proved; waits for the merge of <TICKET>, ..."`, then E4 (its own children can start now), end the
  turn. No inbox item and no "merge when you like". `state.py escalate --station risk_gate` refuses (exit 3) while the mission is stacked.
- With `flow.wave` on, `wave.md` drives the checks. This hold comes before its `gh pr ready` and before the risk gate.

## An awaited mission is merged (merged path, step 8)

After `merged=true merge_sha=<sha>`, in E4, for each id that `epic stacked` prints:
1. `stack-pr` first, also while a worker of the child runs: GitHub can delete the branch that the PR points to.
2. `stack-sync`. Other awaited missions are still open → the child stays stacked, nothing else changes.

**After the last merge** the same `stack-sync` merges the base in and deletes `stack/<id>`. From here on the prompts say `origin/<base>` again:
- Build not done → go on with the build.
- No PR yet → step 7.
- PR open → the return path of 8c: `gate-needed --gate review`, after its pass `push`, `stack-pr`, then 8b. Before the risk gate (8b.3): `stack-pr --ready`,
  `stages.pr.draft=false`. Exit 3 → a notice, no risk gate.

The PR of a child shows as `CLOSED` right after the branch of its awaited mission was deleted → do not set `pr_closed`: tell the user that GitHub
closed PR #<n> with the branch, and wait for their word.

## Closed: an awaited mission is aborted, or its PR is closed

`stack-sync` exit 7 names it. No event `epic wait <awaited>` on the child yet → `events+="epic wait <awaited>"`,
`attention.reason="built on <TICKET>, which is <stage> without a merge"`, a notice, and one inbox item `state.py escalate <slug> <id> --station epic_wait
--question '<the reason>' --option 'Start again from the base' --option 'Abort mission'`, then `events+="inbox item <item id>"`. Start no new worker of the
child before the answer. (A child still in the queue: `epic blocked`, as in E4.)
- "Start again from the base" → stop and release the child's live workers (as in step 10) and record them in `settled`, then `stack-restart`. It
  removes the code of the child in one new commit (the spec, the plan, the branch and the PR stay), takes the closed mission out of
  `waits_for`, sets the build to 0 tasks and clears every gate. Then:
  - Exit 0 → `attention=null`, E5, then step 6 from task 1. With an open PR, `stack-pr` too.
  - Exit 4 or 5 (another awaited mission is not proved, or they conflict) → `attention=null note="waits: <line>"`; run it again at each E4.
  - Exit 3 with uncommitted files → tell the user the line and wait for their word. Never delete the files.
- "Abort mission" → step 10.

**Abort (step 10) or Finish on the user's word of a stacked mission** → `stack-drop` after it. It deletes only `stack/<id>`.

## After a restart (Binding)

Every command here can run again. For each building epic: E4, then for each id that `epic stacked` prints `stack-pr` and `stack-sync`.
- `stage=queue` with `stack` and no `stages.worktree.path` → `stack-start` again (it prints the same ref), then step 5.
- `stage=ready`, `stages.handoff.status=pending`, stacked → the hold above, not a missing owner page.
- `stack.base` set → all awaited missions are merged, and a conflict of the last merge is still open: `stack-sync`.
