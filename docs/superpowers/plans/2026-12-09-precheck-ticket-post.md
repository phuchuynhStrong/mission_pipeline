# Plan: dev precheck results on the ticket (2026-12-09)

Decision: ~/brain/decisions.md 2026-12-09 "Dev precheck results post to the Linear ticket with no stop".
Options page: ~/brain/projects/software-factory/precheck-ticket-post-options.html (option B).
Answers: Q1 B (post alone) · Q2 every result · Q3 every walk step · Q4 tester words only · rule (a): change the autogate skill.

## File map

PR 1, a-tester repo (pbrain), branch skill/autogate-marks
- scripts/autogate/marks.ts          NEW  pure: markRect(); command: qa autogate-marks
- scripts/autogate/marks.test.ts     NEW  unit tests (vitest)
- scripts/autogate/report.ts         EDIT step type gets mark + marked; report shows the marked image when present
- scripts/autogate/report.test.ts    EDIT one test: marked image wins over the raw shot
- scripts/qa.ts                      EDIT register 'autogate-marks'
- skills/autogate/SKILL.md           EDIT step 6.4 (shot + mark at every walk step), step 7 (run autogate-marks
                                          before autogate-report), line 12 (a new Linear comment is allowed)

PR 2, mission_pipeline, branch phuchuynhStrong/ticket-post
- skills/pipeline/references/roles.md  EDIT new role "ticket post"
- skills/pipeline/SKILL.md             EDIT Roles table row; step 8b sub-step 1b; Places row
- scripts/mission_ops.py               EDIT new command comment-check (banned words)
- scripts/mission_ops_test.py          EDIT tests for comment-check
- scripts/state.py                     EDIT precheck default gets "post": ""
- scripts/state_test.py                EDIT default shape test, if one pins the keys

## Interfaces

Walk step in autogate.json (PR 1):
  { action, target, observed?, shot?, mark?: { x, y, width, height, label? }, marked? }
  - mark: logical pixels, copied from the Marionette get_interactive_elements bounds of the widget the step acts on
    or asserts on (marionette_flutter element_tree_finder.dart: bounds {x, y, width, height}).
  - walk gets screen?: { width } = logical screen width (the widest bounds with x = 0 on that screen).
  - marked: report-relative path of the drawn copy, written by autogate-marks (shots/marked/<name>.png).
  Web steps: mark from Playwright locator.boundingBox() (CSS pixels); screen.width = viewport width.

qa autogate-marks --run-id <id> --format json  (PR 1)
  - for each step with shot + mark: scale = png width / walk.screen.width; draws a red box (3 px at 1x) and a
    numbered badge with the label; writes shots/marked/<same name>; sets step.marked.
  - a step with shot and no mark: marked = shot copied as is, plus note "no mark" in the envelope.
  - renders with Playwright chromium (already a dependency): an HTML page with the PNG and one absolutely
    placed box, screenshot of the page at the PNG size. No new dependency.
  - envelope: { marked: n, unmarked: n, missing: [shot...] }.

Role "ticket post" (PR 2), claude, sonnet, effort medium, worktree = the mission worktree
  Inputs: {TICKET}, {results_dir} (the folder of the precheck report.html), {comment_path} = <files>/ticket-comment.md,
          {post_path} = <files>/ticket-post.json.
  Steps: read autogate.json; write {comment_path} in tester words; run
         mission_ops.py comment-check <slug> <id> (must print pass); upload each marked image with the Linear MCP
         prepare_file_upload + curl PUT, one at a time; put the image markdown in the comment; post with
         orca linear comment add <TICKET> --body-file {comment_path} --json; write {post_path} {commentId, url, images}.
  Never edits or deletes a comment. One post per precheck run: if {post_path} exists, do nothing.
  Reports: body POSTED: <url> or failed with the error.

Comment shape (tester words, no code words, no pipeline words):
  ## Dev check results
  Gate line in plain words (All checks passed / Some checks failed / Some checks could not run)
  Table: Check | Result  (one row per walk case; one row "Unit tests: n of m pass, each failed before the change")
  Per case: heading with the case expected text, then each step: action, what the app showed, the marked image.
  "Not checked:" line from notVerified.

mission_ops.py comment-check <slug> <id>
  Reads <files>/ticket-comment.md. Exit 1 with one line per hit when it holds a banned word (case-insensitive,
  whole word): orca, pipeline, agent, agents, worker, coordinator, mission, claude, dispatch, autogate, marionette,
  ~/.claude, run_, ctx_, term_. Prints pass on exit 0. Exit 3 when the file is missing.

SKILL.md 8b, new sub-step 1b (after the precheck worker_done, before any gate branch):
  gate word SKIPPED → no post. Else start "ticket post", stages.precheck.post=active; on worker_done:
  POSTED → stages.precheck.post=<url>, events+="results posted to the ticket"; failed → stages.precheck.post=failed,
  notice, go on. The post never blocks the gate branch; run it and the gate branch in the same turn.

## Task order
1. PR 1: marks.ts pure function + tests (red, then green).
2. PR 1: autogate-marks command + qa.ts + report.ts marked image + tests; npm run test:unit (marks, report).
3. PR 1: SKILL.md edits.
4. PR 2: comment-check + tests (red, then green); state default.
5. PR 2: roles.md role; SKILL.md 8b + table + Places; allowlist_test passes.
6. Both PRs open; merge is Phuc's.
7. First real run: one mission. Check: boxes sit on the right widget; the upload works from a worker.

## Review focus (inputs not pinned down)
- screen.width missing or wrong → boxes off by the scale. autogate-marks refuses a mark when the box falls
  outside the PNG.
- Shots taken after a scroll: bounds are for the screen at the time of the shot; the walk must read
  get_interactive_elements right before take_screenshots.
- Login screens: no shot (SKILL.md line 18 stays).
- Ticket missing (mission with no ticket) → 8b already skips precheck.
- Linear signed URL expires in 60 s: upload one file at a time.
- Worker permissions in the mission worktree: curl, orca linear comment add and the Linear MCP may prompt.
  Nobody answers a worker prompt: UNKNOWN until the first run.

## Tests
- marks: scale from PNG width; box clamp; refuse a box outside the PNG; label text escaped; step with no mark.
- report: marked image shown when the file exists; raw shot otherwise.
- comment-check: pass; each banned word found; word inside another word not found (e.g. "agentic" is a hit? no:
  whole word only); missing file exit 3.
- allowlist_test: still passes (no new coordinator command outside mission_ops.py).

## Spec coverage
- Q1 B: role posts with no stop (8b 1b). · Q2: every gate word except SKIPPED posts. · Q3: every walk step has a
  shot and a mark (SKILL.md 6.4). · Q4: tester words + comment-check guard. · rule (a): autogate skill changed.
