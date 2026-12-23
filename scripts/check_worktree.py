#!/usr/bin/env python3
"""A detached worktree for a check that builds the app, so that it does not disturb the mission's own worktree.

  make(repo, source, path, commit)  -> (path, warnings)   a clean worktree on `commit`
  remove(repo, path)                -> "" when it is gone, else why it stays

Used by the precheck of a wave (wave.py) and by the base run of the live cases (mission_ops.py base-worktree): one list for both.
A build can need files that git ignores (for example env files). ROOT/check-worktree.json {"copy": ["<glob>", ...]} names them;
the default is none, and only the owner's words change it. A file is copied only when it matches and git ignores it in the source AND
in the new worktree: the files can hold secrets, and an untracked file goes into reports. This module never prints the content of a file. Nothing here uses --force: a worktree with work in it stays, also when the work is a commit
or a branch: only a detached worktree on a commit that make() put there is used again or removed.
"""
import json, os, shutil, subprocess

import state

CONFIG = os.path.join(state.ROOT, "check-worktree.json")


class NotClean(Exception):
    """The path holds something that nobody may throw away. The text says what."""


def git(where, *args, check=True):
    r = subprocess.run(["git", "-C", where, *args], capture_output=True, text=True)
    if check and r.returncode != 0:
        raise OSError(f"git {args[0]}: {(r.stderr + r.stdout).strip()}")
    return r


def good_glob(g):
    """A path inside the repo: it can not leave it, name .git or carry git pathspec magic."""
    parts = g.split("/") if isinstance(g, str) else [""]
    return bool(g) and g.isprintable() and not g.startswith((":", "/", "-")) and not {"", ".", "..", ".git"} & set(parts)


def read_copy():
    try:
        with open(CONFIG, encoding="utf-8") as f:
            raw = json.load(f)
        return [g for g in raw["copy"] if good_glob(g)]
    except (OSError, ValueError, KeyError, TypeError):
        return []


def tell_empty_list(stages):
    """[one warning] when the list is empty, one time for a mission; it writes that into the stages."""
    pre = stages.setdefault("precheck", {})
    if read_copy() or pre.get("copy_list_told"):
        return []
    pre["copy_list_told"] = True
    return ["the copy list is empty: a build that needs a git-ignored file can not run (check-worktree-config)"]


def write_copy(globs):
    state.write_json(CONFIG, {"copy": globs})


def is_worktree(repo, path):
    want = os.path.realpath(path)
    return any(os.path.realpath(line[len("worktree "):]) == want
               for line in git(repo, "worktree", "list", "--porcelain").stdout.splitlines() if line.startswith("worktree "))


def is_clean(path):
    return git(path, "status", "--porcelain").stdout.strip() == ""


def commit_file(path):
    return os.path.join(git(path, "rev-parse", "--absolute-git-dir").stdout.strip(), "check-commit.json")


def remember_commits(path, commits):
    state.write_json(commit_file(path), commits)


def why_kept(repo, path):
    """What only this path holds, "" when make() may use it again and remove() may take it away."""
    if not is_worktree(repo, path):
        return "no worktree of this repo"
    if not is_clean(path):
        return "not clean"
    if git(path, "symbolic-ref", "-q", "HEAD", check=False).returncode == 0:
        return "on a branch"
    try:
        with open(commit_file(path), encoding="utf-8") as f:
            mine = json.load(f)
    except (OSError, ValueError):
        return "not made by this script"
    return "" if git(path, "rev-parse", "HEAD").stdout.strip() in mine else "on a commit of its own"


def is_ignored(path, name):
    return git(path, "check-ignore", "-q", "--", name, check=False).returncode == 0


def inside(path, root):
    return (os.path.realpath(path) + os.sep).startswith(root + os.sep)


def copied_file(path):
    """The list of what was copied, in git's own folder of this worktree: it goes away with the worktree."""
    return os.path.join(git(path, "rev-parse", "--absolute-git-dir").stdout.strip(), "check-copied.json")


def forget_copies(path):
    """Before a worktree is used again: remove what was copied into it, also what is not in the list any more."""
    root = os.path.realpath(path)
    try:
        with open(copied_file(path), encoding="utf-8") as f:
            names = json.load(f)
    except (OSError, ValueError):
        return
    for n in names:
        p = os.path.join(path, n)
        if inside(os.path.dirname(p), root) and (os.path.islink(p) or os.path.isfile(p)) and is_ignored(path, n):
            os.remove(p)


def copy_ignored(source, path, globs):
    """Copy the files of the list that git ignores in both worktrees. Returns warnings: names only, never content."""
    warnings, root, todo, copied = [], os.path.realpath(path), [], []
    for g in globs:
        names = [n for n in git(source, "ls-files", "-z", "--others", "--ignored", "--exclude-standard", "--", f":(glob){g}").stdout.split("\0") if n]
        if not names:
            warnings.append(f"not copied: {g}: the mission's worktree has no git-ignored file with this name")
        todo += [n for n in names if n not in todo]
    state.write_json(copied_file(path), todo)  # before the first copy: a stop in the middle leaves no unknown file
    for n in todo:
        have, to = os.path.join(source, n), os.path.join(path, n)
        link = os.path.islink(have)
        why = "it is a folder" if os.path.isdir(have) and not link else \
            "its folder is a link to another place" if not inside(os.path.dirname(to), root) else \
            "it is a link that leads outside" if link and not inside(os.path.join(os.path.dirname(to), os.readlink(have)), root) else \
            "there is a folder with this name" if os.path.isdir(to) and not os.path.islink(to) else \
            "git does not ignore it in the new worktree" if not is_ignored(path, n) else ""
        if why:
            warnings.append(f"not copied: {n}: {why}")
            continue
        os.makedirs(os.path.dirname(to), exist_ok=True)
        if os.path.lexists(to):  # a link would lead the copy to its target
            os.remove(to)
        shutil.copy2(have, to, follow_symlinks=False)
        copied.append(n)
    for n in copied:  # a copied ignore file can change the rules for the others
        if not is_ignored(path, n):
            os.remove(os.path.join(path, n))
            warnings.append(f"not copied: {n}: git does not ignore it in the new worktree")
    return warnings


def make(repo, source, path, commit, copy=None):
    """A detached worktree of `repo` on `commit` at `path`. One that is there is used again only when it is clean."""
    if os.path.lexists(path):
        why = why_kept(repo, path)
        if why:
            raise NotClean(why)
        forget_copies(path)
        remember_commits(path, [git(path, "rev-parse", "HEAD").stdout.strip(), commit])  # before the move: a stop leaves it on one of the two
        git(path, "checkout", "-q", "--detach", commit)
        remember_commits(path, [commit])
    else:
        if is_worktree(repo, path):  # its folder was deleted by hand: git still knows it
            git(repo, "worktree", "remove", path)
        git(repo, "worktree", "add", "-q", "--detach", path, commit)
        remember_commits(path, [git(path, "rev-parse", "HEAD").stdout.strip()])
    return path, copy_ignored(source, path, read_copy() if copy is None else copy)


def remove(repo, path):
    if not os.path.lexists(path):
        return ""
    why = why_kept(repo, path)
    if why:
        return why
    r = git(repo, "worktree", "remove", path, check=False)
    return "" if r.returncode == 0 else " ".join((r.stderr or "git did not remove it").split())
