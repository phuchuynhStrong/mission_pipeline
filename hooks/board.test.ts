import { test, expect } from 'claude-code/testing'
import type { On } from 'claude-code'

import {
  PANE,
  ageOf,
  badgeOf,
  boardLinesOf,
  epicHeaderOf,
  coordinatorLineOf,
  freshHealth,
  healthArgv,
  healthLineOf,
  isClosed,
  linkPrs,
  markerOf,
  noticesOf,
  parseHealth,
  prLinksOf,
  rowsOf,
  stageWordOf,
  switchArgv,
  toneOf,
  trackOf,
} from './register'
import type { LspHealth } from './register'
import type { Epic, Mission } from '../types'

const sample: Mission = {
  id: 'wbs-12345',
  ticket: 'WBS-12345',
  title: 'secondary phone',
  repo_slug: 'JMS.FIELD.VNEXT',
  stage: 'spec',
  note: 'brainstorm with senior',
  updated: '2026-10-06T10:00:00+10:00',
  stages: {
    read: { status: 'done' },
    spec: { status: 'waiting_user' },
    plan: { status: 'pending' },
    worktree: { status: 'pending' },
    build: { status: 'pending' },
    review: { status: 'pending' },
    pr: { status: 'pending' },
  },
}

/** A fake ~/.claude/pipeline holding the given missions, one repo folder each, and `files` at the root. */
function fakeFs(on: On, list: Mission[], opens?: Array<Record<string, unknown>>, files: Record<string, string> = {}, epicFiles: Record<string, string> = {}) {
  const root = '/home/t/.claude/pipeline'
  // epicFiles: '<slug>/<id>.json' -> text, served under <root>/epics/
  const epicSlugs = [...new Set(Object.keys(epicFiles).map(k => k.split('/')[0]))]
  const rootFile = (path: string) =>
    path.startsWith(`${root}/epics/`) ? epicFiles[path.slice(root.length + 7)] : path.startsWith(`${root}/`) ? files[path.slice(root.length + 1)] : undefined
  on('env.get', async (_, e) => ({ value: e.name === 'HOME' ? '/home/t' : undefined }))
  on('fs.exists', async (_, e) => ({ value: e.path === root || rootFile(e.path) !== undefined }))
  on('fs.list', async (_, e) => {
    if (e.path === root) {
      const dirs = [...new Set(list.map(m => m.repo_slug))].map(name => ({ name, kind: 'dir' as const, size: 0, mtimeMs: 0, isLink: false }))
      const plain = Object.keys(files).map(name => ({ name, kind: 'file' as const, size: 1, mtimeMs: 0, isLink: false }))
      const epics = epicSlugs.length ? [{ name: 'epics', kind: 'dir' as const, size: 0, mtimeMs: 0, isLink: false }] : []
      return { value: [...dirs, ...plain, ...epics] }
    }
    if (e.path === `${root}/epics`) {
      return { value: epicSlugs.map(name => ({ name, kind: 'dir' as const, size: 0, mtimeMs: 0, isLink: false })) }
    }
    if (e.path.startsWith(`${root}/epics/`)) {
      const slug = e.path.slice(root.length + 7)
      const value = Object.keys(epicFiles)
        .filter(k => k.startsWith(`${slug}/`))
        .map(k => ({ name: k.slice(slug.length + 1), kind: 'file' as const, size: 1, mtimeMs: 0, isLink: false }))
      return { value }
    }
    const value = list
      .filter(m => e.path === `${root}/${m.repo_slug}`)
      .map(m => ({ name: `${m.id}.json`, kind: 'file' as const, size: 1, mtimeMs: 0, isLink: false }))
    return { value }
  })
  on('fs.read', async (_, e) => {
    const text = rootFile(e.path)
    if (text !== undefined) return { value: text }
    const m = list.find(m => e.path === `${root}/${m.repo_slug}/${m.id}.json`)
    if (!m) return { deny: `ENOENT ${e.path}` }
    return { value: JSON.stringify(m) }
  })
  on('command.run', async () => ({}))
  on('ui.open', async (_, e) => {
    opens?.push({ ...e })
    return { value: { isPlaced: true as const } }
  })
  on('ui.invalidate', async () => ({ value: undefined }))
}

const open = {
  command: 'pboard',
  args: '',
  origin: { kind: 'composer' as const },
  presentation: { isFullscreen: true, columns: 160 },
}
const props = {
  title: 'Pipeline',
  isFocused: false,
  bodyColumns: 100,
  placement: 'dock' as const,
  scroll: { offset: 0, bodyRows: 20 },
  view: {},
}

