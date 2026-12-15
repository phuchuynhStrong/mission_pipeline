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


if __name__ == "__main__":
    unittest.main()
