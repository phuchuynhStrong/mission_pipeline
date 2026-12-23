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
  mission_ops.py stack-start|stack-sync|stack-pr [--ready]|stack-restart|stack-drop <slug> <id>
                                                     # build on missions that are not merged: stack.py, references/stack.md
  mission_ops.py patterns-add <slug> <id> --stage S --key K [--class C]
  mission_ops.py patterns-escaped <slug> <id> --ticket T
  mission_ops.py patterns-repeat [--min 2] [--notice]  # keys seen in <min> or more missions, one JSON line each
  mission_ops.py later-fixes [--days 14] [--no-fetch] | --not-a-defect <sha>   # all missions -> ROOT/later-fixes.json; prints the counts

Each one reads the mission with state.load and touches only its repo, worktree,
branch and files folder (ROOT/files/<slug>/<id>/). Exit codes: 0 ok, 3 refused or
bad mission, 2 merge-watch timeout, 1 prep-status not committed, a gate that failed or a comment-check hit; a failing git/gh step
passes its exit code through with its output on stderr. A gate reads only and writes only its own error file
`gate-<stage>.md` and the pattern log; `freeze-cases` and the stack commands write mission state. Never --force, --no-verify or --amend.
"""
import argparse, http.client, json, os, re, shutil, subprocess, sys, time, urllib.parse, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)  # python3 -I drops the script folder
import state  # noqa: E402
import gates  # noqa: E402
import quality_gates  # noqa: E402
import flow_rules  # noqa: E402
import stack  # noqa: E402
import later_fixes  # noqa: E402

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
    r = subprocess.run(["gh", "pr", "create", "--repo", repo, "--base", stack.pr_target(a.slug, m), "--head", branch,
                        "--title", title, "--body-file", os.path.join(d, "pr-body-rest.md"),
                        *(["--draft"] if m.get("stack") else [])],  # it cannot be merged before the missions under it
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


# user_review: "Request fix" on the mission page; conflict: base-check; early_choices: a changed answer after the build began
GATES = ("review", "greptile", "precheck", "ui_review", "risk_gate", "user_review", "conflict", "early_choices")
GATE_BLOCKS = "gate-blocks.jsonl"  # ROOT/gate-blocks.jsonl: one row per gate FIX, across missions


def block_findings(report):
    """The open findings of a gate report, so the log says what was wrong (the lessons of the next build)."""
    if not (report or "").endswith(".md"):
        return []
    try:
        with open(report, encoding="utf-8", errors="replace") as f:
            return quality_gates.report_findings(f.read())
    except OSError:
        return []


def cmd_gate_block(a, m):
    """A gate said FIX: write the next fix request for the build and log the block (to improve the build step)."""
    if a.gate not in GATES:
        raise Refused(f"gate {a.gate!r} is not one of {list(GATES)}")
    d = files_dir(a)
    os.makedirs(d, exist_ok=True)
    n = 1 + sum(1 for f in os.listdir(d) if re.fullmatch(r"fix-request-\d+\.md", f))
    p = os.path.join(d, f"fix-request-{n}.md")
    reports = a.report or []
    text = f"FIX: {a.line}\ngate: {a.gate}\n" + "".join(f"report: {r}\n" for r in reports) + \
        (f"user: {a.user_text}\n" if a.user_text else "")
    state.write_text(p, text)
    row = {"at": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "slug": a.slug, "id": a.id, "ticket": m.get("ticket") or "",
           "gate": a.gate, "round": n, "line": a.line, "report": reports[0] if reports else "", "fix_request": p,
           "user_text": a.user_text or "", "findings": [f for r in reports for f in block_findings(r)]}
    with open(os.path.join(state.ROOT, GATE_BLOCKS), "a") as f:
        f.write(json.dumps(row) + "\n")
    promoted = False
    if m.get("risk_tier") == "fast" and a.gate != "conflict":  # a merge of the base says nothing about the change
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
    names = git(wt, "diff", "--name-only", f"{quality_gates.base_ref(wt, m['base_branch'])}...HEAD").stdout.split()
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


def cmd_greptile_delay(a, m):  # replaced by greptile-wait; kept for a coordinator session that loaded the older skill
    n = pr_number(m)
    time.sleep(a.seconds)
    print(f"greptile delay over for {a.id} PR {n}")


def greptile_items(repo, n, since):
    """Greptile reviews and comments on the PR that are newer than `since` (epoch seconds). None = gh failed."""
    total = 0
    for path, field in ((f"issues/{n}/comments", "updated_at"), (f"pulls/{n}/reviews", "submitted_at"),
                        (f"pulls/{n}/comments", "updated_at")):
        r = subprocess.run(["gh", "api", "-X", "GET", "--paginate", "--slurp", f"repos/{repo}/{path}"],
                           capture_output=True, text=True)
        if r.returncode != 0:
            return None
        try:
            rows = [row for page in json.loads(r.stdout) for row in page]
        except (ValueError, TypeError):
            return None
        for row in rows:
            at = state.ms_of(row.get(field) or "")
            if "greptile" in str((row.get("user") or {}).get("login") or "").lower() and at and at / 1000 >= since:
                total += 1
    return total


def cmd_greptile_wait(a, m):
    """Wait for Greptile without a model. Exit 0: it wrote. Exit 4: it wrote nothing. Exit 6: GitHub gave no answer."""
    n, repo = pr_number(m), m.get("owner_repo") or ""
    if not OWNER_REPO.fullmatch(repo) or ".." in repo or not n.isdigit():
        raise Refused(f"bad owner_repo {repo!r} or PR number {n!r}")
    if str(stage(m, "pr", "greptile")).strip().lower() in ("none", "skipped"):
        print(f"GREPTILE skip: it gave no rating on the first round of PR {n}")  # owner rule, 2026-12-20
        return 4
    head = git(stage(m, "worktree", "path"), "log", "-1", "--format=%ct", check=False)
    since = float(head.stdout.strip() or 0) if head.returncode == 0 else 0.0
    deadline, read = time.time() + a.deadline, False
    while True:
        found = greptile_items(repo, n, since)
        read = read or found is not None
        if found:
            print(f"GREPTILE here: {found} new item(s) on PR {n}")
            return 0
        if time.time() + a.interval > deadline:
            if not read:
                print(f"GREPTILE unknown: gh could not read PR {n}")
                return 6
            print(f"GREPTILE none: nothing on PR {n} after {int(a.deadline // 60)} min")
            return 4
        time.sleep(a.interval)


# ---------- ticket pack: the whole ticket for the workers, not only its description ----------
TICKET_ID = re.compile(r"[A-Za-z][A-Za-z0-9]*-\d+")
MEDIA_HOST = "uploads.linear.app"
MEDIA_EXT = {"image/png": "png", "image/jpeg": "jpg", "image/gif": "gif", "image/webp": "webp"}
MEDIA_MAX, MEDIA_BYTES = 12, 8 * 1024 * 1024
OWN_POST = re.compile(r"^\s*(?:## Dev check results|The test handoff for this change is ready)", re.I)


def fetch_media(url):
    """(content type, bytes) of one ticket upload; None when it is not a small image on Linear's upload host."""
    def ours(link):
        u = urllib.parse.urlsplit(link)
        return u.scheme == "https" and u.hostname == MEDIA_HOST

    try:
        if not ours(url):
            return None
        with urllib.request.urlopen(url, timeout=20) as r:
            kind = (r.headers.get("Content-Type") or "").split(";")[0].strip().lower()
            if kind not in MEDIA_EXT or not ours(r.geturl()):  # a redirect must stay on the upload host
                return None
            data = r.read(MEDIA_BYTES + 1)
    except (OSError, ValueError, http.client.HTTPException):
        return None
    return (kind, data) if len(data) <= MEDIA_BYTES else None


