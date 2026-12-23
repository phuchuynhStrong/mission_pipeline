#!/usr/bin/env python3
"""One wave of checks (design 2026-12-23, part 4a): review, UI check from the code, Greptile and precheck start together
on one commit, the UI/UX review follows the precheck, and the coordinator acts once, when all have ended.

First the rules (pure functions), then the commands of mission_ops.py that use them; `ops` is that module.
State: m["wave"] = {"head", "at", "open": [gates that run], "gates": {gate: {"at", "again"}},
                    "results": {gate: {"verdict", "report", "line", "text"}}, "end": "" while it runs}.
The coordinator steps are in skills/pipeline/references/wave.md.
"""
import argparse, contextlib, fcntl, hashlib, io, json, os, re, time

import check_worktree
import flow_rules
import stack
import state

ORDER = ("review", "precheck", "greptile", "ui_code", "ui_review")  # also the order of the reports in one fix request
ASKS = ("user_review", "early_choices")  # not checks: a wish of the owner that came while the wave ran
REVIEWS = {"approved": "pass", "fix": "fix", "needs_user": "needs_user", "failed": "failed"}
WORDS = {
    "review": REVIEWS, "ui_code": REVIEWS, "ui_review": REVIEWS,
    "greptile": {"greptile_ok": "pass", "needs_user": "needs_user", "none": "none", "unknown": "unknown", "failed": "failed"},
    "precheck": {"go": "pass", "retry": "retry", "stop": "stop", "skipped": "skipped", "failed": "failed"},
    **{gate: {"fix": "fix"} for gate in ASKS},
}
OWNER = ("needs_user", "stop", "failed")  # the owner decides
LIMIT_MIN = {"review": 90, "ui_code": 60, "greptile": 90, "precheck": 240, "ui_review": 90}
# the start of the lane text "<role> <name>" of each check; Greptile has a worker only after it wrote
LANES = {"review": "review ", "ui_code": "ui code", "precheck": "precheck ", "ui_review": "ui review"}


# what the runs of one branch leave in the files of the mission
RUN_FILES = ("precheck-part*.json", "precheck-joined.*", "precheck-fixes*.diff", "wave-card.md", "accepted.md", "pr-text-last.json", "pr-body-put.md")


# ---------- rules of a wave ----------
def verdict_of(gate, word):
    """The stored verdict for the first word of a worker's body, or for the word of precheck-verdict."""
    key = (word or "").strip().rstrip(":").lower()
    if key not in WORDS.get(gate, {}):
        raise ValueError(f"{gate} can not say {word!r} (words: {', '.join(WORDS.get(gate, {})) or 'none'})")
    return WORDS[gate][key]


def _with(wave, verdicts):
    results = wave.get("results") or {}
    return [g for g in ORDER + ASKS if (results.get(g) or {}).get("verdict") in verdicts]


def to_fix(wave):
    """The gates whose report goes into the one fix request."""
    return _with(wave, ("fix",) + OWNER)


def outcome(wave, head):
    """(word, gates): wait | card | fix | old | pass | ended. `head` = the newest commit of the branch."""
    if wave.get("end"):
        return "ended", []
    if wave.get("open"):
        return "wait", [g for g in ORDER if g in wave["open"]]
    for word, verdicts in (("card", OWNER), ("fix", ("fix",))):
        gates = _with(wave, verdicts)
        if gates:
            return word, gates
    return ("pass" if head == wave.get("head") else "old"), []


def seconds(iso):
    ms = state.ms_of(iso)
    return None if ms is None else ms / 1000


def late(wave, now):
    """Open gates that run longer than their limit. The UI/UX review has no start while it waits for the precheck."""
    out = []
    for g in ORDER:
        if g not in (wave.get("open") or []) or (g == "ui_review" and "precheck" in wave["open"]):
            continue
        at = seconds(((wave.get("gates") or {}).get(g) or {}).get("at"))
        if at is None or now - at > LIMIT_MIN[g] * 60:
            out.append(g)
    return out


def belongs(m, since, dispatch):
    """Did this worker start at or after `since`? Its lane says when. A worker of an earlier wave saw an older commit, and
    a worker that was replaced inside the wave has no word any more."""
    for e in m.get("events") or []:
        lane = e.get("lane") if isinstance(e, dict) else None
        if dispatch and isinstance(lane, dict) and lane.get("phase") == "start" and lane.get("dispatch") == dispatch:
            return (seconds(e.get("at")) or 0) >= (seconds(since) or 0)
    return False


def not_started(m, wave):
    """Open checks with no worker: after a restart, after "again", or the UI/UX review when the precheck has ended."""
    live = [f"{x.get('role')} {x.get('name')} " for x in state.open_lanes(m).values()]
    return [g for g in ORDER if g in wave["open"] and g in LANES and not (g == "ui_review" and "precheck" in wave["open"])
            and not any(x.startswith(LANES[g]) for x in live)]


def after_precheck(verdict, doc):
    """Did the precheck leave pictures for the UI/UX review? In doubt yes."""
    if verdict in ("skipped", "failed"):
        return False
    if not isinstance(doc, dict):
        return True
    word = lambda v: str(v or "").strip().lower()
    return any(word(c.get("result")) in flow_rules.PASS + flow_rules.FAIL and word(c.get("surface") or c.get("platform")) not in ("unit", "api")
               for c in doc.get("cases") or [] if isinstance(c, dict))


# ---------- one precheck on several devices ----------
ID_KEYS = ("vc", "vcId", "id", "caseId", "title")
SUMS = ("ui_defects_found", "uiDefectsFound", "uiDefects", "ui_defects")


def split(ids, n):
    """The case ids over at most n parts, one by one, so that each part gets some of the first (highest risk) cases."""
    n = min(max(1, n), len(ids))
    return [ids[k::n] for k in range(n)]


