#!/usr/bin/env python3
"""Workspace settings, health doctor, and one-command upgrade sync for the persistent coordinator.

  coordinator_setup.py settings --plugin-root <abs>
  coordinator_setup.py doctor   --plugin-root <abs> [--workspace <ws>] [--plist <path>] [--json]
  coordinator_setup.py sync     --plugin-root <abs> [--workspace <ws>] [--plist <path>] [--reload] [--dry-run] [--json]

acceptEdits mode, one Bash rule per command the skill uses, deny rules for the rest that
matter. Anything off the list prompts, and a prompt nobody sees stalls the coordinator.
"""
import argparse
import datetime
import json
import os
import plistlib
import subprocess
import sys
import tempfile

ORCA = [
    "orca status",
    "orca orchestration check", "orca orchestration reply", "orca orchestration inbox",
    "orca orchestration run-current", "orca orchestration run-show", "orca orchestration run-use",
    "orca orchestration run-create", "orca orchestration worker-start",
    "orca orchestration worker-show", "orca orchestration worker-release",
    "orca orchestration worker-stop", "orca orchestration worker-abandon",
    "orca orchestration worker-list",
    "orca linear issue", "orca linear status set",
    "orca worktree create", "orca worktree rm",
    "orca orchestration send",
    "orca terminal close", "orca terminal rename", "orca terminal list",
    "orca repo list",
]
GH = ["gh pr create", "gh pr list", "gh pr view"]
# Binding (SKILL.md step 1) reads its own handle to compare it with the saved coordinator terminal
SHELL = ["echo $ORCA_TERMINAL_HANDLE"]
SCRIPTS = ["state.py", "coord.py", "mission_ops.py", "render.py"]
DENY = ["orca terminal send", "orca automations", "orca agent", "gh api",
        "git push --force", "git push -f"]

WATCHDOG_LABEL = "com.mission-pipeline.coordinator-watchdog"
ORCA_BIN = "/Applications/Orca.app/Contents/Resources/bin"
NOT_MISSION_DIRS = {"files", "escalations", "proposals", "epics", "schedules"}
TERMINAL_STAGES = {"done", "aborted"}


def default_workspace():
    return os.path.expanduser("~/orca/pipeline-coordinator")


def default_plist():
    return os.path.expanduser(f"~/Library/LaunchAgents/{WATCHDOG_LABEL}.plist")


def default_pipeline_home():
    return os.environ.get("PIPELINE_HOME") or os.path.expanduser("~/.claude/pipeline")


def rule(prefix):
    return f"Bash({prefix}:*)"


def settings(plugin_root, extra_roots=None):
    roots = [plugin_root.rstrip("/")]
    for r in (extra_roots or []):
        cr = r.rstrip("/")
        if cr and cr not in roots:
            roots.append(cr)
    py = [f"python3 -I {r}/scripts/{s}" for r in roots for s in SCRIPTS]
    return {
        "permissions": {
            "defaultMode": "acceptEdits",
            "allow": [rule(p) for p in ORCA + GH + SHELL + py],
            "deny": [rule(p) for p in DENY],
        },
        "hooks": {
            "SessionStart": [{
                "matcher": "compact",
                "hooks": [{"type": "command", "command": f"python3 -I {roots[0]}/scripts/state.py note show"}],
            }],
        },
    }


AGY_READONLY_GIT = [
    "command(git status)",
    "command(git diff)",
    "command(git log)",
    "command(git show)",
    "command(git rev-parse)",
    "command(git ls-files)",
]


def agy_allow_rules(plugin_root, extra_roots=None):
    """Narrow Antigravity CLI permissions.allow prefix rules for pipeline python3 scripts and read-only git in worktrees."""
    roots = [os.path.abspath(os.path.expanduser(plugin_root)).rstrip("/")]
    agy_plugin = os.path.expanduser("~/.gemini/config/plugins/pipeline")
    if os.path.isdir(agy_plugin) and agy_plugin not in roots:
        roots.append(agy_plugin)
    for r in (extra_roots or []):
        cr = os.path.abspath(os.path.expanduser(r)).rstrip("/")
        if cr and cr not in roots:
            roots.append(cr)
    py_rules = [f"command(python3 -I {r}/scripts/{s})" for r in roots for s in SCRIPTS]
    return py_rules + AGY_READONLY_GIT


