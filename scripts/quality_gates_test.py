#!/usr/bin/env python3
"""Unit and CLI integration tests for quality_gates.py and mission_ops.py spec-check/diff-check/lessons."""
import datetime as dt
import json
import os
import subprocess
import sys
import tempfile
import unittest

SCRIPTS = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, SCRIPTS)
import quality_gates  # noqa: E402


def git(repo, *args):
    r = subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True, check=True)
    return r.stdout.strip()


class SpecCheckTest(unittest.TestCase):
    def test_valid_spec_with_acs_and_tagged_assumptions(self):
        with tempfile.TemporaryDirectory() as td:
            sp = os.path.join(td, "spec.md")
            with open(sp, "w") as f:
                f.write(
                    "## Goal\nFix grouping.\n\n"
                    "## Scope and non-goals\nField App.\n\n"
                    "## Acceptance criteria\n"
                    "- AC-1: Select All shows under Group by None.\n"
                    "- AC-2: Item tasks indent 16px under parent.\n\n"
                    "## Design\nUse nested list.\n\n"
                    "## UI\nState matrix: empty, loading, error, group by none, indent 16px.\n\n"
                    "## Edge cases\nEmpty list.\n\n"
                    "## Test list\nUnit tests for grouping.\n\n"
                    "## Assumptions\n"
                    "A1. [LOW] Keep default sort order — why: matches sibling — source: ticket\n"
                    "A2. [HIGH] Hide Select All when list is empty — why: cleaner UX — source: INFERRED\n"
                )
            res = quality_gates.check_spec(sp)
            self.assertTrue(res["ok"])
            self.assertEqual(res["errors"], [])
            self.assertEqual(res["ac_ids"], ["AC-1", "AC-2"])
            self.assertEqual(res["assumptions_count"], 2)
            self.assertEqual(len(res["high_risk_assumptions"]), 1)
            self.assertEqual(res["high_risk_assumptions"][0]["id"], "A2")

    def test_missing_sections_and_untagged_assumption(self):
        with tempfile.TemporaryDirectory() as td:
            sp = os.path.join(td, "spec.md")
            with open(sp, "w") as f:
                f.write("## Goal\nJust a goal.\n\n## Assumptions\nA1. Pick blue — why: nice — source: INFERRED\n")
            res = quality_gates.check_spec(sp)
            self.assertFalse(res["ok"])
            err_codes = {e["code"] for e in res["errors"]}
            self.assertIn("SPEC-SECTION-MISSING", err_codes)
            warn_codes = {w["code"] for w in res["warnings"]}
            self.assertIn("SPEC-NO-AC", warn_codes)
            self.assertIn("SPEC-ASSUMPTION-UNTAGGED", warn_codes)


class DiffCheckTest(unittest.TestCase):
    def _init_repo(self, td):
        git(td, "init", "-b", "main")
        git(td, "config", "user.email", "test@example.com")
        git(td, "config", "user.name", "Test")
        os.makedirs(os.path.join(td, "lib"), exist_ok=True)
        os.makedirs(os.path.join(td, "test"), exist_ok=True)
        with open(os.path.join(td, "lib", "app.dart"), "w") as f:
            f.write("int add(int a, int b) => a + b;\n")
        git(td, "add", ".")
        git(td, "commit", "-m", "initial")
        git(td, "checkout", "-b", "feature/demo")

    def test_clean_diff_with_tests_passes(self):
        with tempfile.TemporaryDirectory() as td:
            self._init_repo(td)
            with open(os.path.join(td, "lib", "app.dart"), "w") as f:
                f.write("int add(int a, int b) => a + b;\nint mul(int a, int b) => a * b;\n")
            with open(os.path.join(td, "test", "app_test.dart"), "w") as f:
                f.write("void main() {}\n")
            git(td, "add", ".")
            git(td, "commit", "-m", "#WBS-1 feat(math): add multiply")
            res = quality_gates.check_diff(td, "main")
            self.assertTrue(res["ok"])
            self.assertEqual(res["errors"], [])
            self.assertEqual(res["warnings"], [])
            self.assertEqual(res["stats"]["prod_files"], 1)
            self.assertEqual(res["stats"]["test_files"], 1)

    def test_catches_debug_print_workflow_leak_and_missing_tests(self):
        with tempfile.TemporaryDirectory() as td:
            self._init_repo(td)
            with open(os.path.join(td, "lib", "app.dart"), "w") as f:
                f.write(
                    "int add(int a, int b) {\n"
                    "  debugPrint('hi');\n"
                    "  // TODO: clean up for mission_pipeline\n"
                    "  return a + b;\n"
                    "}\n"
                )
            git(td, "add", ".")
            git(td, "commit", "-m", "#WBS-1 fix(math): update")
            res = quality_gates.check_diff(td, "main")
            self.assertFalse(res["ok"])
            ec = {e["code"] for e in res["errors"]}
            wc = {w["code"] for w in res["warnings"]}
            self.assertIn("DEBUG-PRINT", ec)
            self.assertIn("DIFF-WORKFLOW-LEAK", ec)
            self.assertIn("TODO-LEFT", wc)
            self.assertIn("DIFF-NO-TESTS", wc)
            md = quality_gates.format_diff_check_md(res)
            self.assertIn("FAIL", md)
            self.assertIn("DEBUG-PRINT", md)


