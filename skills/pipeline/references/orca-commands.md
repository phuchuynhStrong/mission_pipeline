# Orca and gh commands the pipeline uses

Resolve the executable as the `orchestration` skill says (`orca` on this machine). Prefer
`--json`. Record every id the receipt returns in the state file the same turn.

```text
orca status --json
# Another coordinator? (SKILL.md step 1): read coordinator.json `terminal` with the Read tool, then
orca terminal list --limit 1000 --json                  # lists it and it is not $ORCA_TERMINAL_HANDLE -> do not bind; truncated: true = cannot tell
orca orchestration send --to run:<shared> --type question --subject '<title>' --body '<request>' --json   # read-only session: every request goes to the live coordinator
# Binding: every session start, every mission shares this Run (<shared>); SKILL.md step 1
python3 -I ${CLAUDE_PLUGIN_ROOT}/scripts/state.py run --terminal $ORCA_TERMINAL_HANDLE   # first thing: save this terminal
python3 -I ${CLAUDE_PLUGIN_ROOT}/scripts/state.py run                       # -> saved id or empty line; exit 3 = bad coordinator.json
orca orchestration run-current --json                   # already bound to the saved id? done
orca orchestration run-show --id <saved_id> --json      # error.code run_not_found -> create below
orca orchestration run-use --id <saved_id> --json       # found: bind; any error: tell the user, stop
orca orchestration run-create --objective "pipeline coordinator" --json     # only: no saved id or run_not_found
python3 -I ${CLAUDE_PLUGIN_ROOT}/scripts/state.py run --set <run_id> --terminal $ORCA_TERMINAL_HANDLE   # save it for restarts
python3 -I ${CLAUDE_PLUGIN_ROOT}/scripts/coord.py seed --run <shared>       # every Binding; exit 3 "already seeded" = normal; other failure: notice
python3 -I ${CLAUDE_PLUGIN_ROOT}/scripts/state.py note show                 # the owner's rules in force, then the newest notes (--all: the full log)
python3 -I ${CLAUDE_PLUGIN_ROOT}/scripts/state.py handled open              # started, not answered -> Recovery
python3 -I ${CLAUDE_PLUGIN_ROOT}/scripts/state.py heartbeat --terminal $ORCA_TERMINAL_HANDLE   # Binding step 8, then one wake (below)
# every worker-start below also carries --run <shared>; record result.dispatchId with dispatches+=
python3 -I ${CLAUDE_PLUGIN_ROOT}/scripts/state.py metrics add <slug> <id> --merged-at <mergedAt> --merge-sha <oid> --pr-created-at <createdAt>   # Finish step 5, merged PRs only; same merge again = same id; carries precheck_method + precheck
python3 -I ${CLAUDE_PLUGIN_ROOT}/scripts/state.py metrics set <line id> precheck.qa_escapes=<n>   # bugs QA found after the merge that the precheck missed (or the Health page box)
python3 -I ${CLAUDE_PLUGIN_ROOT}/scripts/state.py metrics precheck-compare [--surface all|field|web|both] [--kind all|bug|feature] [--json]   # autogate vs wb-ai-check side by side
# precheck A/B (SKILL.md 8b): pick before the precheck worker, metrics on its worker_done
python3 -I ${CLAUDE_PLUGIN_ROOT}/scripts/state.py precheck-pick <slug> <id>   # -> autogate | wb-ai-check (round-robin, precheck_rr in coordinator.json); same mission = same word
python3 -I ${CLAUDE_PLUGIN_ROOT}/scripts/state.py precheck-pick <slug> <id> --method wb-ai-check   # force one; the cursor does not move
python3 -I ${CLAUDE_PLUGIN_ROOT}/scripts/state.py precheck-metrics <slug> <id> --from <report folder>/precheck.json --duration-sec <sec>   # or autogate.json; [--surface field|web|both] [--kind bug|feature]; exit 3 = no mission or bad JSON
python3 -I ${CLAUDE_PLUGIN_ROOT}/scripts/state.py count <slug> <id> fix_precheck   # precheck Fix -> Back to build (fix_rounds_triggered)
python3 -I ${CLAUDE_PLUGIN_ROOT}/scripts/state.py lane <slug> <id> start --dispatch <dispatchId> --role <role> --name '<name>'   # after every dispatches+= (SKILL.md "Every worker gets a lane"); exit 3 = already recorded
python3 -I ${CLAUDE_PLUGIN_ROOT}/scripts/state.py lane <slug> <id> end --dispatch <dispatchId> --outcome failed   # worker stopped without worker_done, or stopped/replaced by you; settled+= ends the others

# intake: the mission's repo must be registered; owner/repo from its origin
orca repo list --json
python3 -I ${CLAUDE_PLUGIN_ROOT}/scripts/mission_ops.py owner-repo <repo>   # <repo> = absolute path from repo list -> owner/repo; exit 3 = no GitHub origin
# 1. first, when the user said more than the ticket id (always with no ticket): his own words, as they are
python3 -I ${CLAUDE_PLUGIN_ROOT}/scripts/state.py file write <slug> <id> owner-text.md <<'OWNER_EOF'
# text on stdin through that quoted heredoc, closed by an OWNER_EOF line; never the Write tool
# 2. then mission.md: Linear -> description, comments, links, images (quoted), then owner-text.md and the product rules.
# No ticket: owner-text.md and the rules only
python3 -I ${CLAUDE_PLUGIN_ROOT}/scripts/mission_ops.py ticket-pack <slug> <id> [--refresh]   # -> {"path","tickets","comments","images","links","owner_rules"}; exit 3 = refused

# provider & role config (single source of truth: references/providers.json + ~/.claude/pipeline/provider.json + optional roles.json overrides)
python3 -I ${CLAUDE_PLUGIN_ROOT}/scripts/state.py provider get               # -> claude | codex | antigravity
python3 -I ${CLAUDE_PLUGIN_ROOT}/scripts/state.py provider set <name>        # switch global worker provider
python3 -I ${CLAUDE_PLUGIN_ROOT}/scripts/state.py provider list [--json]
python3 -I ${CLAUDE_PLUGIN_ROOT}/scripts/state.py role get <role> [--mission <slug> <id>] [--provider <p>]  # -> --agent ... --model ... --effort ... [--keep-open]
python3 -I ${CLAUDE_PLUGIN_ROOT}/scripts/state.py role list [--provider <p>] [--json]

# readers, senior, planner: the mission's repo, never `current` (the coordinator's own folder)
# Always expand <role_flags> from `state.py role get <role> --mission <slug> <id>` (never hardcode --agent claude).
orca orchestration worker-start --spec "<spec text>" --task-title "<role> <id>" \
  --worktree path:<repo> <role_flags> --run <shared> --json   # reader, validator, senior, planner
# a reader on another registered repo (e.g. the backend): exact workspace, never `current`
orca orchestration worker-start --spec "..." --task-title "reader <angle> <id>" \
  --worktree path:/abs/path/of/registered/repo <reader_flags> --run <shared> --json

# ticket state (missions with a ticket; never --current: the coordinator is not in the linked worktree)
orca linear issue <TICKET> --json                                            # -> state name + type
orca linear status set <TICKET> --to "In Progress" --json                     # step 5, only from triage/backlog/unstarted
orca linear status set <TICKET> --to "Dev Complete" --json                    # Finish, only from In Progress

# worktree after the plan
orca worktree create --repo <selector> --name <id> --base-branch <base> --no-parent --json   # -> path
python3 -I ${CLAUDE_PLUGIN_ROOT}/scripts/mission_ops.py docs-commit <slug> <id> --scope <scope>   # branch, copy, commit, then rm untracked from <repo>; -> {"kept","removed"}

# plan mode (SKILL.md Plan mode)
python3 -I ${CLAUDE_PLUGIN_ROOT}/scripts/mission_ops.py prep-commit <slug> <id> --scope <scope>   # P1 -> <sha>; exit 3 = refused
python3 -I ${CLAUDE_PLUGIN_ROOT}/scripts/mission_ops.py prep-status <slug> <id>                   # P1 retry: exit 0 -> <sha>; exit 1 = not committed
python3 -I ${CLAUDE_PLUGIN_ROOT}/scripts/mission_ops.py move-doc <slug> <id> --to <prep_dir>/spec.md   # Switch -> {"path","action": moved|copied}
python3 -I ${CLAUDE_PLUGIN_ROOT}/scripts/mission_ops.py remove-old-plan <slug> <id>               # Cleanup -> {"removed","kept"}
orca worktree rm --worktree name:<id> --json                                 # Finish only; never --force

# implementers, reviewer, greptile reviewer: mission worktree
# Expand <role_flags> from `state.py role get <role> --mission <slug> <id>`.
orca orchestration worker-start --spec "..." --task-title "build <id> task <n>" \
  --worktree name:<id> <implementer_flags> --run <shared> --json
orca orchestration worker-start --spec "..." --task-title "build <id> task <n>" \
  --worktree name:<id> --terminal <handle> --run <shared> --json                         # reuse (serial build only; a fix round is a fresh worker)
orca orchestration worker-start --spec "..." --task-title "review <id> r<n>" \
  --worktree name:<id> <reviewer_flags> --run <shared> --json
orca orchestration worker-start --spec "..." --task-title "precheck <id>" \
  --worktree name:<id> <precheck_flags> --run <shared> --json
orca orchestration worker-start --spec "..." --task-title "owner page <id>" \
  --worktree name:<id> <owner_page_flags> --run <shared> --json
orca orchestration worker-start --spec "..." --task-title "qa draft <id>" \
  --worktree name:<id> <qa_draft_flags> --run <shared> --json
orca orchestration worker-start --spec "..." --task-title "greptile <id> PR <n>" \
  --worktree name:<id> <greptile_flags> --run <shared> --json

# advisor (auto-pilot; one terminal per mission or epic, lazy spawn + reuse)
orca orchestration worker-start --spec-file <path> --task-title "advisor <id-or-eid> #<n>" \
  --worktree path:<repo> <advisor_flags> --run <shared> --json
orca orchestration worker-start --spec-file <path> --task-title "advisor <id-or-eid> #<n>" \
  --terminal <advisor_handle> --run <shared> --json                                       # reuse for subsequent keypoints
python3 -I ${CLAUDE_PLUGIN_ROOT}/scripts/state.py escalate <slug> <id> --station <S> --question '<Q>' \
  --detail <decision_path> --resolved-by advisor --decision '<text>' --confidence high                       # closed audit item for Factory Inbox

python3 -I ${CLAUDE_PLUGIN_ROOT}/scripts/mission_ops.py advisor-merge <slug> <id>                # autopilot, Low/Medium, VNEXT_DEV: merge commit; exit 3 = refused with the reason

# wake (on every Orca notice and at the end of Binding; never a waiting check, see SKILL.md Waiting), answer, settle
python3 -I ${CLAUDE_PLUGIN_ROOT}/scripts/coord.py take --run <shared> --out <scratchpad>/pipeline/inbox.json   # heartbeat, then check --run --full --json (no --wait); non-zero: nothing written
python3 -I ${CLAUDE_PLUGIN_ROOT}/scripts/coord.py scan --run <shared>      # after every take: inbox --limit 100 --full --json -> unanswered rows above the floor; exit 5 = window short
python3 -I ${CLAUDE_PLUGIN_ROOT}/scripts/coord.py advance --run <shared>   # after routing them: move the floor up; exit 5 = window short, floor kept
python3 -I ${CLAUDE_PLUGIN_ROOT}/scripts/coord.py scan --run <shared> --limit 500      # scan or advance exit 5: once more; exit 5 again -> notice add --kind scan
python3 -I ${CLAUDE_PLUGIN_ROOT}/scripts/state.py handled get <message_id> --seq <sequence>   # answered (also at/below the floor) -> skip | started -> Recovery | none
python3 -I ${CLAUDE_PLUGIN_ROOT}/scripts/state.py handled start <message_id> --seq <sequence> --type <type> --from <from_handle> --kind outside --summary '<line>'   # before any action; --kind mission for a Dispatch message; exit 3 = refused: no action, no notice
python3 -I ${CLAUDE_PLUGIN_ROOT}/scripts/state.py handled answer <message_id> --summary '<line>'   # after the action and the reply
python3 -I ${CLAUDE_PLUGIN_ROOT}/scripts/state.py notice add --kind <kind> --mission <id> --line '<line>'   # every "tell the user"; free text in single quotes, ' written as '\''
python3 -I ${CLAUDE_PLUGIN_ROOT}/scripts/state.py notice list              # open notices, for every status reply
python3 -I ${CLAUDE_PLUGIN_ROOT}/scripts/state.py note add '<line>'         # a decision or pending item from an outside ask
python3 -I ${CLAUDE_PLUGIN_ROOT}/scripts/state.py rule add '<his words>' [--kind process|product]   # valid for every mission -> R<n>
python3 -I ${CLAUDE_PLUGIN_ROOT}/scripts/state.py rule list [--all] [--json] ; ... rule end <id> --reason '<why>'
orca orchestration check --run <shared> --peek --json                      # read-only look between wakes
python3 -I ${CLAUDE_PLUGIN_ROOT}/scripts/state.py owner <dispatchId>         # dispatchId = JSON.parse(message.payload).dispatchId (payload is a JSON string; never from_handle)
                                # exit 0 "<slug> <id> live|settled"; 3 no owner; 4 two owners; other = failed
orca orchestration reply --id <message_id> --body '<answer>' --json
orca orchestration worker-show --dispatch <dispatch_id> --json             # -> terminal handle; per-Dispatch cleanup over the mission's dispatches
orca orchestration worker-release --dispatch <dispatch_id> --json        # right after its worker_done
orca terminal close --terminal <handle> --json                            # when release says `retained` (user typed there)
orca orchestration worker-list --run <shared> --include-remote --json     # Recovery before re-doing a worker-start; rows carry dispatchId; page with --cursor

# PR (stage `pr`); <base> is the mission's base_branch, <owner_repo> from the state file; cwd never matters
python3 -I ${CLAUDE_PLUGIN_ROOT}/scripts/mission_ops.py push <slug> <id>                     # git push -u origin <branch>, mission branch only
python3 -I ${CLAUDE_PLUGIN_ROOT}/scripts/mission_ops.py pr-split <slug> <id> --scope <scope>   # -> title; writes <files>/pr-title.txt + pr-body-rest.md
python3 -I ${CLAUDE_PLUGIN_ROOT}/scripts/mission_ops.py pr-create <slug> <id>               # gh pr create from pr-title.txt + pr-body-rest.md -> {"number","url"}
#   on a GraphQL "Something went wrong" it runs `gh pr list --repo <owner_repo> --head <branch> --state all --json number,url` and prints a found PR; non-zero = no PR
gh pr view <n> --repo <owner_repo> --json number,url,state,createdAt,headRefOid,mergedAt,mergeCommit,closedAt   # Binding step 7: PR age from createdAt
# PR reviews and comments, read only (never `gh api`: it is denied); prints the path and the counts, you pass the path on
python3 -I ${CLAUDE_PLUGIN_ROOT}/scripts/mission_ops.py pr-comments <slug> <id>             # -> <files>/pr-comments.json {pr, repo, reviews, review_comments, issue_comments}

# close (stage `ready` -> done)
gh pr list --repo <owner_repo> --head <branch> --state merged --json number,mergeCommit,mergedAt

# UI helpers
orca terminal rename --terminal <handle> --title "<role> <id>"
# give the user: orca terminal switch --terminal <handle>
```