def apply_agy_allow_rules(plugin_root, settings_path=None, extra_roots=None, workspaces_root=None):
    """Add narrow pipeline python3 + read-only git rules and trust Orca workspaces in Antigravity settings.json."""
    target = os.path.abspath(os.path.expanduser(settings_path or "~/.gemini/antigravity-cli/settings.json"))
    data, err = _read_json(target)
    if err or not isinstance(data, dict):
        return {"ok": False, "path": target, "error": err or "invalid settings.json"}
    rules = agy_allow_rules(plugin_root, extra_roots=extra_roots)
    root_prefixes = tuple(
        f"command(python3 -I {os.path.abspath(os.path.expanduser(r)).rstrip('/')}/scripts/"
        for r in [plugin_root, "~/.gemini/config/plugins/pipeline", *(extra_roots or [])]
    )
    allow = data.setdefault("permissions", {}).setdefault("allow", [])
    pruned = [r for r in allow if not (any(r.startswith(p) for p in root_prefixes) and r not in rules)]
    removed = len(allow) - len(pruned)
    added = 0
    for rule_str in rules:
        if rule_str not in pruned:
            pruned.append(rule_str)
            added += 1
    data["permissions"]["allow"] = pruned

    # Trust Orca root & workspaces directory so new worktrees do not block on trust prompts,
    # and ensure non-workspace reads (e.g. ~/.claude/pipeline/files/ and parent .git/worktrees) are allowed.
    data["allowNonWorkspaceAccess"] = True
    ws_root = os.path.abspath(os.path.expanduser(workspaces_root or "~/orca/workspaces"))
    orca_root = os.path.dirname(ws_root)
    trusted = data.setdefault("trustedWorkspaces", [])
    trusted_added = []
    for p in (orca_root, ws_root):
        if p and p not in trusted:
            trusted.append(p)
            trusted_added.append(p)

    _write_atomic(target, (json.dumps(data, indent=2) + "\n").encode("utf-8"))
    try:
        os.chmod(target, 0o600)
    except OSError:
        pass
    return {
        "ok": True,
        "path": target,
        "added": added,
        "removed": removed,
        "trusted_added": trusted_added,
        "rules": rules,
    }


def build_plist(plugin_root, workspace, pipeline_home, python_bin="/usr/bin/python3"):
    root = os.path.abspath(plugin_root).rstrip("/")
    ws = os.path.abspath(os.path.expanduser(workspace))
    path_env = os.environ.get("PATH", "/usr/bin:/bin:/usr/sbin:/sbin")
    return {
        "Label": WATCHDOG_LABEL,
        "ProgramArguments": [python_bin, "-I", os.path.join(root, "scripts", "watchdog.py"), "run", "--workspace", ws],
        "StartInterval": 60,
        "RunAtLoad": True,
        "StandardErrorPath": os.path.join(pipeline_home, "watchdog.log"),
        "EnvironmentVariables": {"PATH": f"{ORCA_BIN}:{path_env}"},
    }


def _read_json(path):
    try:
        with open(path, "r", encoding="utf-8") as fh:
            return json.load(fh), None
    except FileNotFoundError:
        return None, "missing"
    except Exception as exc:
        return None, str(exc)


def _write_atomic(path, content_bytes):
    parent = os.path.dirname(os.path.abspath(path))
    os.makedirs(parent, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".sync-", dir=parent)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(content_bytes)
        os.replace(tmp, path)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _count_active_dispatches(pipeline_home):
    """Return (open_missions, unsettled_dispatches) by inspecting state files."""
    open_missions = 0
    unsettled = 0
    if not os.path.isdir(pipeline_home):
        return 0, 0
    for entry in os.listdir(pipeline_home):
        if entry in NOT_MISSION_DIRS or entry.startswith("."):
            continue
        sub = os.path.join(pipeline_home, entry)
        if not os.path.isdir(sub):
            continue
        for fname in os.listdir(sub):
            if not fname.endswith(".json"):
                continue
            data, err = _read_json(os.path.join(sub, fname))
            if err or not isinstance(data, dict):
                continue
            if data.get("stage") in TERMINAL_STAGES:
                continue
            open_missions += 1
            dispatches = data.get("dispatches") or []
            settled = set(data.get("settled") or [])
            unsettled += sum(1 for d in dispatches if d not in settled)
    return open_missions, unsettled


