#!/usr/bin/env python3
"""A mission's git, file and PR steps, so the coordinator's allowlist needs one rule.

  mission_ops.py docs-commit <slug> <id> --scope S   # SKILL step 5: branch, copy, commit, then clean <repo>
  mission_ops.py prep-commit <slug> <id> --scope S   # Plan mode P1; prints the short sha
  mission_ops.py prep-status <slug> <id>             # P1 recovery: user committed them -> short sha, else exit 1
  mission_ops.py remove-old-plan <slug> <id>         # Plan mode Cleanup: untracked stages.plan.old_path -> rm
  mission_ops.py owner-repo <repo-path>              # intake: origin URL -> owner/repo
  mission_ops.py move-doc <slug> <id> --to <rel>     # Plan mode Switch: move the spec into <repo>/<rel>
  mission_ops.py push <slug> <id>                    # git push -u origin <branch>, mission branch only
  mission_ops.py checkpoint <slug> <id> [--stage S]  # optional WIP commit + git push -u origin <branch> for multi-machine handoff
  mission_ops.py fetch-base <slug> <id>              # git fetch origin <base_branch> in <repo>; prints origin/<base>
  mission_ops.py pr-split <slug> <id> --scope S      # pr-body.md -> pr-title.txt + pr-body-rest.md
  mission_ops.py pr-create <slug> <id>               # gh pr create from those files -> {"number":N,"url":...}
  mission_ops.py pr-comments <slug> <id>             # read only: PR reviews + comments -> <files>/pr-comments.json
  mission_ops.py comment-check <slug> <id> [--name F] # <files>/<F> (default ticket-comment.md): `pass`, or exit 1 with `banned <line>: <word>`
  mission_ops.py gate-block <slug> <id> --gate G --line L [--report P] [--user-text T]  # log the block, write fix-request-<n>.md
  mission_ops.py ui-changed <slug> <id>              # `yes` + the UI files of the diff, or `no`
  mission_ops.py confirm-count <slug> <id>           # open CONFIRM boxes in <files>/qa-handoff.html
  mission_ops.py greptile-delay <slug> <id> [--seconds 300]
  mission_ops.py merge-watch <slug> <id> [--interval 300] [--deadline 21600]
  mission_ops.py gate <slug> <id> <read|spec|plan|verify> [--repo key=path ...]
                                                     # one line: `pass` (exit 0) or `fail <n> <path>` (exit 1)
  mission_ops.py spec-check <slug> <id>              # Intent Contract audit -> spec-check.json (exit 1 on error)
  mission_ops.py diff-check <slug> <id>              # Pre-review static diff audit -> diff-check.json + .md (exit 1 on error)
  mission_ops.py lessons <slug> <id> [--days 30]     # Recent repo gate-block lessons -> factory-lessons.md
  mission_ops.py freeze-cases <slug> <id>            # cases_hash <- the spec's cases block; prints it
  mission_ops.py patterns-add <slug> <id> --stage S --key K [--class C]
  mission_ops.py patterns-escaped <slug> <id> --ticket T
  mission_ops.py patterns-repeat [--min 2] [--notice]  # keys seen in <min> or more missions, one JSON line each

Each one reads the mission with state.load and touches only its repo, worktree,
branch and files folder (ROOT/files/<slug>/<id>/). Exit codes: 0 ok, 3 refused or
bad mission, 2 merge-watch timeout, 1 prep-status not committed, a gate that failed or a comment-check hit; a failing git/gh step
passes its exit code through with its output on stderr. A gate reads only and writes only its own error file
`gate-<stage>.md` and the pattern log; `freeze-cases` is the one command here that writes mission state. Never --force, --no-verify or --amend.
"""
import argparse, json, os, re, shutil, subprocess, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)  # python3 -I drops the script folder
import state  # noqa: E402
import gates  # noqa: E402
import quality_gates  # noqa: E402

GIT_STATE = ("MERGE_HEAD", "CHERRY_PICK_HEAD", "REVERT_HEAD", "rebase-merge", "rebase-apply")


class Refused(Exception):
    pass


class Failed(Exception):
    def __init__(self, code, text):
        super().__init__(text)
        self.code = code


def git(path, *args, check=True):
    r = subprocess.run(["git", "-C", path, *args], capture_output=True, text=True)
    if check and r.returncode != 0:
        raise Failed(r.returncode, (r.stderr + r.stdout).strip())
    return r


def stage(m, name, key):
    return ((m.get("stages") or {}).get(name) or {}).get(key) or ""


