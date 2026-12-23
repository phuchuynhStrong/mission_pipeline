#!/usr/bin/env python3
"""A number for quality: which merged missions got a later fix on their own lines. No AI, stdlib only.

mission_ops.py later-fixes calls this module. For each line of the metrics log it finds the commits that landed on the base (or on the
default branch, when the mission is there too) inside the window after the merge, have a fix word in the title, and change or delete
product lines that git blame gives to the mission.
The result is ROOT/later-fixes.json (form: inbox/CONTRACT.md "Later fixes").

Known limits:
- A title that names a bug or a fix only as a topic ("feat: show the bug list") counts. --not-a-defect takes it out.
- A second pull request of a mission counts as an outside fix when it has no metrics line.
- A branch that came to the base with a fast-forward has no merge commit: only its last commit is known as the mission's.
- When the base is deleted, a fix on the default branch counts from its commit time, also when it never was on the base.
- When a branch is merged to the default branch first and to its base later, only the merge commit is known as the mission's.
- A fix that is cherry-picked from the default branch to a base that is merged back after that is listed two times. The share stays correct.
- Code after a comment on one line is read as a comment, and a CSS comment line with no mark is read as code.
"""
import collections, concurrent.futures, datetime, json, os, re, subprocess, time

import quality_gates
import state

OUT = os.path.join(state.ROOT, "later-fixes.json")
DAY = 86400
SHA = re.compile(r"[0-9a-f]{7,64}")
FIX_TITLE = re.compile(r"\b(?:(?:hot|bug)?fix(?:es)?|bugs?|regressions?|reverts?)\b", re.I)
# "fixed" is often an adjective ("in fixed places"): it counts only as the first word, after a ticket id and a type like "feat(x):"
FIXED_TITLE = re.compile(r"(?:(?:#?\[?[a-z]+-\d+\]?:?|#\d+)\s+)?(?:\w+(?:\([^)]*\))?!?:\s*)?(?:fixed|fixing)\b", re.I)
STYLE = (".css", ".scss", ".less", ".html")  # what a person sees, beside the code files of quality_gates
DOCS = re.compile(r"(?:^|/)docs?/", re.I)
HASH = (".py", ".rb")  # their comments start with #
HUNK = re.compile(r"@@ -(\d+)(?:,(\d+))? \+\d+(?:,(\d+))? @@")
BLAMED = re.compile(r"([0-9a-f]{40,64}) \d+ \d+")
PR_NUMBER = re.compile(r"\(#\d+\)")
OWN_REFS = "refs/later-fixes/"  # in the clone of the user: no other command reads or writes them
FETCH_TIMEOUT_S = 300
REBASE_S = 60  # two commits of one author within this time came to the base together


class Refused(Exception):
    pass


class Unreadable(Exception):
    """This mission (or its repo) cannot be read now. The next run tries again."""


# ---------- rules ----------
def is_fix_title(title):
    return bool(FIX_TITLE.search(title) or FIXED_TITLE.match(title))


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
def git(repo, *args, timeout=None, stdin=None, env=None):
    try:
        r = subprocess.run(["git", "-C", repo, "-c", "core.quotePath=false", *args], capture_output=True, text=True, errors="replace",
                           timeout=timeout, input=stdin, env={**os.environ, "GIT_TERMINAL_PROMPT": "0", "LC_ALL": "C", **(env or {})})
    except subprocess.TimeoutExpired:
        raise Unreadable(f"git {args[0]}: no answer after {timeout} s")
    if r.returncode != 0:
        raise Unreadable(f"git {args[0]}: {(r.stderr or r.stdout).strip()[:200]}")
    return r.stdout


def is_ancestor(repo, sha, ref):
    return subprocess.run(["git", "-C", repo, "merge-base", "--is-ancestor", sha, ref], capture_output=True).returncode == 0


def default_branch(repo):
    """The branch that origin/HEAD names, or "" when this clone does not have it."""
    try:
        return git(repo, "symbolic-ref", "-q", "refs/remotes/origin/HEAD").strip().removeprefix("refs/remotes/origin/")
    except Unreadable:
        return ""


