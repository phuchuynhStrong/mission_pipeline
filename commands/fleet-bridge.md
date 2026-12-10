---
description: Start the Mac Fleet Bridge daemon in its own Orca terminal to connect this Mac to a central Fleet Hub
argument-hint: "[hub-url] [bridge-token] [--name label] (optional after saving ~/.claude/pipeline/bridge-config.json)"
---

Start the Mac Fleet Bridge in its own dedicated Orca terminal. Just like `/inbox`, it must run in
an Orca terminal (not a background shell) so remote answers, dispatches, and transferred-mission
resumes inherit `ORCA_TERMINAL_HANDLE` for `orca orchestration send`.

1. Check if a `Fleet Bridge` terminal is already running:

   ```
   orca terminal list --json
   ```

   If a terminal in `result.terminals` has the title `Fleet Bridge`, read its recent output
   (`orca terminal read --terminal <handle> --json`). If it shows `Starting Mac Bridge` and
   `full sync ok` (no exit/error), tell the user it is already running (print its handle) and stop.
   If it exited or errored, close it (`orca terminal close --terminal <handle> --json`) and continue.

2. Check configuration (`~/.claude/pipeline/bridge-config.json`, or `$PIPELINE_HOME/bridge-config.json`):

   - If the user passed a Hub URL and bridge token in the command arguments, save them with mode
     `0600` to `~/.claude/pipeline/bridge-config.json`:

     ```json
     {
       "hub_url": "<hub-url>",
       "bridge_token": "<bridge-token>",
       "machine_name": "<optional label>"
     }
     ```

   - If `bridge-config.json` does not exist and no URL/token was given, ask the user for the
     Cloud Hub URL (`HUB_URL`) and Bridge token (`HUB_BRIDGE_TOKEN`) printed when the Hub started,
     then save `bridge-config.json` (`chmod 600`) and proceed.

3. Start the bridge in a new Orca terminal (one command):

   ```
   orca terminal create --worktree path:${CLAUDE_PLUGIN_ROOT} --title "Fleet Bridge" --command "node ${CLAUDE_PLUGIN_ROOT}/inbox/bridge.mjs" --json
   ```

   Take the terminal handle from the JSON result.

4. Read the terminal's output until `full sync ok` (or an error) appears (poll ~1 s, stop after 10 s):

   ```
   orca terminal read --terminal <handle> --json
   ```

   Report the machine ID, Hub URL, sync confirmation, and terminal handle. To stop the bridge, the
   user presses Ctrl-C in that terminal or closes it.
