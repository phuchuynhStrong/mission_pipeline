# Live proof: the way of a mission with all three switches on

Parts: `2026-12-23-live-cases.md` (T4), `2026-12-23-check-wave.md` (T5), `2026-12-23-stacked-builds.md` (T6). L, W and E are the steps of
`references/live-cases.md`, `references/wave.md` and the Epics of `SKILL.md`; "stack:" is a section of `references/stack.md`.
Tests: `scripts/flow_joined_test.py` (the parts together), `scripts/flow_switches_test.py` (the eight combinations, and all off against main).

## The whole way down

`build` = `stages.build`, and so on. Exit 3 is always "refused, nothing written".

| # | Step | File and section | Reads | Writes | Exit codes |
|---|---|---|---|---|---|
| 1 | Read, validate, spec with `## Names` | SKILL 1 to 3b, L1 | `flow` | `spec`, `preflight.status` | `live-needed` 0 yes, 4 no → drop |
| 2 | Plan; the case writer beside it | SKILL 4, L1 | `spec.path` | `preflight.writer=first` | |
| 3 | Cases: form, freeze | L2 | `preflight.writer, named` | `cases_hash`, `preflight.writer=done` | `gate cases` 0, 1 again or drop |
| 4 | Queue, release on proved missions | E2 to E4, stack: Release | `waits_for`, the awaited missions | `stack`, `queue` | `stack-start` 0, 4 wait, 5 conflict |
| 5 | Worktree from `stack/<id>`, plan re-check | SKILL 5, E5 | `stack.ref` | `worktree`, `recheck` | |
| 6 | Base run on the commit of `{base_ref}`, beside the build | L3 | `cases_hash`, `stack` | `preflight.commit, worktree, status`, `base-run.json` | `base-needed` 0, 4; `base-verdict` 0, 5 rewrite, 6 bench, 7 again |
| 7 | Build tasks | SKILL 6 | `plan` | `build.done, status` | |
| 8 | Bring in a new commit of an awaited mission | stack: The point | `build.live`, `wave`, the awaited missions | `stack`, `preflight.commit, status`, `build.live` | `stack-sync` 0, 4 not now, 5 conflict, 6, 7 closed |
| 9 | Live loop | L4, L6 | `choices_pending`, `preflight`, `base-run.json` | `build.live, live_passed_head`, `live-run.json` | `live-start` 0, 4 skip, 5; `live-verdict` 0, 5 stop, 6 bench |
| 10 | Step 8 again | stack: The point | as 8 | as 8 | as 8 |
| 11 | Conflict check, push, draft PR | W1 1 to 4 | `stack`, `wave.json` | `pr.number, draft` | `base-check` 0, 5; `pr-create` 0 |
| 12 | All checks on one commit | W1 5 to W4 | `build.live`, `*passed_head`, `cases_hash` of the gate | `wave`, `*started_head`, `*passed_head`, `precheck.cases_hash`, `ui_review.status` | `wave-start` 0; `wave-store` 0 pass, 4 wait, 5 card, 6 fix, 7 old, 8, 9 again, 10 not stored |
| 13 | The precheck: own worktree, frozen cases | W3, W4, L7 | `cases_hash`, `live-run.json`, `base-run.json` | `precheck`, `precheck-cases.json`, `not-checked.md` | `precheck-split` 0, 5; `precheck-verdict` 0 go, 5 stop, 6 retry |
| 14 | One card, or one fix round → 7 (fix), 8, 9, 10, 11 | W6, W7, SKILL 8c | `wave.results` | `wave.end=fix`, `build.status`, `build.live=""` | `wave-fix` 0 |
| 15 | All passed: step 8 again, then the PR text | W8 0, 1 | `stack`, `wave` | as 8 | `wave-result` 0, 7 old → 11 |
| 16 | Owner page with the proof table | W8 4, SKILL 8b.2, L7 | `cases_hash`, `precheck-cases.json` | `handoff` | `gate-needed` 0, 4 |
| 17 | Hold: proved, not merged. Its own children start | stack: The pull request, E4 | `proved_head` | `handoff.status=pending`, `handoff.line` (the line of the RISK answer; there was no field for it: without a stack it goes from the answer into the card at once) | |
| 18 | The awaited missions are merged | stack: An awaited mission is merged | `merged, merge_sha` | `stack` gone | `stack-pr` 0; `stack-sync` 0 |
| 19 | Only the review again, then the draft ends | W1, W8 2 | `wave`, `stack`, the remote branch | `pr.draft=false`, `wave.end=pass` | `pr-ready` 0 |
| 20 | Greptile was silent on the draft: it alone runs again | W8 2, W1 5 | `pr.greptile_draft` | `pr.greptile_draft=false` | `pr-ready` 0 |
| 21 | Risk gate, merge by the owner, Finish with clean up | SKILL Flow switches, 8b.3, 9 | the fields of `proved_head`, `handoff.page_failed, line` | `merged` | `risk-gate` 0, 3 names what is missing; `base-worktree --remove`, `precheck-worktree-remove` 0, 5 kept |

