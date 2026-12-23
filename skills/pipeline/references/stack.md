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
| 3 | refused, one line on stderr (uncommitted files, a local file that the merge would overwrite, wrong branch, a merge in progress, GitHub error; a branch `stack/<id>` that this mission did not make; an awaited mission that is merged and has no `merge_sha`) | a notice with the line; the child stays where it is |
| 4 | not now: a worker of the child runs, its live loop or a wave of checks runs, or an awaited mission is not proved | nothing; run it again at the next point. The named worker is gone → **A worker that stopped** below |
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

**In every prompt of a stacked mission** `{base_ref}` = `stack/<id>` (the field `stack.ref`; the scripts use the same one). When the field is gone it is
`origin/<base>` again. Else the worker sees the work of the awaited missions as the child's. Two templates do not name it:
- precheck without a wave: add the line `Pass --base stack/<id> to each command of the method that reads the change; do not ask for the base` (with a wave, W3 of `wave.md` says it).
- the owner page names only the PR: add the line `The change of this mission is git diff stack/<id>...HEAD, not the diff of the PR` to its prompt.

## The point: before the next step of a stacked mission

Each time a worker of the child has ended and is in `settled`, before you start the next worker or gate: `stack-sync`. Also in E4 for every id
that `epic stacked` prints. A child with a live worker gives exit 4: its own `worker_done` is the next point.
- **Not before the build starts.** No `stack-sync`, also not in E4, while `stage` is `worktree`, `spec`, `plan` or `recheck`: a spec or a plan that ran in the worktree ("Run spec again",
  a changed early choice) is not committed before the E5 after it. The first point is right after that E5, before step 6. (The files of the cases are in `<files>`, not in the worktree.)
- Exit 0, line `built on stack/<id> at <sha>` → go on. A new commit can have come in; `gate-needed` then runs only the review again.
  The line ends with `base run again: <ids>` (live cases only) → L3 of `live-cases.md` now, for these cases, and then L4, also when the loop was over: the code before
  the change is the stack, and it is new. The build goes on beside it.
- Exit 0, line `all awaited missions are merged: ...` → **After the last merge** below.
- **With live cases or a wave the order is fixed**, because a loop and a wave prove one commit. `stack-sync` gives exit 4 while `stages.build.live=active` and while a wave has an
  open check. So a fix of an awaited mission comes in at the first of these points: after the build and before L4; after `live-verdict` and before W1; at the start of
  W1; at the start of W8. What runs again after it: the base run of the cases that the line names, L4 (it says `skip` when no case can see the change), then only the review.
- At a point where no gate runs and the PR is open: with a wave W1; without one the return path of 8c (`gate-needed --gate review`; after its pass or a skip `push`).

## A worker that stopped without `worker_done`

`stack-sync` counts a dispatch as live until it is in `settled` or its lane has ended. For a worker that stopped or failed without
`worker_done`: first `state.py lane <slug> <id> end --dispatch <dispatchId> --outcome failed`, then `settled+=<dispatchId>`. Exit 4 names a dispatch that
`worker-show` shows as ended → do the same, then run the command again.
An abandoned worker can still be alive: write nothing and run no `stack-sync` or `stack-restart` before `worker-show` says that it has ended.

## A new commit of an awaited mission, or back to build

- An awaited mission goes back to build after it was proved → nothing for a released child: it keeps the proved commit that it has.
  `epic ready` prints no other child of it until it is proved again.
- It is proved again → E4 → `stack-sync` of each stacked child brings the new commit in. Only a proved commit ever comes in.

## A conflict (`stack-sync` exit 5)

The worktree is unchanged and `stack/<id>` already holds the new commit. **Back to build** (8c) with gate `conflict`, `--line` the printed line.
The fix round merges `stack/<id>` (a plain `git merge stack/<id>`), never `origin/<base>`. On its `succeeded`: `stack-sync` again, then L4 with live cases, then step 7 (W1 with a wave).
`base-check` compares a stacked mission with `stack/<id>`, so its exit 5 goes the same way.

## The pull request (step 8, 8b)

- `pr-create` opens a draft: against the branch of the one awaited mission that is open, else against the base. Record
  `stages.pr.draft=true` with the number.
- **Greptile on a draft.** `greptile-wait` exit 4 while `stages.pr.draft=true` → `gate-pass --gate greptile`, `stages.pr.greptile_draft=true`, and never
  `stages.pr.greptile=none`: Greptile can ignore drafts. It gets its turn in **End of the draft**.
