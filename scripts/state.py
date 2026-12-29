#!/usr/bin/env python3
"""Mission state for the pipeline skill. One JSON file per mission.

  state.py new  <repo-slug> <id> --run-id R --ticket WBS-1 --title "..." --repo /abs --base-branch B [--flow <name>=on|off]...
  state.py flow list | set <name> on|off   # defaults of the flow switches for new missions (flow.json); bad name or value: exit 3
  state.py set  <repo-slug> <id> stage=spec stages.spec.status=active note="..." events+="text"
  state.py abort <repo-slug> <id> --reason "..."   # stage=aborted, open stages -> failed
  state.py done  <repo-slug> <id> --reason "..."   # stage=done (PR merged / user said so)
  state.py show <repo-slug> <id>
  state.py path <repo-slug> <id>
  state.py list [repo-slug] [--all]        # done/aborted missions hidden unless --all
  state.py run [--set <run_id>]            # the coordinator's saved Run (coordinator.json)
  state.py owner <dispatch_id>             # -> "<repo-slug> <id> live|settled"
  state.py handled start <msg> --seq N --type T [--from F] [--kind outside|mission] [--summary S]
  state.py handled answer <msg> [--summary S] | get <msg> [--seq N] | open   # seq at or below the scan floor: start refused, get answered
  state.py scan seed --run R | floor | pending --run R --limit N | advance --run R --limit N   # stdin: inbox --json
  state.py notice add --kind K --line L [--mission M] | list [--all] | clear <id> | clear --all
  state.py note add <text> | show [--all]          # coordinator-notes.md, read back after /compact: rules in force + newest notes
  state.py rule add <text> [--kind process|product] | list [--all] [--json] | end <rule id> [--reason R]
                    # standing words of the owner, valid for every mission; product rules go into each mission.md
  state.py heartbeat --terminal <handle>           # heartbeat: {"at": epoch ms, "iso", "terminal"}
  state.py file write <slug> <id> <name> | dir <slug> <id>   # ROOT/files/<slug>/<id>/; write reads stdin
  state.py file append <slug> <id> <name>          # stdin appended under a lock (parallel workers lose no row)
  state.py count <slug> <id> <name>                # counters[name] += 1 -> "<value> <limit|->"; exit 5 over the limit
  state.py escalate <slug> <id> --station S --question Q [--option O]... [--recommendation R] [--detail PATH]
                    [--msg-id M --from-handle H] [--choices FILE]    # one inbox item in ROOT/escalations/ -> prints its id
  state.py lane <slug> <id> start --role R --name N [--dispatch D]   # one agent bar on the inbox timeline
  state.py metrics add <slug> <id> --merged-at ISO --merge-sha SHA [--pr-created-at ISO]   # one line in metrics.jsonl
  state.py metrics set <line id> risk.phuc=Medium validate.phuc_verdict=right reverted='{"at":..}' precheck.qa_escapes=1 | list
  state.py metrics precheck-compare [--surface all|field|web|both] [--kind all|bug|feature] [--json]   # autogate vs wb-ai-check
  state.py precheck-pick <slug> <id> [--method autogate|wb-ai-check]   # round-robin precheck method; prints it
  state.py precheck-metrics <slug> <id> --from <precheck.json|autogate.json> [--duration-sec N] [--surface field|web|both]
                    [--kind bug|feature]       # normalized A/B metrics -> stages.precheck.metrics
  state.py proposal add --title T --why W [--evidence E]... [--target PATH] [--diff PATH] [--draft-eval PATH] | decide <id> approved|rejected [--note N] | list
  state.py lane <slug> <id> end (--dispatch D | --role R --name N) [--outcome succeeded|failed]
  state.py role list [--json] | get <role> [--json] [--flags]
  state.py epic new <slug> <eid> --run-id R (--children a,b | --kept-tickets T1,T2 [--joined j1]) [--ticket T --title S --repo P --base-branch B] [--flow <name>=on|off]...
  state.py epic set <slug> <eid> k=v.. | show | path | list [--all] | status | ready | stacked | blocked <slug> <eid>
                    # status: chunking | waiting <n> | all-planned | all-closed
  state.py epic apply-chunks <slug> <eid> (<chunks.json> | --solo)  # exit 3 + one reason line on bad chunks
  state.py epic regroup <slug> <eid>                                # reset pre-build children into chunking; prints JSON
  state.py epic apply-order <slug> <eid> (<order.json> | --serial)   # exit 3 + one reason line on a bad order
  state.py escalate-close <slug> <id> [--reason R] [--item ITEM]  # open/delivery_failed items (and "sending" ones
                    # not updated for 60 s) of the mission -> closed; prints count; --item: that one item only
  state.py pr-reopened <slug> <id>  # its closed PR is open again: clears pr_closed and ends the epic_wait card of each mission that waits for it

`run` exits 3 when coordinator.json is corrupt or has no run_id. `owner` exits 3 when
no open mission (or open epic's order.dispatches, printed `<slug> <eid> epic-live|epic-settled`) lists the Dispatch, 4 when two do; any other non-zero exit is a failure.
`escalate` prints the id of an open item with no answer of the same mission and station (station
`question`: and the same question text) when one exists, and writes nothing; a sending/delivery_failed item (or an open one with an answer) of
that station is closed ("replaced by a new stop") and a new item is written. `lane start` exits 3 when the same
lane (same dispatch, else same role and name) is still open, 2 without --role/--name; `lane end` exits 4
when no open lane matches.
`set ... settled+=D` ends the open lane of Dispatch D (outcome succeeded); `done` and `abort` end every open
lane (outcome closed). A lane event is {"at", "text", "lane": {"phase", "role", "name", "dispatch", "outcome"}}. `escalate-close` exits 4 when an item was locked:
it prints the count, then one `skipped <item id>` line per locked item.

ROOT is env PIPELINE_HOME when set (not empty), else ~/.claude/pipeline.

Dotted keys walk nested dicts. A value is parsed as JSON when it parses,
else kept as a string. `key+=value` appends to a list; `dispatches+=` and
`settled+=` always append the raw string.

`attention` is the board's switch button: set `attention.terminal=<handle>
attention.reason="<one line>"` when a mission waits on the user; `attention=null` clears it.
"""
import fcntl, json, os, re, sys, argparse, datetime, tempfile, secrets, time, hashlib, socket, subprocess, shutil

ROOT = os.environ.get("PIPELINE_HOME") or os.path.join(os.path.expanduser("~"), ".claude", "pipeline")
STAGES = ["read", "validate", "scope", "spec", "plan", "queue", "preflight", "worktree", "recheck", "build", "review", "verify",
          "pr", "precheck", "ui_review", "handoff", "qa"]  # queue, recheck: epic children only (design 2026-12-10)
# Stage statuses: pending active waiting_user done failed skipped. `skipped` = not part of this mission's flow.
# Mission counters and their limits (design 5.8). `gate:<stage>:<round>` uses the limit of `gate`.
LIMITS = {"fix_review": 2, "fix_verify": 2, "spec_returns": 1, "preflight_reruns": 1, "tier_raises": 1, "gate": 1,
          "advisor_station": 2, "advisor_total": 8}
# The advisor decides alone only here and only with high confidence (Phuc, 2026-12-30, after the backtest).
# At risk_gate its one answer is the merge, and only inside advisor_merge_limits.
ADVISOR_SOLO = ("review", "qa_confirm", "risk_gate")
ADVISOR_MERGE = "I will merge"
ADVISOR_MERGE_BASE = "VNEXT_DEV"
ADVISOR_MERGE_RISKS = ("Low", "Medium")  # High is always the user's
TERMINAL = ["done", "aborted"]  # stage values the board treats as closed; "ready" (PR open, waiting merge) is still open
COORD = os.path.join(ROOT, "coordinator.json")  # the coordinator's saved Run, shared by every mission
RAW_LISTS = ("dispatches", "settled", "advisor.dispatches", "advisor.settled")  # Orca ids: append as given, never parse_value
FILES = "files"  # ROOT/files/<slug>/<id>/: per-mission files, not missions
ESCALATIONS = "escalations"  # ROOT/escalations/<item_id>.json: factory inbox items, not missions
PROPOSALS = "proposals"  # ROOT/proposals/<id>.json: changes proposed by the weekly summary, not missions
EPICS = "epics"  # ROOT/epics/<slug>/<epic id>.json: epic records, not missions
SCHEDULES = "schedules"  # ROOT/schedules/<id>.json: scheduled starts, not missions
NOT_SLUGS = (FILES, ESCALATIONS, PROPOSALS, EPICS, SCHEDULES)
FLOWS = ("live_cases", "wave", "stack")  # parts of the flow that are off by default (design 2026-12-23)
FLOW = os.path.join(ROOT, "flow.json")  # defaults of FLOWS for new missions


def now():
    return datetime.datetime.now().astimezone().isoformat(timespec="seconds")


def path_of(slug, mid):
    return os.path.join(ROOT, slug, f"{mid}.json")


def load(slug, mid):
    with open(path_of(slug, mid)) as f:
        return json.load(f)


def save(slug, mid, data):
    p = path_of(slug, mid)
    data["updated"] = now()
    write_json(p, data)


def write_json(p, data):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(p), suffix=".tmp")
    with os.fdopen(fd, "w") as f:
        json.dump(data, f, indent=2)
    os.replace(tmp, p)


def write_text(p, text):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(p), suffix=".tmp")
    with os.fdopen(fd, "w") as f:
        f.write(text)
    os.replace(tmp, p)


def append_text(p, text):
    """Append under an exclusive lock, so parallel writers lose no row. Ends the text with a newline."""
    os.makedirs(os.path.dirname(p), exist_ok=True)
    if text and not text.endswith("\n"):
        text += "\n"
    with open(p, "a") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        try:
            f.write(text)
            f.flush()
        finally:
            fcntl.flock(f, fcntl.LOCK_UN)


def open_missions():
    """(slug, mission) for every mission not done/aborted; stray files are skipped."""
    if not os.path.isdir(ROOT):
        return
    for s in sorted(os.listdir(ROOT)):
        d = os.path.join(ROOT, s)
        if s in NOT_SLUGS or not os.path.isdir(d):
            continue
        for name in sorted(os.listdir(d)):
            if name.endswith(".json"):
                with open(os.path.join(d, name)) as f:
                    m = json.load(f)
                if m.get("stage") not in TERMINAL:
                    yield s, m


def parse_value(raw):
    try:
        return json.loads(raw)
    except ValueError:
        return raw


def walk(data, dotted, create=True):
    keys = dotted.split(".")
    node = data
    for k in keys[:-1]:
        if not isinstance(node.get(k), dict):
            if not create:
                raise KeyError(dotted)
            node[k] = {}  # missing or null (e.g. attention=null): start a fresh dict
        node = node[k]
    return node, keys[-1]


def parse_tickets_arg(raw_ticket, raw_tickets):
    """Parse --ticket / --tickets (comma or whitespace separated) into a deduplicated ordered list."""
    out = []
    seen = set()
    sources = []
    if raw_tickets:
        sources.extend(re.split(r"[\s,]+", str(raw_tickets).strip()))
    if raw_ticket:
        sources.append(str(raw_ticket).strip())
    for tok in sources:
        tok = tok.strip()
        if not tok:
            continue
        key = tok.upper()
        if key not in seen:
            seen.add(key)
            out.append(tok)
    return out


def mission_tickets(m):
    """Active ticket list for a mission: tickets[] if present, else [ticket] if non-empty, else []."""
    ts = m.get("tickets")
    if isinstance(ts, list) and ts:
        return [str(t).strip() for t in ts if isinstance(t, str) and t.strip()]
    t = (m.get("ticket") or "").strip()
    return [t] if t else []


def read_flow() -> dict[str, bool]:
    """Defaults for new missions: always every name of FLOWS. No file, a bad file or a value that is not true = off."""
    try:
        with open(FLOW) as f:
            raw = json.load(f)
    except (OSError, ValueError):
        raw = None
    if not isinstance(raw, dict):
        raw = {}
    return {name: raw.get(name) is True for name in FLOWS}


def flow_on(m, name) -> bool:
    """The mission's own copy of a switch. A mission without `flow` (from before the switches) = off."""
    flow = m.get("flow")
    return isinstance(flow, dict) and flow.get(name) is True


def flow_value(name, value) -> bool:
    """on|off -> bool. Exit 3 on a name that is not in FLOWS or on another value."""
    if name not in FLOWS or value not in ("on", "off"):
        print(f"refused: {name}={value} (names: {', '.join(FLOWS)}; values: on, off)", file=sys.stderr)
        sys.exit(3)
    return value == "on"


def chosen_flow(flow, pairs) -> dict[str, bool]:
    """`flow` with the `--flow <name>=on|off` options on top."""
    flow = dict(flow)
    for pair in pairs or []:
        name, _, value = pair.partition("=")
        flow[name] = flow_value(name, value)
    return flow


def epic_flow(slug, eid) -> dict[str, bool]:
    """Only the switches that were chosen for an epic (`epic new --flow`); {} = nothing was chosen, or no readable epic."""
    try:
        with open(epic_path(slug, eid)) as f:
            flow = json.load(f).get("flow")
    except (OSError, ValueError, AttributeError):
        flow = None
    return {name: flow[name] for name in FLOWS if isinstance(flow.get(name), bool)} if isinstance(flow, dict) else {}


def cmd_flow(a):
    flow = read_flow()
    if a.action == "set":
        flow[a.name] = flow_value(a.name, a.value)
        write_json(FLOW, flow)
    print(json.dumps(flow))


def cmd_new(a):
    flow = chosen_flow({**read_flow(), **(epic_flow(a.slug, a.epic) if a.epic else {})}, a.flow)
    tickets = parse_tickets_arg(a.ticket, getattr(a, "tickets", None))
    primary_ticket = tickets[0] if tickets else ""
    data = {
        "id": a.id, "ticket": primary_ticket, "title": a.title or "",
        "repo": a.repo or "", "repo_slug": a.slug, "run_id": a.run_id,
        "dispatches": [], "settled": [],
        "base_branch": a.base_branch or "", "created": now(), "updated": "",
        "kind": a.kind or "feature", "tier": "none", "risk_tier": getattr(a, "risk_tier", None) or "full", "cases_hash": "", "counters": {},
        "autopilot": bool(getattr(a, "autopilot", False)), "flow": flow,
        "provider": validate_provider_name(getattr(a, "provider", None)) if getattr(a, "provider", None) else "",
        "advisor": {"terminal": "", "dispatches": [], "settled": []},
        "stage": "read", "note": "created", "attention": None,
        "stages": {
            "read": {"status": "pending", "workers": [], "paths": []},
            # validate: verdict clear | unclear; path = validate.md (SKILL.md step 2b)
            "validate": {"status": "pending", "worker": "", "path": "", "verdict": ""},
            # scope, preflight and verify stay skipped until the coordinator skill drives them
            "scope": {"status": "skipped", "worker": "", "path": "", "verdict": ""},
            "spec": {"status": "pending", "worker": "", "path": ""},
            "plan": {"status": "pending", "worker": "", "path": "", "tasks": 0, "parallel": False},
            "preflight": {"status": "skipped", "worker": "", "path": "", "verdict": ""},
            "worktree": {"status": "pending", "path": "", "branch": ""},
            "build": {"status": "pending", "workers": [], "done": 0},
            "review": {"status": "pending", "worker": "", "verdict": "", "rounds": 0},
            "verify": {"status": "skipped", "worker": "", "path": "", "verdict": "", "rounds": 0},
            "pr": {"status": "pending", "number": 0, "url": "", "greptile": "", "worker": ""},
            # after Greptile (SKILL.md 8b) and after the merge: dev precheck, owner page + risk gate, QA draft
            # method: autogate | wb-ai-check (precheck-pick); metrics: precheck-metrics (A/B compare)
            "precheck": {"status": "pending", "method": "", "worker": "", "path": "", "gate": "", "post": "", "metrics": {}},
            "ui_review": {"status": "pending", "worker": "", "path": "", "verdict": ""},
            "handoff": {"status": "pending", "worker": "", "path": "", "risk": "", "score": ""},
            "qa": {"status": "pending", "worker": "", "path": ""},
        },
        "events": [{"at": now(), "text": "mission created"}],
    }
    if len(tickets) > 1:
        data["tickets"] = tickets
        data["dropped_tickets"] = []
        data["stages"]["precheck"]["posts"] = {}
        data["stages"]["qa"]["pages"] = {}
    if a.epic:
        # an epic child: it waits at queue for the order, then for the merges in waits_for (design 6.2)
        data["epic"] = a.epic
        data["waits_for"] = []
        data["merged"] = False
        data["stages"]["queue"] = {"status": "pending"}
        data["stages"]["recheck"] = {"status": "pending", "worker": "", "path": "", "verdict": ""}
    if os.path.exists(path_of(a.slug, a.id)):
        sys.exit(f"exists: {path_of(a.slug, a.id)}")
    save(a.slug, a.id, data)
    print(path_of(a.slug, a.id))


