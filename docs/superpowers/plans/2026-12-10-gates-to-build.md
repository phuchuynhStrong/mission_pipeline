# Plan: every gate FIX goes back to build; UI/UX reviewer; QA handoff publish (2026-12-10)

Decisions (Phuc, 2026-12-09/10): QA handoff publishes alone, comment posts at once, open CONFIRM boxes stop;
UI/UX reviewer = own skill field-ux-review, runs after the precheck (Way 2), only when UI files changed;
every gate FIX sends the mission back to build with the feedback, then every gate runs again; no loop limit;
each block is logged so the build step can be improved.

## File map (mission_pipeline, branch phuchuynhStrong/gates-to-build)
- scripts/mission_ops.py (+ test)   gate-block, ui-changed, confirm-count; comment-check --name
- scripts/state.py                  stage ui_review; STATIONS ui_review, qa_confirm
- hooks/register.tsx, types/index.d.ts, inbox/lib/items.mjs, inbox/public/index.html   stage/station names
- skills/pipeline/SKILL.md          Roles rows; step 7 FIX; Greptile fix; 8b UI review (1c); risk/precheck Fix;
                                    "Back to build" replaces "Late fix"; merged path QA publish / CONFIRM stop
- skills/pipeline/references/roles.md   ui reviewer; qa draft (publish + comment); fix round reads a fix request
- commands/factory-weekly.md        reads gate-blocks.jsonl, groups blocks by gate
Outside the repo: ~/brain/skills/field-ux-review/SKILL.md (new); ~/.claude/CLAUDE.md publish exception.

## Interfaces
gate-block <slug> <id> --gate review|greptile|precheck|ui_review|risk_gate --line L [--report P] [--user-text T]
  writes <files>/fix-request-<n>.md (n = 1 + existing), appends ROOT/gate-blocks.jsonl
  {at, slug, id, ticket, gate, round, line, report, fix_request}; prints {"round": n, "path": ...}.
ui-changed <slug> <id>   git diff --name-only <base>...HEAD in the worktree; prints "yes" + one file per line,
  or "no". UI file = .dart under a widgets/screens/pages folder, or a .dart file at HEAD that imports
  package:flutter/(material|widgets|cupertino).dart, or .tsx/.jsx/.css/.scss.
confirm-count <slug> <id>   count of class="cf" spans in <files>/qa-handoff.html; prints n.
comment-check --name <file.md>  default ticket-comment.md.

## Back to build (SKILL.md)
gate-block → stage=build note="back to build: <gate> #<n>" → fix-round implementer ({review_path} = fix request,
{decisions} = user text) → review (next round) → APPROVED: no PR yet → step 8; PR exists → push, stage=pr,
Greptile delay → Greptile → 8b (precheck, ticket post, UI review, owner page, risk gate). No round limit.

## Review focus
- A gate that FIXes forever: no limit by decision; gate-blocks.jsonl shows it.
- ui-changed with a deleted file: path rule only.
- Artifact tool and Linear upload inside an Orca worker: UNKNOWN until a live run.
- CONFIRM count reads class="cf" spans: the template's own samples must not count (check on a real page).

## Tests
gate-block: file + log line + numbering; bad gate refused. ui-changed: widget folder, import rule, non-UI file,
deleted file, web file. confirm-count: 0 and n; missing page exit 3. comment-check --name: other file; bad name.
