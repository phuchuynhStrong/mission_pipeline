# Phase 2 — Health and Improve (light plan)

Design: ~/brain/projects/software-factory/factory-inbox-design.html "Phase 2" and agents-display-warp.html screen 3.
Decisions: ~/brain/decisions.md 2026-12-09 "Metrics log" fields, "Metrics log use" (only the log line is automatic;
the weekly summary, eval cases and eval runs start by hand).

## File map
| File | Change |
|---|---|
| scripts/state.py | `metrics add|set|list`, `proposal add|decide|list`; `proposals` is not a mission folder |
| scripts/state_test.py | MetricsTest, ProposalTest |
| inbox/lib/health.mjs (new) | read/fold log, set field, summary numbers, failure groups, eval scores, proposals |
| inbox/server.mjs | GET /api/health, GET /api/proposals, POST /api/metrics/<id>/set, POST /api/proposals/<id>/decide |
| inbox/public/index.html | Health and Improve screens replace the placeholders |
| inbox/test/health.test.mjs (new), server.test.mjs | tests |
| skills/pipeline/SKILL.md, references/orca-commands.md | Finish step 5 writes the metrics line |
| commands/factory-weekly.md (new) | weekly summary by hand → proposals |
| inbox/CONTRACT.md, README.md | docs |

## Choices made without a separate decision (flag to Phuc)
- Log path `<PIPELINE_HOME>/metrics.jsonl` (next to the missions; the server already watches that folder).
- Trace in each line = mission file + files folder (Warp lesson 3 in its smallest form); the mission page is the trace view.
- Tokens: no source yet → null; the strip shows agent minutes (from lanes) until a line has tokens.
- Validate and risk gate stations are not built → their fields stay null until those stations exist; Phuc fills
  his own risk level and verdicts on the Health screen.

## Review focus
- Python and Node fold the log the same way (field table duplicated in both: keep them equal).
- `set` rows from two writers at the same time: both append one short line (O_APPEND).
- Finish runs `metrics add` before `done`, so lanes are still present; a second run for the same merge writes nothing.
- XSS on the new screens: text nodes only; proposal text comes from Claude and is untrusted.