test('trackOf returns one status per stage', () => {
  // read, scope, spec, plan, preflight, worktree, build, review, verify, pr; an old mission has no scope, preflight or verify
  // queue and recheck (epic children) sit after plan and after worktree
  expect(trackOf(sample)).toEqual(['done', 'pending', 'pending', 'waiting_user', ...Array(13).fill('pending')])
  expect(trackOf({ ...sample, stages: {} })).toEqual(Array(17).fill('pending'))
  expect(trackOf({ ...sample, stages: undefined as unknown as Mission['stages'] })).toEqual(Array(17).fill('pending'))
  expect(trackOf({ ...sample, stages: { ...sample.stages, ready: { status: 'active' } } })).toHaveLength(17)
  const skipped = trackOf({ ...sample, stages: { ...sample.stages, scope: { status: 'skipped' }, verify: { status: 'active' }, queue: { status: 'active' } } })
  expect([skipped[2], skipped[11], skipped[5]]).toEqual(['skipped', 'active', 'active'])
})

test('badgeOf: failed beats asks beats merge beats working', () => {
  const st = (over: Mission['stages']) => ({ ...sample, stages: { ...sample.stages, ...over } })
  expect(badgeOf(st({ build: { status: 'failed' } }))).toEqual({ word: 'FAILED', tone: 'fail' })
  expect(badgeOf(sample)).toEqual({ word: 'ASKS', tone: 'ask' })
  expect(badgeOf({ ...st({ spec: { status: 'done' }, pr: { status: 'active' } }), stage: 'ready' })).toEqual({ word: 'MERGE', tone: 'merge' })
  expect(badgeOf(st({ spec: { status: 'active' } }))).toEqual({ word: '⋯ working', tone: 'work' })
  expect(badgeOf(st({ spec: { status: 'pending' } }))).toBeUndefined()
  // An attention handle asks even while a stage is still active, so the marker agrees with toneOf.
  expect(badgeOf({ ...st({ spec: { status: 'active' } }), attention: { terminal: 't', reason: 'r' } })).toEqual({ word: 'ASKS', tone: 'ask' })
  expect(badgeOf({ ...st({ spec: { status: 'done' }, pr: { status: 'active' } }), stage: 'ready', attention: { terminal: 't', reason: 'r' } })).toEqual({ word: 'MERGE', tone: 'merge' })
})

test('stageWordOf names the stage lane in at most 8 chars', () => {
  expect(stageWordOf(sample)).toBe('spec')
  expect(stageWordOf({ ...sample, stage: 'worktree' })).toBe('tree')
  expect(stageWordOf({ ...sample, stage: 'ready' })).toBe('pr')
  expect(stageWordOf({ ...sample, stage: 'preflight' })).toBe('pre')
  expect(stageWordOf({ ...sample, stage: 'scope' })).toBe('scope')
  expect(stageWordOf({ ...sample, stage: 'verify' })).toBe('verify')
  expect(stageWordOf({ ...sample, stage: 'integration-x' })).toBe('integrat')
  expect(stageWordOf({ ...sample, stage: '' })).toBe('')
})

test('markerOf: one glyph per badge tone, a dot without a badge', () => {
  expect(markerOf({ word: 'ASKS', tone: 'ask' })).toEqual({ glyph: '?', tone: 'ask' })
  expect(markerOf({ word: 'FAILED', tone: 'fail' })).toEqual({ glyph: '!', tone: 'fail' })
  expect(markerOf({ word: 'MERGE', tone: 'merge' })).toEqual({ glyph: '✓', tone: 'merge' })
  expect(markerOf({ word: '⋯ working', tone: 'work' })).toEqual({ glyph: '»', tone: 'work' })
  expect(markerOf(undefined)).toEqual({ glyph: '·' })
})

test('ageOf counts minutes, hours and days since updated', () => {
  const at = Date.parse('2026-10-06T10:00:00+10:00')
  expect(ageOf('2026-10-06T10:00:00+10:00', at)).toBe('0m')
  expect(ageOf('2026-10-06T10:00:00+10:00', at + 59 * 60000)).toBe('59m')
  expect(ageOf('2026-10-06T10:00:00+10:00', at + 60 * 60000)).toBe('1h')
  expect(ageOf('2026-10-06T10:00:00+10:00', at + 24 * 3600000)).toBe('1d')
  expect(ageOf('', at)).toBe('')
  expect(ageOf('not a date', at)).toBe('')
})

test('a done or aborted mission is closed and left off the board', () => {
  const aborted: Mission = { ...sample, id: 'wbs-1', ticket: 'WBS-1', stage: 'aborted', note: 'ABORTED: user' }
  expect(isClosed(aborted)).toBe(true)
  expect(isClosed({ ...sample, stage: 'done' })).toBe(true)
  expect(isClosed(sample)).toBe(false)
  expect(isClosed({ ...sample, stage: 'ready' })).toBe(false)
  const done: Mission = { ...sample, id: 'wbs-2', ticket: 'WBS-2', stage: 'done', note: 'MERGED' }
  expect(rowsOf([aborted, done, sample], 100).map(r => r.ticket)).toEqual(['WBS-12345'])
})

