"""Tests for wave.py. Run from the repo root: python3 -I scripts/wave_test.py -v

The rules run without files. The commands run on a temp repo with a temp HOME and a fake `gh` (OpsCase).
"""
import os, sys, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import wave  # noqa: E402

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
        self.assertEqual([wave.belongs(m, a_wave(), d) for d in ("old", "new", "unknown", "")], [False, True, False, False])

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


if __name__ == "__main__":
    unittest.main()
