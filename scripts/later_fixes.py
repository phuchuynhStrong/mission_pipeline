#!/usr/bin/env python3
"""A number for quality: which merged missions got a later fix on their own lines. No AI, stdlib only.

mission_ops.py later-fixes calls this module. For each line of the metrics log it finds the commits that landed on the base (or on the
default branch, when the mission is there too) inside the window after the merge, have a fix word in the title, and change or delete
product lines that git blame gives to the mission.
The result is ROOT/later-fixes.json (form: inbox/CONTRACT.md "Later fixes").
"""
import collections, concurrent.futures, datetime, json, os, re, subprocess, time

import quality_gates
import state

OUT = os.path.join(state.ROOT, "later-fixes.json")
DAY = 86400
SHA = re.compile(r"[0-9a-f]{7,64}")
FIX_TITLE = re.compile(r"\b(?:(?:hot|bug)?fix(?:es|ed|ing)?|bugs?|regressions?|reverts?)\b", re.I)
STYLE = (".css", ".scss", ".less", ".html")  # what a person sees, beside the code files of quality_gates
DOCS = re.compile(r"(?:^|/)docs?/", re.I)
HASH = (".py", ".rb")  # their comments start with #
HUNK = re.compile(r"@@ -(\d+)(?:,(\d+))? \+\d+(?:,(\d+))? @@")
BLAMED = re.compile(r"([0-9a-f]{40,64}) \d+ \d+")
FETCH_TIMEOUT_S = 300


class Refused(Exception):
    pass


class Unreadable(Exception):
    """This mission (or its repo) cannot be read now. The next run tries again."""


# ---------- rules ----------
def is_fix_title(title):
    return bool(FIX_TITLE.search(title))


def is_product(path):
    return quality_gates._is_prod_code(path) or (
        path.lower().endswith(STYLE) and not quality_gates.TEST_PATH_RE.search(path) and not DOCS.search(path))


def is_comment(path, text):
    """A line that is only a comment, by its first characters. A text block without a mark on each line is read as code."""
    low, text = path.lower(), text.strip()
    if low.endswith(HASH):
        return text.startswith("#")
    if low.endswith(".html"):
        return text.startswith("<!--")
    if low.endswith((".css", ".scss", ".less")):
        return text.startswith(("/*", "*/")) or (text.startswith("//") and not low.endswith(".css"))
    return text.startswith(("//", "/*", "*/", "* ")) or text == "*"


def removed_lines(diff):
    """{old path: [old line numbers]} of the product lines that a -U0 diff changes or deletes. A line that the same diff adds
    again in a product file only moved (or got another indent). A comment, or a line with no letter or digit, says nothing."""
    removed, added = [], collections.Counter()
    path, new_path, old_left, new_left, number = None, None, 0, 0, 0
    for raw in diff.split("\n"):
        if old_left and raw.startswith("-"):
            if path and is_product(path) and not is_comment(path, raw[1:]):
                removed.append((path, number, " ".join(raw[1:].split())))
            old_left, number = old_left - 1, number + 1
        elif new_left and raw.startswith("+"):
            if new_path and is_product(new_path):
                added[" ".join(raw[1:].split())] += 1
            new_left -= 1
        elif raw.startswith(("--- ", "+++ ")):
            name = raw[4:].rstrip("\t")  # git ends a name that has a space with a tab
            name = name[2:] if name.startswith(("a/", "b/")) else None  # /dev/null: a new or a deleted file
            path, new_path = (name, None) if raw[0] == "-" else (path, name)
        elif m := HUNK.match(raw):
            number, old_left, new_left = int(m[1]), int(m[2] or 1), int(m[3] or 1)
    out = {}
    for path, number, text in removed:
        if added[text] > 0:
            added[text] -= 1
        elif any(c.isalnum() for c in text):
            out.setdefault(path, []).append(number)
    return out


def runs_of(numbers):
    """[3, 4, 5, 9] -> [(3, 5), (9, 9)]: a large revert must not give git one argument for each line."""
    out = []
    for n in numbers:
        if out and out[-1][1] == n - 1:
            out[-1] = (out[-1][0], n)
        else:
            out.append((n, n))
    return out


