/** `skipped` = the stage is not part of this mission's flow (a feature has no scope; tier none has no preflight or verify). */
export type StageStatus = 'pending' | 'active' | 'waiting_user' | 'done' | 'failed' | 'skipped'

/** `pr` = PR open, Greptile check running or waiting on the user. `ready` = Greptile done, PR not yet merged. `aborted` and `done` are terminal: the board hides them and never auto-opens for them. */
export type MissionStageName = 'read' | 'validate' | 'scope' | 'spec' | 'plan' | 'queue' | 'preflight' | 'worktree' | 'recheck' | 'build' | 'review' | 'verify' | 'pr' | 'precheck' | 'ui_review' | 'handoff' | 'qa' | 'ready' | 'merged' | 'done' | 'aborted'

/** `number` and `url` are on the `pr` stage only; `number` is 0 and `url` empty until the PR exists. */
export type MissionStage = { status: StageStatus; number?: number; url?: string }

/** Set by the coordinator while a mission waits on the user; the board draws a `switch` button for it. */
export type MissionAttention = { terminal: string; reason: string }

export type DroppedTicket = { ticket: string; at: string; reason: string }

/** Flow switches (design 2026-12-23), copied from `flow.json` and `--flow` when the mission starts. */
export type MissionFlow = { live_cases: boolean; wave: boolean; stack: boolean }

export type Mission = {
  id: string
  ticket: string
  /** Multi-ticket bundle (design 2026-12-15): active ticket IDs in order; absent on legacy single-ticket missions. */
  tickets?: string[]
  dropped_tickets?: DroppedTicket[]
  title: string
  repo_slug: string
  stage: MissionStageName | string
  note: string
  updated: string
  stages: Record<string, MissionStage>
  attention?: MissionAttention | null
  /** Epic children only (design 2026-12-10): the epic id, the missions this one waits for, and true once its PR merged. */
  epic?: string
  waits_for?: string[]
  merged?: boolean
  /** Absent on missions from before the switches: every switch is off. */
  flow?: MissionFlow
  /** Built on missions that are not merged yet (scripts/stack.py): the branch `stack/<id>`, the awaited heads in it, its own head, and the
   * head of the base once all of them are merged. Absent before the start and after the last merge. */
  stack?: { ref: string; on: Record<string, string>; head: string; base: string }
  /** Only while `stack-restart` runs, or after it stopped in the middle: what it still has to do. */
  restart?: { branch: string; commit: string; tip: string; on: Record<string, string>; waits: string[]; why: string }
}

/** One epic record from `epics/<repo>/<id>.json`. `status`: chunking | planning | ordering | building | done | aborted. */
export type Epic = {
  id: string
  ticket: string
  title: string
  repo_slug: string
  status: string
  children: string[]
  chunks?: {
    count?: number
    ticket_count?: number
    kept_tickets?: string[]
    joined?: string[]
    items?: Array<{ id: string; title: string; tickets: string[]; why?: string }>
  }
  updated?: string
}

/** One coordinator notice from `notices.jsonl`, after clears are folded in. */
export type Notice = { id: string; at: string; kind: string; mission?: string; line: string }
