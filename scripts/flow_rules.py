#!/usr/bin/env python3
"""Rules of the mission flow that need no model (design 2026-12-22 ask early, check early). Pure functions, stdlib only.

  spec_choices(text)          the [HIGH] assumptions of a spec as questions with answers
  compare_answer(choices, t)  which marked answers the owner changed
  precheck_verdict(doc)       go on, retry or stop after a dev precheck, and what was not checked
  change_kind(files, merges)  what a fix changed: nothing, docs, merge, tests, ui or logic
  gate_rule(gate, kind)       does this gate run again for that kind of change
  proved_head(m)              the head on which every gate of the mission has passed
"""
import re

import quality_gates

# ---------- choices of a spec ----------
PART_RE = re.compile(r"\s+[—–]\s+(?=(?:other|why|source)\s*:)", re.I)
KEEP = "Keep the marked answers"


def spec_choices(text):
    """[{id, topic, marked, others, why}] for each [HIGH] assumption.
    Form: A3. [HIGH] <topic> → <marked answer> — other: <answer> | <answer> — why: ... — source: ..."""
    out = []
    for line in quality_gates.assumption_text(text).splitlines():
        m = quality_gates.ASSUMPTION_LINE_RE.match(line)
        if not m:
            continue
        rest = m.group(2).strip()
        tag = quality_gates.RISK_TAG_RE.search(rest)
        if not tag or tag.group(1).upper() != "HIGH":
            continue
        head, *parts = PART_RE.split(quality_gates.RISK_TAG_RE.sub("", rest, count=1).strip(" *:"))
        named = {}
        for p in parts:
            key, _, value = p.partition(":")
            named.setdefault(key.strip().lower(), value.strip())
        topic, arrow, marked = (x.strip() for x in head.partition("→"))
        out.append({
            "id": m.group(1),
            "topic": topic,
            "marked": marked if arrow and marked else "As written",
            "others": [o.strip() for o in named.get("other", "").split("|") if o.strip()],
            "why": named.get("why", ""),
        })
    return out


def choice_form_errors(text):
    """[HIGH] assumptions that the owner cannot answer on a card: no "topic → answer", no other answer, or an id
    that two lines share (his answer names the id)."""
    found = spec_choices(text)
    ids = [c["id"] for c in found]
    return [f"{c['id']}: write \"<topic> → <marked answer> — other: <answer> | <answer>\"" for c in found
            if c["marked"] == "As written" or not c["others"]] + \
        [f"{i}: two [HIGH] lines have this number; number them on through all tickets" for i in sorted(set(ids)) if ids.count(i) > 1]


def _norm(s):
    return re.sub(r"\s+", " ", (s or "")).strip(" .").lower()


AGREE_RE = re.compile(r"^(?:ok(?:ay)?|yes|fine|good|keep|keep (?:them|all|it)|go|go on|go ahead|as marked|all marked|looks good)$")


def compare_answer(choices, answer):
    """{"changed": [{id, topic, was, now}], "text": free words that name no choice}. Both empty = as marked."""
    by_id = {c["id"]: c for c in choices}
    changed, free = [], []
    for line in (answer or "").splitlines():
        line = line.strip()
        if line.startswith("Question was:"):  # the next line of the inbox message, copied too far
            break
        if not line or _norm(line) == _norm(KEEP) or AGREE_RE.match(_norm(line).rstrip("!")):
            continue
        m = re.match(r"^(A\d+)\s*[:.→-]+\s*(.+)$", line)
        c = by_id.get(m.group(1)) if m else None
        if not c:
            free.append(line)
        elif _norm(m.group(2)) != _norm(c["marked"]):
            changed.append({"id": c["id"], "topic": c["topic"], "was": c["marked"], "now": m.group(2).strip()})
    return {"changed": changed, "text": "\n".join(free)}


# ---------- precheck ----------
PASS, FAIL = ("passed", "pass", "green"), ("failed", "fail", "red")


def _word(v):
    return str(v or "").strip().lower()


