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
python3 -I ${CLAUDE_PLUGIN_ROOT}/scripts/mission_ops.py stack-restart <slug> <id>    # an awaited mission is closed: start again on a new branch
python3 -I ${CLAUDE_PLUGIN_ROOT}/scripts/mission_ops.py stack-drop <slug> <id>       # after an abort: delete stack/<id>
python3 -I ${CLAUDE_PLUGIN_ROOT}/scripts/state.py epic stacked <slug> <eid>          # the open children that are stacked
```

| Exit | Meaning | You do |
|---|---|---|
| 0 | done, or nothing to do | go on |
| 3 | refused, one line on stderr (uncommitted files, a local file that the merge would overwrite, wrong branch, a merge in progress, GitHub error) | a notice with the line; the child stays where it is |
| 4 | not now: a worker of the child runs, or an awaited mission is not proved | nothing; run it again at the next point. The named worker is gone → **A worker that stopped** below |
| 5 | `stack-sync`: conflict in the child. `stack-start`, `stack-restart`: the awaited missions conflict with each other | **A conflict** / **Release** / **Closed** below |
| 6 | `stack-sync`: a new commit of an awaited mission conflicts with another awaited one | a notice once; go on with the old commit |
| 7 | `stack-sync`: `closed: <awaited> <stage>`; `<stage>` = `aborted`, `done`, `pr-closed`, `missing` or `started-again` (it has a new branch, and the child still holds the old one) | **Closed** below |

## Release (E4, step 5, E5)

E4 also runs when a mission with `epic` becomes **proved**: at the end of 8b.2, after `gate-pass --gate owner_page` and also when the
owner page is skipped (fast lane, or `gate-needed` says skip). With `flow.stack` on for a child, `state.py epic ready` prints it when each awaited mission is merged or
proved. For each printed child with `flow.stack` on and `waits_for` set, in place of `fetch-base`: `stack-start`.
- Exit 0 prints `<ref>` (`stack/<id>`, or `origin/<base>` when all are merged) → `stages.queue.status=done`, step 5 with `orca worktree create ...
  --base-branch <ref>`, then E5 before step 6. In E5 `{merged}` has one line for each awaited mission: `<TICKET> PR #<n> <sha>`,
  `<sha>` = `merge_sha` when it is merged, else `stack.on.<awaited id>` and after it `(not merged: read git diff origin/<base>...<sha>)`.
- Exit 4 or 5 → the child waits as today: it stays at `stage=queue`, `stages.queue.status=active`, `note="waits: <line>"`. The next E4 tries again.
- "Drop the wait" on a child that has the field `stack` and no worktree yet → `stack-start` again, also when `waits_for` is empty now: it makes the
  stack without that mission, or prints `origin/<base>` and clears the field.
- An awaited mission that is itself built on a closed mission does not count as proved until it has started again and passed.

**In every prompt of a stacked mission** write `stack/<id>` where a role template says `origin/{base_branch}` (reviewer, precheck, ui
reviewer, fix round). For gate `conflict` leave out the `git fetch`. Else the worker sees the work of the awaited missions as the child's.
The owner page template names only the PR: add the line `The change of this mission is git diff stack/<id>...HEAD, not the diff of the PR` to its prompt.

## The point: before the next step of a stacked mission

Each time a worker of the child has ended and is in `settled`, before you start the next worker or gate: `stack-sync`. Also in E4 for every id
that `epic stacked` prints. A child with a live worker gives exit 4: its own `worker_done` is the next point.
- Exit 0, line `built on stack/<id> at <sha>` → go on. A new commit can have come in; `gate-needed` then runs only the review again.
- Exit 0, line `all awaited missions are merged: ...` → **After the last merge** below.
- At a point where no gate runs and the PR is open: the return path of 8c (`gate-needed --gate review`; after its pass or a skip `push`).

## A worker that stopped without `worker_done`

