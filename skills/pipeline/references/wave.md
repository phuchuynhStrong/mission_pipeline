# One wave of checks (`flow.wave`)

Read this file when `flow.wave` of the mission is true. It replaces step 7, the opening of the PR and the Greptile wait of
step 8, and points 1 and 1c of step 8b. All other text of `SKILL.md` stays valid: roles, lanes, `dispatches+=` and
`settled+=`, notices, the conflict check, the merge watcher, the owner page, the risk gate, step 8c, Finish.

The idea: review, UI check from the code, Greptile and precheck start together on one commit, and the UI/UX review on the
pictures follows the precheck. You store each verdict and **act only when all have ended**: one card, or one fix round, or go on.

```text
python3 -I ${CLAUDE_PLUGIN_ROOT}/scripts/mission_ops.py wave-start <slug> <id>        # -> {"head","open","run","skipped","running"}; exit 3 = refused
python3 -I ${CLAUDE_PLUGIN_ROOT}/scripts/mission_ops.py wave-store <slug> <id> --gate <gate> --verdict <word> --dispatch <dispatchId> [--report <path>] [--line '<line>'] [--json <json>]
python3 -I ${CLAUDE_PLUGIN_ROOT}/scripts/mission_ops.py wave-store <slug> <id> --gate greptile --verdict <none|unknown> --head <sha>
python3 -I ${CLAUDE_PLUGIN_ROOT}/scripts/mission_ops.py wave-store <slug> <id> --gate <user_review|early_choices> --verdict fix --line '<line>' --user-text '<his words>'
python3 -I ${CLAUDE_PLUGIN_ROOT}/scripts/mission_ops.py wave-result <slug> <id>       # the same line again; changes nothing
python3 -I ${CLAUDE_PLUGIN_ROOT}/scripts/mission_ops.py wave-fix <slug> <id> [--user-text '<his words>']   # one fix request for all reports -> {"round","path","gates"}
python3 -I ${CLAUDE_PLUGIN_ROOT}/scripts/mission_ops.py wave-accept <slug> <id>
python3 -I ${CLAUDE_PLUGIN_ROOT}/scripts/mission_ops.py wave-again <slug> <id> --gate <gate>
python3 -I ${CLAUDE_PLUGIN_ROOT}/scripts/mission_ops.py wave-end <slug> <id> --reason <merged|closed|aborted>
# background (`run_in_background: true`)
python3 -I ${CLAUDE_PLUGIN_ROOT}/scripts/mission_ops.py wave-greptile <slug> <id>     # last line: wrote|none|unknown <sha>; exit 0, 4, 6; any other exit = unknown
python3 -I ${CLAUDE_PLUGIN_ROOT}/scripts/mission_ops.py wave-watch <slug> <id>        # exit 0 = no check is open, 5 = "late: <gate>"
# the PR
python3 -I ${CLAUDE_PLUGIN_ROOT}/scripts/mission_ops.py pr-create <slug> <id> --draft --scope <scope>
python3 -I ${CLAUDE_PLUGIN_ROOT}/scripts/mission_ops.py pr-text <slug> <id> --scope <scope>
python3 -I ${CLAUDE_PLUGIN_ROOT}/scripts/mission_ops.py pr-ready <slug> <id>
# the worktree of a precheck worker, and one precheck on several devices
python3 -I ${CLAUDE_PLUGIN_ROOT}/scripts/mission_ops.py precheck-worktree <slug> <id> [--part <k>]   # -> {"path","fixes_path","warnings"}
python3 -I ${CLAUDE_PLUGIN_ROOT}/scripts/mission_ops.py precheck-worktree-remove <slug> <id>         # removed: / kept: <path> (<why>); exit 5 = one was kept
python3 -I ${CLAUDE_PLUGIN_ROOT}/scripts/mission_ops.py precheck-split <slug> <id>                       # the frozen cases over the devices; exit 5 = cases.md changed after it was frozen (live-cases.md)
python3 -I ${CLAUDE_PLUGIN_ROOT}/scripts/mission_ops.py precheck-part <slug> <id> --part <k> --json <json> --dispatch <dispatchId>
python3 -I ${CLAUDE_PLUGIN_ROOT}/scripts/mission_ops.py precheck-part <slug> <id> --part <k> --missing '<why>'
# defaults for all missions; change them only on the user's word
python3 -I ${CLAUDE_PLUGIN_ROOT}/scripts/mission_ops.py wave-config [draft_pr=on|off] [live_devices=<n>]
python3 -I ${CLAUDE_PLUGIN_ROOT}/scripts/mission_ops.py check-worktree-config [--copy '<glob>']... [--clear]   # git-ignored files that a build needs; --copy sets the whole list
```

