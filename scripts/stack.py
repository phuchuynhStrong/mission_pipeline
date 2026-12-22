#!/usr/bin/env python3
"""Build on missions that are not merged yet (design 2026-12-23, part 4b). No model, stdlib only.

A child of an epic with the switch `stack` gets the local branch stack/<id>: the awaited branches, merged, and nothing else.
Its worktree starts there and merges only that branch, so `git diff stack/<id>...HEAD` is always its own work
(quality_gates.base_ref). Called by mission_ops.py (stack-start, ...) and by state.py (epic ready).

Every function returns (exit code, one line). Merges are made without a checkout: a conflict leaves nothing behind.
"""
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # python3 -I drops the script folder
import flow_rules  # noqa: E402
import quality_gates  # noqa: E402
import state  # noqa: E402

REFUSED, WAIT, CONFLICT = 3, 4, 5


class Stop(Exception):
    def __init__(self, code, text):
        super().__init__(text)
        self.code = code


class Conflict(Stop):
    def __init__(self, files):
        super().__init__(CONFLICT, f"{len(files)} file(s): {', '.join(files[:8])}" + (", ..." if len(files) > 8 else ""))


# ---------- git ----------
def git(where, *args, check=True):
    r = subprocess.run(["git", "-C", where, *args], capture_output=True, text=True)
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
        raise Conflict([x for x in r.stdout.splitlines()[1:] if x.strip()])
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


def proved(m):
    """The proved head of a mission, "" when there is none. A gate that gate-needed would skip counts as passed."""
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

    return flow_rules.proved_head(m, covers)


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
    heads = {w: proved(k) if k else "" for w, k in kids.items() if w not in merged}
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
    """Before each command of a mission with a stack: the branch exists, and the worktree has its mark."""
    st, wt = m.get("stack") or {}, worktree_of(m)
    if not st.get("ref") or not wt:
        return
    if not sha_of(wt, f"refs/heads/{st['ref']}"):
        if not sha_of(wt, st.get("head") or "-"):
            return
        git(wt, "branch", "-f", "--no-track", st["ref"], st["head"])
    ref, past = quality_gates.stack_mark(wt)
    if ref != st["ref"]:
        quality_gates.write_stack_mark(wt, st["ref"], past)


def live_workers(m):
    settled = m.get("settled") or []
    return [d for d in m.get("dispatches") or [] if d not in settled]


# ---------- commands ----------
def start(slug, mid, m):
    """Before the worktree: make stack/<id>. Prints the ref that the worktree starts from."""
    if not state.flow_on(m, "stack"):
        raise Stop(REFUSED, "the switch stack is off for this mission")
    if worktree_of(m):
        raise Stop(REFUSED, "the mission has a worktree already: stack-sync")
    if not m.get("waits_for") or not m.get("repo") or not m.get("base_branch"):
        raise Stop(REFUSED, "the mission waits for nothing, or has no repo or base_branch")
    repo, ref = m["repo"], f"stack/{mid}"
    if (m.get("stack") or {}).get("ref") == ref and sha_of(repo, f"refs/heads/{ref}"):
        return 0, ref  # run again after a restart: the worktree can exist already, so the branch must not move
    tip, heads = compose(slug, m, m["waits_for"])
    if not heads:
        return 0, f"origin/{m['base_branch']}"
    git(repo, "branch", "-f", "--no-track", ref, tip)
    store(slug, mid, lambda x: x.update(stack=entry(ref, heads, tip)), f"built on {', '.join(heads)}, not merged yet")
    return 0, ref


COMMANDS = {"stack-start": start}


def run(name, slug, mid, m, *args):
    try:
        return COMMANDS[name](slug, mid, m, *args)
    except Stop as e:
        return e.code, str(e)
