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
import fnmatch
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # python3 -I drops the script folder
import flow_rules  # noqa: E402
import live_cases  # noqa: E402
import quality_gates  # noqa: E402
import state  # noqa: E402

REFUSED, WAIT, CONFLICT, AWAITED_CONFLICT, CLOSED = 3, 4, 5, 6, 7
STARTED_AGAIN = "started-again"
IN_PROGRESS = ("MERGE_HEAD", "CHERRY_PICK_HEAD", "REVERT_HEAD", "rebase-merge", "rebase-apply")


class Stop(Exception):
    def __init__(self, code, text):
        super().__init__(text)
        self.code = code


def some(paths):
    return ", ".join(paths[:8]) + (", ..." if len(paths) > 8 else "")


class Conflict(Stop):
    def __init__(self, files):
        super().__init__(CONFLICT, f"{len(files)} file(s): {some(files)}")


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


def built_on_closed(slug, m):
    """Does the branch hold work of a closed mission? Also through a mission in between."""
    if not (m.get("stack") or {}).get("ref"):
        return False
    if closed_waits(slug, m):
        return True
    kids = [state.kid_of(slug, w) for w in m.get("waits_for") or []]
    return any(built_on_closed(slug, k) for k in kids if not state.is_merged(k))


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


def ui_now(m):
    """Does the change have a UI file, on the head of now? None when git gives no answer."""
    import mission_ops  # only here: mission_ops imports this module
    try:
        return bool(mission_ops.ui_files(m))
    except (mission_ops.Refused, mission_ops.Failed):
        return None


def proved(slug, m):
    """The proved head of a mission, "" when there is none. A gate that gate-needed would skip counts as passed."""
    head = flow_rules.proved_head(m, covers_of(m), ui_now(m))
    return "" if head and built_on_closed(slug, m) else head


def risk_gate(slug, m):
    """What is missing before the owner may decide about the merge; [] = nothing. All switches off: the steps of the coordinator
    decide, as before."""
    if not any((m.get("flow") or {}).values()):
        return []
    out = ["the merge of the missions that it is built on"] if m.get("stack") else []
    if part(m, "pr", "draft") or part(m, "pr", "greptile_draft"):  # he can not merge a draft, or Greptile did not have its turn
        out.append("the end of the draft")
    wt = worktree_of(m)
    if not wt:
        return out + ["the worktree"]
    if built_on_closed(slug, m):
        out.append("a new start without a closed mission")
    return out + flow_rules.missing_gates(m, sha_of(wt, "HEAD"), covers_of(m), page_may_fail=True, ui=ui_now(m))


def risk_gate_line(missing):
    return f"refused: no risk gate and no \"merge when you like\" yet; missing on the newest commit: {', '.join(missing)}"


def fetch_base(m, merged):
    """origin/<base> after a fetch. Every mission of `merged` must be in it: else its work would be lost in silence."""
    repo, base = m["repo"], m["base_branch"]
    git(repo, "fetch", "-q", "origin", base)
    tip = sha_of(repo, f"refs/remotes/origin/{base}")
    for w, k in merged.items():
        if not k.get("merge_sha"):
            raise Stop(REFUSED, f"{w} is merged, but its state has no merge_sha: nobody can say if origin/{base} has its work")
        if not holds(repo, tip, k["merge_sha"]):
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
    """["<id> <why>"] for each awaited mission whose work in this branch can never merge: it is closed, or it started
    again on a new branch and this one still holds the commits of its old branch."""
    out, on = [], (m.get("stack") or {}).get("on") or {}
    for w in m.get("waits_for") or []:
        k = state.kid_of(slug, w)
        if k is None:
            out.append(f"{w} missing")
        elif not state.is_merged(k) and k.get("stage") in state.TERMINAL:
            out.append(f"{w} {k['stage']}")
        elif not state.is_merged(k) and k.get("pr_closed") is True:
            out.append(f"{w} pr-closed")
        elif not state.is_merged(k) and on.get(w):
            tip = sha_of(m["repo"], f"refs/heads/{part(k, 'worktree', 'branch')}")
            if tip and not holds(m["repo"], tip, on[w]):
                out.append(f"{w} {STARTED_AGAIN}")
    return out


def busy(m):
    """A live loop or a wave of checks proves one commit: the stack must not move the branch under it."""
    wave, live = m.get("wave") or {}, part(m, "build", "live")
    if state.flow_on(m, "wave") and wave.get("open") and not wave.get("end"):
        return f"a wave of checks runs: {', '.join(wave['open'])}"
    return "the live loop runs" if state.flow_on(m, "live_cases") and live == "active" else ""