def cmd_drop_ticket(a):
    try:
        m = load(a.slug, a.id)
    except (OSError, ValueError):
        print(f"refused: no readable mission {path_of(a.slug, a.id)}", file=sys.stderr)
        sys.exit(3)
    active = mission_tickets(m)
    want = (a.ticket or "").strip().upper()
    matched = next((t for t in active if t.upper() == want), None)
    if not matched:
        print(f"refused: ticket {a.ticket} not in active tickets {active}", file=sys.stderr)
        sys.exit(3)
    if len(active) <= 1:
        print(f"refused: cannot drop last ticket {matched}; abort the mission instead", file=sys.stderr)
        sys.exit(3)
    remaining = [t for t in active if t != matched]
    m["tickets"] = remaining
    if (m.get("ticket") or "").upper() == matched.upper():
        m["ticket"] = remaining[0]
    m.setdefault("dropped_tickets", []).append({"ticket": matched, "at": now(), "reason": a.reason or ""})
    note_txt = f"dropped {matched}: {a.reason}" if a.reason else f"dropped {matched}"
    m.setdefault("events", []).append({"at": now(), "text": note_txt})
    save(a.slug, a.id, m)
    print(json.dumps({"dropped": matched, "tickets": remaining}))


def lane_key(lane):
    d = lane.get("dispatch")
    return ("d", d) if d else ("rn", lane.get("role"), lane.get("name"))


def open_lanes(data):
    """Open lanes of a mission, oldest first: {key: lane dict of the start event}."""
    found = {}
    for e in data.get("events") or []:
        lane = e.get("lane") if isinstance(e, dict) else None
        if not isinstance(lane, dict):
            continue
        k = lane_key(lane)
        if lane.get("phase") == "start":
            found[k] = lane
        elif lane.get("phase") == "end":
            found.pop(k, None)
    return found


def lane_event(phase, role, name, dispatch, outcome=None):
    text = f"lane {phase} {role} {name}" + (f" ({outcome})" if outcome else "")
    return {"at": now(), "text": text,
            "lane": {"phase": phase, "role": role, "name": name, "dispatch": dispatch or None, "outcome": outcome}}


def end_open_lanes(data, outcome, dispatch=None):
    """Append an end event for each open lane (only the one of `dispatch` when given). Returns the count."""
    n = 0
    for lane in list(open_lanes(data).values()):
        if dispatch is not None and lane.get("dispatch") != dispatch:
            continue
        data.setdefault("events", []).append(lane_event("end", lane.get("role"), lane.get("name"), lane.get("dispatch"), outcome))
        n += 1
    return n


def cmd_lane(a):
    data = load(a.slug, a.id)
    if a.action == "start":
        if not a.role or not a.name:
            print("refused: lane start needs --role and --name", file=sys.stderr)
            sys.exit(2)
        new = {"role": a.role, "name": a.name, "dispatch": a.dispatch or None}
        if lane_key(new) in open_lanes(data):
            print(f"refused: lane already open: {a.role} {a.name}", file=sys.stderr)
            sys.exit(3)
        data.setdefault("events", []).append(lane_event("start", a.role, a.name, a.dispatch))
    else:
        match = None
        for lane in open_lanes(data).values():
            if a.dispatch and lane.get("dispatch") == a.dispatch:
                match = lane
            elif not a.dispatch and lane.get("role") == a.role and lane.get("name") == a.name:
                match = lane
        if match is None:
            print("no open lane matches", file=sys.stderr)
            sys.exit(4)
        data.setdefault("events", []).append(
            lane_event("end", match.get("role"), match.get("name"), match.get("dispatch"), a.outcome or "succeeded"))
    save(a.slug, a.id, data)
    print(data["events"][-1]["text"])


def cmd_set(a):
    data = load(a.slug, a.id)
    settled_now = []
    for pair in a.pairs:
        if "+=" in pair:
            key, raw = pair.split("+=", 1)
            node, last = walk(data, key)
            node.setdefault(last, [])
            val = parse_value(raw)
            if key == "events":
                val = {"at": now(), "text": raw}
            elif key in RAW_LISTS:
                val = raw
                if key in ("settled", "advisor.settled"):
                    settled_now.append(raw)
            node[last].append(val)
        elif "=" in pair:
            key, raw = pair.split("=", 1)
            node, last = walk(data, key)
            node[last] = parse_value(raw)
        else:
            sys.exit(f"bad pair: {pair}")
    for d in settled_now:
        end_open_lanes(data, "succeeded", dispatch=d)
    save(a.slug, a.id, data)
    print(f'{data["id"]} stage={data["stage"]} note={data["note"]}')


def cmd_abort(a):
    data = load(a.slug, a.id)
    if data["stage"] in TERMINAL:
        sys.exit(f'{data["id"]} already {data["stage"]}')
    for name in STAGES:
        st = data["stages"].get(name, {})
        if st.get("status") in ("active", "waiting_user"):
            st["status"] = "failed"
    end_open_lanes(data, "closed")
    data["stage"] = "aborted"
    data["note"] = f"ABORTED: {a.reason}" if a.reason else "ABORTED by user"
    data["events"].append({"at": now(), "text": data["note"]})
    save(a.slug, a.id, data)
    print(f'{data["id"]} stage={data["stage"]} note={data["note"]}')


def cmd_done(a):
    data = load(a.slug, a.id)
    if data["stage"] in TERMINAL:
        sys.exit(f'{data["id"]} already {data["stage"]}')
    end_open_lanes(data, "closed")
    data["stage"] = "done"
    data["note"] = f"DONE: {a.reason}" if a.reason else "DONE by user"
    data["events"].append({"at": now(), "text": data["note"]})
    save(a.slug, a.id, data)
    print(f'{data["id"]} stage={data["stage"]} note={data["note"]}')


def cmd_count(a):
    # read, change, save with no lock: the coordinator is the one writer of a mission file, as for `set`
    data = load(a.slug, a.id)
    counters = data.get("counters")
    if not isinstance(counters, dict):
        counters = data["counters"] = {}
    value = int(counters.get(a.name) or 0) + 1
    counters[a.name] = value
    save(a.slug, a.id, data)
    limit = LIMITS.get(a.name.split(":", 1)[0])
    print(f'{value} {limit if limit is not None else "-"}')
    if limit is not None and value > limit:
        sys.exit(5)


def cmd_show(a):
    print(json.dumps(load(a.slug, a.id), indent=2))


def cmd_path(a):
    print(path_of(a.slug, a.id))


def read_coord():
    """Saved coordinator file, or None when missing. Exit 3 when it does not parse."""
    if not os.path.exists(COORD):
        return None
    try:
        with open(COORD) as f:
            return json.load(f)
    except (ValueError, OSError):
        print(f"bad coordinator file: {COORD}", file=sys.stderr)
        sys.exit(3)


def cmd_run(a):
    if a.terminal is not None and not a.terminal:
        print("refused: empty terminal", file=sys.stderr)
        sys.exit(3)
    data = read_coord()
    if a.set_id is None and a.terminal is not None:
        rid = data.get("run_id") if isinstance(data, dict) else None
        if not isinstance(rid, str) or not rid:
            print(f"bad coordinator file (no run_id): {COORD}", file=sys.stderr)
            sys.exit(3)
        out = dict(data)
        out["terminal"] = a.terminal
        out["updated"] = now()
        write_json(COORD, out)
        print(rid)
        return
    if a.set_id is None:
        if data is None:
            print("")
            return
        rid = data.get("run_id") if isinstance(data, dict) else None
        if not isinstance(rid, str) or not rid:
            print(f"bad coordinator file (no run_id): {COORD}", file=sys.stderr)
            sys.exit(3)
        print(rid)
        return
    if not a.set_id:
        print("refused: empty run_id", file=sys.stderr)
        sys.exit(3)
    out = dict(data or {}) if isinstance(data, dict) or data is None else {}
    out["run_id"] = a.set_id
    out["created"] = out.get("created") or now()
    out["updated"] = now()
    if a.terminal is not None:
        out["terminal"] = a.terminal
    write_json(COORD, out)
    print(a.set_id)


HANDLED = os.path.join(ROOT, "handled.jsonl")  # one line per Orca message the coordinator starts/answers
SCAN = os.path.join(ROOT, "scan.json")  # inbox floor: every matching message with sequence <= floor is answered


def read_handled():
    """handled.jsonl entries in file order. Exit 3 on any line that does not parse."""
    if not os.path.exists(HANDLED):
        return []
    out = []
    try:
        with open(HANDLED) as f:
            for line in f:
                if line.strip():
                    e = json.loads(line)
                    if not isinstance(e, dict):
                        raise ValueError(line)
                    out.append(e)
    except (ValueError, OSError):
        print(f"bad handled file: {HANDLED}", file=sys.stderr)
        sys.exit(3)
    return out


def handled_map():
    """msg_id -> last entry for it."""
    return {e.get("msg_id"): e for e in read_handled()}


def handled_status(msg_id):
    e = handled_map().get(msg_id)
    return e.get("status", "none") if e else "none"


def append_handled(entry):
    os.makedirs(ROOT, exist_ok=True)
    with open(HANDLED, "a") as f:
        f.write(json.dumps(entry) + "\n")


def _matching(rows, run_id):
    return [r for r in rows if r.get("to_handle") == f"run:{run_id}" and isinstance(r.get("sequence"), int)]


def pending_rows(rows, run_id, floor):
    done = handled_map()
    out = [r for r in _matching(rows, run_id) if r["sequence"] > floor
           and (done.get(r.get("id")) or {}).get("status") != "answered"]
    return sorted(out, key=lambda r: r["sequence"])


def next_floor(rows, run_id, floor):
    done = handled_map()
    out = floor
    for r in sorted(_matching(rows, run_id), key=lambda r: r["sequence"]):
        if r["sequence"] <= floor:
            continue
        if (done.get(r.get("id")) or {}).get("status") != "answered":
            break
        out = r["sequence"]
    return out


def window_short(rows, floor, limit):
    seqs = [r["sequence"] for r in rows if isinstance(r.get("sequence"), int)]
    return len(rows) >= limit and bool(seqs) and min(seqs) > floor


def cmd_handled(a):
    if a.action == "start":
        try:
            seq = int(a.seq)
        except (TypeError, ValueError):
            seq = 0
        if seq <= 0:
            print("refused: --seq must be an integer > 0", file=sys.stderr)
            sys.exit(3)
        floor = scan_floor()
        if floor is not None and seq <= floor:  # at or below the floor: already handled, maybe pruned
            print(f"refused: seq {seq} below floor {floor}", file=sys.stderr)
            sys.exit(3)
        if handled_status(a.msg) == "answered":  # answered is sticky; also refuses a corrupt file
            print(f"refused: {a.msg} already answered", file=sys.stderr)
            sys.exit(3)
        append_handled({"msg_id": a.msg, "seq": seq, "type": a.type, "from": a.from_ or "",
                        "kind": a.kind or "", "status": "started", "at": now(), "summary": a.summary or ""})
        print("started")
    elif a.action == "answer":
        start = next((e for e in read_handled() if e.get("msg_id") == a.msg and e.get("status") == "started"), None)
        if start is None:
            print(f"refused: no start line for {a.msg}", file=sys.stderr)
            sys.exit(3)
        append_handled({**start, "status": "answered", "at": now(), "summary": a.summary or start.get("summary", "")})
        print("answered")
    elif a.action == "get":
        floor = scan_floor() if a.seq is not None else None
        if floor is not None and int(a.seq) <= floor:
            print("answered")
        else:
            print(handled_status(a.msg))
    else:
        for e in handled_map().values():
            if e.get("status") == "started":
                print(json.dumps(e))


def scan_floor():
    """The scan floor, or None when unseeded. Exit 3 on a corrupt scan file."""
    return read_scan()["floor"] if os.path.exists(SCAN) else None


def read_scan():
    """scan.json, or exit 3 when missing or corrupt."""
    if not os.path.exists(SCAN):
        print(f"not seeded: {SCAN}", file=sys.stderr)
        sys.exit(3)
    try:
        with open(SCAN) as f:
            data = json.load(f)
        if not isinstance(data.get("floor"), int):
            raise ValueError("floor")
        return data
    except (ValueError, OSError, AttributeError):
        print(f"bad scan file: {SCAN}", file=sys.stderr)
        sys.exit(3)


def read_inbox():
    """Rows from `orca orchestration inbox --json` on stdin. Exit 3 when it does not parse."""
    try:
        rows = json.loads(sys.stdin.read())["result"]["messages"]
        if not isinstance(rows, list):
            raise ValueError("messages")
        return rows
    except (ValueError, KeyError, TypeError):
        print("bad inbox json on stdin", file=sys.stderr)
        sys.exit(3)


def read_scan_for(run_id):
    """scan.json for this Run; exit 3 when it was seeded for another Run."""
    data = read_scan()
    if data.get("run_id") != run_id:
        print(f"refused: {SCAN} is for run {data.get('run_id')}, not {run_id}", file=sys.stderr)
        sys.exit(3)
    return data


def cmd_scan(a):
    if a.action == "seed":
        if os.path.exists(SCAN) and read_scan().get("run_id") == a.run:
            print(f"refused: already seeded: {SCAN}", file=sys.stderr)
            sys.exit(3)
        rows = _matching(read_inbox(), a.run)
        unread = [r["sequence"] for r in rows if "read" in r and r["read"] in (False, 0)]
        if unread:  # an unread message may still need an answer: keep it above the floor
            floor = min(unread) - 1
        else:
            floor = max((r["sequence"] for r in rows), default=0)
        write_json(SCAN, {"run_id": a.run, "floor": floor, "updated": now()})
        print(floor)
    elif a.action == "floor":
        print(read_scan()["floor"])
    elif a.action == "pending":
        floor = read_scan_for(a.run)["floor"]
        rows = read_inbox()
        print(json.dumps(pending_rows(rows, a.run, floor)))
        if window_short(rows, floor, a.limit):
            print(f"window short: {len(rows)} rows, all above floor {floor}", file=sys.stderr)
            sys.exit(5)
    else:
        data = read_scan_for(a.run)
        rows = read_inbox()
        if window_short(rows, data["floor"], a.limit):
            print(f"window short: {len(rows)} rows, all above floor {data['floor']}; floor kept", file=sys.stderr)
            sys.exit(5)
        floor = next_floor(rows, a.run, data["floor"])
        below = {r.get("id") for r in _matching(rows, a.run) if r["sequence"] <= floor}
        keep = [e for e in read_handled() if e.get("msg_id") not in below]  # inbox sequence, not the line's seq
        write_json(SCAN, {**data, "run_id": a.run, "floor": floor, "updated": now()})
        if os.path.exists(HANDLED):
            write_text(HANDLED, "".join(json.dumps(e) + "\n" for e in keep))
        print(floor)


