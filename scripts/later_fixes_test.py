"""Tests for later_fixes.py. Run from the repo root: python3 -I scripts/later_fixes_test.py -v

Each test builds a temp git repo with fixed commit dates and runs mission_ops.py later-fixes with a temp PIPELINE_HOME.
"""
import concurrent.futures, datetime, json, os, subprocess, sys, tempfile, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
OPS = os.path.join(HERE, "mission_ops.py")
DAY = 86400
NOW = int(datetime.datetime.now().timestamp())
START = NOW - 60 * DAY  # day 0 of every test; a 14-day window from here has passed


def iso(ts):
    return datetime.datetime.fromtimestamp(ts, datetime.timezone.utc).isoformat()


class Case(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.t = os.path.realpath(self._tmp.name)
        self.root = os.path.join(self.t, "state")
        os.makedirs(self.root)
        self.out = os.path.join(self.root, "later-fixes.json")
        self.repo = self.new_repo("repo")

    def tearDown(self):
        self._tmp.cleanup()

    # ---- git ----
    def git(self, *args, day=0, repo=None):
        date = f"{START + int(day * DAY)} +0000"
        r = subprocess.run(["git", "-C", repo or self.repo, *args], capture_output=True, text=True,
                           env={**os.environ, "GIT_AUTHOR_DATE": date, "GIT_COMMITTER_DATE": date})
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        return r.stdout.strip()

    def new_repo(self, name):
        repo, origin = os.path.join(self.t, name), os.path.join(self.t, name + ".git")
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", origin], check=True)
        subprocess.run(["git", "init", "-q", "-b", "main", repo], check=True)
        for k, v in (("user.email", "t@t"), ("user.name", "t"), ("commit.gpgsign", "false")):
            self.git("config", k, v, repo=repo)
        self.git("remote", "add", "origin", origin, repo=repo)
        self.commit("lib/a.dart", "old one\nold two\nold three\n", "init", day=-1, repo=repo)
        return repo

    def commit(self, path, text, msg, day=0, repo=None):
        repo = repo or self.repo
        full = os.path.join(repo, path)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "w") as f:
            f.write(text)
        self.git("add", "-A", repo=repo)
        self.git("commit", "-q", "-m", msg, day=day, repo=repo)
        return self.git("rev-parse", "HEAD", repo=repo)

    def merge(self, branch, day=0, repo=None):
        self.git("checkout", "-q", "main", repo=repo)
        self.git("merge", "-q", "--no-ff", "-m", f"Merge {branch}", branch, day=day, repo=repo)
        return self.git("rev-parse", "HEAD", repo=repo)

    def branch(self, name, start="main", repo=None):
        self.git("checkout", "-q", "-b", name, start, repo=repo)

    def push(self, repo=None):
        self.git("push", "-q", "origin", "main", repo=repo)

    # ---- state ----
    def line(self, mid, sha, day=0, repo=None, mission_file=True, base="main"):
        p = os.path.join(self.root, "app", f"{mid}.json")
        if mission_file:
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p, "w") as f:
                json.dump({"id": mid, "repo": repo or self.repo, "base_branch": base}, f)
        row = {"kind": "line", "id": f"L-{mid}", "at": iso(START), "mission": {"repo_slug": "app", "id": mid},
               "merged_at": iso(START + int(day * DAY)), "merge_sha": sha, "trace": {"mission_file": p}}
        with open(os.path.join(self.root, "metrics.jsonl"), "a") as f:
            f.write(json.dumps(row) + "\n")

    def ops(self, *args):
        return subprocess.run([sys.executable, "-I", OPS, "later-fixes", *args], capture_output=True, text=True,
                              env={**os.environ, "PIPELINE_HOME": self.root})

    def run_ok(self, *args):
        r = self.ops(*args)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    def doc(self):
        with open(self.out) as f:
            return json.load(f)

    def entry(self, mid="m1"):
        return self.doc()["lines"][f"L-{mid}"]

    def shas(self, mid="m1"):
        return [f["sha"] for f in self.entry(mid)["fixes"]]

    def mission(self, text="old one\nnew alpha line of the mission\nnew beta line of the mission\nold three\n", path="lib/a.dart",
                mid="m1", day=0):
        """A mission branch with one commit, merged with a merge commit. Returns the merge sha."""
        self.branch(f"feature/{mid}")
        self.commit(path, text, f"feat: {mid}", day=day)
        sha = self.merge(f"feature/{mid}", day=day)
        self.line(mid, sha, day=day)
        return sha


ALPHA_FIXED = "old one\nnew alpha line repaired\nnew beta line of the mission\nold three\n"


