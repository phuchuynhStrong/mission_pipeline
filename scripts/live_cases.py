#!/usr/bin/env python3
"""Rules of the live cases (design 2026-12-23, part 3). No model. mission_ops.py is the only caller.

  config      which app gets live cases, its logins and its driver: ROOT/live-cases.json, no default in this repo
  needed      may this mission have live cases, and why not
  results     rows of a worker -> one row for each frozen case; a row counts only for the text it was made with
  base table  what goes back to the case writer, what failed before the mission, what the setup could not run
  loop        fix, full, pass or bench; its limits
  proof       the table with the pictures inside the file
"""
import base64
import html
import json
import os
import re
import subprocess
import tempfile

import flow_rules
import gates
import quality_gates
import state

CONFIG = "live-cases.json"
CASES = "cases.md"
FROZEN = "cases-frozen.md"  # the script's own copy of the last frozen list
NEXT = "cases-frozen-next.md"  # a new copy, until the state has its hash
CASES_MAX, CASES_MAX_FAST = 24, 6
MINUTES = {"prover": 45, "writer": 20}  # how long a build can wait for them; the config can say another number
PROVER_TOTAL = 120  # minutes of all provers of one mission together


def read_config(root):
    """{"repo", "app", "shared", "roles", "driver", "prover_minutes", "writer_minutes"} or None: no file, a bad file or no repo, app or role."""
    try:
        with open(os.path.join(root, CONFIG), encoding="utf-8") as f:
            raw = json.load(f)
    except (OSError, ValueError):
        return None
    if not isinstance(raw, dict):
        return None
    names = lambda key: [x for x in raw.get(key) or [] if isinstance(x, str) and x] if isinstance(raw.get(key) or [], list) else []
    word = lambda key: raw.get(key) if isinstance(raw.get(key), str) else ""
    cfg = {"repo": word("repo"), "app": word("app").strip("/"), "shared": names("shared"), "roles": names("roles"),
           "driver": word("driver")}
    for role, minutes in MINUTES.items():
        value = raw.get(f"{role}_minutes")
        cfg[f"{role}_minutes"] = value if isinstance(value, int) and not isinstance(value, bool) and value > 0 else minutes
    return cfg if cfg["repo"] and cfg["app"] and cfg["roles"] else None


def case_limit(m):
    return CASES_MAX_FAST if m.get("risk_tier") == "fast" else CASES_MAX


def write_problem(cfg):
    """Why this config cannot be used, or ""."""
    if not cfg["repo"] or "/" in cfg["repo"]:
        return "--repo wants the folder name of the repo"
    if not cfg["app"] or ".." in cfg["app"].split("/"):
        return "--app wants the folder of the app in the repo"
    if not cfg["roles"] or not all(re.fullmatch(r"[a-z][a-z0-9-]*", r) for r in cfg["roles"]):
        return "--role wants one or more names of logins (a-z, 0-9, -)"
    if any(cfg[f"{role}_minutes"] < 1 for role in MINUTES):
        return "a time limit is one minute or more"
    return ""


# ---------- may this mission have live cases ----------
NAMES_HEAD = re.compile(rf"^##\s+{quality_gates.HEADING_NUMBER}Names\b", re.I)
NAME_LINE = re.compile(r"^(app|server|screen|route|label):\s*(\S.*)$")  # the case writer reads this section: names, no behaviour
NAME_MAX = 80


def names_section(spec_text):
    """The text under "## Names", up to the next heading of any level."""
    out, on = [], False
    for line in (spec_text or "").splitlines():
        if on and re.match(r"^\s{0,3}#{1,6}(\s|$)", line):
            break
        if on:
            out.append(line)
        elif NAMES_HEAD.match(line):
            on = True
    return "\n".join(out).strip()


def names_of(section):
    """{"app": [folders], "server": ["yes"|"no"], "screen": [...], "route": [...], "label": [...]}"""
    out = {"app": [], "server": [], "screen": [], "route": [], "label": []}
    for line in section.splitlines():
        hit = NAME_LINE.match(line.strip())
        if hit:
            value = hit.group(2).strip()
            out[hit.group(1)] += [x.strip().strip("`/") for x in value.split(",") if x.strip().strip("`/")] if hit.group(1) == "app" else [value]
    return out


