# Epic missions Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: superpowers:executing-plans (native: Claude implements in this session). Steps use `- [ ]`.

**Goal:** `/pipeline <epic>` makes one mission per child, orders them by Linear links and plan file overlap, releases waiting children on merge, and shows epics on the board and in the factory inbox.

**Architecture:** `state.py epic ...` owns a new epic record (`ROOT/epics/<slug>/<id>.json`) and the order logic (validate, loop check, ready list). The coordinator skill text drives it; the coordinator reads only exit codes and printed ids. The board and the inbox read epic records next to missions and group child rows.

**Tech Stack:** Python 3 stdlib (state.py, mission_ops.py, unittest), TSX hook (claude-code mod API, `claude plugin test .`), Node ESM (inbox, `node --test`), skill markdown.

**Spec:** `docs/superpowers/specs/2026-12-10-epic-missions-design.md`

## Global Constraints

- One epic = one repo, one base branch. Direct children only.
- Kept child states: `triage`, `backlog`, `unstarted`. Skipped: `completed`, `canceled`, `duplicate`.
- A wait is met only by `merged: true` on the awaited mission (set in the step that sets `stage=merged`).
- Overlap ignore list: `*.g.dart`, `*.freezed.dart`, `*.mocks.dart`, `pubspec.lock`, `package-lock.json`, `yarn.lock`.
- New stations: `recheck`, `epic_wait` — in state.py `STATIONS` and inbox/lib/items.mjs `STATIONS` (same order, appended).
- New stage names: `queue`, `recheck`; board words `queue`, `chk`.
- `epics` joins every skip list of folders that are not repos.
- A mission with no `epic` keeps exactly today's fields.
- Tests: unit only (no widget, e2e, integration). Baseline: state_test 110 OK, inbox 76 pass, board 37 pass.

## Review Focus

1. An epic record half-written or bad JSON → board and inbox skip it, never crash (test in T3, T4).
2. A child aborted before the order → `epic status` counts it as settled; apply-order rejects waits to it (T1).
3. Order JSON with a child missing, an unknown id, a self wait, a loop, or a wait on a joined (already running) child → exit 3, nothing written (T1).
4. A waited-for mission aborted or done without merge → `epic ready` never releases the waiter; `epic blocked` lists it (T1).
5. Board hotkeys after grouping follow display order, header lines get none (T3).

---

## File map

| File | Task | Change |
|---|---|---|
| scripts/state.py | T1 | `STAGES` + queue, recheck; `NOT_SLUGS` + epics; `STATIONS` + recheck, epic_wait; `new --epic`; `epic` sub-commands |
| scripts/state_test.py | T1 | `EpicTest` class |
| scripts/mission_ops.py, mission_ops_test.py | T2 | `fetch-base` step |
| types/index.d.ts | T3 | `Mission.epic/waits_for/merged`, `Epic` type, stage names |
| hooks/register.tsx, hooks/board.test.ts | T3 | read epics, `boardLinesOf`, header line, stage words |
| inbox/lib/epic.mjs (new), inbox/test/epic.test.mjs (new) | T4 | read/view/waves/detail |
| inbox/lib/overview.mjs, mission.mjs, items.mjs, server.mjs, CONTRACT.md, tests | T4 | `epics` in /api/state, skip list, route, stations |
| inbox/public/index.html | T5 | Epics filter, grouped rows, epic page, crumb chip, labels |
| skills/pipeline/SKILL.md, references/roles.md, README.md | T6 | loop text, roles orderer + plan re-check |

## Task order

T1 → T2 → T3 → T4 → T5 → T6. T3 and T4 consume only the JSON shapes T1 writes.

---

### Task 1: state.py epic record and order logic

**Interfaces — Produces (CLI):**
- `state.py new ... --epic <eid>` → mission gains `epic`, `waits_for: []`, `merged: false`, `stages.queue {status:"pending"}`, `stages.recheck {status:"pending", worker:"", path:"", verdict:""}`.
- `state.py epic new <slug> <eid> --run-id R [--ticket T] [--title S] [--repo P] [--base-branch B] --children a,b,c` → writes `ROOT/epics/<slug>/<eid>.json`:
  `{id, ticket, title, repo, repo_slug, base_branch, run_id, children:[...], status:"planning", order:{path:"", json_path:"", dispatch:"", applied_at:""}, created, updated, events:[{at,text}]}`. Exists → exit 1 "exists: <path>".