def files_dir(a):
    return os.path.join(state.ROOT, state.FILES, a.slug, a.id)


def message(m, kind, scope, title):
    tickets = state.mission_tickets(m)
    if len(tickets) > 1:
        tags = " ".join(f"#{t}" for t in tickets)
        return f"{kind}({scope}): {title} ({tags})"
    ticket = tickets[0] if tickets else ""
    return (f"#{ticket} " if ticket else "") + f"{kind}({scope}): {title}"


def docs(m):
    """The spec and plan paths, once each (one file when spec-is-plan)."""
    out = []
    for p in (stage(m, "spec", "path"), stage(m, "plan", "path")):
        if p and p not in out:
            out.append(p)
    return out


def tracked(repo, path):
    """True unless `ls-files --error-unmatch` exits 1 (untracked)."""
    return git(repo, "ls-files", "--error-unmatch", "--", path, check=False).returncode != 1


def cmd_docs_commit(a, m):
    repo, wt, branch = m["repo"], stage(m, "worktree", "path"), stage(m, "worktree", "branch")
    srcs = docs(m)
    if not branch or not wt or not srcs:
        raise Refused("mission has no worktree branch, worktree path or spec/plan")
    rels = []
    for src in srcs:  # validate every source before any git step
        rel = os.path.relpath(src, repo)
        if rel.startswith(".."):
            raise Refused(f"{src} is outside {repo}")
        rels.append(rel)
    on_branch = git(wt, "symbolic-ref", "-q", "--short", "HEAD", check=False).stdout.strip() == branch
    for src, rel in zip(srcs, rels):
        # a re-run after success: the source is gone but the branch already has the file
        if not os.path.exists(src) and not (on_branch and tracked(wt, rel)):
            raise Refused(f"{src} is missing")
    if not on_branch:  # a re-run after a failed commit is already on the branch
        git(wt, "switch", "-c", branch)
    for src, rel in zip(srcs, rels):
        if os.path.exists(src):
            os.makedirs(os.path.dirname(os.path.join(wt, rel)), exist_ok=True)
            shutil.copyfile(src, os.path.join(wt, rel))
    git(wt, "add", "--", *rels)
    if git(wt, "diff", "--cached", "--quiet", "--", *rels, check=False).returncode != 0:
        git(wt, "commit", "-m", message(m, "docs", a.scope, "add spec and plan"), "--", *rels)
    kept, removed = [], []
    for src in srcs:
        if not os.path.exists(src):
            continue
        if tracked(repo, src):
            kept.append(src)
        else:
            os.remove(src)
            removed.append(src)
    print(json.dumps({"kept": kept, "removed": removed}))


def prep_paths(m):
    """[spec, plan], both under <repo>/<prep_dir>; else Refused."""
    prep = os.path.join(m["repo"], m.get("prep_dir") or "") + os.sep
    paths = [stage(m, "spec", "path"), stage(m, "plan", "path")]
    if not m.get("prep_dir") or not all(p.startswith(prep) for p in paths):
        raise Refused(f"spec and plan must be under {prep}")
    return paths


def cmd_prep_commit(a, m):
    repo = m["repo"]
    paths = prep_paths(m)
    if git(repo, "symbolic-ref", "-q", "HEAD", check=False).returncode != 0:
        raise Refused("detached HEAD")
    for name in GIT_STATE:
        p = git(repo, "rev-parse", "--path-format=absolute", "--git-path", name).stdout.strip()
        if os.path.exists(p):
            raise Refused(f"{name} exists: merge, cherry-pick, revert or rebase in progress")
    try:
        git(repo, "add", "--", *paths)
        git(repo, "commit", "-m", message(m, "docs", a.scope, "add spec and plan"), "--", *paths)
    except Failed:  # the add ran (a failed add may still stage part): unstage both again
        git(repo, "reset", "-q", "--", *paths, check=False)
        raise
    print(git(repo, "rev-parse", "--short", "HEAD").stdout.strip())


def cmd_prep_status(a, m):
    repo, paths = m["repo"], prep_paths(m)
    if git(repo, "status", "--porcelain", "--", *paths).stdout.strip():
        return 1
    sha = git(repo, "log", "-1", "--format=%h", "--", paths[1]).stdout.strip()
    if not sha:
        return 1
    print(sha)


def cmd_remove_old_plan(a, m):
    repo, old = m["repo"], stage(m, "plan", "old_path")
    if not old:
        print(json.dumps({"removed": [], "kept": []}))
        return
    if os.path.relpath(old, repo).startswith(".."):
        raise Refused(f"{old} is outside {repo}")
    if tracked(repo, old):
        print(json.dumps({"kept": [old]}))
    else:
        os.remove(old)
        print(json.dumps({"removed": [old]}))