NOTICES = os.path.join(ROOT, "notices.jsonl")  # append-only; a clear line folds over its notice
NOTES = os.path.join(ROOT, "coordinator-notes.md")
HEARTBEAT = os.path.join(ROOT, "heartbeat")


def epoch_ms():
    return int(datetime.datetime.now().timestamp() * 1000)


def read_notices():
    """id -> notice with clears folded in, in add order. Exit 3 on any line that does not parse."""
    out = {}
    if not os.path.exists(NOTICES):
        return out
    try:
        with open(NOTICES) as f:
            for line in f:
                if not line.strip():
                    continue
                e = json.loads(line)
                if not isinstance(e, dict):
                    raise ValueError(line)
                if "kind" in e:
                    out[e.get("id")] = e
                elif e.get("cleared") and e.get("id") in out:
                    out[e["id"]] = {**out[e["id"]], "cleared": True}
    except (ValueError, OSError):
        print(f"bad notices file: {NOTICES}", file=sys.stderr)
        sys.exit(3)
    return out


def append_notice(entry):
    os.makedirs(ROOT, exist_ok=True)
    with open(NOTICES, "a") as f:
        f.write(json.dumps(entry) + "\n")


def notice_add(kind: str, line: str, mission: str = "") -> str:
    known = read_notices()  # also refuses a corrupt file
    ms = epoch_ms()
    while f"n_{ms}" in known:
        ms += 1
    nid = f"n_{ms}"
    append_notice({"id": nid, "at": now(), "kind": kind, "mission": mission, "line": line, "cleared": False})
    return nid


def cmd_notice(a):
    if a.action == "add":
        print(notice_add(a.kind, a.line, a.mission or ""))
    elif a.action == "list":
        for e in read_notices().values():
            if a.all or not e.get("cleared"):
                print(json.dumps(e))
    else:
        known = read_notices()
        if a.all:
            ids = [i for i, e in known.items() if not e.get("cleared")]
        elif a.id:
            if a.id not in known:
                print(f"refused: no notice {a.id}", file=sys.stderr)
                sys.exit(3)
            ids = [a.id]
        else:
            print("refused: give <id> or --all", file=sys.stderr)
            sys.exit(3)
        for i in ids:
            append_notice({"id": i, "cleared": True, "at": now()})
        print(len(ids))


RULES = os.path.join(ROOT, "rules.jsonl")  # append-only; an end line folds over its rule
RULE_KINDS = ("process", "product")  # process: how the coordinator works; product: how the apps must behave


def read_rules():
    """id -> rule with its end folded in, in add order. Exit 3 on any line that does not parse."""
    out = {}
    if not os.path.exists(RULES):
        return out
    try:
        with open(RULES) as f:
            for line in f:
                if not line.strip():
                    continue
                e = json.loads(line)
                if not isinstance(e, dict):
                    raise ValueError(line)
                if "text" in e:
                    if not all(isinstance(e.get(k), str) for k in ("id", "at", "kind", "text")):
                        raise ValueError(line)
                    out[e["id"]] = e
                elif e.get("ended") and e.get("id") in out:
                    out[e["id"]] = {**out[e["id"]], "ended": e["ended"], "reason": e.get("reason") or ""}
    except (ValueError, OSError):
        print(f"bad rules file: {RULES}", file=sys.stderr)
        sys.exit(3)
    return out


def active_rules():
    return [r for r in read_rules().values() if not r.get("ended")]


def rule_line(r):
    end = f" [ended {r['ended'][:10]}: {r.get('reason') or 'no reason'}]" if r.get("ended") else ""
    return f"- {r['id']} {r['at'][:10]} ({r['kind']}) {r['text']}{end}"


def cmd_rule(a):
    known = read_rules()  # also refuses a corrupt file
    if a.action == "add":
        text = " ".join(a.text.split())
        if not text:
            print("refused: empty rule", file=sys.stderr)
            sys.exit(3)
        same = next((r for r in known.values() if (r["text"], r["kind"]) == (text, a.kind) and not r.get("ended")), None)
        rid = same["id"] if same else f"R{len(known) + 1}"
        if not same:
            append_text(RULES, json.dumps({"id": rid, "at": now(), "kind": a.kind, "text": text}))
        print(rid)
    elif a.action == "end":
        if a.id not in known or known[a.id].get("ended"):
            print(f"refused: no rule {a.id} in force", file=sys.stderr)
            sys.exit(3)
        append_text(RULES, json.dumps({"id": a.id, "ended": now(), "reason": a.reason or ""}))
        print(a.id)
    else:
        for r in known.values():
            if a.all or not r.get("ended"):
                print(json.dumps(r) if a.json else rule_line(r))


# A SessionStart hook reads `note show` after /compact. Claude Code replaces a long hook output with a
# short preview of its START, so the full log (200 KB in December 2026) gave back only the oldest notes.
NOTE_SHOW_CHARS = 8000
RULE_SHOW_CHARS = 5000


def cmd_note(a):
    if a.action == "add":
        os.makedirs(ROOT, exist_ok=True)
        with open(NOTES, "a") as f:
            f.write(f"- {now()} {a.text}\n")
        return
    lines = []
    if os.path.exists(NOTES):
        with open(NOTES) as f:
            lines = f.read().splitlines()
    in_force = [rule_line(r) for r in active_rules()]
    rules, used = [], 0
    for n, line in enumerate(in_force):
        used += len(line) + 1
        if used > RULE_SHOW_CHARS and not getattr(a, "all", False):
            rules.append(f"({len(in_force) - n} more rules in force: run `state.py rule list` now and follow them)")
            break
        rules.append(line)
    if rules:
        print("\n".join(["## Rules of the owner in force (`state.py rule list`)", *rules, "", "## Notes"]))
    if not getattr(a, "all", False):
        left, keep = NOTE_SHOW_CHARS - sum(len(r) + 1 for r in rules), 0
        for line in reversed(lines):
            left -= len(line) + 1
            if left < 0:
                break
            keep += 1
        if keep < len(lines):
            print(f"({len(lines) - keep} older lines not shown: `state.py note show --all`)")
        lines = lines[len(lines) - keep:]
    if lines:
        print("\n".join(lines))


def write_heartbeat(terminal: str) -> None:
    write_json(HEARTBEAT, {"at": epoch_ms(), "iso": now(), "terminal": terminal})


def cmd_heartbeat(a):
    write_heartbeat(a.terminal)


def safe_part(p):
    return bool(p) and p not in (".", "..") and "/" not in p and "\\" not in p


def cmd_file(a):
    parts = a.name.split("/") if a.action in ("write", "append") else []
    if not (safe_part(a.slug) and safe_part(a.id)) or len(parts) > 2 or not all(safe_part(x) for x in parts):
        print("refused: bad slug, id or name", file=sys.stderr)
        sys.exit(3)
    d = os.path.join(ROOT, FILES, a.slug, a.id)
    if a.action == "dir":
        os.makedirs(d, exist_ok=True)
        print(d)
        return
    p = os.path.join(d, *parts)
    if a.action == "append":
        append_text(p, sys.stdin.read())
    else:
        write_text(p, sys.stdin.read())
    print(p)


COORD_CHAT = os.path.join(ROOT, "coordinator-chat.json")  # persistent user <-> coordinator chat (no mission)
MAX_CHAT_MESSAGES = 200
STATIONS = ["review", "greptile", "implementer_failed", "escalation", "validate", "risk_gate", "question", "precheck", "ui_review", "qa_confirm",
            "recheck", "epic_wait", "coordinator", "early_choices", "bench"]
CLOSABLE = ("open", "delivery_failed")
PENDING = ("open", "sending", "delivery_failed")  # escalate reuses (open, no answer) or replaces these
SENDING_STALE_S = 60  # escalate-close also closes a "sending" item not updated for this long
LOCK_STALE_S = 30  # same rule as inbox/lib/items.mjs: an older <id>.lock may be broken
MAX_SNAPSHOT_BYTES = 5 * 1024 * 1024  # 5 MB limit for frozen escalation detail snapshots
DEFAULT_INBOX_PORT = 47380


def write_bytes_atomic(p, data):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    tmp = f"{p}.tmp-{os.getpid()}-{secrets.token_hex(4)}"
    try:
        with open(tmp, "wb") as f:
            f.write(data)
        os.replace(tmp, p)
    except BaseException:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise


def capture_detail_snapshot(esc_dir, iid, detail_path, captured_at):
    """Freeze a binary-safe SHA-256 snapshot of detail_path alongside the escalation item."""
    if not detail_path or not os.path.isfile(detail_path):
        return None
    try:
        size = os.path.getsize(detail_path)
        if size > MAX_SNAPSHOT_BYTES:
            return None
        with open(detail_path, "rb") as f:
            data = f.read(MAX_SNAPSHOT_BYTES + 1)
        if len(data) > MAX_SNAPSHOT_BYTES:
            return None
        sha = hashlib.sha256(data).hexdigest()
        snap_name = f"{iid}.snapshot"
        write_bytes_atomic(os.path.join(esc_dir, snap_name), data)
        return {"sha256": sha, "size": len(data), "file": snap_name, "captured_at": captured_at}
    except OSError:
        return None


def parse_structured_options(plain_opts, json_opts):
    """Combine --option strings and --option-json objects/arrays into a backwards-compatible list."""
    out = list(plain_opts or [])
    for raw in (json_opts or []):
        try:
            val = json.loads(raw)
        except ValueError as e:
            print(f"refused: bad --option-json: {e}", file=sys.stderr)
            sys.exit(3)
        entries = val if isinstance(val, list) else [val]
        for entry in entries:
            if isinstance(entry, str):
                if entry.strip():
                    out.append(entry)
            elif isinstance(entry, dict):
                label = entry.get("label")
                if not isinstance(label, str) or not label.strip():
                    print("refused: --option-json object requires non-empty string 'label'", file=sys.stderr)
                    sys.exit(3)
                opt = {"label": label.strip()}
                img = entry.get("image_path")
                if isinstance(img, str) and img.strip():
                    opt["image_path"] = os.path.abspath(img.strip())
                cap = entry.get("caption")
                if isinstance(cap, str) and cap.strip():
                    opt["caption"] = cap.strip()
                out.append(opt)
            else:
                print("refused: --option-json entry must be string or object", file=sys.stderr)
                sys.exit(3)
    return out


def _is_temp_pipeline_home(home_path):
    """Return True when PIPELINE_HOME points inside a temporary directory (e.g. automated tests)."""
    try:
        real_home = os.path.realpath(home_path)
    except OSError:
        real_home = os.path.abspath(home_path)
    tmp_roots = set()
    for base in (tempfile.gettempdir(), "/tmp", "/private/tmp", "/var/folders"):
        if base:
            try:
                tmp_roots.add(os.path.realpath(base))
            except OSError:
                tmp_roots.add(os.path.abspath(base))
    for root in tmp_roots:
        if real_home == root or real_home.startswith(root + os.sep):
            return True
    return False


def maybe_autostart_inbox():
    """Disabled: local Factory Inbox is no longer auto-started (Fleet Hub + Bridge is used instead)."""
    return False


def write_item(p, item):
    """Atomic: <file>.tmp-<pid>-<rand> in the same folder, then rename (inbox CONTRACT.md)."""
    os.makedirs(os.path.dirname(p), exist_ok=True)
    tmp = f"{p}.tmp-{os.getpid()}-{secrets.token_hex(4)}"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(item, f, indent=2, ensure_ascii=False)
    os.replace(tmp, p)


def break_stale_lock(lock):
    """Rename a stale lock to <id>.lock.stale-<pid>-<rand>, then delete it. The rename is atomic,
    so of two breakers only one moves the stale file. If the file we moved is not stale (another
    breaker already put a fresh lock in its place), put it back with link, which never overwrites."""
    aside = f"{lock}.stale-{os.getpid()}-{secrets.token_hex(4)}"
    try:
        os.rename(lock, aside)
    except OSError:
        return  # gone or already moved by another breaker: retry the create
    try:
        if time.time() - os.path.getmtime(aside) <= LOCK_STALE_S:
            try:
                os.link(aside, lock)
            except OSError:
                pass  # a new lock is already there: the live holder still has one
    except OSError:
        pass
    try:
        os.remove(aside)
    except OSError:
        pass


def lock_item(p):
    """Take <id>.lock with O_EXCL, as the Node server does. Returns the lock path, or None after ~3 s."""
    lock = p[:-len(".json")] + ".lock"
    for _ in range(30):
        try:
            os.close(os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY))
            return lock
        except FileExistsError:
            try:
                stale = time.time() - os.path.getmtime(lock) > LOCK_STALE_S
            except OSError:
                continue  # released between the create and the stat
            if stale:
                break_stale_lock(lock)
                continue
            time.sleep(0.1)
    return None


def read_items():
    """(path, item) for every readable item; unreadable files are skipped, as listItems does."""
    d = os.path.join(ROOT, ESCALATIONS)
    names = sorted(n for n in os.listdir(d) if n.endswith(".json")) if os.path.isdir(d) else []
    out = []
    for name in names:
        p = os.path.join(d, name)
        try:
            with open(p, encoding="utf-8") as f:
                item = json.load(f)
            if isinstance(item, dict) and (isinstance(item.get("mission"), dict) or item.get("mission") is None):
                out.append((p, item))
        except (OSError, ValueError):
            continue
    return out


def of_mission(item, slug, mid):
    m = item.get("mission")
    if not isinstance(m, dict):
        return False
    return (m.get("repo_slug"), m.get("id")) == (slug, mid)


def closable(item):
    """open/delivery_failed, or "sending" with no update for SENDING_STALE_S (a crash mid-send)."""
    status = item.get("status")
    if status in CLOSABLE:
        return True
    if status != "sending":
        return False
    try:
        updated = datetime.datetime.fromisoformat(item.get("updated"))
        if updated.tzinfo is None:
            updated = updated.astimezone()
    except (TypeError, ValueError):
        return True  # an updated time that cannot be parsed counts as stale, as items.mjs does
    return (datetime.datetime.now().astimezone() - updated).total_seconds() > SENDING_STALE_S


def read_choices(p):
    """The questions of an early_choices item: [{id, topic, marked, others, why}] (mission_ops.py choices writes them)."""
    try:
        with open(p, encoding="utf-8") as f:
            rows = json.load(f)
        out = [{"id": str(c["id"]), "topic": str(c["topic"]), "marked": str(c["marked"]),
                "others": [str(o) for o in c.get("others") or []], "why": str(c.get("why") or "")} for c in rows]
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
        print(f"refused: bad choices file {p}: {e.__class__.__name__}", file=sys.stderr)
        sys.exit(3)
    if not out:
        print(f"refused: no choices in {p}", file=sys.stderr)
        sys.exit(3)
    return out


def advisor_merge_limits(m):
    """Why the advisor may not merge this mission; "" = it may. mission_ops.py advisor-merge asks again before the merge."""
    risk = ((m.get("stages") or {}).get("handoff") or {}).get("risk")
    if m.get("autopilot") is not True:
        return "autopilot is off"
    if m.get("base_branch") != ADVISOR_MERGE_BASE:
        return f"the base branch is not {ADVISOR_MERGE_BASE}"
    if risk not in ADVISOR_MERGE_RISKS:
        return f"risk {risk or 'unknown'}: the merge is the user's"
    return ""


