"""Tests for check_worktree.py. Run from the repo root: python3 -I scripts/check_worktree_test.py -v"""
import os, sys, unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import check_worktree as cw  # noqa: E402
from mission_ops_test import OpsCase, git  # noqa: E402


class CheckWorktreeTest(OpsCase):
    def setUp(self):
        super().setUp()
        self.path = os.path.join(os.path.dirname(self.wt), "m1-check-1")
        self.write(os.path.join(self.wt, ".gitignore"), "*.env\nbuild/\n")
        self.write(os.path.join(self.wt, "app/a.txt"), "a\n")
        git("-C", self.wt, "add", "-A")
        git("-C", self.wt, "commit", "-q", "-m", "x")
        self.write(os.path.join(self.wt, "app/dev.env"), "S=1\n")
        self.write(os.path.join(self.wt, "build/big.bin"), "b")
        self.write(os.path.join(self.wt, "note.txt"), "not ignored, not committed")

    def make(self, copy=(), commit="HEAD"):
        return cw.make(self.repo, self.wt, self.path, git("-C", self.wt, "rev-parse", commit).stdout.strip(), copy)

    def test_copies_the_ignored_files_of_the_list_and_nothing_else(self):
        path, warnings = self.make(["**/*.env", "note.txt", "app/a.txt"])
        self.assertEqual(path, self.path)
        self.assertEqual(self.read(os.path.join(path, "app/dev.env")), "S=1\n")
        self.assertFalse(os.path.exists(os.path.join(path, "build")) or os.path.exists(os.path.join(path, "note.txt")))
        self.assertEqual(len(warnings), 2)  # one is not ignored, one is in git already
        self.assertEqual(git("-C", path, "status", "--porcelain").stdout, "")

    def test_a_link_in_the_way_does_not_lead_the_copy_out(self):
        out = os.path.join(self.home, "outside")
        os.makedirs(out)
        path, _ = self.make()
        os.rename(os.path.join(path, "app"), os.path.join(self.home, "app"))
        os.symlink(out, os.path.join(path, "app"))
        self.assertTrue(cw.copy_ignored(self.wt, path, ["app/dev.env"]))
        self.assertEqual(os.listdir(out), [])

    def status(self):
        return git("-C", self.path, "status", "--porcelain", "--untracked-files=all").stdout

    def test_a_file_that_only_the_source_ignores_is_never_copied(self):
        self.write(os.path.join(self.wt, "env/.gitignore"), "*\n")  # it ignores itself: git status of the source is clean
        self.write(os.path.join(self.wt, "env/dev.json"), "token\n")
        self.assertNotIn("env/", git("-C", self.wt, "status", "--porcelain").stdout)
        path, warnings = self.make(["env/*.json", "env/.gitignore"])
        self.assertFalse(os.path.exists(os.path.join(path, "env")))
        self.assertEqual((self.status(), len(warnings)), ("", 2))
        self.assertIn("env/dev.json", warnings[0])
        self.assertNotIn("token", " ".join(warnings))

    def test_a_copied_ignore_file_can_not_uncover_another_copy(self):
        self.write(os.path.join(self.wt, ".gitignore"), "*.env\nbuild/\n/env/.gitignore\n")
        git("-C", self.wt, "commit", "-q", "-am", "ignore an ignore file")
        self.write(os.path.join(self.wt, "env/a.env"), "S\n")
        self.write(os.path.join(self.wt, "env/.gitignore"), "!never.env\n")
        self.make(["env/*", "env/.gitignore"])
        self.write(os.path.join(self.wt, "env/never.env"), "S\n")
        cw.copy_ignored(self.wt, self.path, ["env/*", "env/.gitignore"])
        self.assertEqual(self.status(), "")

    def test_a_link_that_leads_outside_and_a_folder_are_left_out(self):
        self.write(os.path.join(self.home, "real.env"), "S\n")
        os.symlink(os.path.join(self.home, "real.env"), os.path.join(self.wt, "out.env"))
        os.symlink(os.path.join(self.wt, "app/dev.env"), os.path.join(self.wt, "back.env"))  # to the mission's own worktree
        os.symlink("app/dev.env", os.path.join(self.wt, "in.env"))
        nested = os.path.join(self.wt, "build/nested")
        git("init", "-q", nested)
        path, warnings = self.make(["*.env", "app/dev.env", "build/nested", "build/*"])
        self.assertEqual(sorted(n for n in os.listdir(path) if n.endswith(".env")), ["in.env"])
        self.assertEqual(self.read(os.path.join(path, "in.env")), "S=1\n")
        self.assertFalse(os.path.exists(os.path.join(path, "build/nested")))
        for name in ("out.env", "back.env", "build/nested"):
            self.assertIn(name, " ".join(warnings))

    def test_copies_of_an_earlier_use_go_first(self):
        path, _ = self.make(["app/dev.env"])
        self.write(os.path.join(path, "build/cache"), "x")  # made by a build: it stays
        self.make([])
        self.assertEqual((os.path.exists(os.path.join(path, "app/dev.env")), os.path.exists(os.path.join(path, "build/cache"))), (False, True))

    def test_use_again_moves_a_clean_one_and_refuses_the_rest(self):
        self.make(commit="HEAD~1")
        self.make()
        self.assertTrue(os.path.exists(os.path.join(self.path, "app/a.txt")))
        self.write(os.path.join(self.path, "app/a.txt"), "changed")
        with self.assertRaises(cw.NotClean):
            self.make()
        self.assertEqual(self.read(os.path.join(self.path, "app/a.txt")), "changed")

    def test_a_branch_a_commit_and_a_worktree_of_somebody_else_stay(self):
        self.make()
        git("-C", self.path, "switch", "-q", "-c", "work")
        self.assertEqual(cw.remove(self.repo, self.path), "on a branch")
        git("-C", self.path, "checkout", "-q", "--detach", "HEAD~1")
        self.assertEqual(cw.remove(self.repo, self.path), "on a commit of its own")
        with self.assertRaises(cw.NotClean):
            self.make()
        git("-C", self.path, "checkout", "-q", "--detach", "work")  # back where make() put it
        self.assertEqual(cw.remove(self.repo, self.path), "")
        git("-C", self.repo, "worktree", "add", "-q", "--detach", self.path, "main")
        self.assertEqual(cw.remove(self.repo, self.path), "not made by this script")

    def test_a_folder_that_is_no_worktree_is_left_alone(self):
        self.write(os.path.join(self.path, "x"), "x")
        with self.assertRaises(cw.NotClean):
            self.make()
        self.assertTrue(cw.remove(self.repo, self.path))  # why it stays
        self.assertTrue(os.path.exists(os.path.join(self.path, "x")))

    def test_remove_without_force(self):
        self.make(["**/*.env"])
        self.write(os.path.join(self.path, "new.txt"), "x")
        self.assertTrue(cw.remove(self.repo, self.path))  # why it stays
        os.remove(os.path.join(self.path, "new.txt"))
        self.assertEqual(cw.remove(self.repo, self.path), "")
        self.assertFalse(os.path.exists(self.path))
        self.assertEqual(cw.remove(self.repo, self.path), "")  # again: nothing to do

    def test_a_folder_deleted_by_hand_can_be_made_again(self):
        self.make()
        os.rename(self.path, self.path + "-gone")
        self.make()
        self.assertTrue(os.path.exists(os.path.join(self.path, "app/a.txt")))


if __name__ == "__main__":
    unittest.main()