OWNER_RE = re.compile(r"^(?:git@github\.com:|https://github\.com/)([^/\s]+)/([^/\s]+?)(?:\.git)?/?$")


def owner_repo(repo):
    r = git(repo, "remote", "get-url", "origin", check=False)
    hit = OWNER_RE.match(r.stdout.strip()) if r.returncode == 0 else None
    if not hit:
        raise Refused(f"no GitHub origin in {repo}: {(r.stdout + r.stderr).strip()}")
    return f"{hit.group(1)}/{hit.group(2)}"


def cmd_move_doc(a, m):
    repo, src = m["repo"], stage(m, "spec", "path")
    dst = os.path.join(repo, a.to)
    if not src or os.path.relpath(dst, repo).startswith(".."):
        raise Refused("no spec path, or --to is outside the repo")
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    if tracked(repo, src):
        shutil.copyfile(src, dst)
        action = "copied"
    else:
        shutil.move(src, dst)
        action = "moved"
    print(json.dumps({"path": dst, "action": action}))


def cmd_push(a, m):
    wt, branch = stage(m, "worktree", "path"), stage(m, "worktree", "branch")
    if not wt or not branch:
        raise Refused("mission has no worktree path or branch")
    cur = git(wt, "symbolic-ref", "-q", "--short", "HEAD", check=False).stdout.strip()
    if cur != branch:
        raise Refused(f"current branch is {cur or '(detached)'}, not {branch}")
    r = git(wt, "push", "-u", "origin", branch)
    sys.stderr.write(r.stderr)


def cmd_checkpoint(a, m):
    """Commit any uncommitted worktree changes as a WIP checkpoint and push the mission branch to origin."""
    wt, branch = stage(m, "worktree", "path"), stage(m, "worktree", "branch")
    if not wt or not branch:
        raise Refused("mission has no worktree path or branch")
    if not os.path.isdir(wt):
        raise Refused(f"worktree path does not exist: {wt}")
    for name in GIT_STATE:
        p = git(wt, "rev-parse", "--path-format=absolute", "--git-path", name).stdout.strip()
        if os.path.exists(p):
            raise Refused(f"{name} exists: merge, cherry-pick, revert or rebase in progress")
    cur = git(wt, "symbolic-ref", "-q", "--short", "HEAD", check=False).stdout.strip()
    if cur != branch:
        raise Refused(f"current branch is {cur or '(detached)'}, not {branch}")
    committed = False
    dirty = git(wt, "status", "--porcelain").stdout.strip()
    if dirty:
        git(wt, "add", "-A")
        if git(wt, "diff", "--cached", "--quiet", check=False).returncode != 0:
            st = (a.stage or m.get("stage") or "wip").strip()
            msg = a.message.strip() if a.message else message(m, "wip", a.slug, f"checkpoint at {st}")
            git(wt, "commit", "-m", msg)
            committed = True
    r = git(wt, "push", "-u", "origin", branch)
    sys.stderr.write(r.stderr)
    sha = git(wt, "rev-parse", "--short", "HEAD").stdout.strip()
    print(json.dumps({"branch": branch, "sha": sha, "committed": committed, "pushed": True}))


def cmd_fetch_base(a, m):
    """Epic release (design 6.4): the worktree of a child that waited must start from a base that holds the merges."""
    repo, base = m.get("repo") or "", m.get("base_branch") or ""
    if not repo or not base:
        raise Refused("mission has no repo or base_branch")
    git(repo, "fetch", "origin", base)
    print(f"origin/{base}")


def cmd_pr_split(a, m):
    d = files_dir(a)
    with open(os.path.join(d, "pr-body.md")) as f:
        lines = f.read().splitlines(keepends=True)
    title = lines[0].rstrip("\n") if lines else ""
    if not title or len(title) > 70:
        title = message(m, "feat", a.scope, m.get("title") or "")
    state.write_text(os.path.join(d, "pr-title.txt"), title + "\n")
    state.write_text(os.path.join(d, "pr-body-rest.md"), "".join(lines[1:]))
    print(title)


