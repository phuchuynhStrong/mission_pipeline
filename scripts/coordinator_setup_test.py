import datetime
import json
import os
import plistlib
import tempfile
import types
import unittest

import coordinator_setup as cs


class CoordinatorSetupTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = os.path.join(self.tmp.name, "plugin-v1")
        self.ws = os.path.join(self.tmp.name, "coord-ws")
        self.plist = os.path.join(self.tmp.name, "com.mission-pipeline.coordinator-watchdog.plist")
        self.home = os.path.join(self.tmp.name, "pipeline-home")
        os.makedirs(self.root, exist_ok=True)
        os.makedirs(self.ws, exist_ok=True)
        os.makedirs(self.home, exist_ok=True)

    def tearDown(self):
        self.tmp.cleanup()

    def test_diagnose_detects_missing_and_sync_fixes_them(self):
        now = datetime.datetime(2026, 12, 10, 10, 0, 0, tzinfo=datetime.timezone.utc)
        with open(os.path.join(self.home, "heartbeat"), "w", encoding="utf-8") as fh:
            json.dump({"at": "2026-12-10T09:59:00Z", "terminal": "term_1"}, fh)

        rep = cs.diagnose(self.root, workspace=self.ws, plist_path=self.plist, pipeline_home=self.home, now_utc=now)
        self.assertFalse(rep["ok"])
        by_name = {c["name"]: c for c in rep["checks"]}
        self.assertTrue(by_name["settings"]["drifted"])
        self.assertTrue(by_name["plist"]["drifted"])
        self.assertTrue(rep["safe_to_restart"])

        # Dry run writes nothing
        dry = cs.sync_setup(self.root, workspace=self.ws, plist_path=self.plist, pipeline_home=self.home, dry_run=True)
        self.assertTrue(dry["ok"])
        self.assertEqual(len(dry["actions"]), 2)
        self.assertFalse(os.path.exists(self.plist))

        # Real sync writes settings + plist and reloads via mocked runner
        cmds = []
        def fake_run(cmd, **_kw):
            cmds.append(cmd)
            return types.SimpleNamespace(returncode=0, stdout="", stderr="")

        res = cs.sync_setup(self.root, workspace=self.ws, plist_path=self.plist, pipeline_home=self.home,
                            reload_agent=True, run_cmd=fake_run)
        self.assertTrue(res["ok"])
        self.assertEqual(len(cmds), 2)
        self.assertEqual(cmds[0][0:2], ["launchctl", "unload"])
        self.assertEqual(cmds[1][0:2], ["launchctl", "load"])

        # Subsequent diagnose is all OK
        rep2 = cs.diagnose(self.root, workspace=self.ws, plist_path=self.plist, pipeline_home=self.home, now_utc=now)
        self.assertTrue(rep2["ok"])
        with open(self.plist, "rb") as fh:
            pl = plistlib.load(fh)
        self.assertIn(os.path.join(self.root, "scripts", "watchdog.py"), pl["ProgramArguments"])

    def test_diagnose_flags_paused_watchdog_and_active_workers(self):
        with open(os.path.join(self.home, "watchdog.json"), "w", encoding="utf-8") as fh:
            json.dump({"paused": True, "failures": 2}, fh)
        repo_dir = os.path.join(self.home, "my-repo")
        os.makedirs(repo_dir, exist_ok=True)
        with open(os.path.join(repo_dir, "wbs-1.json"), "w", encoding="utf-8") as fh:
            json.dump({"stage": "build", "dispatches": ["d1", "d2"], "settled": ["d1"]}, fh)

        rep = cs.diagnose(self.root, workspace=self.ws, plist_path=self.plist, pipeline_home=self.home)
        by_name = {c["name"]: c for c in rep["checks"]}
        self.assertEqual(by_name["watchdog"]["status"], "error")
        self.assertFalse(rep["safe_to_restart"])
        self.assertEqual(by_name["workers"]["unsettled_dispatches"], 1)


if __name__ == "__main__":
    unittest.main()