class RuleTest(Case):
    def test_merge_commit_with_an_outside_fix(self):
        self.mission()
        fix = self.commit("lib/a.dart", ALPHA_FIXED, "fix: alpha", day=3)
        self.push()
        out = self.run_ok()
        self.assertEqual((out["complete"], out["with_later_fix"], out["open"], out["unreadable"]), (1, 1, 0, 0))
        e = self.entry()
        self.assertTrue(e["complete"])
        self.assertIsNone(e["error"])
        [f] = e["fixes"]
        self.assertEqual((f["sha"], f["title"], f["lines"], f["mission"]), (fix, "fix: alpha", 1, None))

    def test_squash_merge(self):
        sha = self.commit("lib/a.dart", "old one\nnew alpha line of the mission\nold three\n", "feat: m1 (#1)")
        self.line("m1", sha)
        fix = self.commit("lib/a.dart", "old one\nold three\n", "hotfix: remove alpha", day=2)
        self.push()
        self.run_ok()
        self.assertEqual(self.shas(), [fix])

    def test_fix_of_older_lines_does_not_count(self):
        self.mission()
        self.commit("lib/a.dart", "old one repaired\nnew alpha line of the mission\nnew beta line of the mission\nold three\n", "fix: x", day=1)
        self.push()
        out = self.run_ok()
        self.assertEqual((out["complete"], out["with_later_fix"], self.shas()), (1, 0, []))

    def test_only_added_lines_do_not_count(self):
        self.mission()
        self.commit("lib/a.dart", "old one\nnew alpha line of the mission\nbrand new line\nnew beta line of the mission\nold three\n", "fix: x", day=1)
        self.push()
        self.run_ok()
        self.assertEqual(self.shas(), [])

    def test_title_words(self):
        import later_fixes
        for title in ("fix: a", "#1 Fix(jobs): a", "hotfix a", "Bugfix a", "a bug in b", "regression in a", 'Revert "feat: a"', "fixes a", "Fixed crash on open", "Fixing the crash", "feat(a-b)!: fixed a",
                      "#AB-12 chore: Fixing a", "#12 fixed a", "[AB-12] fixed a", "AB-12: fixing a"):
            self.assertTrue(later_fixes.is_fix_title(title), title)
        for title in ("feat: a", "prefix the name", "add a suffix", "debug a", "fixture for a", "refactor: a", "affix a", "unfixable a", "feat: marks in fixed places", "#AB-12 feat(x): a fixed row",
                      "chore: stop fixing a"):
            self.assertFalse(later_fixes.is_fix_title(title), title)

    def test_tests_docs_and_generated_files_do_not_count(self):
        self.branch("feature/m1")
        paths = ("test/a_test.dart", "docs/a.md", "lib/a.g.dart")
        for p in paths:
            self.commit(p, "a line of the mission\n", "feat: m1")
        self.line("m1", self.merge("feature/m1"))
        for p in paths:
            self.commit(p, "a repaired line\n", "fix: x", day=1)
        self.push()
        self.run_ok()
        self.assertEqual(self.shas(), [])

    def test_a_fix_that_only_moves_a_line_does_not_count(self):
        self.mission()
        self.commit("lib/a.dart", "old one\nnew beta line of the mission\nold three\n  new alpha line of the mission\n", "fix: order", day=1)
        self.push()
        self.run_ok()
        self.assertEqual(self.shas(), [])

    def test_blame_follows_a_renamed_file(self):
        body = [f"a long line number {i} of the old file" for i in range(12)]
        alpha = "new alpha line of the mission that is long enough"
        self.commit("lib/a.dart", "\n".join(body) + "\n", "feat: base", day=-1)
        self.mission("\n".join([*body, alpha]) + "\n")
        self.git("mv", "lib/a.dart", "lib/sub b.dart")
        self.git("commit", "-q", "-m", "refactor: name", day=2)
        fix = self.commit("lib/sub b.dart", "\n".join([*body, "alpha repaired"]) + "\n", "fix: alpha", day=3)
        self.push()
        self.run_ok()
        self.assertEqual(self.shas(), [fix])

    def test_lines_that_look_like_a_diff_header(self):
        self.mission("old one\n-- a/lib/other.dart\nnew beta line of the mission\nold three\n")
        self.commit("lib/a.dart", "old one\nold three\n", "fix: x", day=1)
        self.push()
        self.run_ok()
        self.assertEqual(self.entry()["fixes"][0]["lines"], 2)

    def test_own_commits_do_not_count_and_other_missions_are_named(self):
        self.mission()
        self.branch("feature/m2")
        fix = self.commit("lib/a.dart", ALPHA_FIXED, "fix: m2", day=2)
        self.line("m2", self.merge("feature/m2", day=2), day=2)
        self.push()
        self.run_ok()
        self.assertEqual([(f["sha"], f["mission"]) for f in self.entry("m1")["fixes"]], [(fix, "m2")])
        self.assertEqual(self.shas("m2"), [])

    def test_second_pr_of_the_same_mission_is_not_a_later_fix(self):
        self.mission()
        sha = self.commit("lib/a.dart", ALPHA_FIXED, "fix: rest of m1", day=2)
        self.line("m1", sha, day=2)
        with open(os.path.join(self.root, "metrics.jsonl")) as f:
            rows = [json.loads(x) for x in f]
        rows[1]["id"] = "L-m1b"
        with open(os.path.join(self.root, "metrics.jsonl"), "w") as f:
            f.write("".join(json.dumps(r) + "\n" for r in rows))
        self.push()
        self.run_ok()
        self.assertEqual(self.shas(), [])

    def test_a_fix_in_two_missions_belongs_to_the_first_merged(self):
        self.mission()
        self.branch("feature/m2")
        fix = self.commit("lib/a.dart", ALPHA_FIXED, "fix: m2", day=2)
        self.branch("feature/m3")  # starts from m2, which is not merged yet
        self.commit("lib/c.dart", "c\n", "feat: m3", day=2)
        merge2 = self.merge("feature/m2", day=3)
        self.git("checkout", "-q", "main")
        base = self.git("rev-parse", f"{merge2}^1")
        tree = self.git("merge-tree", "--write-tree", merge2, "feature/m3").split()[0]
        # the first parent of m3's merge is from before m2's merge, so the commits of m3 hold the fix of m2 too
        merge3 = self.git("commit-tree", tree, "-p", base, "-p", "feature/m3", "-m", "Merge m3", day=4)
        self.git("merge", "-q", "--no-ff", "-m", "Merge m3 in", merge3, day=4)
        self.line("m3", merge3, day=4)
        self.line("m2", merge2, day=3)
        self.push()
        self.run_ok()
        self.assertEqual([(f["sha"], f["mission"]) for f in self.entry("m1")["fixes"]], [(fix, "m2")])