def quoted(text):
    """Every line behind "> ": text from Linear stays data and can never look like a section of this brief."""
    return "\n".join(("> " + line).rstrip() for line in (text or "").strip().splitlines())


def person(row):
    u = row.get("user") or row.get("creator") or {}
    return u.get("displayName") or u.get("name") or "unknown"


def ticket_section(ticket, res, media_dir, level):
    """Markdown of one ticket at heading `level`, plus counts. Images are saved to media_dir and linked by path."""
    issue, h = res.get("issue") or {}, "#" * (level + 1)
    names = lambda rows: ", ".join(x.get("name") or "" for x in rows or [])
    lines = [f"{'#' * level} {ticket}: {' '.join((issue.get('title') or '').split())}", "", issue.get("url") or "", ""]
    facts = [("State", (issue.get("state") or {}).get("name")), ("Priority", issue.get("priorityLabel")),
             ("Labels", names(issue.get("labels"))), ("Project", (issue.get("project") or {}).get("name")),
             ("Written by", f"{person(issue)}, {(issue.get('createdAt') or '')[:10]}")]
    lines += [" · ".join(f"{k}: {v}" for k, v in facts if v), ""]

    comments = sorted(res.get("comments") or [], key=lambda c: c.get("createdAt") or "")
    kept = [c for c in comments if (c.get("body") or "").strip() and not OWN_POST.match(c["body"])]
    said = "\n".join([issue.get("description") or "", *(c["body"] for c in kept)])

    paths, shots, missed = {}, [], 0
    for md in res.get("inlineMedia") or []:
        url = md.get("url") or ""
        plain = url.split("?")[0]
        if not md.get("linearUpload") or plain in paths or plain not in said:
            continue  # not an upload, a repeat, or a picture of an earlier check post
        got = fetch_media(url) if len(paths) < MEDIA_MAX else None
        if not got:
            missed += 1
            continue
        os.makedirs(media_dir, exist_ok=True)
        p = os.path.join(media_dir, f"{ticket.lower()}-{len(paths) + 1}.{MEDIA_EXT[got[0]]}")
        with open(p, "wb") as f:
            f.write(got[1])
        paths[plain] = p
        shots.append(f"- {p}" + (f" — {' '.join(md['altText'].split())}" if md.get("altText") else ""))

    def local(text):
        # a signed or plain upload link becomes the saved file; the signature never reaches the file
        return re.sub(rf"https://{re.escape(MEDIA_HOST)}/[^\s)>\]\"]+",
                      lambda u: paths.get(u.group(0).split("?")[0], u.group(0).split("?")[0]), text or "")

    lines += [f"{h} Description", "", quoted(local(issue.get("description"))) or "(empty)", ""]
    if kept:
        lines += [f"{h} Comments (oldest first; a later comment can change the description)", ""]
        for c in kept:
            lines += [f"**{person(c)}, {(c.get('createdAt') or '')[:10]}:**", "", quoted(local(c["body"])), ""]
            if c.get("bodyTruncated"):
                lines += ["(This comment is cut: open the ticket for the rest.)", ""]
    more = [k for k, v in ((res.get("meta") or {}).get("sections") or {}).items() if isinstance(v, dict) and v.get("hasMore")]
    if more:
        lines += [f"(Linear has more {', '.join(sorted(more))} than this list: open the ticket.)", ""]
    if len(comments) > len(kept):
        lines += [f"({len(comments) - len(kept)} earlier check or handoff post(s) left out: they say what was built, not what is right.)", ""]
    links = [r for r in res.get("relations") or [] if (r.get("relatedIssue") or {}).get("identifier")]
    if links:
        lines += [f"{h} Linked tickets", ""]
        lines += [f"- {r.get('relationship') or r.get('type')} {r['relatedIssue']['identifier']}: {' '.join((r['relatedIssue'].get('title') or '').split())}" for r in links]
        lines.append("")
    if shots or missed:
        lines += [f"{h} Images (open each one with the Read tool)", "", *shots]
        lines += [f"- {missed} more file(s) not saved (video, too large, or over the limit): open the ticket"] if missed else []
        lines.append("")
    return "\n".join(lines), {"comments": len(kept), "images": len(shots), "links": len(links)}


