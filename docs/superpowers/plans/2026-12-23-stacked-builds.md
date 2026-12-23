# Stacked builds: light plan (T6)

Spec: `docs/superpowers/specs/2026-12-23-live-proof-design.md`, part 4b. Shared names: `2026-12-23-live-proof.md`.

## File map

| File | Change |
|---|---|
| `scripts/flow_rules.py` | `proved_head(m, covers=None)` |
| `scripts/quality_gates.py` | `base_ref` returns `stack/<id>`; the mark of a worktree; `check_diff` leaves out commits of past stacks |
| `scripts/stack.py` (new), `scripts/stack_test.py` (new) | start, sync, restart, drop, base of the PR |
| `scripts/mission_ops.py` | `mission_changes`, `base-check`, `pr-create` with a stack; the wiring of five commands |
| `scripts/state.py` | `epic ready` with the switch, `epic stacked`, no `risk_gate` item while a stack exists |
| `types/index.d.ts` | the field `stack` |
| `references/stack.md` (new), `SKILL.md`, `README.md` | coordinator steps; one bullet; one line |

No new allowlist line: `mission_ops.py` and `state.py` are allowed already.

## How it works

- **The mark.** `base_ref(worktree, base)` has no mission id. So the git folder of the worktree holds a file
  `pipeline-stack`: `{"ref": "stack/<id>" or "", "past": [sha]}`. `mission_ops.py` writes it at the start of each command from the
  mission's `stack` field. It does not depend on the name of the folder or the branch. No mark, or no such branch = today's answer.
- **Merges without a checkout.** `git merge-tree --write-tree` + `git commit-tree`. A conflict leaves nothing behind.
- **Leaving the stack.** A squash merge of an awaited mission makes false conflicts in a plain merge of the base: both sides added the same
  lines, and the child changed some. So the script first moves `stack/<id>` to a bridge commit: the tree of `origin/<base>`, parents =
  the old stack and `origin/<base>`. The child merges `stack/<id>` as always. Git then uses the old stack as the merge base. A
  builder can solve a real conflict with a plain `git merge stack/<id>`. When the child holds the bridge, the branch goes away.
- **Past stacks.** After the branch is gone, `past` still says that those merges came from the base. Else every gate would run again.

## Interfaces

```
flow_rules.proved_head(m, covers=None) -> str       covers(gate, seen, head) -> bool: an older pass is still valid on head
quality_gates.stack_mark(worktree) -> (ref, past)   ("", []) without a mark; ref only while the branch exists
quality_gates.write_stack_mark(worktree, ref, past)
stack.proved(m) -> str                              proved_head with the git rule of gate-needed (a skip counts as a pass)
stack.bind(m)                                       the mark, and the branch when it is lost
stack.pr_target(slug, m) -> str                     branch of the one awaited mission that is open, else the base
m["stack"] = {"ref", "on": {id: head}, "head": sha, "base": sha of the base after the bridge, else ""}
```

| Command (`mission_ops.py <name> <slug> <id>`) | Exit |
|---|---|
| `stack-start` | 0 prints the ref for the worktree (`stack/<id>`, or `origin/<base>` when all are merged); 4 an awaited mission is not proved; 5 conflict |
| `stack-sync` | 0 done or nothing to do; 4 a worker runs; 5 conflict in the child; 6 the awaited missions conflict with each other; 7 an awaited mission is closed |
| `stack-pr [--ready]` | 0; points the PR to the right base; `--ready` ends the draft, refused (3) while a stack exists |
| `stack-restart` | 0 prints the ref; 4 worker runs or not proved; 5 conflict |
| `stack-drop` | 0; deletes only `stack/<id>` |

Exit 3 = refused (dirty worktree, wrong branch, merge in progress, switch off). `state.py epic stacked <slug> <eid>` prints the open children
that have a stack.

## Tasks (one commit each, test first)

1. `proved_head`.
2. The mark, `base_ref`, `mission_changes`, `check_diff`, `base-check`.
3. `stack-start` and `epic ready`.
4. `stack-sync`: new commit, leave, `epic stacked`.
5. The PR: `pr-create`, `stack-pr`, the guard of the risk gate card.
6. `stack-restart` and `stack-drop`.
7. `stack.md`, the bullet, README, types.

## Test list

- `proved_head`: all pass on one head; one missing; a gate still runs; back in build; no ticket; fast lane; no UI; an older pass that is still valid.
- Ready: the switch off gives the output of today; proved; back in build; one of two proved.
- In temp repos, "the diff of the child holds only its own files" after each step: one awaited mission, two, a chain of three, a
  parent fix after the child has commits, a squash merge (the child changed a line of the parent), a parent branch deleted after its merge.
- Conflict at start: exit 5, no branch, no state. Conflict in the child: exit 5, worktree unchanged; a plain merge then solves it.
- Refusals: worker runs, dirty worktree, wrong branch.
- After a sync only the review runs again, also after the stack is gone.
- PR base: one open, two open, none open. Draft. `--ready` refused with a stack.

## Review focus: inputs that the design does not name

- Gates that passed on different heads (docs or test commits, a merge of the base): a skip counts as a pass.
- An awaited mission that has a stack of its own and leaves it.
- One awaited mission merged, the other open, at the start and later.
- `merged=true`, but the merge commit is not in `origin/<base>`: the bridge would remove its work. Refuse.
- A restart between two writes: every command can run again.
- The base moves while the builder solves the last conflict.

## Spec coverage

| Part 4b | Task |
|---|---|
| Release when merged or proved | 1, 3 |
| Start from the awaited branch, conflict = wait | 3 |
| `stack/<id>` and `base_ref`, every diff | 2 |
| New passed commit, only the review runs again, conflict = fix round | 2, 4 |
| Draft PR and its base, no card before the merges | 5 |
| After all merges: branch deleted, base merged in, PR moved | 4, 5 |
| Aborted or closed: one card, "Start again from the base" | 6, 7 |