def advisor_refusal(station, m, decision, confidence):
    """Why this answer of the advisor is no decision; "" = it is one."""
    if station not in ADVISOR_SOLO:
        return f"the advisor does not decide at {station}"
    if confidence != "high":
        return "the advisor decides only with --confidence high"
    if not (decision or "").strip():
        return "--decision is empty"
    if station == "risk_gate":
        return advisor_merge_limits(m) if decision == ADVISOR_MERGE else f"at risk_gate the advisor answers only '{ADVISOR_MERGE}'"
    return ""


def cmd_escalate(a):
    choices = read_choices(a.choices) if getattr(a, "choices", None) else None
    if choices and a.station != "early_choices":
        print("refused: --choices needs --station early_choices", file=sys.stderr)
        sys.exit(3)
    is_general = bool(getattr(a, "general", False)) or (a.slug in (None, "-") and a.id in (None, "-"))
    if bool(a.msg_id) != bool(a.from_handle):
        print("refused: --msg-id and --from-handle go together", file=sys.stderr)
        sys.exit(3)
    if is_general:
        station = a.station or "coordinator"
        coord = read_coord()
        run_id = coord.get("run_id") if isinstance(coord, dict) else None
        if not isinstance(run_id, str) or not run_id:
            print("refused: no coordinator run_id", file=sys.stderr)
            sys.exit(3)
        mission_meta = None
        id_mid = "coordinator"
        title = getattr(a, "title", None)
        title = title.strip() if isinstance(title, str) and title.strip() else None
    else:
        if not a.station:
            print("refused: --station is required for mission escalations", file=sys.stderr)
            sys.exit(3)
        station = a.station
        if not (safe_part(a.slug) and safe_part(a.id)):
            print("refused: bad slug or id", file=sys.stderr)
            sys.exit(3)
        try:
            m = load(a.slug, a.id)
        except (OSError, ValueError):
            print(f"refused: no readable mission {path_of(a.slug, a.id)}", file=sys.stderr)
            sys.exit(3)
        if station == "risk_gate" and m.get("stack"):
            print("refused: built on missions that are not merged yet; no risk gate before their merge", file=sys.stderr)
            sys.exit(3)
        if station == "risk_gate" and any((m.get("flow") or {}).values()):
            sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # python3 -I drops the script folder
            import stack
            missing = stack.risk_gate(a.slug, m)
            if missing:
                print(stack.risk_gate_line(missing), file=sys.stderr)
                sys.exit(3)
        run_id = m.get("run_id")
        if not isinstance(run_id, str) or not run_id:
            print(f"refused: mission {a.slug}/{a.id} has no run_id", file=sys.stderr)
            sys.exit(3)
        mission_meta = {"repo_slug": a.slug, "id": a.id, "ticket": m.get("ticket") or None, "title": m.get("title") or ""}
        if isinstance(m.get("tickets"), list) and m.get("tickets"):
            mission_meta["tickets"] = list(m["tickets"])
        id_mid = a.id
        title = None
    if a.msg_id:
        route = {"kind": "worker_reply", "run_id": run_id, "msg_id": a.msg_id, "from_handle": a.from_handle}
    else:
        route = {"kind": "outside_ask", "run_id": run_id}
    resolved_by = getattr(a, "resolved_by", None)
    if resolved_by == "advisor":
        why = "no mission" if is_general else advisor_refusal(station, m, a.decision, a.confidence)
        if why:
            print(f"refused: {why}; send the stop to the user", file=sys.stderr)
            sys.exit(3)
    if not resolved_by:
        # One pending item per mission and station (for missionless items, dedup only identical open question).
        for p, old in read_items():
            if is_general:
                if not (old.get("mission") is None and old.get("station") == station and old.get("question") == a.question and old.get("status") == "open" and old.get("answer") is None):
                    continue
            else:
                if not (of_mission(old, a.slug, a.id) and old.get("station") == station and old.get("status") in PENDING):
                    continue
                if station == "question" and (old.get("question") != a.question or
                                              (old.get("route") or {}).get("msg_id") != (a.msg_id or None)):
                    continue  # each asking worker keeps its own item, also when two ask the same words
            lock = lock_item(p)
            if lock is None:
                continue  # the server holds it: leave it, write a new item
            try:
                with open(p, encoding="utf-8") as f:
                    old = json.load(f)  # read again under the lock
                if old.get("status") == "open" and old.get("answer") is None:
                    print(old.get("id"))
                    return
                if not is_general and old.get("status") in PENDING:
                    old["status"] = "closed"
                    old["closed_reason"] = "replaced by a new stop"
                    old["updated"] = now()
                    write_item(p, old)
            except (OSError, ValueError):
                pass
            finally:
                try:
                    os.remove(lock)
                except OSError:
                    pass
    d = os.path.join(ROOT, ESCALATIONS)
    stamp = datetime.datetime.now().strftime("%Y%m%dT%H%M%S")
    while True:
        iid = f"{stamp}-{id_mid}-{station}-{secrets.token_hex(2)}"
        if not os.path.exists(os.path.join(d, f"{iid}.json")):
            break
    at = now()
    detail_abs = os.path.abspath(a.detail) if a.detail else None
    options = parse_structured_options(a.option, getattr(a, "option_json", None))
    detail_snapshot = capture_detail_snapshot(d, iid, detail_abs, at) if detail_abs else None
    item = {
        "id": iid, "created": at, "updated": at,
        "station": station,
        "mission": mission_meta,
        "question": a.question, "options": options,
        "recommendation": a.recommendation, "detail_path": detail_abs,
        "route": route,
        "status": "closed" if resolved_by else "open",
        "answer": {"text": getattr(a, "decision", None) or "", "at": at} if resolved_by else None,
        "delivery": None,
        "closed_reason": f"resolved by {resolved_by}" if resolved_by else None,
    }
    if title:
        item["title"] = title
    if choices:
        item["choices"] = choices
    if detail_snapshot:
        item["detail_snapshot"] = detail_snapshot
    if resolved_by:
        item["resolved_by"] = resolved_by
        if a.confidence:
            item["confidence"] = a.confidence
    write_item(os.path.join(d, f"{iid}.json"), item)
    if not resolved_by:
        maybe_autostart_inbox()
    print(iid)


def close_items(wanted, reason):
    """(how many, [ids that could not be locked]) of the closable items that `wanted` takes."""
    count, skipped = 0, []
    for p, item in read_items():
        if not wanted(item) or not closable(item):
            continue
        lock = lock_item(p)
        if lock is None:
            skipped.append(item.get("id") or os.path.basename(p)[:-len(".json")])
            continue
        try:
            with open(p, encoding="utf-8") as f:
                item = json.load(f)  # read again under the lock: the server may have claimed it
            if closable(item):
                item["status"] = "closed"
                item["closed_reason"] = reason
                item["updated"] = now()
                write_item(p, item)
                count += 1
        except (OSError, ValueError):
            pass
        finally:
            try:
                os.remove(lock)
            except OSError:
                pass
    return count, skipped


def cmd_escalate_close(a):
    is_general = bool(getattr(a, "general", False)) or (a.slug in (None, "-") and a.id in (None, "-"))

    def wanted(item):
        matched = (item.get("mission") is None) if is_general else of_mission(item, a.slug, a.id)
        return matched and (not a.item or item.get("id") == a.item)

    count, skipped = close_items(wanted, a.reason)
    print(count)
    for iid in skipped:
        print(f"skipped {iid}")
    if skipped:
        sys.exit(4)


EPIC_WAIT_REASON = re.compile(r"^(?:built on|waits for) .+, which is .+ without a merge$")  # SKILL.md E4, stack.md "Closed"


def asked_waits(m):
    """The awaited missions that the owner was asked about: the event `epic wait <id>` counts until `epic wait over <id>`, or a
    start on a new branch, comes after it."""
    asked = {}
    for e in m.get("events") or []:
        text = str(e.get("text") or "") if isinstance(e, dict) else ""
        if text.startswith("started again on "):
            asked = {}
        elif text.startswith("epic wait over "):
            asked.pop(text[len("epic wait over "):], None)
        elif text.startswith("epic wait "):
            asked[text[len("epic wait "):]] = True
    return list(asked)


def cmd_pr_reopened(a):
    """The pull request of a mission was closed and is open again: clear pr_closed, and end the wait of each mission that waits for it
    (its card, its attention, the event). Run it again after a stop or after exit 4: it does the rest."""
    try:
        m = load(a.slug, a.id)
    except (OSError, ValueError):
        print(f"refused: no readable mission {path_of(a.slug, a.id)}", file=sys.stderr)
        sys.exit(3)
    if m.get("stage") in TERMINAL:
        print(f"refused: {a.id} is {m['stage']}", file=sys.stderr)
        sys.exit(3)
    if m.get("pr_closed"):
        m["pr_closed"] = None
        save(a.slug, a.id, m)
    print(f"open again: {a.id}")
    skipped = []
    for name in sorted(os.listdir(os.path.join(ROOT, a.slug))):
        mid = name[:-len(".json")]
        kid = kid_of(a.slug, mid) if name.endswith(".json") else None
        if not kid or kid.get("stage") in TERMINAL or a.id not in (kid.get("waits_for") or []) or a.id not in asked_waits(kid):
            continue
        card = lambda item, mid=mid: of_mission(item, a.slug, mid) and item.get("station") == "epic_wait"
        _, locked = close_items(card, f"{a.id}: the pull request is open again")
        locked += [i.get("id") for _, i in read_items() if card(i) and i.get("status") == "sending"]  # his answer is on its way
        if locked:
            skipped += locked
            continue
        kid = load(a.slug, mid)
        if EPIC_WAIT_REASON.match(str((kid.get("attention") or {}).get("reason") or "")):
            kid["attention"] = None
        # one card stands for every wait of this mission: the others are asked again by the next E4, when they are still closed
        for w in [a.id] + [w for w in asked_waits(kid) if w != a.id]:
            kid.setdefault("events", []).append({"at": now(), "text": f"epic wait over {w}"})
        save(a.slug, mid, kid)
        print(f"goes on: {mid}")
    for iid in skipped:
        print(f"skipped {iid}")
    if skipped:
        sys.exit(4)


def read_chat():
    try:
        with open(COORD_CHAT, encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, dict):
            return {"updated": None, "discussing": False, "thread": []}
        thread = data.get("thread")
        return {
            "updated": data.get("updated"),
            "discussing": bool(data.get("discussing")),
            "thread": thread if isinstance(thread, list) else [],
        }
    except (OSError, ValueError):
        return {"updated": None, "discussing": False, "thread": []}


def cmd_chat(a):
    if a.action == "show":
        data = read_chat()
        limit = getattr(a, "limit", None)
        if limit is not None and limit >= 0:
            data = dict(data)
            data["thread"] = data["thread"][-limit:] if limit > 0 else []
        print(json.dumps(data, indent=2))
        return
    if a.file:
        with open(a.file, encoding="utf-8") as f:
            text = f.read().strip()
    elif getattr(a, "stdin", False):
        text = sys.stdin.read().strip()
    elif a.text is not None:
        text = a.text.strip()
    else:
        print("refused: provide --text, --file, or --stdin", file=sys.stderr)
        sys.exit(3)
    if not text:
        print("refused: empty chat text", file=sys.stderr)
        sys.exit(3)
    data = read_chat()
    at = now()
    mid = f"cc-{secrets.token_hex(4)}"
    role = getattr(a, "role", "agent") or "agent"
    thread = list(data.get("thread") or [])
    thread.append({"id": mid, "role": role, "text": text, "at": at})
    if len(thread) > MAX_CHAT_MESSAGES:
        thread = thread[-MAX_CHAT_MESSAGES:]
    out = {
        "updated": at,
        "discussing": False if role == "agent" else bool(data.get("discussing")),
        "thread": thread,
    }
    write_item(COORD_CHAT, out)
    print(mid)


def cmd_escalate_reply(a):
    """Append a conversational reply to an open escalation item's thread (triggers live SSE update)."""
    iid = a.item
    if not iid or "/" in iid or "\\" in iid or ".." in iid:
        sys.exit("bad item id")
    p = os.path.join(ROOT, ESCALATIONS, f"{iid}.json")
    if not os.path.isfile(p):
        sys.exit(f"item not found: {iid}")
    if a.file:
        with open(a.file, encoding="utf-8") as f:
            text = f.read().strip()
    elif a.stdin:
        text = sys.stdin.read().strip()
    elif a.text is not None:
        text = a.text.strip()
    else:
        sys.exit("provide --text, --file, or --stdin")
    if not text:
        sys.exit("empty reply text")
    lock = lock_item(p)
    if lock is None:
        sys.exit(4)
    try:
        with open(p, encoding="utf-8") as f:
            item = json.load(f)
        thread = item.get("thread")
        if not isinstance(thread, list):
            thread = []
        at = now()
        mid = f"msg-{os.urandom(3).hex()}"
        thread.append({"id": mid, "role": a.role, "text": text, "at": at, "status": "sent"})
        item["thread"] = thread
        if a.role == "agent":
            item["discussing"] = False
        item["updated"] = at
        write_item(p, item)
        print(mid)
    finally:
        try:
            os.remove(lock)
        except OSError:
            pass


def cmd_mission_reply(a):
    """Append a conversational reply to a mission's thread (triggers live SSE update)."""
    p = path_of(a.slug, a.id)
    if not os.path.isfile(p):
        sys.exit(f"mission not found: {a.slug}/{a.id}")
    if a.file:
        with open(a.file, encoding="utf-8") as f:
            text = f.read().strip()
    elif a.stdin:
        text = sys.stdin.read().strip()
    elif a.text is not None:
        text = a.text.strip()
    else:
        sys.exit("provide --text, --file, or --stdin")
    if not text:
        sys.exit("empty reply text")
    lock = lock_item(p)
    if lock is None:
        sys.exit(4)
    try:
        m = load(a.slug, a.id)
        thread = m.get("thread")
        if not isinstance(thread, list):
            thread = []
        at = now()
        mid = f"msg-{os.urandom(3).hex()}"
        entry = {"id": mid, "role": a.role, "text": text, "at": at, "status": "sent"}
        if getattr(a, "mode", None):
            entry["mode"] = a.mode
        thread.append(entry)
        m["thread"] = thread
        if a.role == "agent":
            m["discussing"] = False
        m["updated"] = at
        write_json(p, m)
        print(mid)
    finally:
        try:
            os.remove(lock)
        except OSError:
            pass


def cmd_owner(a):
    hits = []
    for s, m in open_missions():
        if a.dispatch in m.get("dispatches", []):
            hits.append(f'{s} {m["id"]} {"settled" if a.dispatch in m.get("settled", []) else "live"}')
        adv = m.get("advisor") or {}
        if a.dispatch in (adv.get("dispatches") or []):
            hits.append(f'{s} {m["id"]} {"advisor-settled" if a.dispatch in (adv.get("settled") or []) else "advisor-live"}')
    # the chunker, orderer and advisor of an epic belong to the epic, not to a child (SKILL.md Epics, E1b/E3)
    for s, e in open_epics():
        chunks = e.get("chunks") or {}
        if a.dispatch in (chunks.get("dispatches") or []):
            hits.append(f'{s} {e["id"]} {"epic-chunk-settled" if a.dispatch in (chunks.get("settled") or []) else "epic-chunk-live"}')
        order = e.get("order") or {}
        if a.dispatch in (order.get("dispatches") or []):
            hits.append(f'{s} {e["id"]} {"epic-settled" if a.dispatch in (order.get("settled") or []) else "epic-live"}')
        adv = e.get("advisor") or {}
        if a.dispatch in (adv.get("dispatches") or []):
            hits.append(f'{s} {e["id"]} {"epic-advisor-settled" if a.dispatch in (adv.get("settled") or []) else "epic-advisor-live"}')
    for h in hits:
        print(h)
    if not hits:
        sys.exit(3)
    if len(hits) > 1:
        sys.exit(4)


