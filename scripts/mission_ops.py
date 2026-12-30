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
  mission_ops.py pr-create <slug> <id> --draft --scope S  # a wave: before the PR text exists; a normal PR with wave-config draft_pr=off
  mission_ops.py wave-start|wave-store|wave-result|wave-fix|... <slug> <id>, pr-text, pr-ready, precheck-split, precheck-part, precheck-worktree
                                                     # one wave of checks: scripts/wave.py, references/wave.md
  mission_ops.py pr-comments <slug> <id>             # read only: PR reviews + comments -> <files>/pr-comments.json
  mission_ops.py comment-check <slug> <id> [--name F] # <files>/<F> (default ticket-comment.md): `pass`, or exit 1 with `banned <line>: <word>`
  mission_ops.py gate-block <slug> <id> --gate G --line L [--report P] [--user-text T]  # log the block, write fix-request-<n>.md
  mission_ops.py ui-changed <slug> <id>              # `yes` + the UI files of the diff, or `no`
  mission_ops.py confirm-count <slug> <id>           # open CONFIRM boxes in <files>/qa-handoff.html
  mission_ops.py greptile-delay <slug> <id> [--seconds 300]
  mission_ops.py merge-watch <slug> <id> [--interval 300] [--deadline 21600]
  mission_ops.py advisor-merge <slug> <id>           # autopilot: merge commit into VNEXT_DEV on the advisor's word; exit 3 = not allowed, with the reason
  mission_ops.py gate <slug> <id> <read|spec|cases|plan|verify> [--repo key=path ...]
                                                     # one line: `pass` (exit 0) or `fail <n> <path>` (exit 1)
  mission_ops.py spec-check <slug> <id>              # Intent Contract audit -> spec-check.json (exit 1 on error)
  mission_ops.py diff-check <slug> <id>              # Pre-review static diff audit -> diff-check.json + .md (exit 1 on error)
  mission_ops.py lessons <slug> <id> [--days 30]     # Recent repo gate-block lessons -> factory-lessons.md
  mission_ops.py freeze-cases <slug> <id>            # cases_hash <- cases.md, else the spec's cases block; prints it
  mission_ops.py live-config [--repo R --app A [--shared D]... --role L... [--driver D]]  # the app of the live cases; prints it
  mission_ops.py live-needed|live-names|base-worktree|base-needed|base-verdict|live-start|live-round|live-verdict|
                 live-wrong|live-drop|live-watch|live-note|live-reset|live-remove|proof-table <slug> <id> ...  # live cases: skills/pipeline/references/live-cases.md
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
`gate-<stage>.md` and the pattern log; `freeze-cases`, the live, wave and stack commands write mission state. Never --force, --no-verify or --amend.
"""
import argparse, datetime, http.client, json, os, re, shutil, subprocess, sys, time, urllib.parse, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)  # python3 -I drops the script folder
import state  # noqa: E402
import gates  # noqa: E402
import quality_gates  # noqa: E402
import flow_rules  # noqa: E402
import live_cases  # noqa: E402
import stack  # noqa: E402
import later_fixes  # noqa: E402
import wave  # noqa: E402
import check_worktree  # noqa: E402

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
    draft = bool(m.get("stack"))  # built on missions that are not merged: it cannot be merged before them
    if a.draft:  # a wave of checks: the PR opens before the reviewer has written its text
        draft = wave.open_early(a, m, sys.modules[__name__])
    with open(os.path.join(d, "pr-title.txt")) as f:
        title = f.read().strip("\n")
    r = subprocess.run(["gh", "pr", "create", "--repo", repo, "--base", stack.pr_target(a.slug, m), "--head", branch,
                        "--title", title, "--body-file", os.path.join(d, "pr-body-rest.md"),
                        *(["--draft"] if draft else [])],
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


def ui_files(m):
    """The UI files in the change of the mission."""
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
    return hits


def cmd_ui_changed(a, m):
    hits = ui_files(m)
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
    draft = bool(stage(m, "pr", "draft"))  # Greptile can ignore a draft: it gets its turn when the PR is ready
    if str(stage(m, "pr", "greptile")).strip().lower() in ("none", "skipped") and not draft and not stage(m, "pr", "greptile_draft"):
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
            print(f"GREPTILE none{' on a draft, so do not store greptile=none' if draft else ''}: nothing on PR {n} after {int(a.deadline // 60)} min")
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


SITUATION = "linear-project.json"  # what the Linear connector gave: {"entities": [issues, projects, milestones]}; orca has no project text


def situation_section(d, issues):
    """(lines, word): what the tickets are built for, one block per project. word: none = no ticket has a project, read, or missing =
    a project or a milestone whose text nobody read; then the section says so, because a worker must not guess the purpose."""
    try:
        with open(os.path.join(d, SITUATION), encoding="utf-8") as f:
            found = json.load(f)
        rows = {x["id"]: x for x in found["entities"] if isinstance(x, dict) and x.get("id")}
    except (OSError, ValueError, KeyError, TypeError):
        rows = {}
    groups = {}
    for t, issue in issues.items():
        seen = rows.get(issue.get("id")) or {}
        project, stone = issue.get("project") or {}, seen.get("projectMilestone") or {}
        if project.get("id"):
            groups.setdefault((project["id"], stone.get("id") or ""), (project, stone, [], []))
            groups[(project["id"], stone.get("id") or "")][2].append(t)
            if not seen:
                groups[(project["id"], stone.get("id") or "")][3].append(t)
    if not groups:
        return [], "none"
    lines, missing = ["## Situation: what the work is built for", ""], False
    for project, stone, tickets, unread in groups.values():
        full, m_full = rows.get(project["id"]) or {}, rows.get(stone.get("id")) or {}
        lines += [f"Project: {' '.join(str(project.get('name')).split())} ({', '.join(tickets)})"
                  + (f" · Target date: {full['targetDate']}" if full.get("targetDate") else ""), ""]
        texts = [x for x in (full.get("description"), full.get("content")) if isinstance(x, str) and x.strip()]
        lines += [quoted("\n\n".join(texts)) if texts else "(The project has no text in Linear.)" if full else
                  "(NOT READ: the text of this project. Do not guess its purpose.)", ""]
        if stone:
            lines += [f"Milestone: {' '.join(str(stone.get('name')).split())}"
                      + (f" · Target date: {m_full['targetDate']}" if m_full.get("targetDate") else ""), "",
                      quoted(m_full["description"]) if m_full.get("description") else
                      "(The milestone has no text in Linear.)" if m_full else "(NOT READ: the text of this milestone.)", ""]
        else:
            lines += [f"(NOT READ: the milestone of {', '.join(unread)}.)" if unread else "Milestone: none", ""]
        missing = missing or not full or bool(unread) or bool(stone and not m_full)
    return lines, "missing" if missing else "read"


def cmd_ticket_pack(a, m):
    """Write mission.md: every active ticket from Linear (description, comments, links, images; quoted as data),
    what they are built for (linear-project.json), then the owner's words (owner-text.md) and his product rules. With no ticket: the last two only."""
    tickets = state.mission_tickets(m)
    bad = [t for t in tickets if not TICKET_ID.fullmatch(t)]
    if bad:
        raise Refused(f"bad ticket id {bad[0]!r}")
    d = files_dir(a)
    p = os.path.join(d, "mission.md")
    if os.path.exists(p) and not a.refresh:
        raise Refused(f"{p} exists; use --refresh to read the ticket again")
    bundle, parts, issues, total = len(tickets) > 1, [], {}, {"comments": 0, "images": 0, "links": 0}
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
        issues[t] = j["result"]["issue"]
        total = {k: total[k] + counts[k] for k in total}
    head = [f"# {m.get('title') or a.id}", ""] if len(tickets) != 1 else []
    head += [f"Tickets: {', '.join(tickets)}", ""] if bundle else []
    owner = ""
    if os.path.exists(os.path.join(d, "owner-text.md")):
        with open(os.path.join(d, "owner-text.md"), encoding="utf-8") as f:
            owner = f.read().strip()
    if not tickets and not owner:
        raise Refused("mission has no ticket and no owner-text.md")
    tail, situation = situation_section(d, issues)
    if owner:
        tail += ["## Words of the owner for this mission (they win over the ticket)", "", owner, ""]
    rules = [r for r in state.active_rules() if r.get("kind") == "product"]
    if rules:
        tail += ["## Standing product rules of the owner (they answer a question the ticket leaves open)", ""]
        tail += [f"- {r['id']} ({r['at'][:10]}): {r['text']}" for r in rules] + [""]
    os.makedirs(d, exist_ok=True)
    state.write_text(p, "\n".join(head + parts + tail).rstrip() + "\n")
    print(json.dumps({"path": p, "tickets": len(tickets), **total, "situation": situation, "owner_rules": len(rules)}))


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
    """go (0), retry (6) or stop (5) from the JSON of a dev precheck; writes <files>/not-checked.md. With a wave it refuses (10),
    before it writes anything, what wave-store would refuse: the result of a worker that was replaced."""
    if state.flow_on(m, "wave"):
        why = wave.not_wanted(m, wave.wave_of(m, sys.modules[__name__]), "precheck", a.dispatch, a.head, sys.modules[__name__])
        if why:
            print(f"not stored: precheck: {why}")
            return 10
    else:
        newest_worker(m, a.dispatch)
    try:
        with open(a.src, encoding="utf-8") as f:
            doc = json.load(f)
    except (OSError, ValueError) as e:
        print(f"stop: the precheck left no readable result ({e.__class__.__name__})")
        return 5
    cases = live_frozen(a, m)
    if cases is None:
        print(CHANGED_CASES)
        return 5
    if cases:
        walked = doc.get("frozen") if isinstance(doc, dict) else None
        walked = [walked.get("sha256") if isinstance(walked, dict) else None, *(doc.get("frozenLists") or [] if isinstance(doc, dict) else [])]
        if any(x and x != m["cases_hash"] for x in walked):  # the first tool says which list it read; a joined result, for each part
            print("stop: the precheck walked another list than the frozen one")
            return 5
        live = live_rows(a, cases)
        kept = {cid: live_cases.newest(r, live.get(cid))[0] for cid, r in store_check_rows(a, m, cases, doc).items()}  # a run of the changed screens leaves the older results valid
        frozen = [(c["id"], c["title"]) for c in cases if kept.get(c["id"], {}).get("result") != "pass"]
        failed = [c for c in cases if c["id"] in live_failures(a, cases) and kept.get(c["id"], {}).get("result") not in ("pass", "fail")]
        if failed and isinstance(doc, dict):  # no newer result: it is still failed
            ids = {c["id"] for c in failed}
            doc = {**doc, "cases": [r for r in doc.get("cases") or [] if not (isinstance(r, dict) and flow_rules.vc_of(r, flow_rules.title_counts(doc["cases"])) in ids)] + [
                {"vc": c["id"], "title": f"{c['id']} {c['title']} (in the live run)", "result": "failed"} for c in failed]}
        v = flow_rules.precheck_verdict(doc, frozen, older_defects(a, cases))
    else:
        v = flow_rules.precheck_verdict(doc)
        kept = {}
    p, items = os.path.join(files_dir(a), NOT_CHECKED), v["not_checked"]
    if stage(m, "precheck", "walk") == "changed" and os.path.exists(p):  # this run walked only the changed screens
        with open(p, encoding="utf-8") as f:
            items = flow_rules.still_not_checked([x[2:].rstrip("\n") for x in f if x.startswith("- ")], doc, items)
        passed = {c["id"] for c in cases if kept.get(c["id"], {}).get("result") == "pass"}
        items = [x for x in items if x.split(" ")[0] not in passed]
    write_open(a, "Not checked by the dev precheck", f"Result: {v['why']}", items, open_notes(a, m, cases, kept), "Everything planned was checked.")
    print(f"{v['next']}: {v['why']}")
    return {"go": 0, "stop": 5, "retry": 6}[v["next"]]


