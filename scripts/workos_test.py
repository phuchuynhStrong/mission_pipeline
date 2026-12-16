import datetime
import json
import os
import subprocess
import tempfile
import unittest

import workos


def _proc(stdout="", stderr="", returncode=0):
    return subprocess.CompletedProcess(args=[], returncode=returncode, stdout=stdout, stderr=stderr)


class WorkOSTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = os.path.join(self.tmp.name, "plugin")
        self.ws = os.path.join(self.tmp.name, "coord-ws")
        self.home = os.path.join(self.tmp.name, "pipeline-home")
        self.plist = os.path.join(self.tmp.name, "watchdog.plist")
        os.makedirs(self.root, exist_ok=True)
        os.makedirs(self.home, exist_ok=True)

    def tearDown(self):
        self.tmp.cleanup()

    def test_resolve_factory_url_local_and_hub(self):
        url, err = workos.resolve_factory_url(pipeline_home=self.home, port=47380)
        self.assertIsNone(url)
        self.assertIn("inbox token missing", err)

        with open(os.path.join(self.home, "inbox-token"), "w", encoding="utf-8") as fh:
            fh.write("abcdef0123456789abcdef0123456789\n")
        url, err = workos.resolve_factory_url(pipeline_home=self.home, port=47390)
        self.assertIsNone(err)
        self.assertEqual(url, "http://127.0.0.1:47390/?t=abcdef0123456789abcdef0123456789")

        with open(os.path.join(self.home, "bridge-config.json"), "w", encoding="utf-8") as fh:
            json.dump({"hub_url": "https://hub.example.com/", "dashboard_token": "tok123"}, fh)
        hurl, herr = workos.resolve_factory_url(pipeline_home=self.home, use_hub=True)
        self.assertIsNone(herr)
        self.assertEqual(hurl, "https://hub.example.com/?t=tok123")

    def test_collect_status_counts_waiting_missions_and_coordinator(self):
        esc_dir = os.path.join(self.home, "escalations")
        repo_dir = os.path.join(self.home, "app")
        os.makedirs(esc_dir)
        os.makedirs(repo_dir)
        with open(os.path.join(esc_dir, "e1.json"), "w", encoding="utf-8") as fh:
            json.dump({
                "id": "e1", "status": "open", "station": "review",
                "mission": {"id": "m1", "ticket": "WBS-1", "title": "Fix login"},
                "question": "Approve change?", "created_at": "2026-12-14T10:00:00Z",
            }, fh)
        with open(os.path.join(esc_dir, "e2.json"), "w", encoding="utf-8") as fh:
            json.dump({"id": "e2", "status": "answered", "question": "Old"}, fh)
        with open(os.path.join(repo_dir, "m1.json"), "w", encoding="utf-8") as fh:
            json.dump({
                "id": "m1", "ticket": "WBS-1", "title": "Fix login", "stage": "review",
                "workers": {"rev": {"terminal": "term_rev_1"}},
            }, fh)
        with open(os.path.join(repo_dir, "m2.json"), "w", encoding="utf-8") as fh:
            json.dump({"id": "m2", "stage": "done"}, fh)
        with open(os.path.join(self.home, "heartbeat"), "w", encoding="utf-8") as fh:
            json.dump({"at": "2026-12-14T10:01:00Z", "terminal": "term_coord"}, fh)
        with open(os.path.join(self.home, "inbox-token"), "w", encoding="utf-8") as fh:
            fh.write("deadbeef")

        now = datetime.datetime(2026, 12, 14, 10, 2, 0, tzinfo=datetime.timezone.utc)
        st = workos.collect_status(pipeline_home=self.home, port=47380, http_probe=lambda _: 200, now_utc=now)
        self.assertEqual(st["waiting_count"], 1)
        self.assertEqual(st["waiting"][0]["id"], "e1")
        self.assertEqual(st["open_missions_count"], 1)
        self.assertEqual(st["missions"][0]["worker_terminal"], "term_rev_1")
        self.assertEqual(st["coordinator"]["status"], "ok")
        self.assertEqual(st["coordinator"]["age_sec"], 60)
        self.assertTrue(st["inbox"]["alive"])
        self.assertEqual(st["inbox"]["url"], "http://127.0.0.1:47380/?t=deadbeef")

    def test_open_factory_auto_uses_chromium_app_mode_and_falls_back(self):
        with open(os.path.join(self.home, "inbox-token"), "w", encoding="utf-8") as fh:
            fh.write("tok999")
        calls = []

        def fake_run(cmd, **kwargs):
            calls.append(cmd)
            if cmd and cmd[0] == "osascript":
                return _proc(stdout="not_found\n")
            return _proc()

        res = workos.open_factory(
            pipeline_home=self.home, port=47380, mode="auto",
            run_cmd=fake_run,
            exists=lambda p: p == "/Applications/Google Chrome.app",
        )
        self.assertTrue(res["ok"])
        self.assertEqual(res["mode"], "app")
        self.assertEqual(calls[0][0], "osascript")
        self.assertEqual(calls[1], ["open", "-na", "Google Chrome", "--args", "--app=http://127.0.0.1:47380/?t=tok999"])

        # When an existing Factory window is already open, focus it instead of spawning a duplicate
        calls.clear()
        res_focus = workos.open_factory(
            pipeline_home=self.home, port=47380, mode="auto",
            run_cmd=lambda cmd, **kw: (calls.append(cmd), _proc(stdout="focused\n"))[1],
            exists=lambda p: p == "/Applications/Google Chrome.app",
        )
        self.assertTrue(res_focus["ok"])
        self.assertEqual(res_focus["mode"], "focused")
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0][0], "osascript")

        calls.clear()
        res2 = workos.open_factory(
            pipeline_home=self.home, port=47380, mode="auto",
            run_cmd=fake_run,
            exists=lambda p: False,
        )
        self.assertTrue(res2["ok"])
        self.assertEqual(res2["mode"], "browser")
        self.assertEqual(calls[0], ["open", "http://127.0.0.1:47380/?t=tok999"])

    def test_run_setup_idempotent_bootstrap(self):
        calls = []

        def fake_run(cmd, **kwargs):
            calls.append(cmd)
            if cmd[:3] == ["orca", "repo", "list"]:
                return _proc(stdout=json.dumps({"ok": True, "result": {"repos": []}}))
            if cmd[:3] == ["orca", "repo", "add"]:
                return _proc(stdout=json.dumps({"ok": True, "result": {}}))
            if cmd[:3] == ["orca", "terminal", "list"]:
                return _proc(stdout=json.dumps({"ok": True, "result": {"terminals": []}}))
            if cmd[:3] == ["orca", "terminal", "create"]:
                return _proc(stdout=json.dumps({"ok": True, "result": {"handle": "term_inbox"}}))
            return _proc()

        res = workos.run_setup(
            plugin_root=self.root, workspace=self.ws, plist_path=self.plist,
            pipeline_home=self.home, port=47380, start_inbox=True,
            reload_agent=False, dry_run=False, run_cmd=fake_run, http_probe=lambda _: 0,
        )
        self.assertTrue(res["ok"], res)
        self.assertTrue(os.path.exists(os.path.join(self.ws, ".claude", "settings.json")))
        self.assertTrue(os.path.exists(self.plist))
        self.assertTrue(any("orca repo add" in a for a in res["actions"]))
        self.assertTrue(any("Factory inbox" in a for a in res["actions"]))

    def test_diagnose_workos_reports_orca_inbox_bridge_and_dulse(self):
        with open(os.path.join(self.home, "inbox-token"), "w", encoding="utf-8") as fh:
            fh.write("abc")
        dulse_ext = os.path.join(self.tmp.name, "dulse-ext")
        os.makedirs(dulse_ext)
        with open(os.path.join(dulse_ext, "package.json"), "w", encoding="utf-8") as fh:
            fh.write("{}")

        def fake_run(cmd, **kwargs):
            if cmd[:2] == ["orca", "status"]:
                return _proc(stdout=json.dumps({"ok": True, "result": {}}))
            if cmd[:3] == ["orca", "terminal", "list"]:
                return _proc(stdout=json.dumps({"ok": True, "result": {"terminals": [{"title": "Factory inbox", "handle": "t1"}]}}))
            return _proc()

        rep = workos.diagnose_workos(
            plugin_root=self.root, workspace=self.ws, plist_path=self.plist,
            pipeline_home=self.home, port=47380,
            dulse_app=self.tmp.name,  # exists
            dulse_ext_dir=dulse_ext,
            run_cmd=fake_run, http_probe=lambda _: 200,
        )
        by_name = {c["name"]: c for c in rep["checks"]}
        self.assertEqual(by_name["orca"]["status"], "ok")
        self.assertEqual(by_name["inbox"]["status"], "ok")
        self.assertEqual(by_name["bridge"]["status"], "ok")
        self.assertEqual(by_name["dulse"]["status"], "ok")

    def test_install_cli_and_install_dulse(self):
        bin_dir = os.path.join(self.root, "bin")
        os.makedirs(bin_dir)
        with open(os.path.join(bin_dir, "factory"), "w", encoding="utf-8") as fh:
            fh.write("#!/usr/bin/env bash\n")

        ext_src = os.path.join(self.root, "workos", "dulse-extension", "src")
        os.makedirs(ext_src)
        with open(os.path.join(self.root, "workos", "dulse-extension", "package.json"), "w", encoding="utf-8") as fh:
            json.dump({"name": "factory-workos", "commands": [{"name": "open-factory", "mode": "no-view"}]}, fh)
        with open(os.path.join(ext_src, "open-factory.tsx"), "w", encoding="utf-8") as fh:
            fh.write("// test\n")

        fake_esbuild = os.path.join(self.tmp.name, "esbuild")
        with open(fake_esbuild, "w", encoding="utf-8") as fh:
            fh.write("#!/bin/sh\n")
        eb_calls = []

        target_bin = os.path.join(self.tmp.name, "local-bin")
        r1 = workos.install_cli(plugin_root=self.root, target_dir=target_bin)
        self.assertTrue(r1["ok"])
        self.assertTrue(os.path.islink(os.path.join(target_bin, "factory")))

        target_dulse = os.path.join(self.tmp.name, "dulse-target")
        r2 = workos.install_dulse_extension(
            plugin_root=self.root, target_dir=target_dulse, esbuild_bin=fake_esbuild,
            run_cmd=lambda cmd, **kw: (eb_calls.append(cmd), _proc())[1],
        )
        self.assertTrue(r2["ok"])
        self.assertTrue(os.path.exists(os.path.join(target_dulse, "package.json")))
        self.assertTrue(os.path.exists(os.path.join(target_dulse, "src", "open-factory.tsx")))
        self.assertEqual(r2["bundled"], ["open-factory.js"])
        self.assertEqual(len(eb_calls), 1)
        self.assertIn("--format=cjs", eb_calls[0])

    def test_sync_skills_links_and_skips_existing(self):
        src = os.path.join(self.tmp.name, "claude-skills")
        t1 = os.path.join(self.tmp.name, "gemini-skills")
        t2 = os.path.join(self.tmp.name, "agents-skills")
        os.makedirs(os.path.join(src, "autogate"), exist_ok=True)
        with open(os.path.join(src, "autogate", "SKILL.md"), "w") as f:
            f.write("# autogate\n")
        os.makedirs(os.path.join(src, "not-a-skill"), exist_ok=True)
        os.makedirs(os.path.join(t1, "autogate"), exist_ok=True)

        res = workos.sync_skills(
            claude_skills_dir=src,
            target_dirs=[t1, t2],
            import_plugins=False,
        )
        self.assertTrue(res["ok"])
        self.assertEqual(len(res["linked"]), 1)
        self.assertEqual(res["linked"][0]["target"], os.path.join(t2, "autogate"))
        self.assertTrue(os.path.islink(os.path.join(t2, "autogate")))
        self.assertEqual(len(res["skipped"]), 1)
        self.assertEqual(res["skipped"][0]["target"], os.path.join(t1, "autogate"))


if __name__ == "__main__":
    unittest.main()
