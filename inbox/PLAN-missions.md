# Missions view (Warp-style) — light plan

Design: ~/brain/projects/software-factory/agents-display-warp.html. Decisions: ~/brain/decisions.md 2026-12-09
"Factory inbox agents display" (done/aborted of the last 14 days; timeline from a structured `lane` field).

## File map
| File | Change |
|---|---|
| scripts/state.py | new `lane` subcommand; `settled+=` ends an open lane; `done`/`abort` end open lanes |
| scripts/state_test.py | LaneTest class |
| inbox/lib/overview.mjs | missions: add recent done/aborted (14 days) with `terminal: true`; add `greptile` |
| inbox/lib/mission.mjs (new) | `missionDetail(slug, id, {home, listItems, now})`, `lanesFrom(events)`, `layoutTimeline(...)` (pure) |
| inbox/server.mjs | `GET /api/missions/<slug>/<id>` |
| inbox/public/index.html | left menu + hash routes: #/inbox, #/missions, #/missions/<slug>/<id>; Health/Improve shown as "phase 2" |
| inbox/test/mission.test.mjs (new), overview.test.mjs, server.test.mjs | tests |
| inbox/CONTRACT.md | lane event, missionDetail, new route |
| skills/pipeline/SKILL.md, references/orca-commands.md | coordinator runs `state.py lane ... start` after each worker-start |

## Interfaces
### Lane event (in mission `events`)
`{"at": ISO, "text": "lane start reader stopjob", "lane": {"phase": "start"|"end", "role": R, "name": N, "dispatch": D|null, "outcome": null|"succeeded"|"failed"|"closed"}}`
- `state.py lane <slug> <id> start --role R --name N [--dispatch D]` → appends a start event. Refuses (exit 3) a second open
  lane with the same dispatch (or same role+name when no dispatch).
- `state.py lane <slug> <id> end (--dispatch D | --role R --name N) [--outcome succeeded|failed]` → appends an end event for the open
  lane; exit 4 when no open lane matches.
- `state.py set ... settled+=D` → also appends an end event (outcome succeeded) when an open lane has dispatch D.
- `done` / `abort` → an end event (outcome closed) for each open lane, before the DONE/ABORTED event.
- Roles (free text, the page orders these first): reader, senior, planner, build, review, verify, greptile, autogate.

### missionDetail(slug, id) → object | null (null: no file or bad slug/id)
`{ mission: <overview mission view + terminal>, events: [{at, text}], lanes: [{role, name, dispatch, start, end|null, outcome}],
   waits: [{item_id, station, start, end|null}], artifacts: [{label, kind: "url"|"path", value}], timeline }`
- lanes: pair start/end events by dispatch, else by role+name; an end with no start is ignored.
- waits: items of this mission: created → answer.at, else (closed) updated, else null (open).
- artifacts: PR url; readings paths; spec path; plan path; worktree path; files dir; only strings that exist in the mission file.
- timeline = layoutTimeline({lanes, waits, from, to}) where to = now for an open mission, else the last event time.

### layoutTimeline → { height, columns: [role], bars: [{role, name, y1, y2, open, outcome}], bands: [{kind: "wait"|"idle", y1, y2, label}], ticks: [{y, label}] }
- Walk time from `from` to `to` in segments split at every lane/wait edge. A segment with an active lane: linear,
  k px/min (k = clamp(480 / active minutes, 2, 12)). A segment with no active lane longer than 20 min: a fixed 36 px band
  ("wait" when a wait covers it, else "idle"), label "<kind> · <duration>". Shorter quiet segments: linear.
- Bars at least 6 px. Ticks (HH:MM local) at segment starts, skipped when < 24 px from the last tick.

### Route
`GET /api/missions/<slug>/<id>` (token as other GETs) → 200 detail | 404. slug and id must match `^[A-Za-z0-9][A-Za-z0-9_.-]*$`.
No local file is served: paths show as text with a copy button (security: the detail route already limits files).

## Task order
1. state.py lane + tests (python3 -I scripts/state_test.py).
2. mission.mjs + overview change + route + tests (node --test inbox/test).
3. index.html rebuild (no tests: the page; check by a run against a temp PIPELINE_HOME with a copy of wbs-14354.json).
4. CONTRACT.md + SKILL.md + orca-commands.md text.
5. Review (Opus, medium) on the diff; fix; commit; ask before push/PR.

## Review focus (inputs that can break)
- Old missions: no lane events → no columns; the page shows the feed and "No timeline for this mission (it ran before lanes)".
- Events with bad `at` (not ISO) → skipped in the timeline, kept in the feed.
- A lane end before its start (clock skew) → bar clamped to 6 px.
- A mission of many days: idle bands keep the height under about 900 px.
- Terminal missions older than 14 days by `updated` → not listed. Bad `updated` → not listed.
- Mission file being written (half JSON) → skipped, as today.
- XSS: all text from files goes through textContent (the page's h() helper), never innerHTML.

## Tests
- state: start/end; double start refused; end without open exit 4; settled+= closes; done/abort close; old file without events key.
- mission.mjs: lanesFrom pairs; unmatched end ignored; waits from items; layout compresses a 2 h gap to 36 px; ticks spacing;
  min bar height; no lanes → empty columns; missionDetail bad slug → null.
- overview: done mission updated 3 days ago listed with terminal true; 20 days ago not listed; workers not fetched for terminal.
- server: route 200 / 404 / bad token 403.

## Spec coverage
Missions list with filters ✓ (overview + page) · 14-day finished ✓ · mission page feed ✓ · Timeline from lane ✓ · Agents tab
(lanes as rows) ✓ · Artifacts tab ✓ · Metadata tab ✓ · Health/Improve placeholders (phase 2) ✓ · reply box = the open item
of the mission, same answer API ✓.