def gate_fields(m, gate):
    stage_name, prefix = flow_rules.GATE_STAGES[gate]
    st = m.setdefault("stages", {}).setdefault(stage_name, {})
    return st, prefix + "started_head", prefix + "passed_head"


def pass_list(st):
    """The gate passed: the list of cases of its start is the one that it passed on."""
    if "started_cases" in st:
        st["cases_hash"] = st.pop("started_cases")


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
    st, started, passed = gate_fields(m, a.gate)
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
    cases_now = frozen_hash(m) if a.gate in flow_rules.CASE_GATES else ""
    new_text = []
    if seen and cases_now and st.get("cases_hash") != cases_now:  # it saw another list of cases
        if a.gate == "precheck" and rule != "all":
            cases = live_frozen(a, m) or []
            have = live_cases.valid(live_cases.read_json(live_file(a, CHECK_ROWS)), cases)
            new_text = [c["id"] for c in cases if have.get(c["id"], {}).get("result") != "pass"]
        said = f"the frozen cases changed since it passed; {said}"
        rule = "changed" if a.gate == "precheck" and rule != "all" else "all"
    if rule == "skip" and st.get(started) and any((m.get("flow") or {}).values()):  # a start is no pass, whatever the reason was
        rule, said = "all", "it started and did not pass"
    if rule == "skip":
        print(f"skip: {said}")
        return 4

    def begin(fresh, started_at, _):
        fresh[started_at] = head
        if cases_now:
            fresh["started_cases"] = cases_now  # cases_hash is the list of the last pass
        if a.gate == "precheck":
            fresh["walk"] = rule  # precheck-verdict: a run of all cases starts a new list of what was not checked
        fresh.pop("page_failed", None)

    store_gate(a, begin)
    if files or by_hand or new_text:
        p = os.path.join(files_dir(a), f"changed-since-{a.gate}.md")
        state.write_text(p, f"# Changed since {a.gate} passed at {seen[:10]}\n\n{said}\n\n" + "".join(
            f"- {f}{' (merge conflict, resolved by hand)' if f in by_hand else ''}\n" for f in sorted(files | by_hand)) +
            (f"\nCases with a new text or no pass, walk them too: {', '.join(new_text)}\n" if new_text else ""))
        said += f"; {p}"
    print(f"run {rule}: {said}")
    return 0


def cmd_gate_pass(a, m):
    """The gate passed: what it saw is the head at its start, not a commit that came while it ran."""
    other = a.gate == "ui_review" and any((m.get("flow") or {}).values())
    st, started, passed = gate_fields(m, a.gate)
    if not st.get(started):
        raise Refused(f"{a.gate} has no start: run gate-needed before the gate (nothing stored, so it runs again)")

    def end(fresh, started_at, passed_at):
        fresh[passed_at] = fresh.pop(started_at, st[started])
        pass_list(fresh)
        if other:  # the later UI check stands for the one from the code, also when that one was only started
            fresh.pop("code_started_head", None)

    store_gate(a, end)
    print(st[started])


def cmd_stack(a, m):
    """stack-start, stack-sync, ...: the work is in stack.py."""
    code, line = stack.run(a.cmd, a.slug, a.id, m, **({"ready": a.ready} if a.cmd == "stack-pr" else {}))
    if a.cmd == "stack-sync" and code in (0, stack.AWAITED_CONFLICT):
        line += base_moved(a)
    print(line, file=sys.stderr if code == 3 else sys.stdout)
    return code


