#!/usr/bin/env python3
"""Omarchy-style WorkOS CLI for Mission Pipeline around Orca.

Subcommands:
  workos.py setup          Idempotent bootstrap: coordinator workspace, settings, watchdog, inbox (+ optional bridge)
  workos.py update         Sync drifted coordinator settings & watchdog plist after plugin update
  workos.py doctor         Unified health check (coordinator, Orca, inbox, bridge, Dulse)
  workos.py status         Fast JSON/text snapshot for humans, Dulse, and menu bar helpers
  workos.py open           Launch/focus Factory in chromeless app mode, Orca browser, or default browser
  workos.py install-cli    Symlink `bin/factory` into ~/.local/bin (or custom dir)
  workos.py install-dulse  Install/sync the bundled Dulse extension into Dulse's extensions folder
  workos.py provider       Show or switch the global worker LLM provider (claude, codex, antigravity)
  workos.py sync-skills    Sync ~/.claude/skills and Claude plugins to Antigravity (~/.gemini/config) & Codex (~/.agents/skills)
"""
import argparse
import datetime
import json
import os
import shutil
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
PLUGIN_ROOT = os.path.dirname(HERE)
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import coordinator_setup as cs  # noqa: E402
import render as ak_render  # noqa: E402

DEFAULT_INBOX_PORT = 47380
DULSE_APP = "/Applications/Dulse.app"
DEFAULT_DULSE_EXT_DIR = os.path.expanduser("~/Library/Application Support/Dulse/extensions/factory-workos")
DEFAULT_DULSE_ESBUILD = os.path.expanduser("~/Library/Application Support/Dulse/toolchain/node_modules/.bin/esbuild")
CHROMIUM_APPS = [
    ("Google Chrome", "/Applications/Google Chrome.app"),
    ("Brave Browser", "/Applications/Brave Browser.app"),
    ("Arc", "/Applications/Arc.app"),
    ("Microsoft Edge", "/Applications/Microsoft Edge.app"),
    ("Chromium", "/Applications/Chromium.app"),
]
WAITING_STATUSES = {"open", "delivery_failed"}
TERMINAL_STAGES = {"done", "aborted"}


def default_plugin_root():
    return os.environ.get("CLAUDE_PLUGIN_ROOT") or PLUGIN_ROOT


def default_inbox_port():
    raw = os.environ.get("INBOX_PORT", "").strip()
    if raw.isdigit():
        return int(raw)
    return DEFAULT_INBOX_PORT


def _read_json(path):
    try:
        with open(path, "r", encoding="utf-8") as fh:
            return json.load(fh), None
    except FileNotFoundError:
        return None, "missing"
    except Exception as exc:
        return None, str(exc)


def _read_text(path):
    try:
        with open(path, "r", encoding="utf-8") as fh:
            return fh.read().strip(), None
    except FileNotFoundError:
        return None, "missing"
    except Exception as exc:
        return None, str(exc)


def _run_orca(args, run_cmd=subprocess.run, timeout=15):
    try:
        res = run_cmd(["orca", *args], capture_output=True, text=True, timeout=timeout, check=False)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return None, str(exc)
    if res.returncode != 0:
        msg = (res.stderr or res.stdout or f"orca exited {res.returncode}").strip()
        return None, msg
    try:
        data = json.loads(res.stdout)
    except ValueError as exc:
        return None, f"invalid JSON from orca: {exc}"
    if isinstance(data, dict) and data.get("ok") is False:
        err = data.get("error") or {}
        return None, err.get("message") or "orca returned error"
    return data, None