def _is_case(row, vc):
    return any(re.match(rf"{re.escape(vc)}(?!\d)", str(row.get(k) or "")) for k in ID_KEYS)


def _list(v):
    return v if isinstance(v, list) else [] if v in (None, "") else [v]


def _merge(a, b, key):
    if isinstance(a, list) != isinstance(b, list):  # one part wrote a text where another wrote a list
        a, b = _list(a), _list(b)
    if isinstance(a, list) and isinstance(b, list):
        return a + [x for x in b if x not in a]
    if isinstance(a, dict) and isinstance(b, dict):
        return {**a, **{k: _merge(a[k], v, k) if k in a else v for k, v in b.items()}}
    number = lambda v: isinstance(v, (int, float)) and not isinstance(v, bool)
    if number(a) and number(b) and (key in SUMS or re.search(r"sec$", key, re.I) or key in state.PRECHECK_PHASES):
        return a + b if key in SUMS else max(a, b)  # the parts ran beside each other
    return b if a in (None, "") else a


def join(parts):
    """One precheck result from its parts: [{"cases": [{"id", "title"}], "doc": dict or None, "why", "folder"}].
    A case with no row in its part, or a part with no result, gives a not-run row with the reason."""
    out, cases, cases_lost, red, green = {}, [], [], False, True
    for part in parts:
        doc = part.get("doc") if isinstance(part.get("doc"), dict) else None
        found = (doc or {}).get("cases")
        rows = [{**c, "runFolder": part.get("folder") or ""} for c in (found if isinstance(found, list) else []) if isinstance(c, dict)]
        why = "the run left no result for this case" if doc else part.get("why") or "this part of the run left no result"
        if not doc and part.get("part") == 1:  # only the first part does this work
            cases_lost.append(f"The unit tests, and defects that no case covers — {why}")
        cases += rows + [{"id": c["id"], "title": c.get("title") or c["id"], "result": "not-run", "reason": why}
                         for c in part["cases"] if not any(_is_case(r, c["id"]) for r in rows)]
        gate = str((doc or {}).get("gate") or "").strip().lower()
        red, green = red or gate in flow_rules.FAIL, green and gate in flow_rules.PASS
        out = _merge(out, {k: _list(v) if k in ("notVerified", "notCovered") else v
                           for k, v in (doc or {}).items() if k not in ("cases", "gate")}, "")
    out["cases"] = cases
    lists = [p["doc"]["frozen"].get("sha256") for p in parts if isinstance(p.get("doc"), dict) and isinstance(p["doc"].get("frozen"), dict)]
    if any(lists):
        out["frozenLists"] = sorted({x for x in lists if isinstance(x, str) and x})  # precheck-verdict looks at each part
    if cases_lost:
        out["notVerified"] = list(out.get("notVerified") or []) + cases_lost
    v = flow_rules.precheck_verdict({**out, "gate": "RED" if red else ""})
    out["gate"] = "RED" if red or v["failed"] or (v["next"] == "stop" and v["passed"]) else \
        "GREEN" if green and v["next"] == "go" and not v["not_checked"] else "BLOCKED"
    return out


# ---------- config: one value for all missions ----------
CONFIG = os.path.join(state.ROOT, "wave.json")


def read_config():
    """{"draft_pr": bool, "live_devices": int}. No file or a bad value = the default."""
    try:
        with open(CONFIG) as f:
            raw = json.load(f)
    except (OSError, ValueError):
        raw = {}
    raw = raw if isinstance(raw, dict) else {}
    n = raw.get("live_devices")
    return {"draft_pr": raw.get("draft_pr") is not False, "live_devices": n if type(n) is int and n > 0 else 1}


def cmd_config(a, ops):
    config = read_config()
    for pair in a.pairs:
        name, _, value = pair.partition("=")
        if name == "draft_pr" and value in ("on", "off"):
            config[name] = value == "on"
        elif name == "live_devices" and re.fullmatch(r"[1-9]\d?", value):
            config[name] = int(value)
        else:
            raise ops.Refused(f"{pair} (draft_pr=on|off, live_devices=<1 to 99>)")
    if a.pairs:
        state.write_json(CONFIG, config)
    print(json.dumps(config))


# ---------- commands of a wave ----------
EXIT = {"pass": 0, "wait": 4, "card": 5, "fix": 6, "old": 7, "ended": 8, "again": 9, "not stored": 10}


@contextlib.contextmanager
def locked(a, ops):
    """One wave command at a time for a mission: two verdicts that come together are both kept."""
    os.makedirs(ops.files_dir(a), exist_ok=True)
    with open(os.path.join(ops.files_dir(a), "wave.lock"), "w") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        yield state.load(a.slug, a.id)


def head_of(m, ops):
    wt = ops.stage(m, "worktree", "path")
    if not wt:
        raise ops.Refused("mission has no worktree path")
    return ops.git(wt, "rev-parse", "HEAD").stdout.strip()


def wave_of(m, ops):
    if not isinstance(m.get("wave"), dict):
        raise ops.Refused("mission has no wave: run wave-start")
    return m["wave"]


def fix_round_runs(m):
    """The code changes now: what the last wave says is old, also when that wave has no end (the draft of a stacked mission)."""
    return "" if ((m.get("stages") or {}).get("build") or {}).get("status") == "done" else "a fix round runs: the build has not ended"


def built(m, ops):
    if fix_round_runs(m):
        raise ops.Refused(fix_round_runs(m))


def ask(ops, fn, a, m, **args):
    """(exit code, what it printed) of another command of mission_ops.py."""
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = fn(argparse.Namespace(slug=a.slug, id=a.id, **args), m) or 0
    return code, out.getvalue().strip()


def set_pass(m, gate, head, ops):
    st, started, passed = ops.gate_fields(m, gate)
    st.pop(started, None)
    st[passed] = head
    ops.pass_list(st)