def cmd_risk_gate(a, m):
    """Before step 8b.3, for each risk level: is this head proved? Exit 0 yes, or all switches are off; 3 = the names of what is missing."""
    missing = stack.risk_gate(a.slug, m)
    if missing:
        print(stack.risk_gate_line(missing), file=sys.stderr)
        return 3
    print("ready for the risk gate")


def advisor_word(a, m, head):
    """Is the newest risk_gate item of the mission the advisor's merge decision, made on this head?"""
    items = [i for _, i in state.read_items() if state.of_mission(i, a.slug, a.id) and i.get("station") == "risk_gate"]
    last = max(items, key=lambda i: i.get("created") or "", default={})
    if last.get("resolved_by") != "advisor" or (last.get("answer") or {}).get("text") != state.ADVISOR_MERGE:
        return False
    made = int(git(stage(m, "worktree", "path"), "show", "-s", "--format=%ct", head).stdout.strip())
    return datetime.datetime.fromisoformat(last["created"]).timestamp() >= made


def cmd_advisor_merge(a, m):
    """The one merge without the user (Phuc, 2026-12-30). Each limit is checked here again, on the newest commit. Never squash,
    never --admin; --match-head-commit refuses a commit that came after the checks."""
    why = state.advisor_merge_limits(m)
    if why:
        raise Refused(why)
    wt, n, repo = stage(m, "worktree", "path"), pr_number(m), m.get("owner_repo") or ""
    if not wt or not OWNER_REPO.fullmatch(repo):
        raise Refused("mission has no worktree path or no owner_repo")
    if m.get("stage") != "ready" or m.get("stack"):
        raise Refused("the mission is not ready for a merge")
    head = git(wt, "rev-parse", "HEAD").stdout.strip()
    missing = flow_rules.missing_gates(m, head, stack.covers_of(m), ui=stack.ui_now(m))
    if missing:
        raise Refused(f"not passed on the newest commit: {', '.join(missing)}")
    if not advisor_word(a, m, head):
        raise Refused("no merge decision of the advisor for the newest commit")
    r = subprocess.run(["gh", "pr", "view", n, "--repo", repo, "--json",
                        "state,isDraft,baseRefName,headRefOid,mergeable,reviewDecision,statusCheckRollup"],
                       capture_output=True, text=True)
    if r.returncode != 0:
        raise Failed(r.returncode, r.stderr)
    pr = json.loads(r.stdout)
    # a check run has status + conclusion, a commit status has only state
    bad = [c.get("name") or c.get("context") or "?" for c in pr.get("statusCheckRollup") or []
           if (c.get("conclusion") or c.get("state") or "") not in ("SUCCESS", "NEUTRAL", "SKIPPED")]
    for ok, line in ((pr.get("state") == "OPEN" and not pr.get("isDraft"), "the pull request is not open"),
                     (pr.get("baseRefName") == state.ADVISOR_MERGE_BASE, f"the pull request does not go to {state.ADVISOR_MERGE_BASE}"),
                     (pr.get("headRefOid") == head, "the pull request has another newest commit than the worktree"),
                     (pr.get("mergeable") == "MERGEABLE", f"GitHub says mergeable={pr.get('mergeable')}"),
                     (pr.get("reviewDecision") != "CHANGES_REQUESTED", "a reviewer asked for changes"),
                     (not bad, f"checks not green: {', '.join(bad)}")):
        if not ok:
            raise Refused(line)
    r = subprocess.run(["gh", "pr", "merge", n, "--repo", repo, "--merge", "--match-head-commit", head],
                       capture_output=True, text=True)
    if r.returncode != 0:
        raise Failed(r.returncode, r.stderr or r.stdout)
    print(f"merged PR {n} ({a.id}) into {state.ADVISOR_MERGE_BASE} at {head[:10]} on the advisor's word")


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
    if a.stage not in ("read", "spec", "plan", "verify", "cases"):
        raise Refused(f"no gate for stage {a.stage}")
    live = live_config() if a.stage == "cases" else None
    repos = gate_repos(a, m)
    try:
        if a.stage == "read":
            errs = gates.gate_read(list(stage(m, "read", "paths") or []), repos, findings)
        elif a.stage == "spec":
            errs = gates.gate_spec(stage(m, "spec", "path"), findings)
        elif a.stage == "cases":
            errs = gates.gate_cases(os.path.join(d, live_cases.CASES), live["roles"], live_cases.case_limit(m)) + second_freeze(a, m)
            if a.timeout and frozen_cases_or_none(a, m):  # the writer was stopped: a file as it was is no answer
                errs.append(("CASES-UNCHANGED", "the time limit ended the case writer before it changed the file: do the task"))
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
    """Store the hash of the cases. --check: is cases.md the frozen file (0) or not (5)? --restore: put the frozen text back."""
    p = os.path.join(files_dir(a), live_cases.CASES)
    if a.check:
        same = frozen_cases(a, m) is not None
        print("same" if same else CHANGED_CASES)
        return 0 if same else 5
    if a.restore:
        last_frozen(a, m)
        shutil.copyfile(live_file(a, live_cases.FROZEN), p)
        print(p)
        return 0
    live = os.path.exists(p)
    errors = second_freeze(a, m) if live else []
    if errors:
        raise Refused("; ".join(text for _, text in errors))
    if not os.path.exists(p):  # no live cases: the spec holds them
        p = stage(m, "spec", "path")
    block, cases = gates.parse_cases(gates.read_text(p) or "")[:2]
    if block is None or not cases:
        raise Refused("cases.md has no case in a cases block" if live else "the spec has no case in a cases block")
    if live:
        shutil.copyfile(p, live_file(a, live_cases.NEXT))
    m["cases_hash"] = gates.cases_hash(block)
    state.save(a.slug, a.id, m)
    if live:
        last_frozen(a, m)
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


# ---------- live cases (design 2026-12-23, part 3; the rules are in live_cases.py) ----------
def live_config():
    cfg = live_cases.read_config(state.ROOT)
    if not cfg:
        raise Refused(f"no app for live cases in {os.path.join(state.ROOT, live_cases.CONFIG)}")
    return cfg


def live_file(a, name):
    return os.path.join(files_dir(a), name)


def live_store(a, change, event=""):
    """Load the mission again right before the save: git ran in between, and another command can have saved it."""
    m = state.load(a.slug, a.id)
    change(m.setdefault("stages", {}))
    if event:
        m.setdefault("events", []).append({"at": state.now(), "text": event})
    state.save(a.slug, a.id, m)


def frozen_cases(a, m):
    """The frozen cases. Refused when nothing is frozen; None when cases.md is not the frozen file any more."""
    if not m.get("cases_hash"):
        raise Refused("the cases are not frozen: run freeze-cases")
    block, cases = gates.parse_cases(gates.read_text(live_file(a, live_cases.CASES)) or "")[:2]
    return cases if block is not None and gates.cases_hash(block) == m["cases_hash"] else None


def last_frozen(a, m):
    """The cases of the last freeze, from the script's own copy. A new copy waits beside it until the state has its hash: a stop
    between the two leaves one of them right."""
    waiting = live_file(a, live_cases.NEXT)
    block = gates.parse_cases(gates.read_text(waiting) or "")[0]
    if block is not None and gates.cases_hash(block) == m.get("cases_hash"):
        os.replace(waiting, live_file(a, live_cases.FROZEN))
    block, cases = gates.parse_cases(gates.read_text(live_file(a, live_cases.FROZEN)) or "")[:2]
    if block is None or gates.cases_hash(block) != m.get("cases_hash"):
        raise Refused(f"{live_file(a, live_cases.FROZEN)} is not the frozen list")
    return cases