test('toneOf: blocked beats asking beats running', () => {
  expect(toneOf({ ...sample, stages: { ...sample.stages, spec: { status: 'active' } } })).toBe('running')
  expect(toneOf(sample)).toBe('asking')
  expect(toneOf({ ...sample, stages: { ...sample.stages, spec: { status: 'active' } }, attention: { terminal: 'term_1', reason: 'x' } })).toBe('asking')
  expect(toneOf({ ...sample, stage: 'ready', stages: { ...sample.stages, spec: { status: 'done' } } })).toBe('asking')
  expect(toneOf({ ...sample, stages: { ...sample.stages, build: { status: 'failed' } } })).toBe('blocked')
})

test('rowsOf carries the attention terminal', () => {
  expect(rowsOf([sample], 100)[0]?.terminal).toBeUndefined()
  expect(rowsOf([{ ...sample, attention: { terminal: 'term_9', reason: 'r' } }], 100)[0]?.terminal).toBe('term_9')
  expect(switchArgv('term_9')).toEqual(['orca', 'terminal', 'switch', '--terminal', 'term_9', '--json'])
})

test('rowsOf puts blocked, then asking, then running first and keeps order inside a tone', () => {
  const running = (id: string): Mission => ({ ...sample, id, ticket: id, stages: { ...sample.stages, spec: { status: 'active' } } })
  const blocked: Mission = { ...sample, id: 'B', ticket: 'B', stages: { ...sample.stages, build: { status: 'failed' } } }
  const list = [running('R1'), { ...sample, id: 'A1', ticket: 'A1' }, running('R2'), blocked, { ...sample, id: 'A2', ticket: 'A2' }]
  expect(rowsOf(list, 0).map(r => r.ticket)).toEqual(['B', 'A1', 'A2', 'R1', 'R2'])
})

test('rowsOf gives hotkeys 1..n to rows with a terminal, in display order', () => {
  const att = (id: string, extra: Partial<Mission> = {}): Mission => ({ ...sample, id, ticket: id, attention: { terminal: `t_${id}`, reason: 'r' }, ...extra })
  const rows = rowsOf([{ ...sample, id: 'X', ticket: 'X' }, att('Y'), att('Z', { stages: { ...sample.stages, build: { status: 'failed' } } })], 0)
  expect(rows.map(r => [r.ticket, r.hotkey])).toEqual([['Z', '1'], ['X', undefined], ['Y', '2']])
  const many = Array.from({ length: 11 }, (_, i) => att(`M${i}`))
  expect(rowsOf(many, 0).map(r => r.hotkey)).toEqual(['1', '2', '3', '4', '5', '6', '7', '8', '9', undefined, undefined])
})

test('rowsOf note falls back from attention reason to note to title, on one line', () => {
  expect(rowsOf([{ ...sample, attention: { terminal: 't', reason: 'SMS or\nlock?' } }], 0)[0]?.note).toBe('SMS or lock?')
  expect(rowsOf([sample], 0)[0]?.note).toBe('brainstorm with senior')
  expect(rowsOf([{ ...sample, note: '' }], 0)[0]?.note).toBe('secondary phone')
})

test('rowsOf carries the stage word and the marker', () => {
  const [row] = rowsOf([sample], 0)
  expect(row?.stage).toBe('spec')
  expect(row?.marker).toEqual({ glyph: '?', tone: 'ask' })
  const running = rowsOf([{ ...sample, stage: 'build', stages: { ...sample.stages, spec: { status: 'done' }, build: { status: 'active' } } }], 0)[0]
  expect(running?.stage).toBe('build')
  expect(running?.marker).toEqual({ glyph: '»', tone: 'work' })
  expect(rowsOf([{ ...sample, stages: {} }], 0)[0]?.marker).toEqual({ glyph: '·' })
})

test('the pane lists one row per mission from the state folder', async ($, on) => {
  fakeFs(on, [sample])
  await $.command.run(open)
  for (const surface of ['terminal', 'desktop'] as const) {
    const ui = await $.ui.mount({ plugin: 'pipeline', surface, component: 'Pane', requestId: PANE, props })
    expect(await ui.find({ text: 'WBS-12345' })).toBeDefined()
    expect(await ui.find({ text: 'brainstorm with senior' })).toBeDefined()
  }
})

test('the pane hides aborted and done missions', async ($, on) => {
  fakeFs(on, [
    { ...sample, stage: 'aborted', note: 'ABORTED: user stopped' },
    { ...sample, id: 'wbs-2', ticket: 'WBS-2', stage: 'done', note: 'MERGED into main' },
  ])
  await $.command.run(open)
  const ui = await $.ui.mount({ plugin: 'pipeline', surface: 'terminal', component: 'Pane', requestId: PANE, props })
  expect(await ui.find({ text: 'WBS-12345' })).toBeUndefined()
  expect(await ui.find({ text: 'ABORTED: user stopped' })).toBeUndefined()
  expect(await ui.find({ text: 'WBS-2' })).toBeUndefined()
  expect(await ui.find({ text: 'MERGED into main' })).toBeUndefined()
  expect(await ui.find({ text: 'No open missions.' })).toBeDefined()
})