- `state.py epic set <slug> <eid> k=v... events+=text` → same pair rules as `set`.
- `state.py epic show <slug> <eid>` → JSON. `epic path` → path. `epic list [--all]` → `<slug>/<eid>  status=<s>  children=<n>` (done/aborted hidden without --all).
- `state.py epic status <slug> <eid>` → `all-planned` or `waiting <n>` (n = children whose mission stage is in read/validate/scope/spec/plan, or whose file is missing).
- `state.py epic apply-order <slug> <eid> (<order.json> | --serial)` → writes each open child's `waits_for`, `epic.status=building`, `order.applied_at`; prints `<n> waits`. Exit 3 + one reason line on: child missing from JSON, unknown id, self wait, loop, wait on an aborted child, waits given to a child past `queue` (joined). `--serial`: each non-aborted child, in `children` order, waits for the one before it (joined children never wait; the chain skips them as waiters).
- `state.py epic ready <slug> <eid>` → one mission id per line: stage `queue`, `stages.queue.status` active, every `waits_for` mission has `merged: true`. Empty when epic not `building`.
- `state.py epic blocked <slug> <eid>` → `<waiter> <awaited> <stage>` per wait whose awaited mission is `aborted`, or `done` with no `merged: true`.
- `epics` in `NOT_SLUGS`; `list`, `open_missions` skip it.

- [ ] Step 1: tests in `EpicTest`: new/exists; new mission without `--epic` has no `epic`, `waits_for`, `queue` keys; with `--epic` has them; `status` waiting/all-planned (aborted child and a child at `build` count as planned); apply-order: good JSON writes waits and prints `1 waits`; each bad case exit 3 and no mission changed; `--serial` chain a→b→c gives b:[a], c:[b]; ready: met, unmet, merged false, epic not building; blocked: aborted and done-without-merge; `list` skips `epics`.
- [ ] Step 2: run `python3 -I scripts/state_test.py EpicTest` → FAIL.
- [ ] Step 3: implement; loop check by DFS over the proposed waits.
- [ ] Step 4: `python3 -I scripts/state_test.py` → all OK (110 + new).
- [ ] Step 5: commit `state: epic record, order checks, ready and blocked lists`.

### Task 2: mission_ops fetch-base

**Produces:** `mission_ops.py fetch-base <slug> <id>` → `git -C <repo> fetch origin <base_branch>`, prints `origin/<base>`. Non-zero git exit → exit 1 with git stderr. The coordinator passes the printed ref to `orca worktree create --base-branch` for a child with waits (closes the spec UNKNOWN: no step fetches today; grep of mission_ops.py and SKILL.md for `fetch` finds none).

- [ ] Step 1: test with a temp bare remote + clone: a commit pushed to the remote after the clone is reachable from `origin/<base>` after fetch-base; missing remote branch → exit 1.
- [ ] Step 2–4: fail, implement (same style as `cmd_push`), pass (`python3 -I scripts/mission_ops_test.py`).
- [ ] Step 5: commit `mission_ops: fetch-base for released epic children`.

### Task 3: board grouping

**Consumes:** T1 JSON shapes. **Produces:**
- types: `Mission.epic?: string; waits_for?: string[]; merged?: boolean`; `Epic = {id, ticket, title, repo_slug, status, children: string[], updated?}`; stage names `queue`, `recheck`.
- `STAGES` gains `queue` after `plan` and `recheck` after `worktree`; `STAGE_WORD.recheck = 'chk'`.
- `export type BoardLine = { kind: 'epic'; id: string; text: string } | { kind: 'row'; row: Row; indent: boolean }`
- `export function epicHeaderOf(e: Epic, kids: Mission[]): string` → `▸ <TICKET> epic  <m>/<n> merged · <k> waits · <word>`; m = kids with `merged`, n = children count, k = kids at stage `queue` with non-empty `waits_for`; word: planning→`planning`, ordering→`ordering`, building→`order ready`.
- `export function boardLinesOf(list: Mission[], epics: Epic[], now: number): BoardLine[]` → rowsOf order; a row whose mission has an `epic` found in `epics` is pulled into its group at the position of the group's first (most urgent) row; header first, kids indented; hotkeys 1..9 re-given in final display order to rows with a terminal; an epic with no open child gives no header.
- `load()` skips dir `epics` as a repo and reads `epics/<slug>/*.json` into an epic cache (bad JSON skipped). Pane draws header lines (magenta, no button) and indents kid rows by 2.

- [ ] Step 1: tests: stage words `queue`/`chk`; `epicHeaderOf` counts; `boardLinesOf` grouping + sort + hotkeys skip header + no header for an epic with only closed kids + a mission whose epic file is missing stays a plain row; pane test with an `epics/<slug>/<id>.json` file in the state folder draws the header and no row for the epic file.
- [ ] Step 2–4: `claude plugin test .` FAIL → implement → PASS (37 + new).
- [ ] Step 5: commit `board: group epic children under an epic line`.

