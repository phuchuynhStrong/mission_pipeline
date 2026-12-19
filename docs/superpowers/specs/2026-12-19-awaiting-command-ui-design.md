# Awaiting-Command PR & Mission Visibility Design

**Date:** 2026-12-19
**Status:** Draft — awaiting approval

## Intent & Why

Today, missions that are waiting for the operator's command **without an open Inbox escalation**—most commonly PRs sitting at `stage = "ready"` waiting for a merge—are easy to miss:
- On **Web**, the Inbox view and its `waiting for you` badge only count open escalation `items`. Ready-to-merge PRs do not appear on Inbox at all, and in Missions they are mixed chronologically into `All`, do not distinguish `ready (checks running)` from `Ready to merge`, and require navigating into the mission detail page to click **Merge PR**.
- On **Mobile**, `InboxScreen` shows escalations, a 6-item-capped "In Progress" list, and notices; `MissionsScreen` has no `Ready` filter or group, so ready-to-merge PRs are lumped under Running.

The goal is to make every PR or mission waiting on the operator's command immediately visible and actionable from both **Web** and **Mobile**, even when there is no open Inbox escalation.

## Goals, Non-Goals & Anti-Goals

- **Goals:**
  - Single, deterministic classification of "awaiting your command (no Inbox item)" shared across local server, Hub mode, Web, and Mobile.
  - Surface awaiting-command PRs/missions right on the Inbox screen (Web & Mobile) with 1-click **Merge PR** (with confirmation + method picker) and direct navigation to the mission detail page for Fix / Instruct.
  - Upgrade the Missions screen (Web & Mobile) with an **Awaiting** filter, top-of-list prioritization, clear status chips (`Ready to merge`, `PR idle`, `Waiting`), and inline **Merge** on mergeable rows.
  - Clearly distinguish `ready` missions that still have active post-PR workers (`precheck`, `ui_review`, `handoff`, `qa`) from those that are genuinely idle and ready to merge.
- **Non-Goals:**
  - Do not create synthetic escalation files on disk or mutate `escalations/` state.
  - Do not auto-merge PRs; merging always requires explicit user confirmation.
  - Do not change pipeline worker orchestration (`scripts/state.py` or `skills/pipeline/SKILL.md`).
- **Anti-Goals:**
  - Do not duplicate a mission in both "Needs Attention" (open escalation) and "Awaiting your command". If a mission already has an open Inbox escalation, it stays in Inbox escalations only.
  - Do not pollute Inbox escalation triage filters (`Active / Hold / Done`, pin/hold, keyboard triage) with virtual PR items.

## Approaches Considered

1. **Dedicated "Awaiting your command" strip/section on Inbox + upgraded Missions view *(Selected)***
   - Adds a compact, collapsible "Awaiting your command" strip on Web Inbox (plus header pill) and a "Ready for Your Command" section on Mobile Inbox, paired with upgraded Missions filters, grouping, and inline Merge on both platforms.
   - *Trade-off*: Adds a compact strip above the Web 3-pane workspace when PRs are waiting, while keeping escalation triage completely clean and separate.
2. **Virtual items injected into the Inbox Queue**
   - Mixes PR commands directly into the 3-pane Queue and Mobile "Needs Attention".
   - *Trade-off*: Unified single count, but requires extensive special-casing across triage states (Active/Hold/Done, pin, keyboard nav, SSE selection) and blurs blocking escalations with "merge when you like" PRs.
3. **Global badge + Missions-only view**
   - Leaves Inbox strictly for escalations and links out via a badge to a filtered Missions tab.
   - *Trade-off*: Zero Inbox clutter, but hides *which* PRs are waiting behind a click.

## Classification Contract (Backend + Client Fallback)

In `inbox/lib/overview.mjs`, compute an `awaiting_command` object on each mission returned by `overview()` (which `hub.mjs` forwards unchanged with `machine_id` / `machine_name` tags):

```js
awaiting_command: {
  kind: 'merge' | 'pr_idle' | 'attention',
  label: 'Ready to merge' | 'PR idle' | 'Waiting for you',
  can_merge: boolean,
  reason: string | null,
} | null
```