def cmd_pr_create(a, m):
    d, branch, repo = files_dir(a), stage(m, "worktree", "branch"), m.get("owner_repo") or ""
    if not branch or not repo or not m.get("base_branch"):
        raise Refused("mission has no worktree branch, owner_repo or base_branch")
    with open(os.path.join(d, "pr-title.txt")) as f:
        title = f.read().strip("\n")
    r = subprocess.run(["gh", "pr", "create", "--repo", repo, "--base", m["base_branch"], "--head", branch,
                        "--title", title, "--body-file", os.path.join(d, "pr-body-rest.md")],
                       capture_output=True, text=True)
    if r.returncode == 0:
        url = r.stdout.strip().splitlines()[-1] if r.stdout.strip() else ""
        hit = re.search(r"/pull/(\d+)", url)
        print(json.dumps({"number": int(hit.group(1)) if hit else None, "url": url}))
        return 0
    # "Something went wrong" may still have made the PR: look before failing
    lst = subprocess.run(["gh", "pr", "list", "--repo", repo, "--head", branch, "--state", "all",
                          "--json", "number,url"], capture_output=True, text=True)
    try:
        prs = json.loads(lst.stdout) if lst.returncode == 0 else []
    except ValueError:
        prs = []
    if prs:
        print(json.dumps({"number": prs[0].get("number"), "url": prs[0].get("url")}))
        return 0
    raise Failed(r.returncode, (r.stderr + r.stdout).strip())


def pr_number(m):
    n = stage(m, "pr", "number")
    if not n:
        raise Refused("mission has no stages.pr.number")
    return str(n)


OWNER_REPO = re.compile(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+")
COMMENT_LISTS = (("reviews", "pulls/{n}/reviews"), ("review_comments", "pulls/{n}/comments"),
                 ("issue_comments", "issues/{n}/comments"))


def cmd_pr_comments(a, m):
    """Read only: fixed GET calls, so the coordinator never needs `gh api` (denied in its settings)."""
    n, repo = pr_number(m), m.get("owner_repo") or ""
    if not OWNER_REPO.fullmatch(repo) or ".." in repo or not n.isdigit():
        raise Refused(f"bad owner_repo {repo!r} or PR number {n!r}")
    out = {"pr": int(n), "repo": repo}
    for key, path in COMMENT_LISTS:
        r = subprocess.run(["gh", "api", "-X", "GET", "--paginate", "--slurp", f"repos/{repo}/{path.format(n=n)}"],
                           capture_output=True, text=True)
        if r.returncode != 0:
            raise Failed(r.returncode, (r.stderr + r.stdout).strip())
        try:
            pages = json.loads(r.stdout)
            out[key] = [row for page in pages for row in page]
        except (ValueError, TypeError):
            raise Failed(1, f"{key}: gh did not return a list of pages")
    p = os.path.join(files_dir(a), "pr-comments.json")
    state.write_text(p, json.dumps(out, indent=1) + "\n")
    print(p + "".join(f" {k}={len(out[k])}" for k, _ in COMMENT_LISTS))


# Words of this framework that never go in a ticket comment (memory: no pipeline details in public docs).
BANNED = re.compile(r"(?i)(?<![\w-])(orca|pipeline|coordinator|claude|agents?|dispatch|autogate|marionette|missions?)(?![\w-])"
                    r"|~/\.claude|\b(?:run|ctx|term)_[0-9a-f]{6,}|\bag-\d+-[0-9a-f]{4}\b")
# A published QA handoff link is allowed in a ticket comment (Phuc, 2026-12-11); only the link itself is skipped.
ARTIFACT_LINK = re.compile(r"https://claude\.ai/artifact/[A-Za-z0-9_-]+")


def cmd_comment_check(a, m):
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]*\.md", a.name):
        raise Refused(f"bad comment file name {a.name!r}")
    p = os.path.join(files_dir(a), a.name)
    try:
        with open(p) as f:
            lines = f.read().splitlines()
    except OSError:
        raise Refused(f"{p}: cannot be read")
    hits = [f"banned {i}: {hit.group(0)}" for i, line in enumerate(lines, 1) for hit in BANNED.finditer(ARTIFACT_LINK.sub("", line))]
    print("\n".join(hits) if hits else "pass")
    return 1 if hits else 0


GATES = ("review", "greptile", "precheck", "ui_review", "risk_gate")
GATE_BLOCKS = "gate-blocks.jsonl"  # ROOT/gate-blocks.jsonl: one row per gate FIX, across missions


