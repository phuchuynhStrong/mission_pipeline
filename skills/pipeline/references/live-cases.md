# Live cases before the build (`flow.live_cases`)

Read this file only for a mission whose `flow.live_cases` is true. It adds steps to the Loop of `SKILL.md`; what it does not name stays as
it is there. The role texts are in `roles.md` (case_writer, prover, implementer_live, "live cases: added blocks").

What it does: a worker that never sees the spec writes the test cases beside the planner. The cases are frozen. A second worker
runs them on the old code, beside the build. The last builder runs them on the new code and repairs the app until they pass. The
precheck walks the same cases as the proof.

You never open `cases.md`, `names.md`, a result file or `case-wrong.md`. Every step below is decided by an exit code, or by the first word
of a printed line or of a `worker_done` body. `mission_ops.py` below = `python3 -I ${CLAUDE_PLUGIN_ROOT}/scripts/mission_ops.py`.

## Commands

```text
python3 -I ${CLAUDE_PLUGIN_ROOT}/scripts/mission_ops.py live-config                      # the app, its logins, its driver; exit 3 = none
python3 -I ${CLAUDE_PLUGIN_ROOT}/scripts/mission_ops.py live-config --repo <repo-basename> --app <folder> --shared <folder> --role <login> --role <login> --driver <path> [--prover-minutes 45] [--writer-minutes 20]   # only on the user's words; replaces the whole config; --shared can also name one file, for example a lock file
python3 -I ${CLAUDE_PLUGIN_ROOT}/scripts/mission_ops.py live-needed <slug> <id>          # exit 0 "yes: ...", 4 "no: <why>"
python3 -I ${CLAUDE_PLUGIN_ROOT}/scripts/mission_ops.py live-names <slug> <id>           # "## Names" of the spec -> <files>/names.md
python3 -I ${CLAUDE_PLUGIN_ROOT}/scripts/mission_ops.py gate <slug> <id> cases           # exit 0 pass, 1 "fail <n> <path>"
python3 -I ${CLAUDE_PLUGIN_ROOT}/scripts/mission_ops.py freeze-cases <slug> <id>         # stores the hash and a copy of cases.md; --check: exit 0 the frozen file, 5 changed; --restore: puts the frozen text back
python3 -I ${CLAUDE_PLUGIN_ROOT}/scripts/mission_ops.py base-worktree <slug> <id>        # -> {"path","warnings"}: the old code, detached; --remove at the end: removed: / kept: <path> (<why>); exit 5 = one was kept
python3 -I ${CLAUDE_PLUGIN_ROOT}/scripts/mission_ops.py base-needed <slug> <id>          # exit 0 "run: <ids>", 4 "skip"; --again: also the ones that could not run
python3 -I ${CLAUDE_PLUGIN_ROOT}/scripts/mission_ops.py base-verdict <slug> <id> --from <result file> --dispatch <its dispatchId>   # exit 0 ok, 3 refused (also: that prover was replaced), 5 "rewrite: <ids>", 6 "bench: <ids>", 7 "again: <ids>"; --timeout: the prover was stopped at its limit
python3 -I ${CLAUDE_PLUGIN_ROOT}/scripts/mission_ops.py live-watch <slug> <id> --role <prover|writer> --dispatch <dispatchId>   # background: exit 0 it ended, 2 "TIMEOUT: ..."
python3 -I ${CLAUDE_PLUGIN_ROOT}/scripts/mission_ops.py live-drop <slug> <id> --why '<why>'   # go on without the loop: exit 0 nothing was frozen, 5 "kept: ...": the cases stay
python3 -I ${CLAUDE_PLUGIN_ROOT}/scripts/mission_ops.py live-note <slug> <id> --line '<line>'   # one line for the list of what was not checked; it stays there
python3 -I ${CLAUDE_PLUGIN_ROOT}/scripts/mission_ops.py live-reset <slug> <id>           # before a second list (the spec ran again); exit 3: the prover still runs, or a live run used the list
python3 -I ${CLAUDE_PLUGIN_ROOT}/scripts/mission_ops.py live-remove <slug> <id> --case <VC-n>   # only on the owner's word: exit 0 removed and frozen again, 5 it was the only case
python3 -I ${CLAUDE_PLUGIN_ROOT}/scripts/mission_ops.py live-start <slug> <id>           # before each start of the loop: exit 0 "run all" | "run changed: <path>", 4 "skip", 5 "stop"
python3 -I ${CLAUDE_PLUGIN_ROOT}/scripts/mission_ops.py live-verdict <slug> <id> --dispatch <its dispatchId>   # after "LIVE:": exit 3 that builder was replaced, 0 "done: ...", 6 "bench", 5 "stop: ..."
python3 -I ${CLAUDE_PLUGIN_ROOT}/scripts/mission_ops.py live-wrong <slug> <id> --case <VC-n> --why '<why>' --dispatch <its dispatchId>   # exit 0 the case writer decides, 5 "owner: ..."
python3 -I ${CLAUDE_PLUGIN_ROOT}/scripts/mission_ops.py proof-table <slug> <id>          # -> <files>/proof-table.html
```