def cmd_list(a):
    slugs = [a.slug] if a.slug else sorted(
        s for s in os.listdir(ROOT) if s not in NOT_SLUGS and os.path.isdir(os.path.join(ROOT, s))
    ) if os.path.isdir(ROOT) else []
    for s in slugs:
        d = os.path.join(ROOT, s)
        for name in sorted(os.listdir(d)):
            if name.endswith(".json"):
                with open(os.path.join(d, name)) as f:
                    m = json.load(f)
                if m.get("stage") in TERMINAL and not a.all:
                    continue
                print(f'{s}/{m["id"]}  stage={m["stage"]}  {m.get("note","")}')



# ---------- metrics log (phase 2): ROOT/metrics.jsonl, append-only, folded on read ----------
METRICS = os.path.join(ROOT, "metrics.jsonl")
# Fields Phuc (or a later station) fills in after the line is written, and their allowed values.
METRIC_FIELDS = {
    "risk.agent": ("Low", "Medium", "High", None),
    "risk.phuc": ("Low", "Medium", "High", None),
    "validate.result": ("clear", "paused", None),
    "validate.phuc_verdict": ("right", "wrong", None),
    "reverted": "object",   # {"at", "sha", "note"} or null
    "tokens": "int",
    "precheck.qa_escapes": "int",  # bugs QA found after the merge that the precheck missed
}


def ms_of(iso):
    try:
        return datetime.datetime.fromisoformat(str(iso).replace("Z", "+00:00")).timestamp() * 1000
    except ValueError:
        return None


def lane_minutes(events):
    """Sum of closed lane durations in minutes (same pairing as inbox/lib/mission.mjs lanesFrom)."""
    open_, total = {}, 0.0
    for e in events or []:
        lane = e.get("lane") if isinstance(e, dict) else None
        if not isinstance(lane, dict):
            continue
        k = lane_key(lane)
        if lane.get("phase") == "start":
            open_[k] = ms_of(e.get("at"))
        elif lane.get("phase") == "end" and k in open_:
            s, t = open_.pop(k), ms_of(e.get("at"))
            if s is not None and t is not None and t > s:
                total += (t - s) / 60000
    return round(total, 1)


def greptile_text(g):
    """Greptile score as "N/5" text: a bare number (set= parses "4" as 4) becomes "4/5"; empty -> None."""
    if isinstance(g, bool) or g in (None, ""):
        return None
    if isinstance(g, (int, float)):
        return f"{int(g)}/5"
    return str(g)


def read_metrics():
    """Folded metric lines, oldest first: {id: line}. 'set' rows change one field of a line."""
    lines = {}
    if not os.path.exists(METRICS):
        return lines
    with open(METRICS) as f:
        for raw in f:
            raw = raw.strip()
            if not raw:
                continue
            try:
                e = json.loads(raw)
            except ValueError:
                continue
            if not isinstance(e, dict):
                continue
            lid, field = e.get("id"), e.get("field")
            if not isinstance(lid, str) or not lid:
                continue  # same rule as inbox/lib/health.mjs readMetrics
            if e.get("kind") == "line":
                lines[lid] = e
            elif e.get("kind") == "set" and lid in lines and isinstance(field, str) and field in METRIC_FIELDS:
                node, last = walk(lines[lid], field)
                node[last] = e.get("value")
    return lines


def check_metric_value(field, value):
    rule = METRIC_FIELDS.get(field)
    if rule is None:
        return False
    if rule == "object":
        return value is None or (isinstance(value, dict) and "at" in value and all(k in ("at", "sha", "note") for k in value))
    if rule == "int":
        return value is None or (isinstance(value, int) and not isinstance(value, bool) and value >= 0)
    return value in rule


def gate_block_counts(slug, tid):
    """{gate: blocks} of one mission from gate-blocks.jsonl (mission_ops.py gate-block writes one row per FIX)."""
    counts, p = {}, os.path.join(ROOT, "gate-blocks.jsonl")
    if not os.path.exists(p):
        return counts
    with open(p, encoding="utf-8") as f:
        for raw in f:
            try:
                row = json.loads(raw)
            except ValueError:
                continue
            if isinstance(row, dict) and row.get("slug") == slug and row.get("id") == tid and row.get("gate"):
                counts[row["gate"]] = counts.get(row["gate"], 0) + 1
    return counts


def cmd_metrics(a):
    if a.action == "add":
        try:
            m = load(a.slug, a.id)
        except (OSError, ValueError):
            print(f"refused: no readable mission {path_of(a.slug, a.id)}", file=sys.stderr)
            sys.exit(3)
        for lid, line in read_metrics().items():
            mm = line.get("mission") or {}
            if mm.get("repo_slug") == a.slug and mm.get("id") == a.id and line.get("merge_sha") == a.merge_sha:
                print(lid)  # already written (Recovery): same id, nothing new
                return
        st = m.get("stages") or {}
        pr = st.get("pr") or {}
        counters = m.get("counters") or {}
        merged, opened, created = ms_of(a.merged_at), ms_of(a.pr_created_at) if a.pr_created_at else None, ms_of(m.get("created"))
        blocks = gate_block_counts(a.slug, a.id)
        stamp = datetime.datetime.now().strftime("%Y%m%dT%H%M%S")
        files_dir = os.path.join(ROOT, FILES, a.slug, a.id)
        metric_mission = {"repo_slug": a.slug, "id": a.id, "ticket": m.get("ticket") or None, "title": m.get("title") or ""}
        if isinstance(m.get("tickets"), list) and m.get("tickets"):
            metric_mission["tickets"] = list(m["tickets"])
        line = {
            "kind": "line", "id": f"{stamp}-{a.slug}-{a.id}", "at": now(),
            "mission": metric_mission,
            "pr": {"number": pr.get("number") or None, "url": pr.get("url") or None},
            "merged_at": a.merged_at, "merge_sha": a.merge_sha, "pr_created_at": a.pr_created_at or None,
            "pr_open_to_merge_min": round((merged - opened) / 60000, 1) if merged and opened and merged >= opened else None,
            "wall_minutes": round((merged - created) / 60000, 1) if merged and created and merged >= created else None,
            "agent_minutes": lane_minutes(m.get("events")),
            # step 8c logs each round in gate-blocks.jsonl; the fix_review counter is from missions before it
            "review_fix_rounds": max(int(counters.get("fix_review") or 0), blocks.get("review", 0)),
            "gate_blocks": blocks,
            "risk_tier": m.get("risk_tier") or "full",
            "greptile": greptile_text(pr.get("greptile")),
            "validate": {"result": {"clear": "clear", "unclear": "paused"}.get((st.get("validate") or {}).get("verdict")),
                         "phuc_verdict": None},
            "risk": {"agent": (st.get("handoff") or {}).get("risk") if (st.get("handoff") or {}).get("risk") in ("Low", "Medium", "High") else None,
                     "phuc": None},
            "handoff_score": (st.get("handoff") or {}).get("score") or None,
            "precheck_gate": (st.get("precheck") or {}).get("gate") or None,
            "precheck_method": (st.get("precheck") or {}).get("method") or None,
            "precheck": precheck_line_metrics(st.get("precheck") or {}, counters),
            "reverted": None, "tokens": None,
            "trace": {"mission_file": path_of(a.slug, a.id), "files_dir": files_dir if os.path.isdir(files_dir) else None},
        }
        append_text(METRICS, json.dumps(line))
        print(line["id"])
    elif a.action == "set":
        lines = read_metrics()
        if a.line not in lines:
            print(f"refused: no metric line {a.line}", file=sys.stderr)
            sys.exit(3)
        rows = []
        for pair in a.pairs:
            if "=" not in pair:
                print(f"refused: bad pair {pair}", file=sys.stderr)
                sys.exit(3)
            field, raw = pair.split("=", 1)
            value = parse_value(raw)
            if not check_metric_value(field, value):
                print(f"refused: {field} cannot be {raw}", file=sys.stderr)
                sys.exit(3)
            rows.append({"kind": "set", "id": a.line, "at": now(), "field": field, "value": value})
        for r in rows:
            append_text(METRICS, json.dumps(r))
        print(len(rows))
    elif a.action == "precheck-compare":
        out = precheck_compare(list(read_metrics().values()), a.surface, a.kind)
        if a.json:
            print(json.dumps(out, indent=2))
        else:
            print(precheck_compare_text(out))
    else:
        for line in read_metrics().values():
            print(json.dumps(line))


# ---------- precheck A/B (autogate vs wb-ai-check): round-robin pick, normalized metrics, compare ----------
PRECHECK_METHODS = ["autogate", "wb-ai-check"]
PRECHECK_SURFACES = ["field", "web", "both"]
PRECHECK_PHASES = ["setup_build", "unit_tdd", "e2e_walk", "report"]
PRECHECK_METRIC_KEYS = ["method", "surface", "kind", "duration_sec", "phase_sec", "cases_planned", "cases_run", "cases_passed",
                        "cases_failed", "cases_blocked", "cases_not_covered", "expecteds_covered_pct", "platforms",
                        "defect_patterns_checked", "ui_audit_suspects", "bugs_found", "ui_defects_found", "false_positives",
                        "blocked_reason", "fix_rounds_triggered", "qa_escapes"]
NOT_RUN = ("not-run", "not_run", "notrun", "skipped", "not-covered", "not_covered")


def cmd_precheck_pick(a):
    try:
        m = load(a.slug, a.id)
    except (OSError, ValueError):
        print(f"refused: no readable mission {path_of(a.slug, a.id)}", file=sys.stderr)
        sys.exit(3)
    pre = m.setdefault("stages", {}).setdefault("precheck", {})
    if not isinstance(pre, dict):
        pre = m["stages"]["precheck"] = {}
    have = pre.get("method")
    if have in PRECHECK_METHODS and (not a.method or a.method == have):
        print(have)  # already picked: the same answer, the cursor does not move
        return
    if a.method:
        chosen = a.method  # forced: the round-robin cursor does not move
    else:
        coord = read_coord()
        coord = dict(coord) if isinstance(coord, dict) else {}
        last = coord.get("precheck_rr")
        chosen = "autogate" if last not in PRECHECK_METHODS else PRECHECK_METHODS[1 - PRECHECK_METHODS.index(last)]
        coord["precheck_rr"] = chosen
        write_json(COORD, coord)
    pre["method"] = chosen
    m.setdefault("events", []).append({"at": now(), "text": f"precheck method: {chosen}"})
    save(a.slug, a.id, m)
    print(chosen)


def _first(doc, *keys):
    for k in keys:
        if isinstance(doc, dict) and doc.get(k) is not None:
            return doc.get(k)
    return None


def _count(v):
    """A list counts its items; a non-negative int is taken as it is; anything else is None (unknown)."""
    if isinstance(v, list):
        return len(v)
    if isinstance(v, int) and not isinstance(v, bool) and v >= 0:
        return v
    return None


def _num(v):
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) and v >= 0 else None


def _word(v):
    return str(v).strip().lower() if isinstance(v, str) else ""


def normalize_precheck(doc, method=None, surface=None, kind=None, duration_sec=None):
    """precheck.json (schema precheck/v1, wb-ai-check) or autogate.json -> the PRECHECK_METRIC_KEYS dict.
    Both use cases[] with result passed|failed|blocked|not-run and an optional class (bug-app|test-drift|data|flaky)."""
    doc = doc if isinstance(doc, dict) else {}
    cases = [c for c in (doc.get("cases") or []) if isinstance(c, dict)]
    res = [_word(c.get("result")) for c in cases]
    failed = [c for c, r in zip(cases, res) if r in ("failed", "fail")]
    passed = sum(1 for r in res if r in ("passed", "pass"))
    blocked = sum(1 for r in res if r == "blocked")
    not_run = sum(1 for r in res if r in NOT_RUN)
    exps = [e for e in (doc.get("expecteds") or []) if isinstance(e, dict)]
    pct = _num(_first(doc, "expecteds_covered_pct", "expectedsCoveredPct"))
    if pct is None and exps:
        linked = {c.get("expectedId") for c in cases if c.get("expectedId")}
        covered = sum(1 for e in exps if e.get("cases") or e.get("id") in linked)
        pct = round(100 * covered / len(exps), 1)
    plats = _first(doc, "platforms")
    if not isinstance(plats, list):
        plats = sorted({_word(c.get("surface")) for c in cases} - {"", "unit", "api"})
    surfaces = {_word(c.get("surface")) for c in cases}
    if surface is None:
        surface = _first(doc, "surface")
        if surface not in PRECHECK_SURFACES:
            field_, web_ = bool(surfaces & {"flutter", "ios", "android", "field"}), "web" in surfaces
            surface = "both" if field_ and web_ else "field" if field_ else "web" if web_ else None
    phases = _first(doc, "phase_sec", "phaseSec")
    phases = phases if isinstance(phases, dict) else {}
    gate = _word(doc.get("gate"))
    reasons = doc.get("gateReasons") or doc.get("gate_reasons") or []
    blocked_reason = _first(doc, "blocked_reason", "blockedReason")
    if blocked_reason is None and gate == "blocked" and isinstance(reasons, list) and reasons:
        r0 = reasons[0]
        blocked_reason = r0 if isinstance(r0, str) else json.dumps(r0)
    ui_def = _count(_first(doc, "ui_defects_found", "uiDefectsFound", "uiDefects", "ui_defects"))
    return {
        "method": method or _first(doc, "method") or ("wb-ai-check" if doc.get("schema") == "precheck/v1" else "autogate"),
        "surface": surface,
        "kind": kind if kind in ("bug", "feature") else (_first(doc, "kind") if _first(doc, "kind") in ("bug", "feature") else None),
        "duration_sec": _num(duration_sec) if duration_sec is not None else _num(_first(doc, "duration_sec", "durationSec")),
        "phase_sec": {p: _num(phases.get(p)) for p in PRECHECK_PHASES},
        "cases_planned": len(cases),
        "cases_run": passed + len(failed),
        "cases_passed": passed,
        "cases_failed": len(failed),
        "cases_blocked": blocked,
        "cases_not_covered": not_run,
        "expecteds_covered_pct": pct,
        "platforms": [str(p) for p in plats],
        "defect_patterns_checked": _count(_first(doc, "defect_patterns_checked", "defectPatternsChecked")),
        "ui_audit_suspects": _count(_first(doc, "ui_audit_suspects", "uiAuditSuspects")),
        "bugs_found": sum(1 for c in failed if _word(c.get("class")) == "bug-app"),
        "ui_defects_found": ui_def,
        "false_positives": sum(1 for c in failed if _word(c.get("class")) in ("test-drift", "flaky")),
        "blocked_reason": blocked_reason if isinstance(blocked_reason, str) and blocked_reason else None,
        "fix_rounds_triggered": None,
        "qa_escapes": None,
    }


def precheck_line_metrics(pre, counters):
    """The precheck dict of a metrics line: stored metrics (all keys present), fix rounds from counters, no QA escapes yet."""
    stored = pre.get("metrics") if isinstance(pre.get("metrics"), dict) else {}
    out = {k: stored.get(k) for k in PRECHECK_METRIC_KEYS}
    out["phase_sec"] = stored.get("phase_sec") if isinstance(stored.get("phase_sec"), dict) else {p: None for p in PRECHECK_PHASES}
    out["platforms"] = stored.get("platforms") if isinstance(stored.get("platforms"), list) else []
    out["method"] = pre.get("method") or stored.get("method") or None
    out["fix_rounds_triggered"] = int(counters.get("fix_precheck") or 0)
    out["qa_escapes"] = None
    return out


