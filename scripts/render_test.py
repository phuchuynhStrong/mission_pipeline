"""Tests for scripts/render.py. Run from repo root: python3 -I scripts/render_test.py -v"""
import json
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import render  # noqa: E402


def _proc(returncode=0, stdout="", stderr=""):
    return subprocess.CompletedProcess(args=[], returncode=returncode, stdout=stdout, stderr=stderr)


class RenderTest(unittest.TestCase):
    def test_parse_node_version(self):
        self.assertEqual(render.parse_node_version("v24.4.1\n"), (24, 4, 1))
        self.assertEqual(render.parse_node_version("20.11.0"), (20, 11, 0))
        self.assertIsNone(render.parse_node_version("invalid"))

    def test_resolve_ak_render_precedence(self):
        cmd, mode = render.resolve_ak_render(env={"AK_RENDER_BIN": "/custom/ak-render"}, which=lambda _: None)
        self.assertEqual((cmd, mode), (["/custom/ak-render"], "env"))

        cmd, mode = render.resolve_ak_render(env={}, which=lambda b: "/usr/local/bin/ak-render" if b == "ak-render" else None)
        self.assertEqual((cmd, mode), (["/usr/local/bin/ak-render"], "global"))

        cmd, mode = render.resolve_ak_render(env={}, which=lambda b: "/usr/local/bin/npx" if b == "npx" else None)
        self.assertEqual((cmd, mode), (["/usr/local/bin/npx", "--yes", "@bestagentkits/render"], "npx"))

        cmd, mode = render.resolve_ak_render(env={}, which=lambda _: None)
        self.assertEqual((cmd, mode), (None, "missing"))

    def test_factory_recipes_present_and_safe(self):
        recipes = render.list_factory_recipes()
        names = {r["name"] for r in recipes}
        expected = {"validate", "plan", "epic-order", "fix-proposals", "owner-page", "qa-handoff", "weekly-report"}
        self.assertTrue(expected.issubset(names), f"missing recipes: {expected - names}")
        self.assertIsNotNone(render.find_factory_recipe("plan"))
        self.assertIsNone(render.find_factory_recipe("../state"))
        self.assertIsNone(render.find_factory_recipe("nonexistent-recipe"))

    def test_strip_generator_meta(self):
        html = (
            '<!DOCTYPE html>\n<head>\n'
            '<meta name="generator" content="@bestagentkits/render 0.3.0" />\n'
            '<title>Plan</title>\n</head>\n'
        )
        cleaned = render.strip_generator_meta(html)
        self.assertNotIn('name="generator"', cleaned)
        self.assertIn("<title>Plan</title>", cleaned)

    def test_diagnose_modes(self):
        def ok_node(cmd, **kwargs):
            if cmd[-1] == "-v":
                return _proc(0, "v24.4.1\n")
            if cmd[-1] == "--version":
                return _proc(0, "0.3.0\n")
            return _proc(0, "")

        rep_global = render.diagnose(
            run_cmd=ok_node,
            env={},
            which=lambda b: f"/usr/bin/{b}" if b in ("node", "ak-render") else None,
        )
        self.assertEqual(rep_global["status"], "ok")
        self.assertEqual(rep_global["ak_render_mode"], "global")
        self.assertEqual(rep_global["ak_render_version"], "0.3.0")

        rep_npx = render.diagnose(
            run_cmd=ok_node,
            env={},
            which=lambda b: f"/usr/bin/{b}" if b in ("node", "npx") else None,
        )
        self.assertEqual(rep_npx["status"], "warn")
        self.assertEqual(rep_npx["ak_render_mode"], "npx")

        rep_old = render.diagnose(
            run_cmd=lambda cmd, **kw: _proc(0, "v18.19.0\n"),
            env={},
            which=lambda b: f"/usr/bin/{b}" if b in ("node", "ak-render") else None,
        )
        self.assertEqual(rep_old["status"], "error")
        self.assertFalse(rep_old["node_ok"])

    def test_cmd_compile_validates_and_strips_public_generator(self):
        with tempfile.TemporaryDirectory() as tmp:
            spec = os.path.join(tmp, "plan.spec.yaml")
            out = os.path.join(tmp, "plan.html")
            with open(spec, "w", encoding="utf-8") as fh:
                fh.write("version: 1\n")

            calls = []

            def fake_run(cmd, **kwargs):
                calls.append(cmd)
                if "validate" in cmd:
                    return _proc(0, json.dumps({"ok": True, "diagnostics": []}))
                with open(out, "w", encoding="utf-8") as fh:
                    fh.write('<html><head><meta name="generator" content="@bestagentkits/render 0.3.0" /></head><body>ok</body></html>')
                return _proc(0, json.dumps({"out": out, "nodes": 4, "bytes": 99, "theme": "swiss-clean"}))

            args = type("A", (), {
                "spec": spec, "out": out, "theme": None,
                "public": True, "skip_validate": False, "as_json": True,
            })()
            rc = render.cmd_compile(args, run_cmd=fake_run)
            self.assertEqual(rc, 0)
            self.assertEqual(len(calls), 2)
            with open(out, "r", encoding="utf-8") as fh:
                compiled = fh.read()
            self.assertNotIn('name="generator"', compiled)
            self.assertIn("<body>ok</body>", compiled)

    def test_cmd_compile_aborts_on_validation_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            spec = os.path.join(tmp, "bad.spec.yaml")
            out = os.path.join(tmp, "bad.html")
            with open(spec, "w", encoding="utf-8") as fh:
                fh.write("version: 1\n")

            calls = []

            def fake_run(cmd, **kwargs):
                calls.append(cmd)
                return _proc(1, json.dumps({"ok": False, "diagnostics": [{"message": "bad"}]}))

            args = type("A", (), {
                "spec": spec, "out": out, "theme": None,
                "public": False, "skip_validate": False, "as_json": True,
            })()
            rc = render.cmd_compile(args, run_cmd=fake_run)
            self.assertEqual(rc, 1)
            self.assertEqual(len(calls), 1)
            self.assertFalse(os.path.exists(out))


if __name__ == "__main__":
    unittest.main()