def frozen_cases_or_none(a, m):
    return frozen_cases(a, m) if m.get("cases_hash") else None


def second_freeze(a, m):
    """What cases.md may not do to the list that is frozen already. The task "first" may write a new list (the spec ran
    again) as long as no live run used the old one."""
    writer = stage(m, "preflight", "writer")
    if not m.get("cases_hash") or (writer == "first" and not os.path.exists(live_file(a, LIVE_RUN))):
        return []
    new = gates.parse_cases(gates.read_text(live_file(a, live_cases.CASES)) or "")[1]
    try:
        with open(live_file(a, CHOICES), encoding="utf-8") as f:
            choices = json.load(f)
    except (OSError, ValueError):
        choices = []
    answer = flow_rules.compare_answer(choices, gates.read_text(live_file(a, ANSWERS)) or "")
    return live_cases.freeze_errors(last_frozen(a, m), new, writer, re.findall(r"VC-[0-9]+", str(stage(m, "preflight", "named"))),
                                    [c["id"] for c in answer["changed"]], bool(answer["text"]))


CHANGED_CASES = "stop: cases.md changed after it was frozen"


def base_rows(a):
    """The rows of the base run. preflight.again = {id: commit}: this case must run on a newer commit, so an older row says nothing."""
    again = stage(state.load(a.slug, a.id), "preflight", "again") or {}
    rows = live_cases.read_json(live_file(a, "base-run.json")).get("cases") or {}
    return {cid: r for cid, r in rows.items() if not again.get(cid) or (isinstance(r, dict) and r.get("commit") == again[cid])}


def replaced(m, dispatch):
    """Did a newer worker take the place of this one? The newest lane with its role and name says so."""
    lanes = [e["lane"] for e in m.get("events") or [] if isinstance(e, dict) and (e.get("lane") or {}).get("phase") == "start"]
    mine = next((x for x in reversed(lanes) if x.get("dispatch") == dispatch), None)
    return bool(dispatch and mine) and next(x for x in reversed(lanes) if (x.get("role"), x.get("name")) == (mine.get("role"), mine.get("name"))) is not mine


def newest_worker(m, dispatch):
    if replaced(m, dispatch):
        raise Refused(f"the worker {dispatch} was replaced: its result is not wanted, nothing was written")


def older_defects(a, cases):
    return live_cases.base_table(cases, base_rows(a), True)["before"]


def drop_part(a, name):
    """The result file of an earlier run can hold a result for an older text of a case: the next worker writes a new one."""
    if os.path.exists(live_file(a, name)):
        os.remove(live_file(a, name))


def written_at(path):
    """When a worker wrote its result: a second run of a command does not make an old result new."""
    try:
        return os.path.getmtime(path)
    except OSError:
        return 0.0


def result_rows(a, cases, commit):
    """The rows of the result file that a worker wrote (--from)."""
    try:
        return live_cases.rows_of(live_cases.read_json(a.src), cases, os.path.dirname(os.path.abspath(a.src)), commit, written_at(a.src))
    except live_cases.BadResult as e:
        raise Refused(f"{a.src}: {e}")


def live_config_cmd(a):
    """Print the config; with options write it first. No mission."""
    if a.repo or a.app or a.role or a.shared or a.driver or a.prover_minutes is not None or a.writer_minutes is not None:
        cfg = {"repo": a.repo or "", "app": (a.app or "").strip("/"), "shared": a.shared or [], "roles": a.role or [], "driver": a.driver or "",
               **{f"{role}_minutes": minutes if given is None else given
                  for (role, minutes), given in zip(live_cases.MINUTES.items(), (a.prover_minutes, a.writer_minutes))}}
        problem = live_cases.write_problem(cfg)
        if problem:
            raise Refused(problem)
        state.write_json(os.path.join(state.ROOT, live_cases.CONFIG), cfg)
    print(json.dumps(live_config()))
    return 0


def cmd_live_needed(a, m):
    """Does this mission get live cases? Exit 0 yes, 4 no. Before the build the spec says it, later also the diff."""
    if not state.flow_on(m, "live_cases"):
        print("no: the switch live_cases is off")
        return 4
    wt, files = stage(m, "worktree", "path"), []
    if wt and os.path.isdir(wt):
        files = git(wt, "diff", "--name-only", f"{quality_gates.base_ref(wt, m.get('base_branch') or '')}...HEAD").stdout.splitlines()
    section = live_cases.names_section(gates.read_text(stage(m, "spec", "path")))
    ok, why = live_cases.needed(live_cases.read_config(state.ROOT), a.slug, m, section, files)
    print(f"{'yes' if ok else 'no'}: {why}")
    return 0 if ok else 4


def cmd_live_names(a, m):
    """Copy the section "## Names" of the spec to names.md. --check: the writer's own check, writes nothing."""
    section = live_cases.names_section(gates.read_text(a.spec or stage(m, "spec", "path")))
    errors = live_cases.names_errors(section)
    if a.check:
        print("\n".join(errors) or "pass")
        return 1 if errors else 0
    if errors:
        raise Refused("; ".join(errors))
    p = live_file(a, "names.md")
    state.write_text(p, f"# Names\n\n{section}\n")
    print(p)


def base_worktrees(a, m, wt):
    """The paths that the base run can use, the one that it used last first."""
    first = os.path.join(os.path.dirname(os.path.abspath(wt)), f"{a.id}-base")
    return list(dict.fromkeys(p for p in (stage(m, "preflight", "worktree"), first, *(f"{first}-{n}" for n in range(2, 6))) if p))


def cmd_base_worktree(a, m):
    """{"path", "warnings"}: the code before the mission, in its own detached worktree. The commit is chosen one time: a
    later merge of the base must not move it. --remove: exit 5 = one is not clean and stays; never --force."""
    wt = stage(m, "worktree", "path")
    if not wt or not m.get("base_branch"):
        raise Refused("mission has no worktree path or base_branch")
    repo, paths = m.get("repo") or wt, base_worktrees(a, m, wt)
    runs = any(x.get("role") == "prover" for x in state.open_lanes(m).values())
    if a.remove:
        if runs:
            raise Refused("a prover still runs")
        there = [p for p in sorted(paths) if os.path.lexists(p)]
        kept = {p: check_worktree.remove(repo, p) for p in there}
        print("\n".join(f"kept: {p} ({kept[p]})" if kept[p] else f"removed: {p}" for p in there) or "no worktree of a base run")
        return 5 if any(kept.values()) else 0
    if runs and os.path.isdir(paths[0]):  # a restart: its worker can be at work in it
        print(json.dumps({"path": paths[0], "warnings": []}))
        return 0
    commit = stage(m, "preflight", "commit") or \
        git(wt, "merge-base", "HEAD", quality_gates.base_ref(wt, m["base_branch"])).stdout.strip()
    kept = []
    for path in paths:  # a worktree with work in it stays; the next one is free
        try:
            _, warnings = check_worktree.make(repo, wt, path, commit)
            break
        except check_worktree.NotClean as e:
            kept.append(f"kept, {e}: {path}")
    else:
        raise Refused("; ".join(kept))

    def used(stages):
        stages.setdefault("preflight", {}).update(commit=commit, worktree=path, ran_on=commit)  # ran_on = what this prover gets
        again = stages["preflight"].get("again") or {}  # the cases that it runs wait for a result of this commit now
        again.update({cid: commit for cid in stages["preflight"].get("asked_ids") or [] if cid in again})
        warnings.extend(check_worktree.tell_empty_list(stages))

    live_store(a, used)
    print(json.dumps({"path": path, "warnings": kept + warnings}))


