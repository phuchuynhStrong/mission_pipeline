# Later fixes (T1): light plan

Design: `docs/superpowers/specs/2026-12-23-live-proof-design.md`, Part 1. Build plan: `2026-12-23-live-proof.md`, T1. T0 (the switches) is
done on this branch.

## Files

| File | Change |
|---|---|
| `scripts/later_fixes.py` (new) | rules, git reading, the result file |
| `scripts/later_fixes_test.py` (new) | temp repos and a temp `PIPELINE_HOME` |
| `scripts/mission_ops.py` | subcommand `later-fixes`, no mission argument, wiring only |
| `inbox/lib/health.mjs`, its test, `inbox/CONTRACT.md` | `readLaterFixes`, `laterFixesSummary`, key `later_fixes` of `health()` |
| `inbox/public/index.html` | one tile in the strip; a click opens the list |
| `skills/pipeline/SKILL.md` step 9, `commands/factory-weekly.md` step 1 | the two callers |

## Interfaces

- CLI: `mission_ops.py later-fixes [--days 14] [--no-fetch]` prints one JSON line
  `{"complete", "with_later_fix", "open", "unreadable", "path"}`. `later-fixes --not-a-defect <sha>` prints the full sha. Exit 3 = refused.
- `later_fixes.run(days, fetch, now) -> dict`, `later_fixes.not_a_defect(sha) -> str`, `later_fixes.summary(doc) -> dict`; error class `Refused`.
- `ROOT/later-fixes.json`:
  `{"updated", "not_a_defect": [sha], "lines": {<metrics line id>: {"days", "merged_at", "complete", "error": null|text, "fixes": [{"sha", "title", "at", "lines", "mission": id|null}]}}}`.
  `mission` null = outside the factory. The fixes keep a commit that is not a defect; each reader leaves it out of the count.
- `laterFixesSummary(lines, doc) -> {complete, with_fix, open, unreadable, pct|null, days|null, updated|null, rows: [{line_id, mission, complete, fixes}]}`.

## Rules that the design leaves open

- **Where:** the base and the default branch, for each of them that has the merge. The two are fetched into `refs/later-fixes/<branch>`.
- **When a fix came:** the time it first landed on one of them (the commit on the first-parent line that brought it in), not its commit date. So a
  fix that lands after the window cannot change a complete line.
- **Complete** needs the window to have passed and both branches to be new enough: fetched in this run, or the last
  commit is after the window end. A base that origin has deleted gets no more fixes: then the default branch decides, when it has the mission.
- **The mission's commits:** the merge commit and `merge^1..merge^2`, without what the default branch had before the merge. A rebase merge
  is an error.
- **Changes or deletes a line:** the old side of the fix diff. Added lines alone do not count. A line that the fix removes and adds
  again in a product file of the same commit only moved: it does not count. A comment line, or a line with no letter or digit, does not count.
- **Whose line:** `git blame -w` at the parent of the fix. It follows a renamed file. A line that somebody moved or copied belongs to them.
- **Product line:** the product code rule of `quality_gates`, plus style sheets (`.less` too) and `.html`.
- **Title words:** fix, hotfix, bugfix, bug, regression, revert, and their plural; "fixed" and "fixing" only as the first word after the type. A title that has the
  word only as a topic counts too; `--not-a-defect` takes it out.
- **A fix that is in two missions** belongs to the one that merged first.

## Tasks (one commit each, test first)

1. `later_fixes.py` and its test.
2. The subcommand, and the two callers in the skill and the weekly command.
3. Health: reader, tile, list, contract.
4. Real check on a copy of the metrics log, with `--no-fetch`.

## Test list

Python: merge and squash; window passed, open, and a fix that lands late; blame of a moved line and of a renamed file; a fix that only moves a
line; only added lines; tests, docs and generated files; title words; own commit; other mission or outside; a fix in two missions; two repos;
no merge commit, no mission file, no repo, no second parent, a merge that is not on the base; an old base with `--no-fetch`;
a complete line is not read again; an error keeps the older result; not-a-defect (short sha, unknown sha); a second run that ends first.
Node: no file, a broken file, counts, not-a-defect left out, a line that is gone from the log.

## Review focus

- A stale base must never close a window. A repo that cannot be read must not count as "no fix".
- The lock of `state.py` goes stale after 30 seconds and the git reading takes longer: read outside the lock, merge and replace inside it.
- Paths with spaces or other letters, diff lines that look like a file header, user git config that changes the diff form.

## Spec coverage

All of Part 1: the command, the file, not-a-defect, both callers, the tile with the open windows, the list. The baseline goes in the PR text.