class LineRuleTest(Case):
    """The points of the review: whose line it is, and which changes say something."""

    def lines_after(self, before, after, path="lib/a.dart", extra=None):
        """Later fixes of a mission that wrote `before` when a fix makes it `after` (and writes the files of `extra`)."""
        self.mission(before, path=path)
        for p, text in (extra or {}).items():
            full = os.path.join(self.repo, p)
            os.makedirs(os.path.dirname(full), exist_ok=True)
            with open(full, "w") as f:
                f.write(text)
        self.commit(path, after, "fix: x", day=2)
        self.push()
        self.run_ok()
        return [f["lines"] for f in self.entry()["fixes"]]

    def test_a_copy_of_a_line_belongs_to_the_one_who_copied_it(self):
        line = "a long line of the mission that somebody copies later"
        self.mission(f"old one\n{line}\nold two\nold three\n")
        self.commit("lib/a.dart", f"old one\n{line}\nold two\nold three\n{line}\n", "feat: copy", day=1)
        self.commit("lib/a.dart", f"old one\n{line}\nold two\nold three\nrepaired copy\n", "fix: copy", day=2)
        self.push()
        self.run_ok()
        self.assertEqual(self.shas(), [])

    def test_a_line_that_moves_into_a_test_is_deleted(self):
        self.assertEqual(self.lines_after("keep\nexpect the alpha text\n", "keep\n", extra={"test/a_test.dart": "expect the alpha text\n"}), [1])

    def test_a_line_that_moves_into_another_product_file_only_moved(self):
        self.assertEqual(self.lines_after("keep\nthe alpha text\n", "keep\n", extra={"lib/b.dart": "the alpha text\n"}), [])

    def test_comment_lines_do_not_count(self):
        self.assertEqual(self.lines_after("/// a doc line that is too long\n// note\n/* block\n * body\n */\ncode();\n", "/// a doc line\n// other\ncode();\n"), [])

    def test_a_change_of_code_and_comment_counts_the_code(self):
        self.assertEqual(self.lines_after("// note\ncode();\n", "// other\nother();\n"), [1])

    def test_comment_marks_follow_the_language(self):
        import later_fixes
        for path, text in (("a.py", "# note"), ("a.ts", "// note"), ("a.less", "// note"), ("a.css", "/* note"), ("a.html", "<!-- note -->")):
            self.assertTrue(later_fixes.is_comment(path, text), path)
        for path, text in (("a.ts", "#private = 1"), ("a.py", "// 2"), ("a.css", "* { margin: 0 }"), ("a.ts", "*count += 1"), ("a.html", "<b>#1</b>")):
            self.assertFalse(later_fixes.is_comment(path, text), path)

    def test_less_and_html_are_product_files(self):
        import later_fixes
        for p in ("src/a.less", "src/app/a.component.html", "a.css", "a.scss", "lib/a.dart"):
            self.assertTrue(later_fixes.is_product(p), p)
        for p in ("docs/plan.html", "test/a.html", "e2e/tests/a.less", "README.md"):
            self.assertFalse(later_fixes.is_product(p), p)
        self.assertEqual(self.lines_after("<p>alpha</p>\n", "<p>beta</p>\n", path="web/a.html"), [1])

    def test_a_textconv_driver_that_fails_does_not_matter(self):
        self.commit(".gitattributes", "*.dart diff=broken\n", "chore: attributes", day=-1)
        self.git("config", "diff.broken.textconv", "false")
        self.assertEqual(self.lines_after("old one\nalpha\n", "old one\nbeta\n"), [1])


