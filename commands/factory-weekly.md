---
description: Weekly factory summary, started by hand - read the metrics log, group failures, propose up to 3 skill changes for the Improve screen
argument-hint: "[days, default 7]"
---

Write the weekly factory summary. You start it by hand; nothing schedules it. You propose
changes; you never apply one. Phuc approves or rejects each proposal on the Improve screen of the
factory inbox (`/inbox`), then asks for the change by hand.

Words: ASD-STE100 (short sentences, one idea each, active voice, no "likely" or "probably").

1. Read the log. `<days>` is the argument, default 7.

   ```
   python3 -I ${CLAUDE_PLUGIN_ROOT}/scripts/state.py metrics list
   python3 -I ${CLAUDE_PLUGIN_ROOT}/scripts/state.py proposal list
   ```

   One JSON line per merge (fields: inbox/CONTRACT.md "Metrics log"). Keep the lines whose `at`
   is in the last `<days>` days. With no line in that window: tell the user "no merges in the
   last <days> days" and stop.

2. Find the failures and disagreements with the same rules as the Health screen
   (inbox/lib/health.mjs `failuresOf`): agent and Phuc risk differ; reverted; validate verdict
   `wrong`; 2 or more review fix rounds; Greptile below 4/5. Group them by station and cause.
   Also read the gate blocks with the Read tool: `~/.claude/pipeline/gate-blocks.jsonl` (one JSON line each
   time a gate sent a mission back to build: `gate`, `line`, `report`, `fix_request`, `ticket`). Keep the
   lines in the window. Group them by gate and by what the finding was about (read each `report`). A group of
   2 or more is a build-step problem: name the plan, implementer or spec rule that let it through.

3. For each group with 2 or more lines, or any revert, find the cause. Read the evidence of each
   line: `trace.mission_file` (events, lanes, review verdicts) and the files in `trace.files_dir`
   (readings, review reports, fixes pages). Name the skill or agent file whose rule caused it.
   Read that file before you propose a change to it. A group with no clear cause gets no proposal;
   name it in the report as "no cause found".

4. Propose at most 3 changes, most frequent group first. Skip a change that an open or rejected
   proposal already covers (step 1 list). For each:

   ```
   python3 -I ${CLAUDE_PLUGIN_ROOT}/scripts/state.py file dir weekly <YYYY-MM-DD>
   # write the proposed change as a unified diff into that folder, e.g. proposal-1.diff (do not apply it)
   title=$(cat <<'TITLE_EOF'
   <one line: the change>
   TITLE_EOF
   )
   why=$(cat <<'WHY_EOF'
   <what happened, how often, which station>
   WHY_EOF
   )
   python3 -I ${CLAUDE_PLUGIN_ROOT}/scripts/state.py proposal add --title "$title" --why "$why" \
     --evidence <line id> [--evidence <line id>]... \
     --target <absolute path of the file to change> --diff <absolute path of the .diff>
   ```

   The quoted heredocs keep quotes and `---
description: Weekly factory summary, started by hand - read the metrics log, group failures, propose up to 3 skill changes for the Improve screen
argument-hint: "[days, default 7]"
---

Write the weekly factory summary. You start it by hand; nothing schedules it. You propose
changes; you never apply one. Phuc approves or rejects each proposal on the Improve screen of the
factory inbox (`/inbox`), then asks for the change by hand.

Words: ASD-STE100 (short sentences, one idea each, active voice, no "likely" or "probably").

1. Read the log. `<days>` is the argument, default 7.

   ```
   python3 -I ${CLAUDE_PLUGIN_ROOT}/scripts/state.py metrics list
   python3 -I ${CLAUDE_PLUGIN_ROOT}/scripts/state.py proposal list
   ```

   One JSON line per merge (fields: inbox/CONTRACT.md "Metrics log"). Keep the lines whose `at`
   is in the last `<days>` days. With no line in that window: tell the user "no merges in the
   last <days> days" and stop.

2. Find the failures and disagreements with the same rules as the Health screen
   (inbox/lib/health.mjs `failuresOf`): agent and Phuc risk differ; reverted; validate verdict
   `wrong`; 2 or more review fix rounds; Greptile below 4/5. Group them by station and cause.

3. For each group with 2 or more lines, or any revert, find the cause. Read the evidence of each
   line: `trace.mission_file` (events, lanes, review verdicts) and the files in `trace.files_dir`
   (readings, review reports, fixes pages). Name the skill or agent file whose rule caused it.
   Read that file before you propose a change to it. A group with no clear cause gets no proposal;
   name it in the report as "no cause found".

4. Propose at most 3 changes, most frequent group first. Skip a change that an open or rejected
   proposal already covers (step 1 list). For each:

 in the text as they are; never put the text in single
   quotes on the command line.

5. Report to the user in a short list: the window and the number of merges; each group (station,
   cause, count); the gate blocks per gate; each proposal id and title; and which lines should become eval cases (each
   disagreement and each revert). Do not create eval cases; Phuc does that by hand. End with
   "Open the Improve screen to approve or reject."

Do not edit any skill, agent, eval or metrics line. Do not change a proposal's status.