## Ask early, check early (design 2026-12-22; no model)

```text
python3 -I ${CLAUDE_PLUGIN_ROOT}/scripts/mission_ops.py choices <slug> <id>                    # [HIGH] assumptions -> {"count","path"}
# only when count > 0:
python3 -I ${CLAUDE_PLUGIN_ROOT}/scripts/state.py escalate <slug> <id> --station early_choices --question '<q>' --option 'Keep the marked answers' --choices <path> --detail <spec>
python3 -I ${CLAUDE_PLUGIN_ROOT}/scripts/mission_ops.py choices-answer <slug> <id>             # owner-choices.md: exit 0 same, 5 "changed: ..."
python3 -I ${CLAUDE_PLUGIN_ROOT}/scripts/mission_ops.py base-check <slug> <id>                 # exit 0 clean, 5 "conflict with <base> in <n> file(s): ..."
python3 -I ${CLAUDE_PLUGIN_ROOT}/scripts/mission_ops.py precheck-verdict <slug> <id> --from <precheck.json|autogate.json>   # exit 0 go, 6 retry, 5 stop; writes not-checked.md. With flow.wave also --dispatch <id> or --head <sha>; exit 10 = not stored
python3 -I ${CLAUDE_PLUGIN_ROOT}/scripts/mission_ops.py gate-needed <slug> <id> --gate <review|ui_code|greptile|precheck|ui_review|owner_page>   # before each start: exit 0 "run all|run changed" (stores the head), 4 "skip"
python3 -I ${CLAUDE_PLUGIN_ROOT}/scripts/mission_ops.py gate-pass <slug> <id> --gate <gate>      # after each pass: remember the head it started on; exit 3 = no gate-needed before it
```