class WindowTest(Case):
    def test_a_fix_after_the_window_does_not_count(self):
        self.mission()
        self.commit("lib/a.dart", ALPHA_FIXED, "fix: late", day=15)
        self.push()
        self.run_ok()
        self.assertEqual((self.shas(), self.entry()["complete"]), ([], True))
        self.run_ok("--days", "20")  # another window: a complete line is read again
        self.assertEqual((len(self.shas()), self.entry()["days"]), (1, 20))

    def test_a_fix_counts_on_the_day_it_lands(self):
        self.mission()
        self.branch("late")
        self.commit("lib/a.dart", ALPHA_FIXED, "fix: written early, lands late", day=13)
        self.merge("late", day=16)
        self.push()
        self.run_ok()
        self.assertEqual(self.shas(), [])

    def test_open_window(self):
        self.mission(day=55)
        fix = self.commit("lib/a.dart", ALPHA_FIXED, "fix: x", day=56)
        self.push()
        out = self.run_ok()
        self.assertEqual((out["complete"], out["with_later_fix"], out["open"]), (0, 0, 1))
        self.assertEqual((self.shas(), self.entry()["complete"]), ([fix], False))

    def test_an_old_base_never_closes_a_window(self):
        self.mission()
        self.push()
        self.assertEqual(self.run_ok("--no-fetch")["open"], 1)  # the last commit that we see is from day 0
        self.assertEqual(self.run_ok()["complete"], 1)  # fetched: there is nothing newer

    def test_no_fetch_with_a_base_that_is_new_enough(self):
        self.mission()
        self.commit("lib/z.dart", "z\n", "feat: z", day=20)
        self.push()
        self.assertEqual(self.run_ok("--no-fetch")["complete"], 1)

    def test_a_failed_fetch_never_closes_a_window(self):
        self.mission()
        self.push()
        self.git("remote", "set-url", "origin", os.path.join(self.t, "gone.git"))
        self.assertEqual(self.run_ok()["open"], 1)

    def test_a_complete_line_is_not_read_again(self):
        self.mission()
        self.push()
        self.run_ok()
        doc = self.doc()
        doc["lines"]["L-m1"]["fixes"] = [{"sha": "f" * 40, "title": "kept", "at": "", "lines": 1, "mission": None}]
        with open(self.out, "w") as f:
            json.dump(doc, f)
        self.run_ok()
        self.assertEqual(self.shas(), ["f" * 40])


