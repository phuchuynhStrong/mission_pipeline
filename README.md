# mission_pipeline

A Claude Code plugin. It ships the `pipeline` skill, the `/pboard` pane, and the
mission state script. One mission (a Linear ticket, a feature, a bug) runs through supervised
Orca workers: read > validate > spec > plan > tree > build > review. Validate checks the ticket:
a clear ticket gets a spec written by the senior alone (its choices listed as Assumptions, which
the reviewer checks against the ticket); an unclear one stops with one factory inbox item, and so does
a bug with no proof (no user report, no reproduction, no production number) or with a fix that helps
nobody until other work ships.
Say "brainstorm" to design the spec with the senior in its terminal instead.

## Install

1. Install the Orca skills this plugin depends on. They ship with the Orca CLI and are
   version-matched to your Orca build, so they are not bundled here:

   ```
   orca skills install --skill orca-cli --skill orchestration --skill linear-tickets
   ```

2. Add this marketplace and install the plugin in Claude Code:

   ```
   /plugin marketplace add phuchuynhStrong/mission_pipeline
   /plugin install pipeline@mission-pipeline
   ```

3. Type `/pipeline` with a ticket id, or hand over a feature or bug in words. Add
   `--plan-only` (or type `/pipeplan`) to stop after the plan: read > spec > plan, then
   `spec.md` + `plan.html` are committed to `docs/preparation/<id>-<slug>/` on the current
   branch. No worktree, no build, no ticket status change.

## Persistent coordinator

One long-lived coordinator session runs every mission on this Mac, in its own Orca terminal
and workspace, apart from your daily repo. It never polls: when Run mail lands, Orca types a
notice ("You have N orchestration messages…") into its idle terminal, and that starts its
turn (0.6.0). An idle coordinator takes no turns. Do not type into its terminal while it
works; a notice and your text can land together. Other tools and Claude sessions talk to it with
`orca orchestration send --to run:<shared> --type question`. `<root>` below is the installed
plugin folder; `<shared>` comes from `python3 -I <root>/scripts/state.py run`.

1. Create the workspace folder (default `~/orca/pipeline-coordinator`). Make it a git repo,
   so `orca repo add` accepts it:

   ```
   mkdir -p ~/orca/pipeline-coordinator
   git -C ~/orca/pipeline-coordinator init
   orca repo add --path ~/orca/pipeline-coordinator
   ```

2. Write its settings (accept-edits mode, the narrow allowlist, the `/compact` notes hook):

   ```
   mkdir -p ~/orca/pipeline-coordinator/.claude
   python3 -I <root>/scripts/coordinator_setup.py settings --plugin-root <root> > ~/orca/pipeline-coordinator/.claude/settings.json
   ```

3. Cutover rule: start the dedicated coordinator only when no open mission has a live
   worker. First launch by hand, and answer the one-time folder trust dialog:

   ```
   orca agent launch --agent claude --surface terminal --worktree path:$HOME/orca/pipeline-coordinator --prompt "/pipeline" --json
   ```

   Its first Binding takes over the shared Run, seeds the inbox scan, and re-arms the PR
   watchers. Then close the old coordinator session in your daily repo.

4. Install the watchdog. It runs every minute and at login, starts a new coordinator when
   the saved terminal is gone, and never types into any terminal:

   ```
   python3 -I <root>/scripts/watchdog.py plist --workspace ~/orca/pipeline-coordinator > ~/Library/LaunchAgents/com.mission-pipeline.coordinator-watchdog.plist
   launchctl load ~/Library/LaunchAgents/com.mission-pipeline.coordinator-watchdog.plist
   ```

5. When the coordinator is live but not working (fenced, a permission prompt, Run mail
   unread for more than 5 minutes), the watchdog writes a notice to the board and does not
   launch. A new watchdog
   notice replaces the older open ones, and the next ok check clears them. After two failed
   launches in a row it pauses. Fix the cause, then:

   ```
   python3 -I <root>/scripts/watchdog.py resume
   ```