`stack-sync` counts a dispatch as live until it is in `settled` or its lane has ended. For a worker that stopped or failed without
`worker_done`: in one step `settled+=<dispatchId>` and `state.py lane <slug> <id> end --dispatch <dispatchId> --outcome failed`. Exit 4 names a dispatch that
`worker-show` shows as ended → do the same, then run the command again.
An abandoned worker can still be alive: write nothing and run no `stack-sync` or `stack-restart` before `worker-show` says that it has ended.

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
- **Greptile on a draft.** `greptile-wait` exit 4 while `stages.pr.draft=true` → `gate-pass --gate greptile`, `stages.pr.greptile_draft=true`, and never
  `stages.pr.greptile=none`: Greptile can ignore drafts. It gets its turn in **End of the draft**.
- He declines a Greptile finding ("Accept as is") → `gate-pass --gate greptile` too, else the mission never counts as proved.
- **Back to build** (8c), any gate → in the same `set` also `stages.ui_review.status=pending stages.handoff.status=pending`, so that a `skipped` of the
  last round does not count for the new code.
- **Hold before the risk gate.** After 8b.2 (page passed or skipped) and the mission is stacked → do not run 8b.3, for any risk level:
  `stages.handoff.status=pending` (leave `skipped` as it is) `note="ready: proved; waits for the merge of <TICKET>, ..."`, then E4 (its own children can start now), end the
  turn. No inbox item and no "merge when you like". `state.py escalate --station risk_gate` refuses (exit 3) while the mission is stacked.
- With `flow.wave` on, `wave.md` drives the checks. This hold comes before its `gh pr ready` and before the risk gate.

## An awaited mission is merged (merged path, step 8)

After `merged=true merge_sha=<sha>`, in E4, for each id that `epic stacked` prints:
1. `stack-pr` first, also while a worker of the child runs: GitHub can delete the branch that the PR points to.
2. `stack-sync`. Other awaited missions are still open → the child stays stacked, nothing else changes.

**After the last merge** the same `stack-sync` merges the base in and deletes `stack/<id>`. From here on the prompts say `origin/<base>` again:
- Build not done → go on with the build.
- No PR yet → step 7.
- PR open → the return path of 8c: `gate-needed --gate review`, after its pass `push`, `stack-pr`, then 8b.

**End of the draft**, each time before 8b.3 when `stages.pr.draft=true` and the mission is not stacked, also after a restart
of the session or a `stack-restart`: `stack-pr --ready`.
Fast lane, in this order: `stages.handoff.status=skipped stages.handoff.risk=Low`, then End of the draft, then the note of 8b.2. With another status the command waits for
an owner page that never comes.
Only `stages.pr.greptile_draft=true` is left (`draft=false`) → skip the command and go on with its Greptile step.
- Exit 0 → `stages.pr.draft=false`. `stages.pr.greptile_draft=true` → `stages.pr.passed_head=null`, then the Greptile step of 8 (`gate-needed
  --gate greptile`, the wait); `stages.pr.greptile_draft=false` only in the step of its `gate-pass`, so a restart does not lose it. Then 8b again. Else 8b.3.
- Exit 3 → no risk gate. `a gate did not pass <sha>` → run the gates that `gate-needed` names (8b), `... is not pushed` → `push`; then `stack-pr --ready` again. Any other
  line, or the same line a second time → a notice; try again at the next Binding or on the user's word.

The PR of a child shows as `CLOSED` right after the branch of its awaited mission was deleted → do not set `pr_closed`: tell the user that GitHub
closed PR #<n> with the branch, and wait for their word.

## Closed: an awaited mission is aborted, its PR is closed, or it started again

`stack-sync` exit 7 names it. No event `epic wait <awaited>` on the child, or an event `started again on ...` is newer than it → `events+="epic wait <awaited>"`,
`attention.reason="built on <TICKET>, which is <stage> without a merge"`, a notice, and one inbox item. Start no new worker of the child before the answer.
(A child still in the queue: `epic blocked`, as in E4.) The first option says what happens:
- The child has an open PR → `state.py escalate <slug> <id> --station epic_wait --question '<the reason>' --option 'Start again: new branch and new PR, the old PR
  #<n> is closed' --option 'Abort mission'`.
