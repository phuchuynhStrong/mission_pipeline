#!/usr/bin/env python3
"""Build on missions that are not merged yet (design 2026-12-23, part 4b). No model, stdlib only.

A child of an epic with the switch `stack` gets the local branch stack/<id>: the awaited branches, merged, and nothing else.
Its worktree starts there and merges only that branch, so `git diff stack/<id>...HEAD` is always its own work
(quality_gates.base_ref). Called by mission_ops.py (stack-start, ...) and by state.py (epic ready).

Every function returns (exit code, one line). Merges are made without a checkout: a conflict leaves nothing behind.
"""
import json
import os
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # python3 -I drops the script folder
import flow_rules  # noqa: E402
import quality_gates  # noqa: E402
import state  # noqa: E402

REFUSED, WAIT, CONFLICT, AWAITED_CONFLICT, CLOSED = 3, 4, 5, 6, 7
IN_PROGRESS = ("MERGE_HEAD", "CHERRY_PICK_HEAD", "REVERT_HEAD", "rebase-merge", "rebase-apply")


class Stop(Exception):
    def __init__(self, code, text):
        super().__init__(text)
        self.code = code


class Conflict(Stop):
    def __init__(self, text):
        super().__init__(CONFLICT, text)


def some(paths):
    return ", ".join(paths[:8]) + (", ..." if len(paths) > 8 else "")


# ---------- git ----------
def git(where, *args, check=True, env=None):
    r = subprocess.run(["git", "-C", where, *args], capture_output=True, text=True, env=env)
    if check and r.returncode != 0:
        raise Stop(REFUSED, f"git {args[0]}: {(r.stderr + r.stdout).strip()}")
    return r


def sha_of(where, name):
    r = git(where, "rev-parse", "-q", "--verify", f"{name}^{{commit}}", check=False)
    return r.stdout.strip() if r.returncode == 0 else ""


def holds(where, commit, part):
    """Is `part` in the history of `commit`?"""
    return git(where, "merge-base", "--is-ancestor", part, commit, check=False).returncode == 0


def merge_tree(where, ours, theirs):
    r = git(where, "merge-tree", "--write-tree", "--name-only", "--no-messages", ours, theirs, check=False)
    if r.returncode == 1:
        files = [x for x in r.stdout.splitlines()[1:] if x.strip()]
        raise Conflict(f"{len(files)} file(s): {some(files)}")
    if r.returncode != 0:
        raise Stop(REFUSED, f"git merge-tree: {(r.stderr + r.stdout).strip()}")
    return r.stdout.split()[0]


def commit_tree(where, tree, parents, text):
    return git(where, "commit-tree", tree, *[x for p in parents for x in ("-p", p)], "-m", text).stdout.strip()


def join(where, ours, theirs, text):
    """The commit that holds both. A merge commit only when neither holds the other."""
    if not ours or holds(where, theirs, ours):
        return theirs
    if holds(where, ours, theirs):
        return ours
    return commit_tree(where, merge_tree(where, ours, theirs), (ours, theirs), text)


# ---------- the mission ----------
def part(m, stage, key):
    return ((m.get("stages") or {}).get(stage) or {}).get(key) or ""


def worktree_of(m):
    wt = part(m, "worktree", "path")
    return wt if wt and os.path.isdir(wt) else ""


def store(slug, mid, change, event):
    """Load the mission again right before the save: git ran for a while, and another command can save in that time."""
    m = state.load(slug, mid)
    change(m)
    m.setdefault("events", []).append({"at": state.now(), "text": event})
    state.save(slug, mid, m)
    return m


def built_on_closed(slug, m):
    """Does the branch hold work of a closed mission? Also through a mission in between that is closed itself, or that
    started again while this one still holds its old commits."""
    st = m.get("stack") or {}
    if not st.get("ref"):
        return False
    if closed_waits(slug, m):
        return True
    for w in m.get("waits_for") or []:
        k = state.kid_of(slug, w)
        if state.is_merged(k):
            continue
        if built_on_closed(slug, k) or (k.get("restarted") and not holds(m["repo"], st["head"], k["restarted"])):
            return True
    return False


