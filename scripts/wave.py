#!/usr/bin/env python3
"""One wave of checks (design 2026-12-23, part 4a): review, UI check from the code, Greptile and precheck start together
on one commit, the UI/UX review follows the precheck, and the coordinator acts once, when all have ended.

First the rules (pure functions), then the commands of mission_ops.py that use them; `ops` is that module.
State: m["wave"] = {"head", "at", "open": [gates that run], "gates": {gate: {"at", "again"}},
                    "results": {gate: {"verdict", "report", "line", "text"}}, "end": "" while it runs}.
The coordinator steps are in skills/pipeline/references/wave.md.
"""
import argparse, contextlib, fcntl, io, json, os, re, time

import flow_rules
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


def _merge(a, b, key):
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
    out, cases, cases_lost, red = {}, [], [], False
    for part in parts:
        doc = part.get("doc") if isinstance(part.get("doc"), dict) else None
        found = (doc or {}).get("cases")
        rows = [{**c, "runFolder": part.get("folder") or ""} for c in (found if isinstance(found, list) else []) if isinstance(c, dict)]
        why = "the run left no result for this case" if doc else part.get("why") or "this part of the run left no result"
        if not doc and part.get("part") == 1:  # only the first part does this work
            cases_lost.append(f"The unit tests, and defects that no case covers — {why}")
        cases += rows + [{"id": c["id"], "title": c.get("title") or c["id"], "result": "not-run", "reason": why}
                         for c in part["cases"] if not any(_is_case(r, c["id"]) for r in rows)]
        red = red or str((doc or {}).get("gate") or "").strip().lower() in flow_rules.FAIL
        out = _merge(out, {k: v for k, v in (doc or {}).items() if k not in ("cases", "gate")}, "")
    out["cases"] = cases
    if cases_lost:
        out["notVerified"] = list(out.get("notVerified") or []) + cases_lost
    v = flow_rules.precheck_verdict({**out, "gate": "RED" if red else ""})
    out["gate"] = "RED" if red or v["failed"] or (v["next"] == "stop" and v["passed"]) else \
        "GREEN" if v["next"] == "go" and not v["not_checked"] else "BLOCKED"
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


def said(wave, gates):
    return "; ".join(f"{g}: {wave['results'][g].get('line') or wave['results'][g]['verdict']}" for g in gates)


def page_of(report):
    """The page that the owner opens for one report: its fixes page when the worker wrote one."""
    fixes = re.sub(r"\.md$", "-fixes.html", report or "")
    return fixes if fixes != report and os.path.isfile(fixes) else report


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
        if reports[g].endswith(".md"):
            with contextlib.suppress(OSError):
                with open(reports[g], encoding="utf-8", errors="replace") as f:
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
        note = lambda g: " (after the precheck)" if g == "ui_review" and "precheck" in gates else \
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
        checks = ["review", "greptile"] + (["precheck"] if state.mission_tickets(m) else [])
        if ask(ops, ops.cmd_ui_changed, a, m)[1].startswith("yes"):
            checks += ["ui_code", "ui_review"]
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
        m, at = state.load(a.slug, a.id), state.now()  # gate-needed saved the mission
        m["wave"] = {"head": head, "at": at, "open": list(run), "results": {}, "end": "",
                     "gates": {g: {"at": at} for g in run if g != "ui_review" or "precheck" not in run}}
        state.save(a.slug, a.id, m)
        print(json.dumps({"head": head, "open": list(run), "run": run, "skipped": skipped, "running": False}))


def record(m, gate, verdict, a, ops):
    """The stage fields that the pages, the metrics and the later steps read."""
    st = m.setdefault("stages", {}).setdefault(flow_rules.GATE_STAGES[gate][0], {})
    if gate == "review":
        st.update(verdict=verdict, status="done")
    elif gate == "ui_code":
        st.update(code_verdict=verdict, code_path=a.report or "")
    elif gate == "ui_review":
        st.update(verdict=verdict, path=a.report or "", status="done")
    elif gate == "precheck":
        st.update(status="done", **({"path": a.report} if a.report else {}))
    elif gate == "greptile":
        score = re.search(r"\b\d(?:\.\d)?/5\b", a.line or "")
        if score:
            st["greptile"] = score.group(0)
        elif not st.get("greptile") and (verdict == "pass" or (verdict == "none" and not st.get("draft"))):
            st["greptile"] = "none"  # the later rounds do not wait again; on a draft its silence says nothing


def close_gate(wave, gate, verdict, report="", line="", text=""):
    wave["open"] = [g for g in wave["open"] if g != gate]
    wave["results"][gate] = {"verdict": verdict, "report": report or "", "line": line or "", "text": text or ""}