Exit 5 with the line `stop: cases.md changed after it was frozen`, from any of them → "The file changed" (below).

## State fields

| Field | Values |
|---|---|
| `stages.preflight.status` | `skipped` (no live cases), `active` (writer or prover at work), `done` |
| `stages.preflight.writer` | the task that the case writer has now: `first`, `choices`, `rewrite`, `wrong`; `done` = the cases are frozen |
| `stages.preflight.named` | the ids of the task `rewrite` or `wrong`, else empty. The gate and the freeze read it: no other case may change |
| `stages.preflight.timed_out` | written by `base-verdict --timeout` (the time limit, or a base run that failed two times), or by `base-needed` when the provers of the mission used 120 minutes together: no base run comes after it |
| `stages.preflight.writer_try` | `1`, or `2` after the form had errors |
| `stages.preflight.prover` | ``, `active`, `done`; `prover_try` as above |
| `stages.preflight.rewrite` | `asked`, then `done`: the one chance of the base run is used |
| `stages.preflight.choices` | the line of a changed early choice that the case writer has not got yet, else null |
| `stages.preflight.path` | `<files>/base-run.json` |
| `stages.build.live` | `` not yet, `active`, `done`, `failed`, `skipped` (no loop; the frozen cases can still count, see "drop") |

Every start below is one `worker-start` with `--run <shared>`, the flags of `state.py role get <role> --mission <slug> <id>`, `dispatches+=` and
a lane, as for every worker. Lane names: `cases <task>`, `base run`, `live loop`. The state fields go in the same `set` as `dispatches+=`.
On each `worker_done`: `settled+=`, release, then the step. An `escalation` with `stopReason` from one of these three workers (it stopped with no
`worker_done`): `lane … end --outcome failed`, `settled+=`, release, and the row `failed` of L2, L3 or L4. It is no stop for the owner here.

**Drop** = `live-drop --why '<why>'`; it writes the state itself. Never set `stages.build.live=skipped` by hand.
- Exit 0 (nothing was frozen yet): the mission has the flow of `SKILL.md`, without the added blocks. No card, no notice.
- Exit 5 (`kept: …`): there is no loop any more, but the frozen cases stay for the precheck, the owner page and the risk gate, with their last result;
  a failed case stays failed until the precheck passes it. A notice with the line. The precheck and owner page parts of L7 still apply.

After either: all tasks are done and no worker of the mission runs → step 7 in the same step.

**The time limit.** Right after each start of a case writer or a prover, arm `live-watch` in the background with its dispatchId (also at Binding, for one
that still runs: the time counts from the start of its lane). Exit 0 → nothing. Exit 2 → `worker-stop`, `worker-abandon` when that fails, `lane … end --outcome failed`,
`settled+=` (a late `worker_done` then does nothing), a notice with the line, and then:
- case writer → L2 as if it had sent `CASES:`, but with `gate <slug> <id> cases --timeout`: a whole new file counts, a file that did not change is exit 1.
  After it, start the same task again, not `errors`.