def said(wave, gates):
    def one(g):
        r = wave["results"][g]
        if r["verdict"] == "failed":
            return f"{g} has no verdict" + (f": {r['line']}" if r.get("line") else "")
        return f"{g}: {r.get('line') or r['verdict']}"

    return "; ".join(one(g) for g in gates)


def page_of(report):
    """The page that the owner opens for one report: its fixes page when the worker wrote one."""
    report = report or ""
    page = re.sub(r"\.json$", ".md", report) if report.endswith("precheck-joined.json") else re.sub(r"\.md$", "-fixes.html", report)
    return page if page != report and os.path.isfile(page) else report


def card_page(a, wave, ops):
    """One page for the card: the page of the one report, or a page with every report that asks for something."""
    gates = to_fix(wave)
    reports = {g: wave["results"][g].get("report") or "" for g in gates}
    if len(gates) == 1 and reports[gates[0]]:
        return page_of(reports[gates[0]])
    text = [f"# {len(gates)} check(s) ask for something", ""]
    for g in gates:
        text += [f"## {g}: {wave['results'][g]['verdict']}", "", wave["results"][g].get("line") or "", ""]
        if reports[g]:
            text += [f"Report: {page_of(reports[g])}", ""]
        text_of = reports[g] if reports[g].endswith(".md") else page_of(reports[g])
        if text_of.endswith(".md"):
            with contextlib.suppress(OSError):
                with open(text_of, encoding="utf-8", errors="replace") as f:
                    text += [f.read().strip(), ""]
    p = os.path.join(ops.files_dir(a), "wave-card.md")
    state.write_text(p, "\n".join(text))
    return p


def show(a, m, ops):
    """Print the result as one word and one line; the exit code says the same."""
    wave = wave_of(m, ops)
    word, gates = outcome(wave, head_of(m, ops))
    if word == "wait":
        start, over = not_started(m, wave), late(wave, time.time())
        joined = "precheck" in gates and joined_file(a, wave, ops)
        note = lambda g: " (after the precheck)" if g == "ui_review" and "precheck" in gates else \
            " (all parts are done: store the joined result)" if g == "precheck" and joined else \
            " (late)" if g in over else " (no worker: start it)" if g in start else ""
        line = ", ".join(g + note(g) for g in gates)
    elif word == "card":
        station = "ui_review" if gates[0] == "ui_code" else gates[0]
        line = f"{station} | {card_page(a, wave, ops)} | {said(wave, gates)}"
    elif word == "fix":
        line = said(wave, gates)
    else:
        line = {"pass": f"all checks passed on {wave['head'][:10]}",
                "old": f"all checks passed on {wave['head'][:10]}, but the branch has a newer commit: run wave-start",
                "ended": wave.get("end") or ""}[word]
    print(f"{word}: {' '.join(line.split())}")
    return EXIT[word]


def cmd_start(a, _, ops):
    with locked(a, ops) as m:
        build = (m.get("stages") or {}).get("build") or {}
        if not state.flow_on(m, "wave"):
            raise ops.Refused("the switch wave is off for this mission")
        if build.get("status") != "done" or (state.flow_on(m, "live_cases") and build.get("live") not in ("done", "skipped")):
            raise ops.Refused("the build has not ended")
        ops.pr_number(m)
        head, wave = head_of(m, ops), m.get("wave") or {}
        if wave and not wave.get("end") and wave.get("head") == head:  # a restart: this wave runs
            print(json.dumps({"head": head, "open": wave["open"], "run": {}, "skipped": {}, "running": True}))
            return 0
        word, gates = outcome(wave, head) if wave else ("ended", [])
        if word not in ("ended", "old"):  # a new wave would throw away what these checks found or still do
            raise ops.Refused(f"the wave of {wave['head'][:10]} is not over ({word}: {', '.join(gates)}): run wave-result")
        checks, ui = ["review", "greptile"] + (["precheck"] if state.mission_tickets(m) else []), ask(ops, ops.cmd_ui_changed, a, m)[1].startswith("yes")
        if ui:
            checks += ["ui_code", "ui_review"]
        pictures = "ui_review" in checks
        run, skipped = {}, {}
        for g in (g for g in ORDER if g in checks):
            try:
                code, line = ask(ops, ops.cmd_gate_needed, a, m, gate=g)
            except (ops.Refused, ops.Failed) as e:  # in doubt a check runs
                code, line = 0, f"run all: {e}"
            (skipped if code == 4 else run)[g] = line
        if "ui_review" in run and "precheck" not in run and not ops.stage(m, "precheck", "path"):
            skipped["ui_review"] = "skip: no pictures; the UI check from the code stands"
            del run["ui_review"]
            pictures = False
        m, at = state.load(a.slug, a.id), state.now()  # gate-needed saved the mission
        m["wave"] = {"head": head, "at": at, "open": list(run), "results": {}, "end": "",
                     "gates": {g: {"at": at} for g in run if g != "ui_review" or "precheck" not in run}}
        if not pictures:  # as point 1c of step 8b: no UI file, or no picture to look at
            st = m.setdefault("stages", {}).setdefault("ui_review", {})
            if ui:
                set_pass(m, "ui_review", head, ops)
            else:  # a check that asked for something in a file that is not in the change any more
                st.pop("started_head", None)
                st.pop("code_started_head", None)
            st["status"] = "done" if ui else "skipped"
        elif ops.stage(m, "ui_review", "status") == "skipped":  # it was skipped for older code
            m["stages"]["ui_review"]["status"] = "pending"
        state.save(a.slug, a.id, m)
        print(json.dumps({"head": head, "open": list(run), "run": run, "skipped": skipped, "running": False}))