def names_errors(section):
    if not section:
        return ["no section '## Names'"]
    errors = []
    for line in filter(None, (x.strip() for x in section.splitlines())):
        hit = NAME_LINE.match(line)
        key, value = hit.groups() if hit else ("", "")
        if not hit:
            errors.append(f"not a line 'app:', 'server:', 'screen:', 'route:' or 'label:': {line[:NAME_MAX]}")
        elif len(value) > NAME_MAX and key != "app":
            errors.append(f"longer than {NAME_MAX} characters, write only the name: {line[:NAME_MAX]}")
        elif (key == "server" and value not in ("yes", "no")) or (key == "route" and not re.fullmatch(r"/\S*", value)) or \
                (key == "app" and ".." in value):
            errors.append(f"wrong value: {line}")
    names = names_of(section)
    if not names["screen"]:
        errors.append("no line 'screen: <name>'; write 'screen: none' when the user sees no change")
    elif "none" in names["screen"] and len(names["screen"]) > 1:
        errors.append("'screen: none' and the name of a screen")
    return errors + ([] if names["app"] else ["no line 'app: <folder>[, <folder>]'"]) + \
        ([] if names["server"] else ["no line 'server: yes' or 'server: no'"])


def under(path, folder):
    folder = folder.strip("/")
    return path == folder or path.startswith(folder + "/")


def needed(cfg, slug, m, section, files):
    """(yes or no, one line why). files = changed files of the branch; none before the build."""
    if not cfg:
        return False, "no app is configured for live cases"
    if m.get("mode") == "plan":
        return False, "plan mode builds nothing"
    if slug != cfg["repo"]:
        return False, "the mission is not in the repo of the configured app"
    errors = names_errors(section)
    if errors:
        return False, f"the spec cannot be read by the script: {'; '.join(errors)}"
    names = names_of(section)
    folders = names["app"]
    if "yes" in names["server"]:
        return False, "it changes server code"
    code = [f for f in files if flow_rules.file_kind(f) not in ("docs", "tests")]  # also config and project files
    for what in (folders, code):
        other = [f for f in what if not any(under(f, ok) for ok in [cfg["app"], *cfg["shared"]])]
        if other:
            return False, f"it changes {other[0]}, outside of the configured app"
    if not any(under(f, cfg["app"]) for f in folders) or (code and not any(under(f, cfg["app"]) for f in code)):
        return False, "it does not change the configured app"
    if names["screen"] == ["none"]:
        return False, "it has no screen"
    return True, "it changes only the configured app"


# ---------- a second freeze ----------
def freeze_errors(old, new, writer, named, choices, free_text):
    """[(code, message)]: what the new list may not do to the frozen one. named = ids of the task of the case writer;
    choices = ids of the choices that the owner changed; free_text = the owner also wrote other words."""
    by_id, errors = {c["id"]: c for c in new}, []
    for c in old:
        now = by_id.get(c["id"])
        if now is None:
            errors.append(("CASES-REMOVED", f"{c['id']} is gone: a case is rewritten, only the owner removes one"))
        elif gates.case_key(now) != gates.case_key(c):
            source = now["source"]
            by_choice = writer == "choices" and (source in {f"choice {x}" for x in choices} or (free_text and source == "owner"))
            if not (by_choice or (writer in ("rewrite", "wrong") and c["id"] in named)):
                errors.append(("CASES-CHANGED", f"{c['id']} changed, but the task did not name it"))
    return errors


def without_case(text, case):
    """cases.md without this case: its lines go, and "Not covered" says who removed it. A family that has no case any
    more gets its reason line, so that the gate still passes."""
    lines = text.split("\n")
    start = next(i for i, x in enumerate(lines) if re.match(rf"^### {case['id']}(\s|$)", x))
    end = next((i for i in range(start + 1, len(lines))
                if gates.HEADING.match(lines[i]) or re.match(r"^- no \w+ case:|^<!-- cases:end", lines[i])), len(lines))
    lines = lines[:start] + lines[end:]
    left, reasons = gates.parse_cases("\n".join(lines))[1:3]
    at = next(i for i, x in enumerate(lines) if gates.NOT_COVERED.match(x))
    lines.insert(at + 1, f"- {case['id']} {case['title']}: removed by the owner")
    if case["family"] in ("error", "permission", "empty") and case["family"] not in reasons and \
            not any(c["family"] == case["family"] for c in left):
        lines[at:at] = [f"- no {case['family']} case: removed by the owner", ""]
    return "\n".join(lines)