The gates are `review`, `ui_code`, `greptile`, `precheck` and `ui_review`. The state is the field `wave`; only these commands write it.
**Run commands that write the state of one mission one after the other, never two in one response:** `state.py set` takes no lock.

## The result line

`wave-store`, `wave-result`, `wave-accept` and `wave-again` print one word and one line. Act on the word, never on a verdict alone:

| Word | Exit | Do |
|---|---|---|
| `wait: <gates>` | 4 | `(no worker: start it)` → start that check now (W2). `(all parts are done: store the joined result)` → `precheck-split` prints its path as `joined`: W4. `(late)` → W5. Else end the turn |
| `again: <gate>: <line>` | 9 | the same check runs once more, now: W4 |
| `card: <station> \| <page> \| <question>` | 5 | W6 |
| `fix: <lines>` | 6 | W7. No stop, no card |
| `pass: ...` | 0 | W8 |
| `old: ...` | 7 | all passed, but the branch has a newer commit → W1 |
| `not stored: ...` | 10 | the verdict is for an older commit or a wave that is over: release that worker, nothing more |
| `ended: <why>` | 8 | this wave was handled already. Do nothing |

Exit 3 = refused, with the reason: nothing was written. `a fix round runs` → wait for its builder (Restart, point 1). Else a notice, then `wave-result`.

## W1. Start

When: `stages.build.status=done` and all tasks are done, and with `flow.live_cases` also `stages.build.live` = `done` or `skipped`. Also after
each fix round (W7) and on `old`.

1. The mission has a `stack` → `stack-sync` first (`stack.md`, The point). `choices_pending` set → step 3b (Back to build, gate `early_choices`). `base-check`: exit 5 → Back to build with gate `conflict`.
   The early choices card is still open → close it, as in step 7.
2. `mission_ops.py diff-check <slug> <id>`: `{diff_check_path}` for the reviewer.
3. `mission_ops.py push <slug> <id>`.
4. No `stages.pr.number` yet → `pr-create --draft --scope <scope>`. The reviewer has not written the PR text, so the PR opens with a
   title and one line. Then `state.py set <slug> <id> stage=pr stages.pr.status=active stages.pr.number=<n> stages.pr.url=<url>
   events+="PR #<n> open"`, and arm the merge watcher (`merge-watch`). Non-zero exit = no PR: tell the user the error, wait for their word.
   The command writes `stages.pr.draft` itself: do not set it.
5. `wave-start`. It runs `gate-needed` for each check: do not run it yourself. For each check in `skipped`: `events+="<gate> not run again:
   <why>"`. `open` is empty → `wave-result` prints `pass`: W8.
6. `running` is true (you were here before) → `wave-result`, and start only what it marks `(no worker: start it)`. Else start every check in
   `open` in one step (W2), except `ui_review` while `precheck` is in `open`. Arm `wave-watch` in the background.
   `state.py set <slug> <id> stage=pr stages.pr.status=active note="checks: <open gates>" events+="wave on <first 10 of head>: <open gates>"`. End the turn.

## W2. Start one check

The lane tells which wave a worker belongs to. **No lane → its verdict is not stored.** So `lane start` always comes right after the receipt.