def _line(v, n=220):
    s = re.sub(r"\s+", " ", str(v or "")).strip()
    return s if len(s) <= n else s[:n - 3] + "..."


def _case_name(c):
    return _line(c.get("title") or c.get("expected") or c.get("id") or "a case", 160)


VC_RE = re.compile(r"^(VC-[0-9]+)\b")


def title_counts(rows):
    """May a title name the frozen case? Only when no row has the field vc: a tool that writes vc says itself which rows are frozen."""
    return not any(isinstance(r, dict) and r.get("vc") for r in rows or [])


def vc_of(case, by_title=True):
    """The id of the frozen case that a result row belongs to, or "": its own field, else the start of its id or title."""
    for key in ("vc", "case", "id", "title") if by_title else ("vc", "case", "id"):
        m = VC_RE.match(str(case.get(key) or "").strip())
        if m:
            return m.group(1)
    return ""


def red_is_older(doc, cases, older):
    """Is each reason that the tool gives for RED about an older defect, or about a case that did not run (that one is
    on the list "not checked")? No reasons at all: the older failures are the only failures, so they are the reason."""
    explained = older + [c for c in cases if _word(c.get("result")) not in PASS + FAIL]
    names = {str(c.get(k)).strip() for c in explained for k in ("vc", "id", "case", "title") if str(c.get(k) or "").strip()}
    reasons = [str(r) for r in doc.get("gateReasons") or doc.get("gate_reasons") or []]
    return all(any(re.search(rf"(?<![\w-]){re.escape(n)}(?![\w-])", r) for n in names) for r in reasons)


def precheck_verdict(doc, frozen=(), failed_before=()):
    """{"next": "go"|"retry"|"stop", "why": one line, "passed", "failed", "not_checked": [lines]} from precheck.json or
    autogate.json. stop = a defect (a failed case, a unit test that fails on the head, gate RED) or an empty result.
    retry = live cases were planned and not one passed: the setup is broken (login, test data, stack, app start).
    Replayed on 58 real stops: with no live pass the owner asked for a retry or a fix 9 of 12 times.
    With live cases: frozen = [(id, title)] that must have a row, else they are "not checked"; failed_before = ids that
    failed before the mission: such a failure does not stop."""
    doc = doc if isinstance(doc, dict) else {}
    cases = [c for c in doc.get("cases") or [] if isinstance(c, dict)]
    units = [u for u in doc.get("unit") or [] if isinstance(u, dict)]
    by_title = title_counts(cases)
    failed = [c for c in cases if _word(c.get("result")) in FAIL]
    older = [c for c in failed if vc_of(c, by_title) in failed_before and vc_of(c, by_title)]
    failed = [c for c in failed if c not in older]
    passed = [c for c in cases if _word(c.get("result")) in PASS]
    bad_units = [u for u in units if _word(u.get("head")) in FAIL]
    not_checked = []
    for c in cases:
        if _word(c.get("result")) not in PASS + FAIL:
            why = _line(c.get("reason") or c.get("error") or "")
            not_checked.append(_case_name(c) + (f" — {why}" if why else ""))
    for x in (doc.get("notVerified") or []) + (doc.get("notCovered") or []):
        if isinstance(x, dict):
            x = _line(x.get("item") or x.get("text") or "") + (f" — {_line(x.get('reason'))}" if x.get("reason") else "")
        if _line(x) and _line(x) not in not_checked:
            not_checked.append(_line(x))
    seen = {vc_of(c, by_title) for c in cases}
    not_checked += [_line(f"{cid} {title}", 160) + " — no result" for cid, title in frozen if cid not in seen]
    live = [c for c in cases if _word(c.get("surface") or c.get("platform")) not in ("unit", "api")]
    counts = f"{len(passed)} passed, {len(failed)} failed, {len(not_checked)} not checked" + \
        (f", {len(older)} failed before AND after this change" if older else "")
    nxt = "stop"
    if failed:
        why = f"{counts}; failed: {_case_name(failed[0])}"
    elif bad_units:
        why = f"{counts}; {len(bad_units)} unit test(s) fail on the head"
    elif _word(doc.get("gate")) in FAIL and not (older and red_is_older(doc, cases, older)):
        why = f"{counts}; the tool says RED"
    elif live and not any(_word(c.get("result")) in PASS for c in live):
        nxt, why = "retry", f"{counts}; not one of {len(live)} live cases ran: {_line(live[0].get('reason') or live[0].get('error') or 'no reason given')}"
    elif not passed:
        why = f"{counts}; nothing was checked"
    else:
        nxt, why = "go", counts
    return {"next": nxt, "why": why, "passed": len(passed), "failed": len(failed), "not_checked": not_checked}