test('pressing switch runs orca terminal switch for that mission', async ($, on) => {
  fakeFs(on, [{ ...sample, attention: { terminal: 'term_42', reason: 'brainstorm with senior' } }])
  const runs: string[][] = []
  const toasts: string[] = []
  on('process.run', async (_, e) => {
    runs.push([...e.argv])
    return { value: { exitCode: 0, stdout: '{"ok":true}', stderr: '', isStdoutTruncated: false, isStderrTruncated: false } }
  })
  on('ui.toast', async (_, e) => {
    toasts.push(e.text)
    return { value: undefined }
  })
  await $.command.run(open)
  for (const surface of ['terminal', 'desktop'] as const) {
    runs.length = 0
    const ui = await $.ui.mount({ plugin: 'pipeline', surface, component: 'Pane', requestId: PANE, props })
    expect(await ui.find({ key: 'switch:wbs-12345' })).toBeDefined()
    await ui.press({ key: 'switch:wbs-12345' })
    expect(runs).toEqual([['orca', 'terminal', 'switch', '--terminal', 'term_42', '--json']])
  }
  expect(toasts.some(t => t.includes('term_42'))).toBe(true)
})

test('only a focused pane draws the key footer', async ($, on) => {
  fakeFs(on, [{ ...sample, attention: { terminal: 'term_42', reason: 'r' } }])
  await $.command.run(open)
  const footer = '↑↓ move · ⏎ switch · 1-1 jump · esc back'
  const rest = await $.ui.mount({ plugin: 'pipeline', surface: 'terminal', component: 'Pane', requestId: PANE, props })
  expect(await rest.find({ text: footer })).toBeUndefined()
  const focused = await $.ui.mount({ plugin: 'pipeline', surface: 'desktop', component: 'Pane', requestId: PANE, props: { ...props, isFocused: true } })
  expect(await focused.find({ key: 'switch:wbs-12345' })).toBeDefined()
  expect(await focused.find({ text: footer })).toBeDefined()
})

test('the pane draws the marker, the stage word and the legend', async ($, on) => {
  fakeFs(on, [sample, { ...sample, id: 'wbs-2', ticket: 'WBS-2', stages: {} }])
  await $.command.run(open)
  const ui = await $.ui.mount({ plugin: 'pipeline', surface: 'terminal', component: 'Pane', requestId: PANE, props })
  // Exact matches, so the legend's '? asks' cannot stand in for a row marker.
  expect(await ui.find({ type: 'Text', text: /^\? $/ })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /^· $/ })).toBeDefined()
  expect(await ui.find({ text: /^spec\s*$/ })).toBeDefined()
  expect(await ui.find({ text: '? asks' })).toBeDefined()
  expect(await ui.find({ text: '» working' })).toBeDefined()
  expect(await ui.find({ text: /r s p t b v m/ })).toBeUndefined()
})

test('a long ticket and a long note keep the switch button on the row', async ($, on) => {
  const reason = 'Fall back to SMS if TOTP fails, or lock the account after three tries?'
  fakeFs(on, [{ ...sample, id: 'wbs-123456789', ticket: 'WBS-123456789', attention: { terminal: 'term_42', reason } }])
  await $.command.run(open)
  const ui = await $.ui.mount({ plugin: 'pipeline', surface: 'terminal', component: 'Pane', requestId: PANE, props: { ...props, bodyColumns: 40 } })
  expect(await ui.find({ key: 'switch:wbs-123456789' })).toBeDefined()
  // The ticket lane widens to the longest ticket plus one cell, so every row shares one lane.
  expect(await ui.find({ type: 'Text', text: /^WBS-123456789 $/ })).toBeDefined()
  const note = (await ui.findAll({ type: 'Text', text: reason }))[0]
  expect(note?.props.wrap).toBe('truncate-end')
})

test('/pboard asks for the keyboard', async ($, on) => {
  const opens: Array<Record<string, unknown>> = []
  fakeFs(on, [{ ...sample, attention: { terminal: 'term_42', reason: 'r' } }], opens)
  await $.command.run(open)
  expect(opens.some(o => o.id === PANE && o.focus === true)).toBe(true)
})

test('a mission without attention has no switch button', async ($, on) => {
  fakeFs(on, [sample])
  await $.command.run(open)
  const ui = await $.ui.mount({ plugin: 'pipeline', surface: 'terminal', component: 'Pane', requestId: PANE, props })
  expect(await ui.find({ key: 'switch:wbs-12345' })).toBeUndefined()
})