def diagnose(plugin_root, workspace=None, plist_path=None, pipeline_home=None, python_bin="/usr/bin/python3", now_utc=None):
    """Inspect coordinator settings, launchd plist, watchdog, heartbeat, and active workers."""
    root = os.path.abspath(os.path.expanduser(plugin_root)).rstrip("/")
    ws = os.path.abspath(os.path.expanduser(workspace or default_workspace()))
    pl_path = os.path.abspath(os.path.expanduser(plist_path or default_plist()))
    home = os.path.abspath(os.path.expanduser(pipeline_home or default_pipeline_home()))
    now = now_utc or datetime.datetime.now(datetime.timezone.utc)

    checks = []

    # 1. Settings file check
    settings_path = os.path.join(ws, ".claude", "settings.json")
    expected_settings = settings(root)
    cur_settings, s_err = _read_json(settings_path)
    if s_err == "missing":
        checks.append({"name": "settings", "status": "warn", "message": f"missing {settings_path}", "drifted": True})
    elif s_err:
        checks.append({"name": "settings", "status": "error", "message": f"unreadable settings: {s_err}", "drifted": True})
    elif cur_settings != expected_settings:
        checks.append({"name": "settings", "status": "warn", "message": f"settings drifted from plugin root {root}", "drifted": True})
    else:
        checks.append({"name": "settings", "status": "ok", "message": "settings match plugin root", "drifted": False})

    # 2. Watchdog plist check
    expected_plist = build_plist(root, ws, home, python_bin=python_bin)
    try:
        with open(pl_path, "rb") as fh:
            cur_plist = plistlib.load(fh)
        cur_args = cur_plist.get("ProgramArguments")
        if cur_args != expected_plist["ProgramArguments"]:
            checks.append({"name": "plist", "status": "warn", "message": f"plist points to {cur_args} instead of {expected_plist['ProgramArguments']}", "drifted": True})
        else:
            checks.append({"name": "plist", "status": "ok", "message": "watchdog plist matches plugin root & workspace", "drifted": False})
    except FileNotFoundError:
        checks.append({"name": "plist", "status": "warn", "message": f"missing {pl_path}", "drifted": True})
    except Exception as exc:
        checks.append({"name": "plist", "status": "error", "message": f"unreadable plist: {exc}", "drifted": True})

    # 3. Watchdog state
    wd, wd_err = _read_json(os.path.join(home, "watchdog.json"))
    if wd_err == "missing":
        checks.append({"name": "watchdog", "status": "ok", "message": "no watchdog state yet (not paused)"})
    elif wd_err or not isinstance(wd, dict):
        checks.append({"name": "watchdog", "status": "warn", "message": f"unreadable watchdog.json: {wd_err}"})
    elif wd.get("paused"):
        checks.append({"name": "watchdog", "status": "error", "message": f"watchdog is PAUSED after {wd.get('failures', 0)} failed launches"})
    else:
        checks.append({"name": "watchdog", "status": "ok", "message": f"active (failures={wd.get('failures', 0)})"})

    # 4. Coordinator heartbeat
    hb, hb_err = _read_json(os.path.join(home, "heartbeat"))
    if hb_err or not isinstance(hb, dict) or not isinstance(hb.get("at"), str):
        checks.append({"name": "heartbeat", "status": "warn", "message": "no coordinator heartbeat recorded"})
    else:
        try:
            at = datetime.datetime.fromisoformat(hb["at"].replace("Z", "+00:00"))
            age_sec = max(0, int((now - at).total_seconds()))
            st = "ok" if age_sec <= 300 else "warn"
            checks.append({"name": "heartbeat", "status": st, "message": f"last wake {age_sec}s ago (terminal={hb.get('terminal')})", "age_sec": age_sec})
        except ValueError:
            checks.append({"name": "heartbeat", "status": "warn", "message": "invalid heartbeat timestamp"})

    # 5. Active workers / safe restart window
    open_missions, unsettled = _count_active_dispatches(home)
    safe_to_restart = unsettled == 0
    checks.append({
        "name": "workers",
        "status": "ok",
        "message": f"{open_missions} open mission(s), {unsettled} unsettled dispatch(es) — " + ("safe to restart" if safe_to_restart else "wait before restarting"),
        "open_missions": open_missions,
        "unsettled_dispatches": unsettled,
        "safe_to_restart": safe_to_restart,
    })

    ok = all(c["status"] == "ok" for c in checks)
    return {
        "ok": ok,
        "plugin_root": root,
        "workspace": ws,
        "plist_path": pl_path,
        "pipeline_home": home,
        "safe_to_restart": safe_to_restart,
        "checks": checks,
    }


