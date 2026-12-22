#!/usr/bin/env python3
"""Tests of stacked builds (stack.py and its callers). Run from the repo root: python3 -I scripts/stack_test.py -v

Each test builds a bare origin, a repo with a worktree for each mission and a temp PIPELINE_HOME.
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import quality_gates  # noqa: E402

HEADS = (("review", "passed_head"), ("ui_review", "code_passed_head"), ("pr", "passed_head"), ("precheck", "passed_head"),
         ("ui_review", "passed_head"), ("handoff", "passed_head"))
FAKE_GH = """#!/bin/sh
echo "$*" >> "$GH_LOG"
case "$1 $2" in
  "pr create") echo https://github.com/o/r/pull/9;;
  "pr view") echo '{"baseRefName": "'$(sed -n 's/.*pr edit.*--base \\([^ ]*\\).*/\\1/p' "$GH_LOG" | tail -1)'"}';;
esac
"""


def git(where, *args, check=True):
    r = subprocess.run(["git", "-C", where, *args], capture_output=True, text=True)
    if check and r.returncode != 0:
        raise AssertionError(f"git {args}: {r.stdout}{r.stderr}")
    return r.stdout.strip() if check else r


class StackCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.t = os.path.realpath(self._tmp.name)
        self.root = os.path.join(self.t, "state")
        self.repo, self.origin = os.path.join(self.t, "repo"), os.path.join(self.t, "origin.git")
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", self.origin], check=True)
        subprocess.run(["git", "init", "-q", "-b", "main", self.repo], check=True)
        for k, v in (("user.email", "t@t"), ("user.name", "t"), ("commit.gpgsign", "false"), ("gc.auto", "0")):
            git(self.repo, "config", k, v)
        git(self.repo, "remote", "add", "origin", self.origin)
        self.commit(self.repo, "lib/base.dart", "1\n2\n3\n", "init")
        git(self.repo, "push", "-q", "origin", "main")
        self.gh_log = os.path.join(self.t, "gh.log")
        gh = os.path.join(self.t, "bin", "gh")
        self.write(gh, FAKE_GH)
        os.chmod(gh, 0o755)

    def tearDown(self):
        self._tmp.cleanup()

    # ---------- files, git and commands ----------
    def write(self, path, text):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            f.write(text)

    def commit(self, where, path, text, msg="feat: x"):
        self.write(os.path.join(where, path), text)
        git(where, "add", "-A")
        git(where, "commit", "-q", "-m", msg)
        return git(where, "rev-parse", "HEAD")

    def run_script(self, script, *args):
        env = {**os.environ, "PIPELINE_HOME": self.root, "GH_LOG": self.gh_log,
               "PATH": os.path.join(self.t, "bin") + os.pathsep + os.environ["PATH"]}
        r = subprocess.run([sys.executable, "-I", os.path.join(HERE, script), *args], env=env, capture_output=True, text=True)
        self.assertNotIn("Traceback", r.stderr)
        return r

    def ops(self, name, mid, *args, code=0):
        r = self.run_script("mission_ops.py", name, "app", mid, *args)
        self.assertEqual(r.returncode, code, f"{name} {mid}: {r.stdout}{r.stderr}")
        return r.stdout.strip()

    # ---------- missions ----------
    def path(self, mid):
        return os.path.join(self.root, "app", f"{mid}.json")

    def load(self, mid):
        with open(self.path(mid)) as f:
            return json.load(f)

    def change(self, mid, **fields):
        self.write(self.path(mid), json.dumps({**self.load(mid), **fields}))

    def wt(self, mid):
        return os.path.join(self.t, "wt", mid)

    def child(self, mid, *waits, stack=True):
        """A mission that waits in the queue."""
        self.write(self.path(mid), json.dumps({
            "id": mid, "ticket": f"T-{mid}", "title": mid, "repo": self.repo, "repo_slug": "app", "run_id": "run_1", "base_branch": "main",
            "owner_repo": "o/r", "epic": "e1", "waits_for": list(waits), "merged": False, "stage": "queue", "note": "",
            "risk_tier": "full", "flow": {"live_cases": False, "wave": False, "stack": stack},
            "dispatches": [], "settled": [], "events": [], "stages": {"queue": {"status": "active"}}}))

    def worktree(self, mid, ref="origin/main"):
        """What the coordinator does in step 5: a worktree from ref, on the branch of the mission."""
        git(self.repo, "worktree", "add", "-q", "-b", f"feature/{mid}", self.wt(mid), ref)
        m = self.load(mid)
        m["stages"]["worktree"] = {"path": self.wt(mid), "branch": f"feature/{mid}"}
        self.change(mid, stage="build", stages=m["stages"])

    def prove(self, mid):
        head, m = git(self.wt(mid), "rev-parse", "HEAD"), self.load(mid)
        for stage, field in HEADS:
            m["stages"].setdefault(stage, {})[field] = head
        self.change(mid, stage="ready", stages=m["stages"])
        return head

    def proved(self, mid, *waits):
        """A mission with one file of its own that passed every gate."""
        self.child(mid, *waits)
        self.worktree(mid, self.ops("stack-start", mid) if waits else "origin/main")
        self.commit(self.wt(mid), f"lib/{mid}.dart", f"{mid} 1\n{mid} 2\n{mid} 3\n", f"feat: {mid}")
        self.prove(mid)

    def merge(self, mid, squash=False):
        """The owner merges the pull request on the server."""
        up = os.path.join(self.t, "server")
        if not os.path.isdir(up):
            subprocess.run(["git", "clone", "-q", self.origin, up], check=True)
            for k, v in (("user.email", "o@o"), ("user.name", "o"), ("commit.gpgsign", "false")):
                git(up, "config", k, v)
        git(self.wt(mid), "push", "-q", "-f", "origin", f"feature/{mid}")
        git(up, "fetch", "-q", "origin")
        git(up, "reset", "-q", "--hard", "origin/main")
        if squash:
            git(up, "merge", "-q", "--squash", f"origin/feature/{mid}")
            git(up, "commit", "-q", "-m", f"squash {mid}")
        else:
            git(up, "merge", "-q", "--no-ff", "-m", f"merge {mid}", f"origin/feature/{mid}")
        git(up, "push", "-q", "origin", "main")
        self.change(mid, stage="merged", merged=True, merge_sha=git(up, "rev-parse", "HEAD"))

    def own(self, mid):
        """The files of the mission's diff, as every caller of base_ref sees them."""
        ref = quality_gates.base_ref(self.wt(mid), "main")
        return git(self.wt(mid), "diff", "--name-only", f"{ref}...HEAD").split()

    def needed(self, mid):
        """The gates that must run again."""
        out = []
        for gate in ("review", "greptile", "precheck", "ui_review", "owner_page"):
            r = self.run_script("mission_ops.py", "gate-needed", "app", mid, "--gate", gate)
            out += [gate] if r.returncode == 0 else []
        return out

    def ref(self, name):
        return git(self.repo, "rev-parse", "-q", "--verify", f"refs/heads/{name}", check=False).stdout.strip()