## Watchers (background Bash, `run_in_background: true`)

This Mac has no `timeout` binary: never wrap `gh` in `timeout`, the call fails silently and
the watcher never fires. Both watchers are plugin scripts; arm them after the PR opens and
again at every Binding (SKILL.md Binding).

```text
# Greptile wait: polls GitHub every 30 s, for 10 min at most. Exit 0 = Greptile wrote, start its reviewer.
# Exit 4 = nothing: no reviewer; stages.pr.greptile=none only when it is empty. Exit 6 = gh gave no answer: a notice
python3 -I ${CLAUDE_PLUGIN_ROOT}/scripts/mission_ops.py greptile-wait <slug> <id>

# Merge watcher: poll every 5 min, exit 0 on MERGED or CLOSED (writes <files>/pr-final.json), exit 2 after 6 h (re-arm)
python3 -I ${CLAUDE_PLUGIN_ROOT}/scripts/mission_ops.py merge-watch <slug> <id>
```

## Checks before you trust a receipt

- `worker-start` exit 0 only means ready. Non-zero: read `failedStage` and load the
  orchestration skill's `recovery-and-cleanup` reference. Do not relaunch.
- `selector_not_found` on `--worktree path:`: the folder is not a registered Orca repo; `orca
  repo list --json` shows what is (a monorepo registers at its root, not a sub-folder).
- Compare `launch.requested` with `launch.effective`. If `effective` drops the effort, say so
  in the state `note`; do not claim the effort.
- A batch holds every mission's messages and outside asks. Route each one as SKILL.md Waiting
  says: no `dispatchId` and type `question` → outside ask, answer it; `state.py owner
  <payload.dispatchId>` `live` → act on that mission; `settled` (a re-sent done from an
  already settled dispatch) → ignore it; exit 3, 4 or other → notice. Never drop a message as
  "not yours" because it belongs to another mission.
- A `consumer_fenced` error on `check`, `coord.py take` or `worker-start`: another terminal took the shared Run
  (it fences even `--peek`). Tell the user; do not rebind on your own. Rebind with Binding only
  on the user's word.
