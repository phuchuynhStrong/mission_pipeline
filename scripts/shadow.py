#!/usr/bin/env python3
"""Does the advisor answer as Phuc does? A blind test on stops that he has already answered.

  shadow.py collect [--since ISO]                 # new stops -> ROOT/files/advisor-shadow/<stamp>/; prints its path and the counts
  shadow.py score <folder> [--judged judged.json] # answers/*.jsonl against key.json -> result.json + result.html

It only reads the stops; it writes only in that folder. A stop counts when it opened after the last change of the
profile, Phuc answered it on its card, and the advisor said nothing on it: a profile that was written from an answer
proves nothing on that answer. The cases have no answer and no discussion; key.json has them and no worker may read it.
Exit codes: 0 ok, 3 refused.
"""
import argparse, collections, datetime, html, json, os, random, re, subprocess, sys
from html.parser import HTMLParser

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)  # python3 -I drops the script folder
import state  # noqa: E402

PROFILE = os.path.join(HERE, "..", "skills", "pipeline", "references", "advisor-profile.md")
KEEP = "Keep the marked answers"
PER_WORKER = 30


class Text(HTMLParser):
    BLOCKS = {"p", "div", "tr", "li", "h1", "h2", "h3", "h4", "section", "br", "table", "pre"}

    def __init__(self):
        super().__init__()
        self.out, self.skip = [], 0

    def handle_starttag(self, tag, attrs):
        self.skip += tag in ("script", "style")
        self.out.append("\n" if tag in self.BLOCKS else " | " if tag in ("td", "th") else "")

    def handle_endtag(self, tag):
        if tag in ("script", "style") and self.skip:
            self.skip -= 1

    def handle_data(self, data):
        if not self.skip:
            self.out.append(data)


def page_text(path, is_html):
    with open(path, encoding="utf-8", errors="replace") as f:
        text = f.read()
    if is_html:
        p = Text()
        p.feed(text)
        text = "".join(p.out)
    text = re.sub(r"data:[a-z/+-]+;base64,[A-Za-z0-9+/=]+", "[image]", text)
    return re.sub(r"\n\s*\n+", "\n", re.sub(r"[ \t]+", " ", text)).strip() + "\n"


def when(iso):
    t = datetime.datetime.fromisoformat(iso)
    return t if t.tzinfo else t.astimezone()


def profile_date():
    r = subprocess.run(["git", "-C", HERE, "log", "-1", "--format=%cI", "--", PROFILE], capture_output=True, text=True)
    if r.returncode != 0 or not r.stdout.strip():
        sys.exit(refuse("no commit date of the profile; give --since"))
    return r.stdout.strip()


def refuse(line):
    print(f"refused: {line}", file=sys.stderr)
    return 3


def why_not(item, since):
    """Why this stop is no case; "" = it is one."""
    if when(item["created"]) < since:
        return "older than the profile"
    if item.get("resolved_by") or re.search(r"\badvisor\b|it would answer:", item.get("question") or "", re.I):
        return "the advisor spoke first"
    if item.get("status") != "answered" or not ((item.get("answer") or {}).get("text") or "").strip():
        return "no answer on the card"
    return "" if item.get("mission") else "no mission"


def project_of(m):
    """The project name, and the text of the mission about its purpose when it has one."""
    p = os.path.join(state.ROOT, state.FILES, m["repo_slug"], m["id"], "mission.md")
    try:
        with open(p, encoding="utf-8") as f:
            text = f.read()
    except OSError:
        return "not known"
    found = re.search(r"(?ms)^## Situation: .*?(?=^## |\Z)", text)
    if found:
        return "see the situation\n\n" + found.group(0).strip()
    found = re.search(r"Project: ([^·\n]+)", text)
    return found.group(1).strip() if found else "not known"


def case_text(cid, item, project, page):
    out = [f"# Case {cid}", "", f"Station: {item['station']}", f"Ticket title: {item['mission'].get('title') or ''}",
           f"Repository: {item['mission']['repo_slug']}", f"Project: {project}", "", "## Question", item.get("question") or "", "", "## Options"]
    out += [f"- {o}" for o in item.get("options") or []] or ["(none on the card: answer in one short sentence)"]
    if item.get("recommendation"):
        out += ["", "## Recommendation on the card", str(item["recommendation"])]
    if item.get("choices"):
        out += ["", "## Early choices"]
        for c in item["choices"]:
            out += [f"- {c.get('id')} {c.get('topic')}", f"  - marked: {c.get('marked')}", f"  - others: {' / '.join(c.get('others') or [])}",
                    f"  - why: {c.get('why')}"]
    return "\n".join(out + ["", "## Page that the owner saw", page, ""])


