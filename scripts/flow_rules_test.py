#!/usr/bin/env python3
"""Unit tests for flow_rules.py. Run from the repo root: python3 -I scripts/flow_rules_test.py -v"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import flow_rules as fr  # noqa: E402

SPEC = """## 9. Test list
A9. [HIGH] not in the section → x — other: y
## 10. Assumptions

A1. [LOW] Row height stays → 48 — why: today's value — source: ticket check default
A2. [HIGH] Buttons on the detail page → Add them to a More menu — other: Leave them out | Show them in the bar — why: the panel has them — source: INFERRED
- **A3.** [HIGH] A total of 0 shows no number — why: as the web does — source: INFERRED
## 11. Next
"""


class ChoicesTest(unittest.TestCase):
    def test_reads_topic_marked_and_other_answers(self):
        a, b = fr.spec_choices(SPEC)
        self.assertEqual(a, {"id": "A2", "topic": "Buttons on the detail page", "marked": "Add them to a More menu",
                             "others": ["Leave them out", "Show them in the bar"], "why": "the panel has them"})
        self.assertEqual((b["id"], b["topic"], b["marked"], b["others"]),
                         ("A3", "A total of 0 shows no number", "As written", []))

    def test_form_errors_name_only_the_line_that_cannot_be_answered(self):
        errors = fr.choice_form_errors(SPEC)
        self.assertEqual(len(errors), 1)
        self.assertTrue(errors[0].startswith("A3: "))
        self.assertEqual(fr.choice_form_errors("## Assumptions\nnone\n"), [])

    def test_answer_is_compared_with_the_marked_answers(self):
        c = fr.spec_choices(SPEC)
        self.assertEqual(fr.compare_answer(c, "Keep the marked answers."), {"changed": [], "text": ""})
        self.assertEqual(fr.compare_answer(c, "A2: add them to a more  menu\nA3: As written\n"), {"changed": [], "text": ""})
        got = fr.compare_answer(c, "A2: Leave them out\nA3: As written\nDo as the web does")
        self.assertEqual(got["changed"], [{"id": "A2", "topic": "Buttons on the detail page",
                                           "was": "Add them to a More menu", "now": "Leave them out"}])
        self.assertEqual(got["text"], "Do as the web does")
        self.assertEqual(fr.compare_answer(c, "A7: x")["text"], "A7: x")  # a choice we do not have is never dropped
        for word in ("ok", "Yes!", "go ahead", "Keep all."):
            self.assertEqual(fr.compare_answer(c, word), {"changed": [], "text": ""}, word)
        self.assertEqual(fr.compare_answer(c, "A2: Leave them out\nQuestion was: 2 choices")["text"], "")
        self.assertEqual(fr.compare_answer(c, "ok but keep the bar")["text"], "ok but keep the bar")

    def test_a_bundle_with_one_section_for_each_ticket(self):
        line = "{} [HIGH] Topic {} → a — other: b — why: c\n"
        text = ("## ABC-1\n### Assumptions\n" + line.format("A1.", 1) + "### Next\nA9. [HIGH] no → x — other: y\n"
                "## ABC-2\n### 4. Assumptions\n" + line.format("A2.", 2) + "## End\n")
        self.assertEqual([c["id"] for c in fr.spec_choices(text)], ["A1", "A2"])
        self.assertEqual(fr.choice_form_errors(text), [])
        self.assertIn("A1: two [HIGH] lines", fr.choice_form_errors(text.replace("A2.", "A1."))[0])


class PrecheckTest(unittest.TestCase):
    def test_no_defect_goes_on_and_lists_what_was_not_checked(self):
        v = fr.precheck_verdict({"gate": "BLOCKED", "cases": [
            {"id": "C1", "result": "pass"},
            {"id": "C2", "title": "Tablet table", "result": "blocked", "reason": "no tablet\n simulator"}],
            "unit": [{"id": "U1", "head": "pass", "base": "blocked"}],
            "notVerified": [{"item": "Android", "reason": "iOS only"}, "Dark mode"]})
        self.assertEqual(v["next"], "go")
        self.assertEqual(v["why"], "1 passed, 0 failed, 3 not checked")
        self.assertEqual(v["not_checked"], ["Tablet table — no tablet simulator", "Android — iOS only", "Dark mode"])

    def test_a_defect_stops(self):
        ok = {"id": "C1", "result": "passed"}
        for doc, words in (
            ({"cases": [ok, {"id": "C2", "expected": "The date shows", "result": "failed", "class": "unclassified"}]}, "failed: The date shows"),
            ({"cases": [ok], "unit": [{"id": "U1", "head": "failed"}]}, "unit test(s) fail on the head"),
            ({"gate": "red", "cases": [ok]}, "RED"),
            ({"gate": "BLOCKED", "cases": [{"id": "C1", "surface": "unit", "result": "not-run"}]}, "nothing was checked"),
            ({}, "nothing was checked"), (None, "nothing was checked"),
        ):
            v = fr.precheck_verdict(doc)
            self.assertEqual(v["next"], "stop", doc)
            self.assertIn(words, v["why"])

    def test_no_live_pass_is_a_setup_gap(self):
        unit = {"id": "U1", "surface": "unit", "result": "passed"}
        live = {"id": "C1", "surface": "flutter", "result": "not-run", "error": "no office login"}
        v = fr.precheck_verdict({"cases": [unit, live, {**live, "id": "C2"}]})
        self.assertEqual(v["next"], "retry")
        self.assertIn("not one of 2 live cases ran: no office login", v["why"])
        self.assertEqual(fr.precheck_verdict({"cases": [unit, live, {**live, "result": "passed"}]})["next"], "go")
        self.assertEqual(fr.precheck_verdict({"cases": [unit]})["next"], "go")  # a server change has no live case
        self.assertEqual(fr.precheck_verdict({"cases": [unit, live, {**live, "result": "failed"}]})["next"], "stop")


    def test_frozen_cases_need_a_row_and_an_older_defect_does_not_stop(self):
        frozen = [("VC-01", "Row"), ("VC-02", "Button")]
        ok = {"id": "R-C1", "vc": "VC-01", "result": "passed"}
        v = fr.precheck_verdict({"cases": [ok]}, frozen)
        self.assertEqual((v["next"], v["not_checked"]), ("go", ["VC-02 Button — no result"]))
        bad = {"id": "VC-02", "result": "failed"}
        self.assertEqual(fr.precheck_verdict({"gate": "RED", "cases": [ok, bad]}, frozen)["next"], "stop")
        v = fr.precheck_verdict({"gate": "RED", "cases": [ok, bad]}, frozen, ["VC-02"])
        self.assertEqual((v["next"], v["why"]), ("go", "1 passed, 0 failed, 0 not checked, 1 failed before AND after this change"))
        for reasons, nxt in ((["VC-02 failed"], "go"), (["case R-C2 failed: the button"], "go"), (["VC-02 failed", "unit U1 fails on head"], "stop"),
                             (["the app has a crash"], "stop"), (["VC-01 failed"], "stop")):
            doc = {"gate": "RED", "gateReasons": reasons, "cases": [ok, {"id": "R-C2", "vc": "VC-02", "result": "failed"}]}
            self.assertEqual(fr.precheck_verdict(doc, frozen, ["VC-02"])["next"], nxt, reasons)
        extra = {"id": "R-C5", "title": "VC-02 again on tablet", "result": "passed"}
        self.assertEqual(fr.precheck_verdict({"cases": [ok, extra]}, frozen)["not_checked"], ["VC-02 Button — no result"])
        self.assertEqual(fr.precheck_verdict({"cases": [extra]}, frozen)["not_checked"], ["VC-01 Row — no result"])  # no row has a vc
        own = {"id": "C9", "title": "A new defect", "result": "failed"}
        self.assertEqual(fr.precheck_verdict({"cases": [ok, bad, own]}, frozen, ["VC-02"])["next"], "stop")
        self.assertEqual([fr.vc_of(c) for c in (ok, bad, own, {"title": "VC-07 x"}, {"id": "VC-1a"})],
                         ["VC-01", "VC-02", "", "VC-07", ""])

    def test_open_items_with_a_dash_in_the_name(self):
        old = ["Sort — newest first — no data", "Tab — photo — no login", "Tab — note"]
        doc = {"cases": [{"title": "Sort — newest first", "result": "passed"}]}
        self.assertEqual(fr.still_not_checked(old, doc, ["Tab — photo — no login"]), ["Tab — note", "Tab — photo — no login"])


class GatesAgainTest(unittest.TestCase):
    def test_file_kinds(self):
        for path, kind in (
            ("app/lib/tasks/widgets/task_row.dart", "ui"), ("app/lib/tasks/task_rules.dart", "logic"),
            ("app/lib/tasks/screens/task_screen_provider.dart", "logic"), ("app/lib/tasks/row.dart", "logic"),
            ("web/src/Row.tsx", "ui"), ("app/test/widgets/row_test.dart", "tests"),
            ("docs/superpowers/specs/x.md", "docs"), ("pubspec.yaml", "logic"), ("app/lib/auth/widgets/login.dart", "logic"),
            ("docs/plans/a.spec.yaml", "docs"), ("README.md", "docs"), ("requirements.txt", "logic"), ("CMakeLists.txt", "logic"),
            ("web/src/docs/Viewer.tsx", "ui"), ("lib/docs/upload_service.dart", "logic"), ("content/pricing.mdx", "logic"),
            ("skills/pipeline/SKILL.md", "logic"), ("CLAUDE.md", "logic"), ("docs/openapi.yaml", "logic"),
            (".github/copilot-instructions.md", "logic"), ("web/src/content/pricing.md", "logic"), ("toolkit/rules/x.md", "logic"),
        ):
            self.assertEqual(fr.file_kind(path), kind, path)

    def test_the_strongest_change_wins(self):
        ui, doc, test, logic = "a/widgets/x.dart", "docs/x.md", "a/test/x_test.dart", "a/lib/x.dart"
        self.assertEqual(fr.change_kind([]), "nothing")
        self.assertEqual(fr.change_kind([doc]), "docs")
        self.assertEqual(fr.change_kind([doc, test]), "tests")
        self.assertEqual(fr.change_kind([], merges=1), "merge")
        self.assertEqual(fr.change_kind([doc, test], merges=1), "merge")
        self.assertEqual(fr.change_kind([ui, doc], merges=1), "ui")
        self.assertEqual(fr.change_kind([ui, logic]), "logic")

    def test_table_of_the_design(self):
        gates = ("review", "greptile", "precheck", "ui_review", "owner_page")
        table = {
            "nothing": ("skip",) * 5, "docs": ("skip",) * 5,
            "merge": ("all", "skip", "skip", "skip", "skip"), "tests": ("all", "skip", "skip", "skip", "skip"),
            "ui": ("all", "all", "changed", "all", "all"), "logic": ("all",) * 5,
        }
        for kind, row in table.items():
            self.assertEqual(tuple(fr.gate_rule(g, kind) for g in gates), row, kind)


class ProvedHeadTest(unittest.TestCase):
    """proved_head: the head on which every gate that the mission needs has passed."""

    def m(self, head="h1", **stages):
        st = {"review": {"passed_head": head}, "pr": {"passed_head": head}, "precheck": {"passed_head": head},
              "ui_review": {"passed_head": head, "code_passed_head": head}, "handoff": {"passed_head": head}}
        for name, change in stages.items():
            st[name] = {**st[name], **change}
        return {"stage": "ready", "ticket": "T-1", "risk_tier": "full", "stages": st}

    def test_every_gate_on_one_head(self):
        self.assertEqual(fr.proved_head(self.m()), "h1")
        self.assertEqual(fr.proved_head({}), "")

    def test_one_gate_that_did_not_pass_or_still_runs(self):
        for name in ("review", "pr", "precheck", "handoff"):
            self.assertEqual(fr.proved_head(self.m(**{name: {"passed_head": ""}})), "", name)
            self.assertEqual(fr.proved_head(self.m(**{name: {"started_head": "h1"}})), "", name)
        self.assertEqual(fr.proved_head(self.m(ui_review={"code_started_head": "h1"})), "")

    def test_a_mission_that_went_back_or_ended(self):
        for change in ({"stage": "build"}, {"stage": "aborted"}, {"stage": "done"}, {"pr_closed": True}, {"choices_pending": "A2: x"}):
            self.assertEqual(fr.proved_head({**self.m(), **change}), "", change)

    def test_gates_that_the_mission_does_not_need(self):
        self.assertEqual(fr.proved_head({**self.m(precheck={"passed_head": ""}), "ticket": ""}), "h1")
        fast = {**self.m(handoff={"passed_head": "", "status": "skipped"}), "risk_tier": "fast"}
        self.assertEqual(fr.proved_head(fast), "h1")
        fast["stages"]["handoff"]["status"] = "pending"  # a new round: step 8b.2 did not decide yet
        self.assertEqual(fr.proved_head(fast), "")
        no_ui = {"passed_head": "", "code_passed_head": ""}
        self.assertEqual(fr.proved_head(self.m(ui_review={**no_ui, "status": "skipped"})), "h1")
        self.assertEqual(fr.proved_head(self.m(ui_review={**no_ui, "status": "pending"})), "")

    def test_one_ui_check_can_stand_for_the_other(self):
        # step 8b.1c: no new screenshot and the check from the code passed -> done without a pass of its own
        self.assertEqual(fr.proved_head(self.m(ui_review={"passed_head": "", "status": "done"})), "h1")
        self.assertEqual(fr.proved_head(self.m(ui_review={"passed_head": "", "status": "waiting_user"})), "")
        self.assertEqual(fr.proved_head(self.m(ui_review={"code_passed_head": "h0"})), "h1")  # no code check once a PR is open

    def test_an_older_pass_counts_only_when_it_still_covers_the_head(self):
        m = self.m(review={"passed_head": "h2"})
        self.assertEqual(fr.proved_head(m), "")
        self.assertEqual(fr.proved_head(m, lambda gate, seen, head: (seen, head) == ("h1", "h2")), "h2")
        self.assertEqual(fr.proved_head(m, lambda gate, seen, head: gate != "precheck" and (seen, head) == ("h1", "h2")), "")


if __name__ == "__main__":
    unittest.main()