def cmd_store(a, _, ops):
    try:
        verdict = verdict_of(a.gate, a.verdict)
    except ValueError as e:
        raise ops.Refused(str(e))
    doc = read_json(a.json) if a.json else None
    with locked(a, ops) as m:
        wave = wave_of(m, ops)
        if a.gate in ASKS:
            if wave.get("end"):
                print("not stored: this wave is over: use Back to build")
                return EXIT["not stored"]
            before = (wave["results"].get(a.gate) or {}).get("text") or ""
            close_gate(wave, a.gate, verdict, a.report, a.line, "\n".join(x for x in (before, a.user_text) if x))
            state.save(a.slug, a.id, m)
            return show(a, m, ops)
        if bool(a.dispatch) == bool(a.head):
            raise ops.Refused("give --dispatch <id> of the worker, or --head <sha> for a result without a worker")
        since = (wave["gates"].get(a.gate) or wave).get("at")
        why = "this wave is over" if wave.get("end") else \
            "it is for another commit, or its worker was replaced" if (a.head and a.head != wave["head"]) or (a.dispatch and not belongs(m, since, a.dispatch)) else \
            f"{a.gate} has a verdict or does not run in this wave" if a.gate not in wave["open"] else ""
        if why:
            print(f"not stored: {a.gate}: {why}")
            return EXIT["not stored"]
        if a.gate == "ui_review" and "precheck" in wave["open"]:
            print("the precheck comes before the UI/UX review")
            return 3
        run = wave["gates"].setdefault(a.gate, {"at": state.now()})
        pre = m.setdefault("stages", {}).setdefault("precheck", {})
        again = (verdict == "retry" and not pre.get("retried")) or (verdict == "failed" and a.gate != "precheck" and not run.get("again"))
        if again:
            if verdict == "retry":
                pre["retried"] = True
            run.update(at=state.now(), again=True)
            state.save(a.slug, a.id, m)
            print(f"again: {a.gate}: {' '.join((a.line or verdict).split())}")
            return EXIT["again"]
        setup_broken = verdict == "retry"  # for the second time: not one case ran, so there are no pictures
        verdict = "stop" if setup_broken else verdict
        close_gate(wave, a.gate, verdict, a.report, a.line)
        record(m, a.gate, verdict, a, ops)
        silent_draft = a.gate == "greptile" and verdict in ("none", "unknown") and ops.stage(m, "pr", "draft")
        if verdict in ("pass", "skipped", "none", "unknown") and not silent_draft:
            set_pass(m, a.gate, wave["head"], ops)
        if a.gate == "precheck" and "ui_review" in wave["open"]:
            if not setup_broken and after_precheck(verdict, doc):
                wave["gates"]["ui_review"] = {"at": state.now()}
            else:
                close_gate(wave, "ui_review", "skipped", line="no pictures; the UI check from the code stands")
                if verdict in ("pass", "skipped"):
                    set_pass(m, "ui_review", wave["head"], ops)
        state.save(a.slug, a.id, m)
        return show(a, m, ops)


def cmd_result(a, _, ops):
    with locked(a, ops) as m:
        return show(a, m, ops)


def cmd_accept(a, _, ops):
    """The owner accepts what the card shows. A review without its own yes goes to the build with his words, as today."""
    with locked(a, ops) as m:
        wave = wave_of(m, ops)
        word, gates = outcome(wave, head_of(m, ops))
        if word != "card":
            return show(a, m, ops)
        if wave["results"].get("review", {}).get("verdict") == "failed":
            raise ops.Refused("the review has no verdict: run it again (wave-again --gate review)")
        for g in gates:
            if g == "review":
                wave["results"][g].update(verdict="fix", text="Accept as is")
            else:
                wave["results"][g]["verdict"] = "accepted"
                set_pass(m, g, wave["head"], ops)
                if g == "precheck" and (wave["results"].get("ui_review") or {}).get("verdict") == "skipped":
                    set_pass(m, "ui_review", wave["head"], ops)  # he accepts that there are no pictures
        state.save(a.slug, a.id, m)
        return show(a, m, ops)


def cmd_again(a, _, ops):
    """The owner says "Check again": one gate opens again on the same commit; the other verdicts stay."""
    with locked(a, ops) as m:
        wave = wave_of(m, ops)
        if wave.get("end") or a.gate not in wave["results"]:
            raise ops.Refused(f"{a.gate} has no verdict in a wave that runs")
        gates = [a.gate] + (["ui_review"] if a.gate == "precheck" and "ui_review" in wave["results"] else [])
        for g in gates:
            wave["results"].pop(g)
            st, _, passed = ops.gate_fields(m, g)
            st.pop(passed, None)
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
        word, _ = outcome(wave, head_of(m, ops))
        if word not in ("fix", "card"):
            raise ops.Refused(f"the wave has nothing to fix ({word})")
        gates = to_fix(wave)
        diff = os.path.join(ops.files_dir(a), "precheck-fixes.diff")
        line = said(wave, gates) + (f"; fixes diff {diff}" if "precheck" in gates and os.path.isfile(diff) else "")
        texts = [wave["results"][g].get("text") for g in gates] + [a.user_text]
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
    code = ops.cmd_greptile_wait(a, m)
    if code == 6:
        code = ops.cmd_greptile_wait(a, m)
    print({0: "wrote", 4: "none"}.get(code, "unknown") + f" {head}")
    return code


