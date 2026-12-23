#!/usr/bin/env python3
"""Tests for live_cases.py and its commands in mission_ops.py. Run: python3 -I scripts/live_cases_test.py -v

The commands run in this process, on a temp PIPELINE_HOME and a temp git repo.
"""
import argparse, contextlib, datetime, io, json, os, subprocess, sys, tempfile, unittest
from unittest import mock

HOME = tempfile.TemporaryDirectory()
os.environ["PIPELINE_HOME"] = os.path.realpath(HOME.name)  # state.py reads it at import
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # python3 -I drops the script folder
import gates  # noqa: E402
import live_cases as lc  # noqa: E402
import mission_ops  # noqa: E402

CFG = {"repo": "app", "app": "apps/one", "shared": ["packages"], "roles": ["technician", "limited"], "driver": "",
       "prover_minutes": 45, "writer_minutes": 20}
NAMES = "app: apps/one, packages/ui\nserver: no\n\nscreen: Rows\nroute: /r/<id>\nlabel: Add row"


def case_text(n, title="Row", base="fails", expected="it shows"):
    return (f"### VC-{n:02} {title}\nfamily: main\nlogin: technician\nstate: open\ndata: a record\nopen: /r/<id>\n"
            f"source: ticket\nbase: {base}\n- [mobile] open it\nexpected: {expected}\n\n")


def file_text(*cases):
    return "<!-- cases:start -->\n" + "".join(cases) + "- no error case: x\n- no permission case: x\n- no empty case: x\n\n## Not covered\nnone\n<!-- cases:end -->\n"


def parsed(*cases):
    return gates.parse_cases(file_text(*cases))[1]


def rows(cases, commit="h1", **results):
    doc = {"cases": [{"case": k.replace("_", "-"), "result": v} for k, v in results.items()]}
    return lc.rows_of(doc, cases, "/", commit)


class NeededTest(unittest.TestCase):
    def test_who_gets_live_cases(self):
        ask = lambda section=NAMES, files=(), cfg=CFG, slug="app", m={}: lc.needed(cfg, slug, m, section, files)
        self.assertEqual(ask(), (True, "it changes only the configured app"))
        self.assertTrue(ask(files=["apps/one/lib/a.dart", "packages/ui/b.dart", "docs/superpowers/specs/x.md", "apps/two/test/a_test.dart"])[0])
        for kw, why in (
            ({"cfg": None}, "no app is configured"), ({"slug": "web"}, "not in the repo"), ({"m": {"mode": "plan"}}, "plan mode"),
            ({"section": ""}, "no section"), ({"section": "app: apps/one"}, "server:"),
            ({"section": NAMES.replace("server: no", "server: yes")}, "server code"),
            ({"section": NAMES.replace("packages/ui", "apps/one-old")}, "apps/one-old, outside"),
            ({"section": NAMES.replace("apps/one, ", "")}, "does not change"),
            ({"section": NAMES.replace("screen: Rows", "screen: none")}, "no screen"),
            ({"section": NAMES.replace("screen: Rows\n", "")}, "no line 'screen:"),
            ({"files": ["apps/one/a.dart", "api/appsettings.json"]}, "api/appsettings.json"),
            ({"files": ["apps/one/a.dart", "api/Api.csproj"]}, "api/Api.csproj"), ({"files": ["apps/one/a.dart", "api/View.cshtml"]}, "api/View.cshtml"),
            ({"files": ["apps/one/a.dart", "api/Jobs.cs"]}, "api/Jobs.cs, outside"), ({"files": ["packages/ui/b.dart"]}, "does not change"),
        ):
            ok, said = ask(**kw)
            self.assertFalse(ok, kw)
            self.assertIn(why, said)


class NamesTest(unittest.TestCase):
    def test_the_section_ends_at_any_heading(self):
        for head in ("### Behaviour", "# Appendix", "## Design", "#### x"):
            text = f"# Spec\n\n## 7. Names\n{NAMES}\n\n{head}\nThe Add button is hidden.\n"
            self.assertEqual(lc.names_section(text), NAMES, head)

    def test_only_lines_of_a_fixed_form(self):
        self.assertEqual(lc.names_errors(NAMES), [])
        self.assertEqual(lc.names_errors(NAMES.replace("screen: Rows", "screen: none")), [])
        self.assertEqual(len(lc.names_errors(NAMES.replace("screen: Rows\n", ""))), 1)  # forgotten is not the same as none
        self.assertEqual(len(lc.names_errors(NAMES + "\nscreen: none")), 1)
        for bad in ("The Add button is hidden for a read-only job.", "- note: x", "rule: x", "route: docs/x.md", "route: /a b", "label: " + "x" * 81,
                    "label:", "server: maybe", "app: ../x"):
            self.assertEqual(len(lc.names_errors(NAMES + "\n" + bad)), 1, bad)


class ResultTest(unittest.TestCase):
    CASES = parsed(case_text(1), case_text(2))

    def test_the_worst_row_counts_and_an_unknown_case_is_an_error(self):
        doc = {"cases": [{"vc": "VC-01", "result": "failed"}, {"vc": "VC-01", "result": "passed"}, {"case": "VC-02", "result": "not-run", "error": "no login"}]}
        got = lc.rows_of(doc, self.CASES, "/", "h")
        self.assertEqual((got["VC-01"]["result"], got["VC-02"]["result"], got["VC-02"]["reason"]), ("fail", "blocked", "no login"))
        for bad in ({}, [], {"cases": []}, {"cases": ["x"]}, {"cases": [{"case": "VC-09", "result": "pass"}]}, {"cases": [{"result": "pass"}]}):
            with self.assertRaises(lc.BadResult):
                lc.rows_of(bad, self.CASES, "/", "h")

    def test_a_row_counts_only_for_the_text_it_was_made_with(self):
        got = rows(self.CASES, VC_01="pass", VC_02="pass")
        self.assertEqual(sorted(lc.valid(got, parsed(case_text(1), case_text(2, expected="other")))), ["VC-01"])


class BaseTableTest(unittest.TestCase):
    CASES = parsed(case_text(1), case_text(2), case_text(3, base="passes"), case_text(4, base="passes"), case_text(5), case_text(6))

    def test_the_four_rows_of_the_design(self):
        got = rows(self.CASES, VC_01="fail", VC_02="pass", VC_03="pass", VC_04="fail", VC_05="blocked")
        want = {"ok": ["VC-01", "VC-03"], "rewrite": ["VC-02", "VC-04"], "already": [], "before": [], "bench": ["VC-05", "VC-06"]}
        self.assertEqual(lc.base_table(self.CASES, got, False), want)
        self.assertEqual(lc.base_table(self.CASES, got, True), {**want, "rewrite": [], "already": ["VC-02"], "before": ["VC-04"]})