def cmd_live_watch(a, m):
    """A background watch, as merge-watch: a prover or a case writer that hangs must not hold a finished build. Exit 0:
    the worker ended. Exit 2: its time is over. The time counts from the start of its lane, also for a watch that starts again."""
    cfg = live_cases.read_config(state.ROOT) or {}
    minutes = cfg.get(f"{a.role}_minutes", live_cases.MINUTES[a.role])
    began = next((state.ms_of(e.get("at") or "") for e in m.get("events") or [] if (e.get("lane") or {}).get("dispatch") == a.dispatch), None)
    if a.role == "prover":  # all base runs of the mission share one total
        minutes = min(minutes, max(0, round(live_cases.PROVER_TOTAL - live_cases.lane_minutes(m.get("events"), "prover", time.time(), a.dispatch))))
    deadline = (began / 1000 if began else time.time()) + minutes * 60
    while True:
        m = state.load(a.slug, a.id)
        if a.dispatch in m.get("settled", []) or m.get("stage") in state.TERMINAL:
            print(f"over: the {a.role} ended")
            return 0
        if time.time() >= deadline:
            print(f"TIMEOUT: the {a.role} ({a.dispatch}) of {a.id} runs longer than {minutes} min")
            return 2
        time.sleep(a.interval)


def base_moved(a):
    """After stack-sync: the code before the change is the stack, and it can have new code of an awaited mission. Before the live
    loop every case must run on it again; after it only the older defects, because only they excuse a failure of today."""
    m = state.load(a.slug, a.id)
    old, wt, left = stage(m, "preflight", "commit"), stage(m, "worktree", "path"), stage(m, "preflight", "left_stack")
    if not (frozen_hash(m) and old and wt):
        return ""
    cases = last_frozen(a, m)
    # without a stack only one time, right after the stack was left: a later merge of the base moves nothing
    now = git(wt, "merge-base", "HEAD", quality_gates.base_ref(wt, m["base_branch"])).stdout.strip() if m.get("stack") or left else old
    files = git(wt, "diff", "--name-only", old, now).stdout.splitlines() if now != old else []
    if flow_rules.change_kind(files) in ("ui", "logic"):
        rows, older = base_rows(a), older_defects(a, cases)
        gone = [c["id"] for c in cases if c["id"] in rows and (not os.path.exists(live_file(a, LIVE_RUN)) or c["id"] in older)]
        waits = [cid for cid in stage(m, "preflight", "again") or {} if cid not in rows]  # an earlier move, and no result since
        # a base run that is not read yet can still bring rows of the older commit
        unread = [c["id"] for c in cases if c["id"] not in live_cases.valid(rows, cases)] if stage(m, "preflight", "status") == "active" else []
        again = dict.fromkeys([*gone, *waits, *unread], now)

        def moved(stages):  # one write: base_rows leaves the old rows out from here on
            pre, live = stages["preflight"], (stages.get("build") or {}).get("live")
            pre["commit"] = now
            pre.pop("left_stack", None)
            if again:
                pre.update(status="active", again={**(pre.get("again") or {}), **again})
            if gone:
                pre["prover"] = ""
                if live == "done":
                    stages["build"]["live"] = ""
            if live == "skipped" and set(gone) & set(older):  # no loop looks at it: the precheck and the page excused this failure
                for name in ("precheck", "handoff"):
                    (stages.get(name) or {}).pop("passed_head", None)

        live_store(a, moved)
    elif left:
        live_store(a, lambda s: s["preflight"].pop("left_stack", None))
    m = state.load(a.slug, a.id)
    if stage(m, "preflight", "status") != "active":
        return ""
    have = base_rows(a)
    waits = [cid for cid in stage(m, "preflight", "again") or {} if cid not in have and cid in {c["id"] for c in cases}]
    return f"; base run again: {', '.join(waits)}" if waits else ""  # until it is over, so a stop before this line was read loses nothing


def cmd_base_needed(a, m):
    """Which cases have no base result for their text of now. Exit 0 = run them, 4 = none. --again: also the ones that could not run."""
    cases = frozen_cases(a, m)
    if cases is None:
        print(CHANGED_CASES)
        return 5
    if stage(m, "preflight", "timed_out"):
        print("skip: the base run used its time limit; the live run and the precheck run every case")
        return 4
    have = live_cases.valid(base_rows(a), cases)
    ids = [c["id"] for c in cases if c["id"] not in have or (a.again and have[c["id"]]["result"] == "blocked")]
    used = live_cases.lane_minutes(m.get("events"), "prover", time.time())
    if ids and used >= live_cases.PROVER_TOTAL:
        live_store(a, lambda s: s.setdefault("preflight", {}).update(timed_out=True))
        print(f"skip: the base runs of this mission used their {live_cases.PROVER_TOTAL} minutes")
        return 4
    if ids:
        drop_part(a, "base-part.json")
        live_store(a, lambda s: s.setdefault("preflight", {}).update(asked_hash=m["cases_hash"], asked_ids=ids))  # the list that the prover gets
    print(f"run: {', '.join(ids)}" if ids else "skip: every case has a base result")
    return 0 if ids else 4


def cmd_base_verdict(a, m):
    """Join the result of the prover into base-run.json and say what happens next: ok (0), rewrite (5) or bench (6).
    --timeout: the prover was stopped at its limit. What it wrote counts, the rest could not run, and no base run comes after it."""
    cases = frozen_cases(a, m)
    if cases is None:
        print(CHANGED_CASES)
        return 5
    newest_worker(m, a.dispatch)
    old = []
    commit, rows, late = stage(m, "preflight", "commit"), base_rows(a), bool(stage(m, "preflight", "timed_out")) or a.timeout
    if a.timeout:
        live_store(a, lambda s: s.setdefault("preflight", {}).update(timed_out=True))
    if a.src:
        try:
            if stage(m, "preflight", "asked_hash") not in ("", m["cases_hash"]):
                raise Refused("that prover got another list of cases: run base-needed")
            ran_on = stage(m, "preflight", "ran_on") or commit
            new, again = result_rows(a, cases, ran_on), stage(m, "preflight", "again") or {}
            old = [cid for cid in new if again.get(cid, ran_on) != ran_on]
            rows = {**rows, **{cid: r for cid, r in new.items() if cid not in old}}
        except Refused:
            if not a.timeout:  # a stopped worker can leave half a file, or none
                raise
        state.write_json(live_file(a, "base-run.json"), {"commit": commit, "cases_hash": m["cases_hash"], "cases": rows})
    said_old = f"{', '.join(old)} ran on an older commit than the one that the mission is built on now, so the result does not count" if old else ""
    if old and not late:
        print(f"again: {', '.join(old)} ({said_old}: run base-needed)")
        return 7
    t = live_cases.base_table(cases, rows, late or stage(m, "preflight", "rewrite") == "done")
    if t["bench"]:
        have = live_cases.valid(rows, cases)
        state.write_text(live_file(a, "base-gaps.md"), "# Cases that could not run on the code before the change\n\n" + "".join(
            f"- {c['id']} {c['title']} (login {c['login']}): {have.get(c['id'], {}).get('reason') or ('no result, the base run was ended' if late else 'no result')}\n"
            for c in cases if c["id"] in t["bench"]))
    word = "rewrite" if t["rewrite"] else "bench" if t["bench"] else "ok"
    said = f"{len(t['ok'])} as expected, {len(t['before'])} failed before, {len(t['already'])} passed before the change, {len(t['bench'])} could not run" + (f"; {said_old}" if old else "")
    print(f"{word}: {', '.join(t[word])} ({said})" if word != "ok" else f"ok: {said}")
    return {"ok": 0, "rewrite": 5, "bench": 6}[word]