def cmd_gate_block(a, m):
    """A gate said FIX: write the next fix request for the build and log the block (to improve the build step)."""
    if a.gate not in GATES:
        raise Refused(f"gate {a.gate!r} is not one of {list(GATES)}")
    d = files_dir(a)
    os.makedirs(d, exist_ok=True)
    n = 1 + sum(1 for f in os.listdir(d) if re.fullmatch(r"fix-request-\d+\.md", f))
    p = os.path.join(d, f"fix-request-{n}.md")
    text = f"FIX: {a.line}\ngate: {a.gate}\n" + (f"report: {a.report}\n" if a.report else "") + \
        (f"user: {a.user_text}\n" if a.user_text else "")
    state.write_text(p, text)
    row = {"at": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "slug": a.slug, "id": a.id, "ticket": m.get("ticket") or "",
           "gate": a.gate, "round": n, "line": a.line, "report": a.report or "", "fix_request": p}
    with open(os.path.join(state.ROOT, GATE_BLOCKS), "a") as f:
        f.write(json.dumps(row) + "\n")
    promoted = False
    if m.get("risk_tier") == "fast":
        m["risk_tier"] = "full"
        m.setdefault("events", []).append({"at": state.now(), "text": f"promoted to full lane: {a.gate} gate block"})
        state.save(a.slug, a.id, m)
        promoted = True
    out = {"round": n, "path": p}
    if promoted:
        out["promoted_to_full"] = True
    print(json.dumps(out))


UI_DIR = re.compile(r"(^|/)(widgets?|screens?|pages?)/")
UI_IMPORT = re.compile(r"""^\s*import\s+['"]package:flutter/(material|widgets|cupertino)\.dart['"]""", re.M)
WEB_UI = (".tsx", ".jsx", ".css", ".scss")


def cmd_ui_changed(a, m):
    wt = stage(m, "worktree", "path")
    if not wt or not m.get("base_branch"):
        raise Refused("mission has no worktree path or base_branch")
    names = git(wt, "diff", "--name-only", f"{m['base_branch']}...HEAD").stdout.split()
    hits = []
    for p in names:
        if p.endswith(WEB_UI) or (p.endswith(".dart") and UI_DIR.search(p)):
            hits.append(p)
        elif p.endswith(".dart"):
            r = git(wt, "show", f"HEAD:{p}", check=False)  # a deleted file has no HEAD copy: path rule only
            if r.returncode == 0 and UI_IMPORT.search(r.stdout):
                hits.append(p)
    print("\n".join(["yes", *hits]) if hits else "no")


def _count_spec_confirms(spec_path):
    """Count open CONFIRM checklist items in a qa-handoff.spec.yaml or .spec.json."""
    try:
        with open(spec_path, "r", encoding="utf-8") as fh:
            raw = fh.read()
    except OSError:
        return None
    if spec_path.endswith(".json"):
        try:
            data = json.loads(raw)
        except ValueError:
            return None
        count = 0
        for blk in data.get("blocks") or []:
            if not isinstance(blk, dict) or blk.get("type") != "checklist":
                continue
            is_confirm_block = str(blk.get("id") or "").startswith("confirm")
            for item in blk.get("items") or []:
                if not isinstance(item, dict):
                    continue
                text = str(item.get("text") or "")
                done = item.get("done") is True
                if not done and (is_confirm_block or text.lstrip().startswith("CONFIRM:")):
                    count += 1
        return count
    # Lightweight stdlib YAML parser for ak-render checklist items (no PyYAML needed under python3 -I).
    count = 0
    in_confirm_block = False
    in_items = False
    cur_item = None
    def flush_item():
        nonlocal count, cur_item
        if cur_item is None:
            return
        text = cur_item.get("text", "")
        done = cur_item.get("done") is True
        if not done and (in_confirm_block or text.lstrip().startswith("CONFIRM:")):
            count += 1
        cur_item = None
    for line in raw.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if stripped.startswith("- type:"):
            flush_item()
            in_confirm_block = False
            in_items = False
            continue
        if stripped.startswith("id:"):
            val = stripped.split(":", 1)[1].strip().strip("'\"")
            if val.startswith("confirm"):
                in_confirm_block = True
            continue
        if stripped == "items:":
            flush_item()
            in_items = True
            continue
        if in_items and stripped.startswith("- "):
            flush_item()
            body = stripped[2:].strip()
            if body.startswith("{") and body.endswith("}"):
                inner = body[1:-1]
                tm = re.search(r'\btext:\s*(?:"([^"]*)"|\'([^\']*)\'|([^,}]+))', inner)
                dm = re.search(r'\bdone:\s*(true|false)\b', inner, re.IGNORECASE)
                text = (tm.group(1) or tm.group(2) or tm.group(3) or "").strip() if tm else ""
                done = bool(dm and dm.group(1).lower() == "true")
                cur_item = {"text": text, "done": done}
                flush_item()
            else:
                cur_item = {"text": "", "done": False}
                if body.startswith("text:"):
                    cur_item["text"] = body.split(":", 1)[1].strip().strip("'\"")
                elif body.startswith("done:"):
                    cur_item["done"] = body.split(":", 1)[1].strip().lower() == "true"
            continue
        if in_items and cur_item is not None:
            if stripped.startswith("text:"):
                cur_item["text"] = stripped.split(":", 1)[1].strip().strip("'\"")
            elif stripped.startswith("done:"):
                cur_item["done"] = stripped.split(":", 1)[1].strip().lower() == "true"
    flush_item()
    return count