def cmd_ticket_pack(a, m):
    """Write mission.md: every active ticket from Linear (description, comments, links, images; quoted as data),
    then the owner's words (owner-text.md) and his product rules. With no ticket: the last two only."""
    tickets = state.mission_tickets(m)
    bad = [t for t in tickets if not TICKET_ID.fullmatch(t)]
    if bad:
        raise Refused(f"bad ticket id {bad[0]!r}")
    d = files_dir(a)
    p = os.path.join(d, "mission.md")
    if os.path.exists(p) and not a.refresh:
        raise Refused(f"{p} exists; use --refresh to read the ticket again")
    bundle, parts, total = len(tickets) > 1, [], {"comments": 0, "images": 0, "links": 0}
    for t in tickets:
        r = subprocess.run(["orca", "linear", "issue", t, "--comments", "--attachments", "--relations", "--json"],
                           capture_output=True, text=True)
        try:
            j = json.loads(r.stdout)
        except ValueError:
            j = {}
        if r.returncode != 0 or not j.get("ok") or not (j.get("result") or {}).get("issue"):
            raise Failed(r.returncode or 1, f"{t}: {(r.stderr or r.stdout).strip()[:400]}")
        meta = j["result"].get("meta") or {}
        if meta.get("partial") or meta.get("includeErrors"):  # never a brief that silently misses the comments
            raise Failed(1, f"{t}: Linear gave only a part of the ticket: {json.dumps(meta.get('includeErrors') or [])[:300]}")
        text, counts = ticket_section(t, j["result"], os.path.join(d, "media"), 2 if bundle else 1)
        parts.append(text)
        total = {k: total[k] + counts[k] for k in total}
    head = [f"# {m.get('title') or a.id}", ""] if len(tickets) != 1 else []
    head += [f"Tickets: {', '.join(tickets)}", ""] if bundle else []
    owner = ""
    if os.path.exists(os.path.join(d, "owner-text.md")):
        with open(os.path.join(d, "owner-text.md"), encoding="utf-8") as f:
            owner = f.read().strip()
    if not tickets and not owner:
        raise Refused("mission has no ticket and no owner-text.md")
    tail = []
    if owner:
        tail += ["## Words of the owner for this mission (they win over the ticket)", "", owner, ""]
    rules = [r for r in state.active_rules() if r.get("kind") == "product"]
    if rules:
        tail += ["## Standing product rules of the owner (they answer a question the ticket leaves open)", ""]
        tail += [f"- {r['id']} ({r['at'][:10]}): {r['text']}" for r in rules] + [""]
    os.makedirs(d, exist_ok=True)
    state.write_text(p, "\n".join(head + parts + tail).rstrip() + "\n")
    print(json.dumps({"path": p, "tickets": len(tickets), **total, "owner_rules": len(rules)}))