def ssh_env(repo):
    """Nobody can answer a question of ssh here. A command that the user has set stays as it is."""
    if os.environ.get("GIT_SSH_COMMAND") or os.environ.get("GIT_SSH"):
        return {}
    try:
        git(repo, "config", "--get", "core.sshCommand")
        return {}
    except Unreadable:
        return {"GIT_SSH_COMMAND": "ssh -o BatchMode=yes"}


def fetch_branch(repo, branch):
    """"fetched", "gone" (origin answered that it has no such branch) or "failed". It writes only an own ref: a fetch of
    another mission at the same time must not fail on origin/<branch> or FETCH_HEAD."""
    try:
        git(repo, "fetch", "--quiet", "--refmap=", "--no-write-fetch-head", "--no-tags", "origin",
            f"+refs/heads/{branch}:{OWN_REFS}{branch}", timeout=FETCH_TIMEOUT_S, env=ssh_env(repo))
        return "fetched"
    except Unreadable as e:
        return "gone" if "couldn't find remote ref" in str(e) else "failed"


class Repo:
    """The branches of one repo that the missions need: their bases and the default branch."""

    def __init__(self, path, bases, fetch):
        self.path, self.default = path, default_branch(path)
        self.refs, self.tip_at, self.status = {}, {}, {}  # each by branch name
        needed = {*bases, self.default} - {""}
        if fetch:
            self._drop_refs(needed)
        for branch in sorted(needed):
            self.status[branch] = fetch_branch(path, branch) if fetch and bases else "failed"
            own = f"{OWN_REFS}{branch}"
            tips = {ref: at for ref in (own, f"refs/remotes/origin/{branch}") if (at := self._time(ref)) is not None}
            if tips:  # without a fetch the ref that git moved last is the newer one
                ref = own if self.status[branch] == "fetched" else max(tips, key=tips.get)
                self.refs[branch], self.tip_at[branch] = ref, tips[ref]

        if self.status.get(self.default) == "gone":
            tell(f"later-fixes: origin/HEAD of {path} names the branch {self.default}, but origin does not have it. "
                 "Run in that repo: git remote set-head origin -a")

    def _drop_refs(self, needed):
        """Delete the own refs that no open line needs: a ref of the deleted branch "rel" blocks a new branch "rel/1"."""
        for ref in git(self.path, "for-each-ref", "--format=%(refname)", OWN_REFS).split():
            if ref.removeprefix(OWN_REFS) not in needed:
                try:
                    git(self.path, "update-ref", "-d", ref)
                except Unreadable:
                    pass  # another run has it now

    def _time(self, ref):
        try:
            return int(git(self.path, "log", "-n1", "--format=%ct", ref, "--"))
        except Unreadable:
            return None

    def branches(self, base):
        """The base and the default branch, without a default branch that origin does not have."""
        return [base] + [b for b in [self.default] if b not in ("", base) and self.status[b] != "gone"]

    def has(self, branch, sha):
        return branch in self.refs and is_ancestor(self.path, sha, self.refs[branch])

    def seen_until(self, branch, end):
        return self.status[branch] == "fetched" or self.tip_at.get(branch, 0) >= end


def mission_commits(repo, sha):
    """(merge sha, its first parent, the mission's commits): the merge and merge^1..merge^2 without what the default branch had
    before, or the commit itself for a squash."""
    if not isinstance(sha, str) or not SHA.fullmatch(sha):
        raise Unreadable("no merge commit in the metrics line")
    try:
        full, *parents = git(repo.path, "rev-list", "--parents", "-n1", sha, "--").split()
    except Unreadable:
        raise Unreadable(f"the repo does not have the merge commit {sha[:9]}")
    if not parents:
        raise Unreadable("the merge commit has no parent")
    written, at, title = git(repo.path, "log", "-n1", "--format=%at %ct %s", full, "--").strip().split(" ", 2)
    if len(parents) == 1:
        before = int(git(repo.path, "log", "-n1", "--format=%ct", parents[0], "--"))
        # GitHub ends the title of a squash with the PR number and gives it one date. A rebase keeps the author date
        if not PR_NUMBER.search(title) and (written != at or abs(int(at) - before) <= REBASE_S):
            raise Unreadable("a rebase merge: the commits of the mission are not known")
        return full, parents[0], {full}
    older = []
    if repo.default in repo.refs:  # a branch that merged the default branch in holds commits of other people
        start = repo.refs[repo.default]
        while start:
            start = git(repo.path, "rev-list", "-1", "--first-parent", f"--until={int(at) - 1}", start, "--").strip()
            if start and not is_ancestor(repo.path, full, start):
                older = [start]
                break
            start = start and f"{start}^"  # it has an old date but came after the merge
    return full, parents[0], {full, *git(repo.path, "rev-list", parents[1], f"^{parents[0]}", *(f"^{c}" for c in older), "--").split()}


