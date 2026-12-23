"""Tests for wave.py. Run from the repo root: python3 -I scripts/wave_test.py -v

The rules run without files. The commands run on a temp repo with a temp HOME and a fake `gh` (OpsCase).
"""
import json, os, subprocess, sys, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import gates  # noqa: E402
import wave  # noqa: E402
from mission_ops_test import OPS, OpsCase, git  # noqa: E402

T0 = "2026-01-01T10:00:00+00:00"


def lane(dispatch, at, role="review", name="r1", phase="start"):
    return {"at": at, "text": "", "lane": {"phase": phase, "role": role, "name": name, "dispatch": dispatch, "outcome": None}}


def a_wave(open_=(), end="", **results):
    return {"head": "aaa", "at": T0, "open": list(open_), "end": end,
            "gates": {g: {"at": T0} for g in open_ if g != "ui_review"},
            "results": {g: {"verdict": v, "report": "", "line": ""} for g, v in results.items()}}


class VerdictTest(unittest.TestCase):
    def test_the_words_of_the_workers(self):
        for gate, word, want in (("review", "APPROVED", "pass"), ("review", "FIX:", "fix"), ("ui_code", "NEEDS_USER:", "needs_user"),
                                 ("greptile", "GREPTILE_OK:", "pass"), ("greptile", "none", "none"), ("greptile", "unknown", "unknown"),
                                 ("precheck", "go", "pass"), ("precheck", "retry", "retry"), ("precheck", "stop", "stop"),
                                 ("precheck", "SKIPPED:", "skipped"), ("ui_review", "failed", "failed"), ("user_review", "fix", "fix")):
            self.assertEqual(wave.verdict_of(gate, word), want, (gate, word))

    def test_a_word_that_the_gate_can_not_say_is_an_error(self):
        for gate, word in (("review", "go"), ("precheck", "APPROVED"), ("greptile", "FIX"), ("review", ""), ("user_review", "APPROVED"), ("x", "fix")):
            with self.assertRaises(ValueError):
                wave.verdict_of(gate, word)


class OutcomeTest(unittest.TestCase):
    def test_nothing_happens_while_a_gate_is_open(self):
        self.assertEqual(wave.outcome(a_wave(["precheck"], review="fix", greptile="needs_user"), "aaa"), ("wait", ["precheck"]))

    def test_the_owner_comes_before_a_fix_and_a_fix_before_a_pass(self):
        self.assertEqual(wave.outcome(a_wave(review="fix", precheck="stop", ui_review="needs_user", greptile="pass"), "aaa"),
                         ("card", ["precheck", "ui_review"]))
        self.assertEqual(wave.outcome(a_wave(review="fix", precheck="pass", ui_review="fix"), "aaa"), ("fix", ["review", "ui_review"]))
        self.assertEqual(wave.outcome(a_wave(review="pass", precheck="skipped", greptile="none", ui_review="accepted"), "aaa"), ("pass", []))

    def test_a_pass_for_an_older_commit_is_not_a_pass(self):
        self.assertEqual(wave.outcome(a_wave(review="pass"), "bbb"), ("old", []))
        self.assertEqual(wave.outcome(a_wave(review="fix"), "bbb"), ("fix", ["review"]))  # a finding stays a finding

    def test_no_gate_had_to_run(self):
        self.assertEqual(wave.outcome(a_wave(), "aaa"), ("pass", []))

    def test_a_wave_that_is_over_gives_no_second_action(self):
        self.assertEqual(wave.outcome(a_wave(end="fix", review="fix"), "aaa"), ("ended", []))

    def test_what_a_fix_round_closes(self):
        w = a_wave(review="fix", precheck="stop", ui_code="needs_user", greptile="pass", ui_review="accepted", user_review="fix")
        self.assertEqual(wave.to_fix(w), ["review", "precheck", "ui_code", "user_review"])


class LateTest(unittest.TestCase):
    def test_a_gate_is_late_after_its_limit(self):
        w, start = a_wave(["review", "precheck", "ui_review"]), wave.seconds(T0)
        self.assertEqual(wave.late(w, start + 89 * 60), [])
        self.assertEqual(wave.late(w, start + 91 * 60), ["review"])
        self.assertEqual(wave.late(w, start + 241 * 60), ["review", "precheck"])  # ui_review waits for the precheck

    def test_a_bad_start_time_is_late_not_silent(self):
        w = a_wave(["review"])
        w["gates"]["review"]["at"] = "x"
        self.assertEqual(wave.late(w, 0), ["review"])


class BelongsTest(unittest.TestCase):
    def test_only_a_worker_that_started_in_this_wave(self):
        m = {"events": [lane("old", "2026-01-01T09:59:59+00:00"), lane("new", "2026-01-01T12:00:01+02:00"), {"text": "x"}]}
        self.assertEqual([wave.belongs(m, T0, d) for d in ("old", "new", "unknown", "")], [False, True, False, False])

    def test_a_gate_with_no_open_lane_must_be_started(self):
        w = a_wave(["review", "ui_code", "precheck", "greptile", "ui_review"])
        m = {"events": [lane("a", T0, "review", "r1"), lane("b", T0, "ui", "code r1"), lane("c", T0, "precheck", "gate"),
                        lane("c", T0, "precheck", "gate", "end")]}
        self.assertEqual(wave.not_started(m, w), ["precheck"])  # Greptile has no worker while it waits
        w["open"].remove("precheck")
        self.assertEqual(wave.not_started(m, w), ["ui_review"])


class PicturesTest(unittest.TestCase):
    def test_pictures_need_a_live_case_that_ran(self):
        ran, unit = {"cases": [{"result": "failed"}]}, {"cases": [{"result": "passed", "surface": "unit"}, {"result": "blocked"}]}
        self.assertTrue(wave.after_precheck("stop", ran))
        self.assertFalse(wave.after_precheck("pass", unit))
        self.assertTrue(wave.after_precheck("pass", None))  # no JSON to look at: in doubt it runs
        self.assertFalse(wave.after_precheck("skipped", None))
        self.assertFalse(wave.after_precheck("failed", None))