def sync_setup(plugin_root, workspace=None, plist_path=None, pipeline_home=None,
               python_bin="/usr/bin/python3", reload_agent=False, dry_run=False, run_cmd=subprocess.run):
    """Regenerate drifted settings.json and watchdog plist, optionally reloading launchd."""
    report = diagnose(plugin_root, workspace=workspace, plist_path=plist_path, pipeline_home=pipeline_home, python_bin=python_bin)
    root = report["plugin_root"]
    ws = report["workspace"]
    pl_path = report["plist_path"]
    home = report["pipeline_home"]
    actions = []

    by_name = {c["name"]: c for c in report["checks"]}
    settings_path = os.path.join(ws, ".claude", "settings.json")
    if by_name["settings"].get("drifted"):
        actions.append(f"write {settings_path}")
        if not dry_run:
            _write_atomic(settings_path, (json.dumps(settings(root), indent=2) + "\n").encode("utf-8"))

    if by_name["plist"].get("drifted"):
        actions.append(f"write {pl_path}")
        if not dry_run:
            pl_bytes = plistlib.dumps(build_plist(root, ws, home, python_bin=python_bin))
            _write_atomic(pl_path, pl_bytes)

    if reload_agent and (by_name["plist"].get("drifted") or os.path.exists(pl_path)):
        actions.append(f"launchctl unload/load {pl_path}")
        if not dry_run:
            run_cmd(["launchctl", "unload", pl_path], check=False, capture_output=True)
            res = run_cmd(["launchctl", "load", pl_path], check=False, capture_output=True, text=True)
            if res.returncode != 0:
                return {
                    "ok": False,
                    "dry_run": dry_run,
                    "actions": actions,
                    "safe_to_restart": report["safe_to_restart"],
                    "error": (res.stderr or res.stdout or f"launchctl load exited {res.returncode}").strip(),
                }

    return {
        "ok": True,
        "dry_run": dry_run,
        "actions": actions,
        "safe_to_restart": report["safe_to_restart"],
    }


def main(argv=None):
    p = argparse.ArgumentParser(prog="coordinator_setup.py")
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("settings")
    s.add_argument("--plugin-root", required=True)

    d = sub.add_parser("doctor")
    d.add_argument("--plugin-root", required=True)
    d.add_argument("--workspace", default=None)
    d.add_argument("--plist", default=None)
    d.add_argument("--pipeline-home", default=None)
    d.add_argument("--python", default="/usr/bin/python3")
    d.add_argument("--json", action="store_true", dest="as_json")

    sy = sub.add_parser("sync")
    sy.add_argument("--plugin-root", required=True)
    sy.add_argument("--workspace", default=None)
    sy.add_argument("--plist", default=None)
    sy.add_argument("--pipeline-home", default=None)
    sy.add_argument("--python", default="/usr/bin/python3")
    sy.add_argument("--reload", action="store_true")
    sy.add_argument("--dry-run", action="store_true")
    sy.add_argument("--json", action="store_true", dest="as_json")

    ar = sub.add_parser("agy-allow-rules", help="Print narrow Antigravity permissions.allow entries for pipeline scripts")
    ar.add_argument("--plugin-root", required=True)
    ar.add_argument("--extra-root", action="append", default=[])

    aar = sub.add_parser("apply-agy-allow-rules", help="Apply narrow pipeline python3 prefix rules to Antigravity settings.json")
    aar.add_argument("--plugin-root", default=os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    aar.add_argument("--settings", default=None)
    aar.add_argument("--extra-root", action="append", default=[])

    a = p.parse_args(argv)
    if a.cmd == "settings":
        print(json.dumps(settings(a.plugin_root), indent=2))
        return 0
    if a.cmd == "agy-allow-rules":
        print(json.dumps(agy_allow_rules(a.plugin_root, extra_roots=a.extra_root), indent=2))
        return 0
    if a.cmd == "apply-agy-allow-rules":
        res = apply_agy_allow_rules(a.plugin_root, settings_path=a.settings, extra_roots=a.extra_root)
        print(json.dumps(res, indent=2))
        return 0 if res["ok"] else 1
    if a.cmd == "doctor":
        rep = diagnose(a.plugin_root, workspace=a.workspace, plist_path=a.plist, pipeline_home=a.pipeline_home, python_bin=a.python)
        if a.as_json:
            print(json.dumps(rep, indent=2))
        else:
            for c in rep["checks"]:
                tag = {"ok": "OK  ", "warn": "WARN", "error": "ERR "}.get(c["status"], c["status"])
                print(f"[{tag}] {c['name']}: {c['message']}")
        return 0 if rep["ok"] else 1
    if a.cmd == "sync":
        res = sync_setup(a.plugin_root, workspace=a.workspace, plist_path=a.plist, pipeline_home=a.pipeline_home,
                         python_bin=a.python, reload_agent=a.reload, dry_run=a.dry_run)
        if a.as_json:
            print(json.dumps(res, indent=2))
        else:
            if not res["actions"]:
                print("Already up to date.")
            else:
                prefix = "(dry-run) " if res["dry_run"] else ""
                for act in res["actions"]:
                    print(f"{prefix}{act}")
            if not res["ok"]:
                print(f"ERROR: {res.get('error')}", file=sys.stderr)
            elif not res["safe_to_restart"]:
                print("Note: unsettled worker dispatches exist; wait for them to finish before restarting the coordinator.")
        return 0 if res["ok"] else 1
    return 1


if __name__ == "__main__":
    sys.exit(main())