def record(m, gate, verdict, a, ops):
    """The stage fields that the pages, the metrics and the later steps read."""
    st = m.setdefault("stages", {}).setdefault(flow_rules.GATE_STAGES[gate][0], {})
    word = a.verdict.strip().rstrip(":").upper()  # as the worker says it: the pages compare with APPROVED
    if gate == "review":
        st.update(verdict=word, status="done")
    elif gate == "ui_code":
        st.update(code_verdict=word, code_path=a.report or "")
    elif gate == "ui_review":
        st.update(verdict=word, path=a.report or "", status="done")
    elif gate == "precheck":
        st.update(status="done", **({"path": a.report} if a.report else {}))
    elif gate == "greptile":
        # its silence on a draft says nothing: it counts as a pass for now, and pr-ready asks it once more
        st["greptile_draft"] = bool(st.get("draft")) and verdict in ("none", "unknown")
        score = re.search(r"\b\d(?:\.\d)?/5\b", a.line or "")
        if score:
            st["greptile"] = score.group(0)
        elif not st.get("greptile") and not st.get("draft") and verdict in ("pass", "none"):
            st["greptile"] = "none"  # the later rounds do not wait again


def close_gate(wave, gate, verdict, report="", line="", text=""):
    wave["open"] = [g for g in wave["open"] if g != gate]
    wave["results"][gate] = {"verdict": verdict, "report": report or "", "line": line or "", "text": text or ""}


def put_back(wave):
    """No new picture review came after "Check again": the finding of the old one is still open."""
    if wave.get("kept"):
        wave["results"]["ui_review"] = wave.pop("kept")
        return True
    return False


def not_wanted(m, wave, gate, dispatch, head, ops):
    """Why the result of this worker (or for this commit) has no place in the wave, "" when it has one."""
    if bool(dispatch) == bool(head):
        raise ops.Refused("give --dispatch <id> of the worker, or --head <sha> for a result without a worker")
    since = (wave["gates"].get(gate) or wave).get("at")
    return "this wave is over" if wave.get("end") else \
        "it is for another commit, or its worker was replaced" if (head and head != wave["head"]) or (dispatch and not belongs(m, since, dispatch)) else \
        f"{gate} has a verdict or does not run in this wave" if gate not in wave["open"] else ""


def cmd_store(a, _, ops):
    try:
        verdict = verdict_of(a.gate, a.verdict)
    except ValueError as e:
        raise ops.Refused(str(e))
    doc = read_json(a.json) if a.json else None
    with locked(a, ops) as m:
        wave = wave_of(m, ops)
        if a.gate in ASKS:
            if wave.get("end") or fix_round_runs(m):
                print(f"not stored: {'this wave is over' if wave.get('end') else fix_round_runs(m)}: use Back to build")
                return EXIT["not stored"]
            before = (wave["results"].get(a.gate) or {}).get("text") or ""
            close_gate(wave, a.gate, verdict, a.report, a.line, "\n".join(x for x in (before, a.user_text) if x))
            state.save(a.slug, a.id, m)
            return show(a, m, ops)
        why = not_wanted(m, wave, a.gate, a.dispatch, a.head, ops)
        if why:
            print(f"not stored: {a.gate}: {why}")
            return EXIT["not stored"]
        if a.gate == "ui_review" and "precheck" in wave["open"]:
            print("the precheck comes before the UI/UX review")
            return 3
        if a.gate == "greptile" and verdict == "pass" and ops.stage(m, "pr", "draft") and re.match(r"(?i)\s*(greptile_ok:\s*)?none\b", a.line):
            verdict = "none"  # its reviewer found nothing to read
        run = wave["gates"].setdefault(a.gate, {"at": state.now()})
        pre = m.setdefault("stages", {}).setdefault("precheck", {})
        again = (verdict == "retry" and not pre.get("retried")) or (verdict == "failed" and a.gate != "precheck" and not run.get("again"))
        if again:
            if verdict == "retry":
                pre["retried"] = True
            run.update(at=state.now(), again=True)
            run.pop("trees", None)  # the next worker gets a clean worktree
            state.save(a.slug, a.id, m)
            print(f"again: {a.gate}: {' '.join((a.line or verdict).split())}")
            return EXIT["again"]
        setup_broken = verdict == "retry"  # for the second time: not one case ran, so there are no pictures
        verdict = "stop" if setup_broken else verdict
        close_gate(wave, a.gate, verdict, a.report, a.line)
        record(m, a.gate, verdict, a, ops)
        if a.gate == "ui_review":
            if verdict == "failed":
                put_back(wave)
            wave.pop("kept", None)
        if verdict in ("pass", "skipped", "none", "unknown"):
            set_pass(m, a.gate, wave["head"], ops)
        if a.gate == "precheck" and "ui_review" in wave["open"]:
            if not setup_broken and after_precheck(verdict, doc):
                wave["gates"]["ui_review"] = {"at": state.now()}
            else:
                close_gate(wave, "ui_review", "skipped", line="no pictures; the UI check from the code stands")
                if not put_back(wave) and verdict in ("pass", "skipped"):
                    set_pass(m, "ui_review", wave["head"], ops)
        state.save(a.slug, a.id, m)
        return show(a, m, ops)


def cmd_result(a, _, ops):
    with locked(a, ops) as m:
        built(m, ops)
        return show(a, m, ops)


def accepted_line(wave, gate):
    """The words that the UI reviewer looks for in the earlier reports and fix requests (roles.md)."""
    r = wave["results"][gate]
    return " ".join(f"accepted in a fix request (by the owner), commit {wave['head'][:10]}: {gate}: {r.get('line') or 'what it found'}; "
                    f"report {r.get('report') or 'none'}. Only this point as it was on this commit: new or worse is a finding.".split())