class SplitJoinTest(unittest.TestCase):
    IDS = ["VC-01", "VC-02", "VC-03", "VC-04", "VC-05"]

    def test_each_case_goes_to_one_part(self):
        parts = wave.split(self.IDS, 2)
        self.assertEqual(parts, [["VC-01", "VC-03", "VC-05"], ["VC-02", "VC-04"]])
        self.assertEqual((wave.split(self.IDS, 1), len(wave.split(self.IDS, 9)), wave.split([], 3)), ([self.IDS], 5, []))

    def test_a_lost_first_part_says_that_the_unit_tests_did_not_run(self):
        parts = [{**self.part(["VC-01"], None, "it stopped"), "part": 1}, {**self.part(["VC-02"], {"gate": "GREEN", "cases": [self.row("VC-02")]}), "part": 2}]
        doc = wave.join(parts)
        self.assertEqual((doc["gate"], doc["notVerified"]), ("BLOCKED", ["The unit tests, and defects that no case covers — it stopped"]))

    def test_red_and_a_failed_unit_test_count_without_a_case_list(self):
        doc = wave.join([self.part(["VC-01"], {"gate": "RED", "unit": [{"head": "failed"}]}), self.part(["VC-02"], {"cases": [self.row("VC-02")]})])
        self.assertEqual((doc["gate"], wave.flow_rules.precheck_verdict(doc)["next"]), ("RED", "stop"))

    def part(self, ids, doc=None, why=""):
        return {"cases": [{"id": i, "title": f"case {i}"} for i in ids], "doc": doc, "why": why, "folder": "/run"}

    def row(self, i, result="passed"):
        return {"id": i, "title": f"case {i}", "result": result}

    def test_the_joined_file_has_the_form_of_one_result(self):
        unit = {"name": "t", "head": "pass"}
        a = {"schema": "precheck/v1", "gate": "GREEN", "cases": [self.row("VC-01")], "unit": [unit], "duration_sec": 10}
        b = {"schema": "precheck/v1", "gate": "GREEN", "cases": [self.row("VC-02")], "unit": [unit], "duration_sec": 30, "notVerified": ["x"]}
        doc = wave.join([self.part(["VC-01"], a), self.part(["VC-02"], b)])
        self.assertEqual([c["id"] for c in doc["cases"]], ["VC-01", "VC-02"])
        self.assertEqual((doc["schema"], doc["unit"], doc["duration_sec"], doc["notVerified"]), ("precheck/v1", [unit], 30, ["x"]))
        self.assertEqual((doc["gate"], doc["cases"][0]["runFolder"]), ("BLOCKED", "/run"))
        b["notVerified"] = []
        self.assertEqual(wave.join([self.part(["VC-01"], a), self.part(["VC-02"], b)])["gate"], "GREEN")

    def test_a_missing_part_makes_its_cases_not_run_with_a_reason(self):
        a = {"gate": "GREEN", "cases": [self.row("VC-01")]}
        doc = wave.join([self.part(["VC-01", "VC-03"], a), self.part(["VC-02"], None, "the worker stopped")])
        self.assertEqual([(c["id"], c["result"]) for c in doc["cases"]], [("VC-01", "passed"), ("VC-03", "not-run"), ("VC-02", "not-run")])
        self.assertIn("no result for this case", doc["cases"][1]["reason"])
        self.assertIn("the worker stopped", doc["cases"][2]["reason"])
        v = wave.flow_rules.precheck_verdict(doc)
        self.assertEqual((v["next"], len(v["not_checked"]), doc["gate"]), ("go", 2, "BLOCKED"))

    def test_no_part_at_all_is_a_retry_and_a_failed_case_is_a_stop(self):
        self.assertEqual(wave.flow_rules.precheck_verdict(wave.join([self.part(["VC-01"], None, "x")]))["next"], "retry")
        docs = [{"gate": "GREEN", "cases": [self.row("VC-01")]}, {"gate": "BLOCKED", "cases": [self.row("VC-02", "failed")]}]
        doc = wave.join([self.part(["VC-01"], docs[0]), self.part(["VC-02"], docs[1])])
        self.assertEqual((doc["gate"], wave.flow_rules.precheck_verdict(doc)["next"]), ("RED", "stop"))

    def test_the_word_red_of_one_part_is_not_lost(self):
        docs = [{"gate": "GREEN", "cases": [self.row("VC-01")]}, {"gate": "RED", "cases": [self.row("VC-02")]}]
        doc = wave.join([self.part(["VC-01"], docs[0]), self.part(["VC-02"], docs[1])])
        self.assertEqual((doc["gate"], wave.flow_rules.precheck_verdict(doc)["next"]), ("RED", "stop"))

    def test_the_id_can_be_in_another_field_but_never_in_a_longer_number(self):
        a = {"cases": [{"id": "c1", "vc": "VC-01", "result": "passed"}, {"id": "c2", "title": "VC-10 other", "result": "passed"}]}
        doc = wave.join([self.part(["VC-01", "VC-1"], a)])
        self.assertEqual([c["result"] for c in doc["cases"]], ["passed", "passed", "not-run"])

    def test_green_only_when_every_part_says_green(self):
        for gate in ("BLOCKED", "", None):
            docs = [{"gate": "GREEN", "cases": [self.row("VC-01")]}, {"gate": gate, "gateReasons": ["no web"], "cases": [self.row("VC-02")]}]
            doc = wave.join([self.part(["VC-01"], docs[0]), self.part(["VC-02"], docs[1])])
            self.assertEqual((doc["gate"], doc["gateReasons"]), ("BLOCKED", ["no web"]), gate)

    def test_a_text_in_one_part_and_a_list_in_another(self):
        for one, two in (("x", ["y"]), (["x"], "y"), ("x", "y")):
            docs = [{"gate": "GREEN", "notVerified": one, "cases": [self.row("VC-01")]}, {"gate": "GREEN", "notVerified": two, "cases": [self.row("VC-02")]}]
            doc = wave.join([self.part(["VC-01"], docs[0]), self.part(["VC-02"], docs[1])])
            self.assertEqual(doc["notVerified"], ["x", "y"])
        self.assertEqual(wave.join([self.part(["VC-01"], {"notCovered": "z", "cases": [self.row("VC-01")]})])["notCovered"], ["z"])


class WaveCase(OpsCase):
    """A mission with the switch on, a build that is done, an open PR and one UI file in its diff."""

    def setUp(self):
        super().setUp()
        self.mission(ticket="ABC-1")
        os.makedirs(self.files, exist_ok=True)
        git("-C", self.wt, "checkout", "-q", "-b", "feature/m1-x")
        self.commit("app/lib/screens/a.dart", "one\n")
        self.change(lambda m: (m.update(flow={"wave": True}, events=[]), m["stages"].update(build={"status": "done"})))
        self.fake_gh("exit 1\n")

    def commit(self, path, text):
        self.write(os.path.join(self.wt, path), text)
        git("-C", self.wt, "add", "-A")
        git("-C", self.wt, "commit", "-q", "-m", "x")

    @property
    def head(self):
        return git("-C", self.wt, "rev-parse", "HEAD").stdout.strip()

    @property
    def path(self):
        return os.path.join(self.root, "app", "m1.json")

    def state(self):
        return json.loads(self.read(self.path))

    def change(self, fn):
        m = self.state()
        fn(m)
        self.write(self.path, json.dumps(m))

    def run_ops(self, cmd, *args, code=None):
        r = self.ops(cmd, "app", "m1", *args)
        if code is not None:
            self.assertEqual(r.returncode, code, r.stdout + r.stderr)
        return r.stdout.strip()

    def start(self):
        git("-C", self.wt, "push", "-q", "origin", "HEAD:refs/heads/feature/m1-x")  # W1 pushes before the wave starts
        return json.loads(self.run_ops("wave-start", code=0))

    def worker(self, dispatch, at=None):
        at = at or self.state()["wave"]["at"]
        self.change(lambda m: m["events"].append(lane(dispatch, at)))
        return dispatch

    def store(self, gate, verdict, *extra, code=None):
        return self.run_ops("wave-store", "--gate", gate, "--verdict", verdict, "--head", self.state()["wave"]["head"], *extra, code=code)

    def all_pass(self, but=()):
        for gate, word in (("review", "APPROVED"), ("ui_code", "APPROVED"), ("greptile", "GREPTILE_OK:"), ("precheck", "go"), ("ui_review", "APPROVED")):
            if gate not in but:
                self.store(gate, word)