def covers_of(m):
    """covers(gate, seen, head): gate-needed would skip this gate on head after its pass on seen."""
    import mission_ops  # only here: mission_ops imports this module
    wt, base = worktree_of(m), m.get("base_branch") or ""

    def covers(gate, seen, head):
        if not wt or not holds(wt, head, seen):
            return False
        try:
            files, _, merges = mission_ops.mission_changes(wt, base, seen, head)
        except mission_ops.Failed:
            return False
        return flow_rules.gate_rule(gate, flow_rules.change_kind(sorted(files), merges)) == "skip"

    return covers


def proved(slug, m):
    """The proved head of a mission, "" when there is none. A gate that gate-needed would skip counts as passed."""
    head = flow_rules.proved_head(m, covers_of(m))
    return "" if head and built_on_closed(slug, m) else head


def fetch_base(m, merged):
    """origin/<base> after a fetch. Every mission of `merged` must be in it: else its work would be lost in silence."""
    repo, base = m["repo"], m["base_branch"]
    git(repo, "fetch", "-q", "origin", base)
    tip = sha_of(repo, f"refs/remotes/origin/{base}")
    for w, k in merged.items():
        if k.get("merge_sha") and not holds(repo, tip, k["merge_sha"]):
            raise Stop(REFUSED, f"{w} is merged, but its merge commit is not in origin/{base}")
    return tip


def compose(slug, m, waits):
    """(commit, {awaited id: head}) that holds every awaited mission. {} = all are merged, the commit is the base."""
    kids = {w: state.kid_of(slug, w) for w in waits}
    merged = {w: k for w, k in kids.items() if state.is_merged(k)}
    heads = {w: proved(slug, k) if k else "" for w, k in kids.items() if w not in merged}
    not_yet = [w for w, head in heads.items() if not head]
    if not_yet:
        raise Stop(WAIT, f"waits: {', '.join(not_yet)} not proved")
    tip = fetch_base(m, merged) if merged or not heads else ""
    for w, head in heads.items():
        try:
            tip = join(m["repo"], tip, head, f"Merge {part(kids[w], 'worktree', 'branch') or w}")
        except Conflict as e:
            raise Stop(CONFLICT, f"conflict of {w} with the other awaited missions in {e}")
    return tip, heads


def entry(ref, heads, head):
    return {"ref": ref, "on": heads, "head": head, "base": ""}


def bind(m):
    """Before each command of a mission: with a stack the branch exists and the worktree has its mark. Without one there
    is no mark: another command can have written it again from a state that it read before the stack was left."""
    st, wt = m.get("stack") or {}, worktree_of(m)
    if not wt or not (st.get("ref") or state.flow_on(m, "stack")):
        return
    if not st.get("ref"):
        ref, past = quality_gates.stack_mark(wt)
        if ref:
            quality_gates.write_stack_mark(wt, "", past)
            if holds(wt, "HEAD", f"refs/heads/{ref}"):  # nothing is lost
                git(wt, "branch", "-D", ref)
        return
    if not sha_of(wt, f"refs/heads/{st['ref']}"):
        if not sha_of(wt, st.get("head") or "-"):
            return
        git(wt, "branch", "-f", "--no-track", st["ref"], st["head"])
    ref, past = quality_gates.stack_mark(wt)
    if ref != st["ref"]:
        quality_gates.write_stack_mark(wt, st["ref"], past)


def live_workers(m):
    """The dispatches that can still work. A worker that stopped without worker_done is never settled, but its lane ended."""
    over = set(m.get("settled") or [])
    for e in m.get("events") or []:
        lane = e.get("lane") if isinstance(e, dict) else None
        if isinstance(lane, dict) and lane.get("dispatch"):
            (over.add if lane.get("phase") == "end" else over.discard)(lane["dispatch"])
    over |= set(m.get("settled") or [])
    return [d for d in m.get("dispatches") or [] if d not in over]


def closed_waits(slug, m):
    """["<id> <why>"] for each awaited mission that can never merge."""
    out = []
    for w in m.get("waits_for") or []:
        k = state.kid_of(slug, w)
        if k is None:
            out.append(f"{w} missing")
        elif not state.is_merged(k) and k.get("stage") in state.TERMINAL:
            out.append(f"{w} {k['stage']}")
        elif not state.is_merged(k) and k.get("pr_closed") is True:
            out.append(f"{w} pr-closed")
    return out


