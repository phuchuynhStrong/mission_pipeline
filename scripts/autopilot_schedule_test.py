import datetime
import json
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
STATE = os.path.join(HERE, "state.py")
sys.path.insert(0, HERE)


def run_state(home, *args):
    env = {**os.environ, "PIPELINE_HOME": home}
    return subprocess.run([sys.executable, "-I", STATE, *args], capture_output=True, text=True, env=env)


class StateAutopilotTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = self.tmp.name

    def tearDown(self):
        self.tmp.cleanup()

    def test_schedules_excluded_from_missions(self):
        os.makedirs(os.path.join(self.home, "schedules"), exist_ok=True)
        with open(os.path.join(self.home, "schedules", "sched-1.json"), "w") as f:
            json.dump({"id": "sched-1", "status": "scheduled"}, f)
        r = run_state(self.home, "list")
        self.assertEqual(r.returncode, 0)
        self.assertEqual(r.stdout.strip(), "")

    def test_mission_and_epic_autopilot_and_owner(self):
        r = run_state(self.home, "new", "app", "wbs-1", "--run-id", "run_1", "--ticket", "WBS-1", "--autopilot")
        self.assertEqual(r.returncode, 0, r.stderr)
        m = json.loads(run_state(self.home, "show", "app", "wbs-1").stdout)
        self.assertTrue(m["autopilot"])
        self.assertEqual(m["advisor"]["dispatches"], [])

        r = run_state(self.home, "set", "app", "wbs-1", "advisor.terminal=term_adv1", "advisor.dispatches+=disp_a1")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(run_state(self.home, "owner", "disp_a1").stdout.strip(), "app wbs-1 advisor-live")

        r = run_state(self.home, "set", "app", "wbs-1", "advisor.settled+=disp_a1")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(run_state(self.home, "owner", "disp_a1").stdout.strip(), "app wbs-1 advisor-settled")

        r = run_state(self.home, "epic", "new", "app", "ep-1", "--run-id", "run_1", "--children", "wbs-1", "--autopilot")
        self.assertEqual(r.returncode, 0, r.stderr)
        e = json.loads(run_state(self.home, "epic", "show", "app", "ep-1").stdout)
        self.assertTrue(e["autopilot"])
        r = run_state(self.home, "epic", "set", "app", "ep-1", "advisor.dispatches+=disp_ea1")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(run_state(self.home, "owner", "disp_ea1").stdout.strip(), "app ep-1 epic-advisor-live")
        run_state(self.home, "epic", "set", "app", "ep-1", "advisor.settled+=disp_ea1")
        self.assertEqual(run_state(self.home, "owner", "disp_ea1").stdout.strip(), "app ep-1 epic-advisor-settled")

    def test_advisor_count_limits(self):
        run_state(self.home, "new", "app", "wbs-2", "--run-id", "run_1")
        self.assertEqual(run_state(self.home, "count", "app", "wbs-2", "advisor_station:review").returncode, 0)
        self.assertEqual(run_state(self.home, "count", "app", "wbs-2", "advisor_station:review").returncode, 0)
        self.assertEqual(run_state(self.home, "count", "app", "wbs-2", "advisor_station:review").returncode, 5)
        for i in range(8):
            self.assertEqual(run_state(self.home, "count", "app", "wbs-2", "advisor_total").returncode, 0)
        self.assertEqual(run_state(self.home, "count", "app", "wbs-2", "advisor_total").returncode, 5)

    def test_escalate_resolved_by_advisor_writes_closed_audit_item(self):
        run_state(self.home, "new", "app", "wbs-3", "--run-id", "run_1", "--ticket", "WBS-3")
        r = run_state(self.home, "escalate", "app", "wbs-3", "--station", "review",
                      "--question", "Fix lint?", "--resolved-by", "advisor", "--decision", "Fix", "--confidence", "high")
        self.assertEqual(r.returncode, 0, r.stderr)
        iid = r.stdout.strip()
        with open(os.path.join(self.home, "escalations", f"{iid}.json")) as f:
            item = json.load(f)
        self.assertEqual(item["status"], "closed")
        self.assertEqual(item["resolved_by"], "advisor")
        self.assertEqual(item["answer"]["text"], "Fix")
        self.assertEqual(item["closed_reason"], "resolved by advisor")
        self.assertEqual(item["confidence"], "high")

    def test_advisor_decides_alone_only_at_its_stations_with_high_confidence(self):
        run_state(self.home, "new", "app", "wbs-4", "--run-id", "run_1", "--ticket", "WBS-4")

        def ask(station, *extra):
            return run_state(self.home, "escalate", "app", "wbs-4", "--station", station, "--question", "Q?",
                             "--resolved-by", "advisor", *extra)

        for station in ("precheck", "validate", "ui_review", "question", "early_choices"):
            r = ask(station, "--decision", "Continue", "--confidence", "high")
            self.assertEqual(r.returncode, 3, station)
            self.assertIn("does not decide at", r.stderr)
        for extra in (["--decision", "Fix"], ["--decision", "Fix", "--confidence", "medium"],
                      ["--decision", "Fix", "--confidence", "low"], ["--confidence", "high"],
                      ["--decision", " ", "--confidence", "high"]):
            self.assertEqual(ask("review", *extra).returncode, 3, extra)
        folder = os.path.join(self.home, "escalations")
        self.assertEqual(os.listdir(folder) if os.path.isdir(folder) else [], [])  # a refusal writes nothing
        self.assertEqual(ask("qa_confirm", "--decision", "Publish", "--confidence", "high").returncode, 0)

    def test_advisor_merge_decision_needs_autopilot_base_and_risk(self):
        run_state(self.home, "new", "app", "wbs-5", "--run-id", "run_1", "--ticket", "WBS-5")

        def code(decision="I will merge", **fields):
            state = {"autopilot": "true", "base_branch": "VNEXT_DEV", "stages.handoff.risk": "Medium", **fields}
            r = run_state(self.home, "set", "app", "wbs-5", *(f"{k}={v}" for k, v in state.items()))
            self.assertEqual(r.returncode, 0, r.stderr)
            return run_state(self.home, "escalate", "app", "wbs-5", "--station", "risk_gate", "--question", "Q?", "--resolved-by",
                             "advisor", "--decision", decision, "--confidence", "high").returncode

        self.assertEqual(code(), 0)
        self.assertEqual(code(**{"stages.handoff.risk": "Low"}), 0)
        self.assertEqual(code(**{"stages.handoff.risk": "High"}), 3)
        self.assertEqual(code(**{"stages.handoff.risk": "null"}), 3)
        self.assertEqual(code(autopilot="false"), 3)
        self.assertEqual(code(base_branch="release/x"), 3)
        self.assertEqual(code(decision="Fix first"), 3)


class WatchdogSchedulesTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = self.tmp.name
        import state
        import watchdog
        self.orig_root = state.ROOT
        state.ROOT = self.home
        state.NOTICES = os.path.join(self.home, "notices.jsonl")
        self.state = state
        self.watchdog = watchdog
        os.makedirs(os.path.join(self.home, "schedules"), exist_ok=True)

    def tearDown(self):
        self.state.ROOT = self.orig_root
        self.state.NOTICES = os.path.join(self.orig_root, "notices.jsonl")
        self.tmp.cleanup()

    def write_sched(self, sid, start_at, status="scheduled", autopilot=True):
        p = os.path.join(self.home, "schedules", f"{sid}.json")
        with open(p, "w") as f:
            json.dump({
                "id": sid, "ticket": "WBS-9", "prompt": "", "repo": "/tmp/r",
                "repo_slug": "r", "base_branch": "", "autopilot": autopilot,
                "start_at": start_at, "status": status, "created": start_at, "updated": start_at,
                "sent_at": None, "message_id": None, "error": None,
            }, f)
        return p

    def test_live_cases_line_only_when_chosen(self):
        sched = {"id": "s1", "ticket": "WBS-9", "repo": "/tmp/r", "autopilot": False}
        plain = self.watchdog.schedule_body(sched)
        self.assertNotIn("flow:", plain)
        for value in (False, "true", None):
            self.assertEqual(self.watchdog.schedule_body({**sched, "live_cases": value}), plain)
        self.assertEqual(self.watchdog.schedule_body({**sched, "live_cases": True}), plain + "\nflow: live_cases=on")

    def test_due_future_missed_and_failed(self):
        now_dt = datetime.datetime(2026, 12, 10, 10, 0, 0, tzinfo=datetime.timezone.utc)
        now_ms = int(now_dt.timestamp() * 1000)
        p_due = self.write_sched("s-due", (now_dt - datetime.timedelta(minutes=5)).isoformat())
        p_future = self.write_sched("s-future", (now_dt + datetime.timedelta(minutes=30)).isoformat())
        p_missed = self.write_sched("s-missed", (now_dt - datetime.timedelta(hours=5, minutes=1)).isoformat())
        p_grace = self.write_sched("s-grace", (now_dt - datetime.timedelta(hours=4, minutes=50)).isoformat())

        with open(os.path.join(self.home, "inbox-terminal.json"), "w") as f:
            json.dump({"terminal": "term_inbox"}, f)

        sent = []

        def fake_send(shared, subject, body, sender):
            sent.append((shared, subject, body, sender))
            if "s-grace" in body:
                return False, None, "boom"
            return True, "msg_123", None

        obs = {"shared_run": "run_1", "saved_terminal": "term_coord", "live_handles": {"term_coord", "term_inbox"}}
        res = self.watchdog.run_schedules(obs, now_ms, send_fn=fake_send)
        self.assertEqual(dict(res), {"s-due": "sent", "s-missed": "missed", "s-grace": "failed"})
        self.assertEqual(len(sent), 2)
        self.assertEqual(sent[0][3], "term_inbox")

        with open(p_due) as f:
            d = json.load(f)
        self.assertEqual(d["status"], "sent")
        self.assertEqual(d["message_id"], "msg_123")
        with open(p_future) as f:
            self.assertEqual(json.load(f)["status"], "scheduled")
        with open(p_missed) as f:
            self.assertEqual(json.load(f)["status"], "missed")
        with open(p_grace) as f:
            self.assertEqual(json.load(f)["status"], "failed")

        # second tick does not re-send anything
        res2 = self.watchdog.run_schedules(obs, now_ms, send_fn=fake_send)
        self.assertEqual(res2, [])


if __name__ == "__main__":
    unittest.main()