- No open PR → `--option 'Start again from the base' --option 'Abort mission'`.
Then `events+="inbox item <item id>"`.

**"Start again ..."**, in this order:
1. Stop and release the child's live workers (as in step 10). Record each one in `settled` when `worker-show` says that it has ended.
2. Stop the merge watcher and the Greptile wait of the old PR (`TaskStop`). A `CLOSED` that still comes in for a PR number that is not `stages.pr.number` →
   no action: no `pr_closed`, no notice.
3. `events+="answer: start again"`, then `stack-restart`. Only this answer allows it, because it closes the old PR.
   - Exit 0 → `attention=null`, E5, then step 6 from task 1. The new branch gets a new PR in step 8, with a new merge watcher.
   - Exit 4 or 5 (another awaited mission is not proved, or they conflict; a mission that started again must first be proved) → `attention=null
     note="waits: <line>"`; run it again at each E4. No second card.
   - Exit 3 with uncommitted files → tell the user the line and wait for their word. Never delete the files. A GitHub error → a notice; run it again.

`stack-restart` makes the branch `<old branch>-r2` (`-r3`, ...) from `origin/<base>`, or from the stack of the awaited missions that are still open. On it is one commit with
the spec and the plan. The worktree switches to it. The old branch stays, here and on the remote. An open PR is closed with one comment that names the
new branch. The commits of the closed mission are not in the new history. So when that mission is opened again and merged, before or after the child, it is a
normal change of the base.

**What `stack-restart` resets** (you reset nothing yourself):

| Field | New value |
|---|---|
| `stages.worktree.branch` | the new branch; the path stays |
| `waits_for` | without the closed missions |
| `stack` | the new stack, or gone |
| `stage`, `stages.recheck` | `recheck`, only `status=pending` |
| `stages.build` | `status=pending done=0`, `live` gone |
| `stages.review` | `status=pending`, no verdict, no heads. `rounds` goes on, so the old reports stay; the first review after it gets an empty `{previous_reports}` and does the checks of round 1 |
| `stages.pr` | as in a new mission: no `number`, `url`, `greptile`, `draft`, `greptile_draft`, no heads |
| `stages.precheck` | only `status=pending` and the `method` |
| `stages.ui_review`, `stages.handoff` | only `status=pending` |
| `wave`, `pr_closed` | gone |

**"Abort mission"** → step 10.

**Abort (step 10) or Finish on the user's word of a stacked mission** → `stack-drop` after it. It deletes only `stack/<id>`.

## After a restart (Binding)

Every command here can run again. For each building epic: E4, then for each id that `epic stacked` prints `stack-pr` and `stack-sync`.
- `stage=queue` with `stack` and no `stages.worktree.path` → `stack-start` again (it prints the same ref), then step 5.
- The field `restart` is there → `stack-restart` stopped in the middle: run it again before anything else. It does the rest of the same plan.
- `stack-sync` exit 7 and the event `answer: start again` is newer than the last `epic wait` → `stack-restart` again.
- `stage=recheck`, `stages.recheck.status=pending` → E5: `stack-restart` was the last step.
- `stage=ready`, `stages.handoff.status=pending`, stacked → the hold above, not a missing owner page.
- For every open child of the epic with an open PR, also one that `epic stacked` does not print: `stages.pr.draft=true` or
  `stages.pr.greptile_draft=true`, not stacked → first the return path of 8c (`gate-needed --gate review`, after its pass or a skip `push`, `stack-pr`), then 8b, and
  **End of the draft** only after that.
- `stack.base` set → all awaited missions are merged, and a conflict of the last merge is still open: `stack-sync`.