test('the pane says so when no mission exists', async ($, on) => {
  fakeFs(on, [])
  await $.command.run(open)
  const ui = await $.ui.mount({ plugin: 'pipeline', surface: 'terminal', component: 'Pane', requestId: PANE, props })
  expect(await ui.find({ text: 'No open missions.' })).toBeDefined()
})

const healthy: LspHealth = {
  since: '2026-10-11',
  lsp_ok: 5,
  lsp_err: 0,
  last_at: '2026-10-17T10:00:00Z',
  last_ok: true,
  last_error: null,
  dart_lsp: 5,
  dart_total: 10,
}

/** Answers the stats script's --health call with `stdout`, and any other command with `{}`. */
function fakeStats(on: On, stdout: string, exitCode = 0) {
  on('process.run', async (_, e) => ({
    value: { exitCode: e.argv.includes('--health') ? exitCode : 0, stdout: e.argv.includes('--health') ? stdout : '{}', stderr: exitCode ? 'boom' : '', isStdoutTruncated: false, isStderrTruncated: false },
  }))
}

test('healthArgv runs the stats script in health mode for 7 days', () => {
  expect(healthArgv('/p/scripts/search_stats.py')).toEqual(['python3', '-I', '/p/scripts/search_stats.py', '--health', '--days', '7'])
})

test('parseHealth takes the health line and refuses anything else', () => {
  expect(parseHealth(JSON.stringify(healthy))).toEqual(healthy)
  expect(parseHealth('{"ok":true}')).toBeUndefined()
  expect(parseHealth('not json')).toBeUndefined()
})

test('healthLineOf: green when the last call answered, red when it failed, dim when idle or unavailable', () => {
  const now = Date.parse('2026-10-17T10:12:00Z')
  expect(healthLineOf(healthy, '', now)).toEqual({ text: 'LSP ✓ 5 ok · 0 err · last 12m · Dart share 50% (5/10) · 7d', tone: 'ok' })
  const broken = { ...healthy, lsp_err: 3, last_ok: false, last_error: 'No LSP server available for file type .dart' }
  expect(healthLineOf(broken, '', now)).toEqual({ text: 'LSP ✗ 5 ok · 3 err · last error: No LSP server available for file type .dart', tone: 'err' })
  expect(healthLineOf({ ...broken, last_error: 'x'.repeat(100) }, '', now)?.text).toBe(`LSP ✗ 5 ok · 3 err · last error: ${'x'.repeat(60)}`)
  const idle = { ...healthy, lsp_ok: 0, last_at: null, last_ok: null, dart_lsp: 0 }
  expect(healthLineOf(idle, '', now)).toEqual({ text: 'LSP · no calls in 7d', tone: 'idle' })
  expect(healthLineOf({ ...healthy, dart_total: 0, dart_lsp: 0 }, '', now)?.text).toContain('Dart share 0% (0/0)')
  expect(healthLineOf(undefined, 'exit 1: boom', now)).toEqual({ text: 'LSP · stats unavailable: exit 1: boom', tone: 'idle' })
  expect(healthLineOf(undefined, '', now)).toBeUndefined()
})

test('the pane draws the LSP line above the legend', async ($, on) => {
  fakeFs(on, [sample])
  fakeStats(on, JSON.stringify(healthy))
  await $.command.run(open)
  for (const surface of ['terminal', 'desktop'] as const) {
    const ui = await $.ui.mount({ plugin: 'pipeline', surface, component: 'Pane', requestId: PANE, props })
    const line = await ui.find({ type: 'Text', text: /^LSP ✓ 5 ok · 0 err · last \S+ · Dart share 50% \(5\/10\) · 7d$/ })
    expect(line).toBeDefined()
    expect(line?.props.color).toBe('green')
  }
})

test('the LSP line shows with no open mission too', async ($, on) => {
  fakeFs(on, [])
  fakeStats(on, JSON.stringify({ ...healthy, last_ok: false, lsp_err: 1, last_error: 'Error: timed out' }))
  await $.command.run(open)
  const ui = await $.ui.mount({ plugin: 'pipeline', surface: 'terminal', component: 'Pane', requestId: PANE, props })
  expect(await ui.find({ text: 'No open missions.' })).toBeDefined()
  const line = await ui.find({ type: 'Text', text: 'LSP ✗ 5 ok · 1 err · last error: Error: timed out' })
  expect(line).toBeDefined()
  expect(line?.props.color).toBe('red')
})

test('a failed stats run says so instead of keeping old numbers', async ($, on) => {
  fakeFs(on, [sample])
  fakeStats(on, '', 1)
  await $.command.run(open)
  const ui = await $.ui.mount({ plugin: 'pipeline', surface: 'terminal', component: 'Pane', requestId: PANE, props })
  expect(await ui.find({ text: 'LSP · stats unavailable: exit 1: boom' })).toBeDefined()
})