class Tree:
    """The commits of some branches of origin since the oldest mission that is read."""

    def __init__(self, repo, refs, boundary):
        self.repo, self.boundary, self.commits = repo, boundary, {}
        for row in git(repo, "log", "--format=%H%x1f%P%x1f%ct%x1f%s", *refs.values(), f"^{boundary}", "--").split("\n"):
            if row:
                sha, parents, at, title = row.split("\x1f", 3)
                self.commits[sha] = (parents.split(), int(at), title)
        self.landed = {b: self._landed(git(repo, "rev-parse", ref).strip()) for b, ref in refs.items()}

    def reach(self, start, seen=()):
        """start and its ancestors inside the range, without those in `seen`."""
        out, todo = set(), [start]
        while todo:
            c = todo.pop()
            if c in self.commits and c not in out and c not in seen:
                out.add(c)
                todo += self.commits[c][0]
        return out

    def _landed(self, tip):
        """{sha: time it came to the branch}: the time of the first commit on the first-parent line that holds it."""
        chain, c = [], tip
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

    def patch_id(self, sha):
        patch = git(self.repo, "show", "--format=", "--no-color", "--no-ext-diff", "--no-textconv", sha, "--")
        return git(self.repo, "patch-id", "--stable", stdin=patch).split()[0]

    def one_of_each(self, fixes, branches):
        """Without the second commit of a fix that was cherry-picked to the other branch. fixes: oldest landing first."""
        if len(fixes) < 2 or len(branches) < 2:
            return fixes
        out, on = [], lambda f: {b for b in branches if f["sha"] in self.landed[b]}
        ids = {f["sha"]: self.patch_id(f["sha"]) for f in fixes}
        for f in fixes:
            if not any(ids[f["sha"]] == ids[g["sha"]] and not on(f) & on(g) for g in out):
                out.append(f)
        return out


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
    good = lambda e: isinstance(e, dict) and isinstance(e.get("fixes"), list) and all(
        isinstance(f, dict) and isinstance(f.get("sha"), str) for f in e["fixes"])
    return {**doc, "lines": {lid: e for lid, e in doc.get("lines", {}).items() if good(e)}}  # a bad entry is read again


def tell(text):
    """One notice, one time: this command runs after each merge."""
    try:
        if text not in {n.get("line") for n in state.read_notices().values()}:
            state.notice_add("metrics", text)
    except SystemExit:
        pass  # state.py has printed that the notices file is bad


def readable_lines():
    """The metrics lines that name a mission. Each other line gives one notice, one time."""
    good, bad = {}, []
    for lid, line in state.read_metrics().items():
        m, trace = line.get("mission"), line.get("trace")
        if isinstance(m, dict) and all(isinstance(m.get(k), str) and m[k] for k in ("repo_slug", "id")) and isinstance(trace, (dict, type(None))):
            good[lid] = line
        else:
            bad.append(f"later-fixes skipped the metrics line {lid}: it names no mission")
    for text in bad:
        tell(text)
    return good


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
    return line["mission"]["repo_slug"], line["mission"]["id"]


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