class MarkTest(StackCase):
    """The mark in the git folder of a worktree tells base_ref which stack belongs to it."""

    def setUp(self):
        super().setUp()
        self.child("b")
        git(self.repo, "checkout", "-q", "-b", "parent")
        self.parent = self.commit(self.repo, "lib/a.dart", "a\n", "feat: pipeline coordinator a")
        git(self.repo, "checkout", "-q", "main")
        self.worktree("b", "parent")
        self.commit(self.wt("b"), "lib/b.dart", "b\n")

    def test_without_a_mark_the_answer_is_the_base(self):
        git(self.repo, "branch", "stack/b", "parent")  # a branch alone says nothing about this worktree
        self.assertEqual(quality_gates.base_ref(self.wt("b"), "main"), "origin/main")
        self.assertEqual(quality_gates.stack_mark(self.wt("b")), ("", []))
        self.assertEqual(quality_gates.base_ref(self.wt("b"), "local-only"), "local-only")

    def test_the_stack_counts_while_its_branch_exists_and_only_for_its_worktree(self):
        git(self.repo, "branch", "stack/b", "parent")
        quality_gates.write_stack_mark(self.wt("b"), "stack/b", [])
        self.assertEqual(quality_gates.base_ref(self.wt("b"), "main"), "stack/b")
        self.assertEqual(self.own("b"), ["lib/b.dart"])
        self.assertEqual(quality_gates.base_ref(self.repo, "main"), "origin/main")
        self.assertEqual(git(self.wt("b"), "status", "--porcelain"), "")
        git(self.repo, "branch", "-D", "stack/b")
        self.assertEqual(quality_gates.base_ref(self.wt("b"), "main"), "origin/main")

    def test_a_broken_mark_is_no_mark(self):
        quality_gates.write_stack_mark(self.wt("b"), "stack/b", [])
        p = os.path.join(git(self.wt("b"), "rev-parse", "--absolute-git-dir"), "pipeline-stack")
        for text in ("{", "[]", '{"ref": 3, "past": "x"}'):
            self.write(p, text)
            self.assertEqual(quality_gates.stack_mark(self.wt("b")), ("", []), text)

    def test_the_commit_check_leaves_out_the_commits_of_a_past_stack(self):
        codes = lambda: [e["code"] for e in quality_gates.check_diff(self.wt("b"), "main")["errors"]]
        self.assertIn("DIFF-COMMIT-LEAK", codes())
        quality_gates.write_stack_mark(self.wt("b"), "", [self.parent])
        self.assertNotIn("DIFF-COMMIT-LEAK", codes())

    def test_a_merge_of_the_stack_is_a_merge_of_the_base(self):
        self.prove("b")
        git(self.repo, "checkout", "-q", "parent")
        new = self.commit(self.repo, "lib/a.dart", "a2\n")
        git(self.repo, "branch", "stack/b", "parent")
        quality_gates.write_stack_mark(self.wt("b"), "stack/b", [])
        git(self.wt("b"), "merge", "-q", "--no-edit", "stack/b")
        self.assertEqual(self.needed("b"), ["review"])
        git(self.repo, "branch", "-D", "stack/b")
        self.prove("b")
        m = self.load("b")
        m["stages"]["precheck"]["passed_head"] = git(self.wt("b"), "rev-parse", "HEAD^1")
        self.change("b", stages=m["stages"])
        self.assertEqual(self.needed("b"), ["precheck"])  # the stack is gone and nobody knows what that merge was
        quality_gates.write_stack_mark(self.wt("b"), "", [new])
        self.assertEqual(self.needed("b"), [])

    def test_the_conflict_check_looks_at_the_stack(self):
        git(self.repo, "branch", "stack/b", "parent")
        quality_gates.write_stack_mark(self.wt("b"), "stack/b", [])
        self.commit(self.repo, "lib/b.dart", "of the base\n")
        git(self.repo, "push", "-q", "origin", "main")
        self.assertEqual(self.ops("base-check", "b"), "clean")  # the base comes in only after the awaited missions
        git(self.repo, "checkout", "-q", "stack/b")
        self.commit(self.repo, "lib/b.dart", "of the parent\n")
        self.assertEqual(self.ops("base-check", "b", code=5), "conflict with stack/b in 1 file(s): lib/b.dart")