def cmd_accept(a, _, ops):
    """The owner accepts what the card shows. A review without its own yes goes to the build with his words, as today."""
    with locked(a, ops) as m:
        built(m, ops)
        word, gates = outcome(wave_of(m, ops), head_of(m, ops))
        if word != "card":
            return show(a, m, ops)
        m = state.load(a.slug, a.id)  # git ran: another command, not of the wave, can have saved
        wave = m["wave"]
        if wave["results"].get("review", {}).get("verdict") == "failed":
            raise ops.Refused("the review has no verdict: run it again (wave-again --gate review)")
        for g in gates:
            if g == "review":
                wave["results"][g].update(verdict="fix", text="Accept as is")
            else:
                wave["results"][g]["verdict"] = "accepted"
                state.append_text(os.path.join(ops.files_dir(a), "accepted.md"), "- " + accepted_line(wave, g))
                set_pass(m, g, wave["head"], ops)
                if g == "precheck" and (wave["results"].get("ui_review") or {}).get("verdict") == "skipped":
                    set_pass(m, "ui_review", wave["head"], ops)  # he accepts that there are no pictures
        state.save(a.slug, a.id, m)
        return show(a, m, ops)


def cmd_again(a, _, ops):
    """The owner says "Check again": one gate opens again on the same commit; the other verdicts stay."""
    with locked(a, ops) as m:
        built(m, ops)
        wave = wave_of(m, ops)
        if wave.get("end") or a.gate not in wave["results"]:
            raise ops.Refused(f"{a.gate} has no verdict in a wave that runs")
        gates = [a.gate] + (["ui_review"] if a.gate == "precheck" and "ui_review" in wave["results"] else [])
        if (wave["results"].get("ui_review") or {}).get("verdict") in ("fix", "needs_user") and "ui_review" in gates:
            wave["kept"] = wave["results"]["ui_review"]
        for g in gates:
            wave["results"].pop(g)
            st, started, passed = ops.gate_fields(m, g)
            st.pop(passed, None)
            st[started] = wave["head"]
            if g in flow_rules.CASE_GATES and ops.frozen_hash(m):
                st["started_cases"] = ops.frozen_hash(m)
            wave["gates"].pop(g, None)
        wave["gates"][a.gate] = {"at": state.now()}
        wave["open"] = [g for g in ORDER if g in wave["open"] + gates]
        if a.gate == "precheck":
            m["stages"]["precheck"]["walk"] = "all"
        state.save(a.slug, a.id, m)
        return show(a, m, ops)


def cmd_fix(a, _, ops):
    """One Back to build for every report of the wave. The second call prints the same request and writes nothing."""
    with locked(a, ops) as m:
        wave = wave_of(m, ops)
        if wave.get("end") == "fix":
            print(json.dumps(wave["fix"]))
            return 0
        built(m, ops)
        word, _ = outcome(wave, head_of(m, ops))
        if word not in ("fix", "card"):
            raise ops.Refused(f"the wave has nothing to fix ({word})")
        gates = to_fix(wave)
        trees = (wave["gates"].get("precheck") or {}).get("trees") or {}
        diffs = [t["fixes"] for t in trees.values() if "precheck" in gates and os.path.isfile(t["fixes"]) and os.path.getsize(t["fixes"])]
        line = said(wave, gates) + "".join(f"; fixes diff {p}" for p in diffs)
        texts = [wave["results"][g].get("text") for g in gates] + [a.user_text] + [accepted_line(wave, g) for g in _with(wave, ("accepted",))]
        _, out = ask(ops, ops.cmd_gate_block, a, m, gate="ui_review" if gates[0] == "ui_code" else gates[0], line=" ".join(line.split()),
                     report=[r for r in (wave["results"][g].get("report") for g in gates) if r], user_text="\n".join(t for t in texts if t))
        m = state.load(a.slug, a.id)  # gate-block can save the mission
        m["wave"].update(end="fix", fix={**json.loads(out), "gates": gates})
        state.save(a.slug, a.id, m)
        print(json.dumps(m["wave"]["fix"]))


def cmd_end(a, _, ops):
    """The wave is over for a reason outside it (merged, closed, aborted): later verdicts are refused."""
    with locked(a, ops) as m:
        if isinstance(m.get("wave"), dict) and not m["wave"].get("end"):
            m["wave"]["end"] = a.reason
            state.save(a.slug, a.id, m)
        print(f"ended: {(m.get('wave') or {}).get('end') or 'no wave'}")


def cmd_watch(a, _, ops):
    """Background, no model: a check whose worker died never sends mail. Exit 5 = a gate is late, 0 = the wave is over."""
    at = wave_of(state.load(a.slug, a.id), ops).get("at")
    while True:
        m = state.load(a.slug, a.id)
        wave = m.get("wave") or {}
        if wave.get("at") != at or wave.get("end") or not wave.get("open") or m.get("stage") in state.TERMINAL:
            print(f"the wave of {a.id} has no open check any more")
            return 0
        over = late(wave, time.time())
        if over:
            print("late: " + ", ".join(f"{g} (more than {LIMIT_MIN[g]} min)" for g in over))
            return 5
        time.sleep(a.interval)


def cmd_greptile(a, m, ops):
    """greptile-wait for the commit of the wave. The last line is `wrote|none|unknown <head>`, for wave-store --head."""
    head = wave_of(m, ops)["head"]
    try:
        code = ops.cmd_greptile_wait(a, m)
        if code == 6:
            code = ops.cmd_greptile_wait(a, m)
    except (ops.Refused, ops.Failed) as e:  # the wave needs a last line in every case
        print(f"GREPTILE unknown: {e}")
        code = 6
    print({0: "wrote", 4: "none"}.get(code, "unknown") + f" {head}")
    return code


# ---------- one precheck on several devices: the files ----------
def parts_file(a, ops):
    return os.path.join(ops.files_dir(a), "precheck-parts.json")