class IntegrationBranchTest(Case):
    """A mission merged into `integ`; the default branch (origin/HEAD) is main."""

    def setUp(self):
        super().setUp()
        self.branch("integ")
        self.branch("feature/m1")
        self.commit("lib/a.dart", "old one\nnew alpha line of the mission\nnew beta line of the mission\nold three\n", "feat: m1")
        self.git("checkout", "-q", "integ")
        self.git("merge", "-q", "--no-ff", "-m", "Merge m1", "feature/m1")
        self.line("m1", self.git("rev-parse", "HEAD"), base="integ")

    def push_all(self):
        self.git("push", "-q", "origin", "main", "integ")
        self.git("remote", "set-head", "origin", "main")

    def test_fix_on_the_default_branch_after_the_integration_branch_reached_it(self):
        self.merge("integ", day=2)
        fix = self.commit("lib/a.dart", ALPHA_FIXED, "fix: alpha", day=4)
        self.push_all()
        self.assertEqual(self.run_ok()["with_later_fix"], 1)
        self.assertEqual(self.shas(), [fix])

    def test_integration_branch_that_is_not_merged_yet(self):
        fix = self.commit("lib/a.dart", ALPHA_FIXED, "fix: alpha", day=4)
        self.git("checkout", "-q", "main")
        self.commit("lib/a.dart", "old one\nold three\n", "fix: something of main", day=5)
        self.push_all()
        self.assertEqual(self.run_ok()["complete"], 1)
        self.assertEqual(self.shas(), [fix])

    def test_a_fix_on_both_branches_counts_once_from_its_first_landing(self):
        fix = self.commit("lib/a.dart", ALPHA_FIXED, "fix: alpha", day=2)
        self.merge("integ", day=16)  # after the window: on main the fix lands too late
        self.push_all()
        self.assertEqual(self.run_ok()["with_later_fix"], 1)
        self.assertEqual([(f["sha"], f["at"]) for f in self.entry()["fixes"]], [(fix, iso(START + 2 * DAY))])

    def test_fix_on_the_integration_branch_that_did_not_reach_the_default_branch_yet(self):
        self.merge("integ", day=2)
        self.git("checkout", "-q", "integ")
        fix = self.commit("lib/a.dart", ALPHA_FIXED, "fix: alpha", day=5)
        self.push_all()
        self.assertEqual((self.run_ok()["complete"], self.shas()), (1, [fix]))

    def test_a_later_run_does_not_lose_a_fix_when_an_older_state_is_merged(self):
        fix = self.commit("lib/a.dart", ALPHA_FIXED, "fix: alpha", day=5)
        self.push_all()
        self.run_ok("--days", "100")
        self.assertEqual(self.shas(), [fix])
        self.merge("integ~1", day=6)
        self.push_all()
        self.run_ok("--days", "100")
        self.assertEqual(self.shas(), [fix])

    def test_a_cherry_pick_to_both_branches_is_one_fix(self):
        self.merge("integ", day=2)
        self.git("checkout", "-q", "integ")
        fix = self.commit("lib/a.dart", ALPHA_FIXED, "fix: alpha", day=3)
        self.git("checkout", "-q", "main")
        self.commit("lib/z.dart", "z\n", "feat: z", day=3)
        self.git("cherry-pick", fix, day=4)
        self.push_all()
        self.run_ok()
        self.assertEqual(self.shas(), [fix])

    def test_deleted_integration_branch_uses_the_commit_time(self):
        fix = self.commit("lib/a.dart", ALPHA_FIXED, "fix: alpha", day=2)
        self.merge("integ", day=20)
        self.push_all()
        self.git("push", "-q", "origin", "--delete", "integ")
        self.assertEqual((self.run_ok()["complete"], self.shas()), (1, [fix]))

    def test_deleted_integration_branch_keeps_the_fixes_of_the_older_entry(self):
        self.merge("integ", day=2)
        self.git("checkout", "-q", "integ")
        fix = self.commit("lib/a.dart", ALPHA_FIXED, "fix: alpha", day=5)
        self.push_all()
        self.run_ok("--days", "100")
        self.git("push", "-q", "origin", "--delete", "integ")
        self.git("update-ref", "-d", "refs/later-fixes/integ")
        self.run_ok("--days", "100")
        self.assertEqual(self.shas(), [fix])

    def test_a_base_that_we_do_not_know_never_closes_a_window(self):
        self.merge("integ", day=2)
        self.commit("lib/z.dart", "z\n", "feat: z", day=20)
        self.push_all()
        self.git("update-ref", "-d", "refs/remotes/origin/integ")
        self.assertEqual(self.run_ok("--no-fetch")["open"], 1)
        self.assertEqual(self.run_ok()["complete"], 1)

    def test_commits_of_the_default_branch_do_not_belong_to_a_mission_that_merged_it_in(self):
        self.git("checkout", "-q", "main")
        self.commit("lib/m.dart", "a line of somebody on main\n", "feat: other", day=1)
        self.git("checkout", "-q", "integ")
        self.branch("feature/m2")
        self.git("merge", "-q", "--no-ff", "-m", "Merge main in", "main", day=2)
        self.commit("lib/n.dart", "a line of the mission\n", "feat: m2", day=2)
        self.git("checkout", "-q", "integ")
        self.git("merge", "-q", "--no-ff", "-m", "Merge m2", "feature/m2", day=3)
        self.line("m2", self.git("rev-parse", "HEAD"), day=3, base="integ")
        self.merge("integ", day=4)
        self.commit("lib/m.dart", "repaired\n", "fix: other", day=5)
        fix = self.commit("lib/n.dart", "repaired\n", "fix: m2", day=6)
        self.push_all()
        self.run_ok()
        self.assertEqual(self.shas("m2"), [fix])

    def test_a_default_branch_that_is_gone_is_left_out_with_one_notice(self):
        self.push_all()
        self.git("push", "-q", "origin", "main:trunk")
        self.git("update-ref", "refs/remotes/origin/old", "main")
        self.git("symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/old")  # origin has no branch "old"
        for days in ("14", "15"):  # each of the two runs reads the line
            self.assertEqual(self.run_ok("--days", days)["complete"], 1)
        with open(os.path.join(self.root, "notices.jsonl")) as f:
            [notice] = [json.loads(x) for x in f]
        self.assertIn("names the branch old", notice["line"])

    def test_a_base_that_is_gone_and_is_the_default_branch_stays_open(self):
        self.git("symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/integ")
        self.git("push", "-q", "origin", "main", "integ")
        self.git("push", "-q", "origin", "--delete", "integ")
        self.git("update-ref", "refs/remotes/origin/integ", "integ")
        self.assertEqual(self.run_ok()["open"], 1)

    def test_a_commit_with_an_old_date_after_the_merge_takes_nothing_from_the_mission(self):
        self.merge("integ", day=2)
        self.commit("lib/z.dart", "z\n", "feat: written on another clock", day=-0.5)
        fix = self.commit("lib/a.dart", ALPHA_FIXED, "fix: alpha", day=4)
        self.push_all()
        self.run_ok()
        self.assertEqual(self.shas(), [fix])

    def test_integration_branch_that_was_deleted_after_its_merge(self):
        self.merge("integ", day=2)
        fix = self.commit("lib/a.dart", ALPHA_FIXED, "fix: alpha", day=4)
        self.push_all()
        self.git("push", "-q", "origin", "--delete", "integ")
        self.assertEqual(self.run_ok()["complete"], 1)
        self.assertEqual(self.shas(), [fix])