def cmd_precheck_metrics(a):
    try:
        m = load(a.slug, a.id)
    except (OSError, ValueError):
        print(f"refused: no readable mission {path_of(a.slug, a.id)}", file=sys.stderr)
        sys.exit(3)
    try:
        with open(a.src) as f:
            doc = json.load(f)
    except (OSError, ValueError) as e:
        print(f"refused: cannot read {a.src}: {e}", file=sys.stderr)
        sys.exit(3)
    pre = m.setdefault("stages", {}).setdefault("precheck", {})
    kind = a.kind or (m.get("kind") if m.get("kind") in ("bug", "feature") else None)
    met = normalize_precheck(doc, pre.get("method") or None, a.surface, kind, a.duration_sec)
    met["fix_rounds_triggered"] = int((m.get("counters") or {}).get("fix_precheck") or 0)
    pre["metrics"] = met
    if not pre.get("method"):
        pre["method"] = met["method"]
    m.setdefault("events", []).append({"at": now(), "text": f"precheck metrics ({met['method']}): {met['cases_run']} run, "
                                                           f"{met['bugs_found']} bugs"})
    save(a.slug, a.id, m)
    print(json.dumps(met))


def _median(xs):
    xs = sorted(xs)
    if not xs:
        return None
    n = len(xs) // 2
    return xs[n] if len(xs) % 2 else (xs[n - 1] + xs[n]) / 2


def _r1(v):
    return None if v is None else round(v, 1)


def precheck_method_summary(lines):
    """Same numbers as inbox/lib/health.mjs methodSummary."""
    pcs = [l.get("precheck") if isinstance(l.get("precheck"), dict) else {} for l in lines]
    vals = lambda key: [_num(p.get(key)) for p in pcs if _num(p.get(key)) is not None]
    gates = [_word(l.get("precheck_gate")) for l in lines]
    n = len(lines)
    rate = lambda ok: round(100 * sum(1 for g in gates if ok(g)) / n) if n else None
    durs = vals("duration_sec")
    bugs = vals("bugs_found")
    bug_dur = [(_num(p.get("bugs_found")) or 0, _num(p.get("duration_sec"))) for p in pcs if _num(p.get("duration_sec"))]
    hours = sum(d for _, d in bug_dur) / 3600
    esc = vals("qa_escapes")
    return {
        "runs": n,
        "median_duration_sec": _r1(_median(durs)),
        "median_phase_sec": {ph: _r1(_median([_num((p.get("phase_sec") or {}).get(ph)) for p in pcs
                                               if isinstance(p.get("phase_sec"), dict) and _num(p["phase_sec"].get(ph)) is not None]))
                             for ph in PRECHECK_PHASES},
        "bugs_found": sum(bugs),
        "avg_bugs_per_run": _r1(sum(bugs) / len(bugs)) if bugs else None,
        "ui_defects_found": sum(vals("ui_defects_found")),
        "false_positives": sum(vals("false_positives")),
        "qa_escapes": sum(esc) if esc else None,
        "median_coverage_pct": _r1(_median(vals("expecteds_covered_pct"))),
        "green_rate": rate(lambda g: g in ("green", "skipped")),
        "red_rate": rate(lambda g: g == "red"),
        "blocked_rate": rate(lambda g: g == "blocked"),
        # SKILL.md 8b: every gate word but GREEN/SKIPPED stops the mission for the user
        "human_interrupt_rate": rate(lambda g: g not in ("green", "skipped")),
        "bugs_per_hour": _r1(sum(b for b, _ in bug_dur) / hours) if hours > 0 else None,
    }


def precheck_compare(lines, surface="all", kind="all"):
    rows = [l for l in lines if l.get("precheck_method") in PRECHECK_METHODS]
    pc = lambda l: l.get("precheck") if isinstance(l.get("precheck"), dict) else {}
    if surface != "all":
        rows = [l for l in rows if pc(l).get("surface") == surface]
    if kind != "all":
        rows = [l for l in rows if pc(l).get("kind") == kind]
    return {"surface": surface, "kind": kind,
            "methods": {meth: precheck_method_summary([l for l in rows if l["precheck_method"] == meth]) for meth in PRECHECK_METHODS}}


def precheck_compare_text(out):
    a, b = (out["methods"][k] for k in PRECHECK_METHODS)
    fmt = lambda v, u="": "-" if v is None else f"{v}{u}"
    ph = lambda s: " / ".join(fmt(s["median_phase_sec"][p]) for p in PRECHECK_PHASES)
    rows = [
        ("runs", fmt(a["runs"]), fmt(b["runs"])),
        ("median duration (s)", fmt(a["median_duration_sec"]), fmt(b["median_duration_sec"])),
        ("  phases setup/unit/walk/report", ph(a), ph(b)),
        ("bugs found (avg/run)", f'{a["bugs_found"]} ({fmt(a["avg_bugs_per_run"])})', f'{b["bugs_found"]} ({fmt(b["avg_bugs_per_run"])})'),
        ("bugs per hour", fmt(a["bugs_per_hour"]), fmt(b["bugs_per_hour"])),
        ("UI defects", fmt(a["ui_defects_found"]), fmt(b["ui_defects_found"])),
        ("QA escapes", fmt(a["qa_escapes"]), fmt(b["qa_escapes"])),
        ("false positives", fmt(a["false_positives"]), fmt(b["false_positives"])),
        ("median coverage", fmt(a["median_coverage_pct"], "%"), fmt(b["median_coverage_pct"], "%")),
        ("GREEN / RED / BLOCKED", f'{fmt(a["green_rate"], "%")} / {fmt(a["red_rate"], "%")} / {fmt(a["blocked_rate"], "%")}',
         f'{fmt(b["green_rate"], "%")} / {fmt(b["red_rate"], "%")} / {fmt(b["blocked_rate"], "%")}'),
        ("human interrupt rate", fmt(a["human_interrupt_rate"], "%"), fmt(b["human_interrupt_rate"], "%")),
    ]
    w0 = max(len(r[0]) for r in rows)
    w1 = max(len(r[1]) for r in rows + [("", "autogate", "")])
    head = f'precheck A/B  surface={out["surface"]} kind={out["kind"]}\n{"":<{w0}}  {"autogate":<{w1}}  wb-ai-check'
    return head + "\n" + "\n".join(f"{r[0]:<{w0}}  {r[1]:<{w1}}  {r[2]}" for r in rows)


DEFAULT_ROLES_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "skills", "pipeline", "references", "roles.json",
)
DEFAULT_PROVIDERS_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "skills", "pipeline", "references", "providers.json",
)
PROVIDER_ALIASES = {
    "agy": "antigravity",
    "gemini": "antigravity",
    "openai": "codex",
}
ROLE_ALIASES = {
    "senior_auto": "senior",
    "greptile_reviewer": "greptile",
    "plan_re_check": "plan_recheck",
    "implementer_fix_round": "implementer_fix",
}


def load_providers():
    if os.path.exists(DEFAULT_PROVIDERS_PATH):
        with open(DEFAULT_PROVIDERS_PATH) as f:
            raw = json.load(f)
            if isinstance(raw, dict) and isinstance(raw.get("providers"), dict):
                return raw
    return {"default": "claude", "providers": {"claude": {"label": "Claude", "agent": "claude", "roles": {}}}}


def normalize_provider_name(name):
    if name is None:
        return ""
    key = re.sub(r"[^a-z0-9]+", "", str(name).strip().lower())
    return PROVIDER_ALIASES.get(key, key)


def validate_provider_name(name):
    key = normalize_provider_name(name)
    catalog = load_providers()
    if key not in catalog["providers"]:
        supported = ", ".join(sorted(catalog["providers"]))
        print(f"refused: unknown provider {name!r} (supported: {supported})", file=sys.stderr)
        sys.exit(3)
    return key


def provider_file_path():
    return os.path.join(ROOT, "provider.json")


def get_active_provider():
    catalog = load_providers()
    default_p = catalog.get("default") or "claude"
    path = provider_file_path()
    if os.path.exists(path):
        try:
            with open(path) as f:
                raw = json.load(f)
            if isinstance(raw, dict):
                val = normalize_provider_name(raw.get("provider"))
                if val in catalog["providers"]:
                    return val, "config", raw.get("updated")
        except (OSError, ValueError) as exc:
            print(f"refused: bad provider.json ({exc})", file=sys.stderr)
            sys.exit(3)
    return default_p, "default", None


def set_active_provider(name):
    key = validate_provider_name(name)
    updated = now()
    payload = {"provider": key, "updated": updated}
    write_json(provider_file_path(), payload)
    return payload


def normalize_role_name(name):
    key = re.sub(r"[^a-z0-9]+", "_", str(name or "").strip().lower()).strip("_")
    return ROLE_ALIASES.get(key, key)


def load_roles(provider=None):
    catalog = load_providers()
    if provider:
        active_provider = validate_provider_name(provider)
    else:
        active_provider, _, _ = get_active_provider()
    prov_cfg = catalog["providers"].get(active_provider, {})
    prov_agent = prov_cfg.get("agent") or active_provider
    prov_roles = prov_cfg.get("roles") if isinstance(prov_cfg.get("roles"), dict) else {}

    defaults = {}
    if os.path.exists(DEFAULT_ROLES_PATH):
        with open(DEFAULT_ROLES_PATH) as f:
            raw = json.load(f)
            if isinstance(raw, dict):
                defaults = raw

    overrides = {}
    override_path = os.path.join(ROOT, "roles.json")
    if os.path.exists(override_path):
        try:
            with open(override_path) as f:
                raw = json.load(f)
                if isinstance(raw, dict):
                    overrides = raw
        except (OSError, ValueError) as exc:
            print(f"refused: bad roles.json ({exc})", file=sys.stderr)
            sys.exit(3)

    merged = {}
    all_keys = list(dict.fromkeys(list(defaults.keys()) + list(prov_roles.keys())))
    for k in all_keys:
        base = dict(defaults.get(k, {})) if isinstance(defaults.get(k), dict) else {}
        pentry = prov_roles.get(k) if isinstance(prov_roles.get(k), dict) else None
        if pentry is not None:
            entry = dict(pentry)
            entry["agent"] = pentry.get("agent") or prov_agent
            if base.get("keep_open") and "keep_open" not in entry:
                entry["keep_open"] = True
        else:
            entry = dict(base)
            entry["agent"] = prov_agent
            if active_provider != "claude" and prov_cfg.get("default_model"):
                entry["model"] = prov_cfg["default_model"]
                entry.setdefault("effort", prov_cfg.get("default_effort", "medium"))
        entry["role"] = k
        entry["provider"] = active_provider
        entry["source"] = "default" if active_provider == "claude" else f"provider:{active_provider}"
        merged[k] = entry

    for k, v in overrides.items():
        if not isinstance(v, dict):
            continue
        nk = normalize_role_name(k)
        # Per-role overrides without an explicit agent only apply to the default claude
        # provider so switching global provider to codex/antigravity doesn't leak claude models.
        if not v.get("agent") and active_provider != "claude" and nk in merged:
            continue
        base = dict(merged.get(nk, {}))
        base.update(v)
        base["role"] = nk
        base["source"] = "override"
        merged[nk] = base
    return merged


def role_flags(cfg):
    parts = []
    if cfg.get("agent"):
        parts.extend(["--agent", str(cfg["agent"])])
    if cfg.get("model"):
        parts.extend(["--model", str(cfg["model"])])
    if cfg.get("effort"):
        parts.extend(["--effort", str(cfg["effort"])])
    if cfg.get("keep_open"):
        parts.append("--keep-open")
    return " ".join(parts)


def cmd_provider(a):
    catalog = load_providers()
    if a.action == "list":
        active, _, _ = get_active_provider()
        out = {}
        for k, v in catalog["providers"].items():
            out[k] = {
                "id": k,
                "label": v.get("label", k),
                "agent": v.get("agent", k),
                "default_model": v.get("default_model", ""),
                "active": k == active,
            }
        if a.as_json:
            print(json.dumps({"provider": active, "providers": out}, indent=2, sort_keys=True))
        else:
            for k in sorted(out):
                p = out[k]
                mark = "*" if p["active"] else " "
                print(f"{mark} {k}\t{p['label']}\tmodel={p['default_model']}")
        return
    if a.action == "get":
        active, source, updated = get_active_provider()
        if a.as_json:
            print(json.dumps({
                "provider": active,
                "source": source,
                "updated": updated,
                "providers": sorted(catalog["providers"].keys()),
            }, indent=2))
        else:
            print(active)
        return
    if a.action == "set":
        res = set_active_provider(a.name)
        if a.as_json:
            print(json.dumps(res, indent=2))
        else:
            print(res["provider"])
        return


def cmd_role(a):
    provider = getattr(a, "provider", None)
    if not provider and getattr(a, "mission", None):
        slug, mid = a.mission
        try:
            mdata = load(slug, mid)
            mp = normalize_provider_name(mdata.get("provider"))
            if mp:
                provider = mp
        except SystemExit:
            pass
    roles = load_roles(provider=provider)
    if a.action == "list":
        if a.as_json:
            print(json.dumps(roles, indent=2, sort_keys=True))
        else:
            for k in sorted(roles):
                cfg = roles[k]
                print(f"{k}\t{role_flags(cfg)}\t({cfg.get('source', 'default')})")
        return
    key = normalize_role_name(a.name)
    cfg = roles.get(key)
    if not cfg:
        print(f"refused: unknown role {a.name}", file=sys.stderr)
        sys.exit(3)
    if a.as_json:
        out = dict(cfg)
        out["flags"] = role_flags(cfg)
        print(json.dumps(out, indent=2))
    else:
        print(role_flags(cfg))


def proposal_path(pid):
    return os.path.join(ROOT, PROPOSALS, f"{pid}.json")


def cmd_proposal(a):
    if a.action == "add":
        stamp = datetime.datetime.now().strftime("%Y%m%dT%H%M%S")
        pid = f"{stamp}-{secrets.token_hex(2)}"
        p = {"id": pid, "created": now(), "updated": now(), "title": a.title, "why": a.why,
             "evidence": a.evidence or [], "target": a.target or None, "diff_path": a.diff or None,
             "draft_eval_path": a.draft_eval or None,
             "status": "needs_review", "decision": None, "dispatch": None}
        write_item(proposal_path(pid), p)
        print(pid)
    elif a.action == "decide":
        path = proposal_path(a.pid) if safe_part(a.pid) else None
        if not path or not os.path.exists(path):
            print(f"refused: no proposal {a.pid}", file=sys.stderr)
            sys.exit(3)
        lock = lock_item(path)  # same <id>.lock as inbox/lib/health.mjs decideProposal
        if lock is None:
            print(f"refused: proposal {a.pid} is locked", file=sys.stderr)
            sys.exit(4)
        try:
            try:
                with open(path) as f:
                    p = json.load(f)
            except (OSError, ValueError):
                p = None
            if not isinstance(p, dict):
                print(f"refused: no proposal {a.pid}", file=sys.stderr)
                sys.exit(3)
            if p.get("status") != "needs_review":
                print(f"refused: proposal {a.pid} is {p.get('status')}", file=sys.stderr)
                sys.exit(4)
            p["status"], p["updated"] = a.decision, now()
            p["decision"] = {"at": now(), "note": a.note or None}
            write_item(path, p)
        finally:
            try:
                os.remove(lock)
            except OSError:
                pass
        print(p["status"])
    else:
        d = os.path.join(ROOT, PROPOSALS)
        for name in sorted(os.listdir(d)) if os.path.isdir(d) else []:
            if name.endswith(".json"):
                try:
                    with open(os.path.join(d, name)) as f:
                        print(json.dumps(json.load(f)))
                except (OSError, ValueError):
                    continue



# ---------- epics (design docs/superpowers/specs/2026-12-10-epic-missions-design.md) ----------
# ROOT/epics/<slug>/<epic id>.json. The coordinator reads only exit codes and printed lines.
PLANNING = ("read", "validate", "scope", "spec", "plan")  # a child at one of these has no plan yet