# ---------- ask early, check early (design 2026-12-22) ----------
CHOICES, ANSWERS, NOT_CHECKED = "early-choices.json", "owner-choices.md", "not-checked.md"


def cmd_choices(a, m):
    """The [HIGH] assumptions of the spec as questions for the owner -> <files>/early-choices.json."""
    sp = stage(m, "spec", "path")
    if not sp:
        raise Refused("mission has no spec path")
    with open(sp, encoding="utf-8", errors="replace") as f:
        found = flow_rules.spec_choices(f.read())
    p = os.path.join(files_dir(a), CHOICES)
    state.write_json(p, found)
    print(json.dumps({"count": len(found), "path": p}))


def cmd_choices_answer(a, m):
    """Compare owner-choices.md with the marked answers. Exit 0 = as marked, 5 = the owner changed something."""
    d = files_dir(a)
    with open(os.path.join(d, CHOICES), encoding="utf-8") as f:
        choices = json.load(f)
    with open(os.path.join(d, ANSWERS), encoding="utf-8") as f:
        got = flow_rules.compare_answer(choices, f.read())
    if not got["changed"] and not got["text"]:
        print("same")
        return 0
    parts = [f"{c['id']} {c['topic']}: {c['now']} (not: {c['was']})" for c in got["changed"]]
    print("changed: " + "; ".join(parts + ([" ".join(got["text"].split())] if got["text"] else [])))
    return 5


def cmd_base_check(a, m):
    """Does the branch merge with the newest base? Touches no file of the worktree. Exit 0 = clean, 5 = conflict.
    A mission on a stack is checked against its stack: the base comes in after the awaited missions are merged."""
    wt, base = stage(m, "worktree", "path"), m.get("base_branch") or ""
    if not wt or not base:
        raise Refused("mission has no worktree path or base_branch")
    stack_ref, other = quality_gates.stack_mark(wt)[0], "FETCH_HEAD"
    if stack_ref:
        base = other = stack_ref
    else:
        git(wt, "fetch", "-q", "origin", base)
    if m.get("dropped"):  # a mission that this one started again without, and that is merged after all
        try:
            stack.check_removed(a.slug, a.id, m, wt, other)
        except stack.Conflict as e:
            print(e)
            return 5
    r = git(wt, "merge-tree", "--write-tree", "--name-only", "--no-messages", "HEAD", other, check=False)
    if r.returncode == 0:
        print("clean")
        return 0
    if r.returncode != 1:
        raise Failed(r.returncode, (r.stderr + r.stdout).strip())
    files = [x for x in r.stdout.splitlines()[1:] if x.strip()]
    print(f"conflict with {base} in {len(files)} file(s): {', '.join(files[:8])}" + (", ..." if len(files) > 8 else ""))
    return 5