- prover → `base-verdict --from <files>/base-part.json --timeout --dispatch <dispatchId>`, `stages.preflight.prover=done stages.preflight.path=<files>/base-run.json stages.preflight.status=done`. The word is `ok` or
  `bench`, never `rewrite`: L3 point 3. No build of this mission waits for a base run again: `base-needed` says `skip` from now on.

The lane of a prover always starts with `--role prover --name 'base run'`: the 120 minutes of all base runs of a mission are counted from these lanes, so a
restart changes nothing. `live-watch` ends earlier when less than 45 of them are left.

## L1. Start, beside the planner

- In step 3, the text of the senior gets the block "added to senior".
- In the same step as the spec's `worker_done`, after step 3b and before step 4 (not in `mode=plan`): `live-needed`. Exit 4 → drop with the
  printed reason, step 4. Exit 0 → `live-names`; exit 3 → drop. Then start **case_writer** with `--worktree path:<repo>`:
  `{task}`=`first`, `{names_path}`=`<files>/names.md`, `{choices_path}`=`<files>/early-choices.json` (empty after a brainstorm),
  `{cases_path}`=`<files>/cases.md`, `{limit}`=24 (6 when `risk_tier=fast`), `{task_file}` and `{owner_choices}` empty.
  `stages.preflight.status=active stages.preflight.writer=first stages.preflight.named="" stages.preflight.writer_try=1`. Never give it the path of the spec or the plan.
- Go on with step 4 at once. Nothing in steps 4 to 6 waits for the cases: not the queue of an epic, not the worktree, not a build task.
- The spec ran again (E5, before the build) → first stop a prover or a case writer that still runs: `worker-stop`, `lane … end --outcome failed`, `settled+=`,
  `stages.preflight.prover=done`. Then `live-reset`: it deletes the old list and the old part file. Then L1 again with `{task}`=`first`. Only here, before a live run,
  may a new list take the place of the frozen one. Never `freeze-cases --restore` between `live-reset` and the next freeze.

## L2. The case writer is done

`CASES: <n>` → `gate <slug> <id> cases`:
- exit 0 → `freeze-cases`, `stages.preflight.writer=done stages.preflight.named=""` (and `stages.preflight.rewrite=done` when the task was `rewrite`), then L3.
- exit 1 and `writer_try` is 1 → start it again with `{task}`=`errors`, `{task_file}`=`<files>/gate-cases.md`, `writer_try=2`; `writer` and `named` keep their words.
  The gate also refuses a second list that lost a case, or that changed one which the task did not name.
- exit 1 for the second time, or exit 3 → drop with the line. A `failed` outcome counts as exit 1, with the same task as before.

`STAYS: <id>` (task `wrong` only) → `stages.preflight.writer=done stages.preflight.named="" stages.preflight.status=done`, then L4 with `{decisions}` = `<id> stays as it is; the reason is in <files>/case-wrong.md`.

`stages.preflight.choices` is set and the writer is `done` → L5 now, in place of L3.

## L3. Base run, beside the build

The code before the change is the commit where the mission's own work starts: `{base_ref}`, so for a stacked mission the stack with the awaited missions in it. A merge of the base
never moves it. A new commit of an awaited mission does (`stack-sync` prints `base run again: <ids>`): every case before the first live run, after it only the cases that
"failed before". The line comes again until this base run is over. Then this step runs for them, and L4 after it. The loop was dropped → no L4:
`gate-needed` runs the precheck and the owner page again when one of these cases had failed before (with a wave: W1 after this base run).

Run this step when the cases are frozen (`writer=done`), step 5 is over (the worktree has its commit with the spec) and no prover runs. So:
at the end of L2 and at the end of step 5; the later of the two starts it. It never holds up a build task.

