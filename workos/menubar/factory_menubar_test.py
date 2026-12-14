import importlib.util
import os
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SPEC = importlib.util.spec_from_file_location("factory_menubar", os.path.join(HERE, "factory.30s.py"))
MOD = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MOD)


class MenubarTest(unittest.TestCase):
    def test_header_states(self):
        self.assertIn("⚠ paused", MOD.format_header({"coordinator": {"paused": True}, "waiting_count": 2}))
        self.assertIn("⚡ 3", MOD.format_header({"coordinator": {"paused": False}, "waiting_count": 3, "open_missions_count": 2}))
        self.assertIn("● 2", MOD.format_header({"coordinator": {"paused": False}, "waiting_count": 0, "open_missions_count": 2, "inbox": {"alive": True}}))
        self.assertIn("○ |", MOD.format_header({"coordinator": {"paused": False, "status": "ok"}, "waiting_count": 0, "open_missions_count": 0, "inbox": {"alive": True}}))

    def test_render_swiftbar_includes_escalations_missions_and_actions(self):
        st = {
            "waiting_count": 1,
            "waiting": [{"id": "e1", "ticket": "WBS-9", "station": "review", "question": "Approve | fix?"}],
            "open_missions_count": 1,
            "missions": [{"id": "m1", "ticket": "WBS-9", "stage": "review", "title": "Auth fix", "worker_terminal": "term_123"}],
            "coordinator": {"status": "ok", "paused": False},
            "inbox": {"alive": True, "port": 47380},
            "hub_url": "https://hub.example.com/",
        }
        out = MOD.render_swiftbar(st, factory_bin="/usr/local/bin/factory", orca_bin="/usr/local/bin/orca")
        self.assertIn("⚡ 1", out)
        self.assertIn("Open Factory", out)
        self.assertIn("Open Fleet Hub", out)
        self.assertIn("WBS-9 [review] — Approve / fix?", out)
        self.assertIn("param4=term_123", out)
        self.assertIn("Run WorkOS Doctor", out)


if __name__ == "__main__":
    unittest.main()