class MergeKindTest(Case):
    def test_lines_of_the_merge_commit_itself_belong_to_the_mission(self):
        self.branch("feature/m1")
        self.commit("lib/a.dart", "old one\nfrom the mission\nold three\n", "feat: m1")
        self.git("checkout", "-q", "main")
        self.commit("lib/a.dart", "old one\nfrom main\nold three\n", "feat: main")
        subprocess.run(["git", "-C", self.repo, "merge", "-q", "--no-commit", "feature/m1"], capture_output=True)  # a conflict
        self.line("m1", self.commit("lib/a.dart", "old one\nfrom both sides\nold three\n", "Merge m1", day=1), day=1)
        self.assertEqual(len(self.git("rev-list", "--parents", "-n1", "HEAD").split()), 3)
        fix = self.commit("lib/a.dart", "old one\nrepaired\nold three\n", "fix: x", day=2)
        self.push()
        self.run_ok()
        self.assertEqual(self.shas(), [fix])

    def assertRebase(self):
        out = self.run_ok()
        self.assertEqual((out["complete"], out["unreadable"]), (0, 1))
        self.assertIn("rebase", self.entry()["error"])

    def test_rebase_merge_of_two_commits_made_together(self):
        self.commit("lib/a.dart", "old one\nalpha\n", "feat: one")
        self.line("m1", self.commit("lib/b.dart", "beta\n", "feat: two"))
        self.commit("lib/a.dart", "old one\nrepaired\n", "fix: x", day=2)
        self.push()
        self.assertRebase()

    def test_rebase_merge_keeps_the_author_date(self):
        self.commit("lib/a.dart", "old one\nalpha\n", "feat: one", day=1)
        self.git("commit", "-q", "--amend", "--no-edit", "--date", iso(START), day=1)
        self.line("m1", self.git("rev-parse", "HEAD"), day=1)
        self.push()
        self.assertRebase()

    def test_a_squash_right_after_another_commit_is_no_rebase(self):
        self.commit("lib/b.dart", "b\n", "feat: other (#1)")
        self.line("m1", self.commit("lib/a.dart", "old one\nalpha\n", "feat: m1 (#2)"))
        self.push()
        self.assertEqual(self.run_ok()["complete"], 1)


class FetchTest(Case):
    def test_the_refs_of_the_user_stay_as_they_are(self):
        self.mission()
        self.push()
        old = self.git("rev-parse", "refs/remotes/origin/main")
        fix = self.commit("lib/a.dart", ALPHA_FIXED, "fix: x", day=2)
        self.git("push", "-q", os.path.join(self.t, "repo.git"), "main")  # by path: origin/main does not move
        self.git("tag", "v1")
        self.git("push", "-q", os.path.join(self.t, "repo.git"), "v1")
        self.git("tag", "-d", "v1")
        self.run_ok()
        self.assertEqual(self.shas(), [fix])
        self.assertEqual(self.git("rev-parse", "refs/remotes/origin/main"), old)
        self.assertEqual(self.git("rev-parse", "refs/later-fixes/main"), fix)
        self.assertEqual(self.git("tag"), "")
        self.assertFalse(os.path.exists(os.path.join(self.repo, ".git", "FETCH_HEAD")))

    def test_the_own_ref_of_a_closed_base_does_not_block_a_new_base(self):
        origin = os.path.join(self.t, "repo.git")  # push by path: no origin/<branch> appears that could hide the fault
        self.push()
        self.branch("rel")
        self.line("m1", self.commit("lib/r.dart", "a line of the mission\n", "feat: m1 (#1)"), base="rel")
        self.git("push", "-q", origin, "rel")
        self.assertEqual(self.run_ok()["complete"], 1)
        self.git("push", "-q", origin, "--delete", "rel")
        self.git("checkout", "-q", "main")
        self.git("branch", "-D", "rel")
        self.branch("rel/1")
        self.line("m2", self.commit("lib/s.dart", "a line of the mission\n", "feat: m2 (#2)", day=1), day=1, base="rel/1")
        self.git("push", "-q", origin, "rel/1")
        self.assertEqual(self.run_ok()["complete"], 2)
        self.assertEqual(self.git("for-each-ref", "--format=%(refname)", "refs/later-fixes"), "refs/later-fixes/rel/1")

    def test_the_own_ref_of_a_gone_base_stays_while_a_line_is_open(self):
        origin = os.path.join(self.t, "repo.git")
        self.push()
        self.branch("rel")
        self.line("m1", self.commit("lib/r.dart", "a line of the mission\n", "feat: m1 (#1)"), base="rel")
        fix = self.commit("lib/r.dart", "repaired\n", "fix: x", day=2)
        self.git("push", "-q", origin, "rel")
        self.run_ok("--days", "100")
        self.git("push", "-q", origin, "--delete", "rel")
        for _ in range(2):
            self.assertEqual((self.run_ok("--days", "100")["open"], self.shas()), (1, [fix]))
        self.assertEqual(self.git("rev-parse", "refs/later-fixes/rel"), fix)

    def test_a_newer_tracking_ref_is_used_without_a_fetch(self):
        self.mission()
        self.push()
        self.run_ok("--days", "100")
        fix = self.commit("lib/a.dart", ALPHA_FIXED, "fix: x", day=2)
        self.push()
        self.run_ok("--days", "100", "--no-fetch")
        self.assertEqual(self.shas(), [fix])

    def test_two_fetches_at_the_same_time(self):
        import later_fixes
        self.push()
        plain = lambda: subprocess.run(["git", "-C", self.repo, "fetch", "-q", "origin", "main"], capture_output=True, text=True)
        with concurrent.futures.ThreadPoolExecutor(2) as pool:
            for i in range(15):
                head = self.commit("lib/z.dart", f"{i}\n", f"feat: {i}")
                self.git("push", "-q", os.path.join(self.t, "repo.git"), "main")
                mine, other = pool.submit(later_fixes.fetch_branch, self.repo, "main"), pool.submit(plain)
                self.assertEqual((mine.result(), other.result().returncode), ("fetched", 0), other.result().stderr)
                self.assertEqual(self.git("rev-parse", "refs/remotes/origin/main", "refs/later-fixes/main").split(), [head, head])

    def test_ssh_never_asks_a_question(self):
        import later_fixes
        from unittest import mock
        with mock.patch.dict(os.environ):
            for k in ("GIT_SSH_COMMAND", "GIT_SSH"):
                os.environ.pop(k, None)
            self.assertIn("BatchMode=yes", later_fixes.ssh_env(self.repo)["GIT_SSH_COMMAND"])
            os.environ["GIT_SSH_COMMAND"] = "my-ssh"
            self.assertEqual(later_fixes.ssh_env(self.repo), {})
            del os.environ["GIT_SSH_COMMAND"]
            self.git("config", "core.sshCommand", "my-ssh")
            self.assertEqual(later_fixes.ssh_env(self.repo), {})