def idle_worktree(m):
    """The worktree, when a script may commit in it: no worker, nothing uncommitted, the right branch."""
    live = live_workers(m)
    if live:
        raise Stop(WAIT, f"a worker runs: {', '.join(live)}")
    wt, branch = worktree_of(m), part(m, "worktree", "branch")
    if not wt or not branch:
        raise Stop(REFUSED, "the mission has no worktree or branch")
    cur = git(wt, "symbolic-ref", "-q", "--short", "HEAD", check=False).stdout.strip()
    if cur != branch:
        raise Stop(REFUSED, f"current branch is {cur or '(detached)'}, not {branch}")
    for name in IN_PROGRESS:
        if os.path.exists(git(wt, "rev-parse", "--path-format=absolute", "--git-path", name).stdout.strip()):
            raise Stop(REFUSED, f"{name} exists: merge, cherry-pick, revert or rebase in progress")
    dirty = git(wt, "status", "--porcelain").stdout.splitlines()
    if dirty:
        raise Stop(REFUSED, f"{len(dirty)} uncommitted file(s) in the worktree: {dirty[0][3:]}")
    return wt


def keep_local_files(wt, commit):
    """git overwrites a file that .gitignore names without a word. Stop before that."""
    new = git(wt, "-c", "core.quotepath=off", "diff", "--no-renames", "--name-only", "--diff-filter=A", "HEAD", commit).stdout.splitlines()
    here = [p for p in new if os.path.lexists(os.path.join(wt, p))]
    if here:
        known = {p.lower() for p in git(wt, "-c", "core.quotepath=off", "ls-files").stdout.splitlines()}  # a new case of a name
        here = [p for p in here if p.lower() not in known]
    if here:
        raise Stop(REFUSED, f"{len(here)} local file(s) that git does not track would be overwritten: {some(here)}")


# ---------- a dropped mission that is merged after all ----------
def blob(where, tree, path):
    return git(where, "rev-parse", "-q", "--verify", f"{tree}:{path}", check=False).stdout.strip()


def is_lost(wt, path, before, ours, theirs, touched):
    """Is the change of `path` from before to theirs missing in ours? touched = the child solved this file itself."""
    if ours == theirs or theirs == before:
        return False
    if ours == before:
        return True
    if before and ours and theirs:
        r = git(wt, "merge-file", "--object-id", ours, before, theirs, check=False)
        if r.returncode == 0:
            return r.stdout.strip() != ours
    return not touched  # both changed the same lines: only a person can say, and only after the merge


def removed(m, wt, theirs):
    """({dropped id: [its files that the branch takes out of theirs]}, [ids that are back]).
    stack-restart keeps the old commits in the history. When the dropped mission is merged later, git thinks that this
    branch has its work already and deleted it on purpose: a merge has no conflict and the pull request removes the work."""
    lost, back = {}, []
    waiting = {w: d for w, d in (m.get("dropped") or {}).items() if holds(wt, theirs, d["head"])}
    if not waiting:
        return lost, back
    ours, conflicts = "HEAD", []
    if not holds(wt, "HEAD", theirs):
        r = git(wt, "merge-tree", "--write-tree", "--name-only", "--no-messages", "HEAD", theirs, check=False)
        if r.returncode not in (0, 1):
            raise Stop(REFUSED, f"git merge-tree: {(r.stderr + r.stdout).strip()}")
        ours, *conflicts = r.stdout.splitlines()
    for w, d in waiting.items():
        came = ""  # the child's commit before the merge that brought the work in
        for line in git(wt, "rev-list", "--reverse", "--first-parent", "--merges", "--parents", f"{d['at']}..HEAD").stdout.splitlines():
            _, first, *others = line.split()
            if any(holds(wt, p, d["head"]) for p in others):
                came = first
                break
        paths = git(wt, "-c", "core.quotepath=off", "diff", "--no-renames", "--name-only", f"{d['at']}^2...{d['head']}").stdout.splitlines()
        gone = []
        for p in paths:
            touched = bool(came) and blob(wt, "HEAD", p) != blob(wt, came, p)
            if p in conflicts:
                bad = not came
            else:
                bad = is_lost(wt, p, blob(wt, d["at"], p), blob(wt, ours, p), blob(wt, theirs, p), touched)
            gone += [p] if bad else []
        if gone:
            lost[w] = gone
        elif came:
            back.append(w)
    return lost, back


