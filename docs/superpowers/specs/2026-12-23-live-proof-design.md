# Prove it live, then stop waiting (option B)

Chosen by the owner on 2026-12-23 from three options. A = only stop the waiting. C = B plus three builds that race.
C can come later, for High-risk missions, when the number of part 1 stays too high.

## Why

Measured on 45 merged missions with a build and a review (2026-12-09 to 2026-12-22):

- The median from ticket to merge is 645 minutes. Workers run for 109 of them.
- 31 of 46 prechecks ended BLOCKED. 26 have a recorded reason. In 16 the test setup was the problem: no way to open the
  screen, no login, no data, or a tool failure. In 3 a case failed.
- 18 of 40 app PRs had lines changed later by a fix from outside the factory. By their titles, 27 of the 32 fixes are
  about record states, layout or access: things a person sees when the right screen is open with the right login.
- Only 10 of 45 missions passed all checks in the first round.

The owner wants the best quality and the best speed. Model quota and usage are not a limit in this design.

## Goals

1. Each merged mission gets a number: how many later fixes changed its lines.
2. A live check can open every screen, with every login that the ticket needs.
3. The live cases exist before the build, and the builder is done only when they pass.
4. A mission does not wait for a check that can run beside another, or for a merge that it can build on.

Non-goals: the race of three builds, saved Patrol or Playwright tests, Android, merging without the owner, changes in the
second precheck tool (it belongs to another person).

Anti-goals: the builder changes a case so that it passes. A fix is made in the app for a broken test setup. A loop has no
limit. The live factory changes for all missions at once.

## Approaches

| | Approach | Trade-off |
|---|---|---|
| 1 | The spec writer also writes the cases (design 2026-11-19, never switched on) | Least work. But the author of the change decides what is right, and a wrong reading passes its own cases |
| 2 | **A separate case writer that does not see the spec or the plan** | One more worker, beside the planner. A wrong reading of the spec shows as a failed case. **Picked** |
| 3 | The reviewer writes the cases after the build | No extra step before the build. But the builder cannot use them, so the fix rounds stay |

Reused from the design of 2026-11-19 (built, but skipped by all 113 missions that have the fields): the case format and
`parse_cases`, `cases_hash` and `freeze-cases`, and the stage `preflight`. Not used: `gate_verify` and the stage `verify`,
because the precheck JSON now does that work.

## Flow

```mermaid
flowchart LR
  V[validate] --> S[spec] --> EC[early choices card]
  S --> P[plan]
  S --> CW[case writer]
  P --> B[build tasks]
  CW --> F[cases frozen] --> BR[base run, beside the build]
  B --> L[live loop: builder runs the cases]
  BR --> L
  L --> W[one wave: review + UI code + Greptile + precheck then UI/UX]
  W -->|findings| X[one card, one fix round] --> W
  W -->|all pass| O[owner page with pictures] --> R[risk gate]
```

## Switches

Merging this repo changes the live factory, so each part has a switch, off by default: `flow.live_cases`, `flow.wave`,
`flow.stack`. `state.py flow set <name> on|off` sets the default for new missions (file `ROOT/flow.json`).
`state.py new` copies the values into the mission as `flow`, so a running mission keeps its flow. `--flow <name>=on`
switches one part on for one mission. With all off, the flow is the flow of today.

The coordinator text of each part goes in its own file (`references/live-cases.md`, `references/wave.md`,
`references/stack.md`). `SKILL.md` gets only the branch "`flow.<name>` is on → read that file". It is 103 KB already.

## Part 1. A number for quality

`mission_ops.py later-fixes [--days 14]` (no mission argument, no model):

- For each line of the metrics log with a merge commit: the mission's commits are `merge^1..merge^2`, or the commit
  itself for a squash.
- A later fix is a commit on `origin/<base>` that came after the merge and inside the window, is not a merge and not a
  commit of this mission, has the word fix, hotfix, bug, regression or revert in its title, and changes or deletes one or
  more product lines that `git blame` gives to the mission. Tests, docs and generated files do not count.
- When the merge commit of a mission is also on the default branch of its repo, the later fixes are read from `origin/<base>` and from the
  default branch (a commit, or its cherry-pick, that is on both counts once), because after the merge of an integration branch its fixes land on either one.
- It writes `ROOT/later-fixes.json`: for each metrics line the fixes (sha, title, lines, other mission or outside) and
  `complete` (the window has passed). A line that is complete is not computed again.
- `later-fixes --not-a-defect <sha>` takes one commit out of the count (a new wish, not a defect).
- It runs in the background after Finish, and as the first step of `/factory-weekly`.

The Health page gets one tile: "Missions with a later fix", as a share of the complete missions, with the number of open
windows beside it. A click shows the list of fixes. The 18 of 40 above had no window, so the first run of the script sets
the baseline.

## Part 2. The key to every screen

What the factory needs from the app and the test tools. The details are in a private annex, because those repos are private.

- **App, open:** a debug build has a command `openRoute(path)` that a test tool can call. It uses the normal router and the normal
  access rules, so a login without the right still gets no access. It returns the address that is open after the call, or
  an error when no route fits. It does not exist in a release build. It takes no password or token.