LIVE_RUN = "live-run.json"


def live_change(m, wt, head):
    """("all"|"changed"|"skip", files) since the loop passed: the row of the precheck in gate_rule."""
    seen = stage(m, "build", "live_passed_head")
    if not seen or git(wt, "merge-base", "--is-ancestor", seen, head, check=False).returncode != 0:
        return "all", []
    files, by_hand, merges = mission_changes(wt, m.get("base_branch") or "", seen, head)
    return flow_rules.gate_rule("precheck", flow_rules.change_kind(sorted(files), merges)), sorted(files | by_hand)


def live_worktree(m):
    wt = stage(m, "worktree", "path")
    if not wt:
        raise Refused("mission has no worktree path")
    return wt, git(wt, "rev-parse", "HEAD").stdout.strip()


def cmd_live_start(a, m):
    """Before each start of the live loop. Exit 0 "run all" or "run changed", 4 skip, 5 stop. A loop that is active
    (a restart, a case that was wrong) keeps its count; any other start begins a new count."""
    cases = frozen_cases(a, m)
    if cases is None:
        print(CHANGED_CASES)
        return 5
    wt, head = live_worktree(m)
    p = live_file(a, LIVE_RUN)
    run = live_cases.read_json(p)
    rule, files = live_change(m, wt, head)
    have = live_cases.valid(run.get("cases"), cases)
    older = older_defects(a, cases)  # a failure that is no older defect any more runs again
    new = [c["id"] for c in cases if c["id"] not in have or (have[c["id"]]["result"] == "fail" and c["id"] not in older)]
    if rule == "skip":
        if not new:
            print("skip: nothing changed that a case can see")
            return 4
        rule = "changed"
    drop_part(a, "live-part.json")
    if not (stage(m, "build", "live") == "active" and run):
        run = {"session": run.get("session", 0) + 1, "failures": 0,
               "cases": {cid: {**r, "fails": 0} for cid, r in (run.get("cases") or {}).items()}}
        state.write_json(p, run)
    if rule == "all":
        print("run all")
        return 0
    out = live_file(a, "changed-since-live.md")
    state.write_text(out, "# Changed since the cases passed\n\n" + "".join(f"- {f}\n" for f in files) +
                     (f"\nCases with a new text or no valid result, run them too: {', '.join(new)}\n" if new else ""))
    print(f"run changed: {out}")
    return 0


def open_files(wt):
    """Files that the app can run with but no commit holds: changed ones, and new ones below the app and shared folders."""
    cfg = live_cases.read_config(state.ROOT)
    names = lambda *args: [x for x in git(wt, *args).stdout.split("\0") if x]
    new = names("ls-files", "-z", "--others", "--exclude-standard", "--", *([cfg["app"], *cfg["shared"]] if cfg else []))
    return names("diff", "-z", "--name-only", "HEAD") + new


def loop_now(a, m, cases, run):
    wt, head = live_worktree(m)
    return live_cases.loop_state(run, cases, older_defects(a, cases), head, live_change(m, wt, head)[0] == "all")


def cmd_live_round(a, m):
    """The builder of the live loop runs this after each run of cases. Exit 0 pass or bench (finish), 6 go on, 5 stop.
    It writes only the loop file: the coordinator is the one writer of the mission."""
    cases = frozen_cases(a, m)
    if cases is None:
        print(CHANGED_CASES)
        return 5
    newest_worker(m, a.dispatch)
    wt, head = live_worktree(m)
    p = live_file(a, LIVE_RUN)
    run = live_cases.read_json(p)
    if not run:
        raise Refused("the loop was not started: run live-start")
    dirty = open_files(wt)
    rows = result_rows(a, cases, "" if dirty else head)  # a run on code that is not committed proves no commit
    live_cases.add_round(run, rows, older_defects(a, cases))
    word, ids = loop_now(a, m, cases, run)
    if word != "full":
        run["fulls"] = run["open"] = 0
    else:  # a loop that gets nearer (fewer open cases) is not stuck
        run["fulls"] = run.get("fulls", 0) + (0 if run.get("fulls") and len(ids) < run.get("open", 0) else 1)
        run["open"] = len(ids)
    state.write_json(p, run)
    checked = live_cases.read_json(live_file(a, CHECK_ROWS))
    if any(rows[cid]["result"] == "fail" and checked.pop(cid, None) for cid in list(rows)):  # an older pass of the precheck is no proof any more
        state.write_json(live_file(a, CHECK_ROWS), checked)
    ids = ", ".join(ids)
    left = f"; not in a commit: {', '.join(dirty[:8])}" + (", ..." if len(dirty) > 8 else "") if dirty else ""
    if run["fulls"] >= live_cases.FULLS_MAX:
        print(f"stop: {run['fulls']} times no complete run on the last commit, and no fewer open cases{left}")
        return 5
    print({"stop": f"stop: {ids} still fail(s) after {run['failures']} round(s)",
           "fix": f"fix: {ids}{left}",
           "full": f"full: commit your work, then run {ids} on the last commit{left}",
           "bench": "bench: not one case could run", "pass": "pass"}[word])
    return {"stop": 5, "fix": 6, "full": 6}.get(word, 0)


def cmd_live_verdict(a, m):
    """The coordinator's own check of the loop. Exit 0 done, 6 bench, 5 stop."""
    cases = frozen_cases(a, m)
    if cases is None:
        print(CHANGED_CASES)
        return 5
    newest_worker(m, a.dispatch)
    run = live_cases.read_json(live_file(a, LIVE_RUN))
    word, ids = loop_now(a, m, cases, run)
    if word not in ("pass", "bench"):
        print(f"stop: {', '.join(ids)} " + ("has no result on the last commit" if word == "full" else "still fail(s)"))
        return 5
    have, before = live_cases.valid(run["cases"], cases), older_defects(a, cases)
    open_ = [c for c in cases if have[c["id"]]["result"] == "blocked"]
    if not stage(m, "precheck", "path"):  # later the precheck owns this list
        write_open(a, "Not checked by the live run", "Result of the live run.", [
            f"{c['id']} {c['title']} — {have[c['id']]['reason'] or 'no reason given'}" for c in open_], open_notes(a, m, cases, {}), "Every case ran.")
    if word == "bench":  # no head is stored, also not an older one: the next start runs every case
        live_store(a, lambda s: s.setdefault("build", {}).pop("live_passed_head", None))
        print("bench: not one case could run")
        return 6
    head = live_worktree(m)[1]
    live_store(a, lambda s: s.setdefault("build", {}).update(live_passed_head=head))
    old = sum(1 for c in cases if c["id"] in before and have[c["id"]]["result"] == "fail")
    print(f"done: {len(cases) - len(open_) - old} passed, {len(open_)} not checked, {old} failed before AND after")
    return 0


def cmd_live_wrong(a, m):
    """The builder says a case is wrong. The first time the case writer decides (0), the second time the owner (5)."""
    cases = frozen_cases(a, m)
    if cases is None:
        print(CHANGED_CASES)
        return 5
    if a.case not in {c["id"] for c in cases}:
        raise Refused(f"{a.case} is not a frozen case")
    p, head = live_file(a, "case-wrong.md"), f"- {a.case} | builder "
    mine = [x for x in (gates.read_text(p) or "").splitlines() if x.startswith(head)]
    me = f"{head}{a.dispatch}: "  # the same worker after a restart does not count again
    if not any(x.startswith(me) for x in mine):
        mine.append(me + " ".join(a.why.split()))
        state.append_text(p, mine[-1])
    first = mine[0].startswith(me)
    print(f"{'ask the case writer' if first else 'owner'}: {a.case}; {p}")
    return 0 if first else 5