def epic_path(slug, eid):
    return os.path.join(ROOT, EPICS, slug, f"{eid}.json")


def load_epic(slug, eid):
    try:
        with open(epic_path(slug, eid)) as f:
            return json.load(f)
    except FileNotFoundError:
        sys.exit(f"no epic: {epic_path(slug, eid)}")


def save_epic(slug, eid, data):
    data["updated"] = now()
    write_json(epic_path(slug, eid), data)


def kid_of(slug, mid):
    """The child's mission, or None when its file is missing or bad."""
    try:
        return load(slug, mid)
    except (OSError, ValueError):
        return None


def is_merged(m):
    """A wait is met by a merge: the merged field, or a mission still at the merged stage (joined late)."""
    return bool(m) and (m.get("merged") is True or m.get("stage") == "merged")


def wait_is_met(slug, child, awaited):
    """A merge meets a wait. With the switch `stack` of the child, also a mission that passed all its gates."""
    if is_merged(awaited) or not awaited or not flow_on(child, "stack"):
        return is_merged(awaited)
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # python3 -I drops the script folder
    import stack
    return bool(stack.proved(slug, awaited))


def open_epics():
    base = os.path.join(ROOT, EPICS)
    for s in sorted(os.listdir(base)) if os.path.isdir(base) else []:
        d = os.path.join(base, s)
        if not os.path.isdir(d):
            continue
        for name in sorted(os.listdir(d)):
            if not name.endswith(".json"):
                continue
            try:
                with open(os.path.join(d, name)) as f:
                    e = json.load(f)
            except (OSError, ValueError):
                continue
            if isinstance(e, dict) and e.get("status") not in ("done", "aborted"):
                yield s, e


def epic_fail(text):
    print(text, file=sys.stderr)
    sys.exit(3)


def order_waits(epic, kids, raw):
    """Check an order.json object; return {child: [waits]} or exit 3 with one reason line."""
    children = epic["children"]
    closed = {c for c in children if (kids.get(c) or {}).get("stage") in TERMINAL}
    if not isinstance(raw, dict):
        epic_fail("order: not an object")
    unknown = sorted(k for k in raw if k not in children)
    if unknown:
        epic_fail(f"order: unknown child {', '.join(unknown)}")
    missing = [c for c in children if c not in raw and c not in closed]
    if missing:
        epic_fail(f"order: missing child {', '.join(missing)}")
    waits = {}
    for c in children:
        if c in closed:
            # a child closed while the order ran: no waits from it, and waits on it are dropped below
            continue
        entry = raw[c]
        w = entry.get("waits_for") if isinstance(entry, dict) else None
        if not isinstance(w, list) or not all(isinstance(x, str) for x in w):
            epic_fail(f"order: {c}: waits_for is not a list of ids")
        w = list(dict.fromkeys(w))
        for x in w:
            if x == c:
                epic_fail(f"order: {c}: self wait")
            if x not in children:
                epic_fail(f"order: {c}: unknown wait {x}")
        dropped = [x for x in w if x in closed and not is_merged(kids.get(x))]
        for x in dropped:
            print(f"order: {c}: dropped wait on closed {x}", file=sys.stderr)
        w = [x for x in w if x not in dropped]
        m = kids.get(c)
        if w and m is None:
            epic_fail(f"order: {c}: no mission file")
        if w and m["stage"] != "queue":
            if m["stage"] in TERMINAL:
                epic_fail(f"order: {c}: is {m['stage']}, cannot wait")
            if m["stage"] in PLANNING:
                epic_fail(f"order: {c}: not planned yet, cannot wait")
            epic_fail(f"order: {c}: already running ({m['stage']}), cannot wait")
        waits[c] = w
    # loop check: depth-first over the waits
    state = {}

    def visit(n, path):
        if state.get(n) == 1:
            epic_fail(f"order: loop {' -> '.join(path + [n])}")
        if state.get(n) == 2:
            return
        state[n] = 1
        for x in waits.get(n, []):
            visit(x, path + [n])
        state[n] = 2

    for c in children:
        visit(c, [])
    return waits


def serial_waits(epic, kids):
    """Each open child waits for the one before it, in children order. Running (joined) children never wait."""
    waits, prev = {}, None
    for c in epic["children"]:
        m = kids.get(c)
        if m is None or m.get("stage") == "aborted":
            continue
        waits[c] = [prev] if prev and m.get("stage") == "queue" else []
        prev = c
    return waits


CHUNK_ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")
MAX_CHUNK_TICKETS = 4


def _alloc_chunk_id(slug, base_id, used):
    """Return base_id if free in mission files and `used`, else base_id-r2, -r3, ..."""
    cand = base_id
    n = 2
    while cand in used or os.path.exists(path_of(slug, cand)):
        cand = f"{base_id}-r{n}"
        n += 1
    used.add(cand)
    return cand


def parse_chunks_spec(epic, slug, raw):
    """Validate chunks.json against epic.chunks.kept_tickets. Exit 3 on any violation."""
    if not isinstance(raw, dict):
        epic_fail("chunks: not an object")
    items_raw = raw.get("chunks")
    if not isinstance(items_raw, list) or not items_raw:
        epic_fail("chunks: missing or empty chunks list")
    kept = (epic.get("chunks") or {}).get("kept_tickets") or []
    joined = (epic.get("chunks") or {}).get("joined") or []
    kept_map = {t.upper(): t for t in kept}
    tie_idx = {t.upper(): i for i, t in enumerate(kept)}
    seen_tickets = set()
    seen_raw_ids = set()
    used_ids = set(joined)
    parsed = []
    for idx, entry in enumerate(items_raw):
        if not isinstance(entry, dict):
            epic_fail(f"chunks: item {idx} is not an object")
        cid = str(entry.get("id") or "").strip().lower()
        title = str(entry.get("title") or "").strip()
        why = str(entry.get("why") or "").strip()
        tlist = entry.get("tickets")
        if not cid or not CHUNK_ID_RE.match(cid):
            epic_fail(f"chunks: invalid id {cid!r}")
        if cid in seen_raw_ids:
            epic_fail(f"chunks: duplicate id {cid}")
        seen_raw_ids.add(cid)
        if not title:
            epic_fail(f"chunks: {cid}: missing title")
        if not isinstance(tlist, list) or not tlist or not all(isinstance(t, str) and t.strip() for t in tlist):
            epic_fail(f"chunks: {cid}: tickets must be a non-empty list of strings")
        if len(tlist) > MAX_CHUNK_TICKETS:
            epic_fail(f"chunks: {cid}: {len(tlist)} tickets exceeds max {MAX_CHUNK_TICKETS}")
        norm_tickets = []
        for t in tlist:
            key = t.strip().upper()
            if key not in kept_map:
                epic_fail(f"chunks: {cid}: unknown ticket {t.strip()}")
            if key in seen_tickets:
                epic_fail(f"chunks: duplicate ticket {kept_map[key]}")
            seen_tickets.add(key)
            norm_tickets.append(kept_map[key])
        norm_tickets.sort(key=lambda t: tie_idx[t.upper()])
        alloc_id = _alloc_chunk_id(slug, cid, used_ids)
        parsed.append({
            "id": alloc_id,
            "title": title,
            "tickets": norm_tickets,
            "why": why,
            "_tie": min(tie_idx[t.upper()] for t in norm_tickets),
        })
    missing = [t for t in kept if t.upper() not in seen_tickets]
    if missing:
        epic_fail(f"chunks: missing tickets {', '.join(missing)}")
    parsed.sort(key=lambda x: x["_tie"])
    for x in parsed:
        x.pop("_tie", None)
    return parsed


def solo_chunks(epic, slug):
    """Fallback: 1-ticket chunk per kept ticket in tie-break order."""
    kept = (epic.get("chunks") or {}).get("kept_tickets") or []
    joined = (epic.get("chunks") or {}).get("joined") or []
    used_ids = set(joined)
    out = []
    for t in kept:
        cid = _alloc_chunk_id(slug, t.lower(), used_ids)
        out.append({"id": cid, "title": t, "tickets": [t], "why": "solo fallback"})
    return out


def cmd_epic(a):
    act = a.action
    if act == "new":
        if os.path.exists(epic_path(a.slug, a.eid)):
            sys.exit(f"exists: {epic_path(a.slug, a.eid)}")
        raw_children = getattr(a, "children", None) or ""
        raw_kept = getattr(a, "kept_tickets", None) or ""
        raw_joined = getattr(a, "joined", None) or ""
        children = [c.strip() for c in raw_children.split(",") if c.strip()]
        kept = parse_tickets_arg(None, raw_kept) if raw_kept else []
        joined = [c.strip() for c in raw_joined.split(",") if c.strip()]
        if children:
            status = "planning"
        elif kept:
            status = "chunking"
        else:
            sys.exit("no children")
        flow = {"flow": chosen_flow({}, a.flow)} if a.flow else {}  # each child gets it at `new --epic`
        data = {
            "id": a.eid, "ticket": a.ticket or "", "title": a.title or "", "repo": a.repo or "",
            "repo_slug": a.slug, "base_branch": a.base_branch or "", "run_id": a.run_id,
            "children": children, "status": status,
            "autopilot": bool(getattr(a, "autopilot", False)), **flow,
            "advisor": {"terminal": "", "dispatches": [], "settled": [], "queue": []},
            "chunks": {
                "json_path": "", "dispatches": [], "settled": [], "retry": 0, "applied_at": "",
                "count": 0, "ticket_count": len(kept), "kept_tickets": kept, "joined": joined, "items": [],
            },
            "order": {"path": "", "json_path": "", "dispatches": [], "settled": [], "waits": 0, "applied_at": ""},
            "created": now(), "updated": "", "events": [{"at": now(), "text": "epic created"}],
        }
        save_epic(a.slug, a.eid, data)
        print(epic_path(a.slug, a.eid))
    elif act == "set":
        data = load_epic(a.slug, a.eid)
        for pair in a.pairs:
            if "+=" in pair:
                key, raw = pair.split("+=", 1)
                node, last = walk(data, key)
                node.setdefault(last, [])
                raw_list = key in ("chunks.dispatches", "chunks.settled", "order.dispatches", "order.settled", "advisor.dispatches", "advisor.settled")  # Orca ids: keep as given
                node[last].append({"at": now(), "text": raw} if key == "events" else raw if raw_list else parse_value(raw))
            elif "=" in pair:
                key, raw = pair.split("=", 1)
                node, last = walk(data, key)
                node[last] = parse_value(raw)
            else:
                sys.exit(f"bad pair: {pair}")
        save_epic(a.slug, a.eid, data)
        print(f'{data["id"]} status={data["status"]}')
    elif act == "show":
        print(json.dumps(load_epic(a.slug, a.eid), indent=2))
    elif act == "path":
        print(epic_path(a.slug, a.eid))
    elif act == "list":
        base = os.path.join(ROOT, EPICS)
        for s in sorted(os.listdir(base)) if os.path.isdir(base) else []:
            d = os.path.join(base, s)
            if not os.path.isdir(d):
                continue
            for name in sorted(os.listdir(d)):
                if not name.endswith(".json"):
                    continue
                try:
                    with open(os.path.join(d, name)) as f:
                        e = json.load(f)
                except (OSError, ValueError):
                    continue
                if e.get("status") in ("done", "aborted") and not a.all:
                    continue
                print(f'{s}/{e.get("id")}  status={e.get("status")}  children={len(e.get("children") or [])}')
    elif act == "status":
        epic = load_epic(a.slug, a.eid)
        if epic.get("status") == "chunking":
            print("chunking")
            return
        waiting = closed = merged = 0
        missing = []
        for c in epic["children"]:
            m = kid_of(a.slug, c)
            if m is None:
                missing.append(c)
            elif m.get("stage") in PLANNING:
                waiting += 1
            elif m.get("stage") in TERMINAL:
                closed += 1
                merged += 1 if m.get("merged") is True else 0
        if missing:
            print(f"missing {','.join(missing)}")  # intake stopped before these missions existed
        elif closed == len(epic["children"]):
            print(f"all-closed merged={merged}")  # every child done or aborted: the epic can end
        else:
            print("all-planned" if waiting == 0 else f"waiting {waiting}")
    elif act == "apply-chunks":
        epic = load_epic(a.slug, a.eid)
        if epic.get("status") in ("planning", "ordering", "building", "done", "aborted"):
            # idempotent on restart: already chunked
            print(json.dumps({"chunks": (epic.get("chunks") or {}).get("items") or []}))
            return
        if a.solo:
            items = solo_chunks(epic, a.slug)
        elif a.chunks:
            try:
                with open(a.chunks) as f:
                    raw = json.load(f)
            except (OSError, ValueError) as e:
                epic_fail(f"chunks: cannot read {a.chunks}: {e}")
            items = parse_chunks_spec(epic, a.slug, raw)
        else:
            print("apply-chunks needs <chunks.json> or --solo", file=sys.stderr)
            sys.exit(2)
        ch = epic.setdefault("chunks", {})
        joined = ch.get("joined") or []
        epic["children"] = [x["id"] for x in items] + [j for j in joined if j not in {x["id"] for x in items}]
        ch["items"] = items
        ch["count"] = len(items)
        ch["ticket_count"] = sum(len(x["tickets"]) for x in items)
        ch["applied_at"] = now()
        ch["json_path"] = "" if a.solo else os.path.abspath(a.chunks)
        epic["status"] = "planning"
        epic["events"].append({
            "at": now(),
            "text": f"chunked {ch['ticket_count']} tickets into {ch['count']} missions{' (solo)' if a.solo else ''}",
        })
        save_epic(a.slug, a.eid, epic)
        print(json.dumps({"chunks": items}))
    elif act == "regroup":
        epic = load_epic(a.slug, a.eid)
        st = epic.get("status") or ""
        if st in ("done", "aborted", "chunking"):
            epic_fail(f"regroup: epic is {st}")
        pre_build = set(PLANNING) | {"queue"}
        replace_ids = []
        regroup_tickets = []
        seen_t = set()
        keep_joined = []
        for c in epic.get("children") or []:
            m = kid_of(a.slug, c)
            if m is None or m.get("stage") in pre_build:
                replace_ids.append(c)
                ts = mission_tickets(m) if m is not None else [c.upper()]
                for t in ts:
                    k = t.upper()
                    if k not in seen_t:
                        seen_t.add(k)
                        regroup_tickets.append(t)
            elif m.get("stage") == "aborted":
                continue
            else:
                keep_joined.append(c)
        if len(regroup_tickets) < 2:
            epic_fail(f"regroup: need at least 2 pre-build tickets (found {len(regroup_tickets)})")
        epic["children"] = []
        epic["status"] = "chunking"
        old_ch = epic.get("chunks") or {}
        epic["chunks"] = {
            "json_path": "",
            "dispatches": list(old_ch.get("dispatches") or []),
            "settled": list(old_ch.get("settled") or []),
            "retry": 0,
            "applied_at": "",
            "count": 0,
            "ticket_count": len(regroup_tickets),
            "kept_tickets": regroup_tickets,
            "joined": keep_joined,
            "items": [],
        }
        old_ord = epic.get("order") or {}
        epic["order"] = {
            "path": "",
            "json_path": "",
            "dispatches": list(old_ord.get("dispatches") or []),
            "settled": list(old_ord.get("settled") or []),
            "waits": 0,
            "applied_at": "",
        }
        epic["events"].append({
            "at": now(),
            "text": f"regrouping {len(regroup_tickets)} pre-build tickets from {len(replace_ids)} missions into chunks",
        })
        save_epic(a.slug, a.eid, epic)
        print(json.dumps({"replace_ids": replace_ids, "kept_tickets": regroup_tickets, "joined": keep_joined}))
    elif act == "apply-order":
        epic = load_epic(a.slug, a.eid)
        if epic.get("status") in ("building", "done", "aborted"):
            # run again after a restart: the order is already applied; never move a released child
            print(f'{epic["order"].get("waits", 0)} waits')
            return
        kids = {c: kid_of(a.slug, c) for c in epic["children"]}
        if a.serial:
            waits = serial_waits(epic, kids)
        elif a.order:
            try:
                with open(a.order) as f:
                    raw = json.load(f)
            except (OSError, ValueError) as e:
                epic_fail(f"order: cannot read {a.order}: {e}")
            waits = order_waits(epic, kids, raw)
        else:
            print("apply-order needs <order.json> or --serial", file=sys.stderr)
            sys.exit(2)
        n = 0
        for c, w in waits.items():
            m = kids.get(c)
            if m is None or m.get("stage") in TERMINAL:
                continue
            m["waits_for"] = w
            n += len(w)
            save(a.slug, c, m)
        epic["status"] = "building"
        epic["order"]["waits"] = n
        epic["order"]["applied_at"] = now()
        epic["order"]["json_path"] = "" if a.serial else os.path.abspath(a.order)
        epic["events"].append({"at": now(), "text": f"order applied{' (serial)' if a.serial else ''}: {n} waits"})
        save_epic(a.slug, a.eid, epic)
        print(f"{n} waits")
    elif act == "ready":
        epic = load_epic(a.slug, a.eid)
        if epic.get("status") != "building":
            return
        for c in epic["children"]:
            m = kid_of(a.slug, c)
            if not m or m.get("stage") != "queue" or (m.get("stages", {}).get("queue") or {}).get("status") != "active":
                continue
            # the owner changed an early choice: the spec and the plan are not ready until that planner is settled
            planner = m.get("choices_planner")
            if m.get("choices_pending") or (planner and planner not in (m.get("settled") or [])):
                continue
            if all(wait_is_met(a.slug, m, kid_of(a.slug, w)) for w in m.get("waits_for") or []):
                print(c)
    elif act == "stacked":
        for c in load_epic(a.slug, a.eid)["children"]:
            m = kid_of(a.slug, c)
            if m and m.get("stack") and m.get("stage") not in TERMINAL:
                print(c)
    elif act == "blocked":
        epic = load_epic(a.slug, a.eid)
        for c in epic["children"]:
            m = kid_of(a.slug, c)
            if not m or m.get("stage") != "queue":
                continue  # only a child still waiting can be stuck; a released one already builds
            for w in m.get("waits_for") or []:
                t = kid_of(a.slug, w)
                if t is None:
                    print(f"{c} {w} missing")
                elif is_merged(t):
                    continue
                elif t.get("stage") in TERMINAL:
                    print(f"{c} {w} {t['stage']}")
                elif t.get("pr_closed") is True:
                    print(f"{c} {w} pr-closed")