- He declines a Greptile finding ("Accept as is") → `gate-pass --gate greptile` too, else the mission never counts as proved.
- **Back to build** (8c, or W7 of `wave.md`), any gate → in the same `set` also `stages.ui_review.status=pending stages.handoff.status=pending`, so that a `skipped` of the
  last round does not count for the new code.
- **Hold before the risk gate.** After 8b.2 (page passed, skipped or failed) and the mission is stacked → do not run 8b.3 and no `risk-gate`, for any risk level:
  `stages.handoff.status=pending` (leave `skipped` as it is) `note="ready: proved; waits for the merge of <TICKET>, ..."`, then E4 (its own children can start now), end the
  turn. No inbox item and no "merge when you like". The `set` of 8b.2 that records `stages.handoff.risk` also says `stages.handoff.line='<the line of RISK:>'`: after the merges the page
  is skipped, and `<line>` of the card in 8b.3 comes from this field. `state.py escalate --station risk_gate` refuses (exit 3) while the mission is stacked.
- After the merges `risk-gate` (Flow switches in `SKILL.md`) comes before the card or the note, also when the PR was opened after the last merge and was never a draft.
- With `flow.wave` on, `wave.md` drives the checks: the PR opens in W1, the scripts write `stages.pr.draft` and `stages.pr.greptile_draft`, and W8 leaves out its `pr-ready` while
  the mission is stacked. The hold and the last two lines before it are the same.

## An awaited mission is merged (merged path, step 8)

After `merged=true merge_sha=<sha>`, in E4, for each id that `epic stacked` prints:
1. `stack-pr` first, also while a worker of the child runs: GitHub can delete the branch that the PR points to.
2. `stack-sync`. Other awaited missions are still open → the child stays stacked, nothing else changes.

**After the last merge** the same `stack-sync` merges the base in and deletes `stack/<id>`. From here on the prompts say `origin/<base>` again:
- The line ends with `base run again: <ids>` → L3 and L4 of `live-cases.md` first, as in "The point": the last merge can bring a fix of an awaited mission.
- Build not done → go on with the build.
- No PR yet → step 7 (W1 with a wave).
- PR open, with a wave → W1. Only the review runs, then W8 in full: its `pr-ready` ends the draft.
- PR open, no wave → the return path of 8c: `gate-needed --gate review`, after its pass `push`, `stack-pr`, then 8b.

**Who ends the draft:** with `flow.wave` on only `pr-ready` (W8), else only `stack-pr --ready`. Each command refuses the mission of the other one. Both refuse while the mission is
stacked, while a check did not pass the newest commit, and while that commit is not pushed. Both point the PR to its right base first, and after both Greptile gets its turn on
the ready PR when it was silent on the draft. The difference: `stack-pr --ready` comes after the owner page and asks for it too (`page_failed=true` excuses it, as for `risk-gate`), `pr-ready` comes before it.

**End of the draft** (no wave), each time before 8b.3 when `stages.pr.draft=true` and the mission is not stacked, also after a restart
of the session or a `stack-restart`: `stack-pr --ready`.
Fast lane, in this order: `stages.handoff.status=skipped stages.handoff.risk=Low`, then End of the draft, then `risk-gate`, then the note of 8b.2. With another status the command waits for
an owner page that never comes.
Only `stages.pr.greptile_draft=true` is left (`draft=false`) → skip the command and go on with its Greptile step.
- Exit 0 → `stages.pr.draft=false`. `stages.pr.greptile_draft=true` → `stages.pr.passed_head=null`, then the Greptile step of 8 (`gate-needed
  --gate greptile`, the wait); `stages.pr.greptile_draft=false` only in the step of its `gate-pass`, so a restart does not lose it. Then 8b again. Else 8b.3.
- Exit 3 → no risk gate. `a gate did not pass <sha>` → run the gates that `gate-needed` names (8b), `... is not pushed` → `push`; then `stack-pr --ready` again. Any other
  line, or the same line a second time → a notice; try again at the next Binding or on the user's word.

A PR that was closed (`pr_closed=true`) and is open again, on the user's word → `state.py pr-reopened <slug> <id>`, then E4. The command clears the field and ends the wait of each mission that waits for
it: its `epic_wait` card, its `attention`, and the event `epic wait over <awaited>`. Exit 4 = an answer is on its way: run it again after that answer. Until then `stack-sync` of a child says `pr-closed`.
The PR of a child shows as `CLOSED` right after the branch of its awaited mission was deleted → do not set `pr_closed`: tell the user that GitHub
closed PR #<n> with the branch, and wait for their word.

## Closed: an awaited mission is aborted, its PR is closed, or it started again

