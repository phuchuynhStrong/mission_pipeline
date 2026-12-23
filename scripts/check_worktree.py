#!/usr/bin/env python3
"""A detached worktree for a check that builds the app, so that it does not disturb the mission's own worktree.

  make(repo, source, path, commit)  -> (path, warnings)   a clean worktree on `commit`
  remove(repo, path)                -> True when it is gone, False when it stays (it is not clean)

Used by the precheck of a wave (wave.py). The base run of the live cases will use make() too.
A build can need files that git ignores (for example env files). ROOT/check-worktree.json {"copy": ["<glob>", ...]} names them;
the default is none, and only the owner's words change it. Only files that match AND are ignored by git are copied. They can hold
secrets: this module never prints the content of a file. Nothing here uses --force: a worktree with work in it stays.
"""
import json, os, shutil, subprocess

import state

CONFIG = os.path.join(state.ROOT, "check-worktree.json")


class NotClean(Exception):
    """The path holds something that nobody may throw away."""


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


def write_copy(globs):
    state.write_json(CONFIG, {"copy": globs})


def is_worktree(repo, path):
    want = os.path.realpath(path)
    return any(os.path.realpath(line[len("worktree "):]) == want
               for line in git(repo, "worktree", "list", "--porcelain").stdout.splitlines() if line.startswith("worktree "))


def is_clean(path):
    return git(path, "status", "--porcelain").stdout.strip() == ""


def copy_ignored(source, path, globs):
    """Copy the files of the list that git ignores. Returns warnings: names only, never content."""
    warnings, root = [], os.path.realpath(path)
    for g in globs:
        names = [n for n in git(source, "ls-files", "-z", "--others", "--ignored", "--exclude-standard", "--", f":(glob){g}").stdout.split("\0") if n]
        if not names:
            warnings.append(f"not copied: {g}: the mission's worktree has no git-ignored file with this name")
        for n in names:
            to = os.path.join(path, n)
            if not (os.path.realpath(os.path.dirname(to)) + os.sep).startswith(root + os.sep):
                warnings.append(f"not copied: {n}: its folder is a link to another place")
                continue
            os.makedirs(os.path.dirname(to), exist_ok=True)
            if os.path.lexists(to):  # from an earlier use; a link would lead the copy to its target
                os.remove(to)
            shutil.copy2(os.path.join(source, n), to, follow_symlinks=False)
    return warnings


def make(repo, source, path, commit, copy=None):
    """A detached worktree of `repo` on `commit` at `path`. One that is there is used again only when it is clean."""
    if os.path.lexists(path):
        if not is_worktree(repo, path) or not is_clean(path):
            raise NotClean(path)
        git(path, "checkout", "-q", "--detach", commit)
    else:
        if is_worktree(repo, path):  # its folder was deleted by hand: git still knows it
            git(repo, "worktree", "remove", path)
        git(repo, "worktree", "add", "-q", "--detach", path, commit)
    return path, copy_ignored(source, path, read_copy() if copy is None else copy)


def remove(repo, path):
    if not is_worktree(repo, path):
        return not os.path.lexists(path)
    return git(repo, "worktree", "remove", path, check=False).returncode == 0