### Task 4: inbox data and route

**Produces:**
- `inbox/lib/epic.mjs`: `readEpics(home, nowMs) → raw[]` (open + done/aborted within RECENT_MS); `epicView(e, missionViews) → {repo_slug, id, ticket, title, status, children:[{id, ticket, title, stage, merged, waits_for}], merged, waits, updated, terminal}`; `wavesOf(children) → Map<id, number>` (1 + longest chain of waits_for inside the epic; unknown ids ignored; a loop does not hang: cap at children.length); `epicDetail(slug, id, {home}) → null | {epic, events, order: {waits:[{from,to,why}], ready:boolean}, waves:{[id]:n}, artifacts:[{label,kind:"path",value}]}` reading `files/<slug>/<eid>/order.json` when present (`why` per waiter).
- missionView gains `epic`, `waits_for`, `merged`.
- `overview()` returns `epics: epicView[]`.
- `NOT_MISSION_DIRS` and mission.mjs skip list gain `epics`; `items.mjs STATIONS` gain `recheck`, `epic_wait`.
- server: `GET /api/epics/<slug>/<id>` → 200 epicDetail | 404 | 405 (same guards as missions route).
- CONTRACT.md: both additions.

- [ ] Step 1: tests (epic.test.mjs, overview/server tests): waves for none/chain/fork/missing order.json/loop; overview `epics` + 14-day rule + `epics` dir not a mission; bad epic JSON skipped; route 200/404/405/403.
- [ ] Step 2–4: `node --test inbox/test/*.test.mjs` FAIL → implement → PASS.
- [ ] Step 5: commit `inbox: epics in state, epic detail route`.

### Task 5: inbox page

**Consumes:** T4 `state.epics`, `/api/epics/...`. **Produces (page only, no tests per rules — logic lives in T4):**
- Route `#/e/<slug>/<id>` → view `epic` (new section `v-epic`, reuses crumb/split/feed/tabs classes).
- Missions: filter `["epics","Epics", ...]`; in All, epic rows (icon ▾, chips `epic`, `m/n merged`, `k waits` accent when >0) followed by their kids as `mrow ind`; a kid shows only under its epic in All; other filters unchanged. Kid chip `waits <TICKET>` (accent) at stage `queue`.
- Epic page: crumb (Missions ›, icon, ticket, title, `epic`, `m/n merged`, order.html path chip when listed in artifacts); feed = events; tabs Order (SVG: column per wave, box per child with ticket · stage word and one small line, arrow per wait with `why`; boxes merged/moving/waiting dashed; "order not ready" when no order), Missions (kid `mrow` list), Metadata (kv).
- Mission page crumb: chip `epic <TICKET>` linking `#/e/...` when `m.epic`.
- `STATION` labels: `recheck: "Plan re-check"`, `epic_wait: "Epic wait"`; `STAGES` + queue, recheck.

- [ ] Step 1: implement. Step 2: start server on a temp PIPELINE_HOME with sample epic + 3 missions + order.json, headless Chrome screenshots of Missions and the epic page; look at them. Step 3: commit `inbox page: epic rows and epic page`.

### Task 6: skill and roles

**Produces (text):** SKILL.md — Intake epic branch (6.1), Places rows (epic record, epic files dir `files/<slug>/<eid>/`: epic.md, relations.json, order.json, order.html), step 4 end → `queue` for epic children, Order (6.3) with retry then `--serial`, Release (6.4) with fetch-base + worktree + recheck, Re-check outcomes (6.5), merged path sets `merged=true` and runs `epic ready` + `epic blocked`, Binding step 7 re-arm for building epics, Finish/Abort of epic, Outside asks status + start/stop epic, State vocabulary, plan mode refuses epics, Red flags (never read order.json). roles.md — `orderer`, `plan re-check` in the planner's style; Roles table rows. README file list.

- [ ] Step 1: write. Step 2: `grep` that every `state.py epic` sub-command named in SKILL.md exists in `state.py epic --help`. Step 3: commit `pipeline skill: epic intake, order, release, re-check`.

## Spec coverage

6.1→T1,T6 · 6.2→T1,T3 · 6.3→T1,T6 · 6.4→T1,T2,T6 · 6.5→T6 · 6.6→T1,T6 · 6.7→T6 · 6.8→T3,T4,T5 · 8 tests→T1,T3,T4 · 9 UNKNOWN fetch→T2.

## Final

All three suites green; one Opus review of the whole branch (`git diff main...`); then report.