def idle_worktree(m, also=""):
    """The worktree, when a script may commit in it: no worker, nothing uncommitted, the right branch
    (or the branch `also`)."""
    live = live_workers(m)
    if live:
        raise Stop(WAIT, f"a worker runs: {', '.join(live)}")
    wt, branch = worktree_of(m), part(m, "worktree", "branch")
    if not wt or not branch:
        raise Stop(REFUSED, "the mission has no worktree or branch")
    cur = git(wt, "symbolic-ref", "-q", "--short", "HEAD", check=False).stdout.strip()
    if cur not in (branch, also or branch):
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
    if st and set(st.get("on") or {}) <= set(waits) and not closed_waits(slug, m) and sha_of(repo, f"refs/heads/{ref}"):
        return 0, ref  # run again after a restart: the worktree can exist already, so the branch must not move
    if not st and sha_of(repo, f"refs/heads/{ref}"):
        raise Stop(REFUSED, f"the branch {ref} is there, but not from this mission: it stays. Give it another name first")
    if st:  # a wait was dropped, or an awaited mission started again: the old stack holds the old work
        drop(slug, mid, m)
    tip, heads = compose(slug, m, waits)
    if not heads:
        return 0, f"origin/{m['base_branch']}"
    store(slug, mid, lambda x: x.update(stack=entry(ref, heads, tip)), f"built on {', '.join(heads)}, not merged yet")
    git(repo, "branch", "-f", "--no-track", ref, tip)  # after the state: a branch that the state does not know belongs to somebody else
    return 0, ref


def sync(slug, mid, m):
    """Bring in what is new: a passed commit of an awaited mission, or the base after all of them are merged."""
    st = m.get("stack") or {}
    if not st.get("ref"):
        return 0, "no stack"
    closed = closed_waits(slug, m)
    if closed:
        return CLOSED, f"closed: {', '.join(closed)}"
    if busy(m):
        raise Stop(WAIT, busy(m))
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

    def change(x):
        x.pop("stack", None)
        if ((x.get("stages") or {}).get("preflight") or {}).get("commit"):  # the base run looks one last time what the stack brought in
            x["stages"]["preflight"]["left_stack"] = True

    store(slug, mid, change, f"{ref} is gone")


def gh(*args):
    r = subprocess.run(["gh", "pr", *args], capture_output=True, text=True)
    if r.returncode != 0:
        raise Stop(REFUSED, f"gh pr {args[0]}: {(r.stderr + r.stdout).strip()}")
    return r.stdout


def on_its_own(m):
    """(worktree, branch, head) of a mission that is not built on another one any more."""
    if m.get("stack"):
        raise Stop(REFUSED, "still built on missions that are not merged: the PR stays a draft")
    wt, branch = worktree_of(m), part(m, "worktree", "branch")
    if not wt or not branch:
        raise Stop(REFUSED, "the mission has no worktree or branch")
    return wt, branch, sha_of(wt, "HEAD")


def check_pushed(m):
    """What both ends of a draft ask: stack-pr --ready and pr-ready of a wave."""
    wt, branch, head = on_its_own(m)
    remote = git(wt, "ls-remote", "origin", f"refs/heads/{branch}").stdout.split()
    if not remote or remote[0] != head:
        raise Stop(REFUSED, f"{head[:10]} is not pushed; the PR stays a draft")


def check_ready(slug, mid, m):
    """The owner may merge what is ready: every gate saw this commit, and GitHub has it."""
    if state.flow_on(m, "wave"):
        raise Stop(REFUSED, "a mission with a wave ends its draft with pr-ready")
    _, _, head = on_its_own(m)
    missing = flow_rules.missing_gates(m, head, covers_of(m), page_may_fail=True, ui=ui_now(m))  # the same question as risk_gate
    if missing:
        raise Stop(REFUSED, f"a gate did not pass {head[:10]}: {', '.join(missing)}; the PR stays a draft")
    check_pushed(m)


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


def next_branch(m, wt):
    """<branch>-r2, -r3, ...: the first name that neither this repo nor the remote has."""
    old = part(m, "worktree", "branch")
    root, _, n = old.rpartition("-r")
    root, n = (root, int(n) + 1) if root and n.isdigit() else (old, 2)
    taken = git(wt, "for-each-ref", "--format=%(refname)", "refs/heads", "refs/remotes/origin").stdout.split()
    taken += [line.split()[1] for line in git(wt, "ls-remote", "--heads", "origin").stdout.splitlines()]
    names = {t.replace("refs/heads/", "", 1).replace("refs/remotes/origin/", "", 1) for t in taken}
    while f"{root}-r{n}" in names:
        n += 1
    return f"{root}-r{n}"


def forget_passes(x):
    """First: no child of this mission may start on a pass of the old branch."""
    stages = x.setdefault("stages", {})
    for stage, prefix in flow_rules.GATE_STAGES.values():
        for key in (prefix + "started_head", prefix + "passed_head", "started_cases", "cases_hash"):
            stages.setdefault(stage, {}).pop(key, None)