def read_json(p):
    try:
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def open_precheck(m, ops):
    """The start time of the precheck that runs now: a part of an earlier start never joins it."""
    w = wave_of(m, ops)
    if w.get("end") or "precheck" not in w["open"]:
        raise ops.Refused("no precheck runs in this wave")
    return w["gates"]["precheck"]["at"]


def joined_file(a, wave, ops):
    """The joined result when every part of the precheck that runs now is done, else ""."""
    saved, at = read_json(parts_file(a, ops)), ((wave.get("gates") or {}).get("precheck") or {}).get("at")
    done = isinstance(saved, dict) and saved.get("at") == at and saved["parts"] and all(x["done"] for x in saved["parts"])
    p = os.path.join(ops.files_dir(a), "precheck-joined.json")
    return p if done and os.path.isfile(p) else ""


def joined_page(doc, parts):
    """The joined result as a page for the owner: he can not read raw JSON."""
    cell = lambda v: " ".join(str(v or "").split()).replace("|", "/")
    lines = [f"# Dev precheck in {len(parts)} parts: {doc['gate']}", "", "| Case | Result | Title | Reason |", "|---|---|---|---|"]
    lines += [f"| {cell(c.get('id'))} | {cell(c.get('result'))} | {cell(c.get('title'))} | {cell(c.get('reason'))} |" for c in doc["cases"]]
    lines += ["", *(f"- not checked: {cell(x)}" for x in doc.get("notVerified") or []), "", "## Reports of the parts", ""]
    lines += [f"- Part {x['part']}: {x['folder'] or 'no result: ' + cell(x['why'])}" for x in parts]
    return "\n".join(lines) + "\n"


def cmd_split(a, _, ops):
    """{"parts": [{"part", "cases"}]}; an empty list = one worker for the whole precheck, as without this command."""
    with locked(a, ops) as m:
        at, p = open_precheck(m, ops), parts_file(a, ops)
        saved = read_json(p)
        if not isinstance(saved, dict) or saved.get("at") != at:
            frozen = ops.live_frozen(a, m)  # [] = no live cases: one worker
            if frozen is None:
                print(ops.CHANGED_CASES)
                return 5
            titles = {c["id"]: c["title"] for c in frozen}
            n = 1 if ops.stage(m, "precheck", "walk") == "changed" else read_config()["live_devices"]
            parts = split(list(titles), n) if n > 1 else []
            parts = parts if len(parts) > 1 else []
            saved = {"at": at, "parts": [{"part": k, "cases": [{"id": i, "title": titles[i]} for i in ids], "done": False}
                                         for k, ids in enumerate(parts, 1)]}
            state.write_json(p, saved)
        joined = joined_file(a, m["wave"], ops)
        print(json.dumps({"parts": [{"part": x["part"], "cases": " ".join(c["id"] for c in x["cases"]), "done": x["done"]}
                                    for x in saved["parts"]], **({"joined": joined} if joined else {})}))


def cmd_part(a, _, ops):
    """Store the result of one part, or why it has none. The last part joins them all. Exit 0 joined, 4 wait, 10 not stored."""
    if bool(a.json) == bool(a.missing):
        raise ops.Refused("give --json <file> or --missing '<why>'")
    if a.json and not a.dispatch:
        raise ops.Refused("--json needs --dispatch <id> of its worker")
    with locked(a, ops) as m:
        at, d, saved = open_precheck(m, ops), ops.files_dir(a), read_json(parts_file(a, ops))
        part = next((x for x in (saved or {}).get("parts") or [] if x["part"] == a.part), None)
        if not part or saved["at"] != at:
            raise ops.Refused(f"the precheck that runs now has no part {a.part}")
        if a.dispatch and not belongs(m, at, a.dispatch):
            print(f"not stored: part {a.part}: its worker started before this precheck")
            return EXIT["not stored"]
        doc = read_json(a.json) if a.json else None
        good = isinstance(doc, dict) and bool(doc)  # also with no case list: its gate word and its unit tests count
        if good:
            state.write_json(os.path.join(d, f"precheck-part-{a.part}.json"), doc)
        if good or not part.get("good"):  # a result that is there is never replaced by "missing"
            part.update(done=True, good=good, folder=os.path.dirname(os.path.abspath(a.json)) if good else "",
                        why=a.missing or ("" if good else f"part {a.part} left no readable result"))
        state.write_json(parts_file(a, ops), saved)
        left = [str(x["part"]) for x in saved["parts"] if not x["done"]]
        if left:
            print(f"wait: part {', '.join(left)}")
            return EXIT["wait"]
        out = os.path.join(d, "precheck-joined.json")
        doc = join([{**x, "doc": read_json(os.path.join(d, f"precheck-part-{x['part']}.json")) if x["good"] else None} for x in saved["parts"]])
        state.write_text(os.path.join(d, "precheck-joined.md"), joined_page(doc, saved["parts"]))
        state.write_json(out, doc)
        print(f"joined: {out}")


# ---------- the worktree of a precheck ----------
def old_precheck_runs(m, since):
    """An open precheck lane from before `since`: its worker can still build in one of the worktrees."""
    lanes = {x.get("dispatch") for x in state.open_lanes(m).values() if x.get("role") == "precheck"}
    return any(not belongs(m, since, d) for d in lanes)