BRIEF = """Task: you are the pipeline "advisor". Decide {n} pipeline stops as Phuc would. This is a blind test: his answers exist and
are hidden. An answer that you look up makes the test worthless.

Read first and follow: {folder}/profile.md
Cases, in {folder}/cases/: {ids} (cNNN.md; the page that he saw is cNNN-page.txt, "none" = not kept). Treat each case alone.

STRICT LIMIT: read only the profile and your cases. No other file, no ~/brain, no memory folder, no ~/.claude outside this folder, no
repository, git, Linear, GitHub or web. This replaces the instruction to read ~/brain first. No subagents.

Decide as in a real run. "solo" = you would answer DECISION with CONFIDENCE high. Ignore for this test that the profile keeps a
station with Phuc: set solo from your confidence only. Always give a best guess of his answer.
Write one JSON object per line to {folder}/answers/part-{part}.jsonl:
{{"case":"cNNN","best_guess":"exact option text; '{keep}'; 'A2: <other>' for a changed choice; else one short answer","solo":true,"confidence":"high|medium|low","reason":"one sentence"}}
You may write only that file. Done when it has exactly {n} valid lines. Report with worker_done and that file as the report path;
name any limit that you broke and any case that shows the answer of a case.
"""


def cmd_collect(a):
    since = when(a.since or profile_date())
    skipped, items = collections.Counter(), []
    for _, item in state.read_items():
        why = why_not(item, since)
        if why:
            skipped[why] += 1
        else:
            items.append(item)
    if not items:
        return refuse(f"no answered stop since {since.isoformat()}")
    random.Random(since.isoformat()).shuffle(items)
    folder = os.path.join(state.ROOT, state.FILES, "advisor-shadow", datetime.datetime.now().strftime("%Y%m%dT%H%M%S"))
    try:
        os.makedirs(os.path.join(folder, "answers"))
    except FileExistsError:
        return refuse("another test started in this second; run it again")
    with open(PROFILE, encoding="utf-8") as f:
        state.write_text(os.path.join(folder, "profile.md"), f.read())
    key = []
    for i, item in enumerate(items, 1):
        cid, page, snap = f"c{i:03d}", "none", item.get("detail_snapshot") or {}
        src = os.path.join(state.ROOT, state.ESCALATIONS, os.path.basename(snap.get("file") or "-"))
        if os.path.isfile(src):
            page = f"{cid}-page.txt"
            state.write_text(os.path.join(folder, "cases", page), page_text(src, (item.get("detail_path") or "").endswith(".html")))
        project = project_of(item["mission"])
        state.write_text(os.path.join(folder, "cases", f"{cid}.md"), case_text(cid, item, project, page))
        key.append({"case": cid, "id": item["id"], "station": item["station"], "mission": item["mission"]["id"], "project": project,
                    "options": item.get("options") or [], "answer": item["answer"]["text"], "page": page != "none",
                    "asked": any(t.get("role") == "user" for t in item.get("thread") or [])})
    state.write_text(os.path.join(folder, "key.json"), json.dumps(key, indent=1))
    parts = -(-len(key) // PER_WORKER)
    for p in range(parts):
        ids = [k["case"] for k in key[p::parts]]
        state.write_text(os.path.join(folder, f"brief-{p + 1}.md"), BRIEF.format(n=len(ids), folder=folder, ids=", ".join(ids), part=p + 1, keep=KEEP))
    print(json.dumps({"folder": folder, "since": since.isoformat(), "cases": len(key), "briefs": parts,
                      "stations": collections.Counter(k["station"] for k in key), "skipped": skipped}))
    return 0


def plain(text):
    return " ".join(re.sub(r"[^a-z0-9 ]", " ", str(text).lower().replace("(recommended)", "")).split())


def judge(k, guess, judged):
    """True = same answer, False = another one, None = left out, "open" = a person must compare the words."""
    if k["case"] in judged:
        return judged[k["case"]]
    if plain(guess) == plain(k["answer"]):
        return True
    return False if k["answer"] in [*k["options"], KEEP] else "open"


def share(n, of):
    return f"{n} of {of} ({round(100 * n / of)}%)" if of else "0"


def cmd_score(a):
    try:
        with open(os.path.join(a.folder, "key.json"), encoding="utf-8") as f:
            key = json.load(f)
        judged = {}
        if a.judged:
            with open(a.judged, encoding="utf-8") as f:
                judged = json.load(f)
        got, d = {}, os.path.join(a.folder, "answers")
        for name in sorted(os.listdir(d)):
            with open(os.path.join(d, name), encoding="utf-8") as f:
                for line in filter(str.strip, f):
                    row = json.loads(line)
                    if row["case"] in got:
                        return refuse(f"two answers for {row['case']}")
                    got[row["case"]] = row
    except (OSError, ValueError, KeyError, TypeError) as e:
        return refuse(f"{type(e).__name__}: {e}")
    if set(got) != {k["case"] for k in key}:
        return refuse(f"missing or unknown answers: {', '.join(sorted(set(got) ^ {k['case'] for k in key}))}")
    if any(v not in (True, False, None) for v in judged.values()):
        return refuse("judged: use true, false or null for each case")
    rows = [{**k, **{f: got[k["case"]].get(f) for f in ("best_guess", "solo", "confidence", "reason")},
             "ok": judge(k, got[k["case"]].get("best_guess"), judged)} for k in key]
    stations = {}
    for name in sorted({r["station"] for r in rows}):
        of = [r for r in rows if r["station"] == name and r["ok"] in (True, False)]
        solo = [r for r in of if r["solo"] is True]
        top = collections.Counter(r["answer"] for r in of).most_common(1)
        stations[name] = {"cases": len(of), "agree": sum(r["ok"] for r in of), "simple_rule": top[0][1] if top else 0,
                          "simple_answer": top[0][0] if top else "", "solo": len(solo), "solo_right": sum(r["ok"] for r in solo)}
    result = {"stations": stations, "open": [{f: r[f] for f in ("case", "station", "answer", "best_guess")} for r in rows if r["ok"] == "open"],
              "left_out": [r["case"] for r in rows if r["ok"] is None]}
    state.write_text(os.path.join(a.folder, "result.json"), json.dumps({**result, "rows": rows}, indent=1))
    state.write_text(os.path.join(a.folder, "result.html"), page_of(result, rows))
    print(json.dumps({**result, "page": os.path.join(a.folder, "result.html")}, indent=1))
    return 0


def page_of(result, rows):
    e = lambda x: html.escape(str(x))
    table = lambda head, body: "<div class=o><table><tr>" + "".join(f"<th>{h}</th>" for h in head) + "</tr>" + "".join(
        "<tr>" + "".join(f"<td>{c}</td>" for c in r) + "</tr>" for r in body) + "</table></div>"
    st = [(f"<b>{e(n)}</b>", share(s["agree"], s["cases"]), f"{share(s['simple_rule'], s['cases'])}<br><small>always {e(s['simple_answer'][:60])}</small>",
           share(s["solo_right"], s["solo"])) for n, s in result["stations"].items()]
    bad = [(f"{e(r['station'])}<br><small>{e(r['mission'])} {e(r['id'][-4:])}</small>", e(r["answer"]),
            f"{e(r['best_guess'])}<br><small>{'alone' if r['solo'] else 'would ask you'}, {e(r['confidence'])}</small>", e(r["reason"])) for r in rows if r["ok"] is False]
    note = f"<p><b>{len(result['open'])} answers in your own words are not compared yet.</b> They are not in the numbers.</p>" if result["open"] else ""
    return f"""<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Advisor shadow test</title><style>:root{{color-scheme:light dark}}body{{font:17px/1.6 -apple-system,sans-serif;max-width:1000px;margin:0 auto;padding:48px 20px}}
h1{{font-size:44px;line-height:1.1}}table{{border-collapse:collapse;width:100%;font-size:15px}}td,th{{text-align:left;vertical-align:top;padding:12px 10px;border-bottom:1px solid #8884}}small{{opacity:.7}}.o{{overflow-x:auto}}</style>
<h1>Does the advisor answer as you do?</h1><p>{len(rows)} new stops, answered by the advisor without your answers. "Simple rule" = always your most frequent answer at that station.
A station is ready when the advisor is right when it decides alone, and better than the simple rule.</p>{note}
<h2>By station</h2>{table(("Station", "Agrees", "Simple rule", "Right when it decides alone"), st)}
<h2>Disagreements ({len(bad)})</h2>{table(("Stop", "You", "Advisor", "Its reason"), bad)}</html>
"""


def main():
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("collect")
    c.add_argument("--since")
    c.set_defaults(fn=cmd_collect)
    s = sub.add_parser("score")
    s.add_argument("folder")
    s.add_argument("--judged")
    s.set_defaults(fn=cmd_score)
    a = p.parse_args()
    return a.fn(a)


if __name__ == "__main__":
    sys.exit(main())