A mission is **proved** (`flow_rules.proved_head`) when all of this is true for one head: each gate passed on it or on an older one that the change since
then cannot touch; no gate and no check of a wave runs; with live cases the loop is over, its head is covered in the same way, and the precheck and the owner page
saw the frozen list of now.

## Walk 1: a normal mission

1 to 3, 5 without a stack, 6, 7, 9, 11 to 13, 15, 16, 19 to 21. `stack-sync` answers "no stack", so 8, 10, 17 and 18 do nothing.

## Walk 2: a fix round of the wave

`fix` → `wave-fix` writes one request → build → `build.live=""` → 8 → `live-start` says all, the changed screens, or skip → `live-verdict` → 10 → `wave-start`: `gate-needed`
leaves out what the fix cannot change. `wave-start` refuses while the loop is not over, so the order cannot be lost.

## Walk 3: an awaited mission gets a fix while the child's wave runs

| Child is at | `stack-sync` | Then |
|---|---|---|
| a build task or a prover runs | 4, a worker runs | its `worker_done` is the next point |
| the live loop, also while the case writer or the owner decides about a case | 4, the live loop runs | `live-verdict` first, then the sync |
| an open check of the wave, also Greptile with no worker | 4, a wave of checks runs | the wave ends on its one commit; a fix round takes the new commit in at 8, a pass at 15 |
| nothing runs | 0 | below |

After it, in this order: the base run of the cases that the line names (before the first live run all, later only those that "failed before"), the live loop (`skip` when it has
nothing to run), the review. Nothing else runs, because the new commit is a merge of the base for the child.

## Walk 4: an early choice that changes in the live loop

`choices_pending` is set while the builder runs. Its `worker_done` → `live-verdict` → W1 point 1 → Back to build. It ended with `CASE_WRONG` → L6, L2, L3, and L4 sends the mission
Back to build. In both: `preflight.choices` holds the line, the case writer changes only the cases of the choice, the base run runs those, then L4. The precheck and the owner page run again
because the list is new, also when the fix changed no file of the app. In an open wave the answer joins the one fix round, and the case writer starts after `wave-fix`.

## Walk 5: a restart between any two steps

| Stop after | What brings it back |
|---|---|
| 1 to 9 | points 0 to 2 of "Restart" in `wave.md`, with the table of `live-cases.md` |
| 8, between the branch and the state, or before the line about the base run was read | `stack-sync` again; `preflight.status=active` with no prover → L3 |
| 9 done, no wave yet | `wave.md` Restart: no wave → W1 |
| 11, PR open and no wave | W1 finds `pr.number` |
| 12, 13 | `wave-result` names each check with no worker; `precheck-split` and `precheck-worktree` print the same again |
| 14 | `wave-fix` prints the same request |
| 15 to 17 | `wave-result` says `pass` → W8; the hold is `handoff.status=pending` on a stacked mission |
| 18 | `stack.base` or no `stack` → `stack-pr`, `stack-sync`, W1 |
| 19, 20 | `pr-ready` gives the same word; `greptile_draft` stays until Greptile had its turn |
| `stack-restart` in the middle | the field `restart`: the same command does the rest |

### The restart rule for each state of the build