# ---------- one precheck on several devices: the files ----------
CASE_HEAD = re.compile(r"^### (VC-\d+)\b[ \t]*(.*)$", re.M)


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


def cmd_split(a, _, ops):
    """{"parts": [{"part", "cases"}]}; an empty list = one worker for the whole precheck, as without this command."""
    with locked(a, ops) as m:
        at, p = open_precheck(m, ops), parts_file(a, ops)
        saved = read_json(p)
        if not isinstance(saved, dict) or saved.get("at") != at:
            text = ""
            with contextlib.suppress(OSError), open(os.path.join(ops.files_dir(a), "cases.md"), encoding="utf-8") as f:
                text = f.read()
            titles = {}
            for vc, title in CASE_HEAD.findall(text):
                titles.setdefault(vc, title.strip())
            n = 1 if ops.stage(m, "precheck", "walk") == "changed" else read_config()["live_devices"]
            parts = split(list(titles), n) if n > 1 else []
            parts = parts if len(parts) > 1 else []
            saved = {"at": at, "parts": [{"part": k, "cases": [{"id": i, "title": titles[i]} for i in ids], "done": False}
                                         for k, ids in enumerate(parts, 1)]}
            state.write_json(p, saved)
        print(json.dumps({"parts": [{"part": x["part"], "cases": " ".join(c["id"] for c in x["cases"]), "done": x["done"]}
                                    for x in saved["parts"]]}))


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
        state.write_json(out, join([{**x, "doc": read_json(os.path.join(d, f"precheck-part-{x['part']}.json")) if x["good"] else None}
                                    for x in saved["parts"]]))
        print(f"joined: {out}")


# ---------- the PR of a wave ----------
EARLY_BODY = "The checks of this change still run. The full description follows when they have passed.\n"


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
    with locked(a, ops) as fresh:  # stored before the PR exists: Greptile's silence is judged by it
        fresh.setdefault("stages", {}).setdefault("pr", {})["draft"] = draft
        state.save(a.slug, a.id, fresh)
    return draft


def gh(ops, *args):
    r = ops.subprocess.run(["gh", *args], capture_output=True, text=True)
    if r.returncode != 0:
        raise ops.Failed(r.returncode, (r.stderr + r.stdout).strip())
    return r.stdout.strip()


def cmd_pr_text(a, m, ops):
    """The reviewer's pr-body.md on the PR that is open already: title and body, nothing else."""
    n, repo, d = ops.pr_number(m), m.get("owner_repo") or "", ops.files_dir(a)
    if not ops.OWNER_REPO.fullmatch(repo) or ".." in repo or not n.isdigit():
        raise ops.Refused(f"bad owner_repo {repo!r} or PR number {n!r}")
    _, title = ask(ops, ops.cmd_pr_split, a, m, scope=a.scope)
    # not `gh pr edit`: it also reads the projects of the PR, and fails without that right
    gh(ops, "api", "-X", "PATCH", f"repos/{repo}/pulls/{n}", "-f", f"title={title}", "-F", f"body=@{os.path.join(d, 'pr-body-rest.md')}", "--silent")
    print(title)


def cmd_pr_ready(a, _, ops):
    """Only after the wave has passed on the newest commit. `greptile` = it was silent on the draft: ask it once more."""
    with locked(a, ops) as m:
        wave, head = wave_of(m, ops), head_of(m, ops)
        word, gates = outcome({**wave, "end": "" if wave.get("end") == "pass" else wave.get("end")}, head)
        if word != "pass":
            raise ops.Refused(f"the wave has not passed on the newest commit ({word} {', '.join(gates)})".replace(" )", ")"))
        if m.get("stack"):
            raise ops.Refused("still built on missions that are not merged: the PR stays a draft")
        pr, n = m["stages"]["pr"], ops.pr_number(m)
        if pr.get("draft"):
            gh(ops, "pr", "ready", n, "--repo", m.get("owner_repo") or "")
            pr["draft"] = False
        # its silence on a draft was not stored as a pass; read from the state, so a restart says the same
        ask_again = (wave["results"].get("greptile") or {}).get("verdict") in ("none", "unknown") and pr.get("passed_head") != wave["head"]
        wave["end"] = "pass"
        state.save(a.slug, a.id, m)
        print("greptile: the PR is ready; Greptile wrote nothing on the draft: run wave-start" if ask_again else "ready")


def add_commands(sub, ops):
    """The parsers of this file; returns {name: function(a, m)} for the missions, and the config command apart."""
    sub.add_parser("wave-config").add_argument("pairs", nargs="*", metavar="name=value")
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
    add("pr-text", cmd_pr_text, ("--scope", need))
    add("pr-ready", cmd_pr_ready)
    return out