class SpecFormatTest(unittest.TestCase):
    def spec(self, text):
        with tempfile.NamedTemporaryFile("w", suffix=".md", delete=False) as f:
            f.write(text)
        self.addCleanup(os.unlink, f.name)
        return quality_gates.check_spec(f.name)

    def test_numbered_headings_and_bundle_acs_are_read(self):
        res = self.spec(
            "## 1. Goal\nG\n## 2. Scope and non-goals\nS\n## 5. Design\nD\n## 8. Edge cases\nE\n## 9. Test list\nT\n"
            "- AC-ABC-12-3: one\n- AC-12-4: two\n- AC-5: three\n"
            "## 10. Assumptions\n\nA1. [LOW] a — why: x\n- **A2.** [HIGH] b — why: y\n**A3**: [HIGH] c\n"
        )
        self.assertEqual(res["errors"], [])
        self.assertEqual(res["ac_ids"], ["AC-ABC-12-3", "AC-12-4", "AC-5"])
        self.assertEqual(res["assumptions_count"], 3)
        self.assertEqual([a["id"] for a in res["high_risk_assumptions"]], ["A2", "A3"])

    def test_names_of_local_files_are_flagged(self):
        res = self.spec("## Goal\nG\n## Assumptions\nA1. [LOW] x — source: validate.md default\n")
        self.assertIn("SPEC-LOCAL-REF", [w["code"] for w in res["warnings"]])
        res = self.spec("## Goal\nG\n## Assumptions\nA1. [LOW] x — source: ticket check default; lib/validate.dart:3\n")
        self.assertNotIn("SPEC-LOCAL-REF", [w["code"] for w in res["warnings"]])


class ReportFindingsTest(unittest.TestCase):
    def test_reads_every_shape_the_reviewers_write(self):
        text = (
            "## Verdict: NEEDS_USER — 1 DECISION, 1 FIX\n"
            "| F9 [FIX] old one | CLOSED | gone |\n"
            "- F8 [FIX] the old spacing defect — CLOSED (round 2)\n"
            "### F1 [FIX] Wide grid — the values are cut by the cell — `lib/a.dart:12`\n"
            "### D1 — DECISION: the count follows the search\n"
            "### FIX-2 — row dates skip the account time zone\n"
            "- **F3 [FIX] `lib/b.dart:4`: the Back button skips the save check.** VERIFIED\n"
            "### LOW\n- L1 a long name of a low finding\n"
        )
        self.assertEqual(quality_gates.report_findings(text), [
            "Wide grid — the values are cut by the cell",
            "the count follows the search",
            "row dates skip the account time zone",
            "the Back button skips the save check. VERIFIED",
        ])

    def test_reads_findings_under_a_bare_severity_heading(self):
        text = (
            "## Findings\n### FIX\n**F1. Export folders are always the default** — `lib/x.dart:93`\n"
            "- F2: five callers give no parent name\n- a note that is not a finding\n"
            "### LOW\n**F3. A tighter name for the helper**\n## AC traceability\n- F4: not a finding here\n"
        )
        self.assertEqual(quality_gates.report_findings(text),
                         ["Export folders are always the default", "five callers give no parent name"])

    def test_closed_is_a_status_only_in_a_status_place(self):
        text = (
            "### F1 [FIX] The dialog is not closed on cancel\n### F2 [FIX] An accepted offer can still be edited\n"
            "### F3 [FIX] The owner-accepted subset is not in the spec\n"
            "- F4 [DECISION → closed] buttons under 44 pt\n- F5 [DECISION, closed in round 2] buttons again\n"
            "### F8 [FIX] In a list, closed rows still show the Add button\n- F9 [FIX] Search reads old rows. Closed in round 2.\n"
            "- F6 [DECISION] normal button for a delete — ACCEPTED for this PR\n### F7 (round 1) [FIX] raw data → CLOSED\n"
        )
        self.assertEqual(quality_gates.report_findings(text), [
            "The dialog is not closed on cancel", "An accepted offer can still be edited",
            "The owner-accepted subset is not in the spec", "In a list, closed rows still show the Add button"])

    def test_no_findings(self):
        self.assertEqual(quality_gates.report_findings("## FIX\nnone\n## DECISION\nnone\n"), [])
        self.assertEqual(quality_gates.report_findings(""), [])