def lane_minutes(events, role, now, skip=""):
    """Minutes of all lanes of a role, a lane that still runs up to now. The lanes are in the mission, so a restart counts nothing twice."""
    began, total = {}, 0.0
    for e in events or []:
        lane = e.get("lane") if isinstance(e, dict) else None
        if not isinstance(lane, dict) or lane.get("role") != role or lane.get("dispatch") == skip:
            continue
        at = state.ms_of(e.get("at") or "")
        if lane.get("phase") == "start":
            began[lane.get("dispatch")] = at
        elif began.get(lane.get("dispatch")) and at:
            total += at - began.pop(lane.get("dispatch"))
    return (total + sum(now * 1000 - at for at in began.values() if at)) / 60000


# ---------- results: one row for each frozen case ----------
class BadResult(Exception):
    pass


ORDER = {"pass": 0, "blocked": 1, "fail": 2}  # two rows for one case: the worst one counts


def result_word(v):
    w = str(v or "").strip().lower()
    return "pass" if w in flow_rules.PASS else "fail" if w in flow_rules.FAIL else "blocked"


def picture_of(row, folder):
    """The last picture that a row names (the end of the case), as a full path; "" when there is none."""
    found = []

    def look(v):
        if isinstance(v, str) and v.lower().endswith((".png", ".jpg", ".jpeg")):
            found.append(v)
        for x in v.values() if isinstance(v, dict) else v if isinstance(v, list) else []:
            look(x)

    if row.get("picture"):
        look(row["picture"])
    if not found:
        look(row)
    paths = [p for p in (os.path.join(folder, f) for f in found) if os.path.isfile(p)]
    return os.path.realpath(paths[-1]) if paths else ""


def rows_of(doc, cases, folder, commit, at=0.0):
    """{id: row} from the result file of a worker. A row with an id that is not frozen is an error, not a pass."""
    rows = doc.get("cases") if isinstance(doc, dict) else None
    if not isinstance(rows, list) or not rows or not all(isinstance(r, dict) for r in rows):
        raise BadResult('want {"cases": [{"case": "VC-01", "result": "pass|fail|blocked", "reason": "..."}]}')
    keys, out, start = {c["id"]: gates.case_key(c) for c in cases}, {}, folder
    walks = [w for w in doc.get("walks") or [] if isinstance(w, dict) and w.get("id")]  # the first precheck tool has its shots there
    by_title = flow_rules.title_counts(rows)
    for r in rows:
        cid = flow_rules.vc_of(r, by_title)
        walk = next((w for w in walks if w["id"] in (r.get("id"), cid)), {})
        if cid not in keys:
            raise BadResult(f"{cid or 'a row with no case id'} is not a frozen case")
        folder = r.get("runFolder") or start  # a precheck in parts: each part has a folder of its own
        row = {"key": keys[cid], "result": result_word(r.get("result")), "commit": commit, "at": at,
               "reason": str(r.get("reason") or r.get("error") or ""), "records": r.get("records") or [],
               "picture": picture_of(r, folder) or picture_of(walk, folder)}
        if cid not in out or ORDER[row["result"]] > ORDER[out[cid]["result"]]:
            out[cid] = row
    return out


def valid(rows, cases):
    """The rows that were made with the text that the case has now."""
    keys = {c["id"]: gates.case_key(c) for c in cases}
    return {cid: r for cid, r in (rows or {}).items() if isinstance(r, dict) and r.get("key") == keys.get(cid)}


def read_json(path):
    try:
        with open(path, encoding="utf-8") as f:
            doc = json.load(f)
    except (OSError, ValueError):
        return {}
    return doc if isinstance(doc, dict) else {}


# ---------- start again on a new branch (stack-restart) ----------
RUN_FILES = ("base-run.json", "base-part.json", "base-gaps.md", "live-run.json", "live-part.json", "precheck-cases.json", "proof-table.html")


def start_again(m):
    """The fields of an old branch. The frozen list stays, because the spec is the same. Nothing that a run found stays."""
    stages = m.setdefault("stages", {})
    old, frozen = stages.get("preflight") or {}, bool(m.get("cases_hash"))
    writing = old.get("status") == "active" and old.get("writer") not in (None, "", "done")
    keep = {k: old[k] for k in ("choices", "removed", "notes") if old.get(k)}
    if frozen or writing:
        keep.update({k: old[k] for k in ("writer", "named", "writer_try") if k in old})
    if frozen and old.get("writer") != "choices":  # "rewrite" and "wrong" came from runs of the old code
        keep.update(writer="done", **({"named": ""} if "named" in old else {}))
    stages["preflight"] = {"status": "active" if frozen or writing else "skipped", **keep}