def cmd_confirm_count(a, m):
    fdir = files_dir(a)
    name = getattr(a, "name", None) or "qa-handoff.html"
    if os.path.basename(name) != name or "/" in name or "\\" in name:
        raise Refused(f"bad confirm-count name: {name}")
    stem = name[:-5] if name.endswith(".html") else os.path.splitext(name)[0]
    for ext in (".spec.yaml", ".spec.yml", ".spec.json"):
        sp = os.path.join(fdir, stem + ext)
        if os.path.isfile(sp):
            n = _count_spec_confirms(sp)
            if n is not None:
                print(n)
                return
    p = os.path.join(fdir, name)
    try:
        with open(p) as f:
            html = f.read()
    except OSError:
        raise Refused(f"{p}: cannot be read")
    print(len(re.findall(r"""<span\b[^>]*\bclass=["'](?:[^"']*\s)?cf(?:\s[^"']*)?["']""", html)))


def cmd_greptile_delay(a, m):
    n = pr_number(m)
    time.sleep(a.seconds)
    print(f"greptile delay over for {a.id} PR {n}")


def cmd_merge_watch(a, m):
    n, deadline = pr_number(m), time.time() + a.deadline
    while time.time() < deadline:
        r = subprocess.run(["gh", "pr", "view", n, "--repo", m.get("owner_repo") or "",
                            "--json", "number,state,mergedAt,mergeCommit,closedAt"],
                           capture_output=True, text=True)
        out = r.stdout.strip() if r.returncode == 0 else ""
        try:
            st = json.loads(out).get("state", "")
        except Exception:
            st = ""
        if st in ("MERGED", "CLOSED"):
            state.write_text(os.path.join(files_dir(a), "pr-final.json"), out + "\n")
            print(f"PR {n} ({a.id}) is {st}: {out}")
            return 0
        time.sleep(a.interval)
    print(f"TIMEOUT: PR {n} still open after 6h")
    return 2


PATTERNS = "patterns.jsonl"  # ROOT/patterns.jsonl: one row per failure, across missions (design 5.14)
NOTICED = "patterns-noticed.json"  # keys that already got a repeat notice


def pattern_row(a, stage_name, key, klass="", escaped=False, ticket=""):
    row = {"at": state.now(), "mission": f"{a.slug}/{a.id}", "stage": stage_name, "key": key,
           "class": klass, "escaped": escaped, "ticket": ticket}
    state.append_text(os.path.join(state.ROOT, PATTERNS), json.dumps(row))


def read_patterns():
    p = os.path.join(state.ROOT, PATTERNS)
    if not os.path.exists(p):
        return []
    rows = []
    with open(p) as f:
        for line in f:
            if line.strip():
                try:
                    row = json.loads(line)
                    if not isinstance(row, dict):
                        raise ValueError(line)
                except ValueError:
                    raise Refused(f"bad pattern file: {p}")
                rows.append(row)
    return rows


def gate_repos(a, m):
    """Repo key -> path for citations. Default: the mission's repo under its slug."""
    out = {}
    for item in a.repo or []:
        key, sep, path = item.partition("=")
        if not sep or not key or not path:
            raise Refused(f"--repo wants key=path, got {item}")
        out[key] = path
    if not out and m.get("repo"):
        out[a.slug] = m["repo"]
    return out


