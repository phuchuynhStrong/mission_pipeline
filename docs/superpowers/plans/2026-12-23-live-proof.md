# Live proof: build plan for parallel branches

Spec: `docs/superpowers/specs/2026-12-23-live-proof-design.md` (approved 2026-12-23). This plan fixes the names that the
branches share and the owner of each file. Each worker adds its own light plan (`docs/superpowers/plans/2026-12-23-<branch>.md`)
as its first commit: file map, tasks, exact interfaces, test list, review focus, spec coverage.

## Order

| Task | Branch from | Starts | PR |
|---|---|---|---|
| T0 switches | `phuchuynhStrong/live-proof` | now | 1 |
| T1 later fixes | the branch of T0 | after T0 | 1 (same branch) |
| T2 app commands | the app's base branch | now | 2 (app repo) |
| T3 first precheck tool | its `main` | now | 3 (tool repo) |
| T4 live cases | the branch of T0 | after T0 | 4 |
| T5 wave | the branch of T0 | after T0 | 5 |
| T6 stack | the branch of T0 | after T0 | 6 |

PRs 4, 5 and 6 are opened against the branch of PR 1 as drafts. A merge changes the live factory, so only the owner decides it.

## Shared names (fixed here; do not change them in a branch)

`scripts/state.py` (T0):

- `FLOWS = ("live_cases", "wave", "stack")`; the defaults are in `ROOT/flow.json` as `{"live_cases": false, ...}`.
- `read_flow() -> dict[str, bool]`: always the three keys. No file, a bad file or an unknown value = off.
- `flow_on(m, name) -> bool`: the mission's own copy `m["flow"][name]`. A mission without `flow` = off.
- CLI: `flow list` prints the defaults as JSON; `flow set <name> on|off`; `new ... [--flow <name>=on|off]...`. A bad name or value:
  exit 3 with one line, nothing written.
- `new` copies the defaults, then `--flow`, into `m["flow"]`. A later `flow set` does not change a mission that exists.
- `SKILL.md` gets a section `## Flow switches`: what the field is, and that a switch that is on means "read its reference file". T4, T5
  and T6 each add one bullet with their own file. With all switches off no step of today changes.

Mission state (written by the task in brackets, read by the others):

| Field | Values | Task |
|---|---|---|
| `cases_hash` | hash of the frozen `<files>/cases.md` | T4 |
| `stages.preflight` | the base run: `status`, `path` = `<files>/base-run.json` | T4 |
| `stages.build.live` | `""`, `active`, `done`, `skipped`, `failed` | T4 |
| `stages.pr.draft` | true while the PR is a draft | T5 |
| `wave` | `{"head": sha, "open": [gates that run], "results": {gate: {"verdict", "report"}}}` | T5 |
| `stack` | `{"ref": "stack/<id>", "on": {mission id: merged head}}`, or absent | T6 |

Rules between the tasks:

- The wave starts when `stages.build.status=done` and (`live_cases` is off, or `stages.build.live` is `done` or `skipped`).
- A fix round of the wave: build, then the live loop again when `live_cases` is on (T4 says which cases), then the wave again.
- The result of a precheck is one JSON file. When its cases were split over devices, the parts are `<files>/precheck-part-<k>.json` and T5
  joins them into `<files>/precheck-joined.json`, in the same form. `precheck-verdict` (T4 extends it) reads one file.
- `flow_rules.proved_head(m) -> str` (T6): the head on which every gate of `GATE_STAGES` that the mission needs has passed, else `""`. It
  reads the `*passed_head` fields that exist today, so it works with the wave on or off.
- `quality_gates.base_ref(worktree, base)` is the one place that names what a diff starts from. T6 changes it; T4 and T5 only call it.

## Files

New logic goes into its own module. `mission_ops.py` gets only the subcommand and a call, at the end of the list, so the branches merge.

| Task | New | Changes |
|---|---|---|
| T0 | – | `state.py`, `state_test.py`, `types/index.d.ts`, `SKILL.md` (the section), `README.md` |
| T1 | `scripts/later_fixes.py`, its test | `mission_ops.py` (wiring), `inbox/lib/health.mjs`, the Health part of `inbox/public/index.html`, `inbox/test/health.test.mjs`, `inbox/CONTRACT.md`, `commands/factory-weekly.md`, `SKILL.md` step 9 |
| T4 | `scripts/live_cases.py`, its test, `references/live-cases.md` | `gates.py`, `flow_rules.py` (`precheck_verdict`), `mission_ops.py` (`gate`, `freeze-cases`, `precheck-verdict`, wiring), `roles.md`, `roles.json`, `providers.json`, one bullet in `SKILL.md` |
| T5 | `scripts/wave.py`, its test, `references/wave.md` | `mission_ops.py` (`pr-create --draft`, wiring), one bullet in `SKILL.md` |
| T6 | `scripts/stack.py`, its test, `references/stack.md` | `state.py` (`epic ready`), `quality_gates.py` (`base_ref`), `flow_rules.py` (`proved_head`), `mission_ops.py` (`mission_changes`, wiring), one bullet in `SKILL.md` |

A command that the coordinator must run may need a line in the allowlist (`scripts/coordinator_setup.py`, `allowlist_test.py`): the task that adds the
command adds the line.

## Rules for every branch of this repo

- This repo is public. No ticket ids, company, product, tenant or colleague names in code, tests, commits or PR text.
- The main checkout is the live factory. Work only in your own worktree. Tests use a temp `PIPELINE_HOME`. Nothing writes to the live state folder.
- Test first. Unit tests only. Python: `python3 -I scripts/<name>_test.py`. Inbox: `node --test inbox/test/<name>.test.mjs`.
- With all switches off the flow of today does not change. Each branch has a test or a diff that shows it.

## Done

Each PR: its tests and all other suites pass, one review by a fresh reader with no open finding, the switch is off by default. The live
proof ("Done when" in the spec) comes after the merge, on real missions.