def reset(x):
    """Every field that belongs to the old branch. references/stack.md names them ("What stack-restart resets")."""
    forget_passes(x)
    stages = x["stages"]
    build = stages.setdefault("build", {})
    build.update(status="pending", done=0)
    for key in ("live", "live_passed_head"):
        build.pop(key, None)
    if state.flow_on(x, "live_cases"):
        live_cases.start_again(x)
    stages["review"].update(status="pending", verdict="")  # rounds goes on: the reports of the old rounds stay
    stages["pr"] = {"status": "pending", "number": 0, "url": "", "greptile": "", "worker": ""}
    stages["precheck"] = {"status": "pending", **{k: v for k, v in stages["precheck"].items() if k == "method"}}
    for stage in ("ui_review", "handoff", "recheck"):
        stages[stage] = {"status": "pending"}
    for key in ("wave", "pr_closed", "stack", "restart"):
        x.pop(key, None)


def put_away(slug, mid, branch):
    """The files that runs of the old branch left go into a folder of their own: a new run must not find them. The mission text,
    the frozen cases, the reports and the fix requests stay."""
    import wave  # only here: wave imports this module
    d = os.path.join(state.ROOT, state.FILES, slug, mid)
    names = (*live_cases.RUN_FILES, *wave.RUN_FILES, "changed-since-*.md", "not-checked.md", "pr-title.txt", "pr-body.md", "pr-body-rest.md",
             "pr-comments.json", "greptile-review*", "pr-final.json")
    old = os.path.join(d, f"before-{branch.replace('/', '-')}")
    for f in sorted(os.listdir(d)) if os.path.isdir(d) else []:
        if os.path.isfile(os.path.join(d, f)) and any(fnmatch.fnmatch(f, n) for n in names):
            os.makedirs(old, exist_ok=True)
            os.replace(os.path.join(d, f), os.path.join(old, f))


def pr_state(m):
    """OPEN, CLOSED or MERGED; "" without a pull request."""
    number, repo = part(m, "pr", "number"), m.get("owner_repo") or ""
    if not number:
        return ""
    try:
        return json.loads(gh("view", str(number), "--repo", repo, "--json", "state")).get("state") or "?"
    except ValueError:
        return "?"


def restart(slug, mid, m):
    """The owner chose to start again without the closed missions: a new branch from the right start, with only the spec
    and the plan. The old branch stays as it is, here and on the remote. Its commits are not in the new history, so a
    closed mission that is merged later is a normal change of the base. The old pull request is closed."""
    plan = m.get("restart")  # set = an earlier run stopped in the middle: do the rest of the same plan
    if not plan:
        closed = closed_waits(slug, m)
        if not (m.get("stack") or {}).get("ref") or not closed:
            raise Stop(REFUSED, "no stack, or no awaited mission is closed")
        wt = idle_worktree(m)
        if pr_state(m) not in ("", "OPEN", "CLOSED"):
            raise Stop(REFUSED, f"PR {part(m, 'pr', 'number')} is merged, or GitHub gave no state")
        waits = [w for w in m["waits_for"] if w not in {x.split()[0] for x in closed if not x.endswith(STARTED_AGAIN)}]
        tip, heads = compose(slug, m, waits)
        commit, tree = tip, clean_tree(m, wt, tip)
        if tree != git(wt, "rev-parse", f"{tip}^{{tree}}").stdout.strip():
            tag = "".join(f"#{t} " for t in state.mission_tickets(m))
            commit = commit_tree(wt, tree, (tip,), f"{tag}docs(plan): add spec and plan")
        plan = {"branch": next_branch(m, wt), "commit": commit, "tip": tip, "on": heads, "waits": waits, "why": ", ".join(closed)}
        store(slug, mid, lambda x: (forget_passes(x), x.update(restart=plan)), f"starts again on {plan['branch']}: {plan['why']}")
    branch, ref = plan["branch"], f"stack/{mid}"
    wt = idle_worktree(m, branch)
    if git(wt, "symbolic-ref", "-q", "--short", "HEAD").stdout.strip() != branch:
        keep_local_files(wt, plan["commit"])
        git(wt, "branch", "-f", "--no-track", branch, plan["commit"])
        git(wt, "switch", "-q", branch)
    if plan["on"]:
        git(wt, "branch", "-f", "--no-track", ref, plan["tip"])
    elif sha_of(wt, f"refs/heads/{ref}"):
        git(wt, "branch", "-D", ref)
    quality_gates.write_stack_mark(wt, ref if plan["on"] else "", [])  # the new history holds no earlier stack
    if pr_state(m) == "OPEN":
        gh("close", str(part(m, "pr", "number")), "--repo", m["owner_repo"], "--comment",
           f"Closed: a change that this one was built on was closed. The work starts again on the branch `{branch}`, and a new pull request follows.")

    put_away(slug, mid, branch)

    def change(x):
        reset(x)
        x["waits_for"] = plan["waits"]
        x["stages"]["worktree"]["branch"] = branch
        if plan["on"]:
            x["stack"] = entry(ref, plan["on"], plan["tip"])
        x["stage"] = "recheck"  # E5 comes next, also when the coordinator stops here

    store(slug, mid, change, f"started again on {branch}")
    return 0, ref if plan["on"] else f"origin/{m['base_branch']}"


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