| Gate | Role in `roles.md` | Lane (`--role`, `--name`) | Also |
|---|---|---|---|
| `review` | reviewer | `review`, `r<n>` | n = `stages.review.rounds` + 1; `stages.review.status=active stages.review.rounds=<n>`; report `review.md`, then `review-<n>.md`; `{previous_reports}` = all earlier reports and fix requests |
| `ui_code` | ui reviewer | `ui`, `code r<n>` | `{report_path}` empty; `{ui_review_path}` = `<files>/ui-review-<n>.md`, a new n for each run |
| `greptile` | none at first | none | `wave-greptile` in the background. Exit 0 → greptile reviewer, lane `greptile`, `PR <n>` |
| `precheck` | precheck | `precheck`, `gate` | `precheck-pick` first, then W3 (its own worktree); `{changed_path}` = the file in the `run changed` line and `{last_report}` = `stages.precheck.path`, else both empty; `stages.precheck.status=active` |
| `ui_review` | ui reviewer | `ui`, `review r<n>` | `{report_path}` = `stages.precheck.path`; `stages.ui_review.status=active` |

`{ui_files}` = the files of `mission_ops.py ui-changed`. The two UI checks never share a report file. Their `{previous_reports}` = all earlier UI reviews and
fix requests, and `<files>/accepted.md` when it exists: what the user accepted, and on which commit, so that he is not asked twice.
The report is a `precheck-joined.json` → add to the spec of the UI reviewer, the ticket post and the owner page: "The precheck ran in parts. Each
case names in `runFolder` the folder of its report; its image paths start from there. `precheck-joined.md` beside it is the overview."

## W3. The precheck: its own worktree, one or more devices

**Each precheck worker has its own detached worktree on the head of the wave, also when there is only one.** The review and the UI check from the
code stay in the mission's worktree, so no check changes the files of another.

1. `precheck-pick`, then `precheck-split`. `{"parts": []}` → one worker. Else one worker for each part.
2. For each worker `precheck-worktree [--part <k>]`. In its spec `{worktree_path}` = `path` and `{fixes_path}` = `fixes_path`. The same command again
   (after a restart) prints the same worktree. Tell the user each line of `warnings` with a notice: `not copied` = a file of the list was left out, with the
   reason; `the copy list is empty` comes one time for a mission; `kept, <why>` = an older worktree has work in it (not clean, on a branch, on a commit of its own), or somebody else made it. It stays, and this precheck uses another one.
   Exit 3 → a notice with the reason. An older precheck worker still runs → stop it as in W5, then again. Any other reason → store `--verdict failed` with `--head`.
3. Start it as in step 8b, still with `--worktree name:<id>`, and add to its spec (every worker, also each of the parts 1 to n):

> Your terminal opens in another worktree of this repo. Work only in {worktree_path}: it is yours alone, detached on the commit to check. It can be fresh:
> get the packages and generate the missing code first, also when generated files are there.
> The worktree has no branch, so the tool can not find the base by itself: pass `--base {base_ref}` to each worktree command of the method that
> reads the change (autogate: `autogate-worktrees`, actions snapshot and make; wb-ai-check: `worktrees`, snapshot and make). Do not ask for the base.
> A build stops because a git-ignored file is missing: do not copy or read it from another worktree. Finish with `BLOCKED` and the name of the file.

**The copy list** (`check-worktree-config`) names git-ignored files that a build needs, for example env files. A file that git does not ignore in the new
worktree too is never copied. The list is empty by default. Set it only
on the user's words. Never open or print these files: they can hold secrets.

**Clean up** at Finish (before its step 3) and at Abort (last): `precheck-worktree-remove`. Between two waves they stay, so the next
build is faster. Exit 5 (`kept: <path>`) → a notice with the path and end the step: the user looks at it. Never `--force`, never delete it yourself.
Exit 3 = a precheck still runs. Finish: wait for its `worker_done`. Abort: run it after `state.py abort`, which ends the lanes of the stopped workers.

**Several devices.** `live_devices` is 1 by default. A higher value is only for a precheck tool that builds the app one time and installs it on several
devices: two builds of the same app at the same time on one Mac are not proved. Keep it at 1 until a real run shows more. For each part: lane
`precheck`, `part <k>`, and add to its spec:

> Part <k> of <n>. Other workers walk the other cases now, on other devices. Take your own simulator, and never stop, erase or
> release one that you did not start. Walk only these frozen cases: <cases>. They are in <files>/cases.md. Keep the `VC` id of each case in the result JSON.
> Only part 1 runs the unit tests and looks for defects that no case covers.