def live_frozen(a, m):
    """The frozen cases that the precheck must walk; [] when nothing was frozen; None = changed file. A loop that was
    dropped later does not take the list away."""
    if not state.flow_on(m, "live_cases") or not m.get("cases_hash"):
        return []
    return frozen_cases(a, m)


def frozen_hash(m):
    """The hash of the frozen cases that the precheck walks, "" for a mission without them."""
    return (m.get("cases_hash") or "") if state.flow_on(m, "live_cases") else ""


def live_rows(a, cases):
    return live_cases.valid(live_cases.read_json(live_file(a, LIVE_RUN)).get("cases"), cases)


def live_failures(a, cases):
    """{id: row} of the cases whose last live run failed and that did not fail before the change."""
    before = older_defects(a, cases)
    return {cid: r for cid, r in live_rows(a, cases).items() if r["result"] == "fail" and cid not in before}


def open_notes(a, m, cases, kept):
    """What the owner must know besides the cases without a result: the cases that failed before AND after the change, and
    the lines of live-note. They are in not-checked.md, so the risk gate counts them."""
    before, live = older_defects(a, cases) if cases else [], live_rows(a, cases) if cases else {}
    both = [c for c in cases or [] if c["id"] in before and
            "fail" in ((kept.get(c["id"]) or {}).get("result"), (live.get(c["id"]) or {}).get("result") if not kept.get(c["id"]) else "")]
    return [f"{c['id']} {c['title']} — failed before AND after this change: an older defect, or the case is wrong" for c in both] + \
        list(stage(m, "preflight", "notes") or [])


def write_open(a, title, why, items, notes, nothing):
    ids = {n.split(" ")[0] for n in notes if n.startswith("VC-")}
    items = [x for x in items if x not in notes and x.split(" ")[0] not in ids] + notes
    state.write_text(live_file(a, NOT_CHECKED), f"# {title} ({len(items)})\n\n{why}\n\n" + ("".join(f"- {x}\n" for x in items) or nothing + "\n"))


def cmd_live_note(a, m):
    """A line for the list of what was not checked, for example a choice that changed after the live run was dropped."""
    line = " ".join(a.line.split())
    if line not in (stage(m, "preflight", "notes") or []):
        def add(fresh):
            pre = fresh.setdefault("preflight", {})
            pre["notes"] = [*(pre.get("notes") or []), line]
        live_store(a, add, f"not checked: {line}")
    text = gates.read_text(live_file(a, NOT_CHECKED)) or ""
    old = [x[2:] for x in text.splitlines() if x.startswith("- ")]
    write_open(a, "Not checked", "Added after the last run.", old, [line], "")
    print(f"noted: {line}")


def cmd_live_reset(a, m):
    """Before a second list (the spec ran again): nothing of the first one may meet it. Refused while the prover runs, and
    after a live run used the list."""
    if stage(m, "preflight", "prover") == "active":
        raise Refused("the prover still runs: stop it first")
    if os.path.exists(live_file(a, LIVE_RUN)):
        raise Refused("a live run used this list: only a named case can change")
    for name in ("base-part.json", live_cases.CASES):
        drop_part(a, name)
    live_store(a, lambda s: s.setdefault("preflight", {}).update(
        rewrite="", named="", writer="first", writer_try=1, status="active"))
    print("reset: the case writer can start")


def cmd_live_remove(a, m):
    """The owner takes a case out; no worker does it. Exit 0: removed and frozen again. Exit 5: it was the only case."""
    removed = stage(m, "preflight", "removed") or []
    if a.case in {r["id"] for r in removed}:
        if m.get("cases_hash"):  # after a stop the file can still have the case
            last_frozen(a, m)
            shutil.copyfile(live_file(a, live_cases.FROZEN), live_file(a, live_cases.CASES))
        print(f"removed: {a.case}")
        return 0 if m.get("cases_hash") else 5
    cases = frozen_cases(a, m)
    if cases is None:
        raise Refused(CHANGED_CASES)
    case = next((c for c in cases if c["id"] == a.case), None)
    if not case:
        raise Refused(f"{a.case} is not a frozen case")
    row, p = {"id": case["id"], "title": case["title"]}, live_file(a, live_cases.CASES)
    fresh = state.load(a.slug, a.id)
    pre = fresh.setdefault("stages", {}).setdefault("preflight", {})
    pre["removed"] = [*removed, row]
    fresh.setdefault("events", []).append({"at": state.now(), "text": f"case {case['id']} removed by the owner: {case['title']}"})
    if len(cases) == 1:
        fresh["cases_hash"] = ""
        pre.update(status="skipped", notes=[*(pre.get("notes") or []), f"{case['id']} {case['title']} — removed by the owner, no case is left"])
        fresh["stages"].setdefault("build", {})["live"] = "skipped"
    else:
        text = live_cases.without_case(gates.read_text(p), case)
        block, left = gates.parse_cases(text)[:2]
        if block is None or [gates.case_key(c) for c in left] != [gates.case_key(c) for c in cases if c is not case]:
            raise Refused(f"{a.case} cannot be cut out of the file")
        state.write_text(live_file(a, live_cases.NEXT), text)
        fresh["cases_hash"] = gates.cases_hash(block)
        check = fresh["stages"].get("precheck") or {}
        for key in ("cases_hash", "started_cases"):
            if check.get(key) == m["cases_hash"]:  # the rest of the list is as the precheck saw it
                check[key] = fresh["cases_hash"]
    state.save(a.slug, a.id, fresh)
    if len(cases) > 1:
        last_frozen(a, fresh)
        shutil.copyfile(live_file(a, live_cases.FROZEN), p)
    print(f"removed: {a.case}" + ("; no case is left" if len(cases) == 1 else ""))
    return 5 if len(cases) == 1 else 0


def cmd_live_drop(a, m):
    """Go on without the live loop. Exit 0: nothing was frozen, so the mission has the flow of today. Exit 5: the frozen
    list stays for the precheck and the table, with the last result of each case."""
    why = " ".join(a.why.split())
    if not m.get("cases_hash"):
        def silent(fresh):
            fresh.setdefault("build", {})["live"] = "skipped"
            fresh.setdefault("preflight", {})["status"] = "skipped"
        live_store(a, silent, f"no live cases: {why}")
        print(f"dropped: {why}")
        return 0
    cases = last_frozen(a, m)
    shutil.copyfile(live_file(a, live_cases.FROZEN), live_file(a, live_cases.CASES))  # a writer can have left half a file
    have, bad, before = live_cases.valid(live_cases.read_json(live_file(a, LIVE_RUN)).get("cases"), cases), live_failures(a, cases), older_defects(a, cases)
    lines, none = [], 0
    for c in cases:
        row = have.get(c["id"], {})
        if c["id"] in bad:
            lines.append(f"{c['id']} {c['title']} — it failed in the live run: {row['reason'] or 'no reason given'}")
        elif row.get("result") != "pass" and c["id"] not in before:
            none += 1
            lines.append(f"{c['id']} {c['title']} — {row.get('reason') or 'no live result'}")
    if stage(m, "precheck", "path"):  # its list stays, a case of the loop replaces its own line
        old = [x[2:] for x in (gates.read_text(live_file(a, NOT_CHECKED)) or "").splitlines() if x.startswith("- ")]
        lines = [x for x in old if x.split(" ")[0] not in {y.split(" ")[0] for y in lines}] + lines
    kept = live_cases.valid(live_cases.read_json(live_file(a, CHECK_ROWS)), cases)
    write_open(a, "Not checked", f"The live run ended early: {why}", lines, open_notes(a, m, cases, kept), "Every case ran.")

    def keep(fresh):
        fresh.setdefault("build", {})["live"] = "skipped"
        fresh.setdefault("preflight", {}).update(status="done", writer="done")
    said = f"{len(cases)} frozen cases, {len(bad)} failed, {none} with no result; {why}"
    live_store(a, keep, f"live run dropped, the cases stay: {said}")
    print(f"kept: {said}")
    return 5


