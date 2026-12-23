"""Coordinator watchdog. launchd runs `watchdog.py run --workspace <ws>` every minute.

It relaunches the coordinator Claude session when its Orca terminal is gone, and only
writes a board notice when the terminal is alive but not working. "Not working" includes
Run mail left unread for more than 5 minutes: Orca wakes the coordinator with a notice
typed into its terminal, so unread mail means that wake did not happen or did not run.
A new notice replaces its open watchdog notices; an ok check clears them. It never types
into any terminal.

Usage:
  watchdog.py run --workspace <ws>
  watchdog.py resume
  watchdog.py plist --workspace <ws> [--python /usr/bin/python3]
"""
import argparse, datetime, json, os, plistlib, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import state  # noqa: E402

WATCHDOG = os.path.join(state.ROOT, "watchdog.json")
LABEL = "com.mission-pipeline.coordinator-watchdog"
ORCA_BIN = "/Applications/Orca.app/Contents/Resources/bin"
MIN = 60_000
LOCK_MS = 10 * MIN
FAIL_CHECK_MS = 5 * MIN
UNREAD_STALE_MS = 5 * MIN
SCHEDULE_GRACE_MS = 5 * 60 * MIN  # 5h Mac-sleep grace window (design 5.1)
INBOX_TERM = os.path.join(state.ROOT, "inbox-terminal.json")
PROMPTS = ("Do you want to proceed?", "Do you want to create")


def decide(obs: dict, now_ms: int) -> tuple:
    """Pure. Returns (action, reason); action is ok | launch | notice | locked | paused."""
    if obs["paused"]:
        return "paused", "paused after failed launches"
    if obs["live_handles"] is None:
        return "notice", "orca not answering"
    saved = obs["saved_terminal"]
    if not saved or saved not in obs["live_handles"]:
        last = obs["last_launch_ms"]
        if last is not None and now_ms - last < LOCK_MS:
            return "locked", "launched less than 10 min ago"
        return "launch", "terminal gone"
    if obs["bound_run"] != obs["shared_run"]:
        return "notice", "fenced"
    if any(p in (obs["screen"] or "") for p in PROMPTS):
        return "notice", "permission prompt"
    unread = obs.get("unread_ms")
    if unread is not None and unread > UNREAD_STALE_MS:
        return "notice", "mail unread"
    return "ok", ""


def unread_age_ms(inbox, now_ms: int):
    """Pure. Age in ms of the oldest row with read == 0 in an `orchestration inbox --json`
    reply, or None (no unread row, or a reply or row that does not parse)."""
    try:
        rows = inbox["result"]["messages"]
    except (TypeError, KeyError):
        return None
    oldest = None
    for r in rows if isinstance(rows, list) else []:
        if not isinstance(r, dict) or r.get("read") != 0 or not isinstance(r.get("created_at"), str):
            continue
        try:  # Orca writes 2026-12-01T04:24:03Z; python 3.9 fromisoformat does not take "Z"
            at = datetime.datetime.fromisoformat(r["created_at"].replace("Z", "+00:00"))
        except ValueError:
            continue
        if at.tzinfo is None:
            continue
        age = now_ms - int(at.timestamp() * 1000)
        oldest = age if oldest is None else max(oldest, age)
    return oldest


def count_failures(wd: dict, heartbeat_ms, now_ms: int) -> None:
    """Update failures/paused/last_launch_ms in wd after a launch."""
    last = wd.get("last_launch_ms")
    if last is None:
        return
    if heartbeat_ms is not None and heartbeat_ms >= last:
        wd["failures"] = 0
        return
    if now_ms - last >= FAIL_CHECK_MS and wd.get("failure_counted_for") != last:
        wd["failures"] = wd.get("failures", 0) + 1
        wd["failure_counted_for"] = last  # count each launch once; keep last_launch_ms for the lock
        if wd["failures"] >= 2:
            wd["paused"] = True