def read_base(repo, base, items, commits, own, days, older, now):
    """Entries of the missions of one base. items: {line id: line}; commits: {line id: (merge, first parent, commits)};
    older: the entries of the last run. A mission is read on its base and on the default branch, when its merge is there:
    the fixes of an integration branch land on the default branch after its merge, and a fix can wait on the base."""
    out, on = {}, {lid: [b for b in repo.branches(base) if repo.has(b, commits[lid][0])] for lid in items}
    for lid in items:
        if not on[lid]:
            out[lid] = Unreadable(f"the merge commit is not on origin/{base}")
    items = {lid: line for lid, line in items.items() if on[lid]}
    if not items:
        return out
    boundary = git(repo.path, "merge-base", "--octopus", *{commits[lid][1] for lid in items}).strip()
    tree = Tree(repo.path, {b: repo.refs[b] for b in repo.branches(base) if any(b in on[lid] for lid in items)}, boundary)
    base_gone = repo.status[base] == "gone"
    wanted, end = {}, {}
    for lid, line in items.items():
        end[lid] = state.ms_of(line["merged_at"]) / 1000 + days * DAY
        before, wanted[lid] = tree.reach(commits[lid][0]), {}
        for c, (parents, at, title) in tree.commits.items():
            landings = [tree.landed[b][c] for b in on[lid] if c in tree.landed[b]]
            if not landings or len(parents) > 1 or not is_fix_title(title) or c in before or c in own[mission_of(line)]:
                continue
            if base_gone and c not in tree.landed.get(base, ()):
                landings.append(at)  # nobody can say when it came to a deleted branch: its commit time is the nearest
            if min(landings) <= end[lid]:
                wanted[lid][c] = min(landings)
    todo = sorted({c for cs in wanted.values() for c in cs})
    with concurrent.futures.ThreadPoolExecutor(8) as pool:
        blamed = dict(zip(todo, pool.map(tree.blame, todo)))
    for lid, line in items.items():
        fixes = []
        for at, c in sorted((at, c) for c, at in wanted[lid].items()):
            n = sum(blamed[c][x] for x in commits[lid][2])
            if n:
                at = datetime.datetime.fromtimestamp(at, datetime.timezone.utc).isoformat()
                fixes.append({"sha": c, "title": tree.commits[c][2], "at": at, "lines": n, "mission": None})
        fixes = tree.one_of_each(fixes, on[lid])
        if base_gone or base not in repo.refs:  # what an older run saw on the base cannot be read again
            known = {f["sha"] for f in fixes}
            fixes += [f for f in (older.get(lid) or {}).get("fixes", [])
                      if f["sha"] not in known and f["sha"] not in tree.commits and (state.ms_of(f.get("at")) or 0) / 1000 <= end[lid]]
        # a deleted base gets no more fixes; it closes the window only together with a default branch that has the mission
        seen = all(repo.seen_until(b, end[lid]) or (b == base and base_gone and repo.default in on[lid] and b != repo.default)
                   for b in repo.branches(base))
        out[lid] = {"days": days, "merged_at": line["merged_at"], "complete": now >= end[lid] and seen, "error": None, "fixes": fixes}
    return out


def run(days=14, fetch=True, now=None):
    if days < 1:
        raise Refused("--days must be 1 or more")
    now = time.time() if now is None else now
    doc = read_doc()
    lines, entries, commits = readable_lines(), {}, {}
    older = doc.get("lines") or {}
    owner, own = {}, collections.defaultdict(set)
    places, todo = {}, collections.defaultdict(lambda: collections.defaultdict(dict))  # todo: {repo: {base: {line id: line}}}
    ordered = sorted(lines.items(), key=lambda kv: state.ms_of(kv[1].get("merged_at")) or 0)  # oldest merge first
    for lid, line in ordered:
        done = (older.get(lid) or {}).get("complete") and older[lid].get("days") == days
        try:
            if state.ms_of(line.get("merged_at")) is None:
                raise Unreadable("no merge time in the metrics line")
            places[lid] = repo, base = where(line)
            todo[repo]  # a repo with only complete lines still tells which mission made a fix
            if not done:
                todo[repo][base][lid] = line
        except Unreadable as e:
            if not done:
                entries[lid] = e
    repos = {path: Repo(path, set(bases), fetch) for path, bases in todo.items()}
    for lid, line in ordered:
        if lid not in places:
            continue
        path, base = places[lid]
        try:
            commits[lid] = mission_commits(repos[path], line.get("merge_sha"))
        except Unreadable as e:
            if todo[path].get(base, {}).pop(lid, None):
                entries[lid] = e
            continue
        own[mission_of(line)] |= commits[lid][2]
        for c in commits[lid][2]:
            owner.setdefault(c, mission_of(line)[1])
    for path, bases in todo.items():
        for base, items in bases.items():
            try:
                entries.update(read_base(repos[path], base, items, commits, own, days, older, now))
            except Unreadable as e:
                entries.update({lid: e for lid in items})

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