def merge_results(disk, mine):
    """The file as it is now plus the lines of this run. A line that another run completed for the same window stays."""
    lines = dict(disk.get("lines") or {})
    for lid, entry in mine.items():
        old = lines.get(lid) or {}
        if old.get("complete") and not entry["complete"] and old.get("days") == entry["days"]:
            continue
        lines[lid] = entry
    return {"updated": state.now(), "not_a_defect": list(disk.get("not_a_defect") or []), "lines": lines}


def summary(doc):
    """Unreadable lines are in no other number: "we do not know" is not "no fix"."""
    skip = set(doc.get("not_a_defect") or [])
    entries = list((doc.get("lines") or {}).values())
    known = [e for e in entries if not e.get("error")]
    closed = [e for e in known if e.get("complete")]
    return {"complete": len(closed), "with_later_fix": sum(any(f["sha"] not in skip for f in e["fixes"]) for e in closed),
            "open": len(known) - len(closed), "unreadable": len(entries) - len(known)}


# ---------- git ----------
def git(repo, *args, timeout=None):
    try:
        r = subprocess.run(["git", "-C", repo, "-c", "core.quotePath=false", *args], capture_output=True, text=True, errors="replace",
                           timeout=timeout, env={**os.environ, "GIT_TERMINAL_PROMPT": "0", "LC_ALL": "C"})
    except subprocess.TimeoutExpired:
        raise Unreadable(f"git {args[0]}: no answer after {timeout} s")
    if r.returncode != 0:
        raise Unreadable(f"git {args[0]}: {(r.stderr or r.stdout).strip()[:200]}")
    return r.stdout


def mission_commits(repo, sha):
    """(merge sha, its first parent, the mission's commits): merge^1..merge^2, or the commit itself for a squash."""
    if not isinstance(sha, str) or not SHA.fullmatch(sha):
        raise Unreadable("no merge commit in the metrics line")
    try:
        full, *parents = git(repo, "rev-list", "--parents", "-n1", sha, "--").split()
    except Unreadable:
        raise Unreadable(f"the repo does not have the merge commit {sha[:9]}")
    if not parents:
        raise Unreadable("the merge commit has no parent")
    if len(parents) == 1:
        return full, parents[0], {full}
    return full, parents[0], set(git(repo, "rev-list", f"{parents[0]}..{parents[1]}", "--").split())


class Base:
    """The commits of one branch of origin since the oldest mission that is read."""

    def __init__(self, repo, ref, boundary):
        self.repo, self.boundary, self.commits = repo, boundary, {}
        for row in git(repo, "log", "--format=%H%x1f%P%x1f%ct%x1f%s", f"{boundary}..{ref}", "--").split("\n"):
            if row:
                sha, parents, at, title = row.split("\x1f", 3)
                self.commits[sha] = (parents.split(), int(at), title)
        self.tip, self.tip_at = git(repo, "log", "-n1", "--format=%H %ct", ref, "--").split()
        self.tip_at = int(self.tip_at)
        self.landed = self._landed()

    def reach(self, start, seen=()):
        """start and its ancestors inside the range, without those in `seen`."""
        out, todo = set(), [start]
        while todo:
            c = todo.pop()
            if c in self.commits and c not in out and c not in seen:
                out.add(c)
                todo += self.commits[c][0]
        return out

    def _landed(self):
        """{sha: time it came to the branch}: the time of the first commit on the first-parent line that holds it."""
        chain, c = [], self.tip
        while c in self.commits:
            chain.append(c)
            c = (self.commits[c][0] or [None])[0]
        out = {}
        for c in reversed(chain):
            for x in self.reach(c, out):
                out[x] = self.commits[c][1]
        return out

    def blame(self, fix):
        """{commit: lines} of the product lines that this fix changes or deletes."""
        parents, counts = self.commits[fix][0], collections.Counter()
        if not parents or parents[0] not in self.commits:
            return counts  # its parent is older than every mission that is read
        diff = git(self.repo, "show", "--format=", "-U0", "-M", "--no-color", "--no-ext-diff", "--no-textconv",
                   "--src-prefix=a/", "--dst-prefix=b/", fix, "--")
        for path, numbers in removed_lines(diff).items():
            ranges = [arg for first, last in runs_of(numbers) for arg in ("-L", f"{first},{last}")]
            text = git(self.repo, "blame", "-w", "--no-textconv", "--porcelain", *ranges, f"{self.boundary}..{parents[0]}", "--", path)
            counts.update(m[1] for row in text.split("\n") if (m := BLAMED.match(row)))
        return counts