def orca(*args):
    """Run orca; return parsed JSON or None on any failure."""
    try:
        r = subprocess.run(["orca", *args], capture_output=True, text=True, timeout=120)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if r.returncode != 0:
        return None
    try:
        return json.loads(r.stdout)
    except ValueError:
        return None


def read_file_json(path):
    """(data, ok). Missing file → (None, True); bad JSON → (None, False)."""
    if not os.path.exists(path):
        return None, True
    try:
        with open(path) as f:
            return json.load(f), True
    except (OSError, ValueError):
        return None, False


def load_wd():
    data, ok = read_file_json(WATCHDOG)
    wd = {"last_launch_ms": None, "failures": 0, "paused": False, "last_notice": "",
          "failure_counted_for": None}
    if ok and isinstance(data, dict):
        wd.update(data)
    return wd


def clear_own_notices():
    """Clear every open notice of kind watchdog. Never touches other kinds."""
    try:
        known = state.read_notices()
    except SystemExit:  # corrupt notices file: leave it for notice_add or the user to report
        return
    for nid, e in known.items():
        if e.get("kind") == "watchdog" and not e.get("cleared"):
            state.append_notice({"id": nid, "cleared": True, "at": state.now()})


def notice(wd, reason):
    """Write a notice only when the reason differs from the last one stored.
    The new notice replaces the open watchdog notices before it."""
    if wd.get("last_notice") == reason:
        return
    clear_own_notices()
    state.notice_add("watchdog", f"coordinator: {reason}")
    wd["last_notice"] = reason


def gather(wd):
    """Returns (obs, error). error is a reason string when a root file is corrupt."""
    coord, ok = read_file_json(state.COORD)
    if not ok:
        return None, f"bad file {state.COORD}"
    hb, ok = read_file_json(state.HEARTBEAT)
    if not ok:
        hb = None
    coord = coord or {}
    saved = coord.get("terminal")
    shared = coord.get("run_id") or ""
    listed = orca("terminal", "list", "--limit", "1000", "--json")
    live = None
    try:
        live = {t["handle"] for t in listed["result"]["terminals"]}
        if listed["result"].get("truncated"):
            live = None  # partial list: the saved terminal may be past the cut, so unknown
    except (TypeError, KeyError, AttributeError):
        live = None
    bound, screen, unread = None, "", None
    if live is not None and saved in live:
        rc = orca("orchestration", "run-current", "--from", saved, "--json")
        try:
            bound = rc["result"]["runId"]
        except (TypeError, KeyError):
            bound = shared  # call failed: fence unknown, skip the check
        rd = orca("terminal", "read", "--terminal", saved, "--screen", "--json")
        try:
            screen = "\n".join(rd["result"]["terminal"]["tail"])
        except (TypeError, KeyError):
            screen = ""
        if shared:
            ib = orca("orchestration", "inbox", "--terminal", f"run:{shared}", "--limit", "100", "--full", "--json")
            unread = unread_age_ms(ib, state.epoch_ms())
    hb_ms = hb.get("at") if isinstance(hb, dict) and isinstance(hb.get("at"), int) else None
    return {"saved_terminal": saved, "live_handles": live, "bound_run": bound,
            "shared_run": shared, "screen": screen, "heartbeat_ms": hb_ms, "unread_ms": unread,
            "last_launch_ms": wd["last_launch_ms"], "failures": wd["failures"],
            "paused": wd["paused"]}, None


def find_terminal(data):
    """First string value starting with term_ anywhere in a launch receipt, or None."""
    if isinstance(data, str):
        return data if data.startswith("term_") else None
    items = data.values() if isinstance(data, dict) else data if isinstance(data, list) else []
    for v in items:
        found = find_terminal(v)
        if found:
            return found
    return None


def parse_iso_ms(s):
    """Parse an ISO 8601 timestamp with offset or Z into epoch ms, or None."""
    if not isinstance(s, str) or not s.strip():
        return None
    try:
        at = datetime.datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        return None
    if at.tzinfo is None:
        at = at.astimezone()
    return int(at.timestamp() * 1000)


