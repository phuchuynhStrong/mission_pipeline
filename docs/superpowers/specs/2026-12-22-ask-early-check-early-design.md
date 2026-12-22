# Ask early, check early (option B)

Chosen by the owner on 2026-12-22 from three options. A = keep the flow. C = one stop at the end (rejected: the
advisor would decide choices that the owner answers differently in about a third of the cases).

## Why

On 46 first reviews, 51 of 60 decision questions came from assumptions that the spec had written down before the
build. 57 of 83 precheck stops ended with "Continue". Seven fix rounds were merge conflicts, all found at the last gate.
Each fix ran every gate again.

## Goals

1. The owner sees the open choices when the spec is ready. The build does not wait.
2. A precheck stops the mission only for a defect. What was not checked is shown at the last gate.
3. A conflict with the base is found before the expensive gates.
4. After a fix, a gate runs again only when the fix can change its result. In doubt it runs.

Non-goals: parallel gates after the PR, more power for the advisor, changes in the precheck tools.

## Design

| Part | Rule | Where |
|---|---|---|
| Choices in the spec | `A<n>. [HIGH] <topic> → <marked answer> — other: <answer> \| <answer> — why: … — source: …` | `flow_rules.spec_choices`; the writer checks topic, answers and numbers with `doc-check` (`why` and `source` are not checked) |
| Early card | Station `early_choices`. One group of answers for each choice, the marked one selected. No `attention`, no stop | `mission_ops.py choices`, `state.py escalate --choices`, inbox page, mobile app |
| His answer | Same as marked → nothing to do. Different → before the first build task the planner changes spec and plan; later one fix round before the review | `mission_ops.py choices-answer` |
| No answer | The card closes when the review starts. The review asks, as today | SKILL.md step 7 |
| UI check from the code | Its own gate (`ui_code`), beside the review, only before the PR. At most one stop and one fix round for both reports | SKILL.md step 7 |
| Conflict check | Before the review, before the PR, before the precheck, before the owner page. A script, no model | `mission_ops.py base-check` |
| Precheck verdict | `stop`: a failed case, a unit test that fails on the head, or nothing checked. `retry`: live cases were planned and not one passed (login, data, stack or app start is broken): one more run that repairs the setup first, with the other method. `go`: else; `not-checked.md` goes to the owner page and the risk gate | `mission_ops.py precheck-verdict` |
| Gates again | `gate-needed` stores the head a gate starts on; `gate-pass` makes it the passed head, so a commit that comes during the gate is not passed. It runs again only when the files changed since then matter to it | `mission_ops.py gate-needed`, `gate-pass` |

### Which files matter to which gate

| Changed since the gate passed | review | ui_code | greptile | precheck | ui_review | owner_page |
|---|---|---|---|---|---|---|
| nothing | – | – | – | – | – | – |
| only docs | – | – | – | – | – | – |
| only merges of the base | runs | – | – | – | – | – |
| only tests | runs | – | – | – | – | – |
| only UI files | runs | runs | runs | changed screens | runs | runs |
| anything else | runs | runs | runs | runs | runs | runs |

`ui_code` starts only before the PR. After it, the review on the screenshots sees each UI change.

- A gate that has not passed always runs. So the gate that asked for the fix always runs again.
- Doc = a `.md` file that no agent reads (not in a skills, agents, commands or prompts folder, not CLAUDE.md or
  AGENTS.md), or a page or picture of a plan or spec. Code and config in a `docs` folder are not docs.
- UI file = a file in a `widgets`, `screens` or `pages` folder, or .tsx/.jsx/.css/.scss, whose path has no logic
  word (provider, service, model, rule, access, permission, auth, …). Any other product file = anything else.
- A merge of the base counts as "only a merge" also when it had conflicts. The review gets the files that were
  resolved by hand. A merge of any other branch counts with all its files.
- The mission's diff is always against `origin/<base>`. The local base is often old, and after a merge the changes of
  the base would count as the mission's changes.
- A precheck of only the changed screens keeps the old "not checked" items that it did not pass.

### Why `retry` exists

The first rule was "no failed case → go on". Replayed on the 58 stops that still have their result file and no defect rule
hit, it disagreed with the owner 15 times: he asked for a retry or a fix because nothing had run on a device. With no live
pass he did so 9 of 12 times; with one or more live passes and no failure he nearly always said "Continue".

## Not solved here

- A low-risk mission has no last card. Its note and a notice say how many cases were not checked.
- The precheck tools own the word BLOCKED. This design reads their JSON and does not change them.

## Tests

Unit tests for every rule in `flow_rules.py`; command tests with a temp repo (conflict, clean merge, UI fix, docs fix);
the inbox answer text; the mobile answer text. No widget tests.