A mission gets a non-null `awaiting_command` iff **all** of the following hold:
1. `!m.terminal && !m.merged` (not `done`, not `aborted`, not already merged).
2. **No open escalation** exists in `items` for this mission (matching by `item.mission.repo_slug === m.repo_slug && item.mission.id === m.id`, or matching `ticket` when `id` is absent, where `item.status` is `open`, `delivery_failed`, or `sending`).
3. Matches one of these mutually-exclusive cases (checked in order):
   - **`merge`** (`label: "Ready to merge"`, `can_merge: true`):
     - `m.stage === "ready"` AND `m.pr?.number` is present
     - AND no post-PR stage in `stages_summary` (`precheck`, `ui_review`, `handoff`, `qa`) has `status === "active"`
     - AND no live worker in `workers` (`mission_id === m.id` with live state) is currently running.
     - `reason`: `m.note` (if present) or `"PR #<n> open · merge when you like"`.
   - **`pr_idle`** (`label: "PR idle"`, `can_merge: true`):
     - `m.stage === "pr"` AND `m.pr?.number` is present
     - AND `!m.waiting`
     - AND no live worker is currently running on the mission.
     - `reason`: `m.note` (if present) or `"PR #<n> open · no active agent"`.
   - **`attention`** (`label: "Waiting for you"`, `can_merge: Boolean(m.pr?.number && (m.stage === "ready" || m.stage === "pr"))`):
     - `m.waiting === true` (`Boolean(m.attention)` or current stage `status === "waiting_user"`).
     - `reason`: `m.attention?.reason` (or string `m.attention`) or `m.note` or `"Waiting for your input"`.

**Client fallback:** Both Web (`index.html`) and Mobile (`MissionSummary`) read `m.awaiting_command` when provided by the server, and fall back to the exact same client-side predicate if talking to an older bridge/hub that doesn't emit `awaiting_command` yet.

## Web UI Design (`inbox/public/index.html`)

### 1. Header & Navigation Signals
- In the Inbox header (`#v-inbox .vhead`), add a clickable pill `#c-cmd` right next to `#c-wait`:
  - Shows e.g. `2 awaiting command` (styled with `pill ok` when all are ready-to-merge, or `pill warn` if any are `pr_idle`/`attention`; hidden when 0).
  - Clicking it scrolls to / expands the "Awaiting your command" strip.
- Update `#c-miss` tooltip/text so `missions moving` remains accurate (or shows total open missions as today), and update `document.title` when `needYou === 0 && awaitingCmd.length > 0` to show `(N ready) Factory Mission Control` so background browser tabs still signal waiting PRs.