def cmd_precheck_verdict(a, m):
    """go (0), retry (6) or stop (5) from the JSON of a dev precheck; writes <files>/not-checked.md."""
    try:
        with open(a.src, encoding="utf-8") as f:
            doc = json.load(f)
    except (OSError, ValueError) as e:
        print(f"stop: the precheck left no readable result ({e.__class__.__name__})")
        return 5
    v = flow_rules.precheck_verdict(doc)
    p, items = os.path.join(files_dir(a), NOT_CHECKED), v["not_checked"]
    if stage(m, "precheck", "walk") == "changed" and os.path.exists(p):  # this run walked only the changed screens
        with open(p, encoding="utf-8") as f:
            items = flow_rules.still_not_checked([x[2:].rstrip("\n") for x in f if x.startswith("- ")], doc, items)
    lines = [f"# Not checked by the dev precheck ({len(items)})", "", f"Result: {v['why']}", ""]
    lines += [f"- {x}" for x in items] or ["Everything planned was checked."]
    state.write_text(p, "\n".join(lines) + "\n")
    print(f"{v['next']}: {v['why']}")
    return {"go": 0, "stop": 5, "retry": 6}[v["next"]]


def gate_fields(m, gate):
    stage_name, prefix = flow_rules.GATE_STAGES[gate]
    st = m.setdefault("stages", {}).setdefault(stage_name, {})
    return st, prefix + "started_head", prefix + "passed_head"


def store_gate(a, change):
    """Load the mission again right before the save and change only this gate's fields: gate-needed runs git for a
    while, and another command can save the mission in that time."""
    m = state.load(a.slug, a.id)
    change(*gate_fields(m, a.gate))
    state.save(a.slug, a.id, m)


def mission_changes(wt, base, seen, head):
    """(files of the mission's own commits, files a merge resolved by hand, merges of the base) from seen to head.
    A merge of the mission's stack, also of one that is gone, is a merge of the base."""
    files, by_hand, merges = set(), set(), 0
    names = lambda *args: set(git(wt, *args).stdout.split("\n")) - {""}
    bases = [quality_gates.base_ref(wt, base), *quality_gates.stack_mark(wt)[1]]
    of_base = lambda p: any(git(wt, "merge-base", "--is-ancestor", p, ref, check=False).returncode == 0 for ref in bases)
    # --first-parent: the commits that a merge brings in are not commits of this branch
    for line in git(wt, "rev-list", "--first-parent", "--parents", f"{seen}..{head}").stdout.splitlines():
        sha, first, *others = line.split() + [""]
        others = [p for p in others if p]
        if not others:
            files |= names("diff-tree", "-r", "--no-commit-id", "--name-only", sha)
        elif all(of_base(p) for p in others):
            merges += 1
            by_hand |= names("show", "--remerge-diff", "--format=", "--name-only", sha)
        else:  # another branch came in: all its files are new to the gates
            files |= names("diff", "--name-only", first, sha)
    return files, by_hand, merges