class LessonsTest(unittest.TestCase):
    NOW = dt.datetime(2026, 12, 22, tzinfo=dt.timezone.utc)

    def lessons(self, *rows, **kw):
        with tempfile.TemporaryDirectory() as home:
            with open(os.path.join(home, "gate-blocks.jsonl"), "w") as f:
                for r in rows:
                    f.write(json.dumps({"slug": "APP", "gate": "review", "at": "2026-12-20T10:00:00+0700", **r}) + "\n")
            return quality_gates.build_lessons(home, "APP", now=self.NOW, **kw)

    def test_says_what_was_wrong_not_who_decided(self):
        res = self.lessons(
            {"ticket": "A-1", "line": "review NEEDS_USER: owner chose Fix", "findings": ["the sheet loses the note"]},
            {"ticket": "A-2", "line": "advisor: Fix. I read the review"},
            {"ticket": "A-3", "line": "PR #2600 merge conflict with VNEXT_DEV after PR #2598"},
            {"ticket": "A-4", "line": "dev precheck BLOCKED; fixes diff /x/precheck-fixes.diff"},
            {"ticket": "A-5", "line": "a start date is one day late after save"},
            {"ticket": "A-6", "line": "dev precheck BLOCKED: C8 failed (rows show no date); fixes diff /x/y.diff"},
            {"ticket": "A-7", "line": "risk High: two stale-response defects; merge conflict with base"},
        )
        self.assertEqual((res["count"], res["lessons"]), (7, 4))
        self.assertIn("(A-6): C8 failed (rows show no date)\n", res["markdown"])
        self.assertIn("(A-7): two stale-response defects\n", res["markdown"])
        self.assertIn("(A-1): the sheet loses the note", res["markdown"])
        self.assertIn("(A-5): a start date is one day late after save", res["markdown"])
        for noise in ("owner chose", "advisor", "conflict", "fixes diff"):
            self.assertNotIn(noise, res["markdown"])

    def test_old_row_reads_its_report_and_old_blocks_expire(self):
        with tempfile.TemporaryDirectory() as d:
            rp = os.path.join(d, "review.md")
            with open(rp, "w") as f:
                f.write("### F1 [FIX] the filter page turns the button off with no reason\n")
            res = self.lessons(
                {"ticket": "A-1", "line": "owner: Fix", "report": rp},
                {"ticket": "A-2", "line": "a defect from long ago", "at": "2026-10-01T10:00:00+0700"},
            )
        self.assertEqual(res["count"], 1)
        self.assertIn("the filter page turns the button off with no reason", res["markdown"])
        self.assertNotIn("long ago", res["markdown"])

    def test_limit_keeps_the_newest(self):
        res = self.lessons({"line": "older defect of the board"}, {"line": "newer defect of the board"}, limit=1)
        self.assertIn("newer defect", res["markdown"])
        self.assertNotIn("older defect", res["markdown"])