6. After every plugin update, run step 2 (settings) and step 4 (plist, then `launchctl
   unload` and `load` it again) once more, and restart the coordinator only when no open
   mission has a live worker (0.6.0 drops `coord.py wait`; an old session still runs it): both files hold `<root>`, and `<root>` holds the
   plugin version, so the old paths point at a folder that is gone.

## Flow switches

New parts of the flow are off until you switch them on: `live_cases`, `wave` and `stack`.

- `state.py flow list` prints the defaults for new missions; `state.py flow set <name> on|off` changes one
  (stored in `~/.claude/pipeline/flow.json`).
- `state.py new ... --flow <name>=on|off` sets one part for one mission only (also for a bundle). `state.py epic new ... --flow <name>=on` sets
  it for an epic, and each child gets it.
- The launch form of the inbox has a checkbox "Live cases". It is off each time the form opens, and it holds for that one start.
- `live_cases` (needs `mission_ops.py live-config` first): test cases are written from the ticket before the build, and the build is
  done only when they pass on the running app. The owner page shows each case with a picture.
- `wave`: all checks start together on a draft pull request. You get at most one card for all of them.
- `stack` (epics only): a child starts when the missions it waits for have passed every check, before they are merged. Its
  diff and its draft pull request show only its own work, and you get its risk gate only after they are merged.
- A mission keeps the values it started with. A mission from before the switches has them all off.

## What the workers know about a ticket

- `mission_ops.py ticket-pack <repo-basename> <id>` writes the brief of every worker from Linear: the description, the
  comments, the linked tickets and up to 12 images for each ticket (saved as files; it says how many files it left out). It adds the text of the
  Linear project and milestone (what the work is built for), your own words for the mission and your product rules. The
  coordinator reads that text with the Linear connector; when it can not, the brief says "NOT READ" and you get a notice.
- `state.py rule add '<text>' [--kind product]` keeps a rule until `rule end <id>`. The rules in force lead
  `note show`, which the coordinator reads again after every `/compact`. Product rules go into every brief.
- `mission_ops.py lessons <repo-basename> <id>` gives the planner and the builder the defects that the gates found here in
  the last 30 days.

## Factory inbox

One local page that lists every stop where a mission waits for you (reviewer or Greptile
`NEEDS_USER`, implementer `failed`, an escalation) and lets you answer each one in the page.
The answer goes back to the coordinator as an outside ask through Orca. A left menu opens the
Inbox (stops and notices) and Missions: open missions plus done and aborted ones of the last
14 days. A mission page shows its events, a timeline of its agents (from `state.py lane`
events; missions from before lanes have no timeline), its agents, files and links.

Health reads the metrics log (`~/.claude/pipeline/metrics.jsonl`): the coordinator writes one
line after each merge (Finish). It shows 6 numbers for the last 30 days, the failures and
disagreements grouped by station and cause, the eval scores from `~/brain/evals` (or
`EVALS_DIR`), and the log lines, where you set your risk level, the validate verdict and
reverts. One tile shows the share of merged missions whose lines
needed a later fix within 14 days (`mission_ops.py later-fixes`, after each merge); a click lists the fixes, and
`later-fixes --not-a-defect <sha>` takes one out of the count. Improve lists the changes that `/factory-weekly` proposes; you start that command by
hand. Approve or reject each one; approving only records the decision.

- Start it with `/inbox`. It opens an Orca terminal titled "Factory inbox" that runs
  `node <root>/inbox/server.mjs` on 127.0.0.1 (port 47380, or `INBOX_PORT`), and prints the
  URL with its token from that terminal's output. It must run in its own Orca terminal: answers
  to the coordinator use that terminal as the Orca sender, and the coordinator's reply goes to
  its mailbox. Started any other way, the server prints a warning and those answers fail. If the
  terminal already runs, `/inbox` says so; the URL is `http://127.0.0.1:<port>/?t=<token>`
  with the token from `cat ~/.claude/pipeline/inbox-token`.