- **App, fail:** a debug build has a second command `failReads(<path part>, <status> or offline)`, and `failReads(off)`. It makes the
  reads of this one app fail, so a "failed read" case needs no change on the server and disturbs no other run.
- **First precheck tool:** it can start each app of the repo (`--field-app <folder>`), not only the one in its config. The
  folder comes from the diff. It also takes the frozen cases (`--cases <file>`), keeps their `VC` ids in its result, and plans
  only what the list does not have. So both precheck tools stay in the A/B test.
- **Driver for the new roles of part 3:** the commands of the second precheck tool (take a simulator, start the app, sign in,
  release). They work today for this app. The factory only calls them.
- **Logins:** one working login for each role in the annex. The owner adds the passwords in the terminal. No worker types
  or reads one.

## Part 3. Live cases before the build (`flow.live_cases`)

**Case writer** (new role `case_writer`, same model and effort as the validator). It starts in the same step as the planner.
It gets `mission.md`, the readings, the validate answers, `choices.json` with the marked answers, and `names.md`. It does not get the
spec, the plan or their paths. `names.md` is the new section `## Names` of the spec (new screens, routes and labels, no behaviour),
copied by a script. It writes `<files>/cases.md` in the case format of `gates.py`, with six more lines for each case:

```
### VC-03 A read-only job shows no Add button
family: permission
login: technician
state: read-only
data: a job that is read-only for this login, with one asset
open: /jobs/<id>/assets
source: ticket
base: fails
- [mobile] Open the Assets tab of a read-only job
expected: The list shows. There is no Add button.
```

- `source` is `ticket`, `comment`, `owner`, `choice A<n>` or `sibling <screen>`. Something new that the user sees and that no source
  names → `sibling`, with the name of a screen that exists.
- `base` is `fails` (new behaviour: it cannot pass before the build) or `passes` (it must stay as it is).
- `expected` says only what a source says. **Who wins when a case and the spec disagree:** the owner's answer, then the ticket,
  then the spec, then the sibling screen. Where the ticket is silent, the spec wins and the case changes.
- It does not wait for the early choices card. An answer that differs from the marked one → the case writer changes the cases with
  `source: choice A<n>`, a new hash, and a base run of only these cases. This happens at the points of step 3b.
- Every statement of the ticket has a case or a line under `## Not covered` with a reason. Every mission has a case for
  an empty list or no record, a failed read, and a login without the right, or the reason why not.
- At most 24 cases, 6 for `risk_tier=fast`. What does not fit goes under `## Not covered`, lowest risk last in the case list.
- **First version: only missions that change the app of the annex and no server code.** One local stack cannot run the old and the
  new server at the same time. Any other mission, and one with no screen, keeps the flow of today, with an event that says why.

`mission_ops.py gate <slug> <id> cases` checks the form. One error list back to the case writer; a second failure → a notice, and
the mission goes on without live cases. Then `freeze-cases` stores the hash. `freeze-cases` reads `cases.md` when it exists,
else the spec as today.

**Base run** (new role `prover`, stage `preflight`). It starts when the cases are frozen, in a detached worktree at the
commit that the mission started from, beside the build. It never holds up a build task. It makes the records of the `data:` lines in
the local tenant (their names start with the run id, so runs do not touch each other), runs each case once and writes
`<files>/base-run.json` (case, result, reason, record ids, picture). The live loop uses the same records. The precheck makes its own.

| Result | Meaning | What happens |
|---|---|---|
| as the `base` line says. A route that does not exist yet counts as `fails` | the case can show the change | nothing |
| `base: fails`, but it passes | the case proves nothing, or it is done already | back to the case writer, one time; new hash |
| `base: passes`, but it fails | the defect is older than this mission | the case goes to the owner page as "failed before"; it does not block |
| the case cannot run | the setup is broken: login, data, stack, app start | the prover repairs it. If it cannot, one card, station `bench`. The build goes on |

**Live loop** (new role `implementer_live`). It starts when all tasks are done and the base run has ended. One worker runs the frozen
cases on the mission's worktree, fixes the app, commits, and runs the failed cases again. When all pass, it runs the full
list one last time on the last commit.

- It never edits `cases.md`. The script compares the hash after the loop. A changed hash fails the loop.
- Limit: the same case fails after 3 fixes, or 5 rounds in total → it stops with `failed` and the case id. The normal stop
  for a failed implementer follows.
- `CASE_WRONG: VC-<n> <why>`, with the spec line → the case writer decides with the order above. "The case stays" → back to the
  loop. The same case a second time → one card for the owner with both readings.
- After a fix round of a later check, the same worker role runs again: all cases when logic changed, else the cases of the
  changed screens. An older pass stays valid and shows the commit it passed on, as `gate-needed` does today.
- A case that the base run could not run is still run here. It cannot run here either → it goes on the list "not checked".

**Precheck = the proof.** A worker that did not build walks the same frozen cases from a clean start, and adds cases for what the
diff changed. Each case in the result JSON carries its `VC` id. `precheck-verdict` gets the frozen list: a case with no row is
"not checked", and a changed hash is a `stop`. The rules for go, retry and stop do not change.