test('freshHealth uses a cache younger than 10 minutes and nothing else', () => {
  const now = Date.parse('2026-10-17T10:00:00Z')
  const text = (at: number, h: unknown = healthy) => JSON.stringify({ at, health: h })
  expect(freshHealth(text(now - 60000), now)).toEqual(healthy)
  expect(freshHealth(text(now - 10 * 60000), now)).toBeUndefined()
  expect(freshHealth(text(now + 60000), now)).toBeUndefined()
  expect(freshHealth(text(now, { nope: 1 }), now)).toBeUndefined()
  expect(freshHealth('not json', now)).toBeUndefined()
})

/** A state folder holding a fresh shared health cache, plus a record of every command run. */
function withCache(on: On, cached: LspHealth | undefined, runs: string[][], writes: Array<{ path: string; text: string }>) {
  const cachePath = '/home/t/.claude/pipeline/lsp-health.json'
  on('env.get', async (_, e) => ({ value: e.name === 'HOME' ? '/home/t' : undefined }))
  on('fs.exists', async (_, e) => ({ value: e.path === '/home/t/.claude/pipeline' || (e.path === cachePath && !!cached) }))
  on('fs.list', async () => ({ value: [] }))
  on('fs.read', async (_, e) => (e.path === cachePath && cached ? { value: JSON.stringify({ at: Date.now(), health: cached }) } : { deny: `ENOENT ${e.path}` }))
  on('fs.write', async (_, e) => {
    writes.push({ path: e.path, text: e.text })
    return { value: undefined }
  })
  on('process.run', async (_, e) => {
    runs.push([...e.argv])
    return { value: { exitCode: 0, stdout: JSON.stringify(healthy), stderr: '', isStdoutTruncated: false, isStderrTruncated: false } }
  })
  on('command.run', async () => ({}))
  on('ui.open', async () => ({ value: { isPlaced: true as const } }))
  on('ui.invalidate', async () => ({ value: undefined }))
}

test('a fresh shared cache is used without running the script', async ($, on) => {
  const runs: string[][] = []
  const writes: Array<{ path: string; text: string }> = []
  withCache(on, { ...healthy, lsp_ok: 9 }, runs, writes)
  await $.command.run(open)
  const ui = await $.ui.mount({ plugin: 'pipeline', surface: 'terminal', component: 'Pane', requestId: PANE, props })
  expect(await ui.find({ text: /^LSP ✓ 9 ok · 0 err/ })).toBeDefined()
  expect(runs.filter(a => a.includes('--health'))).toEqual([])
  expect(writes).toEqual([])
})

test('a script run shares its result through the cache file', async ($, on) => {
  const runs: string[][] = []
  const writes: Array<{ path: string; text: string }> = []
  withCache(on, undefined, runs, writes)
  await $.command.run(open)
  await $.ui.mount({ plugin: 'pipeline', surface: 'terminal', component: 'Pane', requestId: PANE, props })
  expect(runs.filter(a => a.includes('--health'))).toHaveLength(1)
  expect(writes.map(w => w.path)).toEqual(['/home/t/.claude/pipeline/lsp-health.json'])
  expect(JSON.parse(writes[0]?.text ?? '{}').health).toEqual(healthy)
})

const withPr = (id: string, number: number, url: string): Mission => ({
  ...sample,
  id,
  stages: { ...sample.stages, pr: { status: 'active', number, url } },
})

test('prLinksOf maps each PR number to its URL and drops unset or clashing ones', () => {
  const a = 'https://github.com/o/a/pull/12'
  const links = prLinksOf([
    withPr('m1', 12, a),
    withPr('m2', 12, a),
    withPr('m3', 0, ''),
    withPr('m4', 7, 'https://github.com/o/a/pull/7'),
    withPr('m5', 7, 'https://github.com/o/b/pull/7'),
    withPr('m6', 9, 'javascript:alert(1)'),
    sample,
  ])
  expect([...links]).toEqual([[12, a]])
})

test('linkPrs links known #N in prose and leaves code, links and fragments alone', () => {
  const links = new Map([[12, 'https://github.com/o/a/pull/12']])
  expect(linkPrs('PR #12 is green (#12).', links)).toBe(
    'PR [#12](https://github.com/o/a/pull/12) is green ([#12](https://github.com/o/a/pull/12)).',
  )
  expect(linkPrs('#13 and #123 and #12a', links)).toBe('#13 and #123 and #12a')
  expect(linkPrs('run `gh pr view #12`', links)).toBe('run `gh pr view #12`')
  expect(linkPrs('```\n#12\n```', links)).toBe('```\n#12\n```')
  expect(linkPrs('see [#12](https://x/pull/12)', links)).toBe('see [#12](https://x/pull/12)')
  expect(linkPrs('https://x/y#12 and a/#12 and &#12;', links)).toBe('https://x/y#12 and a/#12 and &#12;')
  expect(linkPrs('#12', new Map())).toBe('#12')
})