def still_not_checked(old, doc, new):
    """The list after a run of only some cases: the old items that this run did not pass, then its own."""
    passed = {_case_name(c) for c in (doc if isinstance(doc, dict) else {}).get("cases") or []
              if isinstance(c, dict) and _word(c.get("result")) in PASS}
    is_of = lambda item, name: item == name or item.startswith(name + " — ")  # a case name can hold a dash itself
    return [x for x in old if x not in new and not any(is_of(x, name) for name in passed)] + list(new)


# ---------- which gates run again ----------
# gate -> (stage, prefix of its two fields <prefix>started_head and <prefix>passed_head)
GATE_STAGES = {"review": ("review", ""), "ui_code": ("ui_review", "code_"), "greptile": ("pr", ""),
               "precheck": ("precheck", ""), "ui_review": ("ui_review", ""), "owner_page": ("handoff", "")}
CASE_GATES = ("precheck", "owner_page")  # they also show the frozen cases: another list runs them again
# Only text that no build, no app and no agent reads. Code or config in a "docs" folder is not a doc.
DOC_RE = re.compile(r"(?:^|/)docs/(?:superpowers|plans|preparation|specs)/.*\.(?:md|html|ya?ml|svg|png|jpe?g|gif|webp)$|\.md$", re.I)
PROMPT_RE = re.compile(r"(?:^|/)(?:skills?|agents?|commands|prompts?|rules|assets|content|\.claude|\.agents|\.cursor|\.github)/|(?:^|/)(?:CLAUDE|AGENTS|SKILL|GEMINI)\.md$", re.I)
UI_RE = re.compile(r"(?:^|/)(?:widgets?|screens?|pages?)/|\.(?:tsx|jsx|css|scss)$", re.I)
LOGIC_RE = re.compile(
    r"provider|notifier|controller|service|repositor|store|state|model|schema|rule|polic|access|permission|auth|token|"
    r"secret|payment|billing|migration|api|client|route|util|hook",
    re.I,
)


def file_kind(path):
    if DOC_RE.search(path) and not PROMPT_RE.search(path):  # before the test rule: docs/**/specs/ is not a test folder
        return "docs"
    if quality_gates.TEST_PATH_RE.search(path):
        return "tests"
    return "ui" if UI_RE.search(path) and not LOGIC_RE.search(path) else "logic"


def change_kind(files, merges=0):
    """files = changed by the mission's own commits; merges = number of merges of the base."""
    kinds = {file_kind(f) for f in files}
    for k in ("logic", "ui"):
        if k in kinds:
            return k
    if merges:
        return "merge"
    if "tests" in kinds:
        return "tests"
    return "docs" if kinds else "nothing"


RUNS_AGAIN = {
    "nothing": (), "docs": (),
    "merge": ("review",), "tests": ("review",),
    "ui": tuple(GATE_STAGES),
    "logic": tuple(GATE_STAGES),
}


def gate_rule(gate, kind):
    """"skip", "changed" (precheck: only the changed screens) or "all"."""
    if gate not in RUNS_AGAIN[kind]:
        return "skip"
    return "changed" if gate == "precheck" and kind == "ui" else "all"