On the `worker_done` of a part: release it, then `precheck-part --part <k> --json <json> --dispatch <dispatchId>` (`<json>` = `precheck.json`, else
`autogate.json`, in the folder of its report). No JSON, `failed`, or a worker that stopped → `precheck-part --part <k> --missing '<why>'`.
Its cases then count as not run, with this reason. The joined gate is `GREEN` only when every part says `GREEN`. A part says `SKIPPED` → it is the same diff for all: `wave-store ... --verdict skipped` at once.

- `wait: part <k>, ...` (exit 4) → end the turn.
- `joined: <path>` → `<path>` is the JSON **and** the report path of this precheck: go on with W4, "precheck", one time for all parts. No one worker
  made it, so store it with `--head <head of the wave>` in place of `--dispatch`.

## W4. On each worker_done

Release the worker (a `NEEDS_USER` of the reviewer or the Greptile reviewer keeps its terminal), `settled+=`, then store:

- **review, ui_code, ui_review:** `--verdict` = the first word of the body (`APPROVED`, `FIX:`, `NEEDS_USER:`), `--line` = the rest of its first
  line, `--report` = the report path.
- **Greptile reviewer:** `GREPTILE_OK:` or `NEEDS_USER:`, `--line` = the whole first line (the score is read from it), `--report <files>/greptile-review.md`.
- **`wave-greptile` ended:** last line `wrote <sha>` → start the Greptile reviewer. `none <sha>` or `unknown <sha>` → store that word with `--head <sha>`;
  `unknown` also gets a notice. No such last line (any other exit) → store `unknown` with `--head <head of the wave>`, and a notice. It asks GitHub a second time by itself: do not arm it again.
- **precheck:** after `precheck-verdict` did not say exit 10: the A/B metrics and the ticket post of step 8b (1a and 1b). `SKIPPED` → `--verdict skipped`. Any other gate
  word with a JSON → `precheck-verdict --from <json> --dispatch <dispatchId>` (for joined parts `--head <head of the wave>`). Exit 10 (`not stored: ...`) = the worker was replaced or
  the wave is over: it wrote nothing. Release that worker, nothing more: no metrics, no ticket post. Else store its word: `--verdict <go|retry|stop> --line '<its line>' --report <report path>
  --json <json>`. No JSON, no gate word, or `failed` → `--verdict failed`. Then `state.py set ... stages.precheck.gate=<gate word>`:
  the word of the worker (`GREEN`, `RED`, `BLOCKED`; `skipped`; `failed` when there is none), for parts the `gate` of the joined file. Never `go`, `retry` or `stop`.
- **A worker that stopped without a verdict** (an `escalation` with `stopReason`, or `failed` with no verdict word): end its lane with
  `--outcome failed`, `settled+=<dispatchId>`, then `--verdict failed` with its `--dispatch`. The wave replaces the `escalation` card for these workers.

Then do what the result line says. On `again`:

- `again: precheck` (not one live case ran) → `state.py set <slug> <id> stages.precheck.method=""`, `state.py precheck-pick <slug> <id> --method <the
  other method>`, then W2 with `{setup_gap}` = the line. The second `retry` is a card.
- `again: <other gate>` → W2 for this gate (Greptile: only its reviewer). The second `failed` is a card.

## W5. A gate is late

`wave-watch` exit 5, or `(late)` in a `wait` line. A worker that died sends no mail, so without this step the wave waits for ever.
Release its worker (`worker-release`; `worker-stop` then `worker-abandon` when it still runs), end its lane with `--outcome failed`, `settled+=<dispatchId>` (a late `worker_done` then does nothing), and store `--verdict
failed --dispatch <dispatchId> --line 'no result after <n> min'`. No worker is there (Greptile, or one that never started) → `--head <head of the
wave>` (`wave.head`) in place of `--dispatch`. With parts: `precheck-part --missing` for each part that is not done. A stopped precheck can leave a simulator
running: a notice. Then the result line, and arm `wave-watch` again while a check is open.

## W6. One card

`card: <station> | <page> | <question>`. One card for all reports, never two.

1. `state.py set <slug> <id> stages.<stage of the station>.status=waiting_user attention.reason="<question, one line>"`, and
   `attention.terminal=<handle>` when a reviewer waits in its terminal. (`greptile` → stage `pr`; the others have the name of their station.)