def cmd_gate_needed(a, m):
    """Must this gate run (again)? Exit 0 = yes ("run all" or "run changed"), 4 = "skip". In doubt it runs.
    On "run" it stores the head that the gate starts on; gate-pass uses it."""
    wt = stage(m, "worktree", "path")
    if not wt:
        raise Refused("mission has no worktree path")
    head = git(wt, "rev-parse", "HEAD").stdout.strip()
    st, _, passed = gate_fields(m, a.gate)
    seen, files, by_hand = st.get(passed) or "", set(), set()
    if not seen:
        rule, said = "all", "it has not passed yet"
    elif git(wt, "merge-base", "--is-ancestor", seen, head, check=False).returncode != 0:
        rule, said = "all", "the head it saw is not on this branch any more"
    else:
        files, by_hand, merges = mission_changes(wt, m.get("base_branch") or "", seen, head)
        kind = flow_rules.change_kind(sorted(files), merges)
        rule = flow_rules.gate_rule(a.gate, kind)
        said = {"nothing": "nothing changed since it passed", "docs": "only docs changed since it passed",
                "tests": "only tests changed since it passed",
                "merge": f"only {merges} merge(s) of the base since it passed"}.get(kind, f"{kind} files changed since it passed")
    if rule == "skip":
        print(f"skip: {said}")
        return 4

    def begin(fresh, started_at, _):
        fresh[started_at] = head
        if a.gate == "precheck":
            fresh["walk"] = rule  # precheck-verdict: a run of all cases starts a new list of what was not checked

    store_gate(a, begin)
    if files or by_hand:
        p = os.path.join(files_dir(a), f"changed-since-{a.gate}.md")
        state.write_text(p, f"# Changed since {a.gate} passed at {seen[:10]}\n\n{said}\n\n" + "".join(
            f"- {f}{' (merge conflict, resolved by hand)' if f in by_hand else ''}\n" for f in sorted(files | by_hand)))
        said += f"; {p}"
    print(f"run {rule}: {said}")
    return 0


def cmd_gate_pass(a, m):
    """The gate passed: what it saw is the head at its start, not a commit that came while it ran."""
    st, started, passed = gate_fields(m, a.gate)
    if not st.get(started):
        raise Refused(f"{a.gate} has no start: run gate-needed before the gate (nothing stored, so it runs again)")

    def end(fresh, started_at, passed_at):
        fresh[passed_at] = fresh.pop(started_at, st[started])

    store_gate(a, end)
    print(st[started])


def cmd_stack(a, m):
    """stack-start, stack-sync, ...: the work is in stack.py."""
    code, line = stack.run(a.cmd, a.slug, a.id, m, **({"ready": a.ready} if a.cmd == "stack-pr" else {}))
    print(line, file=sys.stderr if code == 3 else sys.stdout)
    return code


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


def cmd_doc_check(a, m):
    """The writer's own check of a spec or plan before worker_done: names of local files, and [HIGH] assumptions
    that the owner cannot answer on a card. Writes nothing."""
    with open(a.path, encoding="utf-8", errors="replace") as f:
        text = f.read()
    hits = [(n, line.strip()) for n, line in enumerate(text.splitlines(), 1) if quality_gates.LOCAL_REF_RE.search(line)]
    forms = flow_rules.choice_form_errors(text)
    for n, line in hits:
        print(f"{n}: {line[:160]}")
    for line in forms:
        print(line)
    said = ([f"{len(hits)} line(s) name files that exist only on this Mac"] if hits else []) + \
        ([f"{len(forms)} [HIGH] line(s) have no answers to choose from"] if forms else [])
    print("; ".join(said) or "pass")
    return 1 if said else 0


def cmd_diff_check(a, m):
    wt, base = stage(m, "worktree", "path"), m.get("base_branch") or ""
    if not wt or not base:
        raise Refused("mission has no worktree path or base_branch")
    res = quality_gates.check_diff(
        wt, base, stage(m, "spec", "path"), stage(m, "plan", "path"),
        tickets=state.mission_tickets(m),
    )
    if a.check_only:  # a worker's own check before its worker_done: prints, writes no file and no state
        errors = [e for e in res["errors"] if not str(e.get("file") or "").startswith("docs/superpowers/")]
        for e in errors:  # the spec and the plan have another owner
            print(e["message"])
        print(f"{len(errors)} error(s)" if errors else "pass")
        return 1 if errors else 0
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


def cmd_later_fixes(a):
    try:
        if a.not_a_defect is not None:
            print(later_fixes.not_a_defect(a.not_a_defect))
        else:
            print(json.dumps({**later_fixes.summary(later_fixes.run(a.days, fetch=not a.no_fetch)), "path": later_fixes.OUT}))
    except later_fixes.Refused as e:
        raise Refused(e)
    return 0


