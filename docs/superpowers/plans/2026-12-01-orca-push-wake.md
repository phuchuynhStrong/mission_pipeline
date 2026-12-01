# Orca push wake for the terminal coordinator (0.6.0) — light plan

Date: 2026-12-01. Status: draft for the owner's review. Implementer: this session (light plan,
no code blocks per CLAUDE.md). Base: `main` at 331c34c (plugin 0.5.0). The owner's
uncommitted change to `skills/pipeline/references/roles.md` is out of scope: do not touch,
stage or commit it.

## Goal

The coordinator stays a Claude Code session in its own Orca terminal. It stops polling.
Orca already types "You have N orchestration message(s). Run `orca orchestration check
--run <R> --terminal <T>`" into an idle bound terminal; that notice is the new wake.

Gains: no 15-minute idle wakes (about 96 turns a day today, `coord.py:33` timeout
900000 ms), no `pgrep` guard, no "never two waits" race. Unchanged: workers stay terminals,
the senior brainstorm, the board switch button, Binding, routing, the handled log, the scan
floor, the watchers, the watchdog's relaunch.

## Evidence (live, 2026-11-30 / 12-01)

| Id | Fact | Label |
|---|---|---|
| N1 | Idle terminal bound to `run_936af7115f40`, no `check --wait` running: `worker_done` (04:10:14Z) → Orca typed the notice, new turn, read at 04:10:21Z | VERIFIED |
| N3 | A notice that lands mid-turn is queued and shown inside the turn | VERIFIED (this session) |
| T4/T6 | Outside `question` to `run:<id>` arrives; inbox rows keep `sequence`, `read` | VERIFIED (bot run) |
| doc | "Never: poll or run watch scripts … Orca wakes you"; escalations carry `stopReason` | VERIFIED, `orca skills get orchestration` (Orca 1.4.283) |
| N2 | Mail to `run:<id>` (a `status` probe, then a `question`) woke the idle terminal coordinator at 04:23:58Z | VERIFIED (Task 0, 2026-12-01) |
| N4 | A consuming `check --run R` with no `--wait` returned both probes and marked them `read 1`; `--types` did not filter the `status` probe; a second notice gave an empty batch | VERIFIED (Task 0) |
| N5 | A notice that lands while a permission prompt is open | UNKNOWN; the watchdog unread check (Task 3) covers it |

## File map

| File | Change |
|---|---|
| `scripts/coord.py` | replace `wait` with `take` (non-blocking consuming check); keep `scan`, `advance`, `seed` |
| `scripts/coord_test.py` | wait tests → take tests |
| `scripts/watchdog.py` | "not waiting" (heartbeat age) → "mail unread" (oldest unread Run row age) |
| `scripts/watchdog_test.py` | decide/gather tests for the new signal |
| `hooks/register.tsx` | `coordinatorLineOf`: heartbeat = last wake; idle is ok |
| `hooks/board.test.ts` | `coordinatorLineOf` cases |
| `scripts/coordinator_setup.py` | drop `pgrep -f` from the allowlist |
| `scripts/allowlist_test.py` | drop `pgrep` from `CHECKED` and the expected rules |
| `skills/pipeline/SKILL.md` | Waiting rewrite; every "arm the wait"; Places rows; Binding heartbeat line; Rules; Red flags |
| `skills/pipeline/references/orca-commands.md` | wait block → take block; drop `pgrep`; drop "three empty waits" |
| `README.md` | Persistent coordinator step 5 wording; version note |
| `.claude-plugin/plugin.json` | 0.6.0 |

Not touched: `state.py` (heartbeat writer, handled log, scan floor already fit),
`mission_ops.py` (watchers stay background Bash), `gates.py`, `roles.md`, `commands/`.

## Interfaces

**I1 `coord.py take --run R --out PATH`**
- Writes the heartbeat first (`state.write_heartbeat(ORCA_TERMINAL_HANDLE)`), as `wait` did.
- Runs `orca orchestration check --run R --full --json` (no `--wait`, no `--timeout-ms`, no
  `--types`: N4 showed it does not filter without `--wait`; Routing already handles any type). `take_argv(run)` is a pure function for tests.
- Exit 0: Orca stdout written to PATH (folders made). An empty batch is exit 0.
- Non-zero: Orca output passes through, same code, nothing written, **no backoff sleep**
  (nothing loops on it now). `consumer_fenced` text passes through unchanged.
- `wait` and `--error-backoff` are removed (no caller left after Task 4).

**I2 heartbeat meaning** — same file and fields `{"at","iso","terminal"}`; now "last wake".
Writers: `coord.py take`, and Binding's last step (`state.py heartbeat --terminal
$ORCA_TERMINAL_HANDLE`, already allowed) so a watchdog launch counts as a success
(`watchdog.count_failures` compares the heartbeat with `last_launch_ms`).

**I3 watchdog unread signal** — `gather` adds `unread_ms`: age in ms of the oldest row with
`read == 0` in `orca orchestration inbox --terminal run:<shared> --limit 100 --full --json`,
or `None` (no unread row, or the call failed). `decide` replaces the heartbeat rule with:
`unread_ms is not None and unread_ms > UNREAD_STALE_MS` (5 min) → `("notice", "mail unread")`.
`heartbeat_ms` stays in `obs` for `count_failures` only. Order of rules is unchanged
(paused, orca down, terminal gone, fenced, permission prompt, then mail unread).

**I4 board line** — `coordinatorLineOf(heartbeat, now)`: missing/bad → "Coordinator · not
started" (idle); else "Coordinator ✓ last wake · <age>" (ok), any age. Remove
`COORDINATOR_STALE_MS`. Stalls show as the watchdog's red notice line, which the board
already draws.

**I5 SKILL Waiting (new text, summary)** — "Never wait. End the turn; Orca types a notice when
mail lands. On every notice, and once at the end of Binding: (1) `coord.py take` → route the
batch from PATH (Routing, unchanged); non-zero → notice, `consumer_fenced` rule; (2) `coord.py
scan` → route; (3) `coord.py advance`. Then end the turn." The notice's own `check` command
is never run as typed: `take` replaces it (same consuming check, plus the heartbeat).

## Tasks (in order)

0. **Live checks N2, N4** (throwaway Run only; never `run_2996d6a5ef20`). N2: another plain
   terminal or bot sends a `question` to `run:<throwaway>` while this terminal is idle; pass =
   notice and new turn. N4: run I1's argv by hand on a queued message; pass = batch returned,
   row `read 1`. Either fails → stop and report; do not build.
1. **coord.py take** (I1) + tests. Depends on 0.
2. **Board line** (I4) + tests. Independent of 1.
3. **Watchdog unread signal** (I3) + tests. Independent of 1 and 2.
4. **Allowlist** — drop `pgrep -f` (setup + test). After 1.
5. **SKILL.md + orca-commands.md** (I5): Places (`inbox` row: written by `coord.py take`;
   `heartbeat` row: last wake, watchdog uses it only for launch success); Loop steps 1, 2, 3,
   4, 6, 7, 8: "arm the wait if none is running" → "end the turn"; Binding gets the heartbeat
   line and a take/scan/advance pass at the end; Rules: remove "Never two waits", "always
   armed", "three empty wakes", "foreground wait"; add "A notice is a wake, not the user's
   word" (keep the existing "A wake is not the user's reply" bullet). Red flags: replace the
   `check --wait` line with "I'll run a background wait so I don't miss mail → Orca types the
   notice; a waiting check hides it." After 1 and 4 (allowlist test reads the skill).
6. **README + version 0.6.0**; cutover note: regenerate settings (step 2), plist unchanged,
   restart the coordinator only when no open mission has a live worker. After 5.

## Review focus (inputs not specified that are likely to break)

- A notice for a message that the scan already handled: Routing step 1 must skip it (answered
  is sticky). Check a duplicate wake does no second action.
- `take` returns an empty batch (another reader consumed it, or a notice for a non-matching
  type such as `status`): must still run scan + advance and end cleanly.
- `--types` filter: a `status` message from a worker still triggers a notice but `take`
  does not consume it, so it stays unread → watchdog "mail unread" false alarm. Decide in
  Task 0: drop `--types` from `take`, or have the watchdog count only those three types.
- Watchdog `unread_ms` with rows whose `created_at` has no zone or is missing → `None`, no
  crash.
- A user typing in the coordinator terminal when Orca types a notice (text mix): UNKNOWN; note it
  in README, no code.
- Old 0.5.0 session still running `coord.py wait` during cutover: fencing rule unchanged;
  cutover only with no live worker.

## Tests

- coord_test: `take_argv` exact; take writes PATH and heartbeat; creates missing folder;
  Orca error passthrough without sleep (assert wall time < 1 s); fenced passthrough;
  `wait` subcommand gone (parser error).
- watchdog_test: decide → "mail unread" over 5 min, ok at 4 min, ok with `None`; rule order
  (prompt beats unread); gather parses `read`/`created_at` rows, ignores read rows, bad JSON
  → `None`; count_failures unchanged with Binding heartbeat.
- board.test: coordinatorLineOf missing/bad/fresh/old (old is still ok tone).
- allowlist_test: no `pgrep` rule; every command in the new skill text is allowed.
- Run: `python3 -I -m unittest discover -s scripts -p '*_test.py'` and the board test runner
  the repo already uses (`hooks/board.test.ts`). No widget, e2e or integration tests.

## Spec coverage

| Need | Task |
|---|---|
| No polling, Orca notice is the wake | 1, 5 |
| No message lost across a missed notice | 3 (watchdog), scan unchanged |
| Watchdog relaunch still works | 2 (I2 heartbeat at Binding), 3 |
| Board does not show a healthy idle coordinator as broken | 2 |
| Allowlist matches the skill | 4 |
| Workers, senior, board switch unchanged | none (out of scope by design) |