def cmd_tree(a, _, ops):
    """{"path", "fixes_path", "warnings"}: a detached worktree on the head of the wave for one precheck worker."""
    with locked(a, ops) as m:
        since, wave = open_precheck(m, ops), m["wave"]
        trees, wt = wave["gates"]["precheck"].setdefault("trees", {}), ops.stage(m, "worktree", "path")
        fixes = os.path.join(ops.files_dir(a), f"precheck-fixes-{a.part}.diff")
        mine = trees.get(str(a.part))
        if mine and os.path.isdir(mine["path"]):  # a restart: its worker can be at work in it
            print(json.dumps({"path": mine["path"], "fixes_path": fixes, "warnings": []}))
            return 0
        if old_precheck_runs(m, since):
            raise ops.Refused("an older precheck worker still runs: stop it first")
        kept, taken = [], {t["path"] for t in trees.values()}
        for k in [a.part, *range(100, 110)]:  # a worktree with work in it stays; the next number is free
            path = os.path.join(os.path.dirname(os.path.abspath(wt)), f"{a.id}-check-{k}")
            if path in taken:
                continue
            try:
                _, warnings = check_worktree.make(m["repo"], wt, path, wave["head"])
                break
            except check_worktree.NotClean as e:
                kept.append(f"kept, {e}: {path}")
        else:
            raise ops.Refused("; ".join(kept))
        with contextlib.suppress(FileNotFoundError):
            os.remove(fixes)  # of an earlier precheck
        m = state.load(a.slug, a.id)  # git ran for a while
        m["wave"]["gates"]["precheck"].setdefault("trees", {})[str(a.part)] = {"path": path, "fixes": fixes}
        warnings += check_worktree.tell_empty_list(m["stages"])
        state.save(a.slug, a.id, m)
        print(json.dumps({"path": path, "fixes_path": fixes, "warnings": kept + warnings}))


def cmd_tree_remove(a, _, ops):
    """Remove the precheck worktrees of a mission. Exit 5 = one is not clean and stays; never --force."""
    with locked(a, ops) as m:
        wave = m.get("wave") or {}
        if (not wave.get("end") and "precheck" in (wave.get("open") or [])) or any(x.get("role") == "precheck" for x in state.open_lanes(m).values()):
            raise ops.Refused("a precheck still runs")
        wt = ops.stage(m, "worktree", "path")
        start = os.path.join(os.path.dirname(os.path.abspath(wt)), f"{a.id}-check-") if wt else ""
        code = 0
        for line in ops.git(m["repo"], "worktree", "list", "--porcelain").stdout.splitlines():
            path = line[len("worktree "):] if line.startswith("worktree ") else ""
            if not start or not re.fullmatch(re.escape(os.path.realpath(start)) + r"\d+", os.path.realpath(path) if path else ""):
                continue
            kept = check_worktree.remove(m["repo"], path)
            print(f"kept: {path} ({kept})" if kept else f"removed: {path}")
            code = 5 if kept else code
        return code


def cmd_tree_config(a, ops):
    bad = [g for g in a.copy or [] if not check_worktree.good_glob(g)]
    if bad:
        raise ops.Refused(f"not a path inside the repo: {bad[0]!r}")
    if a.clear or a.copy:
        check_worktree.write_copy(a.copy or [])
    print(json.dumps({"copy": check_worktree.read_copy()}))


# ---------- the PR of a wave ----------
EARLY_BODY = "The checks of this change still run. The full description follows when they have passed.\n"


def read_text(p):
    with open(p, encoding="utf-8") as f:
        return f.read()


def remember_text(d, source):
    """The text of the PR when it opens: what this script wrote last, and from which text of the reviewer.
    `own` = the part of the body that is ours; a bot can add its own block."""
    body = read_text(os.path.join(d, "pr-body-rest.md"))
    state.write_json(os.path.join(d, "pr-text-last.json"),
                     {"title": read_text(os.path.join(d, "pr-title.txt")), "body": body, "own": body, "source": source})


def open_early(a, m, ops):
    """Before pr-create --draft: a title and a short body when the reviewer has not written them.
    Returns whether the PR is a draft: by the config, or because the mission is built on others that are not merged."""
    if not a.scope:
        raise ops.Refused("--draft needs --scope")
    d, draft = ops.files_dir(a), read_config()["draft_pr"] or bool(m.get("stack"))
    if not os.path.exists(os.path.join(d, "pr-title.txt")):
        kind = "fix" if m.get("kind") == "bug" else "feat"
        state.write_text(os.path.join(d, "pr-title.txt"), ops.message(m, kind, a.scope, m.get("title") or "") + "\n")
        state.write_text(os.path.join(d, "pr-body-rest.md"), EARLY_BODY)
    remember_text(d, "")
    with locked(a, ops) as fresh:  # stored before the PR exists: Greptile's silence is judged by it
        fresh.setdefault("stages", {}).setdefault("pr", {})["draft"] = draft
        state.save(a.slug, a.id, fresh)
    return draft


def gh(ops, *args):
    r = ops.subprocess.run(["gh", *args], capture_output=True, text=True)
    if r.returncode != 0:
        raise ops.Failed(r.returncode, (r.stderr + r.stdout).strip())
    return r.stdout.strip()


def one_line(s):
    return " ".join((s or "").split())


def plain(s):
    """A body as we compare it: GitHub changes line ends."""
    return "\n".join(x.rstrip() for x in (s or "").strip().splitlines())


def new_body(now, new, last, put):
    """The body to write, or None when somebody changed it by hand. The early body never stays, whatever was added to it."""
    early = plain(EARLY_BODY)
    own = early if early in now else plain(last["own"]) if now == plain(last["body"]) else None
    if now == new or own is None:  # put: written by us just before a stop
        return now if now in (new, put) else None
    return now.replace(own, new, 1) if own else new