def check_removed(slug, mid, m, wt, theirs):
    """Stop with the way of a conflict while a merge of theirs would remove a merged mission. Forgets those that are back."""
    lost, back = removed(m, wt, theirs)
    if back:
        def forget(x):
            x["dropped"] = {w: d for w, d in (x.get("dropped") or {}).items() if w not in back}
        store(slug, mid, forget, f"the work of {', '.join(back)} is back")
    if lost:
        base = f"origin/{m['base_branch']}"
        said = "; ".join(f"{w} is merged, but this branch removes its work in {some(p)}" for w, p in lost.items())
        raise Conflict(f"conflict with {base}: {said}. After the merge bring that work back from {base} and keep your own changes")


def merge_into_child(wt, ref):
    """Merge the stack into the branch of the child. A conflict is found before the worktree is touched."""
    if holds(wt, "HEAD", ref):
        return
    try:
        tree = merge_tree(wt, "HEAD", ref)
    except Conflict as e:
        raise Stop(CONFLICT, f"conflict with {ref} in {e}")
    keep_local_files(wt, tree)
    r = git(wt, "merge", "--no-ff", "--no-edit", ref, check=False)
    if r.returncode != 0:
        git(wt, "merge", "--abort", check=False)
        raise Stop(REFUSED, f"git merge: {(r.stderr + r.stdout).strip()}")


def pr_target(slug, m):
    """The base of the pull request: the branch of the one awaited mission that is open, else the base branch.
    An open mission that another open one is built on does not count: the other one holds it."""
    base, on = m.get("base_branch") or "", (m.get("stack") or {}).get("on") or {}
    if not on:
        return base
    kids = {w: state.kid_of(slug, w) for w in m.get("waits_for") or []}
    is_open = [w for w, k in kids.items() if on.get(w) and k and not state.is_merged(k)]
    tips = [w for w in is_open if not any(x != w and on[x] != on[w] and holds(m["repo"], on[x], on[w]) for x in is_open)]
    return (part(kids[tips[0]], "worktree", "branch") or base) if len(tips) == 1 else base


# ---------- commands ----------
def start(slug, mid, m):
    """Before the worktree: make stack/<id>. Prints the ref that the worktree starts from."""
    if not state.flow_on(m, "stack"):
        raise Stop(REFUSED, "the switch stack is off for this mission")
    if worktree_of(m):
        raise Stop(REFUSED, "the mission has a worktree already: stack-sync")
    st, waits = m.get("stack") or {}, m.get("waits_for") or []
    if not (waits or st) or not m.get("repo") or not m.get("base_branch"):
        raise Stop(REFUSED, "the mission waits for nothing, or has no repo or base_branch")
    repo, ref = m["repo"], f"stack/{mid}"
    if st and set(st.get("on") or {}) <= set(waits) and sha_of(repo, f"refs/heads/{ref}"):
        return 0, ref  # run again after a restart: the worktree can exist already, so the branch must not move
    if st:  # a wait was dropped: the old stack holds that mission
        drop(slug, mid, m)
    tip, heads = compose(slug, m, waits)
    if not heads:
        return 0, f"origin/{m['base_branch']}"
    git(repo, "branch", "-f", "--no-track", ref, tip)
    store(slug, mid, lambda x: x.update(stack=entry(ref, heads, tip)), f"built on {', '.join(heads)}, not merged yet")
    return 0, ref