def main():
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("owner-repo").add_argument("repo_path")
    pr = sub.add_parser("patterns-repeat")
    pr.add_argument("--min", type=int, default=2)
    pr.add_argument("--notice", action="store_true")
    lf = sub.add_parser("later-fixes")
    lf.add_argument("--days", type=int, default=14)
    lf.add_argument("--no-fetch", action="store_true")
    lf.add_argument("--not-a-defect", metavar="SHA")
    cmds = {}
    for name, fn in (("docs-commit", cmd_docs_commit), ("prep-commit", cmd_prep_commit),
                     ("prep-status", cmd_prep_status), ("remove-old-plan", cmd_remove_old_plan),
                     ("move-doc", cmd_move_doc), ("push", cmd_push), ("checkpoint", cmd_checkpoint), ("fetch-base", cmd_fetch_base), ("pr-split", cmd_pr_split),
                     ("pr-create", cmd_pr_create), ("pr-comments", cmd_pr_comments), ("comment-check", cmd_comment_check), ("gate-block", cmd_gate_block),
                     ("ui-changed", cmd_ui_changed), ("confirm-count", cmd_confirm_count), ("gate", cmd_gate), ("freeze-cases", cmd_freeze_cases),
                     ("spec-check", cmd_spec_check), ("doc-check", cmd_doc_check), ("diff-check", cmd_diff_check), ("lessons", cmd_lessons),
                     ("patterns-add", cmd_patterns_add), ("patterns-escaped", cmd_patterns_escaped),
                     ("greptile-delay", cmd_greptile_delay), ("greptile-wait", cmd_greptile_wait),
                     ("ticket-pack", cmd_ticket_pack), ("choices", cmd_choices), ("choices-answer", cmd_choices_answer),
                     ("base-check", cmd_base_check), ("precheck-verdict", cmd_precheck_verdict),
                     ("gate-pass", cmd_gate_pass), ("gate-needed", cmd_gate_needed), ("merge-watch", cmd_merge_watch),
                     *((name, cmd_stack) for name in stack.COMMANDS)):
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
    for flag, req in (("--gate", True), ("--line", True), ("--user-text", False)):
        cmds["gate-block"][1].add_argument(flag, required=req)
    cmds["gate-block"][1].add_argument("--report", action="append")  # one fix round can close two reports
    cmds["gate"][1].add_argument("stage")
    cmds["gate"][1].add_argument("--repo", action="append")
    cmds["patterns-add"][1].add_argument("--stage", required=True)
    cmds["patterns-add"][1].add_argument("--key", required=True)
    cmds["patterns-add"][1].add_argument("--class", dest="klass")
    cmds["patterns-escaped"][1].add_argument("--ticket", required=True)
    cmds["lessons"][1].add_argument("--days", type=int, default=30)
    cmds["lessons"][1].add_argument("--limit", type=int, default=15)
    cmds["diff-check"][1].add_argument("--check-only", action="store_true")
    cmds["doc-check"][1].add_argument("path")
    cmds["precheck-verdict"][1].add_argument("--from", dest="src", required=True)
    for name in ("gate-pass", "gate-needed"):
        cmds[name][1].add_argument("--gate", choices=list(flow_rules.GATE_STAGES), required=True)
    cmds["ticket-pack"][1].add_argument("--refresh", action="store_true")
    cmds["greptile-wait"][1].add_argument("--interval", type=float, default=30)
    cmds["greptile-wait"][1].add_argument("--deadline", type=float, default=600)
    cmds["greptile-delay"][1].add_argument("--seconds", type=float, default=300)
    cmds["merge-watch"][1].add_argument("--interval", type=float, default=300)
    cmds["merge-watch"][1].add_argument("--deadline", type=float, default=6 * 3600)
    cmds["stack-pr"][1].add_argument("--ready", action="store_true")
    a = p.parse_args()
    if a.cmd == "owner-repo":  # intake: runs before the mission exists
        try:
            print(owner_repo(a.repo_path))
            return 0
        except Refused as e:
            print(f"refused: {e}", file=sys.stderr)
            return 3
    if a.cmd in ("patterns-repeat", "later-fixes"):  # across missions: no mission argument
        try:
            return patterns_repeat(a) if a.cmd == "patterns-repeat" else cmd_later_fixes(a)
        except Refused as e:
            print(f"refused: {e}", file=sys.stderr)
            return 3
    try:
        m = state.load(a.slug, a.id)
    except (OSError, ValueError) as e:
        print(f"mission {a.slug}/{a.id}: {e}", file=sys.stderr)
        return 3
    try:
        stack.bind(m)
        return cmds[a.cmd][0](a, m) or 0
    except stack.Stop as e:
        print(f"refused: {e}", file=sys.stderr)
        return 3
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