def main():
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="cmd", required=True)
    n = sub.add_parser("new"); n.add_argument("slug"); n.add_argument("id")
    n.add_argument("--ticket"); n.add_argument("--tickets"); n.add_argument("--title"); n.add_argument("--repo"); n.add_argument("--base-branch")
    n.add_argument("--run-id", required=True); n.add_argument("--kind", choices=["bug", "feature"]); n.add_argument("--epic")
    n.add_argument("--risk-tier", dest="risk_tier", choices=["fast", "full"], default="full")
    n.add_argument("--autopilot", action="store_true")
    n.add_argument("--provider")
    n.add_argument("--flow", action="append", metavar="NAME=on|off")
    n.set_defaults(fn=cmd_new)
    fo = sub.add_parser("flow"); fos = fo.add_subparsers(dest="action", required=True)
    fos.add_parser("list")
    fost = fos.add_parser("set"); fost.add_argument("name"); fost.add_argument("value")
    fo.set_defaults(fn=cmd_flow)
    dt = sub.add_parser("drop-ticket"); dt.add_argument("slug"); dt.add_argument("id"); dt.add_argument("ticket"); dt.add_argument("--reason")
    dt.set_defaults(fn=cmd_drop_ticket)
    s = sub.add_parser("set"); s.add_argument("slug"); s.add_argument("id"); s.add_argument("pairs", nargs="+")
    s.set_defaults(fn=cmd_set)
    ab = sub.add_parser("abort"); ab.add_argument("slug"); ab.add_argument("id"); ab.add_argument("--reason")
    ab.set_defaults(fn=cmd_abort)
    dn = sub.add_parser("done"); dn.add_argument("slug"); dn.add_argument("id"); dn.add_argument("--reason")
    dn.set_defaults(fn=cmd_done)
    for name, fn in (("show", cmd_show), ("path", cmd_path)):
        c = sub.add_parser(name); c.add_argument("slug"); c.add_argument("id"); c.set_defaults(fn=fn)
    ct = sub.add_parser("count"); ct.add_argument("slug"); ct.add_argument("id"); ct.add_argument("name"); ct.set_defaults(fn=cmd_count)
    l = sub.add_parser("list"); l.add_argument("slug", nargs="?"); l.add_argument("--all", action="store_true"); l.set_defaults(fn=cmd_list)
    r = sub.add_parser("run"); r.add_argument("--set", dest="set_id"); r.add_argument("--terminal", dest="terminal"); r.set_defaults(fn=cmd_run)
    o = sub.add_parser("owner"); o.add_argument("dispatch"); o.set_defaults(fn=cmd_owner)
    h = sub.add_parser("handled"); hs = h.add_subparsers(dest="action", required=True)
    hst = hs.add_parser("start"); hst.add_argument("msg"); hst.add_argument("--seq"); hst.add_argument("--type", required=True)
    hst.add_argument("--from", dest="from_"); hst.add_argument("--kind", choices=["outside", "mission"]); hst.add_argument("--summary")
    han = hs.add_parser("answer"); han.add_argument("msg"); han.add_argument("--summary")
    hg = hs.add_parser("get"); hg.add_argument("msg"); hg.add_argument("--seq", type=int); hs.add_parser("open")
    h.set_defaults(fn=cmd_handled)
    sc = sub.add_parser("scan"); ss = sc.add_subparsers(dest="action", required=True)
    ss.add_parser("seed").add_argument("--run", required=True); ss.add_parser("floor")
    sp = ss.add_parser("pending"); sp.add_argument("--run", required=True); sp.add_argument("--limit", type=int, required=True)
    sa = ss.add_parser("advance"); sa.add_argument("--run", required=True); sa.add_argument("--limit", type=int, required=True)
    sc.set_defaults(fn=cmd_scan)
    nt = sub.add_parser("notice"); ns = nt.add_subparsers(dest="action", required=True)
    na = ns.add_parser("add"); na.add_argument("--kind", required=True); na.add_argument("--line", required=True); na.add_argument("--mission")
    ns.add_parser("list").add_argument("--all", action="store_true")
    nc = ns.add_parser("clear"); nc.add_argument("id", nargs="?"); nc.add_argument("--all", action="store_true")
    nt.set_defaults(fn=cmd_notice)
    no = sub.add_parser("note"); nos = no.add_subparsers(dest="action", required=True)
    nos.add_parser("add").add_argument("text"); nos.add_parser("show").add_argument("--all", action="store_true")
    no.set_defaults(fn=cmd_note)
    ru = sub.add_parser("rule"); rus = ru.add_subparsers(dest="action", required=True)
    rua = rus.add_parser("add"); rua.add_argument("text"); rua.add_argument("--kind", choices=RULE_KINDS, default="process")
    rul = rus.add_parser("list"); rul.add_argument("--all", action="store_true"); rul.add_argument("--json", action="store_true")
    rue = rus.add_parser("end"); rue.add_argument("id"); rue.add_argument("--reason")
    ru.set_defaults(fn=cmd_rule)
    hb = sub.add_parser("heartbeat"); hb.add_argument("--terminal", required=True); hb.set_defaults(fn=cmd_heartbeat)
    fl = sub.add_parser("file"); fs = fl.add_subparsers(dest="action", required=True)
    fw = fs.add_parser("write"); fw.add_argument("slug"); fw.add_argument("id"); fw.add_argument("name")
    fa = fs.add_parser("append"); fa.add_argument("slug"); fa.add_argument("id"); fa.add_argument("name")
    fd = fs.add_parser("dir"); fd.add_argument("slug"); fd.add_argument("id")
    fl.set_defaults(fn=cmd_file)
    es = sub.add_parser("escalate"); es.add_argument("slug", nargs="?"); es.add_argument("id", nargs="?")
    es.add_argument("--general", action="store_true"); es.add_argument("--title")
    es.add_argument("--station", choices=STATIONS); es.add_argument("--question", required=True)
    es.add_argument("--option", action="append"); es.add_argument("--option-json", action="append")
    es.add_argument("--recommendation"); es.add_argument("--detail")
    es.add_argument("--msg-id"); es.add_argument("--from-handle")
    es.add_argument("--choices")  # early_choices: the file that `mission_ops.py choices` wrote
    es.add_argument("--resolved-by"); es.add_argument("--decision")
    es.add_argument("--confidence", choices=["high", "medium", "low"]); es.set_defaults(fn=cmd_escalate)
    ec = sub.add_parser("escalate-close"); ec.add_argument("slug", nargs="?"); ec.add_argument("id", nargs="?")
    ec.add_argument("--general", action="store_true"); ec.add_argument("--reason")
    ec.add_argument("--item"); ec.set_defaults(fn=cmd_escalate_close)
    ro = sub.add_parser("pr-reopened"); ro.add_argument("slug"); ro.add_argument("id"); ro.set_defaults(fn=cmd_pr_reopened)
    ch = sub.add_parser("chat"); chs = ch.add_subparsers(dest="action", required=True)
    for cname in ("post", "reply"):
        cp = chs.add_parser(cname)
        cp.add_argument("--role", default="agent", choices=["agent", "user"])
        cp.add_argument("--text"); cp.add_argument("--file"); cp.add_argument("--stdin", action="store_true")
    csh = chs.add_parser("show"); csh.add_argument("--limit", type=int)
    ch.set_defaults(fn=cmd_chat)
    er = sub.add_parser("escalate-reply"); er.add_argument("item")
    er.add_argument("--role", default="agent", choices=["agent", "user"])
    er.add_argument("--text"); er.add_argument("--file"); er.add_argument("--stdin", action="store_true")
    er.set_defaults(fn=cmd_escalate_reply)
    mr = sub.add_parser("mission-reply"); mr.add_argument("slug"); mr.add_argument("id")
    mr.add_argument("--role", default="agent", choices=["agent", "user"])
    mr.add_argument("--mode", choices=["ask", "instruct"])
    mr.add_argument("--text"); mr.add_argument("--file"); mr.add_argument("--stdin", action="store_true")
    mr.set_defaults(fn=cmd_mission_reply)
    ln = sub.add_parser("lane"); ln.add_argument("slug"); ln.add_argument("id"); ln.add_argument("action", choices=["start", "end"])
    ln.add_argument("--role"); ln.add_argument("--name"); ln.add_argument("--dispatch")
    ln.add_argument("--outcome", choices=["succeeded", "failed"]); ln.set_defaults(fn=cmd_lane)
    mt = sub.add_parser("metrics"); ms_ = mt.add_subparsers(dest="action", required=True)
    mad = ms_.add_parser("add"); mad.add_argument("slug"); mad.add_argument("id")
    mad.add_argument("--merged-at", required=True); mad.add_argument("--merge-sha", required=True); mad.add_argument("--pr-created-at")
    mse = ms_.add_parser("set"); mse.add_argument("line"); mse.add_argument("pairs", nargs="+")
    ms_.add_parser("list")
    mpc = ms_.add_parser("precheck-compare"); mpc.add_argument("--surface", default="all", choices=["all"] + PRECHECK_SURFACES)
    mpc.add_argument("--kind", default="all", choices=["all", "bug", "feature"]); mpc.add_argument("--json", action="store_true")
    mt.set_defaults(fn=cmd_metrics)
    pk = sub.add_parser("precheck-pick"); pk.add_argument("slug"); pk.add_argument("id")
    pk.add_argument("--method", choices=PRECHECK_METHODS); pk.set_defaults(fn=cmd_precheck_pick)
    pm = sub.add_parser("precheck-metrics"); pm.add_argument("slug"); pm.add_argument("id")
    pm.add_argument("--from", dest="src", required=True); pm.add_argument("--duration-sec", type=float)
    pm.add_argument("--surface", choices=PRECHECK_SURFACES); pm.add_argument("--kind", choices=["bug", "feature"])
    pm.set_defaults(fn=cmd_precheck_metrics)
    pp = sub.add_parser("proposal"); ps = pp.add_subparsers(dest="action", required=True)
    pa = ps.add_parser("add"); pa.add_argument("--title", required=True); pa.add_argument("--why", required=True)
    pa.add_argument("--evidence", action="append"); pa.add_argument("--target"); pa.add_argument("--diff")
    pa.add_argument("--draft-eval", dest="draft_eval")
    pd = ps.add_parser("decide"); pd.add_argument("pid"); pd.add_argument("decision", choices=["approved", "rejected"]); pd.add_argument("--note")
    ps.add_parser("list")
    pp.set_defaults(fn=cmd_proposal)
    pv = sub.add_parser("provider"); pvs = pv.add_subparsers(dest="action", required=True)
    pvg = pvs.add_parser("get"); pvg.add_argument("--json", dest="as_json", action="store_true")
    pvset = pvs.add_parser("set"); pvset.add_argument("name"); pvset.add_argument("--json", dest="as_json", action="store_true")
    pvl = pvs.add_parser("list"); pvl.add_argument("--json", dest="as_json", action="store_true")
    pv.set_defaults(fn=cmd_provider)
    rl = sub.add_parser("role"); rls = rl.add_subparsers(dest="action", required=True)
    rll = rls.add_parser("list"); rll.add_argument("--provider"); rll.add_argument("--json", dest="as_json", action="store_true")
    rlg = rls.add_parser("get"); rlg.add_argument("name"); rlg.add_argument("--provider"); rlg.add_argument("--mission", nargs=2, metavar=("SLUG", "ID")); rlg.add_argument("--json", dest="as_json", action="store_true"); rlg.add_argument("--flags", action="store_true")
    rl.set_defaults(fn=cmd_role)
    ep = sub.add_parser("epic"); eps = ep.add_subparsers(dest="action", required=True)
    en = eps.add_parser("new"); en.add_argument("slug"); en.add_argument("eid"); en.add_argument("--run-id", required=True)
    en.add_argument("--ticket"); en.add_argument("--title"); en.add_argument("--repo"); en.add_argument("--base-branch")
    en.add_argument("--children"); en.add_argument("--kept-tickets"); en.add_argument("--joined"); en.add_argument("--autopilot", action="store_true")
    en.add_argument("--flow", action="append", metavar="NAME=on|off")
    es_ = eps.add_parser("set"); es_.add_argument("slug"); es_.add_argument("eid"); es_.add_argument("pairs", nargs="+")
    for name in ("show", "path", "status", "ready", "stacked", "blocked", "regroup"):
        x = eps.add_parser(name); x.add_argument("slug"); x.add_argument("eid")
    eps.add_parser("list").add_argument("--all", action="store_true")
    ec = eps.add_parser("apply-chunks"); ec.add_argument("slug"); ec.add_argument("eid"); ec.add_argument("chunks", nargs="?")
    ec.add_argument("--solo", action="store_true")
    eo = eps.add_parser("apply-order"); eo.add_argument("slug"); eo.add_argument("eid"); eo.add_argument("order", nargs="?")
    eo.add_argument("--serial", action="store_true")
    ep.set_defaults(fn=cmd_epic)
    a = p.parse_args()
    a.fn(a)


if __name__ == "__main__":
    main()