class WaveStartTest(WaveCase):
    def test_all_checks_start_on_one_commit(self):
        out = self.start()
        self.assertEqual((out["head"], out["open"]), (self.head, ["review", "precheck", "greptile", "ui_code", "ui_review"]))
        self.assertEqual(self.state()["wave"]["open"], out["open"])
        self.assertIn("run all", out["run"]["review"])

    def test_no_ui_file_and_no_ticket(self):
        self.change(lambda m: m.update(ticket=""))
        self.assertEqual(self.start()["open"], ["review", "greptile", "ui_code"])  # no precheck, so no pictures to review
        self.run_ops("wave-end", "--reason", "test")
        git("-C", self.wt, "rm", "-q", "app/lib/screens/a.dart")
        self.commit("app/lib/b.dart", "x\n")
        self.assertEqual(self.start()["open"], ["review", "greptile"])

    def test_a_restart_changes_nothing(self):
        self.start()
        self.store("review", "APPROVED")
        before = self.state()["wave"]
        self.assertEqual(self.start()["open"], ["precheck", "greptile", "ui_code", "ui_review"])
        self.assertEqual(self.state()["wave"], before)

    def test_refused_when_the_switch_is_off_or_the_build_runs(self):
        for change in (lambda m: m.update(flow={}), lambda m: m["stages"]["build"].update(status="active"),
                       lambda m: m["flow"].update(live_cases=True), lambda m: m["stages"]["pr"].update(number=None)):
            before = self.state()
            self.change(change)
            self.run_ops("wave-start", code=3)
            self.assertNotIn("wave", self.state())
            self.write(self.path, json.dumps(before))
        self.change(lambda m: (m["flow"].update(live_cases=True), m["stages"]["build"].update(live="skipped")))
        self.start()

    def test_a_new_commit_does_not_throw_open_checks_or_findings_away(self):
        self.start()
        self.commit("app/lib/screens/a.dart", "two\n")
        self.run_ops("wave-start", code=3)
        self.all_pass(but=("review",))
        self.store("review", "FIX:")
        self.run_ops("wave-start", code=3)
        self.assertEqual(self.state()["wave"]["results"]["review"]["verdict"], "fix")