class BadInputTest(Case):
    def error(self, mid="m1"):
        out = self.run_ok()
        self.assertEqual((out["complete"], out["open"], out["unreadable"]), (0, 0, 1))
        self.assertFalse(self.entry(mid)["complete"])
        return self.entry(mid)["error"]

    def test_no_metrics_file(self):
        self.assertEqual(self.run_ok()["complete"], 0)

    def test_no_merge_commit(self):
        self.line("m1", None)
        self.assertIn("merge commit", self.error())

    def test_an_option_in_place_of_a_sha(self):
        self.line("m1", "--all")
        self.assertIn("merge commit", self.error())

    def test_bad_merge_time(self):
        self.mission()
        self.push()
        p = os.path.join(self.root, "metrics.jsonl")
        with open(p) as f:
            row = json.loads(f.read())
        row["merged_at"] = None
        with open(p, "w") as f:
            f.write(json.dumps(row) + "\n")
        self.assertIn("merge time", self.error())

    def test_no_mission_file(self):
        self.line("m1", "a" * 40, mission_file=False)
        self.assertIn("mission file", self.error())

    def test_no_repo(self):
        self.line("m1", "a" * 40, repo=os.path.join(self.t, "gone"))
        self.assertIn("repo", self.error())

    def test_unknown_merge_commit(self):
        self.push()
        self.line("m1", "a" * 40)
        self.assertIn("merge commit", self.error())

    def test_second_parent_is_gone(self):
        self.push()
        head = self.git("rev-parse", "HEAD")
        raw = (f"tree {self.git('rev-parse', 'HEAD^{tree}')}\nparent {head}\nparent {'b' * 40}\n"
               f"author t <t@t> {START} +0000\ncommitter t <t@t> {START} +0000\n\nMerge gone\n")
        r = subprocess.run(["git", "-C", self.repo, "hash-object", "-t", "commit", "-w", "--literally", "--stdin"],
                           input=raw, capture_output=True, text=True, check=True)
        self.line("m1", r.stdout.strip())
        self.assertTrue(self.error())

    def test_merge_that_is_not_on_the_base(self):
        self.push()
        self.branch("side")
        self.line("m1", self.commit("lib/s.dart", "s\n", "feat: s"))
        self.assertIn("not on", self.error())

    def test_one_bad_mission_does_not_stop_the_others_and_repos_stay_apart(self):
        self.mission()
        self.commit("lib/a.dart", ALPHA_FIXED, "fix: a", day=1)
        self.push()
        other = self.new_repo("other")
        sha = self.commit("lib/a.dart", "old one\nother line of the mission\n", "feat: o", repo=other)
        self.commit("lib/z.dart", "z\n", "feat: z", day=20, repo=other)
        self.push(repo=other)
        self.line("m2", sha, repo=other)
        self.line("m3", "a" * 40, repo=os.path.join(self.t, "gone"))
        out = self.run_ok()
        self.assertEqual((out["complete"], out["with_later_fix"], out["unreadable"]), (2, 1, 1))
        self.assertEqual((len(self.shas("m1")), self.shas("m2")), (1, []))

    def test_a_bad_metrics_line_is_skipped_with_one_notice(self):
        self.mission()
        self.push()
        good = {"kind": "line", "merged_at": iso(START), "merge_sha": "a" * 40}
        bad = [{"mission": "text"}, {"mission": None}, {"mission": {"repo_slug": 1, "id": []}}, {"mission": {"repo_slug": "app", "id": "x"}, "trace": "text"}]
        with open(os.path.join(self.root, "metrics.jsonl"), "a") as f:
            for i, extra in enumerate(bad):
                f.write(json.dumps({**good, "id": f"L-bad{i}", **extra}) + "\n")
        for _ in range(2):  # the second run says nothing new
            self.assertEqual(self.run_ok()["complete"], 1)
        self.assertEqual(sorted(self.doc()["lines"]), ["L-m1"])
        with open(os.path.join(self.root, "notices.jsonl")) as f:
            self.assertEqual([json.loads(x)["line"].split(":")[0] for x in f], [f"later-fixes skipped the metrics line L-bad{i}" for i in range(4)])

    def test_a_bad_notices_file_does_not_stop_the_run(self):
        with open(os.path.join(self.root, "metrics.jsonl"), "w") as f:
            f.write(json.dumps({"kind": "line", "id": "L-bad", "mission": "text"}) + "\n")
        with open(os.path.join(self.root, "notices.jsonl"), "w") as f:
            f.write("{not json\n")
        self.assertEqual(self.run_ok()["complete"], 0)

    def test_a_bad_entry_of_the_result_file_is_read_again(self):
        self.mission()
        fix = self.commit("lib/a.dart", ALPHA_FIXED, "fix: x", day=1)
        self.push()
        for bad in ({"days": 14, "complete": True}, {"days": 14, "complete": True, "fixes": [{"title": "no sha"}]}, "text", None):
            with open(self.out, "w") as f:
                json.dump({"lines": {"L-m1": bad, "L-gone": bad}}, f)
            self.assertEqual(self.ops("--not-a-defect", "abcdef1").returncode, 3)
            self.run_ok()
            self.assertEqual(self.shas(), [fix])
            self.assertEqual(sorted(self.doc()["lines"]), ["L-m1"])

    def test_an_error_keeps_the_older_result(self):
        self.mission(day=55)
        self.commit("lib/a.dart", ALPHA_FIXED, "fix: x", day=56)
        self.push()
        self.run_ok()
        os.rename(self.repo, self.repo + "-moved")
        self.run_ok()
        self.assertEqual(len(self.shas()), 1)
        self.assertIn("repo", self.entry()["error"])

    def test_broken_result_file_is_refused_and_kept(self):
        with open(self.out, "w") as f:
            f.write("{not json")
        self.assertEqual(self.ops().returncode, 3)
        with open(self.out) as f:
            self.assertEqual(f.read(), "{not json")

    def test_days_must_be_positive(self):
        self.assertEqual(self.ops("--days", "0").returncode, 3)


