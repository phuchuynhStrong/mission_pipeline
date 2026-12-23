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
        if m.get("stack"):
            self.ops("stack-sync", mid)  # each command writes the mark; in the factory docs-commit is the first one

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
        self.change("b", stack={"ref": "stack/b", "on": {"a": new}, "head": new, "base": ""})
        git(self.wt("b"), "merge", "-q", "--no-edit", "stack/b")
        self.assertEqual(self.needed("b"), ["review"])
        self.change("b", stack=None)
        git(self.repo, "branch", "-D", "stack/b")
        quality_gates.write_stack_mark(self.wt("b"), "", [])
        self.prove("b")
        m = self.load("b")
        m["stages"]["precheck"]["passed_head"] = git(self.wt("b"), "rev-parse", "HEAD^1")
        self.change("b", stages=m["stages"])
        self.assertEqual(self.needed("b"), ["precheck"])  # the stack is gone and nobody knows what that merge was
        quality_gates.write_stack_mark(self.wt("b"), "", [new])
        self.assertEqual(self.needed("b"), [])

    def test_the_conflict_check_looks_at_the_stack(self):
        git(self.repo, "branch", "stack/b", "parent")
        self.change("b", stack={"ref": "stack/b", "on": {}, "head": self.parent, "base": ""})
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

    def test_start_after_a_dropped_wait_makes_a_new_stack(self):
        self.proved("a")
        self.proved("b")
        self.child("c", "a", "b")
        self.ops("stack-start", "c")
        self.change("a", stage="aborted")
        self.change("c", waits_for=["b"])
        self.assertEqual(self.ops("stack-start", "c"), "stack/c")
        self.assertEqual(git(self.repo, "ls-tree", "-r", "--name-only", "stack/c").split(), ["lib/b.dart", "lib/base.dart"])
        self.change("c", waits_for=[])
        self.assertEqual(self.ops("stack-start", "c"), "origin/main")
        self.assertEqual((self.ref("stack/c"), "stack" in self.load("c")), ("", False))

    def test_a_mission_that_is_built_on_a_closed_one_is_not_proved(self):
        self.proved("a")
        self.proved("b", "a")
        self.proved("c", "a", "b")
        self.child("d", "b")
        self.child("e", "c")
        self.epic("a", "b", "c", "d", "e")
        self.assertEqual(self.ready(), ["d", "e"])
        self.change("a", stage="aborted")
        self.assertEqual(self.ready(), [])
        self.ops("stack-start", "d", code=4)
        self.ops("stack-restart", "c", code=4)
        self.assertEqual(self.ops("stack-restart", "b"), "origin/main")
        self.commit(self.wt("b"), "lib/b.dart", "again\n")
        self.prove("b")
        self.assertEqual(self.ready(), ["d"])  # c still holds the old b, and a in it

    def test_start_is_refused_without_the_switch_or_with_a_worktree(self):
        self.proved("a")
        self.child("c", "a", stack=False)
        self.ops("stack-start", "c", code=3)
        self.child("d", "a")
        self.worktree("d")
        self.ops("stack-start", "d", code=3)


