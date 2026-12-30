---
description: Test the advisor blind on the stops that Phuc answered since the last change of its profile, and write one agreement page
argument-hint: "[--since YYYY-MM-DDTHH:MM:SS+07:00]"
---

You start it by hand. It reads the stops only and changes nothing in a mission.

1. `python3 -I ${CLAUDE_PLUGIN_ROOT}/scripts/shadow.py collect [--since <the argument>]` prints the folder, the number of cases for
   each station and what it left out. Exit 3 → tell the user the line and stop. Fewer than 30 `precheck` cases → say how many there
   are and that the device check has too few for a decision; go on only when the user wants a first look.
2. For each `<folder>/brief-<n>.md` start one worker with the flags of `state.py role get advisor` without `--keep-open`, at most 4 at once:
   `orca orchestration worker-start --spec-file <brief> --task-title "advisor shadow <n>" --worktree <workspace> <flags> --json`.
   `<workspace>` = a workspace that is not a repository of a mission, so that its notes about his decisions are not loaded. Then end the turn.
3. When all have reported: `shadow.py score <folder>`. `open` lists the answers in his own words. Compare each one with `best_guess`:
   `true` = the same action, `false` = another action, `null` = he gave no decision (a question). In doubt `false`. Write them as
   `{"c001": true, ...}` to `<folder>/judged.json` and score again with `--judged`.
4. Check the tool calls in the transcript of each worker: a read outside the profile and its cases → say so and do not use its answers.
5. Tell the user, for each station: agreement, simple rule, right when it decides alone, the number of cases; then the path of
   `result.html`. Say that you judged the own words by hand.

Do not change the profile, `ADVISOR_SOLO` or a stop. After a change of the profile the count starts again: an answer that shaped the
profile is no test of it.
