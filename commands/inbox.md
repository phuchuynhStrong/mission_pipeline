---
description: Start the factory inbox page (a localhost server) in its own Orca terminal and print its URL
argument-hint: "(no arguments; set INBOX_PORT to use another port)"
---

Start the factory inbox server by hand, in its own Orca terminal. It must run there, not as a
background shell, for interactive use: answers to the coordinator go out with `orca orchestration send`,
which takes the sender from the terminal's `ORCA_TERMINAL_HANDLE`. The coordinator's reply goes to that
terminal's mailbox; nothing is typed into the terminal.

> **Auto-start note:** On the first `scripts/state.py escalate` write, if no local inbox server is
> reachable on `127.0.0.1:<INBOX_PORT or 47380>`, `state.py` automatically starts `inbox/server.mjs`
> in the background (detached, logging to `<PIPELINE_HOME>/inbox-server.log`, using
> `resolveSenderTerminal` fallback for headless delivery). Set `INBOX_NO_AUTOSTART=1` to disable
> auto-start (and temporary `PIPELINE_HOME` directories used by tests are skipped automatically).
> Running `/inbox` still ensures a dedicated Orca terminal when you prefer one.

1. Look for a server that already runs:

   ```
   orca terminal list --json
   ```

   If a terminal in `result.terminals` has the title `Factory inbox`, check that its server
   answers before you say it runs. Take the port from its `Factory inbox: http://127.0.0.1:<port>/`
   line (`orca terminal read --terminal <handle> --json`; 47380 when the line is not there), then:

   ```
   curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:<port>/
   ```

   It prints `403` when the server is alive (the request has no token). Any other output (for
   example `000`): the server is not alive. Close that terminal
   (`orca terminal close --terminal <handle> --json`) and go to step 2.

   Alive: do not start a second one. Tell the user the inbox already runs in that terminal (give
   its handle), and print how to find the URL:

   ```
   cat ~/.claude/pipeline/inbox-token
   ```

   The URL is `http://127.0.0.1:47380/?t=<token>` (another port if it was started with
   `INBOX_PORT`; the terminal's `Factory inbox:` line shows the full URL). If `PIPELINE_HOME`
   is set, the token file is `$PIPELINE_HOME/inbox-token`. Stop here.

2. Start it in a new terminal (one command, nothing else):

   ```
   orca terminal create --worktree path:${CLAUDE_PLUGIN_ROOT} --title "Factory inbox" --command "node ${CLAUDE_PLUGIN_ROOT}/inbox/server.mjs" --json
   ```

   Take the terminal handle from the JSON result.

3. Read the terminal's output until the URL line shows (wait a second between reads; stop after
   about 10 s):

   ```
   orca terminal read --terminal <handle> --json
   ```

   Print to the user, exactly as they are, the `Factory inbox: http://127.0.0.1:<port>/?t=<token>`
   line, the `Pipeline home: <path>` line, and any `WARNING:` or
   `recovered N item(s) stuck in sending` line. The `?t=<token>` part is required: the page
   refuses requests without it. Also print the terminal handle; to stop the server, the user
   presses Ctrl-C in that terminal or closes it.

If the output shows `EADDRINUSE` (the port is busy), tell the user the port is busy and print how
to start it on another port:

```
orca terminal create --worktree path:${CLAUDE_PLUGIN_ROOT} --title "Factory inbox" --command "INBOX_PORT=<free port> node ${CLAUDE_PLUGIN_ROOT}/inbox/server.mjs" --json
```

Any other error (from `orca terminal create` or in the output): print it as it is. Do not retry
on your own. Do not open the page, answer an item, or start anything else.