### 2. Inbox "Awaiting your command" Strip
- Placed directly above `#ink-shell` (below `#agents-strip`), hidden when 0 missions qualify.
- Header row: title **`Awaiting your command`** + count pill + collapse/expand toggle (persisted in `localStorage` as `factory-cmd-collapsed`, auto-expands? No: defaults to expanded so it's never missed, user can fold it if desired).
- Each row is a compact single-line bar showing:
  - Status badge (`Ready to merge` green / `PR idle` amber / `Waiting` amber)
  - Repo badge + Ticket + Mission title (clicking opens `#/mission/<slug>/<id>`)
  - Greptile badge (`G 4/5`) if present + machine badge (in hub mode) + relative age
  - Reason snippet (truncated on narrow viewports, full text in `title`)
  - Quick actions on the right:
    - **PR #N ↗** external link (when `pr.url` is safe)
    - **Merge** button (when `can_merge`) — opens a small inline confirmation popover/bar with merge method selector (`squash` / `merge` / `rebase`, default `squash`) and **Confirm merge** / **Cancel**, calling the existing `POST /api/missions/:slug/:id/action` with `{ action: "merge", method, machine_id }`.
    - **Open** button — navigates to `#/mission/<slug>/<id>` for Fix / Instruct / artifact inspection.

### 3. Missions View (`#v-missions`)
- Add an **`Awaiting`** filter tab (`["awaiting", "Awaiting", (m) => Boolean(awaitingCommandOf(m))]`) right after `Waiting` (and keep `Ready` for all `stage === "ready"` missions including those still running checks).
- In `missionRow`:
  - Show a prominent chip when `awaiting_command` is present (`Ready to merge` in green, `PR idle` or `Waiting` in amber) instead of a plain `ready` chip.
  - When `m.stage === "ready"` and post-PR checks are still running, show `ready · checks` so it's clearly distinct from `Ready to merge`.
  - Include an inline **Merge** button (stops anchor navigation, opens the same lightweight merge-confirm modal/popover) when `awaiting_command?.can_merge` is true.
- In `All` sort order, float `awaiting_command` missions above normal moving missions (after open `waiting` missions, or grouped at the top of active missions) sorted by `updated` descending.

## Mobile UI Design (`mobile/`)

### 1. Model (`mobile/lib/models/fleet_models.dart`)
- Add `AwaitingCommandInfo` (`kind`, `label`, `canMerge`, `reason`) and nullable `awaitingCommand` field on `MissionSummary` (parsed from `json['awaiting_command']`).
- Add a shared helper `resolveAwaitingCommand(FleetState state, MissionSummary m)` that returns `m.awaitingCommand` if present, else computes the same fallback from `state.items` and `state.workers`.

### 2. Inbox Screen (`mobile/lib/screens/inbox_screen.dart`)
- Update `OperatorPulseStrip` to show an optional **`N ready`** metric (in `signalGreen`) when awaiting-command missions > 0.
- Add a dedicated **"Ready for Your Command"** section right between **"Needs Attention"** and **"In Progress"** (only shown when non-empty):
  - Lists all awaiting-command missions (not subject to the 6-item cap of "In Progress").
  - Uses `CompactMissionRow` with a status badge (`Ready to merge` / `PR idle` / `Waiting`) and an inline **`Merge`** chip button when `canMerge` is true.
  - Tapping **`Merge`** opens the same merge confirmation dialog (with `Squash & merge` / `Create merge commit` / `Rebase & merge` dropdown) and calls `store.missionAction(..., action: 'merge', method: ...)`.
- Exclude awaiting-command missions from the **"In Progress"** section so they are not duplicated.
- When `Needs Attention` is empty ("Inbox Zero") AND there are awaiting-command PRs, keep "Inbox Zero" for escalations while the "Ready for Your Command" section sits immediately below it.

### 3. Missions Screen (`mobile/lib/screens/missions_screen.dart`)
- Add `_MissionStatusFilter.awaiting` ("Awaiting") to the status filter bar with a live count badge.
- In the grouped list (when viewing `Active` or `All`), split non-terminal missions into:
  1. **Waiting** (has open escalation / `m.waiting` with escalation)
  2. **Awaiting Command** (`resolveAwaitingCommand != null`)
  3. **Running** (everything else `!m.terminal`)
  4. **Completed** (when viewing `All` / `Done`)
- Pass inline `onMerge` callback to `CompactMissionRow` for mergeable rows, reusing a shared `showMergeMissionDialog(context, store, mission)` helper (extracted from `MissionDetailScreen` so detail, inbox, and missions share one dialog).

## Testing & Verification

- **Backend unit tests** (`inbox/test/overview.test.mjs`):
  - `ready` + PR + no active post-PR stage + no live worker + no open escalation → `awaiting_command.kind === 'merge'`, `can_merge: true`.
  - `ready` + PR + `precheck.status === 'active'` → `awaiting_command === null`.
  - `ready` + PR + live worker running → `awaiting_command === null`.
  - `ready` + PR + open escalation for same mission → `awaiting_command === null`.
  - `pr` + PR + no live worker + not waiting → `awaiting_command.kind === 'pr_idle'`, `can_merge: true`.
  - `waiting: true` + no open escalation → `awaiting_command.kind === 'attention'`.
  - `done` / `aborted` / `merged: true` → `awaiting_command === null`.
- **Web UI tests** (`inbox/test/`):
  - Verify `overview` payload serves `awaiting_command` and Web HTML contains the new strip, filter, and merge action wiring.
- **Mobile tests** (`mobile/test/`):
  - Unit tests for `AwaitingCommandInfo.fromJson` and `resolveAwaitingCommand` fallback logic.
  - Widget tests for `InboxScreen` ("Ready for Your Command" section, inline Merge dialog trigger, exclusion from "In Progress") and `MissionsScreen` ("Awaiting" filter & group).