# ---------- is a mission proved ----------
def needed_gates(m):
    """The gates that every mission of this kind passes; the UI checks have a rule of their own."""
    stages = m.get("stages") or {}
    out = ["review", "greptile"] + (["precheck"] if m.get("ticket") or m.get("tickets") else [])
    # only the fast lane skips the page, in step 8b.2 of each round; a mission that was moved to the full lane needs it
    if (stages.get("handoff") or {}).get("status") != "skipped" or m.get("risk_tier") != "fast":
        out.append("owner_page")
    return out


def missing_gates(m, head, covers=None, page_may_fail=False, ui=None):
    """What is not proved on this head, as names; [] = everything. covers(gate, seen, head) says that a pass on `seen` is still valid
    on `head` (gate-needed skips that gate); without it only a pass on the same head counts. page_may_fail: an owner page that
    failed on this code (stages.handoff.page_failed, started_head) is not missing, because the owner then gets the card without it. ui: does the change have a
    UI file now (ui-changed)? A stored "skipped" can be of an older round. None = nobody asked: the stored word counts."""
    m = m if isinstance(m, dict) else {}
    stages, wave, out = m.get("stages") or {}, m.get("wave") or {}, []
    of = lambda name: stages.get(name) or {}
    live_on, build = (m.get("flow") or {}).get("live_cases") is True, of("build")
    if m.get("stage") in ("done", "aborted"):
        out.append("the mission is closed")
    if m.get("stage") == "build" or build.get("status") == "active":
        out.append("the build")
    if m.get("pr_closed"):
        out.append("an open pull request")
    if m.get("choices_pending"):
        out.append("a changed early choice")
    if wave and wave.get("end") in (None, "", "fix"):  # a check still runs, or one result, also a wish of the owner, is no pass
        bad = [g for g, r in (wave.get("results") or {}).items() if r.get("verdict") not in ("pass", "skipped", "none", "unknown", "accepted")]
        if wave.get("open") or bad or wave.get("end") == "fix":
            out.append(f"the wave of checks ({', '.join([*(wave.get('open') or []), *bad]) or 'its fix round'})")
    fits = lambda gate, seen: bool(seen) and (seen == head or bool(covers and covers(gate, seen, head)))
    if live_on:  # a loop that is done with no head: no case could run, then the precheck is the proof
        seen = build.get("live_passed_head")
        if build.get("live") not in ("done", "skipped") or (build["live"] == "done" and seen and not fits("precheck", seen)):
            out.append("the live loop")
    frozen, passed, needed = (m.get("cases_hash") or "") if live_on else "", {}, needed_gates(m)
    optional = [g for g in ("owner_page",) if g not in needed] + (["ui_code", "ui_review"] if ui is False else [])  # a start of these says nothing
    for gate, (stage, prefix) in GATE_STAGES.items():
        st = of(stage)
        same_list = gate not in CASE_GATES or not frozen or st.get("cases_hash") == frozen
        passed[gate] = not st.get(prefix + "started_head") and same_list and fits(gate, st.get(prefix + "passed_head"))
        excused = gate == "owner_page" and page_may_fail and st.get("page_failed") is True and fits(gate, st.get("started_head"))
        if not excused and not passed[gate] and gate not in optional and (gate in needed or st.get(prefix + "started_head")):
            out.append(gate)
    # no UI file changed; or the pictures passed; or there was no new picture and the check from the code passed
    pictures = of("ui_review").get("status")
    if not (ui is False or (ui is None and pictures == "skipped") or passed["ui_review"] or (pictures == "done" and passed["ui_code"])) and "ui_review" not in out:
        out.append("ui_review")
    return out


def proved_head(m, covers=None, ui=None):
    """The head on which every gate that the mission needs has passed, else ""; covers and ui as in missing_gates."""
    m = m if isinstance(m, dict) else {}
    heads = []
    for gate in needed_gates(m):  # the review first: every change that counts runs it again
        stage, prefix = GATE_STAGES[gate]
        heads.append(((m.get("stages") or {}).get(stage) or {}).get(prefix + "passed_head") or "")
    return next((h for h in dict.fromkeys(heads) if h and not missing_gates(m, h, covers, ui=ui)), "")