`stack-sync` exit 7 names it. No event `epic wait <awaited>` on the child that counts (as in E4) → `events+="epic wait <awaited>"`,
`attention.reason="built on <TICKET>, which is <stage> without a merge"`, a notice, and one inbox item. Start no new worker of the child before the answer.
(A child still in the queue: `epic blocked`, as in E4.) The first option says what happens:
- The child has an open PR → `state.py escalate <slug> <id> --station epic_wait --question '<the reason>' --option 'Start again: new branch and new PR, the old PR
  #<n> is closed' --option 'Abort mission'`.
- No open PR → `--option 'Start again from the base' --option 'Abort mission'`.
Then `events+="inbox item <item id>"`.

**"Start again ..."**, in this order:
1. Stop and release the child's live workers (as in step 10). Record each one in `settled` when `worker-show` says that it has ended.
2. Stop the merge watcher, the Greptile wait, `wave-watch` and `live-watch` of the old branch (`TaskStop`). A `worker_done` that comes in later is of a settled dispatch: no action.
   `wave-store` refuses it too (exit 3 or 10). A `CLOSED` that still comes in for a PR number that is not `stages.pr.number` →
   no action: no `pr_closed`, no notice.
3. `events+="answer: start again"`, then `stack-restart`. Only this answer allows it, because it closes the old PR.
   - Exit 0 → `attention=null`, E5, then step 6 from task 1. With live cases also the first row that fits in "Restart" of `live-cases.md`: a new base run beside the build, or L1. The new branch gets a new PR in step 8, with a new merge watcher.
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
| `stages.build` | `status=pending done=0`, `live` and `live_passed_head` gone, also after a dropped loop: the new code gets its own loop |
| `cases_hash`, `cases.md`, `cases-frozen.md`, `names.md` | stay: the spec is the same, so the frozen list is too. E5 says `SPEC_STALE` and the spec runs again → L1 of `live-cases.md` may write a new list, because no live run used it on this branch |
| `stages.preflight` | frozen list: `status=active writer=done`; a changed early choice that waits stays. No list: `status=skipped`, so L1 begins again. No commit, no base run, no time limit that was used up. Minutes of the provers go on counting: 120 for the mission |
| `stages.review` | `status=pending`, no verdict, no heads. `rounds` goes on, so the old reports stay; the first review after it gets an empty `{previous_reports}` and does the checks of round 1 |
| `stages.pr` | as in a new mission: no `number`, `url`, `greptile`, `draft`, `greptile_draft`, no heads |
| `stages.precheck` | only `status=pending` and the `method` |
| `stages.ui_review`, `stages.handoff` | only `status=pending` |
| `wave`, `pr_closed` | gone |
| files of the runs (base run, live run, precheck, wave, PR text, Greptile report, `not-checked.md`, `accepted.md`) | in `<files>/before-<new branch>/`: no command reads them there. Reports of the reviewer and fix requests stay |
| worktrees of the base run and of the prechecks | the same folders: their names hold the mission id, not the branch. The next use moves them to the new commit; Finish and Abort remove them |

**"Abort mission"** → step 10.

**Abort (step 10) or Finish on the user's word of a stacked mission** → `stack-drop` after it. It deletes only `stack/<id>`.

## After a restart (Binding)

Every command here can run again. For each mission points 0 and 1 of "Restart" in `wave.md` come first, also without a wave.
For each building epic: E4, then for each id that `epic stacked` prints `stack-pr` and `stack-sync`.
- `stage=queue` with `stack` and no `stages.worktree.path` → `stack-start` again (it prints the same ref), then step 5.
- The field `restart` is there → `stack-restart` stopped in the middle: run it again before anything else. It does the rest of the same plan.
- `stack-sync` exit 7 and the event `answer: start again` is newer than the last `epic wait` and than the last `epic wait over` → `stack-restart` again.
- `stage=recheck`, `stages.recheck.status=pending` → E5: `stack-restart` was the last step. Never a fix request of the old branch.
- `stage=ready`, `stages.handoff.status=pending`, stacked → the hold above, not a missing owner page.
- With `flow.wave` on, `wave.md` (Restart) takes the place of the next line.
- For every open child of the epic with an open PR, also one that `epic stacked` does not print: `stages.pr.draft=true` or
  `stages.pr.greptile_draft=true`, not stacked → first the return path of 8c (`gate-needed --gate review`, after its pass or a skip `push`, `stack-pr`), then 8b, and
  **End of the draft** only after that.
- `stack.base` set → all awaited missions are merged, and a conflict of the last merge is still open: `stack-sync`.