def pick_sender(obs):
    """Pick a live Orca terminal handle for --from: Inbox terminal, else any non-coordinator live terminal, else saved."""
    live = obs.get("live_handles") or set()
    data, ok = read_file_json(os.path.join(state.ROOT, "inbox-terminal.json"))
    if ok and isinstance(data, dict):
        t = data.get("terminal")
        if isinstance(t, str) and t and t in live:
            return t
    saved = obs.get("saved_terminal")
    for h in sorted(live):
        if h != saved:
            return h
    return saved if saved in live else None


def schedule_body(sched):
    lines = [f"Start pipeline from schedule {sched.get('id', '')}:"]
    if sched.get("ticket"):
        lines.append(f"ticket: {sched['ticket']}")
    if sched.get("prompt"):
        lines.append(f"prompt: {sched['prompt']}")
    if sched.get("repo"):
        lines.append(f"repo: {sched['repo']}")
    if sched.get("base_branch"):
        lines.append(f"base_branch: {sched['base_branch']}")
    if sched.get("provider"):
        lines.append(f"provider: {sched['provider']}")
    lines.append(f"autopilot: {'true' if sched.get('autopilot') else 'false'}")
    if sched.get("live_cases") is True:
        lines.append("flow: live_cases=on")  # as launchBody in inbox/lib/schedules.mjs
    return "\n".join(lines)


def default_send_schedule(shared_run, subject, body, sender):
    fd, tmp = tempfile.mkstemp(prefix="sched-body-", suffix=".txt")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(body)
        argv = ["orchestration", "send", "--to", f"run:{shared_run}", "--type", "question",
                "--subject", subject, "--body-file", tmp, "--json"]
        if sender:
            argv += ["--from", sender]
        r = orca(*argv)
        if not isinstance(r, dict) or r.get("ok") is False or r.get("error"):
            err = r.get("error") if isinstance(r, dict) else "orca send failed"
            return False, None, str(err)
        mid = (r.get("result") or {}).get("messageId")
        return True, mid, None
    finally:
        try:
            os.remove(tmp)
        except OSError:
            pass


def run_schedules(obs, now_ms: int, send_fn=None, grace_ms: int = SCHEDULE_GRACE_MS) -> list:
    """Trigger due schedules under ROOT/schedules. Returns list of (id, new_status)."""
    shared = obs.get("shared_run") or ""
    if not shared:
        return []
    d = os.path.join(state.ROOT, state.SCHEDULES)
    if not os.path.isdir(d):
        return []
    send_fn = send_fn or default_send_schedule
    sender = pick_sender(obs)
    results = []
    for name in sorted(os.listdir(d)):
        if not name.endswith(".json"):
            continue
        p = os.path.join(d, name)
        sched, ok = read_file_json(p)
        if not ok or not isinstance(sched, dict) or sched.get("status") != "scheduled":
            continue
        start_ms = parse_iso_ms(sched.get("start_at"))
        if start_ms is None or start_ms > now_ms:
            continue
        lock = state.lock_item(p)
        if lock is None:
            continue
        try:
            sched, ok = read_file_json(p)
            if not ok or not isinstance(sched, dict) or sched.get("status") != "scheduled":
                continue
            sid = sched.get("id") or name[:-len(".json")]
            label = sched.get("ticket") or (sched.get("prompt") or sid)[:40]
            if now_ms - start_ms > grace_ms:
                sched["status"] = "missed"
                sched["updated"] = state.now()
                state.write_item(p, sched)
                state.notice_add("schedule", f"schedule {sid} ({label}) missed start_at {sched.get('start_at')}; click Start now in Inbox")
                results.append((sid, "missed"))
                continue
            sched["status"] = "sending"
            sched["updated"] = state.now()
            state.write_item(p, sched)
            ok_send, mid, err_msg = send_fn(shared, f"Scheduled start {label}", schedule_body(sched), sender)
            if ok_send:
                sched["status"] = "sent"
                sched["sent_at"] = state.now()
                sched["message_id"] = mid
                sched["error"] = None
                sched["updated"] = state.now()
                state.write_item(p, sched)
                results.append((sid, "sent"))
            else:
                sched["status"] = "failed"
                sched["error"] = err_msg or "send failed"
                sched["updated"] = state.now()
                state.write_item(p, sched)
                state.notice_add("schedule", f"schedule {sid} ({label}) failed to send: {sched['error']}")
                results.append((sid, "failed"))
        finally:
            try:
                os.remove(lock)
            except OSError:
                pass
    return results