class WaveStoreTest(WaveCase):
    def test_one_fix_request_for_all_reports_only_at_the_end(self):
        self.start()
        self.assertTrue(self.store("review", "FIX:", "--line", "a guard is missing", "--report", "/r/review.md", code=4).startswith("wait: "))
        self.run_ops("wave-fix", code=3)  # a check still runs
        self.store("ui_code", "APPROVED", code=4)
        self.store("greptile", "GREPTILE_OK:", "--line", "GREPTILE_OK: 4/5 — fine", code=4)
        self.store("precheck", "go", code=4)
        self.assertEqual(self.store("ui_review", "FIX:", "--line", "text is cut", "--report", "/r/ui.md", code=6)[:4], "fix:")
        out = json.loads(self.run_ops("wave-fix", code=0))
        text = self.read(out["path"])
        for want in ("gate: review", "report: /r/review.md", "report: /r/ui.md", "a guard is missing", "text is cut"):
            self.assertIn(want, text)
        self.assertEqual(json.loads(self.run_ops("wave-fix", code=0)), out)  # after a restart: the same request
        self.assertEqual(len(self.read(os.path.join(self.root, "gate-blocks.jsonl")).splitlines()), 1)
        self.run_ops("wave-result", code=8)
        self.assertEqual(self.state()["stages"]["pr"]["greptile"], "4/5")

    def test_a_pass_stays_valid_when_another_gate_sends_the_wave_back(self):
        self.start()
        self.store("precheck", "go")
        self.store("review", "FIX:")
        self.assertEqual(self.state()["stages"]["precheck"]["passed_head"], self.head)
        self.assertNotIn("passed_head", self.state()["stages"]["review"])
        for g in ("ui_code", "ui_review"):
            self.store(g, "APPROVED")
        self.store("greptile", "none")
        self.run_ops("wave-fix", code=0)
        self.commit("docs/superpowers/specs/x.md", "doc\n")
        self.assertEqual(self.start()["open"], ["review"])

    def test_a_verdict_for_an_older_commit_is_refused(self):
        self.start()
        old, old_head = self.worker("ctx_old", "2026-01-01T00:00:00+00:00"), self.head
        self.run_ops("wave-end", "--reason", "user_review")
        self.commit("app/lib/screens/a.dart", "two\n")
        self.start()
        r = self.run_ops("wave-store", "--gate", "review", "--verdict", "APPROVED", "--dispatch", old, code=10)
        self.assertTrue(r.startswith("not stored: "), r)
        self.run_ops("wave-store", "--gate", "greptile", "--verdict", "none", "--head", old_head, code=10)
        self.assertEqual(self.state()["wave"]["results"], {})
        self.run_ops("wave-store", "--gate", "review", "--verdict", "APPROVED", "--dispatch", self.worker("ctx_new"), code=4)

    def test_a_commit_after_the_start_makes_a_pass_old(self):
        self.start()
        self.commit("app/lib/screens/a.dart", "two\n")
        self.all_pass(but=("ui_review",))
        self.store("ui_review", "APPROVED", code=7)
        self.assertEqual(self.start()["open"], ["review", "precheck", "greptile", "ui_code", "ui_review"])

    def test_the_first_verdict_of_a_gate_stays(self):
        self.start()
        self.store("review", "FIX:")
        self.assertIn("has a verdict", self.store("review", "APPROVED", code=10))
        self.assertEqual(self.state()["wave"]["results"]["review"]["verdict"], "fix")

    def test_two_verdicts_at_the_same_time_are_both_kept(self):
        for _ in range(4):
            self.start()
            env = {**os.environ, "HOME": self.home, "PATH": self.bin + os.pathsep + os.environ["PATH"]}
            ps = [subprocess.Popen([sys.executable, "-I", OPS, "wave-store", "app", "m1", "--gate", g, "--verdict", w, "--head", self.head],
                                   env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                  for g, w in (("review", "FIX"), ("ui_code", "FIX"), ("precheck", "stop"), ("greptile", "NEEDS_USER"))]
            for p in ps:
                p.wait()
            self.assertEqual(sorted(self.state()["wave"]["results"]), ["greptile", "precheck", "review", "ui_code"])
            self.run_ops("wave-end", "--reason", "test")

    def test_a_dead_worker_is_started_once_more_then_it_is_a_card(self):
        self.start()
        self.assertTrue(self.store("review", "failed", code=9).startswith("again: review"))
        self.assertIn("review", self.state()["wave"]["open"])
        for g, w in (("ui_code", "APPROVED"), ("greptile", "none"), ("precheck", "go"), ("ui_review", "APPROVED")):
            self.store(g, w)
        self.assertTrue(self.store("review", "failed", code=5).startswith("card: review | "))

    def test_a_replaced_worker_has_no_word_any_more(self):
        self.start()
        self.change(lambda m: (m["wave"].update(at="2026-01-01T00:00:00+00:00"), m["wave"]["gates"]["review"].update(at="2026-01-01T00:00:00+00:00")))
        first = self.worker("ctx_first", "2026-01-01T00:00:01+00:00")
        self.store("review", "failed", code=9)
        self.run_ops("wave-store", "--gate", "review", "--verdict", "APPROVED", "--dispatch", first, code=10)
        self.assertIn("review", self.state()["wave"]["open"])

    def test_the_precheck_repairs_its_setup_once(self):
        self.start()
        self.assertTrue(self.store("precheck", "retry", "--line", "no login", code=9).startswith("again: precheck"))
        self.assertTrue(self.state()["stages"]["precheck"]["retried"])
        self.store("precheck", "retry", "--line", "no login")
        self.assertEqual(self.state()["wave"]["results"]["precheck"]["verdict"], "stop")
        self.assertEqual(self.state()["wave"]["results"]["ui_review"]["verdict"], "skipped")  # no pictures: it does not wait for ever

    def test_a_skipped_precheck_closes_the_picture_review(self):
        self.start()
        self.store("precheck", "SKIPPED:")
        self.assertEqual(self.state()["wave"]["open"], ["review", "greptile", "ui_code"])
        self.assertEqual(self.state()["stages"]["ui_review"]["passed_head"], self.head)

    def test_pictures_are_read_from_the_json(self):
        self.start()
        p = os.path.join(self.files, "precheck.json")
        self.write(p, json.dumps({"cases": [{"result": "blocked"}]}))
        self.store("precheck", "stop", "--json", p)
        self.assertNotIn("ui_review", self.state()["wave"]["open"])

    def test_a_bad_word_or_no_source_is_refused(self):
        self.start()
        self.store("review", "GREEN", code=3)
        self.run_ops("wave-store", "--gate", "review", "--verdict", "APPROVED", code=3)

    def test_the_ui_review_waits_for_the_precheck(self):
        self.start()
        self.assertIn("comes before", self.store("ui_review", "APPROVED", code=3))

    def test_the_stage_fields_hold_the_word_of_the_worker(self):
        self.start()
        self.all_pass()
        st = self.state()["stages"]
        self.assertEqual((st["review"]["verdict"], st["ui_review"]["verdict"], st["ui_review"]["code_verdict"]), ("APPROVED",) * 3)
        self.assertEqual(self.state()["wave"]["results"]["ui_review"]["verdict"], "pass")


class WaveOwnerTest(WaveCase):
    def ended(self, **words):
        self.start()
        base = {"review": "APPROVED", "ui_code": "APPROVED", "greptile": "none", "precheck": "go", "ui_review": "APPROVED", **words}
        out = ""
        for g, w in base.items():
            out = self.store(g, w, "--line", f"line of {g}", "--report", os.path.join(self.files, f"{g}.md"))
        return out

    def test_one_card_for_several_reports(self):
        self.write(os.path.join(self.files, "review.md"), "the review text\n")
        out = self.ended(review="NEEDS_USER:", precheck="stop", ui_code="FIX:")
        word, station, page, question = [out.split(":")[0]] + [x.strip() for x in out.split(":", 1)[1].split(" | ", 2)]
        self.assertEqual((word, station), ("card", "review"))
        self.assertIn("line of precheck", question)
        text = self.read(page)
        for want in ("line of review", "the review text", "line of precheck", "line of ui_code"):
            self.assertIn(want, text)

    def test_a_card_for_one_report_shows_its_own_page(self):
        self.write(os.path.join(self.files, "review-fixes.html"), "x")
        self.assertIn(f"card: review | {os.path.join(self.files, 'review-fixes.html')} | ", self.ended(review="NEEDS_USER:"))

    def test_accept_passes_the_gates_of_the_card(self):
        self.ended(precheck="stop", ui_review="NEEDS_USER:")
        self.assertTrue(self.run_ops("wave-accept", code=0).startswith("pass"))
        self.assertEqual(self.state()["stages"]["precheck"]["passed_head"], self.head)

    def test_accept_of_a_precheck_with_no_pictures_closes_the_picture_review(self):
        self.start()
        for g, w in (("review", "APPROVED"), ("ui_code", "APPROVED"), ("greptile", "none"), ("precheck", "failed")):
            self.store(g, w, "--report", "/r/x.md")
        self.assertNotIn("passed_head", self.state()["stages"].get("ui_review", {}))
        self.run_ops("wave-accept", code=0)
        self.run_ops("wave-end", "--reason", "test")
        self.assertEqual(self.start()["open"], [])

    def test_accept_of_the_review_goes_to_the_build_with_his_words(self):
        self.ended(review="NEEDS_USER:")
        self.run_ops("wave-accept", code=6)  # as today: the reviewer writes the PR text only after its own yes
        self.assertIn("Accept as is", self.read(json.loads(self.run_ops("wave-fix", code=0))["path"]))

    def test_accept_does_not_hide_a_finding_that_needs_no_owner(self):
        self.ended(precheck="stop", ui_code="FIX:")
        self.run_ops("wave-accept", code=6)

    def test_a_review_with_no_verdict_can_not_be_accepted(self):
        self.start()
        self.store("review", "failed")
        for g, w in (("review", "failed"), ("ui_code", "APPROVED"), ("greptile", "none"), ("precheck", "go"), ("ui_review", "APPROVED")):
            self.store(g, w)
        self.run_ops("wave-accept", code=3)

    def test_check_again_opens_the_precheck_and_the_picture_review(self):
        self.ended(precheck="stop")
        self.assertIn("precheck", self.run_ops("wave-again", "--gate", "precheck", code=4))
        self.assertEqual(self.state()["wave"]["open"], ["precheck", "ui_review"])
        self.assertEqual(self.state()["wave"]["results"]["review"]["verdict"], "pass")

    def test_a_wish_during_the_wave_joins_the_one_fix_round(self):
        self.start()
        self.run_ops("wave-store", "--gate", "user_review", "--verdict", "fix", "--line", "User requested fix", "--user-text", "make it blue", code=4)
        self.run_ops("wave-store", "--gate", "user_review", "--verdict", "fix", "--line", "User requested fix", "--user-text", "and big", code=4)
        self.all_pass()
        self.run_ops("wave-result", code=6)
        text = self.read(json.loads(self.run_ops("wave-fix", "--user-text", "now", code=0))["path"])
        for want in ("make it blue", "and big", "now"):
            self.assertIn(want, text)

    def test_a_merge_ends_the_wave(self):
        self.start()
        self.run_ops("wave-end", "--reason", "merged", code=0)
        self.store("review", "FIX:", code=10)
        self.run_ops("wave-result", code=8)

    def again_with_no_pictures(self, ui_word, precheck_word, *extra):
        self.ended(precheck="stop", ui_review=ui_word)
        self.run_ops("wave-again", "--gate", "precheck", code=4)
        return self.store("precheck", precheck_word, *extra)

    def test_check_again_does_not_lose_a_finding_of_the_picture_review(self):
        self.again_with_no_pictures("FIX:", "failed")
        self.assertEqual(self.state()["wave"]["results"]["ui_review"]["verdict"], "fix")
        self.assertIn("line of ui_review", self.run_ops("wave-accept", code=6))  # he accepted the precheck, not this
        self.assertNotIn("passed_head", self.state()["stages"]["ui_review"])
        self.assertIn("ui_review.md", self.read(json.loads(self.run_ops("wave-fix", code=0))["path"]))

    def test_check_again_does_not_lose_a_question_to_the_owner(self):
        p = os.path.join(self.files, "unit-only.json")
        self.write(p, json.dumps({"cases": [{"result": "passed", "surface": "unit"}]}))
        self.assertTrue(self.again_with_no_pictures("NEEDS_USER:", "go", "--json", p).startswith("card: ui_review"))

    def test_a_new_picture_review_replaces_the_old_one_but_a_dead_one_does_not(self):
        self.again_with_no_pictures("FIX:", "go")
        self.store("ui_review", "failed", code=9)
        self.assertTrue(self.store("ui_review", "failed", code=6).startswith("fix: ui_review: line of ui_review"))
        self.run_ops("wave-end", "--reason", "test")
        self.change(lambda m: m["stages"]["precheck"].update(passed_head=None))
        self.again_with_no_pictures("FIX:", "go")
        self.store("ui_review", "APPROVED", code=0)

    def test_what_he_accepted_is_in_the_fix_request(self):
        self.ended(review="FIX:", ui_review="NEEDS_USER:")
        self.run_ops("wave-accept", code=6)
        text = self.read(json.loads(self.run_ops("wave-fix", code=0))["path"])
        want = f"accepted in a fix request (by the owner), commit {self.head[:10]}: ui_review: line of ui_review; report {os.path.join(self.files, 'ui_review.md')}. " \
            "Only this point as it was on this commit: new or worse is a finding."
        self.assertIn(want, text)
        self.assertNotIn(f"report: {os.path.join(self.files, 'ui_review.md')}", text)  # nothing to close there
        self.assertIn(want, self.read(os.path.join(self.files, "accepted.md")))  # for a round that wave-fix does not write

    def test_a_card_says_when_a_check_has_no_verdict(self):
        self.start()
        self.store("review", "failed")
        for g, w in (("review", "failed"), ("ui_code", "APPROVED"), ("greptile", "none"), ("precheck", "go"), ("ui_review", "APPROVED")):
            out = self.store(g, w, "--line", "no result after 90 min" if g == "review" else "")
        self.assertIn("review has no verdict: no result after 90 min", out)


class WaveWatchTest(WaveCase):
    def test_a_late_gate_wakes_the_coordinator(self):
        self.start()
        self.change(lambda m: m["wave"]["gates"]["review"].update(at="2026-01-01T00:00:00+00:00"))
        self.assertTrue(self.run_ops("wave-watch", "--interval", "0.05", code=5).startswith("late: review"))

    def test_it_ends_with_the_wave(self):
        self.start()
        self.run_ops("wave-end", "--reason", "merged")
        self.run_ops("wave-watch", "--interval", "0.05", code=0)


class WaveGreptileTest(WaveCase):
    def wait(self, code):
        return self.run_ops("wave-greptile", "--interval", "0.05", "--deadline", "0.1", code=code)

    def test_its_line_names_the_commit(self):
        self.start()
        self.fake_gh("echo '[[]]'\n")
        self.assertTrue(self.wait(4).endswith(f"none {self.head}"))

    def test_no_answer_of_github_is_asked_two_times(self):
        self.start()
        self.fake_gh(f"echo x >> '{self.home}.calls'; exit 1\n")
        self.assertTrue(self.wait(6).endswith(f"unknown {self.head}"))
        self.assertGreaterEqual(len(self.read(self.home + ".calls").split()), 2)

    def test_nothing_on_a_draft_is_not_a_pass_and_not_the_last_word(self):
        self.change(lambda m: m["stages"]["pr"].update(draft=True))
        self.start()
        self.store("greptile", "none")
        pr = self.state()["stages"]["pr"]
        self.assertEqual((pr["passed_head"], pr.get("greptile"), pr["greptile_draft"]), (self.head, None, True))  # passed for now
        self.fake_gh("exit 0\n")
        for g, w in (("review", "APPROVED"), ("ui_code", "APPROVED"), ("precheck", "go"), ("ui_review", "APPROVED")):
            self.store(g, w)
        self.assertTrue(self.run_ops("pr-ready", code=0).startswith("greptile"))
        self.assertIsNone(self.state()["stages"]["pr"].get("passed_head"))

    def test_nothing_on_a_normal_pr_is_the_last_word(self):
        self.start()
        self.store("greptile", "none")
        pr = self.state()["stages"]["pr"]
        self.assertEqual((pr["passed_head"], pr["greptile"]), (self.head, "none"))

    def test_ok_none_on_a_draft_is_silence(self):
        self.change(lambda m: m["stages"]["pr"].update(draft=True))
        self.start()
        self.store("greptile", "GREPTILE_OK:", "--line", "GREPTILE_OK: none — nothing there")
        pr = self.state()["stages"]["pr"]
        self.assertEqual((self.state()["wave"]["results"]["greptile"]["verdict"], pr.get("greptile"), pr["greptile_draft"]), ("none", None, True))

    def test_a_refused_wait_still_names_the_commit(self):
        self.start()
        self.change(lambda m: m.update(owner_repo="bad repo"))
        self.assertTrue(self.wait(6).endswith(f"unknown {self.head}"))

    def test_a_stacked_mission_with_the_wave_on(self):
        self.change(lambda m: (m.update(stack={"ref": "stack/m1", "on": {}}), m["stages"]["pr"].update(draft=True)))
        self.start()
        self.all_pass(but=("greptile",))
        self.store("greptile", "none", code=0)
        self.run_ops("pr-ready", code=3)
        pr = self.state()["stages"]["pr"]
        self.assertEqual((pr["passed_head"], pr["greptile_draft"], pr.get("greptile")), (self.head, True, None))  # it counts as proved
        self.fake_gh("exit 0\n")
        self.change(lambda m: (m.pop("stack"), m["stages"]["pr"].update(draft=False)))  # stack-pr --ready was first
        self.assertTrue(self.run_ops("pr-ready", code=0).startswith("greptile"))
        self.assertEqual(self.start()["open"], ["greptile"])
        self.store("greptile", "none", code=0)
        pr = self.state()["stages"]["pr"]
        self.assertEqual((pr["greptile"], pr["greptile_draft"], self.run_ops("pr-ready", code=0)), ("none", False, "ready"))

    def test_a_stacked_mission_with_the_wave_off(self):
        self.change(lambda m: (m.update(stack={"ref": "stack/m1", "on": {}}, flow={}), m["stages"]["pr"].update(draft=True)))
        self.fake_gh("echo '[[]]'\n")
        wait = lambda: self.run_ops("greptile-wait", "--interval", "0.05", "--deadline", "0.1", code=4)
        self.assertIn("GREPTILE none on a draft", wait())
        self.assertNotIn("greptile", self.state()["stages"]["pr"])
        # the PR is ready now, and an earlier round stored "none" by mistake: it is asked, not skipped
        self.change(lambda m: m["stages"]["pr"].update(draft=False, greptile="none", greptile_draft=True))
        self.assertNotIn("GREPTILE skip", wait())
        self.change(lambda m: m["stages"]["pr"].update(greptile_draft=False))
        self.assertIn("GREPTILE skip", wait())


def cases_text(n, expected="it shows"):
    return "<!-- cases:start -->\n" + "".join(
        f"### VC-0{i} case {i}\nfamily: main\nlogin: technician\nstate: open\ndata: a record\nopen: /r/<id>\nsource: ticket\nbase: fails\n"
        f"- [mobile] open it\nexpected: {expected}\n\n" for i in range(1, n + 1)) + "## Not covered\nnone\n<!-- cases:end -->\n"


class PartsTest(WaveCase):
    def setUp(self):
        super().setUp()
        self.freeze(cases_text(5))
        self.change(lambda m: (m["flow"].update(live_cases=True), m["stages"]["build"].update(live="done")))

    def freeze(self, text):
        self.write(os.path.join(self.files, "cases.md"), text)
        self.change(lambda m: m.update(cases_hash=gates.cases_hash(gates.parse_cases(text)[0])))

    def test_only_the_frozen_list_is_split(self):
        self.ops("wave-config", "live_devices=2")
        self.start()
        self.write(os.path.join(self.files, "cases.md"), cases_text(4))
        self.assertIn("cases.md changed after it was frozen", self.run_ops("precheck-split", code=5))
        self.change(lambda m: m.update(cases_hash=""))  # the live cases were dropped before the freeze: the file is nobody's list
        self.assertEqual(self.split(), [])

    def test_the_pictures_of_a_part_are_found_and_each_part_walked_the_frozen_list(self):
        self.ops("wave-config", "live_devices=2")
        self.start()
        self.split()
        frozen = self.state()["cases_hash"]

        def part(k, ids, code, sha):
            p = os.path.join(self.home, f"run{k}", "precheck.json")
            self.write(os.path.join(self.home, f"run{k}", "shot.png"), "x")
            self.write(p, json.dumps({"gate": "GREEN", "frozen": {"sha256": sha}, "cases": [{"vc": i, "id": i, "result": "passed", "picture": "shot.png"} for i in ids]}))
            return self.run_ops("precheck-part", "--part", str(k), "--json", p, "--dispatch", self.worker(f"ctx_{k}"), code=code)

        part(1, ["VC-01", "VC-03", "VC-05"], 4, frozen)
        joined = part(2, ["VC-02", "VC-04"], 0, frozen)[len("joined: "):]
        self.run_ops("precheck-verdict", "--head", self.state()["wave"]["head"], "--from", joined, code=0)
        rows = json.loads(self.read(os.path.join(self.files, "precheck-cases.json")))
        self.assertEqual({c: os.path.basename(os.path.dirname(r["picture"])) for c, r in rows.items()},
                         {"VC-01": "run1", "VC-02": "run2", "VC-03": "run1", "VC-04": "run2", "VC-05": "run1"})
        part(1, ["VC-01", "VC-03", "VC-05"], 0, "another")  # only the first part read another list
        self.assertIn("another list", self.run_ops("precheck-verdict", "--head", self.state()["wave"]["head"], "--from", joined, code=5))

    def split(self):
        return json.loads(self.run_ops("precheck-split", code=0))["parts"]

    def part(self, k, ids, code, result="passed"):
        p = os.path.join(self.home, f"run{k}", "precheck.json")
        self.write(p, json.dumps({"gate": "GREEN", "cases": [{"id": i, "title": i, "result": result} for i in ids]}))
        return self.run_ops("precheck-part", "--part", str(k), "--json", p, "--dispatch", self.worker(f"ctx_{k}"), code=code)

    def test_one_device_is_one_worker_as_today(self):
        self.start()
        self.assertEqual(self.split(), [])
        self.ops("wave-config", "live_devices=3")
        self.change(lambda m: m["wave"]["gates"]["precheck"].update(at="2026-01-01T00:00:00+00:00"))  # a new start
        self.change(lambda m: m["stages"]["precheck"].update(walk="changed"))
        self.assertEqual(self.split(), [])  # only the changed screens: the worker picks the cases

    def test_the_last_part_joins_them(self):
        self.ops("wave-config", "live_devices=2")
        self.start()
        self.assertEqual([p["cases"] for p in self.split()], ["VC-01 VC-03 VC-05", "VC-02 VC-04"])
        self.assertEqual(self.part(1, ["VC-01", "VC-03", "VC-05"], 4), "wait: part 2")
        self.assertEqual([p["done"] for p in self.split()], [True, False])  # after a restart the first part is not lost
        out = self.part(2, ["VC-02", "VC-04"], 0)
        joined = json.loads(self.read(out[len("joined: "):]))
        self.assertEqual((joined["gate"], len(joined["cases"])), ("GREEN", 5))
        self.assertEqual(self.run_ops("precheck-verdict", "--head", self.state()["wave"]["head"], "--from", out[len("joined: "):], code=0), "go: 5 passed, 0 failed, 0 not checked")
        self.store("precheck", "go", "--json", out[len("joined: "):], "--report", out[len("joined: "):], code=4)  # no one worker: --head

    def test_a_part_that_never_comes_and_a_broken_part(self):
        self.ops("wave-config", "live_devices=3")
        self.start()
        self.split()
        self.part(1, ["VC-01", "VC-04"], 4)
        broken = os.path.join(self.home, "broken.json")
        self.write(broken, "{")
        self.run_ops("precheck-part", "--part", "2", "--json", broken, "--dispatch", self.worker("ctx_b"), code=4)
        out = self.run_ops("precheck-part", "--part", "3", "--missing", "the worker stopped", code=0)
        rows = {c["id"]: c.get("reason", "") for c in json.loads(self.read(out[len("joined: "):]))["cases"]}
        self.assertEqual(rows, {"VC-01": "", "VC-04": "", "VC-02": "part 2 left no readable result", "VC-05": "part 2 left no readable result",
                                "VC-03": "the worker stopped"})

    def test_a_part_of_an_earlier_precheck_is_refused(self):
        self.ops("wave-config", "live_devices=2")
        self.start()
        self.split()
        p = os.path.join(self.home, "p.json")
        self.write(p, json.dumps({"cases": []}))
        self.run_ops("precheck-part", "--part", "1", "--json", p, "--dispatch", self.worker("ctx_old", "2026-01-01T00:00:00+00:00"), code=10)
        self.run_ops("precheck-part", "--part", "9", "--missing", "x", code=3)
        self.run_ops("wave-end", "--reason", "merged")
        self.run_ops("precheck-part", "--part", "1", "--missing", "x", code=3)

    def test_a_restart_between_the_join_and_the_store(self):
        self.ops("wave-config", "live_devices=2")
        self.start()
        self.split()
        self.part(1, ["VC-01", "VC-03", "VC-05"], 4)
        out = self.part(2, ["VC-02", "VC-04"], 0)
        self.assertEqual(json.loads(self.run_ops("precheck-split", code=0))["joined"], out[len("joined: "):])
        line = self.run_ops("wave-result", code=4)
        self.assertIn("precheck (all parts are done: store the joined result)", line)

    def test_the_card_of_a_joined_precheck_is_a_page(self):
        self.ops("wave-config", "live_devices=2")
        self.start()
        self.split()
        self.part(1, ["VC-01", "VC-03", "VC-05"], 4)
        joined = self.part(2, ["VC-02", "VC-04"], 0, result="failed")[len("joined: "):]
        for g, w in (("review", "APPROVED"), ("ui_code", "APPROVED"), ("greptile", "none")):
            self.store(g, w)
        self.store("precheck", "stop", "--json", joined, "--report", joined)
        page = self.store("ui_review", "APPROVED", code=5).split(" | ")[1]
        self.assertTrue(page.endswith("precheck-joined.md"), page)
        for want in ("RED", "| VC-02 | failed |", os.path.join(self.home, "run2")):
            self.assertIn(want, self.read(page))


class CheckWorktreeTest(WaveCase):
    """The precheck works in its own detached worktree on the head of the wave."""

    def tree(self, *args, code=0):
        out = self.run_ops("precheck-worktree", *args, code=code)
        return json.loads(out) if code == 0 else out

    def test_a_detached_worktree_on_the_head_of_the_wave(self):
        self.run_ops("precheck-worktree", code=3)  # no wave
        self.start()
        self.commit("app/lib/screens/a.dart", "later\n")
        out = self.tree()
        self.assertEqual(out["path"], os.path.join(os.path.dirname(self.wt), "m1-check-1"))
        self.assertEqual(git("-C", out["path"], "rev-parse", "HEAD").stdout.strip(), self.state()["wave"]["head"])
        self.assertEqual(git("-C", out["path"], "branch", "--show-current").stdout, "")
        self.assertEqual(out["fixes_path"], os.path.join(self.files, "precheck-fixes-1.diff"))

    def test_each_part_has_its_own_and_a_restart_gives_the_same(self):
        self.start()
        a, b = self.tree(), self.tree("--part", "2")
        self.assertNotEqual((a["path"], a["fixes_path"]), (b["path"], b["fixes_path"]))
        self.write(os.path.join(a["path"], "new.txt"), "x")  # its worker is at work
        self.assertEqual(self.tree()["path"], a["path"])
        self.write(a["fixes_path"], "")
        self.write(b["fixes_path"], "diff")
        for g, w in (("review", "APPROVED"), ("ui_code", "APPROVED"), ("greptile", "none"), ("precheck", "stop"), ("ui_review", "APPROVED")):
            self.store(g, w)
        text = self.read(json.loads(self.run_ops("wave-fix", code=0))["path"])
        self.assertIn(b["fixes_path"], text)
        self.assertNotIn(a["fixes_path"], text)  # empty: nothing to say

    def test_a_worktree_of_an_older_wave_is_used_again_only_when_it_is_clean(self):
        self.start()
        first = self.tree()["path"]
        self.run_ops("wave-end", "--reason", "test")
        self.commit("app/lib/screens/a.dart", "two\n")
        self.start()
        again = self.tree()
        self.assertEqual((again["path"], git("-C", first, "rev-parse", "HEAD").stdout.strip()), (first, self.head))
        self.write(os.path.join(first, "left.txt"), "x")
        self.run_ops("wave-end", "--reason", "test")
        self.start()
        other = self.tree()
        self.assertNotEqual(other["path"], first)
        self.assertIn(first, " ".join(other["warnings"]))
        self.assertTrue(os.path.exists(os.path.join(first, "left.txt")))

    def test_an_older_precheck_that_still_runs_is_not_disturbed(self):
        self.start()
        self.change(lambda m: m["events"].append(lane("ctx_p", "2026-01-01T00:00:00+00:00", "precheck", "gate")))
        self.tree(code=3)

    def test_remove_keeps_what_is_not_clean(self):
        self.start()
        a, b = self.tree()["path"], self.tree("--part", "2")["path"]
        self.run_ops("precheck-worktree-remove", code=3)  # the precheck runs
        self.run_ops("wave-end", "--reason", "merged")
        self.write(os.path.join(b, "left.txt"), "x")
        out = self.run_ops("precheck-worktree-remove", code=5)
        self.assertEqual((out, os.path.exists(a), os.path.exists(b)), (f"removed: {a}\nkept: {b} (not clean)", False, True))
        os.remove(os.path.join(b, "left.txt"))
        self.run_ops("precheck-worktree-remove", code=0)
        self.assertTrue(os.path.exists(self.wt))

    def test_an_empty_copy_list_is_said_one_time_for_a_mission(self):
        self.start()
        first, second = self.tree()["warnings"], self.tree("--part", "2")["warnings"]
        self.assertIn("copy list is empty", " ".join(first))
        self.run_ops("wave-end", "--reason", "test")
        self.start()
        self.assertEqual((second, self.tree()["warnings"]), ([], []))

    def test_remove_after_an_abort_with_a_dead_worker(self):
        self.start()
        path = self.tree()["path"]
        self.change(lambda m: m["events"].append(lane("ctx_p", m["wave"]["at"], "precheck", "gate")))
        self.run_ops("wave-end", "--reason", "aborted")
        self.run_ops("precheck-worktree-remove", code=3)
        self.change(lambda m: m["events"].append(lane("ctx_p", m["wave"]["at"], "precheck", "gate", "end")))  # state.py abort does this
        self.change(lambda m: m.update(stage="aborted"))
        self.assertEqual(self.run_ops("precheck-worktree-remove", code=0), f"removed: {path}")

    def test_the_copy_list(self):
        run = lambda *a: self.ops("check-worktree-config", *a)
        self.assertEqual(json.loads(run().stdout), {"copy": []})
        self.assertEqual(json.loads(run("--copy", "app/.env", "--copy", "gone.env").stdout), {"copy": ["app/.env", "gone.env"]})
        for bad in ("/etc/passwd", "../x", "", ":(top)x", ".git/config"):
            self.assertEqual(run("--copy", bad).returncode, 3, bad)
        self.assertEqual(json.loads(run().stdout)["copy"], ["app/.env", "gone.env"])
        self.commit(".gitignore", ".env\n")
        self.write(os.path.join(self.wt, "app/.env"), "KEY=topsecret\n")
        self.start()
        r = self.ops("precheck-worktree", "app", "m1")
        out = json.loads(r.stdout)
        self.assertEqual(self.read(os.path.join(out["path"], "app/.env")), "KEY=topsecret\n")
        self.assertIn("gone.env", " ".join(out["warnings"]))
        self.assertNotIn("topsecret", r.stdout + r.stderr)
        self.assertEqual(json.loads(run("--clear").stdout), {"copy": []})


class PrTest(WaveCase):
    def setUp(self):
        super().setUp()
        self.log = os.path.join(self.home, "gh.log")
        self.fake_gh(f"""for a in "$@"; do printf '%s\\n' "$a"; done >> '{self.log}'; echo --- >> '{self.log}'
[ "$2" = create ] && echo https://github.com/o/r/pull/9
exit 0
""")

    def calls(self):
        return [c.strip("\n").split("\n") for c in self.read(self.log).split("---\n") if c.strip()]

    def test_a_draft_opens_before_the_text_exists(self):
        out = json.loads(self.run_ops("pr-create", "--draft", "--scope", "core", code=0))
        self.assertEqual(out["number"], 9)
        self.assertEqual(self.calls()[0][-1], "--draft")
        self.assertIn("#ABC-1 feat(core): Add thing", self.calls()[0])
        self.assertEqual(self.run_ops("comment-check", "--name", "pr-body-rest.md", code=0), "pass")  # no word of this workflow
        self.assertTrue(self.state()["stages"]["pr"]["draft"])

    def test_one_value_makes_it_a_normal_pr(self):
        self.ops("wave-config", "draft_pr=off")
        self.run_ops("pr-create", "--draft", "--scope", "core", code=0)
        self.assertNotIn("--draft", self.calls()[0])
        self.assertFalse(self.state()["stages"]["pr"]["draft"])

    def test_a_stacked_mission_is_a_draft_for_both_ways_and_stays_one(self):
        self.ops("wave-config", "draft_pr=off")
        self.change(lambda m: m.update(stack={"ref": "stack/m1", "on": {}}))
        self.run_ops("pr-create", "--draft", "--scope", "core", code=0)
        self.run_ops("pr-create", code=0)  # the wave is off: the reviewer wrote the text before
        self.assertEqual([c[-1] for c in self.calls()], ["--draft", "--draft"])
        self.assertTrue(self.state()["stages"]["pr"]["draft"])
        self.start()
        self.all_pass()
        self.assertIn("not merged", self.ops("pr-ready", "app", "m1").stderr)

    def test_the_text_of_the_reviewer_goes_on_the_open_pr(self):
        self.write(os.path.join(self.files, "pr-body.md"), "#ABC-1 fix(core): short\n\nSummary\n")
        self.github("early", "early\n")
        self.write(os.path.join(self.files, "pr-title.txt"), "early\n")
        self.write(os.path.join(self.files, "pr-body-rest.md"), "early\n")
        self.assertEqual(self.run_ops("pr-text", "--scope", "core", code=0), "written: #ABC-1 fix(core): short")
        body = os.path.join(self.files, "pr-body-rest.md")
        self.assertEqual(self.calls()[-1], ["api", "-X", "PATCH", "repos/o/r/pulls/7", "-f", "title=#ABC-1 fix(core): short",
                                            "-F", f"body=@{body}", "--silent"])
        self.assertEqual(self.read(body), "\nSummary\n")

    def github(self, title, body, patch=0):
        p = os.path.join(self.home, "pr.json")
        self.write(p, json.dumps({"title": title, "body": body.replace("\n", "\r\n")}))
        self.fake_gh(f"""for a in "$@"; do printf '%s\\n' "$a"; done >> '{self.log}'; echo --- >> '{self.log}'
[ "$2" = create ] && echo https://github.com/o/r/pull/9
[ "$3" = PATCH ] && exit {patch}
[ "$3" = GET ] && cat '{p}'
exit 0
""")

    def patches(self):
        return sum(1 for c in self.calls() if "PATCH" in c)

    def test_a_later_pass_writes_only_a_new_text_and_never_over_a_manual_edit(self):
        body = os.path.join(self.files, "pr-body.md")
        text = lambda: self.run_ops("pr-text", "--scope", "core", code=0)
        self.run_ops("pr-create", "--draft", "--scope", "core", code=0)
        self.write(body, "#ABC-1 fix(core): one\n\nfirst\n")
        self.github("#ABC-1 feat(core): Add thing", wave.EARLY_BODY)
        self.assertTrue(text().startswith("written"))
        self.github("#ABC-1 fix(core): one", "a manual edit")
        self.assertTrue(text().startswith("same"))  # no new text of the reviewer
        self.write(body, "#ABC-1 fix(core): two\n\nsecond\n")
        self.assertEqual(text(), "kept: body (written: title)")
        self.assertNotIn("-F", self.calls()[-1])  # the body is not sent
        self.github("#ABC-1 fix(core): two", "a manual edit")
        self.assertEqual((text(), self.patches()), ("kept: body", 2))
        self.github("#ABC-1 fix(core): two", "\nfirst\n")
        self.assertTrue(text().startswith("written"))
        self.assertEqual(self.patches(), 3)

    def test_the_early_body_never_stays(self):
        self.run_ops("pr-create", "--draft", "--scope", "core", code=0)
        self.write(os.path.join(self.files, "pr-body.md"), "#ABC-1 fix(core): one\n\nfirst\n")
        self.github("my own title", wave.EARLY_BODY + "\n<!-- bot -->\na block of a bot\n")
        self.assertEqual(self.run_ops("pr-text", "--scope", "core", code=0), "kept: title (written: body)")
        call = self.calls()[-1]
        self.assertNotIn("-f", call)
        put = self.read(call[call.index("-F") + 1][len("body=@"):])
        self.assertEqual(put.split(), ["first", "<!--", "bot", "-->", "a", "block", "of", "a", "bot"])
        self.github("my own title", put)
        self.assertEqual((self.run_ops("pr-text", "--scope", "core", code=0), self.patches()), ("kept: title", 1))
        self.write(os.path.join(self.files, "pr-body.md"), "#ABC-1 fix(core): one\n\nsecond\n")
        self.assertEqual(self.run_ops("pr-text", "--scope", "core", code=0), "kept: title (written: body)")
        self.assertIn("a block of a bot", self.read(call[call.index("-F") + 1][len("body=@"):]))

    def test_a_write_that_failed_is_not_taken_for_a_manual_edit(self):
        self.run_ops("pr-create", "--draft", "--scope", "core", code=0)
        self.write(os.path.join(self.files, "pr-body.md"), "#ABC-1 fix(core): one\n\nfirst\n")
        self.github("#ABC-1 feat(core): Add thing", wave.EARLY_BODY, patch=1)
        self.run_ops("pr-text", "--scope", "core", code=1)
        self.github("#ABC-1 feat(core): Add thing", wave.EARLY_BODY)
        self.assertTrue(self.run_ops("pr-text", "--scope", "core", code=0).startswith("written"))

    def test_ready_only_after_a_pass_on_the_newest_commit(self):
        self.change(lambda m: m["stages"]["pr"].update(draft=True))
        self.start()
        self.run_ops("pr-ready", code=3)
        self.all_pass()
        self.commit("app/lib/screens/a.dart", "two\n")
        self.run_ops("pr-ready", code=3)
        self.assertFalse(os.path.exists(self.log))
        self.start()
        self.all_pass()
        self.assertEqual(self.run_ops("pr-ready", code=0), "ready")
        self.assertEqual(self.calls(), [["pr", "ready", "7", "--repo", "o/r"]])
        self.assertEqual(self.run_ops("pr-ready", code=0), "ready")  # after a restart: no second call
        self.assertEqual((len(self.calls()), self.state()["stages"]["pr"]["draft"]), (1, False))

    def test_a_silent_greptile_is_asked_again_on_the_ready_pr_and_nothing_else_runs(self):
        self.change(lambda m: m["stages"]["pr"].update(draft=True))
        self.start()
        self.all_pass(but=("greptile",))
        self.store("greptile", "none", code=0)
        self.assertTrue(self.run_ops("pr-ready", code=0).startswith("greptile"))
        self.assertTrue(self.run_ops("pr-ready", code=0).startswith("greptile"))  # after a restart: the same word
        self.assertEqual(self.start()["open"], ["greptile"])
        self.store("greptile", "none", code=0)
        self.assertEqual(self.run_ops("pr-ready", code=0), "ready")
        self.assertEqual(self.state()["stages"]["pr"]["greptile"], "none")

    def test_a_ready_that_fails_can_run_again(self):
        self.change(lambda m: m["stages"]["pr"].update(draft=True))
        self.start()
        self.all_pass()
        self.fake_gh("echo no network >&2; exit 1\n")
        self.run_ops("pr-ready", code=1)
        self.assertEqual((self.state()["stages"]["pr"]["draft"], self.state()["wave"]["end"]), (True, ""))


class WaveConfigTest(WaveCase):
    def test_defaults_set_and_bad_values(self):
        run = lambda *a: self.ops("wave-config", *a)
        self.assertEqual(json.loads(run().stdout), {"draft_pr": True, "live_devices": 1})
        self.assertEqual(json.loads(run("draft_pr=off", "live_devices=3").stdout), {"draft_pr": False, "live_devices": 3})
        self.assertEqual(json.loads(run().stdout), {"draft_pr": False, "live_devices": 3})
        for bad in ("live_devices=0", "live_devices=x", "draft_pr=maybe", "x=1"):
            self.assertEqual(run(bad).returncode, 3, bad)
        self.assertEqual(json.loads(run().stdout)["live_devices"], 3)


if __name__ == "__main__":
    unittest.main()