class SyncTest(StackCase):
    """stack-sync: new commits of awaited missions, and the way back to the base after their merges."""

    def built(self, mid, *waits):
        """A released child with one commit of its own."""
        self.child(mid, *waits)
        self.worktree(mid, self.ops("stack-start", mid))
        self.commit(self.wt(mid), f"lib/{mid}.dart", f"{mid}\n")
        self.ops("stack-sync", mid)
        self.assertEqual(self.own(mid), [f"lib/{mid}.dart"])

    def text(self, mid, path):
        with open(os.path.join(self.wt(mid), path)) as f:
            return f.read()

    def test_a_fix_of_the_parent_comes_in_when_it_has_passed(self):
        self.proved("a")
        self.built("c", "a")
        self.prove("c")
        self.commit(self.wt("a"), "lib/a.dart", "a 1 fixed\na 2\na 3\n", "fix: a")
        self.change("a", stage="build")
        head = git(self.wt("c"), "rev-parse", "HEAD")
        self.ops("stack-sync", "c")  # not proved: nothing moves
        self.assertEqual(git(self.wt("c"), "rev-parse", "HEAD"), head)
        new = self.prove("a")
        self.ops("stack-sync", "c")
        self.assertIn("fixed", self.text("c", "lib/a.dart"))
        self.assertEqual(self.own("c"), ["lib/c.dart"])
        self.assertEqual(self.load("c")["stack"]["on"], {"a": new})
        self.assertEqual(self.needed("c"), ["review"])
        m = self.load("c")  # a stop after the branch moved and before the state was written
        m["stack"].update(on={"a": "old"}, head="old")
        self.change("c", stack=m["stack"])
        self.ops("stack-sync", "c")
        self.assertEqual((self.load("c")["stack"]["on"], self.load("c")["stack"]["head"]), ({"a": new}, new))

    def test_after_a_squash_merge_and_a_deleted_branch(self):
        self.proved("a")
        self.built("c", "a")
        self.commit(self.wt("c"), "lib/a.dart", "a 1\na 2 changed by c\na 3\n", "feat: c uses a")
        self.prove("c")
        self.merge("a", squash=True)
        git(self.repo, "worktree", "remove", "--force", self.wt("a"))
        git(self.repo, "branch", "-D", "feature/a")
        git(self.repo, "push", "-q", "origin", "--delete", "feature/a")
        self.assertIn("origin/main", self.ops("stack-sync", "c"))
        self.assertNotIn("stack", self.load("c"))
        self.assertEqual(self.ref("stack/c"), "")
        self.assertEqual(quality_gates.base_ref(self.wt("c"), "main"), "origin/main")
        self.assertEqual(git(self.wt("c"), "diff", "--numstat", "origin/main...HEAD").split("\n"), ["1\t1\tlib/a.dart", "1\t0\tlib/c.dart"])
        self.assertEqual(self.ops("base-check", "c"), "clean")
        self.assertEqual(self.needed("c"), ["review"])  # also now that the stack is gone
        self.assertEqual(self.ops("stack-sync", "c"), "no stack")

    def test_two_awaited_missions_that_merge_one_after_the_other(self):
        self.proved("a")
        self.proved("b")
        self.built("c", "a", "b")
        self.merge("a")
        self.ops("stack-sync", "c")
        self.assertEqual(self.own("c"), ["lib/c.dart"])
        self.assertIn("stack", self.load("c"))
        self.merge("b", squash=True)
        self.ops("stack-sync", "c")
        self.assertNotIn("stack", self.load("c"))
        self.assertEqual(self.own("c"), ["lib/c.dart"])

    def test_a_chain_of_three(self):
        self.proved("a")
        self.proved("b", "a")
        self.assertEqual(self.own("b"), ["lib/b.dart"])
        self.built("c", "b")
        self.merge("a", squash=True)
        self.ops("stack-sync", "b")
        self.assertEqual(self.own("b"), ["lib/b.dart"])
        b = self.load("b")
        b["stages"]["review"]["passed_head"] = git(self.wt("b"), "rev-parse", "HEAD")  # only the review ran again
        self.change("b", stages=b["stages"])
        self.ops("stack-sync", "c")
        self.assertEqual(self.load("c")["stack"]["on"]["b"], git(self.wt("b"), "rev-parse", "HEAD"))
        self.assertEqual(self.own("c"), ["lib/c.dart"])
        self.merge("b", squash=True)
        self.ops("stack-sync", "c")
        self.assertNotIn("stack", self.load("c"))
        self.assertEqual(self.own("c"), ["lib/c.dart"])

    def test_a_conflict_in_the_child_changes_nothing_and_a_plain_merge_solves_it(self):
        self.proved("a")
        self.built("c", "a")
        self.commit(self.wt("c"), "lib/a.dart", "a 1\na 2 of c\na 3\n")
        self.commit(self.wt("a"), "lib/a.dart", "a 1\na 2 of a\na 3\n")
        self.prove("a")
        self.merge("a", squash=True)
        head = git(self.wt("c"), "rev-parse", "HEAD")
        self.assertEqual(self.ops("stack-sync", "c", code=5), "conflict with stack/c in 1 file(s): lib/a.dart")
        self.assertEqual((git(self.wt("c"), "rev-parse", "HEAD"), git(self.wt("c"), "status", "--porcelain")), (head, ""))
        self.assertEqual(self.own("c"), ["lib/a.dart", "lib/c.dart"])
        self.commit(self.repo, "lib/later.dart", "x\n")  # the base moves while the builder works
        git(self.repo, "pull", "-q", "--no-rebase", "--no-edit", "origin", "main")
        git(self.repo, "push", "-q", "origin", "main")
        self.assertNotEqual(git(self.wt("c"), "merge", "-q", "stack/c", check=False).returncode, 0)
        self.commit(self.wt("c"), "lib/a.dart", "a 1\na 2 of both\na 3\n", "merge stack/c")
        self.ops("stack-sync", "c")
        self.assertNotIn("stack", self.load("c"))
        self.assertEqual(self.own("c"), ["lib/a.dart", "lib/c.dart"])

    def test_awaited_missions_that_conflict_later(self):
        self.proved("a")
        self.proved("b")
        self.built("c", "a", "b")
        self.commit(self.wt("b"), "lib/a.dart", "of b\n")
        self.prove("b")
        self.commit(self.wt("a"), "lib/a2.dart", "new\n")
        self.prove("a")
        self.assertIn("b", self.ops("stack-sync", "c", code=6))
        self.assertTrue(os.path.exists(os.path.join(self.wt("c"), "lib/a2.dart")))  # the other one came in
        self.assertEqual(self.own("c"), ["lib/c.dart"])

    def test_refusals(self):
        self.proved("a")
        self.built("c", "a")
        self.change("c", dispatches=["ctx_1", "ctx_2"], settled=["ctx_1"])
        self.assertIn("ctx_2", self.ops("stack-sync", "c", code=4))
        self.change("c", settled=["ctx_1", "ctx_2"])
        self.write(os.path.join(self.wt("c"), "left.txt"), "x")
        self.ops("stack-sync", "c", code=3)
        os.remove(os.path.join(self.wt("c"), "left.txt"))
        git(self.wt("c"), "checkout", "-q", "--detach")
        self.ops("stack-sync", "c", code=3)
        git(self.wt("c"), "checkout", "-q", "feature/c")
        self.change("a", merged=True, merge_sha=git(self.wt("a"), "rev-parse", "HEAD"))
        self.ops("stack-sync", "c", code=3)  # not in the base: the bridge would throw its work away
        self.assertEqual(self.own("c"), ["lib/c.dart"])
        for change, word in (({"merged": False, "stage": "aborted"}, "aborted"), ({"stage": "ready", "pr_closed": True}, "pr-closed")):
            self.change("a", **change)
            self.assertEqual(self.ops("stack-sync", "c", code=7), f"closed: a {word}")

    def test_a_worker_whose_lane_ended_does_not_block(self):
        self.proved("a")
        self.built("c", "a")
        self.change("c", dispatches=["ctx_dead"])
        self.run_script("state.py", "lane", "app", "c", "start", "--dispatch", "ctx_dead", "--role", "implementer", "--name", "task 1")
        self.ops("stack-sync", "c", code=4)
        self.run_script("state.py", "lane", "app", "c", "end", "--dispatch", "ctx_dead", "--outcome", "failed")
        self.ops("stack-sync", "c")

    def test_a_mark_that_the_state_does_not_know_goes_away(self):
        self.proved("a")
        self.built("c", "a")
        old = self.load("c")
        self.merge("a")
        self.ops("stack-sync", "c")
        import stack
        stack.bind(old)  # another command read the state before the stack was left
        self.assertEqual(quality_gates.base_ref(self.wt("c"), "main"), "stack/c")
        self.ops("base-check", "c")
        self.assertEqual((quality_gates.base_ref(self.wt("c"), "main"), self.ref("stack/c")), ("origin/main", ""))

    def test_an_ignored_local_file_is_not_overwritten(self):
        self.proved("a")
        self.commit(self.wt("a"), ".gitignore", "local.cfg\n")
        self.prove("a")
        self.built("c", "a")
        self.write(os.path.join(self.wt("c"), "local.cfg"), "mine")
        self.write(os.path.join(self.wt("a"), "local.cfg"), "of a")
        git(self.wt("a"), "add", "-f", "local.cfg")
        git(self.wt("a"), "commit", "-q", "-m", "feat: cfg")
        self.prove("a")
        self.assertIn("local.cfg", self.run_script("mission_ops.py", "stack-sync", "app", "c").stderr)
        self.assertEqual(self.text("c", "local.cfg"), "mine")
        os.remove(os.path.join(self.wt("c"), "local.cfg"))
        self.ops("stack-sync", "c")
        self.assertEqual(self.text("c", "local.cfg"), "of a")

    def test_a_lost_branch_comes_back_and_stacked_lists_the_children(self):
        self.proved("a")
        self.built("c", "a")
        self.child("d", "a")
        self.write(os.path.join(self.root, "epics", "app", "e1.json"), json.dumps(
            {"id": "e1", "repo_slug": "app", "status": "building", "children": ["a", "c", "d"], "events": []}))
        self.assertEqual(self.run_script("state.py", "epic", "stacked", "app", "e1").stdout, "c\n")
        head = self.ref("stack/c")
        git(self.repo, "branch", "-D", "stack/c")
        self.ops("base-check", "c")
        self.assertEqual(self.ref("stack/c"), head)