1. `base-needed`: exit 4 → `base-verdict` with no `--from` and point 3. Exit 0 → point 2.
2. `base-worktree` → `{base_worktree}` = `path`. Tell the user each line of `warnings` with a notice; they mean the same as for `precheck-worktree` in `wave.md`, W3, and the list
   of git-ignored files to copy (`check-worktree-config`) is the same one. Start **prover** with `--worktree path:<repo>`, `{run_ids}` = the ids that `base-needed` printed,
   `{result_path}`=`<files>/base-part.json`, `stages.preflight.status=active stages.preflight.prover=active stages.preflight.prover_try=1`. `base-worktree` fails → a notice, then `base-verdict --timeout`,
   and as `bench`.
3. On `BASE:` → `base-verdict --from <files>/base-part.json --dispatch <dispatchId>` (exit 3 with `was replaced` → release that worker, nothing more), `stages.preflight.prover=done stages.preflight.path=<files>/base-run.json`. The first word:
   - `ok` → `stages.preflight.status=done events+="base run: <line>"`.
   - `rewrite` → **case_writer** with `{task}`=`rewrite <ids>`, `writer=rewrite named='<ids>' writer_try=1 rewrite=asked`; then L2, and L3 runs only the new texts.
     These are the cases whose `base:` line is not what the old code shows, in both directions. It comes back one time only: with `rewrite=done` the
     script never prints this word again, and a case that the writer kept is "failed before" (it does not block, and the owner sees it).
   - `bench` → `stages.preflight.status=done` and the bench card (below). The build goes on.
   - exit 3 (the result cannot be read, or that prover got another list), or a `failed` outcome: `prover_try` is 1 → start it again, `prover_try=2`; the second time →
     `base-verdict --from <files>/base-part.json --timeout --dispatch <dispatchId>`, and as `bench`.
   - `again` (exit 7: these cases ran on an older commit than the one that the mission is built on now) → `stages.preflight.prover=""`, then point 1: only they run again.

**The bench card** (one for each mission; not a stop: no `attention`, no wait, and the advisor does not get it):
`state.py escalate <slug> <id> --station bench --question 'The test setup is broken: <line>. The build goes on.' --option 'I repaired it, run again'
--option 'Go on without' --detail <files>/base-gaps.md`, then `events+="bench card <item id>"` (not `inbox item`).
His answer (an `Inbox …` ask with `station bench`). Guard: act when the mission is open, has the event `bench card <item id>` and no event `bench
answered <item id>`; add that event in the same step. "Go on without" → nothing more. "I repaired it" or other text:
- `stages.build.live` is empty and no prover runs → `base-needed --again`, then point 2 with `{setup_note}` = his text. `stages.preflight.status=active` until it ends.
- the loop is active or later, or `stages.preflight.timed_out` is set → no base run: the loop and the precheck run every case themselves. Reply that.

## L4. Live loop

Run this step when `done == tasks`, `choices_pending` and `stages.preflight.choices` are empty, `writer=done`, `stages.preflight.status=done`, and no worker of the
mission runs in the worktree. `choices_pending` is set and no worker of the mission runs → step 3b now (Back to build, gate `early_choices`; L5 takes the line, L7 says how the
loop starts again): nothing else would bring you back. Any other one is missing → `note="build done; waits for the <cases|base run>"` and end the turn: the `worker_done` that you
wait for, or its time limit, brings you back here. It stands before step 7. With `flow.wave` on, W1 of `wave.md` takes
the place of step 7 here and in every line below that says step 7. `stages.build.status=done` stays as step 6 set it.

1. `live-needed` (it now reads the diff): exit 4 → drop (the frozen cases stay), step 7.
2. `live-start`: exit 4 → `stages.build.live=done`, step 7. Exit 0 → start **implementer_live** with `--worktree name:<id>`: `{run_rule}` = `all` or `changed` (the
   second word), `{changed_path}` = the printed path or empty, `{base_run_path}`=`<files>/base-run.json`, `{result_path}`=`<files>/live-part.json`,
   `{decisions}` or empty. `stages.build.live=active note="live loop"`, end the turn.