The rule is written one time: "Restart" in `wave.md`. The field `restart` comes before every cell. Point 2 (the case writer and the prover) is looked at in every cell with `flow.live_cases`.
"Wrong state" = no step writes it: a notice with both values, start nothing for the build, wait for the user's word.

| `stage` | `build.status=pending` | `active` | `done` |
|---|---|---|---|
| `plan` (also `spec`, `worktree`) | the step of the stage: its planner or senior; L1 to L3 beside it | wrong state | wrong state |
| `recheck` | E5, also after `stack-restart`; it is over → step 6, task 1; L1 to L3 beside it | wrong state | wrong state |
| `build` | the start was not recorded: Recovery, else step 6 with task `done` + 1 | point 1: its builder runs → wait; ended with nothing → the same fix request, or the rule of step 6 after a new start | `done` < tasks → step 6 with task `done` + 1. Else the live loop (L4), then W1; without a wave step 7 |
| `pr` | wrong state | point 1. A fix round began, but the stage was not written: also `stage=build` | the live loop when it is not over, then point 3: `wave-result`, or W1 without a wave of this round; without the switch Binding point 7 |
| `ready` | wrong state | point 1, as for `pr` | point 3: `wave-result` → W8; the hold for a stacked mission; else 8b |

### Who reaches the risk gate

`scripts/risk_gate_test.py`. Each kind of mission with each of the eight combinations of the switches must get exit 0 (48 missions). Then one thing at a time is taken away, and its
name must be said (all switches off: never a refusal). One whole way with the real commands runs for each combination; its kind is in the last column.

| Lane | UI file in the change | Owner page | Risk | Pull request | Mission | Whole way with |
|---|---|---|---|---|---|---|
| full | yes | passed | Medium | normal | single | live + wave |
| fast | no | skipped by the fast lane | Low | was a draft | bundle | live + stack |
| full | taken out by a fix | passed | Low | closed and open again | epic child without a wait | live; wave + stack |
| full | added by a fix | failed | Medium | was a draft | epic child, parent merged | stack; all three |
| fast | yes | skipped by the fast lane | Low | normal | no field `flow` (all off), else single | all off |
| full | no | skipped by `gate-needed` | Medium | was a draft | single | wave |