def cmd_gate(a, m):
    d = files_dir(a)
    findings, frozen = os.path.join(d, "requirement-findings.md"), m.get("cases_hash") or ""
    if a.stage not in ("read", "spec", "plan", "verify"):
        raise Refused(f"no gate for stage {a.stage}")
    repos = gate_repos(a, m)
    try:
        if a.stage == "read":
            errs = gates.gate_read(list(stage(m, "read", "paths") or []), repos, findings)
        elif a.stage == "spec":
            errs = gates.gate_spec(stage(m, "spec", "path"), findings)
        elif a.stage == "plan":
            errs = gates.gate_plan(stage(m, "plan", "path"), stage(m, "spec", "path"), frozen)
        else:
            errs = gates.gate_verify(os.path.join(d, "verify.json"), stage(m, "spec", "path"), frozen,
                                     stage(m, "worktree", "path"), os.path.join(d, "found-defects.md"), d)
    except Exception as e:  # a gate that breaks is not a gate that failed: exit 3, never exit 1 with no line
        raise Refused(f"gate {a.stage} broke: {type(e).__name__}: {e}")
    out = os.path.join(d, f"gate-{a.stage}.md")
    if not errs:
        if os.path.exists(out):  # the error list of an earlier, failed run of this gate
            os.remove(out)
        print("pass")
        return 0
    state.write_text(out, "".join(f"- {code}: {text}\n" for code, text in errs))
    for code in sorted({code for code, _ in errs}):
        pattern_row(a, a.stage, code)
    print(f"fail {len(errs)} {out}")
    return 1


def cmd_freeze_cases(a, m):
    block, cases = gates.parse_cases(gates.read_text(stage(m, "spec", "path")) or "")[:2]
    if block is None or not cases:
        raise Refused("the spec has no case in a cases block")
    m["cases_hash"] = gates.cases_hash(block)
    state.save(a.slug, a.id, m)
    print(m["cases_hash"])


def cmd_patterns_add(a, m):
    pattern_row(a, a.stage, a.key, a.klass or "")


def cmd_patterns_escaped(a, m):
    pattern_row(a, "escaped", "escaped", escaped=True, ticket=a.ticket)


def cmd_spec_check(a, m):
    sp = stage(m, "spec", "path")
    if not sp:
        raise Refused("mission has no spec path")
    res = quality_gates.check_spec(sp)
    d = files_dir(a)
    os.makedirs(d, exist_ok=True)
    out = os.path.join(d, "spec-check.json")
    state.write_json(out, res)
    print(json.dumps({
        "ok": res["ok"],
        "errors": len(res["errors"]),
        "warnings": len(res["warnings"]),
        "ac_count": len(res["ac_ids"]),
        "high_risk_assumptions": len(res["high_risk_assumptions"]),
        "path": out,
    }))
    return 0 if res["ok"] else 1


def cmd_diff_check(a, m):
    wt, base = stage(m, "worktree", "path"), m.get("base_branch") or ""
    if not wt or not base:
        raise Refused("mission has no worktree path or base_branch")
    res = quality_gates.check_diff(
        wt, base, stage(m, "spec", "path"), stage(m, "plan", "path"),
        tickets=state.mission_tickets(m),
    )
    d = files_dir(a)
    os.makedirs(d, exist_ok=True)
    out_json = os.path.join(d, "diff-check.json")
    out_md = os.path.join(d, "diff-check.md")
    state.write_json(out_json, res)
    state.write_text(out_md, quality_gates.format_diff_check_md(res))
    fl = res.get("fast_lane") or {}
    promoted = False
    if m.get("risk_tier") == "fast" and fl.get("promote"):
        reasons = "; ".join(fl.get("reasons") or ["threshold exceeded"])
        m["risk_tier"] = "full"
        m.setdefault("events", []).append({"at": state.now(), "text": f"promoted to full lane: {reasons}"})
        state.save(a.slug, a.id, m)
        promoted = True
    print(json.dumps({
        "ok": res["ok"],
        "errors": len(res["errors"]),
        "warnings": len(res["warnings"]),
        "stats": res["stats"],
        "fast_lane": fl,
        "promoted_to_full": promoted,
        "path": out_md,
    }))
    return 0 if res["ok"] else 1


def cmd_lessons(a, m):
    res = quality_gates.build_lessons(state.ROOT, a.slug, days=a.days, limit=a.limit)
    d = files_dir(a)
    os.makedirs(d, exist_ok=True)
    out = os.path.join(d, "factory-lessons.md")
    state.write_text(out, res["markdown"])
    print(json.dumps({"path": out, "count": res["count"], "by_gate": res["by_gate"]}))
    return 0