**What the owner sees.** The owner page gets one table: a row for each case, with login, state, result and a small picture. The
pictures are inside the file, because the inbox reader loads nothing from outside. A failed or unchecked case is at the top.

## Part 4a. One wave of checks (`flow.wave`)

- After the live loop (or the last task when live cases are off): the conflict check, push, and a **draft** PR. Then the review, the UI check from the
  code, the Greptile wait and the precheck start in one step, on the same commit. The UI/UX review on the pictures starts when the precheck ends.
- The coordinator stores each verdict and acts only when all have ended. All reports go into **one** card (only when one of
  them needs the owner) and **one** fix round. After it, `gate-needed` picks the checks that run again, as today.
- All pass → the PR text of the reviewer goes on the PR, `gh pr ready`, owner page, risk gate.
- Greptile wrote on 0 of 4 draft PRs in the last 60 PRs of the app repo (checked 2026-12-23). So it can be that Greptile ignores drafts: the first mission tests it. When it does not write on drafts, the wave opens a normal PR.
- `live_devices` (default 1) splits the cases of one precheck over several simulators: one worker for each part, and a script
  joins the result files. The first missions measure how many this Mac can run. One run of 35 cases on one device took 82 minutes.

## Part 4b. Build on a mission that is not merged (`flow.stack`, epics only)

- `epic ready` also releases a child when each mission it waits for is merged **or proved**: its first full wave has passed.
- The worktree starts from the branch of the awaited mission. Several → the first branch, then the others are merged in by a
  script. A conflict there → the child waits for the merge, as today.
- A local branch `stack/<id>` holds only the awaited branches, merged. The child merges this branch and nothing else. While it exists,
  `base_ref` returns it in place of `origin/<base>`. So every diff of the child (review, `diff-check`, `ui-changed`, size, risk level)
  leaves out the work of the awaited missions, also after later merges.
- An awaited mission gets a new passed commit → a script brings it into `stack/<id>`, and from there into the child, at the next point
  where no worker of the child runs. `mission_changes` sees it as a merge of the base, so only the review runs again. A
  conflict → a fix round, gate `conflict`.
- The PR of the child stays a draft, against the branch of the awaited mission when there is one, else against the base. After all awaited
  missions are merged: delete `stack/<id>`, merge the base in, point the PR to the base, then `gh pr ready` and the risk gate. So the owner never
  gets a card for a PR that cannot be merged yet.
- An awaited mission is aborted or closed → one card: "Start again from the base" or "Abort mission". Start again = a new branch (`<old branch>-r2`) from the
  base, or from the stack of the awaited missions that are still open, with only the spec and the plan; the old branch stays, and an open PR is closed
  and replaced by a new one, which the card says before the answer. So the commits of the closed mission are not in the history of the child, and when
  that mission is merged later, it is a normal change of the base.

## Order, and what each step must show

| PR | Content | Repo | Done when |
|---|---|---|---|
| 1 | Part 1 and the switches | this one | the first baseline is on the Health page |
| 2 | `openRoute`, `failReads` | app | a test tool opens a screen that no menu reaches, and shows its failed read |
| 3 | `--field-app`, `--cases` | first precheck tool | it starts the second app, signs in with each role and reports `VC` ids |
| 4 | Part 3 | this one | one real mission has run with `live_cases` on |
| 5 | Part 4a | this one | one real mission has run with `wave` on |
| 6 | Part 4b | this one | one epic has run with `stack` on |

After 5 missions with parts 3 and 4a on, the design works when: at most 1 of 5 prechecks is BLOCKED (today 31 of 46), 3 or more
of 5 pass in one round (today 10 of 45), and the median from ticket to risk gate card is 120 minutes or less. The later fixes need 14 more
days. If a value is not reached, the switch goes off and the owner gets the numbers.

## Tests

Unit tests for each rule: later fixes on a temp repo (window, squash, blame of a line that moved, not-a-defect), the case form and the hash, the
base run table, the loop limits, the verdict with a missing case, the wave (acts only at the end, one fix request), `epic ready` with
merged and proved missions, the diff of a stacked child before and after a second merge. In the app: unit tests of the two commands. No widget tests.

## Calls the author made after the design check (2026-12-23)

A reader who knew only this text and the code asked nine questions. The answers are in the text above: the driver of the new roles,
`--cases` for the first tool, who wins when a case and the spec disagree, no wait for the early choices, the `base` line, test
data and `failReads`, only one app and no server code in the first version, `stack/<id>`, and the live loop after a fix round.
Not verified: how the app's HTTP client can make reads fail in a debug build. PR 2 finds out; if it cannot, "failed read" cases
go under `## Not covered`.

New roles need an entry for each provider in `providers.json`: `case_writer` as the validator, `prover` as the precheck,
`implementer_live` as `implementer_fix`.

## Left to the builder

Names of helper functions, the look of the tile and of the proof table, the size of the pictures, and how the script finds the
app folder in a diff.