test('noticesOf folds clears', () => {
  const lines = [
    { id: 'n_1', at: '2026-11-02T10:00:00Z', kind: 'question', mission: 'wbs-1', line: 'first', cleared: false },
    { id: 'n_2', at: '2026-11-02T10:05:00Z', kind: 'failed', line: 'second', cleared: false },
    { id: 'n_3', at: '2026-11-02T10:10:00Z', kind: 'question', mission: 'wbs-3', line: 'third', cleared: false },
    { id: 'n_2', cleared: true, at: '2026-11-02T10:20:00Z' },
  ]
  expect(noticesOf(lines.map(l => JSON.stringify(l)).join('\n') + '\n')).toEqual([
    { id: 'n_3', at: '2026-11-02T10:10:00Z', kind: 'question', mission: 'wbs-3', line: 'third' },
    { id: 'n_1', at: '2026-11-02T10:00:00Z', kind: 'question', mission: 'wbs-1', line: 'first' },
  ])
  expect(noticesOf('')).toEqual([])
})

test('noticesOf skips bad lines', () => {
  const good = JSON.stringify({ id: 'n_1', at: '2026-11-02T10:00:00Z', kind: 'k', line: 'ok', cleared: false })
  const text = ['not json', good, '{"id":"n_2"}', '42', 'null', '{"id":5,"line":"x","at":"a","kind":"k"}'].join('\n')
  expect(noticesOf(text)).toEqual([{ id: 'n_1', at: '2026-11-02T10:00:00Z', kind: 'k', line: 'ok' }])
})

test('coordinatorLineOf missing/fresh/old', () => {
  const now = Date.parse('2026-11-02T10:00:00Z')
  const beat = (ago: number) => JSON.stringify({ at: now - ago * 60000, iso: '', terminal: 'term_1' })
  expect(coordinatorLineOf(undefined, now)).toEqual({ text: 'Coordinator · not started', tone: 'idle' })
  expect(coordinatorLineOf('not json', now)).toEqual({ text: 'Coordinator · not started', tone: 'idle' })
  expect(coordinatorLineOf('{"at":"x"}', now)).toEqual({ text: 'Coordinator · not started', tone: 'idle' })
  expect(coordinatorLineOf('{"at":1e20}', now)).toEqual({ text: 'Coordinator · not started', tone: 'idle' })
  expect(coordinatorLineOf(beat(19), now)).toEqual({ text: 'Coordinator ✓ last wake · 19m', tone: 'ok' })
  // idle for hours is normal now: Orca wakes the coordinator, nothing polls
  expect(coordinatorLineOf(beat(21), now)).toEqual({ text: 'Coordinator ✓ last wake · 21m', tone: 'ok' })
  expect(coordinatorLineOf(beat(300), now).tone).toBe('ok')
})

test('the pane draws notices and the coordinator line', async ($, on) => {
  const notice = (id: string, line: string) => JSON.stringify({ id, at: '2026-11-02T10:00:00Z', kind: 'question', mission: 'wbs-1', line, cleared: false })
  const files = {
    'notices.jsonl': [notice('n_1', 'one'), notice('n_2', 'two'), notice('n_3', 'three'), notice('n_4', 'four')].join('\n'),
    heartbeat: JSON.stringify({ at: Date.now(), iso: '', terminal: 'term_1' }),
  }
  fakeFs(on, [sample], undefined, files)
  await $.command.run(open)
  const ui = await $.ui.mount({ plugin: 'pipeline', surface: 'terminal', component: 'Pane', requestId: PANE, props })
  expect(await ui.find({ text: 'WBS-12345' })).toBeDefined()
  const top = await ui.find({ type: 'Text', text: '! four' })
  expect(top?.props.color).toBe('red')
  expect(await ui.find({ text: '! two' })).toBeDefined()
  expect(await ui.find({ text: '! one' })).toBeUndefined()
  expect(await ui.find({ text: '+1 more' })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /^Coordinator ✓ last wake · \d+m$/ })).toBeDefined()
})

test('notices and the coordinator line show with no open mission too', async ($, on) => {
  const files = { 'notices.jsonl': JSON.stringify({ id: 'n_1', at: '2026-11-02T10:00:00Z', kind: 'k', line: 'look', cleared: false }) }
  fakeFs(on, [], undefined, files)
  await $.command.run(open)
  const ui = await $.ui.mount({ plugin: 'pipeline', surface: 'terminal', component: 'Pane', requestId: PANE, props })
  expect(await ui.find({ text: 'No open missions.' })).toBeDefined()
  expect(await ui.find({ text: '! look' })).toBeDefined()
  expect(await ui.find({ text: 'Coordinator · not started' })).toBeDefined()
})