def patterns_repeat(a):
    by = {}
    for row in read_patterns():
        by.setdefault(row.get("key") or "", set()).add(row.get("mission") or "")
    hits = {k: sorted(v) for k, v in sorted(by.items()) if k and len(v) >= a.min}
    for key, missions in hits.items():
        print(json.dumps({"key": key, "missions": missions}))
    if a.notice:
        p = os.path.join(state.ROOT, NOTICED)
        try:
            with open(p) as f:
                noticed = json.load(f)
            if not isinstance(noticed, list):
                raise ValueError(p)
        except FileNotFoundError:
            noticed = []
        except ValueError:
            raise Refused(f"bad file: {p}")
        for key, missions in hits.items():
            if key not in noticed:  # one writer (the coordinator); a crash here can repeat a notice, never lose one
                state.notice_add("pattern", f"repeat pattern {key}: {', '.join(missions)}")
                noticed.append(key)
                state.write_json(p, noticed)
    return 0


def main():
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("owner-repo").add_argument("repo_path")
    pr = sub.add_parser("patterns-repeat")
    pr.add_argument("--min", type=int, default=2)
    pr.add_argument("--notice", action="store_true")
    cmds = {}
    for name, fn in (("docs-commit", cmd_docs_commit), ("prep-commit", cmd_prep_commit),
                     ("prep-status", cmd_prep_status), ("remove-old-plan", cmd_remove_old_plan),
                     ("move-doc", cmd_move_doc), ("push", cmd_push), ("checkpoint", cmd_checkpoint), ("fetch-base", cmd_fetch_base), ("pr-split", cmd_pr_split),
                     ("pr-create", cmd_pr_create), ("pr-comments", cmd_pr_comments), ("comment-check", cmd_comment_check), ("gate-block", cmd_gate_block),
                     ("ui-changed", cmd_ui_changed), ("confirm-count", cmd_confirm_count), ("gate", cmd_gate), ("freeze-cases", cmd_freeze_cases),
                     ("spec-check", cmd_spec_check), ("diff-check", cmd_diff_check), ("lessons", cmd_lessons),
                     ("patterns-add", cmd_patterns_add), ("patterns-escaped", cmd_patterns_escaped),
                     ("greptile-delay", cmd_greptile_delay), ("merge-watch", cmd_merge_watch)):
        s = sub.add_parser(name)
        s.add_argument("slug")
        s.add_argument("id")
        cmds[name] = (fn, s)
    for name in ("docs-commit", "prep-commit", "pr-split"):
        cmds[name][1].add_argument("--scope", required=True)
    cmds["move-doc"][1].add_argument("--to", required=True)
    cmds["checkpoint"][1].add_argument("--stage", default="")
    cmds["checkpoint"][1].add_argument("--message", default="")
    cmds["comment-check"][1].add_argument("--name", default="ticket-comment.md")
    cmds["confirm-count"][1].add_argument("--name", default="qa-handoff.html")
    for flag, req in (("--gate", True), ("--line", True), ("--report", False), ("--user-text", False)):
        cmds["gate-block"][1].add_argument(flag, required=req)
    cmds["gate"][1].add_argument("stage")
    cmds["gate"][1].add_argument("--repo", action="append")
    cmds["patterns-add"][1].add_argument("--stage", required=True)
    cmds["patterns-add"][1].add_argument("--key", required=True)
    cmds["patterns-add"][1].add_argument("--class", dest="klass")
    cmds["patterns-escaped"][1].add_argument("--ticket", required=True)
    cmds["lessons"][1].add_argument("--days", type=int, default=30)
    cmds["lessons"][1].add_argument("--limit", type=int, default=8)
    cmds["greptile-delay"][1].add_argument("--seconds", type=float, default=300)
    cmds["merge-watch"][1].add_argument("--interval", type=float, default=300)
    cmds["merge-watch"][1].add_argument("--deadline", type=float, default=6 * 3600)
    a = p.parse_args()
    if a.cmd == "owner-repo":  # intake: runs before the mission exists
        try:
            print(owner_repo(a.repo_path))
            return 0
        except Refused as e:
            print(f"refused: {e}", file=sys.stderr)
            return 3
    if a.cmd == "patterns-repeat":  # across missions: no mission argument
        try:
            return patterns_repeat(a)
        except Refused as e:
            print(f"refused: {e}", file=sys.stderr)
            return 3
    try:
        m = state.load(a.slug, a.id)
    except (OSError, ValueError) as e:
        print(f"mission {a.slug}/{a.id}: {e}", file=sys.stderr)
        return 3
    try:
        return cmds[a.cmd][0](a, m) or 0
    except Refused as e:
        print(f"refused: {e}", file=sys.stderr)
        return 3
    except Failed as e:
        print(str(e), file=sys.stderr)
        return e.code
    except OSError as e:
        print(str(e), file=sys.stderr)
        return 3


if __name__ == "__main__":
    sys.exit(main())
