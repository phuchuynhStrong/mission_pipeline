---
description: Weekly factory summary, started by hand - read the metrics log, group failures, propose up to 3 skill changes for the Improve screen
argument-hint: "[days, default 7]"
---

Write the weekly factory summary. You start it by hand or from the Factory Inbox ("Run Weekly Audit").
You propose changes; you never apply one directly. Phuc approves, rejects, or clicks "Approve & Run Mission"
on the Improve screen of the factory inbox (`/inbox`) to dispatch a standard PR mission for review.

Words: ASD-STE100 (short sentences, one idea each, active voice, no "likely" or "probably").

1. Count the later fixes, then read the log. `<days>` is the argument, default 7. The first command can take a few
   minutes: give it a timeout of 10 minutes. When it fails, name the error in the report and go on.

   ```
   python3 -I ${CLAUDE_PLUGIN_ROOT}/scripts/mission_ops.py later-fixes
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
     --target <absolute path of the file to change> --diff <absolute path of the .diff> \
     [--draft-eval <absolute path of draft eval file>]
   ```

   The quoted heredocs keep quotes and `$` in the text as they are; never put the text in single
   quotes on the command line.

5. Compare the two precheck methods (A/B test, autogate vs wb-ai-check; all merges, not only the window):

   ```
   python3 -I ${CLAUDE_PLUGIN_ROOT}/scripts/state.py metrics precheck-compare
   python3 -I ${CLAUDE_PLUGIN_ROOT}/scripts/state.py metrics precheck-compare --surface field
   python3 -I ${CLAUDE_PLUGIN_ROOT}/scripts/state.py metrics precheck-compare --kind feature
   ```

   Copy the first table into the report as it is. Say which method leads on bugs per hour, coverage,
   QA escapes and median time, and the run count of each. With fewer than 5 runs for a method, say
   "too few runs to compare" for it. A line with `precheck.qa_escapes` null has no QA result yet: name
   those lines, so Phuc can fill the QA escapes box on the Health screen. Do not propose to drop a method
   from this step; the A/B test runs until Phuc ends it.

6. (Optional visual report) Write a Page Spec starting from the `weekly-report` recipe into the
   weekly folder from step 4 (`weekly-report.spec.yaml`) and compile it to `weekly-report.html`
   via `python3 -I ${CLAUDE_PLUGIN_ROOT}/scripts/render.py compile` so it can be viewed in the
   Factory Inbox reader.

7. For every disagreement (agent vs. Phuc risk, validate verdict `wrong`) and every revert in the
   window, write a lightweight draft eval fixture under `~/brain/evals/drafts/<YYYY-MM-DD>-<line-id>.md`
   (include the line id, mission title, station, expected outcome, and trace paths; never overwrite
   live eval suites). Attach `--draft-eval` to any related proposal in step 4.

8. Report to the user in a short list: the window and the number of merges; each group (station,
   cause, count); the gate blocks per gate; the precheck A/B table (step 5);
   the missions with a later fix (`with_later_fix` of `complete`, and the `open` windows, from step 1;
   below 10 `complete` say "too few closed windows" and give no share); when `unreadable` is not 0, each unreadable mission
   with its reason (the entries of the file `path` from step 1 whose `error` is not null); each proposal id and title;
   and the draft eval paths written in step 7. End with
   "Open the Improve screen to approve, dispatch a mission, or reject."

Do not edit any skill, agent, live eval suite, or metrics line. Do not change a proposal's status.