// ---------- epics (design 2026-12-10, 6.8) ----------
const epic: Epic = { id: 'wbs-1', ticket: 'WBS-1', title: 'Epic', repo_slug: 'JMS.FIELD.VNEXT', status: 'building', children: ['k1', 'k2', 'k3'] }
const kid = (id: string, extra: Partial<Mission> = {}): Mission => ({
  ...sample, id, ticket: id.toUpperCase(), epic: 'wbs-1', note: id, stage: 'build',
  stages: { build: { status: 'active' } }, ...extra,
})

test('stage words for an epic child: queue and chk', () => {
  expect(stageWordOf({ ...sample, stage: 'queue' })).toBe('queue')
  expect(stageWordOf({ ...sample, stage: 'recheck' })).toBe('chk')
})

test('epicHeaderOf counts merged children and children that wait', () => {
  const kids = [kid('k1', { stage: 'merged', merged: true }), kid('k2', { stage: 'queue', waits_for: ['k1'] }), kid('k3', { stage: 'queue', waits_for: [] })]
  expect(epicHeaderOf(epic, kids)).toBe('▸ WBS-1 epic  1/3 merged · 1 waits · order ready')
  expect(epicHeaderOf({ ...epic, status: 'planning' }, [])).toBe('▸ WBS-1 epic  0/3 merged · 0 waits · planning')
  expect(epicHeaderOf({ ...epic, status: 'chunking', children: [] }, [])).toBe('▸ WBS-1 epic  0/0 merged · 0 waits · chunking')
})

test('boardLinesOf groups epic children under one header at the place of the most urgent child', () => {
  const lone = { ...sample, id: 'solo', ticket: 'SOLO', stages: { spec: { status: 'active' as const } } }
  const asking = kid('k2', { attention: { terminal: 't_k2', reason: 'r' } })
  const lines = boardLinesOf([lone, kid('k1'), asking, kid('k3', { stage: 'done' })], [epic], 0)
  expect(lines.map(l => (l.kind === 'epic' ? 'EPIC' : `${l.indent ? '  ' : ''}${l.row.ticket}`))).toEqual(['EPIC', '  K2', '  K1', 'SOLO'])
})

test('boardLinesOf gives hotkeys in display order and none to the header', () => {
  const solo = { ...sample, id: 'solo', ticket: 'SOLO', attention: { terminal: 't_s', reason: 'r' }, stages: { build: { status: 'failed' as const } } }
  const lines = boardLinesOf([kid('k1', { attention: { terminal: 't_1', reason: 'r' } }), solo, kid('k2', { attention: { terminal: 't_2', reason: 'r' } })], [epic], 0)
  const keys = lines.map(l => (l.kind === 'epic' ? 'EPIC' : `${l.row.ticket}:${l.row.hotkey ?? '-'}`))
  expect(keys).toEqual(['SOLO:1', 'EPIC', 'K1:2', 'K2:3'])
})

test('boardLinesOf: no header when every child is closed; a child whose epic file is missing is a plain row', () => {
  expect(boardLinesOf([kid('k1', { stage: 'done' })], [epic], 0)).toEqual([])
  const lines = boardLinesOf([kid('k1')], [], 0)
  expect(lines.map(l => l.kind)).toEqual(['row'])
  expect(lines[0]?.kind === 'row' && lines[0].indent).toBe(false)
})

test('the pane draws the epic header from epics/<repo>/<id>.json and indents its children', async ($, on) => {
  fakeFs(on, [kid('k1', { stage: 'queue', note: 'waits WBS-9', waits_for: ['k9'] }), kid('k2')], undefined, {},
    { 'JMS.FIELD.VNEXT/wbs-1.json': JSON.stringify(epic), 'JMS.FIELD.VNEXT/bad.json': '{not json', 'JMS.FIELD.VNEXT/null.json': 'null', 'JMS.FIELD.VNEXT/arr.json': '[]' })
  await $.command.run(open)
  const ui = await $.ui.mount({ plugin: 'pipeline', surface: 'terminal', component: 'Pane', requestId: PANE, props })
  expect(await ui.find({ text: /▸ WBS-1 epic {2}0\/3 merged · 1 waits · order ready/ })).toBeDefined()
  expect(await ui.find({ text: 'waits WBS-9' })).toBeDefined()
  expect(await ui.find({ text: /^queue\s*$/ })).toBeDefined()
  // indented: the two-space lane comes before the marker of each child
  expect((await ui.findAll({ type: 'Text', text: /^ {2}$/ })).length).toBe(2)
  // the epic file is not read as a mission row
  expect(await ui.find({ text: /^WBS-1 / })).toBeUndefined()
})

test('rowsOf: multi-ticket bundle displays first ticket + count badge', () => {
  const rows = rowsOf([
    mission('job-detail-fixes', {
      ticket: 'WBS-101',
      tickets: ['WBS-101', 'WBS-102', 'WBS-103'],
      title: 'Job detail fixes',
      stage: 'build',
    }),
  ], 0)
  expect(rows).toHaveLength(1)
  expect(rows[0].ticket).toBe('WBS-101+2')
})