def cmd_pr_text(a, m, ops):
    """The reviewer's pr-body.md on the PR that is open already. Title and body are compared apart. Prints `written: <title>`,
    `same` (the reviewer made no new text), or `kept: title|body`: that part was changed on GitHub by hand, so it stays."""
    n, repo, d = ops.pr_number(m), m.get("owner_repo") or "", ops.files_dir(a)
    if not ops.OWNER_REPO.fullmatch(repo) or ".." in repo or not n.isdigit():
        raise ops.Refused(f"bad owner_repo {repo!r} or PR number {n!r}")
    with open(os.path.join(d, "pr-body.md"), "rb") as f:
        source = hashlib.sha256(f.read()).hexdigest()
    memory, rest, put = (os.path.join(d, x) for x in ("pr-text-last.json", "pr-body-rest.md", "pr-body-put.md"))
    if not isinstance(read_json(memory), dict):  # opened without a wave: these files are its text
        remember_text(d, "")
    last = read_json(memory)
    if last["source"] == source:
        print("same: the reviewer made no new text")
        return
    try:
        pr = json.loads(gh(ops, "api", "-X", "GET", f"repos/{repo}/pulls/{n}"))
        now_title, now_body = one_line(pr["title"]), plain(pr["body"])
    except (ValueError, KeyError, TypeError, AttributeError):
        raise ops.Failed(1, f"PR {n}: GitHub gave no title and body")
    _, title = ask(ops, ops.cmd_pr_split, a, m, scope=a.scope)
    own = plain(read_text(rest))
    body = new_body(now_body, own, last, plain(read_text(put)) if os.path.isfile(put) else own)
    kept, wrote, send = [], [], []
    if now_title not in (one_line(title), one_line(last["title"])):
        kept.append("title")
    elif now_title != one_line(title):
        wrote.append("title")
        send += ["-f", f"title={title}"]
    if body is None:
        kept.append("body")
    elif body != now_body:
        wrote.append("body")
        if body != own:  # with the block of a bot
            state.write_text(put, body + "\n")
        send += ["-F", f"body=@{rest if body == own else put}"]
    if send:  # not `gh pr edit`: it also reads the projects of the PR, and fails without that right
        gh(ops, "api", "-X", "PATCH", f"repos/{repo}/pulls/{n}", *send, "--silent")
    state.write_json(memory, {"title": last["title"] if "title" in kept else title, "source": "" if kept else source,
                              **({"body": last["body"], "own": last["own"]} if body is None else {"body": body, "own": own})})
    print(f"kept: {', '.join(kept)}" + (f" (written: {', '.join(wrote)})" if wrote else "") if kept else f"written: {title}")


def cmd_pr_ready(a, _, ops):
    """Only after the wave has passed on the newest commit. `greptile` = it was silent on the draft: ask it once more."""
    with locked(a, ops) as m:
        built(m, ops)
        wave, head = wave_of(m, ops), head_of(m, ops)
        word, gates = outcome({**wave, "end": "" if wave.get("end") == "pass" else wave.get("end")}, head)
        if word != "pass":
            raise ops.Refused(f"the wave has not passed on the newest commit ({word} {', '.join(gates)})".replace(" )", ")"))
        pr, n = m["stages"]["pr"], ops.pr_number(m)
        try:  # the reasons of stack-pr --ready
            stack.check_pushed(m)
            if pr.get("draft") and state.flow_on(m, "stack"):
                stack.pr(a.slug, a.id, m)  # the branch that it points to can be gone
        except stack.Stop as e:
            raise ops.Refused(str(e))
        if pr.get("draft"):
            gh(ops, "pr", "ready", n, "--repo", m.get("owner_repo") or "")
        m = state.load(a.slug, a.id)  # GitHub took a while
        pr = m["stages"]["pr"]
        pr["draft"] = False
        # true until Greptile has had its turn on the ready PR, so a restart says the same
        ask_again = bool(pr.get("greptile_draft"))
        if ask_again:
            pr.pop("passed_head", None)
        m["wave"]["end"] = "pass"
        state.save(a.slug, a.id, m)
        print("greptile: the PR is ready; Greptile wrote nothing on the draft: run wave-start" if ask_again else "ready")


CONFIGS = {"wave-config": cmd_config, "check-worktree-config": cmd_tree_config}  # for all missions: no mission argument


def add_commands(sub, ops):
    """The parsers of this file; returns {name: function(a, m)} for the missions. CONFIGS has the others."""
    sub.add_parser("wave-config").add_argument("pairs", nargs="*", metavar="name=value")
    tree = sub.add_parser("check-worktree-config")
    tree.add_argument("--copy", action="append")
    tree.add_argument("--clear", action="store_true")
    out = {}

    def add(name, fn, *args):
        s = sub.add_parser(name)
        s.add_argument("slug")
        s.add_argument("id")
        for flag, kw in args:
            s.add_argument(flag, **kw)
        out[name] = (lambda a, m: fn(a, m, ops), s)

    need, free = {"required": True}, {"default": ""}
    add("wave-start", cmd_start)
    add("wave-store", cmd_store, ("--gate", {**need, "choices": ORDER + ASKS}), ("--verdict", need), ("--dispatch", free), ("--head", free),
        ("--report", free), ("--line", free), ("--json", free), ("--user-text", free))
    add("wave-result", cmd_result)
    add("wave-accept", cmd_accept)
    add("wave-again", cmd_again, ("--gate", {**need, "choices": ORDER}))
    add("wave-fix", cmd_fix, ("--user-text", free))
    add("wave-end", cmd_end, ("--reason", need))
    add("wave-watch", cmd_watch, ("--interval", {"type": float, "default": 60}))
    add("wave-greptile", cmd_greptile, ("--interval", {"type": float, "default": 30}), ("--deadline", {"type": float, "default": 600}))
    add("precheck-split", cmd_split)
    add("precheck-part", cmd_part, ("--part", {**need, "type": int}), ("--json", free), ("--missing", free), ("--dispatch", free))
    add("precheck-worktree", cmd_tree, ("--part", {"type": int, "default": 1}))
    add("precheck-worktree-remove", cmd_tree_remove)
    add("pr-text", cmd_pr_text, ("--scope", need))
    add("pr-ready", cmd_pr_ready)
    return out