2. `state.py escalate <slug> <id> --station <station> --question '<question>' --option 'Fix' --option 'Accept as is' [--option 'Check again']
   --option 'Abort mission' --detail <page>`. `Check again` only when the question names `precheck`, or a check that failed two times.
   The question says `review has no verdict` → leave out `Accept as is`: `wave-accept` refuses it. Then
   `events+="inbox item <item id>"`, tell the user the line and the page, end the turn.
3. His word, in one step: `attention=null`, `stages.<stage>.status=done`, `escalate-close --item <item id>` (not for an Inbox answer), release and
   close the terminals that waited. Then:
   - **Fix**, or other text → W7 with `--user-text` = his words.
   - **Accept as is** → `wave-accept`, then its result line. It accepts only what the card asked. A `FIX` of another check still goes to the
     build, and so does the review: the reviewer writes the PR text only after its own `APPROVED`.
     What he accepted goes into the fix request and into `<files>/accepted.md`.
   - **Check again** → `wave-again --gate <gate>`, then W2 for this gate and `wave-watch` again. Precheck: `{setup_gap}` = his text or the line, `{last_report}` = its last report.
     A finding of the old picture review stays open when the new precheck leaves no pictures.
   - **Abort mission** → `wave-end --reason aborted`, then step 10.

**Autopilot:** the station of this card decides who answers (SKILL.md, Auto-pilot). At `review` the advisor gets the question, the options of point 2 and the page. Act on its high-confidence decision as on his word. Any other station goes to Phuc.

## W7. One fix round

1. The question names `precheck`, and he said fix → `state.py count <slug> <id> fix_precheck`.
2. `wave-fix [--user-text '<his words>']`. It is the `gate-block` of step 8c for all reports: do not run `gate-block` too. A second call after a
   restart prints the same request, so first look if its implementer runs.
3. Points 2 and 3 of step 8c, with the printed `path` and `round`. In `note` and `events`: `back to build: wave (<gates>) #<round>`.
4. On `succeeded`: release it, `stages.build.status=done`; with `flow.live_cases` the live loop runs again before W1 (`stages.build.live=""` in point 3, then L4
   of `live-cases.md`). Then W1.
   A check that passed and that the fix can not change is skipped there. `failed` → the rule of step 6.

## W8. All passed

0. The mission has a `stack` → `stack-sync`. It brought something in → `wave-result` says `old` → W1.
1. `pr-text --scope <scope>`: the title and the text of the reviewer go on the open PR. `written` and `same` (the reviewer made no new text) → go on.
   `kept: title` or `kept: body` (somebody changed that part by hand) → a notice, go on: it stays. The first body ("The checks of this change still run") is always replaced. Non-zero exit → a notice, wait for the user's word.
2. `pr-ready`. `ready` → point 3. `greptile: ...` → Greptile was silent on the draft, and it can write now: W1 point 5. Only Greptile runs then.
   It is silent again → the wave passes, and `pr-ready` prints `ready`. (`stages.pr.greptile_draft` remembers it: the scripts write it, not you.) Tell the user one time, with a notice: `Greptile wrote nothing on a draft;
   wave-config draft_pr=off opens a normal PR`. Exit 3 with `... is not pushed` → `push`, then `pr-ready` again. Any other exit 3 → `wave-result`. Any other exit → GitHub: a notice, wait for the user's word.
3. `state.py set <slug> <id> stage=ready stages.pr.status=done note="ready: all checks passed" events+="wave passed"`.
4. `base-check`, then points 2 and 3 of step 8b: owner page (with its own `gate-needed` and `gate-pass`), `risk-gate` and risk gate. A fix that he asks for there goes
   through step 8c with gate `risk_gate`; after that build → W1.

**The mission has a `stack`** (it is built on missions that are not merged): `pr-ready` refuses, so leave out point 2 and stop before the
risk gate, as `stack.md` says. Greptile that is silent on its draft counts as passed until then, so the mission can be proved. The stack is gone →
W1: only the checks that the merge can change run, and W8 then runs in full. Its `pr-ready` ends the draft: `stack-pr --ready` refuses a mission with a wave. An owner page that
is still valid is skipped, then the risk gate.

## While a wave runs

