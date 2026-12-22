# One wave of checks: light plan (T5)

Spec: `docs/superpowers/specs/2026-12-23-live-proof-design.md`, Part 4a. Shared names: `docs/superpowers/plans/2026-12-23-live-proof.md`.

## File map

| File | Change |
|---|---|
| `scripts/wave.py` (new) | pure rules, then the commands that use them (`mission_ops.py` passes itself in) |
| `scripts/wave_test.py` (new) | rules without files; commands on a temp repo, a temp home and a fake `gh` |
| `scripts/mission_ops.py` | `pr-create --draft --scope`; one line that adds the commands of `wave.py` |
| `scripts/allowlist_test.py` | the commands of `wave.md` are checked too (no new allow rule: `mission_ops.py` is one prefix) |
| `references/wave.md` (new), `SKILL.md` | the coordinator steps; one bullet under Flow switches |

## State

`wave = {"head", "open": [gate], "results": {gate: {"verdict", "report"}}}` as fixed, plus: `at` (start of the wave), `gates` ({gate:
{"at", "again"}}: start time and "was started a second time"), `end` (empty while the wave runs; then `pass`, `fix`, `merged`, ...),
and in a result `line` (the one line of the worker) and `text` (words of the owner).
`open` holds `ui_review` from the start; it can begin only when `precheck` is not open any more.
Defaults for all missions: `ROOT/wave.json` = `{"draft_pr": true, "live_devices": 1}`.

## Rules (pure)

- `verdict_of(gate, word) -> str`: the first word of a worker's body to one of pass, fix, needs_user, stop, retry, skipped, none, unknown, failed. A word that the gate cannot say: ValueError.
- `outcome(wave, head) -> (word, gates)`: `wait` while a gate is open; then `card` (needs_user, stop, failed), `fix`, `old` (all passed, but the branch has a newer commit), `pass`. `ended` when `end` is set.
- `after_precheck(verdict, doc) -> bool`: are there pictures for the UI/UX review.
- `late(wave, now) -> [gate]`: open longer than its limit (review 90 min, ui_code 60, greptile 90, precheck 240, ui_review 90).
- `belongs(m, wave, dispatch) -> bool`: the lane of this worker started in this wave.
- `split(ids, n) -> [[id]]`, `join(parts) -> doc`: the joined doc has the form of one precheck JSON; its gate comes from `precheck_verdict`.

## Commands (`mission_ops.py <cmd> <slug> <id>`)

Result line and exit code, also printed by `wave-store`, `wave-accept` and `wave-again`: 0 `pass`, 4 `wait`, 5 `card`, 6 `fix`, 7 `old`, 8 `ended`, 9 `again`, 10 `not stored` (a verdict for an older commit).

1. `wave-config [name=value]...` (no mission).
2. `wave-start`: runs `gate-needed` for each gate, writes `wave`. The same head and no end: prints the wave that runs, changes nothing.
3. `wave-store --gate G --verdict W (--dispatch D | --head SHA) [--report P] [--line L] [--json F] [--user-text T]`: one verdict under a file lock. A pass is stored as `<gate>passed_head` at once, with the head of the wave.
4. `wave-greptile`: `greptile-wait`, twice when GitHub gives no answer; its line names the head that it waited for.
5. `wave-result`, `wave-accept`, `wave-again --gate G`, `wave-fix [--user-text T]` (one `gate-block` with all reports; the second call writes nothing), `wave-end --reason R`, `wave-watch` (background: exit 0 the wave is over, 5 a gate is late).
6. `precheck-split`, `precheck-part --part K (--json F | --missing WHY) [--dispatch D]`.
7. `pr-create --draft --scope S`, `pr-text --scope S`, `pr-ready` (refused when the wave has not passed on the newest commit).

## Tasks, one commit each

1. The rules of a wave. 2. The commands of a wave, with config. 3. Draft PR, PR text, ready. 4. Cases over several devices. 5. `wave.md`, bullet, allowlist test.

## Test list

- Acts only at the end; three reports with a change → one fix request that names all three; one owner stop → one card.
- **Waits for ever:** a dead worker is late after its limit and the watch says so; `failed` starts a gate once more, then it is a card; a precheck that left no pictures closes `ui_review`; an absent part closes with a reason.
- **Older commit:** a verdict of a worker of the wave before is refused; `--head` of another commit is refused; a pass with a newer commit is `old`; `pr-ready` refuses it.
- Two `wave-store` at the same time are both kept (parallel processes). Second start on the same head changes nothing.
- A gate that passed in a wave with a fix is not run again after a change of docs only.
- `retry` of the precheck once, then a card. Accept passes the gates of the card, but the review goes to a fix round.
- Greptile wrote nothing on a draft: not passed, and it is asked again after ready. On a normal PR: `none`, final.
- Split and join: ids once each, missing part, broken part, a case with no row, a failed case in one part, RED of one part.
- Switch off: `pr-create` makes the same `gh` call as today; `wave-start` refuses.

## Review focus (inputs that the design does not name)

- A user request, a changed choice or a merge during the wave. A worker that answers twice, or after it was replaced.
- A `state.py set` between load and save of `wave-store`: the lock covers the wave commands only, so `wave.md` runs state commands one after the other.
- A mission with no ticket (no precheck), no UI file, or every gate skipped (the wave passes at once).
- Greptile that writes only after `gh pr ready`.

## Spec coverage

| Part 4a | Where |
|---|---|
| draft PR, all checks in one step on one commit | `pr-create --draft`, `wave-start` |
| UI/UX review when the precheck ends | `outcome`, `after_precheck` |
| store each verdict, act at the end, one card, one fix round | `wave-store`, `wave-result`, `wave-fix` |
| gate-needed after the fix | `wave-start` |
| PR text, `gh pr ready`, owner page, risk gate | `pr-text`, `pr-ready`, `wave.md` |
| Greptile may ignore drafts | `wave-config draft_pr=off`, the second Greptile wait |
| `live_devices` | `precheck-split`, `precheck-part` |