Taken away: a pass of the review, Greptile or the precheck; a check that only started; the build; an early choice; an open pull request; the end of the draft (also Greptile's turn); the page, also
"skipped" outside the fast lane; the UI check, also "skipped" of a round without a UI file; the live loop; the frozen list; an open check or a wish in the wave; the merge of the missions under it; a newer commit.

## Gaps that the walk found

| # | Gap | Commit |
|---|---|---|
| 1 | The base run had its own way to make a worktree, without the git-ignored files that a build needs | c69ce34 |
| 2 | The role texts named `origin/<base>` also for a stacked mission | c69ce34 |
| 3 | A list of cases that changed did not run the precheck and the owner page again when no app file changed | b3d1ed7 |
| 4 | The pictures of a precheck in parts were not found, and only the list of one part was compared with the frozen one | b3d1ed7 |
| 5 | `precheck-split` took a `cases.md` that nobody froze | b3d1ed7 |
| 6 | A loop in which no case could run left the head of an older pass | b3d1ed7 |
| 7 | A choice that changed in the live loop left the mission waiting for ever; one in a wave changed the list under the running precheck (texts) | b3d1ed7 |
| 8 | `proved_head` did not know the live loop, the frozen list and an open wave | b39a7c2 |
| 9 | A mission with a wave and no UI file, or no pictures, was never proved | b39a7c2 |
| 10 | "Check again" of a check left no start, so the mission could look proved | b39a7c2 |
| 11 | `stack-sync` moved the branch under a live loop (its verdict then failed) and under an open wave | b39a7c2 |
| 12 | A new commit of an awaited mission left the old base run valid, so a new failure could pass as an older defect | b39a7c2 |
| 13 | `stack-restart` kept the head of the live loop, the base run and its commit, the results, the PR text and the accepted points of the old branch | b39a7c2 |
| 14 | After `stack-restart` and a stale spec no new list was possible, because the live run of the old branch was still there | b39a7c2 |
| 15 | Two commands could end one draft. `pr-ready` did not ask if the commit is pushed, and left the PR on a base that is gone | b39a7c2 |
| 16 | The refusal text of `freeze-cases` changed also with all switches off | 8826326 |
| 17 | Finish and Abort in `SKILL.md` did not name the worktree of the base run and the stack | 8826326 |
| 18 | The list of cases was stored at the start of the precheck and of the owner page: a check that failed, or that was started twice, was skipped the next time | bdb6be1 |
| 19 | `precheck-verdict` wrote the result of a replaced worker into the proof table. The same check is now in `base-verdict`, `live-round` and `live-verdict` | bdb6be1 |
| 20 | A fix of an awaited mission that came in together with its merge did not run the older defects again | bdb6be1 |
| 21 | With a dropped loop, a failure that is no older defect any more stayed excused | bdb6be1 |
| 22 | A stop inside `freeze-cases`, `live-remove` or `stack-sync` was not repaired by the same command | bdb6be1 |
| 23 | A wish of the owner in an open wave did not take the proof away | bdb6be1 |
| 24 | `pr-ready`, `wave-accept` and `precheck-worktree` saved an old copy of the mission: a message of that moment was lost | bdb6be1 |
| 25 | `stack-start` moved a branch `stack/<id>` that it did not make; a check worktree with a commit or a branch of its own was used again or removed | bdb6be1 |
| 26 | An awaited mission with `merged` and no `merge_sha` was taken as merged into the base | bdb6be1 |
| 27 | During a fix round of a stacked mission the last wave, which has no end, still said "pass" | 0eab2a6 |
| 28 | The three texts named different orders after a restart; a fix round whose builder died was lost | d9d2124 |
| 29 | `stack-sync` was asked for while a new spec or plan was not committed; a stopped worker was not always settled; a stop before L3 after a wrong case was not visible (texts) | d9d2124 |
| 30 | The line of the risk answer was lost at the hold | d9d2124 |
| 31 | Two moves of the stack without a base run between them: the base run never ended | a31da3d |
| 32 | A base run counted for a newer commit than the one that it ran on | a31da3d |
| 33 | Without a wave the result of a replaced precheck was taken | a31da3d |
| 34 | A UI check whose file left the change kept the mission unproved | a31da3d |
| 35 | The risk card, and "merge when you like" for risk Low, asked no script if the head is proved | a31da3d |
| 36 | The restart rule gave the builder a fix request of the old branch after `stack-restart`, and took a mission before its build for a failed one (texts; one rule in place of three copies) | e0bb906 |
| 37 | A case with a new text after two moves of the stack got "again" from each base run | 227bca2 |
| 38 | The risk gate refused the fast lane, and a mission whose UI check was only started | 227bca2 |
| 39 | It took a "skipped" UI check of an older round, a "skipped" page of a mission that had left the fast lane, and a pull request that was still a draft | 227bca2 |
| 40 | `stack-pr --ready` asked for an owner page that had failed, so the draft never ended | 227bca2 |
| 41 | Nothing cleared `pr_closed` when a pull request was open again (texts) | 0086156 |
| 42 | A pull request that was closed and is open again left the card of each mission that waits for it, and a later real close gave no card. One command now: `state.py pr-reopened` | 009f8a0 |
| 43 | A stop between "back to build" and the start of its builder took the end of the last builder for the end of this round (text) | dd0459b |
| 44 | An owner page that failed on older code excused the page of newer code | 14a8306 |
| 45 | A base result of the older stack counted for a case with a new text and an old row | 14a8306 |

Points that held already and got only a test: the base run of a stacked child starts on the stack; a late verdict of an old wave writes nothing; no worktree has the name of the branch.

## Limits

- The texts of the coordinator were walked by reading. The scripts are tested; no real mission has run with the switches on.
- A failure of an awaited mission that its fix repaired is looked at again only after `stack-sync` brought the fix in. Until then it is an older defect of the child.
- After `stack-restart` the minutes of all base runs still count together (120 for a mission). When they are used up, the new branch gets no base run, and a failure has no older defect as its reason.
