# Live cases before the build: light plan (T4)

Design: `docs/superpowers/specs/2026-12-23-live-proof-design.md`, Part 3. Shared names: `2026-12-23-live-proof.md`.
Everything here acts only on a mission with `flow.live_cases` on.

## File map

| File | Change |
|---|---|
| `scripts/gates.py` | six more lines for each case, the rules for the marks and headings, `gate_cases` |
| `scripts/live_cases.py` (new) | the rules: config, may this mission have live cases, base table, loop limits, merge of results, proof table |
| `scripts/flow_rules.py` | `precheck_verdict(doc, frozen, failed_before)` |
| `scripts/mission_ops.py` | `gate cases`, `freeze-cases`, `precheck-verdict`; the new subcommands at the end of the list |
| `references/roles.md`, `roles.json`, `providers.json` | three roles; blocks that are added to senior, precheck and owner page |
| `references/live-cases.md` (new), one bullet in `SKILL.md` | the coordinator steps |
| tests | `gates_test.py`, `flow_rules_test.py`, `mission_ops_test.py`, `live_cases_test.py` (new) |

Not in the build plan, asked: the station `bench` in `state.py`, `inbox/lib/items.mjs`, `inbox/public/index.html`.

## Interfaces

Config `ROOT/live-cases.json` (no default): `{"repo", "app", "shared": [], "roles": [], "driver"}`. `repo` = repo basename, `app` = folder
of the app, `shared` = folders that the app uses, `driver` = folder of the tool that starts the app.

The spec section `## Names` starts with two lines for the script: `changes: <folder>[, <folder>]` (or `server`) and `screens: yes|no`.

| Command (`mission_ops.py`) | Prints | Exit |
|---|---|---|
| `live-config [--repo --app --shared --role --driver]` (no mission) | the config | 0, 3 |
| `live-needed` | `yes: …` or `no: <reason>` | 0, 4 |
| `live-names [--spec P] [--check]` | path of `names.md`; with `--check` `pass` or the errors | 0, 1, 3 |
| `gate … cases` | as the other gates | 0, 1 |
| `base-worktree [--remove]` | path of the detached worktree | 0, 3 |
| `base-needed` | `run: <ids>` or `skip: …` | 0, 4 |
| `base-verdict --from F` | `ok: …`, `rewrite: <ids>`, `bench: <ids>` | 0, 5, 6 |
| `live-start` | `run all`, `run changed`, `skip: …`, `stop: …` | 0, 4, 5 |
| `live-round --from F` (the worker) | `pass`, `fix: <ids>`, `full: …`, `stop: …` | 0, 6, 5 |
| `live-verdict` | `done: …`, `bench: …`, `stop: …` | 0, 6, 5 |
| `live-wrong --case VC-n --why T --dispatch D` | `ask: …`, `owner: …` | 0, 5 |
| `proof-table [--into PAGE]` | path | 0, 3 |

Files in `<files>`: `cases.md`, `names.md`, `base-run.json`, `live-run.json`, `precheck-cases.json`, `case-wrong.md`, `proof-table.html`.
A result row is `{"case", "result": pass|fail|blocked, "reason", "records", "picture"}`. The script adds `key` (hash of the text of the case)
and `commit`. A row whose `key` differs from the case of today is not valid. So one rule covers a changed choice, a rewrite, a wrong
case and a restart: only the cases without a valid row run again.

## Tasks (test first, one commit each)

1. Case form: the six lines, the marks, `gate_cases`; `gate cases` and `freeze-cases`.
2. May this mission have live cases: config, `## Names`, the diff.
3. Base run: worktree, needed, table.
4. Live loop: start, rounds, limits, verdict, wrong case.
5. Precheck with the frozen list.
6. Proof table.
7. Roles, providers, `live-cases.md`, the bullet.

## Rules that the design leaves open

- Limits: a case that failed, got 3 fixes and fails again → stop. The fifth run with a failure → stop. The last full run is not a round
  unless a case fails in it. "Retry" by the owner starts a new count; a case that the writer changed starts its own count again.
- Older defect (`base: passes`, failed on the base): it never blocks the loop or the precheck, also when the tool says RED only for it.
- After a fix round: the kind of change comes from `change_kind`, the row of the precheck in `gate_rule` decides.
- Second failure of the base check of one case after a rewrite: no third run. The proof table says "passed before the change".
- `bench` in the loop: not one case could run. One or more passed → the rest is on the list "not checked".

## Tests

Form: each missing line, a login that is not in the config, 24 and 6 cases, the old form in a spec, one mark without the other, a heading that is almost right. Needed: no config, another repo, `server`, a file outside the app, no screen, no section. Base: the four rows of the design
table, a missing row, a rewrite only one time, a changed case. Loop: 3 fixes, 5 rounds, a partial pass asks for a full run, a changed hash,
a commit after the run, a failed-before case, a blocked case. Precheck: a case with no row, a changed hash, a run of changed screens, two
rows for one case, switch off = the output of today. Table: order, escaped text, a picture that is missing or too large.

## Review focus

- A worker that writes a result for an id that does not exist, or no result for a case.
- Two results for one case; a result file that is not JSON; `cases.md` deleted after the freeze.
- A merge of the base during the loop; a dirty worktree at the last run.
- Text of a case with HTML in it, on the owner page.
- The old flow: `gate spec`, `freeze-cases` on a spec, `precheck-verdict` with the switch off.

## Spec coverage

Case writer → 1, 2, 7. Base run → 3, 7. Live loop and CASE_WRONG → 4, 7. Precheck → 5, 7. Owner page → 6, 7. Only the app of the config → 2.