def sync(slug, mid, m):
    """Bring in what is new: a passed commit of an awaited mission, or the base after all of them are merged."""
    st = m.get("stack") or {}
    if not st.get("ref"):
        if m.get("dropped"):
            check_removed(slug, mid, m, idle_worktree(m), fetch_base(m, {}))
        return 0, "no stack"
    closed = closed_waits(slug, m)
    if closed:
        return CLOSED, f"closed: {', '.join(closed)}"
    wt, ref, late = idle_worktree(m), st["ref"], []
    head = sha_of(wt, f"refs/heads/{ref}")
    if not head:
        raise Stop(REFUSED, f"{ref} is lost")
    kids = {w: state.kid_of(slug, w) for w in m.get("waits_for") or []}
    merged = {w: k for w, k in kids.items() if state.is_merged(k)}
    new, on, base = head, dict(st.get("on") or {}), st.get("base") or ""
    if len(merged) < len(kids):
        for w, k in kids.items():
            passed = "" if w in merged else proved(slug, k)
            if not passed:
                continue
            if holds(wt, new, passed):
                on[w] = passed  # also after a stop between the branch and the state
                continue
            try:
                new, on[w] = join(wt, new, passed, f"Merge {part(k, 'worktree', 'branch') or w}"), passed
            except Conflict as e:
                late.append(f"{w} in {e}")
    elif not base:
        # The bridge: the files of the base, on top of the stack. After a squash merge both sides added the lines of the
        # awaited mission; with the old stack as the merge base only the work of the child is left to merge.
        base = fetch_base(m, merged)
        new = commit_tree(wt, f"{base}^{{tree}}", (head, base), f"Merge origin/{m['base_branch']} into {ref}")
    if new != head:
        git(wt, "branch", "-f", "--no-track", ref, new)
    if (on, new, base) != (st.get("on") or {}, st.get("head"), st.get("base") or ""):
        store(slug, mid, lambda x: x["stack"].update(on=on, head=new, base=base), f"{ref} moved to {new[:10]}")
    check_removed(slug, mid, m, wt, new)
    merge_into_child(wt, ref)
    if base:
        leave(slug, mid, wt, ref, new)
        return 0, f"all awaited missions are merged: built on origin/{m['base_branch']} now"
    if late:
        return AWAITED_CONFLICT, f"the awaited missions conflict with each other: {'; '.join(late)}"
    return 0, f"built on {ref} at {new[:10]}"


def leave(slug, mid, wt, ref, head):
    """The state goes last: after a crash before it, the same command does the rest."""
    quality_gates.write_stack_mark(wt, "", quality_gates.stack_mark(wt)[1] + [head])
    git(wt, "branch", "-D", ref)
    store(slug, mid, lambda x: x.pop("stack", None), f"{ref} is gone")


def gh(*args):
    r = subprocess.run(["gh", "pr", *args], capture_output=True, text=True)
    if r.returncode != 0:
        raise Stop(REFUSED, f"gh pr {args[0]}: {(r.stderr + r.stdout).strip()}")
    return r.stdout


def check_ready(slug, mid, m):
    """The owner may merge what is ready: every gate saw this commit, GitHub has it, and it removes no merged mission."""
    if m.get("stack"):
        raise Stop(REFUSED, "still built on missions that are not merged: the PR stays a draft")
    wt, branch = worktree_of(m), part(m, "worktree", "branch")
    if not wt or not branch:
        raise Stop(REFUSED, "the mission has no worktree or branch")
    head, seen = sha_of(wt, "HEAD"), proved(slug, m)
    # the review runs again after every change that counts, so when it does not, no gate does
    if not seen or (seen != head and not covers_of(m)("review", seen, head)):
        raise Stop(REFUSED, f"a gate did not pass {head[:10]}: gate-needed says which one must run; the PR stays a draft")
    remote = git(wt, "ls-remote", "origin", f"refs/heads/{branch}").stdout.split()
    if not remote or remote[0] != head:
        raise Stop(REFUSED, f"{head[:10]} is not pushed; the PR stays a draft")
    if m.get("dropped"):
        check_removed(slug, mid, m, wt, fetch_base(m, {}))


def pr(slug, mid, m, ready=False):
    """Point the pull request to its right base. It touches no worktree, so a worker can run."""
    if ready:
        check_ready(slug, mid, m)
    number, repo, base = str(part(m, "pr", "number")), m.get("owner_repo") or "", pr_target(slug, m)
    if not number:
        return 0, "no pull request yet"
    if not repo or not base:
        raise Stop(REFUSED, "mission has no owner_repo or base_branch")
    gh("edit", number, "--repo", repo, "--base", base)
    try:
        now = json.loads(gh("view", number, "--repo", repo, "--json", "baseRefName")).get("baseRefName")
    except ValueError:
        now = ""
    if now != base:
        raise Stop(REFUSED, f"PR {number} is against {now or '?'}, not {base}")
    if ready:
        gh("ready", number, "--repo", repo)
    return 0, f"PR {number} is against {base}" + (", ready for review" if ready else "")