class PullRequestTest(StackCase):
    """The pull request of a child, and no risk gate card before the awaited missions are merged."""

    def setUp(self):
        super().setUp()
        self.proved("a")
        self.child("c", "a")
        self.worktree("c", self.ops("stack-start", "c"))
        files = os.path.join(self.root, "files", "app", "c")
        self.write(os.path.join(files, "pr-title.txt"), "feat: c\n")
        self.write(os.path.join(files, "pr-body-rest.md"), "body\n")

    def gh(self):
        with open(self.gh_log) as f:
            return f.read()

    def number(self):
        m = self.load("c")
        m["stages"]["pr"] = {"number": 9}
        self.change("c", stages=m["stages"])

    def test_create_is_a_draft_against_the_one_open_mission(self):
        self.ops("pr-create", "c")
        self.assertIn("--base feature/a ", self.gh())
        self.assertIn("--draft", self.gh())

    def test_without_a_stack_create_is_the_call_of_today(self):
        m = self.load("c")
        m.pop("stack")
        self.write(self.path("c"), json.dumps(m))
        d = os.path.join(self.root, "files", "app", "c")
        self.ops("pr-create", "c")
        self.assertEqual(self.gh(), f"pr create --repo o/r --base main --head feature/c --title feat: c --body-file {d}/pr-body-rest.md\n")

    def test_two_open_missions_and_a_chain(self):
        self.proved("b")
        self.child("two", "a", "b")
        self.ops("stack-start", "two")
        self.proved("on_a", "a")
        self.child("chain", "a", "on_a")
        self.ops("stack-start", "chain")
        import stack
        old, stack.state.ROOT = stack.state.ROOT, self.root
        try:
            self.assertEqual(stack.pr_target("app", self.load("two")), "main")
            self.assertEqual(stack.pr_target("app", self.load("chain")), "feature/on_a")  # it holds the other one
        finally:
            stack.state.ROOT = old

    def test_the_pull_request_goes_to_the_base_after_the_merge(self):
        self.assertEqual(self.ops("stack-pr", "c"), "no pull request yet")
        self.number()
        self.change("a", merged=True, stage="merged")
        self.change("c", dispatches=["ctx_1"])  # also while a worker of the child runs
        self.assertEqual(self.ops("stack-pr", "c"), "PR 9 is against main")
        self.assertIn("pr edit 9 --repo o/r --base main\n", self.gh())
        self.ops("stack-pr", "c", "--ready", code=3)
        self.assertNotIn("pr ready", self.gh())

    def test_ready_needs_every_gate_and_a_pushed_head(self):
        self.commit(self.wt("c"), "lib/c.dart", "c\n")
        self.prove("c")
        self.number()
        self.merge("a", squash=True)
        self.prove("c")
        self.ops("stack-sync", "c")
        push = lambda: git(self.wt("c"), "push", "-q", "origin", "feature/c")
        push()
        self.ops("stack-pr", "c", "--ready", code=3)  # the review did not see the merge of the base
        self.assertNotIn("pr ready", self.gh() if os.path.exists(self.gh_log) else "")
        self.prove("c")
        self.commit(self.wt("c"), "docs/x.md", "x\n")  # no gate runs again for this, but it is not pushed
        self.ops("stack-pr", "c", "--ready", code=3)
        push()
        self.ops("stack-pr", "c", "--ready")
        self.assertIn("pr ready 9 --repo o/r\n", self.gh())

    def test_a_base_that_did_not_change_is_an_error(self):
        self.number()
        self.write(os.path.join(self.t, "bin", "gh"), "#!/bin/sh\necho '{\"baseRefName\": \"other\"}'\n")
        self.ops("stack-pr", "c", code=3)

    def test_no_risk_gate_card_while_a_stack_exists(self):
        card = lambda station: self.run_script("state.py", "escalate", "app", "c", "--station", station, "--question", "q", "--option", "x").returncode
        self.assertEqual(card("risk_gate"), 3)
        self.assertEqual(card("review"), 0)
        m = self.load("c")
        m.pop("stack")
        self.write(self.path("c"), json.dumps(m))
        self.assertEqual(card("risk_gate"), 0)