- The coordinator writes one item per stop with `state.py escalate` and closes it with
  `state.py escalate-close`. Items live in `~/.claude/pipeline/escalations/<item_id>.json`;
  the token is in `~/.claude/pipeline/inbox-token`.
- Nothing runs until you start it: no launch agent, no timer. With the server stopped, items
  still collect in the folder and show the next time you start it.

## For tool authors

A tool (or another Claude session) asks the coordinator through Orca, never by typing into
its terminal:

1. Find the Run: `python3 -I <root>/scripts/state.py run` → `<shared>`.
2. Send: `orca orchestration send --to run:<shared> --type question --subject '<title>'
   --body '<text>' --json`. Keep the `messageId` from the receipt.
3. Wait in your own terminal: `orca orchestration check --wait --full --json` (add
   `--timeout-ms <n>`). The answer is a `status` message whose `thread_id` is your
   `messageId`; one batch can hold several replies, keep the ones you did not match.
4. On a timeout, wait again. Never send the question again: the coordinator would act twice.
5. Lost the `check` result (crash, context loss)? Find the reply with `orca orchestration
   inbox --terminal <own handle> --full --json`, matched by `thread_id`.
6. Stay in a live Orca terminal until you have read the answer.
7. A worker of another Run cannot send to the shared Run (`dispatch_run_mismatch`); only
   plain terminals can.

## Multi-Machine Fleet Hub

Run multiple macOS machines under one always-on cloud dashboard while keeping each Mac's local
persistent coordinator (`~/orca/pipeline-coordinator`) and Orca runtime independent:

1. **Deploy the Cloud Hub** (Fly.io, Railway, or any VPS with Docker + Node 24):

   ```bash
   docker build -f inbox/Dockerfile -t mission-fleet-hub .
   docker run -d --name mission-fleet-hub -p 47380:47380 -v hub-data:/data \
     -e INBOX_MODE=hub \
     -e HUB_TOKEN=<32-hex-dashboard-token> \
     -e HUB_BRIDGE_TOKEN=<32-hex-bridge-token> \
     mission-fleet-hub
   ```

   Healthcheck endpoint: `GET /healthz` (`200 {"ok":true,"mode":"hub"}`). Open the dashboard at
   `https://<your-hub-domain>/?t=<HUB_TOKEN>`.

2. **Connect each Mac** with `/fleet-bridge` (runs `node <root>/inbox/bridge.mjs` in its own Orca
   terminal so `ORCA_TERMINAL_HANDLE` is set for remote commands). Save one-time config in
   `~/.claude/pipeline/bridge-config.json` (`chmod 600`):

   ```json
   {
     "hub_url": "https://<your-hub-domain>",
     "bridge_token": "<HUB_BRIDGE_TOKEN>",
     "machine_name": "MacBook Pro"
   }
   ```

3. **Capabilities in Hub mode:**
   - **Unified Dashboard:** View all Macs (`online` / `draining` / `offline`), missions, epics,
     escalations, health metrics, and remote artifact previews (`spec.md`, `plan.html`,
     `qa-handoff.html`, escalation details) streamed on demand with strict sandboxing.
   - **Remote Actions & Manual Dispatch:** Answer escalations, retry stages, toggle autopilot, and
     dispatch new missions to any online Mac from the Launch modal.
   - **Drain & Cross-Mac Transfer:** Click **Drain** on a Mac before logoff to checkpoint-push
     active branches (`mission_ops.py checkpoint`) and block new dispatches; click **Transfer** on
     any mission to hand it to another online Mac with automatic stale-owner fencing.
   - **Fleet Queue & Opt-In Auto-Dispatch:** Queue missions (`Fleet Queue` option in Launch modal)
     and optionally toggle **Auto-dispatch** (`least_loaded`, `round_robin`, or `prefer_machine`).

## WorkOS (CLI, Standalone App, Dulse & Menu Bar)