def _http_probe(url, timeout=1.5):
    """Return HTTP status code (int) or 0 if unreachable."""
    req = urllib.request.Request(url, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return int(resp.status)
    except urllib.error.HTTPError as exc:
        return int(exc.code)
    except Exception:
        return 0


def _list_orca_terminals(run_cmd=subprocess.run):
    data, err = _run_orca(["terminal", "list", "--json"], run_cmd=run_cmd)
    if err or not isinstance(data, dict):
        return None, err or "unexpected response"
    terms = (data.get("result") or {}).get("terminals")
    if not isinstance(terms, list):
        return [], None
    return terms, None


def _find_terminal_by_title(terminals, title):
    for t in terminals or []:
        if isinstance(t, dict) and t.get("title") == title:
            return t
    return None


def resolve_factory_url(pipeline_home=None, port=None, use_hub=False, hub_token=None):
    """Return (url, error) for local Factory inbox or Cloud Fleet Hub."""
    home = os.path.abspath(os.path.expanduser(pipeline_home or cs.default_pipeline_home()))
    if use_hub:
        cfg, err = _read_json(os.path.join(home, "bridge-config.json"))
        if err or not isinstance(cfg, dict) or not cfg.get("hub_url"):
            return None, f"hub_url not found in {os.path.join(home, 'bridge-config.json')}"
        base = str(cfg["hub_url"]).rstrip("/")
        tok = (hub_token or os.environ.get("HUB_TOKEN") or cfg.get("dashboard_token") or "").strip()
        if tok:
            return f"{base}/?t={urllib.parse.quote(tok, safe='')}", None
        return base + "/", None

    p = port or default_inbox_port()
    tok, err = _read_text(os.path.join(home, "inbox-token"))
    if err or not tok:
        return None, f"inbox token missing at {os.path.join(home, 'inbox-token')} (start /inbox first)"
    return f"http://127.0.0.1:{p}/?t={urllib.parse.quote(tok, safe='')}", None


def collect_status(pipeline_home=None, port=None, http_probe=_http_probe, now_utc=None):
    """Fast local status snapshot for humans, menu bar, and Dulse."""
    home = os.path.abspath(os.path.expanduser(pipeline_home or cs.default_pipeline_home()))
    p = port or default_inbox_port()
    now = now_utc or datetime.datetime.now(datetime.timezone.utc)

    # 1. Waiting escalations
    waiting = []
    esc_dir = os.path.join(home, "escalations")
    if os.path.isdir(esc_dir):
        for fname in sorted(os.listdir(esc_dir)):
            if not fname.endswith(".json"):
                continue
            item, err = _read_json(os.path.join(esc_dir, fname))
            if err or not isinstance(item, dict):
                continue
            if item.get("status") not in WAITING_STATUSES:
                continue
            m = item.get("mission") if isinstance(item.get("mission"), dict) else {}
            waiting.append({
                "id": item.get("id") or fname[:-5],
                "status": item.get("status"),
                "station": item.get("station") or "",
                "mission_id": m.get("id") or "",
                "ticket": m.get("ticket") or "",
                "title": m.get("title") or "",
                "question": str(item.get("question") or "").strip(),
                "created_at": item.get("created_at") or "",
            })
    waiting.sort(key=lambda x: x.get("created_at") or "", reverse=True)

    # 2. Open missions
    missions = []
    if os.path.isdir(home):
        for entry in sorted(os.listdir(home)):
            if entry in cs.NOT_MISSION_DIRS or entry.startswith("."):
                continue
            sub = os.path.join(home, entry)
            if not os.path.isdir(sub):
                continue
            for fname in sorted(os.listdir(sub)):
                if not fname.endswith(".json"):
                    continue
                data, err = _read_json(os.path.join(sub, fname))
                if err or not isinstance(data, dict):
                    continue
                if data.get("stage") in TERMINAL_STAGES:
                    continue
                worker_terminal = None
                workers = data.get("workers")
                if isinstance(workers, dict):
                    for w in workers.values():
                        if isinstance(w, dict) and w.get("terminal"):
                            worker_terminal = w.get("terminal")
                missions.append({
                    "id": data.get("id") or fname[:-5],
                    "repo_slug": entry,
                    "ticket": data.get("ticket") or "",
                    "title": data.get("title") or "",
                    "stage": data.get("stage") or "",
                    "attention": data.get("attention") or "",
                    "worker_terminal": worker_terminal,
                })

    # 3. Coordinator health
    wd, _ = _read_json(os.path.join(home, "watchdog.json"))
    hb, _ = _read_json(os.path.join(home, "heartbeat"))
    coord_status = "unknown"
    coord_age_sec = None
    coord_terminal = None
    if isinstance(hb, dict):
        coord_terminal = hb.get("terminal")
        if isinstance(hb.get("at"), str):
            try:
                at = datetime.datetime.fromisoformat(hb["at"].replace("Z", "+00:00"))
                coord_age_sec = max(0, int((now - at).total_seconds()))
                coord_status = "ok" if coord_age_sec <= 300 else "stale"
            except ValueError:
                coord_status = "unknown"
    if isinstance(wd, dict) and wd.get("paused"):
        coord_status = "paused"

    # 4. Inbox & Hub URLs
    inbox_url, _ = resolve_factory_url(pipeline_home=home, port=p, use_hub=False)
    hub_url, _ = resolve_factory_url(pipeline_home=home, port=p, use_hub=True)
    inbox_http = http_probe(f"http://127.0.0.1:{p}/healthz")
    inbox_alive = inbox_http == 200

    return {
        "ok": True,
        "pipeline_home": home,
        "waiting_count": len(waiting),
        "waiting": waiting,
        "open_missions_count": len(missions),
        "missions": missions,
        "coordinator": {
            "status": coord_status,
            "age_sec": coord_age_sec,
            "terminal": coord_terminal,
            "paused": bool(isinstance(wd, dict) and wd.get("paused")),
        },
        "inbox": {
            "alive": inbox_alive,
            "port": p,
            "url": inbox_url,
        },
        "hub_url": hub_url,
    }


def diagnose_workos(plugin_root=None, workspace=None, plist_path=None, pipeline_home=None,
                    port=None, dulse_app=DULSE_APP, dulse_ext_dir=DEFAULT_DULSE_EXT_DIR,
                    run_cmd=subprocess.run, http_probe=_http_probe, now_utc=None,
                    render_diagnose=None):
    """Combined WorkOS doctor across coordinator, Orca, inbox, bridge, Dulse, and ak-render."""
    root = os.path.abspath(os.path.expanduser(plugin_root or default_plugin_root())).rstrip("/")
    home = os.path.abspath(os.path.expanduser(pipeline_home or cs.default_pipeline_home()))
    p = port or default_inbox_port()

    base = cs.diagnose(root, workspace=workspace, plist_path=plist_path, pipeline_home=home, now_utc=now_utc)
    checks = list(base["checks"])

    # Orca CLI check
    _, orca_err = _run_orca(["status", "--json"], run_cmd=run_cmd)
    if orca_err:
        checks.append({"name": "orca", "status": "error", "message": f"orca unreachable: {orca_err}"})
    else:
        checks.append({"name": "orca", "status": "ok", "message": "Orca runtime responding"})

    # List terminals once for inbox + bridge checks
    terms, terms_err = _list_orca_terminals(run_cmd=run_cmd)

    # Factory inbox check
    inbox_term = _find_terminal_by_title(terms, "Factory inbox") if terms is not None else None
    code = http_probe(f"http://127.0.0.1:{p}/healthz")
    tok, _ = _read_text(os.path.join(home, "inbox-token"))
    if code == 200 and inbox_term:
        checks.append({"name": "inbox", "status": "ok", "message": f"running on 127.0.0.1:{p} (terminal={inbox_term.get('handle') or inbox_term.get('id')})"})
    elif code == 200:
        checks.append({"name": "inbox", "status": "warn", "message": f"server listening on 127.0.0.1:{p} without a 'Factory inbox' Orca terminal (answers may fail)"})
    elif tok:
        checks.append({"name": "inbox", "status": "warn", "message": f"not running on 127.0.0.1:{p} (run `factory setup` or `/inbox`)"})
    else:
        checks.append({"name": "inbox", "status": "warn", "message": "not started yet (no inbox-token)"})

    # Fleet bridge check
    bridge_cfg_path = os.path.join(home, "bridge-config.json")
    if os.path.exists(bridge_cfg_path):
        bridge_term = _find_terminal_by_title(terms, "Fleet Bridge") if terms is not None else None
        if bridge_term:
            checks.append({"name": "bridge", "status": "ok", "message": f"Fleet Bridge running (terminal={bridge_term.get('handle') or bridge_term.get('id')})"})
        else:
            checks.append({"name": "bridge", "status": "warn", "message": "bridge-config.json present but Fleet Bridge terminal is not running"})
    else:
        checks.append({"name": "bridge", "status": "ok", "message": "not configured (local mode)"})

    # Dulse integration check
    ext_manifest = os.path.join(os.path.expanduser(dulse_ext_dir), "package.json")
    if os.path.exists(dulse_app):
        if os.path.exists(ext_manifest):
            checks.append({"name": "dulse", "status": "ok", "message": f"Dulse installed; factory-workos extension present at {dulse_ext_dir}"})
        else:
            checks.append({"name": "dulse", "status": "warn", "message": "Dulse installed, but factory-workos extension not installed (run `factory install-dulse`)"})
    else:
        checks.append({"name": "dulse", "status": "ok", "message": "Dulse.app not present (optional)"})

    # ak-render artifact compiler check
    r_diag = (render_diagnose or ak_render.diagnose)()
    checks.append({
        "name": "ak-render",
        "status": r_diag["status"],
        "message": r_diag["message"],
        "mode": r_diag.get("ak_render_mode"),
    })

    if terms_err and not orca_err:
        checks.append({"name": "terminals", "status": "warn", "message": f"could not list Orca terminals: {terms_err}"})

    ok = all(c["status"] == "ok" for c in checks)
    return {
        "ok": ok,
        "plugin_root": base["plugin_root"],
        "workspace": base["workspace"],
        "plist_path": base["plist_path"],
        "pipeline_home": base["pipeline_home"],
        "safe_to_restart": base["safe_to_restart"],
        "checks": checks,
    }


def ensure_inbox_terminal(plugin_root, port=None, dry_run=False, run_cmd=subprocess.run, http_probe=_http_probe):
    """Ensure the Factory inbox server runs inside its own Orca terminal."""
    p = port or default_inbox_port()
    root = os.path.abspath(os.path.expanduser(plugin_root)).rstrip("/")
    actions = []
    terms, err = _list_orca_terminals(run_cmd=run_cmd)
    if err:
        return {"ok": False, "actions": actions, "error": f"cannot list Orca terminals: {err}"}

    existing = _find_terminal_by_title(terms, "Factory inbox")
    alive = http_probe(f"http://127.0.0.1:{p}/healthz") == 200
    if existing and alive:
        return {"ok": True, "actions": actions, "already_running": True, "handle": existing.get("handle") or existing.get("id")}

    if existing and not alive:
        handle = existing.get("handle") or existing.get("id")
        actions.append(f"close stale Factory inbox terminal {handle}")
        if not dry_run and handle:
            _run_orca(["terminal", "close", "--terminal", str(handle), "--json"], run_cmd=run_cmd)

    cmd_str = f"INBOX_PORT={p} node {root}/inbox/server.mjs" if p != DEFAULT_INBOX_PORT else f"node {root}/inbox/server.mjs"
    actions.append(f"create Orca terminal 'Factory inbox' running `{cmd_str}`")
    if dry_run:
        return {"ok": True, "actions": actions, "dry_run": True}

    res, create_err = _run_orca(
        ["terminal", "create", "--worktree", f"path:{root}", "--title", "Factory inbox", "--command", cmd_str, "--json"],
        run_cmd=run_cmd,
    )
    if create_err:
        return {"ok": False, "actions": actions, "error": create_err}
    handle = ((res or {}).get("result") or {}).get("handle") or ((res or {}).get("result") or {}).get("id")
    return {"ok": True, "actions": actions, "handle": handle}


def ensure_bridge_terminal(plugin_root, pipeline_home=None, dry_run=False, run_cmd=subprocess.run):
    """Ensure Fleet Bridge runs in its own Orca terminal when bridge-config.json exists."""
    home = os.path.abspath(os.path.expanduser(pipeline_home or cs.default_pipeline_home()))
    root = os.path.abspath(os.path.expanduser(plugin_root)).rstrip("/")
    actions = []
    if not os.path.exists(os.path.join(home, "bridge-config.json")):
        return {"ok": True, "actions": actions, "skipped": "bridge-config.json not found"}

    terms, err = _list_orca_terminals(run_cmd=run_cmd)
    if err:
        return {"ok": False, "actions": actions, "error": f"cannot list Orca terminals: {err}"}
    existing = _find_terminal_by_title(terms, "Fleet Bridge")
    if existing:
        return {"ok": True, "actions": actions, "already_running": True, "handle": existing.get("handle") or existing.get("id")}

    cmd_str = f"node {root}/inbox/bridge.mjs"
    actions.append(f"create Orca terminal 'Fleet Bridge' running `{cmd_str}`")
    if dry_run:
        return {"ok": True, "actions": actions, "dry_run": True}

    res, create_err = _run_orca(
        ["terminal", "create", "--worktree", f"path:{root}", "--title", "Fleet Bridge", "--command", cmd_str, "--json"],
        run_cmd=run_cmd,
    )
    if create_err:
        return {"ok": False, "actions": actions, "error": create_err}
    handle = ((res or {}).get("result") or {}).get("handle") or ((res or {}).get("result") or {}).get("id")
    return {"ok": True, "actions": actions, "handle": handle}


def run_setup(plugin_root=None, workspace=None, plist_path=None, pipeline_home=None,
              port=None, start_inbox=True, start_bridge=False, reload_agent=True,
              dry_run=False, run_cmd=subprocess.run, http_probe=_http_probe):
    """Idempotent WorkOS bootstrap."""
    root = os.path.abspath(os.path.expanduser(plugin_root or default_plugin_root())).rstrip("/")
    ws = os.path.abspath(os.path.expanduser(workspace or cs.default_workspace()))
    home = os.path.abspath(os.path.expanduser(pipeline_home or cs.default_pipeline_home()))
    actions = []

    # 1. Ensure coordinator workspace & git repo
    if not os.path.isdir(ws):
        actions.append(f"mkdir -p {ws}")
        if not dry_run:
            os.makedirs(ws, exist_ok=True)
    if not os.path.isdir(os.path.join(ws, ".git")):
        actions.append(f"git -C {ws} init")
        if not dry_run:
            res = run_cmd(["git", "-C", ws, "init"], capture_output=True, text=True, check=False)
            if res.returncode != 0:
                return {"ok": False, "actions": actions, "error": (res.stderr or res.stdout or "git init failed").strip()}

    # 2. Register workspace in Orca if missing
    repos_data, repos_err = _run_orca(["repo", "list", "--json"], run_cmd=run_cmd)
    if not repos_err and isinstance(repos_data, dict):
        repos = (repos_data.get("result") or {}).get("repos") or []
        known = {os.path.abspath(str(r.get("path") or "")) for r in repos if isinstance(r, dict)}
        if ws not in known:
            actions.append(f"orca repo add --path {ws}")
            if not dry_run:
                _, add_err = _run_orca(["repo", "add", "--path", ws, "--json"], run_cmd=run_cmd)
                if add_err:
                    return {"ok": False, "actions": actions, "error": f"orca repo add failed: {add_err}"}

    # 3. Sync coordinator settings & watchdog plist
    sync_res = cs.sync_setup(
        root, workspace=ws, plist_path=plist_path, pipeline_home=home,
        reload_agent=reload_agent, dry_run=dry_run, run_cmd=run_cmd,
    )
    actions.extend(sync_res.get("actions") or [])
    if not sync_res.get("ok"):
        return {"ok": False, "actions": actions, "error": sync_res.get("error"), "safe_to_restart": sync_res.get("safe_to_restart", True)}

    # 4. Ensure Factory inbox terminal
    if start_inbox:
        ib = ensure_inbox_terminal(root, port=port, dry_run=dry_run, run_cmd=run_cmd, http_probe=http_probe)
        actions.extend(ib.get("actions") or [])
        if not ib.get("ok"):
            return {"ok": False, "actions": actions, "error": ib.get("error"), "safe_to_restart": sync_res.get("safe_to_restart", True)}

    # 5. Optional Fleet Bridge terminal
    if start_bridge:
        br = ensure_bridge_terminal(root, pipeline_home=home, dry_run=dry_run, run_cmd=run_cmd)
        actions.extend(br.get("actions") or [])
        if not br.get("ok"):
            return {"ok": False, "actions": actions, "error": br.get("error"), "safe_to_restart": sync_res.get("safe_to_restart", True)}

    return {
        "ok": True,
        "dry_run": dry_run,
        "actions": actions,
        "safe_to_restart": sync_res.get("safe_to_restart", True),
    }


def detect_chromium_app(exists=os.path.exists):
    for name, app_path in CHROMIUM_APPS:
        if exists(app_path):
            return name
    return None


def _focus_existing_chromium_window(browser_app, url, run_cmd=subprocess.run):
    """Focus an existing Factory Mission Control window/tab in a Chromium browser. Returns True if focused."""
    parsed = urllib.parse.urlparse(url)
    origin = f"{parsed.scheme}://{parsed.netloc}"
    # Escape double quotes for AppleScript string literals
    app_esc = browser_app.replace("\\", "\\\\").replace('"', '\\"')
    origin_esc = origin.replace("\\", "\\\\").replace('"', '\\"')
    script = f'''
if application "{app_esc}" is running then
  tell application "{app_esc}"
    repeat with w in windows
      set tabIdx to 0
      repeat with t in tabs of w
        set tabIdx to tabIdx + 1
        set u to URL of t
        set ttl to title of t
        if (u starts with "{origin_esc}") or (ttl contains "Factory Mission Control") then
          set active tab index of w to tabIdx
          set index of w to 1
          activate
          return "focused"
        end if
      end repeat
    end repeat
  end tell
end if
return "not_found"
'''
    try:
        res = run_cmd(["osascript", "-e", script], capture_output=True, text=True, timeout=5, check=False)
        return res.returncode == 0 and (res.stdout or "").strip() == "focused"
    except (OSError, subprocess.TimeoutExpired):
        return False


def open_factory(pipeline_home=None, port=None, use_hub=False, hub_token=None,
                 mode="auto", print_url=False, force_new=False, run_cmd=subprocess.run, exists=os.path.exists):
    """Open or focus Factory in a chromeless app window, Orca browser, or default browser."""
    url, err = resolve_factory_url(pipeline_home=pipeline_home, port=port, use_hub=use_hub, hub_token=hub_token)
    if err:
        return {"ok": False, "error": err}
    if print_url:
        return {"ok": True, "url": url, "mode": "print"}

    chosen = mode
    browser_app = detect_chromium_app(exists=exists) if mode in ("auto", "app") else None
    if mode == "auto":
        chosen = "app" if browser_app else "browser"

    if chosen == "app" and browser_app:
        if not force_new and _focus_existing_chromium_window(browser_app, url, run_cmd=run_cmd):
            return {"ok": True, "url": url, "mode": "focused", "browser": browser_app}
        cmd = ["open", "-na", browser_app, "--args", f"--app={url}"]
        res = run_cmd(cmd, capture_output=True, text=True, check=False)
        if res.returncode != 0:
            return {"ok": False, "url": url, "mode": chosen, "error": (res.stderr or res.stdout or "open failed").strip()}
        return {"ok": True, "url": url, "mode": "app", "browser": browser_app, "command": cmd}

    if chosen == "orca":
        res = run_cmd(["orca", "browser", "open", url], capture_output=True, text=True, check=False)
        if res.returncode == 0:
            return {"ok": True, "url": url, "mode": "orca"}
        # Fall back to system default open if orca browser subcommand is unavailable
        chosen = "browser"

    cmd = ["open", url]
    res = run_cmd(cmd, capture_output=True, text=True, check=False)
    if res.returncode != 0:
        return {"ok": False, "url": url, "mode": chosen, "error": (res.stderr or res.stdout or "open failed").strip()}
    return {"ok": True, "url": url, "mode": chosen, "command": cmd}


def install_cli(plugin_root=None, target_dir="~/.local/bin"):
    """Symlink bin/factory into target_dir/factory."""
    root = os.path.abspath(os.path.expanduser(plugin_root or default_plugin_root())).rstrip("/")
    src = os.path.join(root, "bin", "factory")
    if not os.path.exists(src):
        return {"ok": False, "error": f"missing wrapper at {src}"}
    dest_dir = os.path.abspath(os.path.expanduser(target_dir))
    os.makedirs(dest_dir, exist_ok=True)
    dest = os.path.join(dest_dir, "factory")
    if os.path.islink(dest) or os.path.exists(dest):
        os.unlink(dest)
    os.symlink(src, dest)
    return {"ok": True, "source": src, "target": dest}


def install_dulse_extension(plugin_root=None, target_dir=DEFAULT_DULSE_EXT_DIR,
                            esbuild_bin=DEFAULT_DULSE_ESBUILD, run_cmd=subprocess.run):
    """Copy/sync workos/dulse-extension into Dulse's extensions directory and bundle commands with esbuild."""
    root = os.path.abspath(os.path.expanduser(plugin_root or default_plugin_root())).rstrip("/")
    src = os.path.join(root, "workos", "dulse-extension")
    if not os.path.isdir(src):
        return {"ok": False, "error": f"missing Dulse extension source at {src}"}
    dest = os.path.abspath(os.path.expanduser(target_dir))
    os.makedirs(dest, exist_ok=True)
    copied = []
    for item in ("package.json", "tsconfig.json", "assets", "src"):
        s = os.path.join(src, item)
        d = os.path.join(dest, item)
        if not os.path.exists(s):
            continue
        if os.path.isdir(s):
            if os.path.exists(d):
                shutil.rmtree(d)
            shutil.copytree(s, d)
        else:
            shutil.copy2(s, d)
        copied.append(item)

    bundled = []
    eb = os.path.expanduser(esbuild_bin) if esbuild_bin else None
    pkg, _ = _read_json(os.path.join(dest, "package.json"))
    commands = (pkg or {}).get("commands") or []
    if eb and os.path.exists(eb) and commands:
        for cmd in commands:
            name = cmd.get("name") if isinstance(cmd, dict) else None
            if not name:
                continue
            entry = os.path.join(dest, "src", f"{name}.tsx")
            if not os.path.exists(entry):
                continue
            outfile = os.path.join(dest, f"{name}.js")
            res = run_cmd([
                eb, entry,
                "--bundle",
                "--platform=node",
                "--format=cjs",
                "--jsx=automatic",
                "--sourcemap",
                "--minify",
                "--external:@raycast/api",
                "--external:react",
                "--external:react/jsx-runtime",
                f"--outfile={outfile}",
            ], capture_output=True, text=True, check=False)
            if res.returncode != 0:
                return {
                    "ok": False,
                    "source": src,
                    "target": dest,
                    "copied": copied,
                    "bundled": bundled,
                    "error": f"esbuild failed for {name}: {(res.stderr or res.stdout or '').strip()}",
                }
            bundled.append(f"{name}.js")

    return {"ok": True, "source": src, "target": dest, "copied": copied, "bundled": bundled}


def sync_skills(claude_skills_dir=None, target_dirs=None, import_plugins=True,
                dry_run=False, run_cmd=subprocess.run):
    """Symlink loose ~/.claude/skills/* into Antigravity & shared agent skill dirs, and run `agy plugin import claude`."""
    src_dir = os.path.abspath(os.path.expanduser(claude_skills_dir or "~/.claude/skills"))
    targets = [
        os.path.abspath(os.path.expanduser(d))
        for d in (target_dirs or ["~/.gemini/config/skills", "~/.agents/skills"])
    ]
    linked = []
    skipped = []
    errors = []

    if os.path.isdir(src_dir):
        for name in sorted(os.listdir(src_dir)):
            if name.startswith("."):
                continue
            src = os.path.join(src_dir, name)
            if not os.path.isdir(src) or not os.path.isfile(os.path.join(src, "SKILL.md")):
                continue
            for tdir in targets:
                dst = os.path.join(tdir, name)
                if os.path.lexists(dst):
                    skipped.append({"skill": name, "target": dst, "reason": "exists"})
                    continue
                if dry_run:
                    linked.append({"skill": name, "src": src, "target": dst, "dry_run": True})
                    continue
                try:
                    os.makedirs(tdir, exist_ok=True)
                    os.symlink(src, dst)
                    linked.append({"skill": name, "src": src, "target": dst})
                except OSError as exc:
                    errors.append(f"symlink {dst}: {exc}")

    plugin_import = {"attempted": False, "ok": True, "output": ""}
    if import_plugins:
        agy_bin = shutil.which("agy")
        if agy_bin:
            plugin_import["attempted"] = True
            if dry_run:
                plugin_import["output"] = "(dry-run) would run: agy plugin import claude"
            else:
                try:
                    r = run_cmd([agy_bin, "plugin", "import", "claude"], capture_output=True, text=True, timeout=120)
                    plugin_import["ok"] = (r.returncode == 0)
                    plugin_import["output"] = ((r.stdout or "") + (r.stderr or "")).strip()
                    if r.returncode != 0:
                        errors.append(f"agy plugin import claude exited {r.returncode}")
                except (OSError, subprocess.TimeoutExpired) as exc:
                    plugin_import["ok"] = False
                    plugin_import["output"] = str(exc)
                    errors.append(f"agy plugin import claude: {exc}")

    return {
        "ok": len(errors) == 0,
        "source": src_dir,
        "targets": targets,
        "linked": linked,
        "skipped": skipped,
        "plugin_import": plugin_import,
        "errors": errors,
        "dry_run": dry_run,
    }


def main(argv=None):
    p = argparse.ArgumentParser(prog="factory", description="Mission Pipeline WorkOS CLI")
    sub = p.add_subparsers(dest="cmd", required=True)

    # setup
    sp = sub.add_parser("setup", help="Idempotent WorkOS bootstrap")
    sp.add_argument("--plugin-root", default=None)
    sp.add_argument("--workspace", default=None)
    sp.add_argument("--plist", default=None)
    sp.add_argument("--pipeline-home", default=None)
    sp.add_argument("--port", type=int, default=None)
    sp.add_argument("--no-inbox", action="store_true")
    sp.add_argument("--with-bridge", action="store_true")
    sp.add_argument("--no-reload", action="store_true")
    sp.add_argument("--dry-run", action="store_true")
    sp.add_argument("--json", action="store_true", dest="as_json")

    # update
    up = sub.add_parser("update", help="Sync drifted coordinator settings & watchdog plist")
    up.add_argument("--plugin-root", default=None)
    up.add_argument("--workspace", default=None)
    up.add_argument("--plist", default=None)
    up.add_argument("--pipeline-home", default=None)
    up.add_argument("--no-reload", action="store_true")
    up.add_argument("--dry-run", action="store_true")
    up.add_argument("--json", action="store_true", dest="as_json")

    # doctor
    dp = sub.add_parser("doctor", help="Unified WorkOS health check")
    dp.add_argument("--plugin-root", default=None)
    dp.add_argument("--workspace", default=None)
    dp.add_argument("--plist", default=None)
    dp.add_argument("--pipeline-home", default=None)
    dp.add_argument("--port", type=int, default=None)
    dp.add_argument("--json", action="store_true", dest="as_json")

    # status
    st = sub.add_parser("status", help="Fast status snapshot (escalations, missions, coordinator, inbox)")
    st.add_argument("--pipeline-home", default=None)
    st.add_argument("--port", type=int, default=None)
    st.add_argument("--json", action="store_true", dest="as_json")

    # open
    op = sub.add_parser("open", help="Open Factory in chromeless app window, Orca browser, or default browser")
    op.add_argument("--pipeline-home", default=None)
    op.add_argument("--port", type=int, default=None)
    op.add_argument("--hub", action="store_true", help="Open Cloud Fleet Hub instead of local inbox")
    op.add_argument("--token", default=None, help="Override Hub dashboard token")
    op.add_argument("--mode", choices=["auto", "app", "browser", "orca"], default="auto")
    op.add_argument("--new", action="store_true", dest="force_new", help="Always open a new window instead of focusing an existing one")
    op.add_argument("--print-url", action="store_true")
    op.add_argument("--json", action="store_true", dest="as_json")

    # install-cli
    ic = sub.add_parser("install-cli", help="Symlink bin/factory into PATH directory")
    ic.add_argument("--plugin-root", default=None)
    ic.add_argument("--dir", default="~/.local/bin")
    ic.add_argument("--json", action="store_true", dest="as_json")

    # install-dulse
    idul = sub.add_parser("install-dulse", help="Install/sync the factory-workos Dulse extension")
    idul.add_argument("--plugin-root", default=None)
    idul.add_argument("--dir", default=DEFAULT_DULSE_EXT_DIR)
    idul.add_argument("--json", action="store_true", dest="as_json")

    # canary
    cn = sub.add_parser("canary", help="Run the deterministic Canary Mission E2E suite")
    cn.add_argument("--canary", choices=["A", "B", "C", "all"], default="all")
    cn.add_argument("--live", action="store_true")
    cn.add_argument("--json", action="store_true", dest="as_json")

    # provider
    pv = sub.add_parser("provider", help="Show or switch the global LLM CLI provider (claude, codex, antigravity)")
    pv.add_argument("name", nargs="?", default=None, help="Provider to activate (claude, codex, antigravity); omit to show current")
    pv.add_argument("--restart", action="store_true", help="Also restart the persistent coordinator onto the active provider")
    pv.add_argument("--force", action="store_true", help="With --restart, restart even if active workers are running")
    pv.add_argument("--workspace", default=cs.default_workspace(), help="Coordinator workspace path (for --restart)")
    pv.add_argument("--pipeline-home", default=None)
    pv.add_argument("--json", action="store_true", dest="as_json")

    # sync-skills
    ss = sub.add_parser("sync-skills", help="Sync ~/.claude/skills and Claude plugins to Antigravity & Codex")
    ss.add_argument("--claude-skills-dir", default=None)
    ss.add_argument("--no-plugins", action="store_true", help="Skip `agy plugin import claude`")
    ss.add_argument("--dry-run", action="store_true")
    ss.add_argument("--json", action="store_true", dest="as_json")

    a = p.parse_args(argv)

    if a.cmd == "setup":
        res = run_setup(
            plugin_root=a.plugin_root, workspace=a.workspace, plist_path=a.plist,
            pipeline_home=a.pipeline_home, port=a.port, start_inbox=not a.no_inbox,
            start_bridge=a.with_bridge, reload_agent=not a.no_reload, dry_run=a.dry_run,
        )
        if a.as_json:
            print(json.dumps(res, indent=2))
        else:
            if not res["actions"]:
                print("WorkOS is already up to date.")
            else:
                prefix = "(dry-run) " if res.get("dry_run") else ""
                for act in res["actions"]:
                    print(f"{prefix}{act}")
            if not res["ok"]:
                print(f"ERROR: {res.get('error')}", file=sys.stderr)
        return 0 if res["ok"] else 1

    if a.cmd == "update":
        root = os.path.abspath(os.path.expanduser(a.plugin_root or default_plugin_root())).rstrip("/")
        res = cs.sync_setup(
            root, workspace=a.workspace, plist_path=a.plist, pipeline_home=a.pipeline_home,
            reload_agent=not a.no_reload, dry_run=a.dry_run,
        )
        if a.as_json:
            print(json.dumps(res, indent=2))
        else:
            if not res["actions"]:
                print("Already up to date.")
            else:
                prefix = "(dry-run) " if res.get("dry_run") else ""
                for act in res["actions"]:
                    print(f"{prefix}{act}")
            if not res["ok"]:
                print(f"ERROR: {res.get('error')}", file=sys.stderr)
            elif not res["safe_to_restart"]:
                print("Note: unsettled worker dispatches exist; wait before restarting the coordinator.")
        return 0 if res["ok"] else 1

    if a.cmd == "doctor":
        rep = diagnose_workos(
            plugin_root=a.plugin_root, workspace=a.workspace, plist_path=a.plist,
            pipeline_home=a.pipeline_home, port=a.port,
        )
        if a.as_json:
            print(json.dumps(rep, indent=2))
        else:
            for c in rep["checks"]:
                tag = {"ok": "OK  ", "warn": "WARN", "error": "ERR "}.get(c["status"], c["status"])
                print(f"[{tag}] {c['name']}: {c['message']}")
        return 0 if rep["ok"] else 1

    if a.cmd == "status":
        st_data = collect_status(pipeline_home=a.pipeline_home, port=a.port)
        if a.as_json:
            print(json.dumps(st_data, indent=2))
        else:
            print(f"Waiting: {st_data['waiting_count']} | Open missions: {st_data['open_missions_count']} | Coordinator: {st_data['coordinator']['status']} | Inbox: {'up' if st_data['inbox']['alive'] else 'down'}")
            for w in st_data["waiting"][:5]:
                label = w["ticket"] or w["mission_id"] or w["id"]
                print(f"  [!] {label} ({w['station']}): {w['question'][:100]}")
        return 0

    if a.cmd == "open":
        res = open_factory(
            pipeline_home=a.pipeline_home, port=a.port, use_hub=a.hub,
            hub_token=a.token, mode=a.mode, print_url=a.print_url, force_new=a.force_new,
        )
        if a.as_json:
            print(json.dumps(res, indent=2))
        elif a.print_url and res.get("ok"):
            print(res["url"])
        elif not res.get("ok"):
            print(f"ERROR: {res.get('error')}", file=sys.stderr)
        else:
            print(f"Opened Factory ({res.get('mode')})")
        return 0 if res.get("ok") else 1

    if a.cmd == "install-cli":
        res = install_cli(plugin_root=a.plugin_root, target_dir=a.dir)
        if a.as_json:
            print(json.dumps(res, indent=2))
        elif res["ok"]:
            print(f"Linked {res['target']} -> {res['source']}")
        else:
            print(f"ERROR: {res.get('error')}", file=sys.stderr)
        return 0 if res["ok"] else 1

    if a.cmd == "install-dulse":
        res = install_dulse_extension(plugin_root=a.plugin_root, target_dir=a.dir)
        if a.as_json:
            print(json.dumps(res, indent=2))
        elif res["ok"]:
            b_str = f"; bundled {', '.join(res['bundled'])}" if res.get("bundled") else ""
            print(f"Installed Dulse extension to {res['target']} ({', '.join(res['copied'])}{b_str})")
        else:
            print(f"ERROR: {res.get('error')}", file=sys.stderr)
        return 0 if res["ok"] else 1

    if a.cmd == "canary":
        canary_py = os.path.join(os.path.dirname(os.path.abspath(__file__)), "canary.py")
        cmd = [sys.executable, "-I", canary_py, "--canary", a.canary]
        if a.live:
            cmd.append("--live")
        if a.as_json:
            cmd.append("--json")
        r = subprocess.run(cmd)
        return r.returncode

    if a.cmd == "provider":
        here = os.path.dirname(os.path.abspath(__file__))
        state_py = os.path.join(here, "state.py")
        watchdog_py = os.path.join(here, "watchdog.py")
        env = dict(os.environ)
        if a.pipeline_home:
            env["PIPELINE_HOME"] = os.path.abspath(os.path.expanduser(a.pipeline_home))
        if a.name:
            cmd = [sys.executable, "-I", state_py, "provider", "set", a.name]
            if a.as_json and not a.restart:
                cmd.append("--json")
            r = subprocess.run(cmd, env=env, capture_output=a.restart, text=True)
            if r.returncode != 0:
                if a.restart and r.stderr:
                    sys.stderr.write(r.stderr)
                return r.returncode
        elif not a.restart:
            cmd = [sys.executable, "-I", state_py, "provider", "list"]
            if a.as_json:
                cmd.append("--json")
            r = subprocess.run(cmd, env=env)
            return r.returncode
        if a.restart:
            rcmd = [sys.executable, "-I", watchdog_py, "restart", "--workspace", a.workspace]
            if a.force:
                rcmd.append("--force")
            if a.as_json:
                rcmd.append("--json")
            rr = subprocess.run(rcmd, env=env)
            return rr.returncode
        return 0

    if a.cmd == "sync-skills":
        res = sync_skills(
            claude_skills_dir=a.claude_skills_dir,
            import_plugins=not a.no_plugins,
            dry_run=a.dry_run,
        )
        if a.as_json:
            print(json.dumps(res, indent=2))
        else:
            prefix = "(dry-run) " if res["dry_run"] else ""
            for item in res["linked"]:
                print(f"{prefix}linked {item['skill']} -> {item['target']}")
            if not res["linked"]:
                print(f"{prefix}no new skills to link from {res['source']}")
            pi = res["plugin_import"]
            if pi["attempted"]:
                status = "ok" if pi["ok"] else "failed"
                print(f"{prefix}agy plugin import claude: {status}")
                if pi["output"]:
                    print(pi["output"])
            for err in res["errors"]:
                print(f"ERROR: {err}", file=sys.stderr)
        return 0 if res["ok"] else 1

    return 1


if __name__ == "__main__":
    sys.exit(main())