class RestartTest(StackCase):
    """An awaited mission is aborted or closed: start again from the base, or stop."""

    def setUp(self):
        super().setUp()
        self.proved("a")
        self.proved("b")
        self.child("c", "a", "b")
        self.worktree("c", self.ops("stack-start", "c"))
        for name in ("spec", "plan"):
            self.commit(self.wt("c"), f"docs/{name}.md", f"{name}\n", f"docs: {name}")
        self.commit(self.wt("c"), "lib/c.dart", "c\n")
        self.prove("c")
        m = self.load("c")
        m["stages"].update(spec={"path": os.path.join(self.wt("c"), "docs/spec.md")}, plan={"path": os.path.join(self.wt("c"), "docs/plan.md")})
        m["stages"]["build"] = {"status": "done", "done": 3}
        self.change("c", stages=m["stages"])

    def test_start_again_keeps_the_spec_and_the_plan_and_the_other_mission(self):
        self.change("a", stage="aborted")
        head = git(self.wt("c"), "rev-parse", "HEAD")
        self.assertEqual(self.ops("stack-restart", "c"), "stack/c")
        self.assertEqual(self.own("c"), ["docs/plan.md", "docs/spec.md"])
        have = lambda x: os.path.exists(os.path.join(self.wt("c"), x))
        self.assertEqual((have("lib/a.dart"), have("lib/b.dart"), have("lib/c.dart")), (False, True, False))
        self.assertEqual(git(self.wt("c"), "merge-base", head, "HEAD"), head)  # no history is rewritten: no force push
        m = self.load("c")
        self.assertEqual((m["waits_for"], list(m["stack"]["on"]), m["stages"]["build"]["done"]), (["b"], ["b"], 0))
        self.assertEqual((m["stage"], m["stages"]["recheck"]["status"]), ("recheck", "pending"))  # not the hold: E5 comes next
        self.assertEqual(len(self.needed("c")), 5)
        self.commit(self.wt("c"), "lib/c.dart", "c again\n")
        self.merge("b", squash=True)
        self.ops("stack-sync", "c")
        self.assertEqual(self.own("c"), ["docs/plan.md", "docs/spec.md", "lib/c.dart"])

    def test_start_again_from_the_base_alone(self):
        self.change("a", stage="aborted")
        self.change("b", stage="ready", pr_closed=True)
        self.assertEqual(self.ops("stack-restart", "c"), "origin/main")
        self.assertEqual(self.own("c"), ["docs/plan.md", "docs/spec.md"])
        self.assertEqual((self.ref("stack/c"), self.load("c")["waits_for"], "stack" in self.load("c")), ("", [], False))

    def test_a_stop_in_the_middle_of_a_restart(self):
        self.change("a", stage="aborted")
        before = self.load("c")
        self.ops("stack-restart", "c")
        after = self.load("c")
        self.assertEqual([after["stages"][x]["status"] for x in ("build", "ui_review", "handoff")], ["pending"] * 3)
        # the last write never came: waits_for and the stack are old, but what the gates saw is gone before the code is
        for stage in ("review", "pr", "precheck", "ui_review", "handoff"):
            self.assertFalse(after["stages"][stage].get("passed_head"))
        import stack
        old, stack.state.ROOT = stack.state.ROOT, self.root
        real, stack.git = stack.git, None
        def stop_at_merge(where, *args, **kw):
            if args[0] == "merge":
                raise KeyboardInterrupt
            return real(where, *args, **kw)
        stack.git = stop_at_merge
        try:
            self.write(self.path("c"), json.dumps(before))
            self.prove("c")
            with self.assertRaises(KeyboardInterrupt):
                stack.restart("app", "c", self.load("c"))
            stack.git = real
            self.assertEqual(stack.proved("app", self.load("c")), "")
        finally:
            stack.git, stack.state.ROOT = real, old
        self.assertEqual(self.ops("stack-restart", "c"), "stack/c")
        self.assertEqual(self.load("c")["waits_for"], ["b"])

    def reopened(self, squash=False):
        """a was closed, c started again without it, and then a is merged after all."""
        self.change("a", pr_closed=True)
        self.ops("stack-restart", "c")
        self.commit(self.wt("c"), "lib/c.dart", "c again\n")
        self.prove("c")
        self.change("a", pr_closed=False)
        self.merge("a", squash=squash)

    def bring_back(self, *paths):
        git(self.wt("c"), "checkout", "origin/main", "--", *paths)
        git(self.wt("c"), "commit", "-q", "-m", "fix: bring the files of the merged mission back")

    def test_a_merged_mission_is_never_removed(self):
        self.change("b", stage="aborted")
        self.reopened()
        for name in ("base-check", "stack-sync"):
            line = self.ops(name, "c", code=5)
            self.assertTrue("a is merged" in line and "lib/a.dart" in line, line)
        git(self.wt("c"), "merge", "-q", "--no-edit", "origin/main")  # git sees no conflict, and the file is still gone
        self.assertIn("lib/a.dart", self.own("c"))
        self.ops("base-check", "c", code=5)
        self.bring_back("lib/a.dart")
        self.assertEqual(self.ops("base-check", "c"), "clean")
        self.assertEqual(self.own("c"), ["docs/plan.md", "docs/spec.md", "lib/c.dart"])
        self.assertNotIn("a", self.load("c").get("dropped") or {})
        self.merge("c")
        self.assertIn("lib/a.dart", git(self.origin, "ls-tree", "-r", "--name-only", "main"))

    def test_a_squash_merge_of_the_dropped_mission_comes_in(self):
        self.change("b", stage="aborted")
        self.reopened(squash=True)
        self.assertEqual(self.ops("base-check", "c"), "clean")
        git(self.wt("c"), "merge", "-q", "--no-edit", "origin/main")
        self.assertTrue(os.path.exists(os.path.join(self.wt("c"), "lib/a.dart")))
        self.assertEqual(self.own("c"), ["docs/plan.md", "docs/spec.md", "lib/c.dart"])

    def test_a_merged_mission_is_not_removed_when_the_stack_is_left(self):
        for squash in (False, True):
            with self.subTest(squash=squash):
                if squash:
                    self.tearDown()
                    self.setUp()
                self.reopened(squash=squash)
                self.ops("stack-sync", "c")  # b is still open: the base does not come in yet
                self.merge("b", squash=True)
                if not squash:
                    self.assertIn("a is merged", self.ops("stack-sync", "c", code=5))
                    git(self.wt("c"), "merge", "-q", "--no-edit", "stack/c")
                    self.ops("stack-sync", "c", code=5)
                    self.bring_back("lib/a.dart")
                self.ops("stack-sync", "c")
                self.assertNotIn("stack", self.load("c"))
                self.assertEqual(self.own("c"), ["docs/plan.md", "docs/spec.md", "lib/c.dart"])

    def test_a_lost_line_in_a_file_that_the_child_changed_too(self):
        self.change("b", stage="aborted")
        self.commit(self.wt("a"), "lib/base.dart", "1 of a\n2\n3\n")
        self.prove("a")
        self.ops("stack-sync", "c", code=7)
        self.change("b", stage="ready")
        self.ops("stack-sync", "c")
        self.change("b", stage="aborted")
        self.change("a", pr_closed=True)
        self.ops("stack-restart", "c")
        self.commit(self.wt("c"), "lib/base.dart", "1\n2\n3 of c\n")
        self.change("a", pr_closed=False)
        self.merge("a")
        self.assertIn("lib/base.dart", self.ops("base-check", "c", code=5))
        git(self.wt("c"), "merge", "-q", "--no-edit", "origin/main")
        self.bring_back("lib/a.dart")
        self.assertIn("lib/base.dart", self.ops("base-check", "c", code=5))
        self.commit(self.wt("c"), "lib/base.dart", "1 of a\n2\n3 of c\n")
        self.assertEqual(self.ops("base-check", "c"), "clean")

    def test_restart_waits_and_refuses(self):
        self.ops("stack-restart", "c", code=3)  # nothing is closed
        self.change("a", stage="aborted")
        self.change("b", stage="build")
        self.ops("stack-restart", "c", code=4)
        self.change("b", stage="ready")
        self.write(os.path.join(self.wt("c"), "left.txt"), "x")
        self.ops("stack-restart", "c", code=3)
        self.assertIn("lib/c.dart", self.own("c"))

    def test_drop_deletes_only_the_stack(self):
        self.change("c", stage="aborted")
        self.ops("stack-drop", "c")
        self.assertEqual((self.ref("stack/c"), "stack" in self.load("c")), ("", False))
        self.assertTrue(self.ref("feature/c") and self.ref("feature/a") and os.path.isdir(self.wt("c")))
        self.assertEqual(self.ops("stack-drop", "c"), "no stack")


if __name__ == "__main__":
    unittest.main()