class LoopTest(unittest.TestCase):
    CASES = parsed(case_text(1), case_text(2))

    def go(self, *rounds, before=(), all_again=True):
        run, said = {"session": 1}, []
        for head, results in rounds:
            lc.add_round(run, rows(self.CASES, head, **results), before)
            said.append(lc.loop_state(run, self.CASES, before, head, all_again)[0])
        return said

    def test_a_fix_then_a_full_run_on_the_last_commit(self):
        self.assertEqual(self.go(("a", dict(VC_01="pass", VC_02="fail")), ("b", dict(VC_02="pass")), ("b", dict(VC_01="pass"))),
                         ["fix", "full", "pass"])

    def test_the_same_case_fails_after_three_fixes(self):
        self.assertEqual(self.go(*[(h, dict(VC_01="fail")) for h in "abcd"]), ["fix", "fix", "fix", "stop"])

    def test_five_rounds_in_total(self):
        one, two = dict(VC_01="fail", VC_02="pass"), dict(VC_01="pass", VC_02="fail")
        self.assertEqual(self.go(*zip("abcde", (one, two, one, two, one))), ["fix"] * 4 + ["stop"])

    def test_older_defects_and_blocked_cases_do_not_block(self):
        self.assertEqual(self.go(("a", dict(VC_01="pass", VC_02="fail")), before=["VC-02"]), ["pass"])
        self.assertEqual(self.go(("a", dict(VC_01="pass", VC_02="blocked"))), ["pass"])
        self.assertEqual(self.go(("a", dict(VC_01="blocked", VC_02="blocked"))), ["bench"])

    def test_an_older_pass_stays_valid_when_only_screens_changed(self):
        run = {"session": 1}
        lc.add_round(run, rows(self.CASES, "a", VC_01="pass", VC_02="pass"), ())
        run["session"] = 2
        self.assertEqual(lc.loop_state(run, self.CASES, (), "b", False)[0], "full")  # nothing ran in this session
        lc.add_round(run, rows(self.CASES, "b", VC_02="pass"), ())
        self.assertEqual(lc.loop_state(run, self.CASES, (), "b", False)[0], "pass")
        self.assertEqual(lc.loop_state(run, self.CASES, (), "b", True), ("full", ["VC-01"]))
        self.assertEqual(lc.loop_state(run, self.CASES, (), "c", False), ("full", ["VC-02"]))  # a commit after the run

    def test_a_case_with_a_new_text_counts_again(self):
        run = {"session": 1}
        for h in "abc":
            lc.add_round(run, rows(self.CASES, h, VC_01="fail"), ())
        new = parsed(case_text(1, expected="other"), case_text(2))
        lc.add_round(run, rows(new, "d", VC_01="fail"), ())
        self.assertEqual(lc.loop_state(run, new, (), "d", True)[0], "fix")



class ProofTest(unittest.TestCase):
    CASES = parsed(case_text(1), case_text(2), case_text(3, base="passes"), case_text(4, title="<b>x</b>"), case_text(5))

    def test_open_cases_come_first_and_the_text_is_escaped(self):
        base = rows(self.CASES, VC_01="fail", VC_02="pass", VC_03="fail", VC_04="fail", VC_05="fail")
        live = rows(self.CASES, VC_01="pass", VC_02="pass", VC_03="fail", VC_04="pass", VC_05="pass")
        check = rows(self.CASES, VC_01="pass", VC_02="pass", VC_03="fail", VC_04="fail", VC_05="blocked")
        got = lc.proof_rows(self.CASES, base, live, check)
        self.assertEqual([(r["id"], r["word"]) for r in got], [
            ("VC-04", "Failed"), ("VC-03", "Failed before AND after this change"), ("VC-05", "Not checked"), ("VC-01", "Passed"), ("VC-02", "Passed")])
        self.assertIn("passed while the change was built", got[2]["reason"])
        self.assertIn("the case is wrong", got[1]["reason"])
        self.assertIn("also passed before the change", got[4]["reason"])
        page = lc.proof_html(got)
        self.assertIn("&lt;b&gt;x&lt;/b&gt;", page)
        self.assertNotIn("<b>x", page)
        self.assertIn("2 of 5 passed", page)
        self.assertTrue(all(r["word"] == "Not checked" for r in lc.proof_rows(self.CASES, {}, {}, {})))

    def test_the_proof_picture_comes_from_the_walk_of_the_precheck(self):
        with tempfile.TemporaryDirectory() as t:
            t = os.path.realpath(t)
            for n in ("live.png", "shots/1.png", "shots/2.png"):
                os.makedirs(os.path.dirname(os.path.join(t, n)), exist_ok=True)
                with open(os.path.join(t, n), "wb") as f:
                    f.write(b"\x89PNG" + b"x" * 50)
            doc = {"cases": [{"id": "R1-C1", "vc": "VC-01", "result": "passed"}, {"id": "R1-C2", "vc": "VC-02", "result": "passed"},
                             {"id": "R1-C3", "vc": "VC-03", "result": "passed"}],
                   "walks": [{"id": "R1-C1", "steps": [{"shot": "shots/1.png"}, {"shot": "shots/2.png"}, {"action": "back"}]}, {"id": "R1-C9", "steps": "x"}, 7]}
            check = lc.rows_of(doc, self.CASES, t, "h")
            self.assertEqual(check["VC-01"]["picture"], os.path.join(t, "shots/2.png"))
            live = lc.rows_of({"cases": [{"case": "VC-01", "result": "pass", "picture": "live.png"}, {"case": "VC-02", "result": "pass", "picture": "live.png"}]}, self.CASES, t, "h")
            got = {r["id"]: r for r in lc.proof_rows(self.CASES, {}, live, check)}
            self.assertEqual([got[i]["from"] for i in ("VC-01", "VC-02", "VC-03")], ["check", "live", ""])
            cell = lambda cid: lc.proof_html([got[cid]])
            self.assertNotIn("live run", cell("VC-01"))
            self.assertIn("no picture from the check", cell("VC-02"))
            self.assertIn("picture from the live run", cell("VC-02"))
            self.assertIn("no picture from the check", cell("VC-03"))
            os.remove(os.path.join(t, "shots/2.png"))
            self.assertIn("the picture was deleted", cell("VC-01"))

    def test_a_picture_is_inside_the_file_or_named_as_missing(self):
        with tempfile.TemporaryDirectory() as t:
            png, big, text = (os.path.join(t, n) for n in ("a.png", "big.png", "text.png"))
            for p, data in ((png, b"\x89PNG" + b"x" * 50), (big, b"\x89PNG" + b"x" * lc.THUMB_BYTES), (text, b"secret")):
                with open(p, "wb") as f:
                    f.write(data)
            with mock.patch.object(lc.subprocess, "run", side_effect=OSError):
                self.assertTrue(lc.thumb(png).startswith("data:image/png;base64,"))
                self.assertEqual([lc.thumb(p) for p in (big, text, "", "/no")], [""] * 4)
            self.assertEqual(lc.picture_of({"steps": [{"marked": "a.png"}, {"marked": "gone.png"}]}, t), os.path.realpath(png))

    def test_the_table_goes_into_a_page_one_time(self):
        table = lc.proof_html([])
        page = lc.put_into("<body><main>a</main></body>", table)
        self.assertLess(page.index("live-cases:end"), page.index("</main>"))
        self.assertEqual(lc.put_into(page, table).count("live-cases:start"), 1)
        locked = lc.put_into('<meta content="style-src &#39;nonce-ab1&#39;"><body></body>', table)
        self.assertIn('<style nonce="ab1">', locked)
        self.assertNotIn("style=", table)  # such a page blocks style attributes


class CommandTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.t = os.path.realpath(tmp.name)
        self.wt = os.path.join(self.t, "wt")
        self.git("init", "-q", "-b", "main", self.wt, at=None)
        for k, v in (("user.email", "t@t"), ("user.name", "t"), ("commit.gpgsign", "false")):
            self.git("config", k, v)
        self.start = self.commit("apps/one/lib/a.dart", "one\n")
        self.git("switch", "-q", "-c", "feature/m1")
        self.root = os.environ["PIPELINE_HOME"]
        self.files = os.path.join(self.root, "files", "app", "m1")
        subprocess.run(["rm", "-rf", self.files], check=True)
        self.write(os.path.join(self.root, lc.CONFIG), json.dumps(CFG))
        self.spec = os.path.join(self.t, "spec.md")
        self.write(self.spec, f"# Spec\n\n## Names\n{NAMES}\n\n## Design\nsecret\n")
        self.save(flow={"live_cases": True}, cases_hash="", stages={
            "spec": {"path": self.spec}, "worktree": {"path": self.wt}, "build": {"live": ""}, "preflight": {}, "precheck": {}})

    def git(self, *args, at=""):
        return subprocess.run(["git", *(["-C", at or self.wt] if at is not None else []), *args],
                              capture_output=True, text=True, check=True).stdout.strip()

    def write(self, path, text):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            f.write(text)
        return path

    def read(self, name):
        with open(os.path.join(self.files, name)) as f:
            return f.read()

    def commit(self, path, text):
        self.write(os.path.join(self.wt, path), text)
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "x")
        return self.git("rev-parse", "HEAD")

    def save(self, **kv):
        self.write(os.path.join(self.root, "app", "m1.json"), json.dumps(
            {"id": "m1", "repo": self.wt, "base_branch": "main", "stages": {}, **kv}))

    def mission(self):
        with open(os.path.join(self.root, "app", "m1.json")) as f:
            return json.load(f)

    def stage(self, name, **kv):
        m = self.mission()
        m["stages"][name].update(kv)
        self.save(**m)

    def ops(self, cmd, *args):
        out = io.StringIO()
        with mock.patch.object(sys, "argv", ["mission_ops.py", cmd, "app", "m1", *args]), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = mission_ops.main()
        return code, out.getvalue().strip()

    def freeze(self, *cases):
        self.write(os.path.join(self.files, "cases.md"), file_text(*cases))
        self.assertEqual(self.ops("gate", "cases"), (0, "pass"))
        self.assertEqual(self.ops("freeze-cases")[0], 0)

    def result(self, name="part.json", **results):
        return self.write(os.path.join(self.files, name), json.dumps(
            {"cases": [{"case": k.replace("_", "-"), "result": v, "reason": "why " + k} for k, v in results.items()]}))

    def test_needed_and_names(self):
        self.assertEqual(self.ops("live-needed"), (0, "yes: it changes only the configured app"))
        code, p = self.ops("live-names")
        self.assertEqual(code, 0)
        self.assertIn("screen: Rows", self.read("names.md"))
        self.assertNotIn("secret", self.read("names.md"))
        self.commit("api/Jobs.cs", "x\n")
        self.assertEqual(self.ops("live-needed")[0], 4)
        bad = self.write(os.path.join(self.t, "bad.md"), "## Names\n- x\n")
        self.assertEqual(self.ops("live-names", "--check", "--spec", bad)[0], 1)
        self.assertEqual(self.ops("live-names", "--check", "--spec", self.spec), (0, "pass"))
        self.save(**{**self.mission(), "flow": {"live_cases": False}})
        self.assertEqual(self.ops("live-needed"), (4, "no: the switch live_cases is off"))

    def test_config_is_written_only_when_it_is_complete(self):
        def config(*args):
            with mock.patch.object(sys, "argv", ["mission_ops.py", "live-config", *args]), \
                    contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                return mission_ops.main()
        self.assertEqual(config("--repo", "app", "--app", "apps/one"), 3)
        self.assertEqual(lc.read_config(self.root), CFG)
        self.assertEqual(config("--repo", "app", "--app", "apps/two/", "--role", "office"), 0)
        self.assertEqual(lc.read_config(self.root)["app"], "apps/two")
        self.assertEqual([lc.read_config(self.root)[k] for k in ("prover_minutes", "writer_minutes")], [45, 20])
        self.assertEqual(config("--repo", "app", "--app", "apps/two", "--role", "office", "--prover-minutes", "30"), 0)
        self.assertEqual(lc.read_config(self.root)["prover_minutes"], 30)
        self.assertEqual(config("--repo", "app", "--app", "apps/two", "--role", "office", "--writer-minutes", "0"), 3)
        os.remove(os.path.join(self.root, lc.CONFIG))
        self.assertEqual(config(), 3)

    def base_worktree(self):
        code, out = self.ops("base-worktree")
        self.assertEqual(code, 0, out)
        return json.loads(out)

    def test_the_base_worktree_keeps_its_commit(self):
        self.commit("docs/x.md", "x\n")
        p = self.base_worktree()["path"]
        self.assertEqual((p, self.git("rev-parse", "HEAD", at=p)), (os.path.join(self.t, "m1-base"), self.start))
        self.git("switch", "-q", "main")
        self.commit("other.txt", "x\n")
        self.git("switch", "-q", "feature/m1")
        self.git("merge", "-q", "--no-edit", "main")
        self.assertEqual((self.base_worktree()["path"], self.git("rev-parse", "HEAD", at=p)), (p, self.start))
        self.write(os.path.join(p, "left.txt"), "x")
        self.assertEqual(self.ops("base-worktree", "--remove"), (5, f"kept: {p} (not clean)"))  # never forced
        os.remove(os.path.join(p, "left.txt"))
        self.assertEqual(self.ops("base-worktree", "--remove"), (0, f"removed: {p}"))
        self.assertFalse(os.path.exists(p))
        self.assertEqual(self.ops("base-worktree", "--remove")[0], 0)

    def test_the_base_worktree_gets_the_ignored_files_of_the_one_list(self):
        self.commit(".gitignore", "*.env\n")
        self.git("branch", "-f", "main")  # the code before the change ignores them too
        self.write(os.path.join(self.wt, "apps/one/dev.env"), "SECRET=1\n")
        out = self.base_worktree()
        self.assertFalse(os.path.exists(os.path.join(out["path"], "apps/one/dev.env")))
        self.assertIn("the copy list is empty", " ".join(out["warnings"]))
        self.assertEqual(self.base_worktree()["warnings"], [])  # one time for a mission
        config = os.path.join(self.root, "check-worktree.json")
        self.addCleanup(os.remove, config)
        self.write(config, json.dumps({"copy": ["**/*.env", "no/such.env"]}))
        out = self.base_worktree()
        self.assertTrue(os.path.exists(os.path.join(out["path"], "apps/one/dev.env")))
        self.assertEqual(len(out["warnings"]), 1)
        self.assertNotIn("SECRET", json.dumps(out))

    def test_a_base_worktree_with_work_in_it_stays_and_the_next_one_is_used(self):
        first = self.base_worktree()["path"]
        self.write(os.path.join(first, "left.txt"), "x")
        m = self.mission()
        run = {"phase": "start", "role": "prover", "name": "base run", "dispatch": "d1", "outcome": None}
        self.save(**{**m, "events": [{"at": "2026-01-01T10:00:00+00:00", "text": "", "lane": run}]})
        self.assertEqual(self.base_worktree(), {"path": first, "warnings": []})  # its prover can be at work in it
        self.assertEqual(self.ops("base-worktree", "--remove")[0], 3)
        self.save(**m)
        out = self.base_worktree()
        self.assertEqual((out["path"], self.git("rev-parse", "HEAD", at=out["path"])), (first + "-2", self.start))
        self.assertIn(f"kept, not clean: {first}", out["warnings"])
        self.assertEqual(self.ops("base-worktree", "--remove"), (5, f"kept: {first} (not clean)\nremoved: {first}-2"))

    def test_a_changed_case_runs_the_precheck_and_the_owner_page_again(self):
        self.freeze(case_text(1), case_text(2))
        self.commit("apps/one/lib/a.dart", "two\n")
        for gate in ("precheck", "owner_page"):
            self.assertEqual(self.ops("gate-needed", "--gate", gate)[0], 0)
        self.assertEqual(self.ops("precheck-verdict", "--from", self.result("p.json", VC_01="pass", VC_02="pass"))[0], 0)
        for gate in ("precheck", "owner_page"):
            self.assertEqual(self.ops("gate-pass", "--gate", gate)[0], 0)
            self.assertEqual(self.ops("gate-needed", "--gate", gate)[0], 4)
        self.stage("preflight", writer="wrong", named="VC-02")
        self.freeze(case_text(1), case_text(2, expected="another answer"))  # and no file of the app changed
        code, line = self.ops("gate-needed", "--gate", "precheck")
        self.assertEqual((code, line.split(":")[0]), (0, "run changed"))
        self.assertIn("walk them too: VC-02", self.read("changed-since-precheck.md"))
        self.assertEqual(self.ops("gate-needed", "--gate", "owner_page")[1].split(":")[0], "run all")
        self.assertEqual(self.ops("precheck-verdict", "--from", self.result("p.json", VC_02="pass"))[0], 0)
        self.ops("gate-pass", "--gate", "precheck")
        self.assertEqual(self.ops("gate-needed", "--gate", "precheck")[0], 4)
        self.assertEqual(self.ops("live-remove", "--case", "VC-01")[0], 0)
        self.assertEqual(self.ops("gate-needed", "--gate", "precheck")[0], 4)  # the owner took it out: nothing to walk
        self.save(**{**self.mission(), "flow": {}, "cases_hash": "x"})  # switch off: the hash says nothing
        self.assertEqual(self.ops("gate-needed", "--gate", "precheck")[0], 4)

    def test_a_loop_with_a_broken_setup_leaves_no_older_pass(self):
        self.freeze(case_text(1))
        self.stage("build", live_passed_head=self.start)
        self.commit("apps/one/lib/a.dart", "two\n")
        self.ops("live-start")
        self.assertEqual(self.ops("live-round", "--from", self.result("live-part.json", VC_01="blocked")), (0, "bench: not one case could run"))
        self.assertEqual(self.ops("live-verdict")[0], 6)
        self.assertNotIn("live_passed_head", self.mission()["stages"]["build"])

    def test_base_run_rewrite_one_time_then_bench(self):
        self.assertEqual(self.ops("base-needed")[0], 3)  # not frozen
        one, two, three = case_text(1), case_text(2), case_text(3, base="passes")
        self.freeze(one, two, three)
        self.assertEqual(self.ops("base-needed"), (0, "run: VC-01, VC-02, VC-03"))
        code, said = self.ops("base-verdict", "--from", self.result("base-part.json", VC_01="fail", VC_02="pass", VC_03="blocked"))
        self.assertEqual((code, said.split(" (")[0]), (5, "rewrite: VC-02"))
        self.stage("preflight", writer="rewrite", named="VC-02")
        self.freeze(one, case_text(2, expected="other"), three)
        self.stage("preflight", rewrite="done")
        self.assertEqual(self.ops("base-needed"), (0, "run: VC-02"))
        self.assertFalse(os.path.exists(os.path.join(self.files, "base-part.json")))
        code, said = self.ops("base-verdict", "--from", self.result(VC_02="pass"))
        self.assertEqual((code, said.split(" (")[0]), (6, "bench: VC-03"))
        self.assertIn("why VC_03", self.read("base-gaps.md"))
        self.assertEqual(self.ops("base-needed")[0], 4)
        self.assertEqual(self.ops("base-needed", "--again"), (0, "run: VC-03"))
        self.assertEqual(self.ops("base-verdict", "--from", self.result(VC_03="pass"))[0], 0)
        self.assertEqual(self.ops("base-verdict", "--from", self.result(VC_09="pass"))[0], 3)

    def test_the_watch_ends_with_the_worker_or_at_the_limit(self):
        m = self.mission()
        at = lambda minutes: (datetime.datetime.now().astimezone() - datetime.timedelta(minutes=minutes)).isoformat(timespec="seconds")
        lane = lambda d, minutes: {"at": at(minutes), "text": "lane", "lane": {"phase": "start", "role": "x", "name": "x", "dispatch": d}}
        self.save(**{**m, "dispatches": ["old", "new", "over"], "settled": ["over"], "events": [lane("old", 46), lane("new", 21), lane("over", 90)]})
        watch = lambda role, d: self.ops("live-watch", "--role", role, "--dispatch", d, "--interval", "0.01")
        self.assertEqual(watch("prover", "over"), (0, "over: the prover ended"))
        code, said = watch("prover", "old")
        self.assertEqual((code, said.split(":")[0]), (2, "TIMEOUT"))
        self.assertEqual(watch("writer", "new")[0], 2)  # the start comes from the lane, so a watch after a restart keeps the limit
        with mock.patch.object(mission_ops.time, "sleep", side_effect=InterruptedError):
            with self.assertRaises(InterruptedError):  # 21 minutes: the prover may go on
                mission_ops.cmd_live_watch(argparse.Namespace(slug="app", id="m1", role="prover", dispatch="new", interval=1), self.mission())

    def test_the_base_run_at_its_time_limit(self):
        self.freeze(case_text(1), case_text(2), case_text(3), case_text(4, base="passes"))
        part = self.result("base-part.json", VC_01="fail", VC_02="pass", VC_04="fail")
        code, said = self.ops("base-verdict", "--from", part, "--timeout")
        self.assertEqual((code, said.split(" (")[0]), (6, "bench: VC-03"))  # no way back to the writer any more
        self.assertIn("the base run was ended", self.read("base-gaps.md"))
        self.assertEqual(self.ops("base-needed")[0], 4)
        self.assertEqual(self.ops("base-needed", "--again")[0], 4)  # no build waits for it any more
        self.assertEqual(self.ops("base-verdict")[0], 6)
        self.write(part, "half a fi")
        self.assertEqual(self.ops("base-verdict", "--from", part, "--timeout")[0], 6)
        os.remove(part)
        self.assertEqual(self.ops("base-verdict", "--from", part, "--timeout")[0], 6)

    def test_the_loop_from_start_to_a_fix_round(self):
        self.freeze(case_text(1), case_text(2), case_text(3, base="passes"))
        self.ops("base-verdict", "--from", self.result(VC_01="fail", VC_02="fail", VC_03="fail"))
        self.commit("apps/one/lib/widgets/b.dart", "x\n")
        self.assertEqual(self.ops("live-round", "--from", self.result(VC_01="pass"))[0], 3)  # not started
        self.assertEqual(self.ops("live-verdict")[0], 5)
        self.assertEqual(self.ops("live-start"), (0, "run all"))
        self.stage("build", live="active")
        self.assertEqual(self.ops("live-round", "--from", self.result(VC_01="pass", VC_02="fail", VC_03="fail")), (6, "fix: VC-02"))
        self.write(os.path.join(self.wt, "apps/one/lib/widgets/b.dart"), "y\n")  # fixed, not committed
        self.assertEqual(self.ops("live-round", "--from", self.result(VC_01="pass", VC_02="pass", VC_03="fail"))[0], 6)
        self.commit("apps/one/lib/widgets/b.dart", "z\n")
        self.assertEqual(self.ops("live-start"), (0, "run all"))  # a restart keeps the count
        self.assertEqual(json.loads(self.read("live-run.json"))["failures"], 1)
        self.assertEqual(self.ops("live-round", "--from", self.result(VC_01="pass", VC_02="blocked", VC_03="fail")), (0, "pass"))
        self.assertEqual(self.ops("live-verdict"), (0, "done: 1 passed, 1 not checked, 1 failed before AND after"))
        self.assertIn("(2)", self.read("not-checked.md").splitlines()[0])
        self.stage("build", live="done")
        self.assertEqual(self.ops("live-start")[0], 4)
        self.commit("apps/one/lib/widgets/b.dart", "w\n")
        self.assertEqual(self.ops("live-verdict")[0], 5)
        code, said = self.ops("live-start")
        self.assertEqual((code, said.split(":")[0]), (0, "run changed"))
        self.stage("build", live="active")
        self.assertEqual(self.ops("live-round", "--from", self.result(VC_02="pass")), (0, "pass"))
        self.assertEqual(self.ops("live-verdict"), (0, "done: 2 passed, 0 not checked, 1 failed before AND after"))
        self.commit("apps/one/lib/a.dart", "logic\n")
        self.stage("build", live="done")
        self.assertEqual(self.ops("live-start"), (0, "run all"))

    def test_three_full_answers_in_a_row_stop_with_the_dirty_files(self):
        self.freeze(case_text(1), case_text(2))
        self.commit("pubspec.lock", "a\n")
        self.ops("live-start")
        self.stage("build", live="active")
        both = lambda **r: self.ops("live-round", "--from", self.result(**{**dict(VC_01="pass", VC_02="pass"), **r}))
        self.write(os.path.join(self.wt, "pubspec.lock"), "b\n")  # each app start writes it
        for _ in range(2):
            code, said = both()
            self.assertEqual((code, said.split(":")[0]), (6, "full"))
            self.assertIn("pubspec.lock", said)
        self.assertEqual(both(VC_01="fail")[0], 6)  # another answer: the count starts again
        self.assertEqual([both()[0] for _ in range(3)], [6, 6, 5])
        code, said = both()
        self.assertEqual((code, said.split(":")[0]), (5, "stop"))
        self.assertIn("pubspec.lock", said)
        self.assertEqual(self.ops("live-verdict")[0], 5)
        self.git("checkout", "pubspec.lock")
        self.stage("build", live="failed")
        self.ops("live-start")  # "Retry": a new count
        self.assertEqual(both(), (0, "pass"))

    def test_a_new_file_that_is_not_in_the_commit_is_no_pass(self):
        self.freeze(case_text(1))
        self.commit(".gitignore", "*.g.dart\n")
        self.ops("live-start")
        self.stage("build", live="active")
        go = lambda: self.ops("live-round", "--from", self.result(VC_01="pass"))
        new = self.write(os.path.join(self.wt, "apps/one/lib/new widget.dart"), "x")
        self.assertIn("apps/one/lib/new widget.dart", go()[1])
        self.assertEqual(self.ops("live-verdict")[0], 5)
        os.remove(new)
        for ok in ("apps/one/lib/a.g.dart", "notes.txt"):  # ignored, or outside of the app and shared folders
            self.write(os.path.join(self.wt, ok), "x")
        self.assertEqual(go(), (0, "pass"))

    def test_a_loop_where_nothing_ran_is_not_a_pass(self):
        self.freeze(case_text(1))
        self.ops("live-start")
        self.assertEqual(self.ops("live-round", "--from", self.result(VC_01="blocked"))[0], 0)
        self.assertEqual(self.ops("live-verdict"), (6, "bench: not one case could run"))
        self.assertIn("- VC-01 Row — why VC_01", self.read("not-checked.md"))
        self.assertEqual(self.ops("live-start"), (0, "run all"))

    def test_the_new_roles_have_flags_for_every_provider(self):
        for provider in mission_ops.state.load_providers()["providers"]:
            roles = mission_ops.state.load_roles(provider)
            for new, like in (("case_writer", "validator"), ("prover", "precheck"), ("implementer_live", "implementer_fix")):
                self.assertEqual(mission_ops.state.role_flags(roles[new]), mission_ops.state.role_flags(roles[like]), provider)

    def test_a_changed_file_stops_every_step(self):
        self.freeze(case_text(1))
        self.ops("live-start")
        self.stage("build", live="active")
        for change in (lambda p: self.write(p, file_text(case_text(1, expected="easy"))), os.remove):
            change(os.path.join(self.files, "cases.md"))
            for cmd in (("live-start",), ("live-round", "--from", self.result(VC_01="pass")), ("live-verdict",), ("base-needed",),
                        ("live-wrong", "--case", "VC-01", "--why", "x", "--dispatch", "d"), ("precheck-verdict", "--from", self.result(VC_01="pass"))):
                self.assertEqual(self.ops(*cmd), (5, mission_ops.CHANGED_CASES), cmd)

    def test_a_drop_after_the_freeze_keeps_the_list_and_its_failures(self):
        self.freeze(case_text(1), case_text(2, title="Button"), case_text(3))
        self.ops("live-start")
        self.stage("build", live="active")
        self.ops("live-round", "--from", self.result(VC_01="pass", VC_02="fail"))
        self.write(os.path.join(self.files, "cases.md"), "broken by the writer")
        code, said = self.ops("live-drop", "--why", "two bad files")
        self.assertEqual((code, said), (5, "kept: 3 frozen cases, 1 failed, 1 with no result; two bad files"))
        m = self.mission()["stages"]
        self.assertEqual((m["build"]["live"], m["preflight"]["status"], m["preflight"]["writer"]), ("skipped", "done", "done"))
        md = self.read("not-checked.md")
        self.assertIn("(2)", md.splitlines()[0])
        self.assertIn("- VC-02 Button — it failed in the live run: why VC_02", md)
        page = self.ops("proof-table")
        self.assertEqual(page[0], 0)
        self.assertIn("Failed", self.read("proof-table.html"))
        part = lambda **r: self.ops("precheck-verdict", "--from", self.result("precheck.json", **r))
        code, said = part(VC_01="pass")
        self.assertEqual(code, 5)
        self.assertIn("VC-02 Button", said)
        self.assertEqual(part(VC_01="pass", VC_02="blocked")[0], 5)
        self.assertEqual(part(VC_01="pass", VC_02="pass"), (0, "go: 2 passed, 0 failed, 1 not checked"))
        self.assertEqual(self.ops("live-drop", "--why", "x")[0], 5)  # again after a restart

    def test_a_newer_live_failure_beats_an_older_pass_of_the_precheck(self):
        self.freeze(case_text(1), case_text(2, title="Button"))
        self.ops("live-start")
        self.stage("build", live="done")
        part = lambda **r: self.ops("precheck-verdict", "--from", self.result("precheck.json", **r))
        self.assertEqual(part(VC_01="pass", VC_02="pass")[0], 0)
        self.stage("precheck", walk="changed", path="/x/report.html")
        for forget in (False, True):  # by the removed row, and by the time alone
            old = self.read("precheck-cases.json")
            self.stage("build", live="active")
            self.ops("live-round", "--from", self.result(VC_01="pass", VC_02="fail"))
            self.assertNotIn("VC-02", self.read("precheck-cases.json"))
            if forget:
                self.write(os.path.join(self.files, "precheck-cases.json"), old)
            self.ops("proof-table")
            self.assertIn("1 of 2 passed", self.read("proof-table.html"))
            self.assertIn("<strong>Failed</strong>", self.read("proof-table.html"))
            self.assertEqual(self.ops("live-drop", "--why", "x")[0], 5)
            code, said = part(VC_01="pass")
            self.assertEqual(code, 5, said)
            self.assertIn("VC-02 Button", said)
            self.assertEqual(part(VC_01="pass", VC_02="pass")[0], 0)  # a newer pass of the check closes it

    def test_a_new_list_needs_a_stopped_prover_and_an_old_result_does_not_count(self):
        self.freeze(case_text(1), case_text(2))
        self.assertEqual(self.ops("base-needed")[0], 0)
        part = self.result("base-part.json", VC_01="fail", VC_02="fail")
        self.stage("preflight", prover="active", rewrite="done")
        self.assertEqual(self.ops("live-reset")[0], 3)  # the prover still runs
        self.stage("preflight", prover="done")
        self.assertEqual(self.ops("live-reset")[0], 0)
        self.assertFalse(any(os.path.exists(os.path.join(self.files, n)) for n in ("base-part.json", "cases.md")))
        self.assertEqual(self.mission()["stages"]["preflight"]["rewrite"], "")
        self.assertEqual(self.mission()["stages"]["preflight"]["writer"], "first")  # a restart now starts the writer
        self.assertEqual(self.ops("gate", "cases")[0], 1)  # a writer that hangs left nothing to take
        self.freeze(case_text(1, expected="new"), case_text(2, base="passes"))
        part = self.result("base-part.json", VC_01="fail", VC_02="fail")
        self.assertEqual(self.ops("base-verdict", "--from", part)[0], 3)  # that prover got the old list
        self.assertEqual(self.ops("base-verdict", "--from", part, "--timeout")[0], 6)
        self.assertNotIn("VC-01", self.read("base-run.json") if os.path.exists(os.path.join(self.files, "base-run.json")) else "")
        self.ops("live-start")
        self.assertEqual(self.ops("live-reset")[0], 3)  # a live run used the list

    def test_all_provers_of_a_mission_share_one_time(self):
        self.freeze(case_text(1))
        at = lambda minutes: (datetime.datetime.now().astimezone() - datetime.timedelta(minutes=minutes)).isoformat(timespec="seconds")
        lane = lambda phase, d, minutes, role="prover": {"at": at(minutes), "text": "lane", "lane": {"phase": phase, "role": role, "name": "base run", "dispatch": d}}
        m = self.mission()
        ran = [lane("start", "a", 200), lane("end", "a", 155), lane("start", "b", 150), lane("end", "b", 105), lane("start", "w", 100, "case_writer"), lane("end", "w", 40, "case_writer")]
        self.save(**{**m, "events": ran + [lane("start", "c", 31)]})
        watch = lambda: self.ops("live-watch", "--role", "prover", "--dispatch", "c", "--interval", "0.01")
        self.assertEqual(watch()[0], 2)  # 45 + 45 are used, so 30 are left
        self.save(**{**m, "events": ran})
        self.assertEqual(self.ops("base-needed")[0], 0)
        self.save(**{**m, "events": ran + [lane("start", "c", 38), lane("end", "c", 7)]})
        self.assertEqual(self.ops("base-needed")[0], 4)
        self.assertTrue(self.mission()["stages"]["preflight"]["timed_out"])
        self.assertEqual(self.ops("base-verdict")[0], 6)

    def test_what_no_case_checks_stays_on_the_list(self):
        self.freeze(case_text(1), case_text(2, base="passes", title="Old date"))
        self.ops("base-verdict", "--from", self.result(VC_01="fail", VC_02="fail"))
        self.ops("live-start")
        self.ops("live-round", "--from", self.result(VC_01="pass", VC_02="fail"))
        self.ops("live-drop", "--why", "x")
        note = "A2 Buttons: Leave out"
        self.assertEqual(self.ops("live-note", "--line", note)[0], 0)
        self.ops("live-note", "--line", note)
        md = self.read("not-checked.md")
        self.assertIn("(2)", md.splitlines()[0])
        self.assertIn("- VC-02 Old date — failed before AND after this change", md)
        self.assertEqual(md.count(note), 1)
        for walk in ("all", "changed"):
            self.stage("precheck", walk=walk)
            self.assertEqual(self.ops("precheck-verdict", "--from", self.result("p.json", VC_01="pass", VC_02="fail"))[0], 0)
            md = self.read("not-checked.md")
            self.assertEqual((md.count(note), md.count("VC-02"), md.splitlines()[0][-3:]), (1, 1, "(2)"))

    def test_a_loop_that_gets_nearer_is_not_stopped(self):
        self.freeze(*[case_text(n) for n in range(1, 9)])
        self.ops("live-start")
        self.stage("build", live="active")
        said = [self.ops("live-round", "--from", self.result(**{f"VC_0{n}": "pass", f"VC_0{n + 1}": "pass"})) for n in (1, 3, 5, 7)]
        self.assertEqual([c for c, _ in said], [6, 6, 6, 0])

    def test_a_drop_before_the_freeze_is_silent(self):
        self.write(os.path.join(self.files, "cases.md"), "broken")
        self.assertEqual(self.ops("live-drop", "--why", "no screen"), (0, "dropped: no screen"))
        m = self.mission()
        self.assertEqual((m["stages"]["build"]["live"], m["stages"]["preflight"]["status"]), ("skipped", "skipped"))
        self.assertIn("no live cases: no screen", m["events"][-1]["text"])
        self.assertEqual(self.ops("precheck-verdict", "--from", self.result("p.json", VC_01="pass")), (0, "go: 1 passed, 0 failed, 0 not checked"))

    def test_a_second_freeze_takes_only_what_the_task_named(self):
        one, two, three = case_text(1), case_text(2), case_text(3)
        self.freeze(one, two, three)
        cases = os.path.join(self.files, "cases.md")

        def second(writer, named, *new):
            self.stage("preflight", writer=writer, named=named)
            self.write(cases, file_text(*new))
            gate, frozen = self.ops("gate", "cases")[0], self.ops("freeze-cases")[0]
            errors = self.read("gate-cases.md") if gate else ""
            self.assertEqual(self.ops("freeze-cases", "--restore")[0], 0)
            return gate, frozen, [w for w in ("CASES-REMOVED", "CASES-CHANGED") if w in errors]
        other = case_text(2, expected="easy")
        self.stage("preflight", writer="wrong", named="VC-03")
        self.assertEqual(second("wrong", "VC-03", one, case_text(3, expected="new")), (1, 3, ["CASES-REMOVED"]))
        self.assertEqual(second("wrong", "VC-03", one, other, three), (1, 3, ["CASES-CHANGED"]))
        self.assertEqual(second("wrong", "VC-02", one, three), (1, 3, ["CASES-REMOVED"]))  # wrong is rewritten, not removed
        self.assertEqual(second("rewrite", "VC-01, VC-02", one, other, three)[:2], (0, 0))
        self.assertEqual(second("rewrite", "VC-02", one, two, three)[:2], (0, 0))
        self.assertEqual(second("remove", "VC-02", one, three)[:2], (1, 3))  # no task of the writer removes a case

    def test_only_the_owner_removes_a_case_and_the_table_names_it(self):
        self.freeze(case_text(1), case_text(2, title="Button"))
        old = self.mission()["cases_hash"]
        self.assertEqual(self.ops("live-remove", "--case", "VC-09")[0], 3)
        self.assertEqual(self.ops("live-remove", "--case", "VC-02")[0], 0)
        m = self.mission()
        self.assertNotEqual(m["cases_hash"], old)
        self.assertEqual(m["events"][-1]["text"], "case VC-02 removed by the owner: Button")
        self.assertEqual(self.ops("gate", "cases"), (0, "pass"))
        self.assertIn("- VC-02 Button: removed by the owner", self.read("cases.md"))
        self.assertEqual(self.ops("live-remove", "--case", "VC-02")[0], 0)  # again after a restart: nothing new
        self.assertEqual(len(self.mission()["events"]), len(m["events"]))
        self.ops("proof-table")
        self.assertIn("Removed by the owner", self.read("proof-table.html"))
        self.assertIn("0 of 1 passed", self.read("proof-table.html"))
        self.assertEqual(self.ops("live-remove", "--case", "VC-01")[0], 5)  # the only case: no list is left
        m = self.mission()
        self.assertEqual((m["cases_hash"], m["stages"]["build"]["live"]), ("", "skipped"))
        self.ops("precheck-verdict", "--from", self.result("p.json", C1="pass"))
        self.assertIn("- VC-01 Row — removed by the owner, no case is left", self.read("not-checked.md"))

    def test_a_removed_case_takes_its_family_reason_with_it(self):
        self.freeze(case_text(1), case_text(2).replace("family: main", "family: error"))
        p = os.path.join(self.files, "cases.md")
        with open(p) as f:
            text = f.read().replace("- no error case: x\n", "")
        self.write(p, text)
        self.stage("preflight", writer="first")
        self.assertEqual(self.ops("freeze-cases")[0], 0)
        self.assertEqual(self.ops("live-remove", "--case", "VC-02")[0], 0)
        self.assertEqual(self.ops("gate", "cases"), (0, "pass"))

    def test_at_a_time_limit_an_unchanged_file_is_no_answer(self):
        self.freeze(case_text(1), case_text(2))
        self.stage("preflight", writer="rewrite", named="VC-02")
        self.assertEqual(self.ops("gate", "cases"), (0, "pass"))  # the writer may keep a case
        self.assertEqual(self.ops("gate", "cases", "--timeout")[0], 1)
        self.assertIn("CASES-UNCHANGED", self.read("gate-cases.md"))
        self.write(os.path.join(self.files, "cases.md"), file_text(case_text(1), case_text(2, expected="new")))
        self.assertEqual(self.ops("gate", "cases", "--timeout"), (0, "pass"))

    def test_changed_choices_change_only_their_cases(self):
        self.write(os.path.join(self.files, "early-choices.json"), json.dumps([{"id": "A2", "topic": "t", "marked": "a", "others": ["b"], "why": ""}]))
        self.write(os.path.join(self.files, "owner-choices.md"), "A2: b\n")
        self.freeze(case_text(1), case_text(2))
        self.stage("preflight", writer="choices", named="")
        new = lambda source: self.write(os.path.join(self.files, "cases.md"), file_text(case_text(1), case_text(2, expected="b").replace("source: ticket", source)))
        for source, code in (("source: ticket", 1), ("source: choice A3", 1), ("source: owner", 1), ("source: choice A2", 0)):
            new(source)
            self.assertEqual(self.ops("gate", "cases")[0], code, source)
        self.write(os.path.join(self.files, "owner-choices.md"), "Do as the web does\n")
        new("source: owner")
        self.assertEqual(self.ops("gate", "cases")[0], 0)

    def test_the_first_task_may_write_a_new_list_until_a_loop_ran(self):
        self.freeze(case_text(1), case_text(2))
        self.stage("preflight", writer="first", named="")
        self.freeze(case_text(1, expected="new spec"))
        self.ops("live-start")
        self.write(os.path.join(self.files, "cases.md"), file_text(case_text(2)))
        self.assertEqual(self.ops("gate", "cases")[0], 1)

    def test_check_says_if_the_file_is_the_frozen_one(self):
        self.assertEqual(self.ops("freeze-cases", "--check")[0], 3)
        self.freeze(case_text(1))
        self.assertEqual(self.ops("freeze-cases", "--check"), (0, "same"))
        self.write(os.path.join(self.files, "cases.md"), file_text(case_text(1, expected="easy")))
        self.assertEqual(self.ops("freeze-cases", "--check"), (5, mission_ops.CHANGED_CASES))
        self.assertEqual(self.ops("freeze-cases", "--restore")[0], 0)
        self.assertEqual(self.ops("freeze-cases", "--check"), (0, "same"))

    def test_a_cases_file_that_is_not_text_is_refused(self):
        self.write(self.spec, file_text(case_text(1)))  # the spec has cases too: never read in place of a bad file
        with open(self.write(os.path.join(self.files, "cases.md"), ""), "wb") as f:
            f.write(b"\xff\xfe" + file_text(case_text(1)).encode())
        self.assertEqual(self.ops("gate", "cases")[0], 1)
        self.assertEqual(self.ops("freeze-cases")[0], 3)

    def test_a_wrong_case_goes_to_the_writer_then_to_the_owner(self):
        self.freeze(case_text(1), case_text(2))
        ask = lambda case, who: self.ops("live-wrong", "--case", case, "--why", "same words", "--dispatch", who)[0]
        self.assertEqual([ask("VC-01", "d1"), ask("VC-01", "d1"), ask("VC-02", "d2"), ask("VC-01", "d3"), ask("VC-01", "d3")], [0, 0, 0, 5, 5])
        self.assertEqual(ask("VC-09", "d4"), 3)

    def test_the_precheck_walks_the_frozen_cases(self):
        self.freeze(case_text(1), case_text(2))
        part = lambda **r: self.ops("precheck-verdict", "--from", self.result("precheck.json", **r))
        self.assertEqual(part(VC_01="pass"), (0, "go: 1 passed, 0 failed, 1 not checked"))  # frozen, also when no loop ran
        self.stage("build", live="done")
        self.stage("precheck", walk="all", started_head="abc")
        self.assertEqual(part(VC_01="pass"), (0, "go: 1 passed, 0 failed, 1 not checked"))
        self.assertIn("- VC-02 Row — no result", self.read("not-checked.md"))
        self.assertEqual(part(VC_01="pass", VC_02="pass")[1], "go: 2 passed, 0 failed, 0 not checked")
        self.stage("precheck", walk="changed")
        self.write(os.path.join(self.files, "not-checked.md"), "# x (2)\n\n- VC-02 Row — no result\n- Tablet\n")
        self.assertEqual(part(VC_02="pass")[1], "go: 1 passed, 0 failed, 0 not checked")
        self.assertIn("(1)", self.read("not-checked.md").splitlines()[0])
        self.assertNotIn("VC-02", self.read("not-checked.md"))
        self.assertEqual(part(VC_02="fail")[0], 5)
        for sha, code in ((self.mission()["cases_hash"], 0), ("other", 5)):
            doc = {"frozen": {"sha256": sha}, "cases": [{"vc": "VC-01", "result": "pass"}, {"vc": "VC-02", "result": "pass"}]}
            got = self.ops("precheck-verdict", "--from", self.write(os.path.join(self.files, "a.json"), json.dumps(doc)))
            self.assertEqual(got[0], code, got)
        self.assertEqual(part(VC_02="fail")[0], 5)
        page = self.write(os.path.join(self.files, "owner-page.html"), "<body>hi</body>")
        self.assertEqual(self.ops("proof-table", "--into", page), (0, page))
        self.assertIn("1 of 2 passed", self.read("owner-page.html"))
        self.assertEqual(self.ops("proof-table")[0], 0)


if __name__ == "__main__":
    unittest.main()