CHECK_ROWS = "precheck-cases.json"


def store_check_rows(a, m, cases, doc):
    """Keep the precheck row of each frozen case for the proof table; {id: row} that is valid now."""
    p = live_file(a, CHECK_ROWS)
    every = [c for c in doc.get("cases") or [] if isinstance(c, dict)] if isinstance(doc, dict) else []
    by_title = flow_rules.title_counts(every)
    mine = [c for c in every if flow_rules.vc_of(c, by_title) in {x["id"] for x in cases}]
    rows = live_cases.read_json(p) if stage(m, "precheck", "walk") == "changed" else {}
    if mine:
        rows.update(live_cases.rows_of({"cases": mine, "walks": doc.get("walks")}, cases, os.path.dirname(os.path.abspath(a.src)), stage(m, "precheck", "started_head"), written_at(a.src)))
    state.write_json(p, rows)
    return live_cases.valid(rows, cases)


def cmd_proof_table(a, m):
    """The cases with their result and picture -> proof-table.html, or into the owner page."""
    cases = frozen_cases(a, m)
    if cases is None:
        raise Refused(CHANGED_CASES)
    table = live_cases.proof_html(live_cases.proof_rows(cases, base_rows(a), live_cases.read_json(live_file(a, LIVE_RUN)).get("cases"),
                                                        live_cases.read_json(live_file(a, CHECK_ROWS)),
                                                        stage(m, "preflight", "removed") or []))
    p = a.into or live_file(a, "proof-table.html")
    if a.into:
        page = gates.read_text(a.into)
        if page is None:
            raise Refused(f"{a.into}: cannot be read")
        table = live_cases.put_into(page, table)
    state.write_text(p, table)
    print(p)


LIVE_COMMANDS = (("live-needed", cmd_live_needed), ("live-names", cmd_live_names), ("base-worktree", cmd_base_worktree),
                 ("base-needed", cmd_base_needed), ("base-verdict", cmd_base_verdict), ("live-start", cmd_live_start),
                 ("live-round", cmd_live_round), ("live-verdict", cmd_live_verdict), ("live-wrong", cmd_live_wrong),
                 ("proof-table", cmd_proof_table), ("live-drop", cmd_live_drop),
                 ("live-watch", cmd_live_watch), ("live-note", cmd_live_note), ("live-reset", cmd_live_reset),
                 ("live-remove", cmd_live_remove))


def add_live_commands(sub, cmds):
    c = sub.add_parser("live-config")  # no mission
    for flag in ("--repo", "--app", "--driver"):
        c.add_argument(flag)
    for flag in ("--prover-minutes", "--writer-minutes"):
        c.add_argument(flag, type=int)
    for flag in ("--shared", "--role"):
        c.add_argument(flag, action="append")
    for name, fn in LIVE_COMMANDS:
        s = sub.add_parser(name)
        s.add_argument("slug")
        s.add_argument("id")
        cmds[name] = (fn, s)
    cmds["live-names"][1].add_argument("--spec")
    cmds["live-names"][1].add_argument("--check", action="store_true")
    cmds["base-worktree"][1].add_argument("--remove", action="store_true")
    cmds["base-needed"][1].add_argument("--again", action="store_true")
    cmds["base-verdict"][1].add_argument("--from", dest="src")
    cmds["base-verdict"][1].add_argument("--timeout", action="store_true")
    cmds["live-watch"][1].add_argument("--role", choices=list(live_cases.MINUTES), required=True)
    cmds["live-watch"][1].add_argument("--dispatch", required=True)
    cmds["live-watch"][1].add_argument("--interval", type=float, default=30)
    cmds["live-round"][1].add_argument("--from", dest="src", required=True)
    for name in ("base-verdict", "live-round", "live-verdict"):
        cmds[name][1].add_argument("--dispatch", default="")
    cmds["live-wrong"][1].add_argument("--case", required=True)
    cmds["live-wrong"][1].add_argument("--why", required=True)
    cmds["live-wrong"][1].add_argument("--dispatch", required=True)
    cmds["proof-table"][1].add_argument("--into")
    cmds["live-drop"][1].add_argument("--why", required=True)
    cmds["live-note"][1].add_argument("--line", required=True)
    cmds["live-remove"][1].add_argument("--case", required=True)
    cmds["freeze-cases"][1].add_argument("--check", action="store_true")
    cmds["freeze-cases"][1].add_argument("--restore", action="store_true")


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
    cmds = wave.add_commands(sub, sys.modules[__name__])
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
                     ("gate-pass", cmd_gate_pass), ("gate-needed", cmd_gate_needed), ("risk-gate", cmd_risk_gate), ("merge-watch", cmd_merge_watch), ("advisor-merge", cmd_advisor_merge),
                     *((name, cmd_stack) for name in stack.COMMANDS)):
        s = sub.add_parser(name)
        s.add_argument("slug")
        s.add_argument("id")
        cmds[name] = (fn, s)
    for name in ("docs-commit", "prep-commit", "pr-split"):
        cmds[name][1].add_argument("--scope", required=True)
    cmds["pr-create"][1].add_argument("--draft", action="store_true")
    cmds["pr-create"][1].add_argument("--scope", default="")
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
    cmds["gate"][1].add_argument("--timeout", action="store_true")
    cmds["patterns-add"][1].add_argument("--stage", required=True)
    cmds["patterns-add"][1].add_argument("--key", required=True)
    cmds["patterns-add"][1].add_argument("--class", dest="klass")
    cmds["patterns-escaped"][1].add_argument("--ticket", required=True)
    cmds["lessons"][1].add_argument("--days", type=int, default=30)
    cmds["lessons"][1].add_argument("--limit", type=int, default=15)
    cmds["diff-check"][1].add_argument("--check-only", action="store_true")
    cmds["doc-check"][1].add_argument("path")
    cmds["precheck-verdict"][1].add_argument("--from", dest="src", required=True)
    cmds["precheck-verdict"][1].add_argument("--dispatch", default="")
    cmds["precheck-verdict"][1].add_argument("--head", default="")
    for name in ("gate-pass", "gate-needed"):
        cmds[name][1].add_argument("--gate", choices=list(flow_rules.GATE_STAGES), required=True)
    cmds["ticket-pack"][1].add_argument("--refresh", action="store_true")
    cmds["greptile-wait"][1].add_argument("--interval", type=float, default=30)
    cmds["greptile-wait"][1].add_argument("--deadline", type=float, default=600)
    cmds["greptile-delay"][1].add_argument("--seconds", type=float, default=300)
    cmds["merge-watch"][1].add_argument("--interval", type=float, default=300)
    cmds["merge-watch"][1].add_argument("--deadline", type=float, default=6 * 3600)
    add_live_commands(sub, cmds)
    cmds["stack-pr"][1].add_argument("--ready", action="store_true")
    a = p.parse_args()
    if a.cmd == "live-config":  # one per machine: no mission argument
        try:
            return live_config_cmd(a)
        except Refused as e:
            print(f"refused: {e}", file=sys.stderr)
            return 3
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
    if a.cmd in wave.CONFIGS:  # for all missions: no mission argument
        try:
            return wave.CONFIGS[a.cmd](a, sys.modules[__name__]) or 0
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