- **"Request fix", or `choices_pending`:** do not go to 8c while a wave has no end. `wave-store --gate user_review --verdict fix --line 'User requested
  fix' --user-text '<his words>'` (`early_choices`: the line, his text, and `choices_pending=null`; with
  `flow.live_cases` also `stages.preflight.choices='<the line>'`: L5 of `live-cases.md` starts the case writer after W7 point 2, not before). It joins the one fix round. Exit 10 = the wave
  is over → step 8c as written; with `a fix round runs` → step 8c after the `worker_done` of that builder, before the loop and W1. Until then the ask stays `handled open`.
- **MERGED:** `wave-end --reason merged`, close its open card, then the merged path of step 8. A precheck or UI/UX review that runs may finish; its
  verdict is not stored: only release it.
- **CLOSED:** `wave-end --reason closed`, then as step 8. He says go on, and the PR is open again → `state.py pr-reopened <slug> <id>`, with `epic` then E4, arm the merge watcher again, W1.
- **Abort:** `wave-end --reason aborted`, then step 10.
- **Restart (Binding):** the section "Restart" below.

## Restart

For each open mission with a switch on, also without a wave: `live-cases.md` and `stack.md` point here. First the messages of `handled open`: a verdict can wait there.
Then in this order; a point that starts a worker or waits for one does not stop point 2.

**0. A start again comes first.** The field `restart` is there → `stack-restart` (`stack.md`). `stage` is `worktree`, `spec`, `plan` or `recheck` → no build has started: go on with that
step (`recheck` → E5), not with point 1. Then point 2.

**1. The build.** `stages.build.status` is `active` → a build or a fix round runs. Look at its builder (`worker-show`):
- `attention` is set → its card is open: wait for the answer, start no builder.
- The newest event `back to build: … #<n>` (one that counts, see below) is newer than the start of the last builder's lane → this round has no builder yet, whatever the last one said:
  start it with that request, `<files>/fix-request-<n>.md`, as below.
- It still runs → wait. It ended with a `worker_done` → take that step (step 6, point 4 of W7, or 8c).
- It ended with nothing → `lane … end --outcome failed`, `settled+=`. Then the newest event `back to build: … #<n>` decides, but only when it is newer than the last event
  `started again on ...` (or there is none of those): the same request again, never a new one: `<files>/fix-request-<n>.md`, as point 3 of step 8c, with no `gate-block` and no `wave-fix`.
- No such event, or it is older than `started again on ...` (that request was for the old branch) → the rule of step 6 for a failed implementer, for the task that is open.

`pending` with `stage=build` → the first builder was not recorded: Recovery (`worker-list`), none there → step 6 with task `done` + 1.
`done`, but fewer tasks are done than planned → step 6 with task `done` + 1. `done` → points 2 and 3. `active` with another `stage` than `build` → also `stage=build`.
`pending` with `stage` `pr` or `ready` → no step writes this: a notice with both values, start nothing, wait for the user's word.

**2. The live cases** (`flow.live_cases`): the table "Restart" of `live-cases.md`. The case writer and the prover are looked at each time, also before the build and beside a build or a
fix round. The rows of the live loop (L4) need `stages.build.status=done`.

**3. The wave** (`flow.wave`), only with `stages.build.status=done` and a live loop that is over or off. For each mission whose `wave` has an empty `end`, `wave-result` (exit 3 `a fix round runs` → point 1):
- `(no worker: start it)` → first look in `worker-list` (Recovery) for a worker with this task title; none → W2.
- `greptile` is open and has no open lane → arm `wave-greptile` again. In a mission with a wave never `greptile-wait` (Binding point 7).
- parts → `precheck-split` prints them with `done`; start each part that is not done and has no live worker.
- `card` with `attention` set → the card is there: wait. `fix`, `pass`, `old` → W7, W8, W1.
- Arm `wave-watch` again, and the merge watcher as always.

No wave, or one with the `end` `fix` whose fix round is over: `stages.build.status=done`, the live loop is over (or off) and no worker runs → W1.

A wave that has an `end`: `pass` with `stage=pr` → W8 from point 2. `fix`, and no event `back to build: … #<wave.fix.round>` → W7 from point 2
(`wave-fix` prints the same request again).