class ReleaseTest(StackCase):
    """epic ready and stack-start: a child is released on missions that are proved."""

    def epic(self, *children):
        self.write(os.path.join(self.root, "epics", "app", "e1.json"), json.dumps(
            {"id": "e1", "repo_slug": "app", "status": "building", "children": list(children), "events": []}))

    def ready(self):
        r = self.run_script("state.py", "epic", "ready", "app", "e1")
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout.split()

    def test_ready_counts_a_proved_mission_only_with_the_switch(self):
        self.proved("a")
        self.child("on", "a")
        self.child("off", "a", stack=False)
        self.epic("a", "on", "off")
        self.assertEqual(self.ready(), ["on"])
        a = self.load("a")
        self.change("a", stage="build")  # it went back to build
        self.assertEqual(self.ready(), [])
        self.change("a", stage="merged", merged=True)
        self.assertEqual(self.ready(), ["on", "off"])
        # a pass on an older head counts when that gate would not run again, as for gate-needed
        self.commit(self.wt("a"), "test/a_test.dart", "t\n", "test: a")
        a["stages"]["review"]["passed_head"] = git(self.wt("a"), "rev-parse", "HEAD")
        self.change("a", **a)
        self.assertEqual(self.ready(), ["on"])
        self.commit(self.wt("a"), "lib/a_service.dart", "x\n", "fix: a")
        a["stages"]["review"]["passed_head"] = git(self.wt("a"), "rev-parse", "HEAD")
        self.change("a", **a)
        self.assertEqual(self.ready(), [])

    def test_ready_needs_every_awaited_mission(self):
        self.proved("a")
        self.child("b")
        self.child("c", "a", "b")
        self.epic("a", "b", "c")
        self.assertEqual(self.ready(), ["b"])
        self.assertIn("b", self.ops("stack-start", "c", code=4))
        self.assertNotIn("stack", self.load("c"))

    def test_start_from_one_two_and_a_merged_mission(self):
        self.proved("a")
        self.proved("b")
        self.child("one", "a")
        self.assertEqual(self.ops("stack-start", "one"), "stack/one")
        self.assertEqual(self.ref("stack/one"), self.load("a")["stages"]["review"]["passed_head"])
        self.assertEqual(self.load("one")["stack"]["on"], {"a": self.ref("stack/one")})
        self.child("two", "a", "b")
        self.assertEqual(self.ops("stack-start", "two"), "stack/two")
        self.worktree("two", "stack/two")
        self.commit(self.wt("two"), "lib/two.dart", "2\n")
        self.assertEqual(self.ops("ui-changed", "two"), "no")  # any command writes the mark
        self.assertEqual(self.own("two"), ["lib/two.dart"])
        self.assertTrue(os.path.exists(os.path.join(self.wt("two"), "lib/b.dart")))
        self.merge("a", squash=True)
        self.child("mixed", "a", "b")
        self.assertEqual(self.ops("stack-start", "mixed"), "stack/mixed")
        self.worktree("mixed", "stack/mixed")
        self.assertTrue(all(os.path.exists(os.path.join(self.wt("mixed"), f"lib/{x}.dart")) for x in "ab"))
        self.merge("b")
        self.child("late", "a", "b")
        self.assertEqual(self.ops("stack-start", "late"), "origin/main")
        self.assertNotIn("stack", self.load("late"))
        self.assertEqual(git(self.repo, "rev-parse", "origin/main"), self.load("b")["merge_sha"])

    def test_start_again_after_a_restart_keeps_the_branch(self):
        self.proved("a")
        self.proved("b")
        self.child("c", "a", "b")
        self.ops("stack-start", "c")
        before = self.ref("stack/c")
        self.assertEqual(self.ops("stack-start", "c"), "stack/c")
        self.assertEqual(self.ref("stack/c"), before)

    def test_a_conflict_between_the_awaited_missions_leaves_nothing(self):
        self.proved("a")
        self.proved("b")
        self.commit(self.wt("b"), "lib/a.dart", "of b\n")
        self.prove("b")
        self.child("c", "a", "b")
        state_before = self.load("c")
        self.assertIn("lib/a.dart", self.ops("stack-start", "c", code=5))
        self.assertEqual(self.ref("stack/c"), "")
        self.assertEqual(self.load("c"), state_before)

    def test_start_is_refused_without_the_switch_or_with_a_worktree(self):
        self.proved("a")
        self.child("c", "a", stack=False)
        self.ops("stack-start", "c", code=3)
        self.child("d", "a")
        self.worktree("d")
        self.ops("stack-start", "d", code=3)


if __name__ == "__main__":
    unittest.main()
