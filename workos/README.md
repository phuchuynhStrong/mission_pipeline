# Factory WorkOS (Omarchy-style Setup around Orca + Dulse)

Keep Factory as a fast, zero-build **web application** while giving it first-class macOS WorkOS ergonomics alongside **Orca** and **Dulse**.

## 1. Install the `factory` CLI

```bash
./bin/factory install-cli
```

This symlinks `bin/factory` into `~/.local/bin/factory` (ensure `~/.local/bin` is on your `PATH`).

### Daily commands

```bash
factory setup            # Idempotent bootstrap: coordinator workspace, settings, watchdog, /inbox
factory setup --with-bridge  # Also ensures Fleet Bridge is running if bridge-config.json exists
factory update           # Sync drifted coordinator settings & reload watchdog after plugin updates
factory doctor           # Unified health check (coordinator, Orca, inbox, bridge, Dulse)
factory status           # Fast snapshot of waiting stops, open missions, coordinator & inbox
factory open             # Open Factory in a chromeless standalone app window (--app)
factory open --hub       # Open Cloud Fleet Hub
factory open --mode orca # Open inside Orca's embedded browser
```

## 2. Install Factory as a Standalone App (PWA + Dock Badge)

Factory serves `/manifest.webmanifest` and PNG/SVG icons directly from `inbox/server.mjs` and updates the macOS Dock badge automatically via `navigator.setAppBadge(waitingCount)`.

- **Chrome / Brave / Arc / Edge:** Open Factory (`factory open`) or click **Install Factory** in the address bar — or just let `factory open` launch it in chromeless `--app` mode.
- **Safari:** Open Factory URL → **File → Add to Dock…**

## 3. Install the Dulse Extension (Hotkeys + Menu Bar)

```bash
factory install-dulse
```

This copies `workos/dulse-extension` into `~/Library/Application Support/Dulse/extensions/factory-workos`.

Commands included in Dulse:
- **Open Factory** (`no-view`): Bind a global hotkey in Dulse (e.g. `⌘⇧F`) to summon Factory from anywhere.
- **Focus Orca** (`no-view`): Bind a companion hotkey (e.g. `⌘⇧O`) to flip between Factory and Orca instantly.
- **Factory Inbox & Missions** (`view`): Search waiting stops and active missions; press Enter to open Factory or focus the worker's Orca terminal.
- **Factory WorkOS Doctor** (`view`): Inspect all WorkOS checks and run `Sync / Setup` with one click.
- **Factory Menu Bar** (`menu-bar`, 30s): Native macOS menu bar indicator right inside Dulse showing `⚡ N` pending stops or `● M` active missions.

## 4. Optional: Standalone SwiftBar / xbar Menu Bar Plugin

If you prefer SwiftBar/xbar over Dulse's menu bar item:

```bash
ln -sf "$(pwd)/workos/menubar/factory.30s.py" ~/SwiftBar/factory.30s.py
```

## 5. Optional: AeroSpace / Hammerspoon Hotkeys

Ready-to-drop snippets live in:
- `workos/hotkeys/aerospace.toml.snippet`
- `workos/hotkeys/hammerspoon.lua`