PLUGIN_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NOT_MISSION_DIRS = {"files", "escalations", "proposals", "epics", "schedules"}
TERMINAL_STAGES = {"done", "aborted"}


def coordinator_launch_args(workspace, provider=None, plugin_root=None):
    """Build `orca` argv to launch the persistent coordinator for the active (or given) provider."""
    catalog = state.load_providers()
    if provider:
        prov = state.validate_provider_name(provider)
    else:
        prov, _, _ = state.get_active_provider()
    pcfg = catalog.get("providers", {}).get(prov, {})
    ccfg = pcfg.get("coordinator") if isinstance(pcfg.get("coordinator"), dict) else {}
    agent = ccfg.get("agent") or pcfg.get("agent") or prov
    model = ccfg.get("model") or ""
    effort = ccfg.get("effort") or ""
    root = (plugin_root or PLUGIN_ROOT).rstrip("/")
    prompt_tpl = ccfg.get("prompt") or "/pipeline"
    prompt = prompt_tpl.replace("{plugin_root}", root)
    argv = ["agent", "launch", "--agent", agent]
    if model:
        argv.extend(["--model", model])
    if effort:
        argv.extend(["--effort", effort])
    argv.extend(["--surface", "terminal", "--worktree", f"path:{workspace}", "--prompt", prompt, "--json"])
    return prov, argv


def count_unsettled_dispatches():
    """Count live unsettled worker dispatches across open missions."""
    n = 0
    if not os.path.isdir(state.ROOT):
        return 0
    for entry in os.listdir(state.ROOT):
        if entry in NOT_MISSION_DIRS or entry.startswith("."):
            continue
        slug_dir = os.path.join(state.ROOT, entry)
        if not os.path.isdir(slug_dir):
            continue
        for fname in os.listdir(slug_dir):
            if not fname.endswith(".json"):
                continue
            m, ok = read_file_json(os.path.join(slug_dir, fname))
            if not ok or not isinstance(m, dict):
                continue
            if m.get("stage") in TERMINAL_STAGES:
                continue
            dispatches = m.get("dispatches") or []
            settled = set(m.get("settled") or [])
            n += sum(1 for d in dispatches if d not in settled)
    return n


def cmd_run(a):
    wd = load_wd()
    try:
        r = subprocess.run(["orca", "status", "--json"], capture_output=True, text=True, timeout=60)
        up = r.returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        up = False
    if not up:
        orca("open", "--json")
    now_ms = state.epoch_ms()
    obs, err = gather(wd)
    if err:
        notice(wd, err)
        state.write_json(WATCHDOG, wd)
        return 0
    was_paused = wd["paused"]
    count_failures(wd, obs["heartbeat_ms"], now_ms)
    if wd["paused"] and not was_paused:
        notice(wd, "paused after 2 failed launches; run watchdog.py resume")
    obs.update(last_launch_ms=wd["last_launch_ms"], failures=wd["failures"], paused=wd["paused"])
    action, reason = decide(obs, now_ms)
    if action == "launch":
        prov, launch_argv = coordinator_launch_args(a.workspace)
        receipt = orca(*launch_argv)
        wd["last_launch_ms"] = now_ms
        term = find_terminal(receipt)
        if term:
            coord, ok = read_file_json(state.COORD)
            if ok and isinstance(coord, dict) and isinstance(coord.get("run_id"), str) and coord["run_id"]:
                state.write_json(state.COORD, {**coord, "terminal": term, "provider": prov})
    elif action == "notice":
        notice(wd, reason)
    elif action == "ok":
        clear_own_notices()
        wd["last_notice"] = ""
        run_schedules(obs, now_ms)
    state.write_json(WATCHDOG, wd)
    print(f"{action} {reason}".strip())
    return 0