def clean_tree(m, wt, tip):
    """The files of tip plus the spec and the plan of the mission, as a tree."""
    with tempfile.TemporaryDirectory() as d:
        env = {**os.environ, "GIT_INDEX_FILE": os.path.join(d, "index")}
        git(wt, "read-tree", tip, env=env)
        for path in {part(m, "spec", "path"), part(m, "plan", "path")} - {""}:
            rel = os.path.relpath(os.path.realpath(path), os.path.realpath(wt))
            entry_of = "" if rel.startswith("..") else git(wt, "ls-tree", "HEAD", "--", rel).stdout.strip()
            if entry_of:
                mode, _, blob = entry_of.split("\t")[0].split()
                git(wt, "update-index", "--add", "--cacheinfo", f"{mode},{blob},{rel}", env=env)
        return git(wt, "write-tree", env=env).stdout.strip()


def restart(slug, mid, m):
    """An awaited mission is closed: throw the code of the child away and start again without that mission. One commit on
    top, so no history is rewritten and the branch and its pull request stay."""
    st, closed = m.get("stack") or {}, [x.split()[0] for x in closed_waits(slug, m)]
    if not st.get("ref") or not closed:
        raise Stop(REFUSED, "no stack, or no awaited mission is closed")
    wt, ref = idle_worktree(m), st["ref"]
    waits = [w for w in m["waits_for"] if w not in closed]
    tip, heads = compose(slug, m, waits)
    old = sha_of(wt, "HEAD")
    new = commit_tree(wt, clean_tree(m, wt, tip), (old, tip), f"Start again without {', '.join(closed)}")

    def forget(x):  # before the code goes: a child of this one must not start on a pass of the old code
        stages = x.setdefault("stages", {})
        for stage, prefix in flow_rules.GATE_STAGES.values():
            for key in (prefix + "started_head", prefix + "passed_head"):
                stages.setdefault(stage, {}).pop(key, None)
        stages.setdefault("build", {}).update(status="pending", done=0)
        stages["ui_review"]["status"] = "pending"
        stages["handoff"].update(status="pending", decision=None)

    keep_local_files(wt, new)
    store(slug, mid, forget, f"start again without {', '.join(closed)}")
    git(wt, "merge", "-q", "--ff-only", new)
    if heads:
        git(wt, "branch", "-f", "--no-track", ref, tip)
    quality_gates.write_stack_mark(wt, ref if heads else "", quality_gates.stack_mark(wt)[1] + [st.get("head") or old, old])
    if not heads and sha_of(wt, f"refs/heads/{ref}"):
        git(wt, "branch", "-D", ref)

    def change(x):
        x["waits_for"] = waits
        x.pop("stack", None)
        if heads:
            x["stack"] = entry(ref, heads, tip)
        x["restarted"] = new
        x["dropped"] = {**(x.get("dropped") or {}), **{w: {"head": st["on"][w], "at": new} for w in closed if (st.get("on") or {}).get(w)}}
        x["stage"] = "recheck"  # E5 comes next, also when the coordinator stops here
        x["stages"].setdefault("recheck", {})["status"] = "pending"

    store(slug, mid, change, f"started again without {', '.join(closed)}")
    return 0, ref if heads else f"origin/{m['base_branch']}"


def drop(slug, mid, m):
    """After an abort: the branch stack/<id> goes away. The worktree and every other branch stay."""
    ref = (m.get("stack") or {}).get("ref")
    if not ref:
        return 0, "no stack"
    if worktree_of(m):
        quality_gates.write_stack_mark(worktree_of(m), "", quality_gates.stack_mark(worktree_of(m))[1])
    if sha_of(m["repo"], f"refs/heads/{ref}"):
        git(m["repo"], "branch", "-D", ref)
    store(slug, mid, lambda x: x.pop("stack", None), f"{ref} is gone")
    return 0, f"{ref} is gone"


COMMANDS = {"stack-start": start, "stack-sync": sync, "stack-pr": pr, "stack-restart": restart, "stack-drop": drop}


def run(name, slug, mid, m, **args):
    try:
        return COMMANDS[name](slug, mid, m, **args)
    except Stop as e:
        return e.code, str(e)
