#!/usr/bin/env python3
"""Unit and CLI integration tests for quality_gates.py and mission_ops.py spec-check/diff-check/lessons."""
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


if __name__ == "__main__":
    unittest.main()