def cmd_restart(a):
    active_workers = count_unsettled_dispatches()
    if active_workers > 0 and not a.force:
        res = {
            "ok": False,
            "error": f"{active_workers} active worker(s) running; wait until idle or pass --force",
            "active_workers": active_workers,
        }
        if a.as_json:
            print(json.dumps(res, indent=2))
        else:
            print(f"refused: {res['error']}", file=sys.stderr)
        return 2

    coord, ok = read_file_json(state.COORD)
    prev_term = coord.get("terminal") if (ok and isinstance(coord, dict) and isinstance(coord.get("terminal"), str)) else None
    if prev_term:
        orca("terminal", "close", "--terminal", prev_term, "--json")

    ws = os.path.abspath(os.path.expanduser(a.workspace))
    prov, launch_argv = coordinator_launch_args(ws, provider=getattr(a, "provider", None))
    receipt = orca(*launch_argv)
    term = find_terminal(receipt)
    if not term:
        err = receipt.get("error") if isinstance(receipt, dict) else "coordinator launch failed"
        res = {"ok": False, "error": str(err), "provider": prov, "previous_terminal": prev_term}
        if a.as_json:
            print(json.dumps(res, indent=2))
        else:
            print(f"error: {res['error']}", file=sys.stderr)
        return 1

    now_ms = state.epoch_ms()
    wd = load_wd()
    wd["last_launch_ms"] = now_ms
    wd["failures"] = 0
    wd["paused"] = False
    state.write_json(WATCHDOG, wd)

    if ok and isinstance(coord, dict):
        state.write_json(state.COORD, {**coord, "terminal": term, "provider": prov})
    else:
        state.write_json(state.COORD, {"terminal": term, "provider": prov})

    res = {"ok": True, "provider": prov, "terminal": term, "previous_terminal": prev_term}
    if a.as_json:
        print(json.dumps(res, indent=2))
    else:
        print(f"restarted coordinator on {prov} ({term})")
    return 0


def cmd_resume(a):
    wd = load_wd()
    wd["paused"] = False
    wd["failures"] = 0
    state.write_json(WATCHDOG, wd)
    return 0


def cmd_plist(a):
    path = os.environ.get("PATH", "/usr/bin:/bin:/usr/sbin:/sbin")
    plist = {
        "Label": LABEL,
        "ProgramArguments": [a.python, "-I", os.path.abspath(__file__), "run", "--workspace", a.workspace],
        "StartInterval": 60,
        "RunAtLoad": True,
        "StandardErrorPath": os.path.join(state.ROOT, "watchdog.log"),
        "EnvironmentVariables": {"PATH": f"{ORCA_BIN}:{path}"},
    }
    sys.stdout.write(plistlib.dumps(plist).decode())
    return 0


def main(argv=None):
    p = argparse.ArgumentParser(prog="watchdog.py")
    sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--workspace", required=True)
    sub.add_parser("resume")
    pl = sub.add_parser("plist")
    pl.add_argument("--workspace", required=True)
    pl.add_argument("--python", default="/usr/bin/python3")
    rs = sub.add_parser("restart")
    rs.add_argument("--workspace", default=os.path.expanduser("~/orca/pipeline-coordinator"))
    rs.add_argument("--provider", default=None)
    rs.add_argument("--force", action="store_true")
    rs.add_argument("--json", dest="as_json", action="store_true")
    a = p.parse_args(argv)
    return {"run": cmd_run, "resume": cmd_resume, "plist": cmd_plist, "restart": cmd_restart}[a.cmd](a)


if __name__ == "__main__":
    sys.exit(main())
