#!/usr/bin/env python3
"""One wave of checks (design 2026-12-23, part 4a): review, UI check from the code, Greptile and precheck start together
on one commit, the UI/UX review follows the precheck, and the coordinator acts once, when all have ended.

First the rules (pure functions), then the commands of mission_ops.py that use them; `ops` is that module.
State: m["wave"] = {"head", "at", "open": [gates that run], "gates": {gate: {"at", "again"}},
                    "results": {gate: {"verdict", "report", "line", "text"}}, "end": "" while it runs}.
The coordinator steps are in skills/pipeline/references/wave.md.
"""
import re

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


def belongs(m, wave, dispatch):
    """Did this worker start in this wave? Its lane says when; a worker of an earlier wave saw an older commit."""
    for e in m.get("events") or []:
        lane = e.get("lane") if isinstance(e, dict) else None
        if dispatch and isinstance(lane, dict) and lane.get("phase") == "start" and lane.get("dispatch") == dispatch:
            return (seconds(e.get("at")) or 0) >= (seconds(wave.get("at")) or 0)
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
    out, cases, red = {}, [], False
    for part in parts:
        doc = part.get("doc") if isinstance(part.get("doc"), dict) else None
        rows = [{**c, "runFolder": part.get("folder") or ""} for c in (doc or {}).get("cases") or [] if isinstance(c, dict)]
        why = "the run left no result for this case" if doc else part.get("why") or "this part of the run left no result"
        cases += rows + [{"id": c["id"], "title": c.get("title") or c["id"], "result": "not-run", "reason": why}
                         for c in part["cases"] if not any(_is_case(r, c["id"]) for r in rows)]
        red = red or str((doc or {}).get("gate") or "").strip().lower() in flow_rules.FAIL
        out = _merge(out, {k: v for k, v in (doc or {}).items() if k not in ("cases", "gate")}, "")
    out["cases"] = cases
    v = flow_rules.precheck_verdict({**out, "gate": "RED" if red else ""})
    out["gate"] = "RED" if red or v["failed"] or (v["next"] == "stop" and v["passed"]) else \
        "GREEN" if v["next"] == "go" and not v["not_checked"] else "BLOCKED"
    return out