class NotADefectTest(Case):
    def test_takes_the_commit_out_of_the_count(self):
        self.mission()
        fix = self.commit("lib/a.dart", ALPHA_FIXED, "fix: a new wish", day=1)
        self.push()
        self.run_ok()
        for _ in range(2):  # twice is once
            r = self.ops("--not-a-defect", fix[:9])
            self.assertEqual((r.returncode, r.stdout.strip()), (0, fix), r.stderr)
        self.assertEqual(self.doc()["not_a_defect"], [fix])
        out = self.run_ok()
        self.assertEqual((out["complete"], out["with_later_fix"]), (1, 0))

    def test_unknown_sha_is_refused(self):
        self.mission()
        self.push()
        self.run_ok()
        before = self.doc()
        for sha in ("abcdef1", "", "zz"):
            self.assertEqual(self.ops("--not-a-defect", sha).returncode, 3, sha)
        self.assertEqual(self.doc(), before)


class StoreTest(Case):
    def test_line_numbers_become_ranges(self):
        import later_fixes
        self.assertEqual(later_fixes.runs_of([3, 4, 5, 9]), [(3, 5), (9, 9)])
        self.assertEqual(later_fixes.runs_of([]), [])

    def test_two_runs_at_the_same_time_lose_nothing(self):
        import later_fixes
        done = {"days": 14, "complete": True, "error": None, "fixes": [], "merged_at": "x"}
        disk = {"not_a_defect": ["a" * 40], "lines": {"one": done, "two": {**done, "complete": False}}}
        mine = {"one": {**done, "complete": False}, "three": done}
        got = later_fixes.merge_results(disk, mine)
        self.assertEqual(got["not_a_defect"], ["a" * 40])
        self.assertTrue(got["lines"]["one"]["complete"])  # the other run closed it
        self.assertEqual(sorted(got["lines"]), ["one", "three", "two"])

    def test_parallel_runs_leave_a_whole_file(self):
        self.mission()
        self.commit("lib/a.dart", ALPHA_FIXED, "fix: x", day=1)
        self.push()
        ps = [subprocess.Popen([sys.executable, "-I", OPS, "later-fixes", "--no-fetch"], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                               env={**os.environ, "PIPELINE_HOME": self.root}) for _ in range(3)]
        for p in ps:
            _, err = p.communicate()
            self.assertEqual(p.returncode, 0, err)
        self.assertEqual(len(self.shas()), 1)
        self.assertEqual([n for n in os.listdir(self.root) if ".lock" in n or ".tmp" in n], [])


if __name__ == "__main__":
    unittest.main()