Use the composable Omarchy-style WorkOS setup around Orca without maintaining a separate desktop app:

```bash
./bin/factory install-cli     # symlink `factory` into ~/.local/bin
factory setup                 # bootstrap coordinator workspace, settings, watchdog, and /inbox
factory doctor                # unified health check (coordinator, Orca, inbox, bridge, Dulse)
factory open                  # launch Factory in a chromeless standalone window (--app)
factory install-dulse         # install the Factory WorkOS extension into Dulse (hotkeys + menu bar)
```

Factory also serves `/manifest.webmanifest` + app icons and updates the macOS Dock badge via
`navigator.setAppBadge`. See `workos/README.md` for Dulse hotkeys, SwiftBar menu bar setup,
and AeroSpace/Hammerspoon snippets.

## HTML Artifacts (`ak-render`)

Factory workers compile all HTML artifacts (`validate.html`, `plan.html`, `order.html`,
`review-*-fixes.html`, `greptile-review-fixes.html`, `owner-page.html`, `qa-handoff.html`, and
`weekly-report.html`) from declarative YAML Page Specs using
[`@bestagentkits/render`](https://github.com/bestagentkits/ak-render) (`ak-render`) through
`scripts/render.py`:

```bash
npm install -g @bestagentkits/render                 # optional global install for offline instant builds (falls back to npx)
python3 -I <root>/scripts/render.py doctor           # check Node >= 20.11 and ak-render availability
python3 -I <root>/scripts/render.py recipes          # list Factory and built-in starter recipes
python3 -I <root>/scripts/render.py recipe plan --out plan.spec.yaml
python3 -I <root>/scripts/render.py compile plan.spec.yaml --out plan.html --public
```

- Every compiled page keeps its sibling `<stem>.spec.yaml` next to `<stem>.html` so `advisor`,
  `discuss`, `gates.py`, and `mission_ops.py confirm-count` can inspect structured data without
  parsing raw HTML.
- `inbox/server.mjs` allows `font-src data:` in `DETAIL_CSP` while keeping `sandbox allow-scripts`
  and `connect-src 'none'` locked down.

## Layout

```
.claude-plugin/plugin.json     plugin manifest (userConfig.root = state folder)
.claude-plugin/marketplace.json
skills/pipeline/SKILL.md       the coordinator skill
skills/pipeline/references/    Orca command list, worker role specs, and ak-render Factory recipes (`recipes/*.yaml`)
commands/pipeplan.md           /pipeplan: the pipeline in plan mode
commands/inbox.md              /inbox: start the factory inbox page
commands/fleet-bridge.md       /fleet-bridge: connect this Mac to a central Fleet Hub
commands/factory-weekly.md     /factory-weekly: weekly summary by hand, writes proposals for Improve
commands/advisor-shadow.md     /advisor-shadow: blind test of the advisor on new stops, by hand (scripts/shadow.py)
inbox/                         factory inbox server (local + --mode hub), bridge.mjs, Dockerfile, page and tests
bin/factory                    WorkOS CLI wrapper (`scripts/workos.py`: setup, update, doctor, status, open, install-dulse)
workos/                        Dulse extension (hotkeys + menu bar), SwiftBar plugin, WM hotkey snippets, and guide
hooks/                         /pboard pane (register.tsx, hooks.json, test)
scripts/state.py               mission state: new / set / done / abort / show / list / epic
scripts/render.py              ak-render wrapper: compile / validate / recipes / catalog / describe / doctor / install
types/index.d.ts               Mission state types shared by the hook and the test
```

Mission state lives outside git in `~/.claude/pipeline/<repo-basename>/<id>.json`.
Change the folder with the plugin's `root` user config.

## Known gap

The board pane is a plugin hook module (`hooks/register.tsx`). It was developed with the
skill installed under `~/.claude/skills/pipeline`. Loading it from a marketplace install has
not been verified yet. If `/pboard` does not open, report it in an issue.