3. On its `worker_done`, the first word:
   - `LIVE:` → `live-verdict --dispatch <dispatchId>` (exit 3 with `was replaced` → release that worker, nothing more), before any `stack-sync` (it asks for results on the last commit). Exit 0 → `stages.build.live=done events+="live loop: <line>"`, step 7. Exit 6 → the same, and the bench card when the mission has
     none yet (`--detail <files>/not-checked.md`). Exit 5 → as `STOP:` with the printed line.
   - `CASE_WRONG: <id> — <why>` → L6.
   - `STOP:`, or `failed` with no such word → `stages.build.live=failed` and the stop of step 6 for a failed implementer (station `implementer_failed`, the
     line in the question). "Retry task" or his text → point 1 again with `{decisions}` = his text: `live-start` begins a new count.

The limits are in the script (the same case fails after 3 fixes, 5 rounds, or 3 times no complete run on a commit with no fewer open cases): never start a loop again on your own after `STOP:`.

## L5. A changed early choice

Step 3b stays as it is. In each `set` there that clears `choices_pending` (the planner runs once more, or Back to build), also
`stages.preflight.choices='<the line>'`, unless `stages.build.live=skipped`. Skipped, but cases are frozen (`cases_hash` is set) → `live-note --line '<the line>: no case checks this answer'`: the owner sees
it at the risk gate, and the precheck stops on a case that still says the old answer. When `stages.preflight.choices` is set and no case writer and no prover runs (after that
planner's `worker_done`, at the end of L2 or of L3, else at once; a file that changes under a running prover spoils its result) and no wave has an open check (`wave.end` is empty:
wait for W7 point 2, because its precheck walks the frozen list): `freeze-cases --check` (exit 5 → "The file
changed" first), `live-names`, then **case_writer** with `{task}`=`choices`, `{owner_choices}`=`<files>/owner-choices.md`,
`writer=choices named="" writer_try=1 stages.preflight.status=active stages.preflight.choices=null`. Then L2 and L3: only the changed cases run on the old code.

## L6. A case that the builder calls wrong

`live-wrong --case <id> --why '<why>' --dispatch <dispatchId of that builder>`. `stages.build.live` stays `active`, so the loop keeps its count.
- Exit 0 → **case_writer** with `{task}`=`wrong <id>`, `{task_file}`=`<files>/case-wrong.md`, `writer=wrong named=<id> writer_try=1 stages.preflight.status=active` (so a restart after the freeze finds L3). `CASES:` → L2, L3 (this case only), L4.
  `STAYS:` → L2.
- Exit 5 with `owner:` → one card with both readings: `attention.reason="case <id>: builder and case writer disagree"`, `state.py escalate <slug> <id>
  --station escalation --question 'Case <id>: the builder says it is wrong: <why>. Who is right?' --option 'The case is right' --option 'The case is wrong'
  --option 'Remove the case' --option 'Abort mission' --detail <files>/case-wrong.md`, `events+="inbox item <item id>"`. His word: "The case is right" → L4 with `{decisions}` = his word and the id.
  "The case is wrong" or other text → save it as `owner-choices.md` when there is none, else add it (`state.py file append`), then **case_writer** with
  `{task}`=`wrong <id>`, `{task_file}` and that `{owner_choices}`, the same fields; go on as for exit 0.
  "Remove the case" → `live-remove --case <id>`: a script cuts it out, freezes the rest and writes the event; no worker does it. Exit 0 → L4. Exit 5 (no case is left) →
  step 7. The table shows it as "Removed by the owner". "Abort mission" → step 10.

## L7. After the loop

- **Fix round (8c, or W7 of `wave.md`)**, for each gate: in step 2 of 8c also `stages.build.live=""`, unless it is `skipped`. On `succeeded` of the fix round → L4 before step 7. The
  script says which cases: all when logic changed, else the cases of the changed screens, or none.
- **Precheck (8b.1):** its text gets the block "added to precheck", `{cases_path}`=`<files>/cases.md`. `precheck-verdict` is the same command: it checks the frozen file.
  A live failure that is newer than a pass of the precheck wins. A case that failed before AND after the change is on that list too, so the risk gate counts it.
  A case with no row is on the list of what was not checked; a case that failed in the last live run and has no newer result is still a `stop`. Its worktree can be
  another folder than the one of the mission: the cases and the result files are in `<files>`, so nothing here depends on it.
- **A list that changed** (an answer, a wrong case): `gate-needed` runs the precheck (the cases with a new text) and the owner page again, also when no file of the app changed.
- **Owner page (8b.2):** its text gets the block "added to owner page". Fast lane (no page) → `proof-table`, and its path goes in the notice and the note.
- **Clean up** at Finish (before its step 3) and at Abort (last): `base-worktree --remove`. Exit 5 (`kept: <path>`) → a notice with the path: the user looks at it. It never blocks.
  Never `--force`, never delete it yourself. Exit 3 = a prover still runs. Finish: wait for its `worker_done`. Abort: run it after `state.py abort`, which ends the lanes of the stopped workers.

## The file changed

Nobody may change `cases.md` after the freeze, only the case writer in L2. The script keeps its own copy of the frozen text, so nothing is written again:
`freeze-cases --restore`, a notice that the file was changed, and then the command that found it once more. The old results stay valid, because the text is the
frozen one. A change for the second time → the stop of L4 (station `escalation` when no builder ran yet) with that line. From `live-round` the builder ends with `STOP:`:
restore, then L4 point 2 one time; `stages.build.live` stays `active`, so the loop keeps its count. `--restore` exit 3 (the copy is not the frozen list) → that stop too.

## Restart

**The order is the same in `wave.md`, `live-cases.md` and `stack.md`: first the build, then the live loop, then the wave.**

`stages.build.status` is not `done` → a build or a fix round runs: look only at its builder (`worker-show`). It still runs → wait. It ended with a `worker_done` → that step.
It ended with nothing → `lane … end --outcome failed`, `settled+=`, and the same request again, never a new one: `<files>/fix-request-<n>.md`, `n` from the newest event
`back to build: … #<n>`, as point 3 of step 8c, with no `gate-block` and no `wave-fix`. No such event → the rule of step 6 for a failed implementer.

The build is done, or its first tasks still run and only the writer or the prover is in question: at Binding, for each open mission with `flow.live_cases` whose `stages.build.live` is not `done` or `skipped`, or whose `stages.preflight.status` is `active`: `worker-show` on its last dispatch without `settled`.
Still running → arm `live-watch` for a writer or a prover, and wait. Ended with a `worker_done` → take the step of that role. Ended with none → `lane … end --outcome failed`, `settled+=`, then the first row below that fits.

The same table is the way on after `stack-restart` (`stack.md`), when E5 is over.

| State | Do |
|---|---|
| `attention` set (a card is open) | wait for the answer; start nothing |
| spec done, `preflight.status=skipped`, `build.live` empty | L1 |
| `writer` is not `done` | `first`: `gate … cases`, exit 0 → L2. Any other task, or another exit → start the same task again, with the ids in `stages.preflight.named` |
| `preflight.choices` set | L5 |
| `writer=done`, `prover` not `active`, `preflight.status=active` | L3 |
| `prover=active` | `base-verdict --from <files>/base-part.json --dispatch <its dispatchId>`, then L3 point 1: only the cases with no result run |
| `preflight.status=done`, `build.status=done`, `done == tasks`, `build.live` empty | L4 |
| `writer=done`, `build.live=active` | `live-verdict --dispatch <dispatchId of its builder>`: exit 0 → L4 point 3; else L4 point 2, the count goes on |
| `build.live=failed` | the open card of the stop; none → write it again |

Each command can run two times: a second run gives the same answer and counts nothing twice.