class LessonsAndCliTest(unittest.TestCase):
    def test_lessons_and_mission_ops_cli(self):
        with tempfile.TemporaryDirectory() as home, tempfile.TemporaryDirectory() as repo:
            git(repo, "init", "-b", "main")
            git(repo, "config", "user.email", "test@example.com")
            git(repo, "config", "user.name", "Test")
            sp = os.path.join(repo, "spec.md")
            with open(sp, "w") as f:
                f.write(
                    "## Goal\nG\n## Scope\nS\n## Design\nD\n## Edge cases\nE\n## Test list\nT\n## Assumptions\n"
                    "A1. [LOW] ok — why: x — source: ticket\n- AC-1: works\n"
                )
            git(repo, "add", ".")
            git(repo, "commit", "-m", "init")
            with open(os.path.join(home, "gate-blocks.jsonl"), "w") as f:
                f.write(json.dumps({
                    "at": "2026-12-10T02:00:00+07:00",
                    "slug": "APP",
                    "id": "wbs-1",
                    "ticket": "WBS-1",
                    "gate": "review",
                    "line": "Select All missing under Group by None",
                }) + "\n")
                f.write(json.dumps({
                    "at": "2026-12-10T02:00:00+07:00",
                    "slug": "OTHER",
                    "id": "wbs-2",
                    "ticket": "WBS-2",
                    "gate": "greptile",
                    "line": "Other repo issue",
                }) + "\n")
            env = {**os.environ, "PIPELINE_HOME": home}
            subprocess.run(
                [sys.executable, "-I", os.path.join(SCRIPTS, "state.py"), "new", "APP", "wbs-9",
                 "--ticket", "WBS-9", "--title", "Demo", "--repo", repo, "--base-branch", "main", "--run-id", "run_1"],
                env=env, check=True, capture_output=True,
            )
            subprocess.run(
                [sys.executable, "-I", os.path.join(SCRIPTS, "state.py"), "set", "APP", "wbs-9",
                 f"stages.spec.path={sp}", f"stages.worktree.path={repo}"],
                env=env, check=True, capture_output=True,
            )

            # spec-check
            r_sc = subprocess.run(
                [sys.executable, "-I", os.path.join(SCRIPTS, "mission_ops.py"), "spec-check", "APP", "wbs-9"],
                env=env, capture_output=True, text=True,
            )
            self.assertEqual(r_sc.returncode, 0, r_sc.stderr)
            sc_out = json.loads(r_sc.stdout)
            self.assertTrue(sc_out["ok"])
            self.assertEqual(sc_out["ac_count"], 1)

            # lessons
            r_ls = subprocess.run(
                [sys.executable, "-I", os.path.join(SCRIPTS, "mission_ops.py"), "lessons", "APP", "wbs-9", "--days", "3650"],
                env=env, capture_output=True, text=True,
            )
            self.assertEqual(r_ls.returncode, 0, r_ls.stderr)
            ls_out = json.loads(r_ls.stdout)
            self.assertEqual(ls_out["count"], 1)
            with open(ls_out["path"]) as f:
                md = f.read()
            self.assertIn("Select All missing under Group by None", md)
            self.assertNotIn("Other repo issue", md)

            # diff-check
            r_dc = subprocess.run(
                [sys.executable, "-I", os.path.join(SCRIPTS, "mission_ops.py"), "diff-check", "APP", "wbs-9"],
                env=env, capture_output=True, text=True,
            )
            self.assertEqual(r_dc.returncode, 0, r_dc.stderr)
            dc_out = json.loads(r_dc.stdout)
            self.assertTrue(dc_out["ok"])

            # escalate + escalate-reply multi-turn thread
            r_es = subprocess.run(
                [sys.executable, "-I", os.path.join(SCRIPTS, "state.py"), "escalate", "APP", "wbs-9",
                 "--station", "risk_gate", "--question", "Risk Medium: check owner page",
                 "--option", "I will merge", "--option", "Fix first"],
                env=env, capture_output=True, text=True, check=True,
            )
            iid = r_es.stdout.strip()
            reply_file = os.path.join(home, "reply.md")
            with open(reply_file, "w") as f:
                f.write("Verified line 42: null guard is safe.")
            r_rp = subprocess.run(
                [sys.executable, "-I", os.path.join(SCRIPTS, "state.py"), "escalate-reply", iid,
                 "--role", "agent", "--file", reply_file],
                env=env, capture_output=True, text=True, check=True,
            )
            self.assertTrue(r_rp.stdout.strip().startswith("msg-"))
            with open(os.path.join(home, "escalations", f"{iid}.json")) as f:
                item = json.load(f)
            self.assertEqual(item["status"], "open")
            self.assertFalse(item["discussing"])
            self.assertEqual(len(item["thread"]), 1)
            self.assertEqual(item["thread"][0]["role"], "agent")
            self.assertIn("Verified line 42", item["thread"][0]["text"])

            # mission-reply multi-turn thread on the mission itself
            m_reply_file = os.path.join(home, "mission-reply.md")
            with open(m_reply_file, "w") as f:
                f.write("Precheck ran all 12 tests; zero flakes.")
            r_mr = subprocess.run(
                [sys.executable, "-I", os.path.join(SCRIPTS, "state.py"), "mission-reply", "APP", "wbs-9",
                 "--role", "agent", "--file", m_reply_file],
                env=env, capture_output=True, text=True, check=True,
            )
            self.assertTrue(r_mr.stdout.strip().startswith("msg-"))
            with open(os.path.join(home, "APP", "wbs-9.json")) as f:
                m_after = json.load(f)
            self.assertFalse(m_after["discussing"])
            self.assertEqual(len(m_after["thread"]), 1)
            self.assertEqual(m_after["thread"][0]["role"], "agent")
            self.assertIn("zero flakes", m_after["thread"][0]["text"])

    def test_fast_lane_evaluate_and_auto_promotion(self):
        # Under limits and no protected path -> stays fast
        ok = quality_gates.evaluate_fast_lane([
            {"path": "docs/superpowers/specs/2026-12-15-x.md", "added": 300, "deleted": 0},
            {"path": "src/util.py", "added": 20, "deleted": 5},
            {"path": "src/util_test.py", "added": 40, "deleted": 0},
        ])
        self.assertFalse(ok["promote"])
        self.assertEqual(ok["code_files"], 2)
        self.assertEqual(ok["code_lines"], 65)

        # Exceeds line cap -> promotes
        big = quality_gates.evaluate_fast_lane([{"path": "src/a.py", "added": 160, "deleted": 0}])
        self.assertTrue(big["promote"])
        self.assertTrue(any("150" in r for r in big["reasons"]))

        # Exceeds file cap -> promotes
        many = quality_gates.evaluate_fast_lane([{"path": f"src/f{i}.py", "added": 5, "deleted": 0} for i in range(5)])
        self.assertTrue(many["promote"])
        self.assertTrue(any("files changed" in r for r in many["reasons"]))

        # Protected path -> promotes even with 1 line
        prot = quality_gates.evaluate_fast_lane([{"path": "src/auth/login.py", "added": 1, "deleted": 0}])
        self.assertTrue(prot["promote"])
        self.assertEqual(prot["protected_files"], ["src/auth/login.py"])

        # CLI end-to-end: fast mission auto-promotes on protected path diff-check and on gate-block
        with tempfile.TemporaryDirectory() as td:
            home = os.path.join(td, "home")
            repo = os.path.join(td, "repo")
            os.makedirs(home)
            os.makedirs(repo)
            env = {**os.environ, "PIPELINE_HOME": home}
            subprocess.run(["git", "init", "-b", "main"], cwd=repo, check=True, capture_output=True)
            subprocess.run(["git", "config", "user.email", "t@t"], cwd=repo, check=True)
            subprocess.run(["git", "config", "user.name", "t"], cwd=repo, check=True)
            with open(os.path.join(repo, "a.py"), "w") as f:
                f.write("x = 1\n")
            subprocess.run(["git", "add", "."], cwd=repo, check=True)
            subprocess.run(["git", "commit", "-m", "init"], cwd=repo, check=True, capture_output=True)
            subprocess.run(["git", "checkout", "-b", "feature/fast-1"], cwd=repo, check=True, capture_output=True)
            os.makedirs(os.path.join(repo, "auth"), exist_ok=True)
            with open(os.path.join(repo, "auth", "token.py"), "w") as f:
                f.write("TOKEN_TTL = 30\n")
            with open(os.path.join(repo, "auth", "token_test.py"), "w") as f:
                f.write("assert True\n")
            subprocess.run(["git", "add", "."], cwd=repo, check=True)
            subprocess.run(["git", "commit", "-m", "feat: token"], cwd=repo, check=True, capture_output=True)

            subprocess.run(
                [sys.executable, "-I", os.path.join(SCRIPTS, "state.py"), "new", "APP", "fast-1",
                 "--run-id", "run_1", "--repo", repo, "--base-branch", "main", "--risk-tier", "fast"],
                env=env, check=True, capture_output=True,
            )
            subprocess.run(
                [sys.executable, "-I", os.path.join(SCRIPTS, "state.py"), "set", "APP", "fast-1",
                 f"stages.worktree.path={repo}"],
                env=env, check=True, capture_output=True,
            )
            r = subprocess.run(
                [sys.executable, "-I", os.path.join(SCRIPTS, "mission_ops.py"), "diff-check", "APP", "fast-1"],
                env=env, capture_output=True, text=True, check=True,
            )
            out = json.loads(r.stdout)
            self.assertTrue(out["promoted_to_full"])
            with open(os.path.join(home, "APP", "fast-1.json")) as f:
                m = json.load(f)
            self.assertEqual(m["risk_tier"], "full")
            self.assertTrue(any("promoted to full lane" in e["text"] for e in m["events"]))

            # Also verify gate-block promotes a fast mission
            subprocess.run(
                [sys.executable, "-I", os.path.join(SCRIPTS, "state.py"), "new", "APP", "fast-2",
                 "--run-id", "run_1", "--repo", repo, "--base-branch", "main", "--risk-tier", "fast"],
                env=env, check=True, capture_output=True,
            )
            r_gb = subprocess.run(
                [sys.executable, "-I", os.path.join(SCRIPTS, "mission_ops.py"), "gate-block", "APP", "fast-2",
                 "--gate", "review", "--line", "missing null guard"],
                env=env, capture_output=True, text=True, check=True,
            )
            self.assertTrue(json.loads(r_gb.stdout)["promoted_to_full"])
            with open(os.path.join(home, "APP", "fast-2.json")) as f:
                m2 = json.load(f)
            self.assertEqual(m2["risk_tier"], "full")

    def test_bundle_commit_checks(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = os.path.join(tmp, "repo")
            os.makedirs(repo)
            subprocess.run(["git", "-C", repo, "init", "-b", "main"], check=True, capture_output=True)
            subprocess.run(["git", "-C", repo, "config", "user.email", "t@t.com"], check=True)
            subprocess.run(["git", "-C", repo, "config", "user.name", "Test"], check=True)
            with open(os.path.join(repo, "README.md"), "w") as f:
                f.write("init\n")
            subprocess.run(["git", "-C", repo, "add", "."], check=True)
            subprocess.run(["git", "-C", repo, "commit", "-m", "init"], check=True, capture_output=True)
            subprocess.run(["git", "-C", repo, "checkout", "-b", "feature/bundle"], check=True, capture_output=True)

            # Docs commit should be ignored by bundle commit tag checks
            with open(os.path.join(repo, "spec.md"), "w") as f:
                f.write("spec\n")
            subprocess.run(["git", "-C", repo, "add", "."], check=True)
            subprocess.run(["git", "-C", repo, "commit", "-m", "docs(area): add spec and plan (#WBS-101 #WBS-102)"], check=True, capture_output=True)

            # Clean per-ticket commits
            with open(os.path.join(repo, "a.dart"), "w") as f:
                f.write("int a = 1;\n")
            subprocess.run(["git", "-C", repo, "add", "."], check=True)
            subprocess.run(["git", "-C", repo, "commit", "-m", "#WBS-101 fix(area): fix a"], check=True, capture_output=True)

            with open(os.path.join(repo, "b.dart"), "w") as f:
                f.write("int b = 2;\n")
            subprocess.run(["git", "-C", repo, "add", "."], check=True)
            subprocess.run(["git", "-C", repo, "commit", "-m", "#WBS-102 fix(area): fix b"], check=True, capture_output=True)

            res = quality_gates.check_diff(repo, "main", tickets=["WBS-101", "WBS-102"])
            codes = [w["code"] for w in res["warnings"]]
            self.assertNotIn("DIFF-BUNDLE-COMMIT-UNTAGGED", codes)
            self.assertNotIn("DIFF-BUNDLE-COMMIT-MIXED", codes)
            self.assertNotIn("DIFF-BUNDLE-TICKET-MISSING", codes)
            self.assertEqual(res["stats"]["bundle_commits"]["per_ticket"], {"WBS-101": 1, "WBS-102": 1})

            # Add an untagged commit and a mixed commit, and check missing WBS-103
            with open(os.path.join(repo, "c.dart"), "w") as f:
                f.write("int c = 3;\n")
            subprocess.run(["git", "-C", repo, "add", "."], check=True)
            subprocess.run(["git", "-C", repo, "commit", "-m", "chore: untagged tweak"], check=True, capture_output=True)

            with open(os.path.join(repo, "d.dart"), "w") as f:
                f.write("int d = 4;\n")
            subprocess.run(["git", "-C", repo, "add", "."], check=True)
            subprocess.run(["git", "-C", repo, "commit", "-m", "#WBS-101 #WBS-102 fix(area): mixed"], check=True, capture_output=True)

            res2 = quality_gates.check_diff(repo, "main", tickets=["WBS-101", "WBS-102", "WBS-103"])
            codes2 = [w["code"] for w in res2["warnings"]]
            self.assertIn("DIFF-BUNDLE-COMMIT-UNTAGGED", codes2)
            self.assertIn("DIFF-BUNDLE-COMMIT-MIXED", codes2)
            self.assertIn("DIFF-BUNDLE-TICKET-MISSING", codes2)


if __name__ == "__main__":
    unittest.main()