# ---------- base run ----------
def base_table(cases, rows, rewritten):
    """{"ok", "rewrite", "already", "before", "bench"} -> case ids (design: table of the base run).
    A result that is not what the `base` line says goes to the case writer one time: the case or its line can be wrong.
    rewritten = it had that chance: then the case is only named on the owner page."""
    out = {"ok": [], "rewrite": [], "already": [], "before": [], "bench": []}
    have = valid(rows, cases)
    for c in cases:
        result = have.get(c["id"], {}).get("result", "blocked")
        if result == "blocked":
            kind = "bench"
        elif c["base"] == "fails":
            kind = "ok" if result == "fail" else "already" if rewritten else "rewrite"
        else:
            kind = "ok" if result == "pass" else "before" if rewritten else "rewrite"
        out[kind].append(c["id"])
    return out


# ---------- live loop ----------
FIXES_MAX, ROUNDS_MAX, FULLS_MAX = 3, 5, 3  # FULLS_MAX: "run them on the last commit" this often in a row ends the loop


def newest(check, live):
    """(the row of the precheck or {}, the live row). A newer live run takes the place of an older precheck result when one of the
    two is a failure: the app changed after that check."""
    check, live = check or {}, live or {}
    if check and live and live.get("at", 0) > check.get("at", 0) and "fail" in (live.get("result"), check.get("result")):
        return {}, live
    return check, live


def add_round(run, rows, before):
    """Put the rows of one run into the loop file and count: a run with a failure is a round, a failed case after
    a failure was fixed one time. A case with a new text starts its own count again."""
    have = run.setdefault("cases", {})
    failed = False
    for cid, row in rows.items():
        old = have.get(cid) or {}
        fails = old.get("fails", 0) if old.get("key") == row["key"] else 0
        if row["result"] == "fail" and cid not in before:
            fails, failed = fails + 1, True
        have[cid] = {**row, "fails": fails, "session": run.get("session", 1)}
    run["failures"] = run.get("failures", 0) + (1 if failed else 0)
    return run


def loop_state(run, cases, before, head, all_again):
    """("stop"|"fix"|"full"|"pass"|"bench", case ids). before = cases that failed before the mission: they never block.
    all_again = every case must have run on this head; else an older pass stays valid."""
    have = valid(run.get("cases"), cases)
    bad = [c["id"] for c in cases if have.get(c["id"], {}).get("result") == "fail" and c["id"] not in before]
    stuck = [cid for cid in bad if have[cid].get("fails", 0) > FIXES_MAX]
    if stuck:
        return "stop", stuck
    if bad:
        return ("stop" if run.get("failures", 0) >= ROUNDS_MAX else "fix"), bad
    mine = [cid for cid, r in have.items() if r.get("session") == run.get("session", 1)]
    old = [c["id"] for c in cases if c["id"] not in have
           or ((all_again or c["id"] in mine) and have[c["id"]].get("commit") != head)]
    if old or not mine:
        return "full", old or [c["id"] for c in cases]
    if not any(r["result"] == "pass" for r in have.values()):
        return "bench", [c["id"] for c in cases]
    return "pass", []


# ---------- proof table ----------
MARK = ("<!-- live-cases:start -->", "<!-- live-cases:end -->")
THUMB_PX, THUMB_BYTES, PAGE_BYTES = 320, 150_000, 2_500_000  # the inbox keeps a copy of a page of at most 5 MB


STYLE = ("<style>.live-cases{max-width:1100px;margin:24px auto;padding:0 16px;overflow-x:auto}"
         ".live-cases table{border-collapse:collapse;width:100%}.live-cases th,.live-cases td{padding:8px;text-align:left;"
         "vertical-align:top;border-top:1px solid #8886}.live-cases img{max-width:120px;height:auto}</style>")
STYLE_NONCE = re.compile(r"style-src (?:'|&#39;)nonce-([A-Za-z0-9+/=_-]+)")


def thumb(path):
    """A small picture as a data link, or "" when there is no picture that fits."""
    if not path or not os.path.isfile(path):
        return ""
    with tempfile.TemporaryDirectory() as t:
        small = os.path.join(t, "small.jpg")
        try:
            subprocess.run(["sips", "-Z", str(THUMB_PX), "-s", "format", "jpeg", "-s", "formatOptions", "60", path, "--out", small],
                           capture_output=True, timeout=30, check=True)
            src, kind = small, "jpeg"
        except (OSError, subprocess.SubprocessError):  # no sips, or not a picture for it
            src, kind = path, "png" if path.lower().endswith(".png") else "jpeg"
        try:
            with open(src, "rb") as f:
                data = f.read(THUMB_BYTES + 1)
        except OSError:
            return ""
    if len(data) > THUMB_BYTES or data[:2] not in (b"\x89P", b"\xff\xd8"):
        return ""
    return f"data:image/{kind};base64," + base64.b64encode(data).decode()