# ---------- run ----------
def read_doc():
    try:
        with open(OUT, encoding="utf-8") as f:
            doc = json.load(f)
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as e:
        raise Refused(f"bad file {OUT}: {e}")
    if not isinstance(doc, dict) or not isinstance(doc.get("lines", {}), dict):
        raise Refused(f"bad file {OUT}")
    return doc


def change_doc(change):
    """Read, change and replace the file under its lock. The git reading is outside: a lock goes stale after 30 s."""
    os.makedirs(state.ROOT, exist_ok=True)
    lock = state.lock_item(OUT)
    if not lock:
        raise Refused(f"{OUT} is locked by another run")
    try:
        doc = change(read_doc())
        state.write_json(OUT, doc)
        return doc
    finally:
        try:
            os.remove(lock)
        except OSError:
            pass


def mission_of(line):
    mm = line.get("mission") or {}
    return mm.get("repo_slug") or "", mm.get("id") or ""


def where(line):
    """(repo, base branch) from the mission file: the metrics line does not hold them."""
    slug, mid = mission_of(line)
    for p in ((line.get("trace") or {}).get("mission_file"), state.path_of(slug, mid)):
        try:
            with open(p, encoding="utf-8") as f:
                m = json.load(f)
            repo, base = m.get("repo"), m.get("base_branch")
        except (OSError, ValueError, TypeError, AttributeError):
            continue
        if not repo or not base:
            raise Unreadable("the mission file has no repo or base branch")
        if not os.path.isdir(repo):
            raise Unreadable(f"the repo folder is gone: {repo}")
        return os.path.realpath(repo), base
    raise Unreadable("no readable mission file")


def ref_of(branch):
    return f"refs/remotes/origin/{branch}"


def default_branch(repo):
    """The branch that origin/HEAD names, or "" when this clone does not have it."""
    try:
        return git(repo, "symbolic-ref", "-q", ref_of("HEAD")).strip().removeprefix(ref_of(""))
    except Unreadable:
        return ""


def fetch_branch(repo, branch):
    """True when origin gave the branch now. Else the older ref is still good for a window that ended before its last commit."""
    try:
        git(repo, "fetch", "--quiet", "origin", f"+refs/heads/{branch}:{ref_of(branch)}", timeout=FETCH_TIMEOUT_S)
        return True
    except Unreadable:
        return False


def is_on(repo, sha, branch):
    return subprocess.run(["git", "-C", repo, "merge-base", "--is-ancestor", sha, ref_of(branch)], capture_output=True).returncode == 0


def read_repo(repo, items, commits, own, days, fetch, now):
    """Entries of the missions of one repo. items: {line id: (line, base)}; commits: {line id: (merge, first parent, commits)}.
    A mission is read on the default branch when its merge is there: after an integration branch is merged, its fixes land there."""
    default = default_branch(repo)
    branches = {base for _, base in items.values()} | ({default} if default else set())
    fetched = {b for b in sorted(branches) if fetch and fetch_branch(repo, b)}
    out, by_branch = {}, collections.defaultdict(dict)
    for lid, (_, base) in items.items():
        branch = next((b for b in (default, base) if b and is_on(repo, commits[lid][0], b)), None)
        if branch:
            by_branch[branch][lid] = items[lid]
        else:
            out[lid] = Unreadable(f"the merge commit is not on origin/{base}")
    for branch, some in by_branch.items():
        try:
            out.update(read_branch(repo, branch, some, commits, own, days, branch in fetched, now))
        except Unreadable as e:
            out.update({lid: e for lid in some})
    return out