def proof_rows(cases, base, live, check, removed=()):
    """One dict for each case, the open ones first: a failure, failed before and after, not checked, passed, removed."""
    table = base_table(cases, base, True)
    live, check, out = valid(live, cases), valid(check, cases), []
    for c in cases:
        cid = c["id"]
        now, built = newest(check.get(cid), live.get(cid))
        row = now if now.get("result") in ("pass", "fail") else built if built.get("result") == "fail" else now or built
        result, reason = row.get("result"), row.get("reason") or ""
        if result == "fail":
            old = cid in table["before"]
            rank, word = (1, "Failed before AND after this change") if old else (0, "Failed")
            if old:
                reason = (reason + "; " if reason else "") + "an older defect, or the case is wrong"
        elif result == "pass" and row is now:
            rank, word = 3, "Passed"
        else:
            rank, word = 2, "Not checked"
            if built.get("result") == "pass":
                reason = (reason + "; " if reason else "") + "it passed while the change was built"
        if cid in table["already"]:
            reason = (reason + "; " if reason else "") + "it also passed before the change"
        out.append({"rank": rank, "id": cid, "title": c["title"], "login": c["login"], "state": c["state"], "word": word,
                    "reason": reason, "commit": (row.get("commit") or "")[:10], "picture": now.get("picture") or built.get("picture") or "",
                    "from": "check" if now.get("picture") else "live" if built.get("picture") else ""})
    out += [{"rank": 4, "id": r["id"], "title": r["title"], "login": "", "state": "", "word": "Removed by the owner", "reason": "",
             "commit": "", "picture": "", "from": "removed"} for r in removed]
    return sorted(out, key=lambda r: r["rank"])


def proof_html(rows):
    e, size, body = html.escape, 0, []
    for r in rows:
        link = thumb(r["picture"]) if size < PAGE_BYTES else ""
        size += len(link)
        shot = f'<img src="{link}" alt="{e(r["title"], quote=True)}">' if link else \
            "" if not r["picture"] else "the picture was deleted" if not os.path.isfile(r["picture"]) else "picture too large"
        if r["from"] not in ("check", "removed"):  # only the check is the proof: its worker did not build the change
            shot += ("<br>" if shot else "") + ("<small>picture from the live run; no picture from the check</small>" if r["from"] == "live"
                                                else "no picture from the check")
        said = f'<strong>{e(r["word"])}</strong>' + (f'<br>{e(r["reason"][:300])}' if r["reason"] else "") + \
            (f'<br><small>commit {e(r["commit"])}</small>' if r["commit"] else "")
        body.append("<tr>" + "".join(f"<td>{x}</td>" for x in (
            f'{e(r["title"])}<br><small>{e(r["id"])}</small>', e(r["login"]), e(r["state"]), said, shot)) + "</tr>")
    head = "".join(f"<th>{h}</th>" for h in ("Case", "Login", "State", "Result", "Picture"))
    done = sum(1 for r in rows if r["rank"] == 3)
    return (f'{MARK[0]}\n{STYLE}\n<section class="live-cases">'
            f'<h2>Cases on the running app: {done} of {sum(1 for r in rows if r["rank"] < 4)} passed</h2>\n'
            f'<table><thead><tr>{head}</tr></thead>\n<tbody>' + "\n".join(body) +
            f"</tbody></table></section>\n{MARK[1]}\n")


def put_into(page, table):
    """The page with the table in it, one time: a second run replaces the first."""
    nonce = STYLE_NONCE.search(page)  # a compiled page allows only a style block with its own nonce
    if nonce:
        table = table.replace("<style>", f'<style nonce="{nonce.group(1)}">', 1)
    a, b = page.find(MARK[0]), page.find(MARK[1])
    if 0 <= a < b:
        return page[:a] + table.rstrip("\n") + page[b + len(MARK[1]):]
    at = page.rfind("</main>")
    at = at if at >= 0 else page.rfind("</body>")
    return page[:at] + table + page[at:] if at >= 0 else page + table