def read_branch(repo, branch, items, commits, own, days, fetched, now):
    boundary = git(repo, "merge-base", "--octopus", *{commits[lid][1] for lid in items}).strip()
    tree = Base(repo, ref_of(branch), boundary)
    on_base = {}  # {base: {sha: time it landed there}}: a fix can reach the default branch long after its own base
    for base in {base for _, base in items.values()} - {branch}:
        try:
            on_base[base] = Base(repo, ref_of(base), boundary).landed
        except Unreadable:
            pass  # deleted after its merge
    landed = lambda c, base: min(tree.landed[c], on_base.get(base, {}).get(c, tree.landed[c]))
    end = {lid: state.ms_of(line["merged_at"]) / 1000 + days * DAY for lid, (line, _) in items.items()}
    wanted = {}
    for lid, (line, base) in items.items():
        before = tree.reach(commits[lid][0])
        wanted[lid] = [c for c, (parents, _, title) in tree.commits.items()
                       if len(parents) < 2 and is_fix_title(title) and c not in before and c not in own[mission_of(line)]
                       and landed(c, base) <= end[lid]]
    todo = sorted({c for cs in wanted.values() for c in cs})
    with concurrent.futures.ThreadPoolExecutor(8) as pool:
        blamed = dict(zip(todo, pool.map(tree.blame, todo)))
    out = {}
    for lid, (line, base) in items.items():
        fixes = []
        for at, c in sorted((landed(c, base), c) for c in wanted[lid]):
            n = sum(blamed[c][x] for x in commits[lid][2])
            if n:
                at = datetime.datetime.fromtimestamp(at, datetime.timezone.utc).isoformat()
                fixes.append({"sha": c, "title": tree.commits[c][2], "at": at, "lines": n, "mission": None})
        out[lid] = {"days": days, "merged_at": line["merged_at"], "error": None, "fixes": fixes,
                    "complete": now >= end[lid] and (fetched or tree.tip_at >= end[lid])}
    return out


def run(days=14, fetch=True, now=None):
    if days < 1:
        raise Refused("--days must be 1 or more")
    now = time.time() if now is None else now
    doc = read_doc()
    lines, entries, commits = state.read_metrics(), {}, {}
    owner, own, groups = {}, collections.defaultdict(set), collections.defaultdict(dict)
    for lid, line in sorted(lines.items(), key=lambda kv: state.ms_of(kv[1].get("merged_at")) or 0):
        old = (doc.get("lines") or {}).get(lid) or {}
        done = old.get("complete") and old.get("days") == days
        try:
            if state.ms_of(line.get("merged_at")) is None:
                raise Unreadable("no merge time in the metrics line")
            repo, base = where(line)
            commits[lid] = mission_commits(repo, line.get("merge_sha"))
        except Unreadable as e:
            if not done:
                entries[lid] = e
            continue
        own[mission_of(line)] |= commits[lid][2]
        for c in commits[lid][2]:
            owner.setdefault(c, mission_of(line)[1])  # oldest merge first
        if not done:
            groups[repo][lid] = (line, base)
    for repo, items in groups.items():
        entries.update(read_repo(repo, items, commits, own, days, fetch, now))

    def change(disk):
        mine = {}
        for lid, e in entries.items():
            if isinstance(e, Unreadable):  # keep what an older run found
                old = (disk.get("lines") or {}).get(lid) or {"days": days, "merged_at": lines[lid].get("merged_at"), "fixes": []}
                e = {**old, "complete": False, "error": str(e)}
            mine[lid] = e
        new = merge_results(disk, mine)
        for e in new["lines"].values():
            for f in e["fixes"]:  # the metrics line of the fixing mission can be younger than this entry
                f["mission"] = owner.get(f["sha"], f.get("mission"))
        return new

    return change_doc(change)


def not_a_defect(sha):
    """Take one found fix out of the count. `sha` can be short. Returns the full sha."""
    found = []

    def change(doc):
        hits = {f["sha"] for e in (doc.get("lines") or {}).values() for f in e["fixes"] if SHA.fullmatch(sha) and f["sha"].startswith(sha)}
        if len(hits) != 1:
            raise Refused(f"{len(hits)} later fixes match {sha!r}")
        found.extend(hits)
        doc["not_a_defect"] = sorted({*(doc.get("not_a_defect") or []), *hits})
        doc["updated"] = state.now()
        return doc

    change_doc(change)
    return found[0]
