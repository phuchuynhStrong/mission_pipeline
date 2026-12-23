"""Tests for state.py. Run from the repo root: python3 -I scripts/state_test.py -v

Each test runs state.py as a CLI with HOME pointed at a temp folder, so ROOT is
<tmp>/.claude/pipeline and nothing touches the real mission files.
"""
import datetime, json, os, subprocess, sys, tempfile, unittest

STATE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "state.py")
os.environ.pop("PIPELINE_HOME", None)  # state.py prefers PIPELINE_HOME; these tests isolate with HOME


class StateCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.home = self._tmp.name
        self.root = os.path.join(self.home, ".claude", "pipeline")
        self.coord = os.path.join(self.root, "coordinator.json")

    def tearDown(self):
        self._tmp.cleanup()

    def state(self, *args):
        return subprocess.run(
            [sys.executable, "-I", STATE, *args],
            env={**os.environ, "HOME": self.home}, capture_output=True, text=True,
        )

    def write(self, path, text):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            f.write(text)

    def read(self, path):
        with open(path) as f:
            return f.read()

    def mission(self, slug, mid, stage="read", dispatches=None, settled=None):
        m = {"id": mid, "stage": stage, "note": ""}
        if dispatches is not None:
            m["dispatches"] = dispatches
        if settled is not None:
            m["settled"] = settled
        self.write(os.path.join(self.root, slug, f"{mid}.json"), json.dumps(m))


class RunTest(StateCase):
    def test_run_no_file_prints_empty(self):
        r = self.state("run")
        self.assertEqual(r.returncode, 0)
        self.assertEqual(r.stdout, "\n")

    def test_run_set_then_get(self):
        self.assertEqual(self.state("run", "--set", "run_a").returncode, 0)
        r = self.state("run")
        self.assertEqual((r.returncode, r.stdout), (0, "run_a\n"))

    def test_run_set_keeps_created(self):
        self.state("run", "--set", "run_a")
        first = json.loads(self.read(self.coord))
        self.state("run", "--set", "run_b")
        second = json.loads(self.read(self.coord))
        self.assertEqual(second["run_id"], "run_b")
        self.assertEqual(second["created"], first["created"])

    def test_run_corrupt_file_exit3_unchanged(self):
        self.write(self.coord, "{not json")
        r = self.state("run")
        self.assertEqual(r.returncode, 3)
        self.assertEqual(self.read(self.coord), "{not json")

    def test_run_set_corrupt_file_exit3_unchanged(self):
        self.write(self.coord, "{not json")
        r = self.state("run", "--set", "run_a")
        self.assertEqual(r.returncode, 3)
        self.assertEqual(self.read(self.coord), "{not json")

    def test_run_file_without_run_id_exit3(self):
        self.write(self.coord, json.dumps({"created": "x"}))
        self.assertEqual(self.state("run").returncode, 3)

    def test_run_set_creates_root(self):
        self.assertFalse(os.path.exists(self.root))
        self.assertEqual(self.state("run", "--set", "run_a").returncode, 0)
        self.assertEqual(json.loads(self.read(self.coord))["run_id"], "run_a")

    def test_run_set_empty_refused(self):
        r = self.state("run", "--set", "")
        self.assertEqual(r.returncode, 3)
        self.assertFalse(os.path.exists(self.coord))

    def test_run_set_keeps_other_fields(self):
        self.write(self.coord, json.dumps({"run_id": "run_a", "created": "c", "terminal": "term_1", "x": 1}))
        self.assertEqual(self.state("run", "--set", "run_b").returncode, 0)
        d = json.loads(self.read(self.coord))
        self.assertEqual((d["run_id"], d["terminal"], d["x"], d["created"]), ("run_b", "term_1", 1, "c"))

    def test_run_terminal_sets_field(self):
        self.state("run", "--set", "run_a")
        self.assertEqual(self.state("run", "--terminal", "term_9").returncode, 0)
        d = json.loads(self.read(self.coord))
        self.assertEqual((d["terminal"], d["run_id"]), ("term_9", "run_a"))

    def test_run_terminal_without_file_exit3(self):
        self.assertEqual(self.state("run", "--terminal", "term_9").returncode, 3)
        self.assertFalse(os.path.exists(self.coord))


    def test_run_empty_terminal_exit3(self):
        self.state("run", "--set", "run_a")
        before = self.read(self.coord)
        self.assertEqual(self.state("run", "--terminal", "").returncode, 3)
        self.assertEqual(self.state("run", "--set", "run_b", "--terminal", "").returncode, 3)
        self.assertEqual(self.read(self.coord), before)


class NewListTest(StateCase):
    def test_list_ignores_coordinator_file(self):
        self.state("run", "--set", "run_a")
        self.mission("repo", "m1")
        r = self.state("list")
        self.assertEqual(r.returncode, 0)
        self.assertEqual(r.stdout.splitlines(), ["repo/m1  stage=read  "])

    def test_new_requires_run_id(self):
        r = self.state("new", "repo", "m1", "--ticket", "T-1")
        self.assertNotEqual(r.returncode, 0)
        self.assertFalse(os.path.exists(os.path.join(self.root, "repo", "m1.json")))

    def test_new_writes_run_id_and_lists(self):
        r = self.state("new", "repo", "m1", "--run-id", "run_a")
        self.assertEqual(r.returncode, 0)
        m = json.loads(self.read(os.path.join(self.root, "repo", "m1.json")))
        self.assertEqual((m["run_id"], m["dispatches"], m["settled"]), ("run_a", [], []))

    def test_append_dispatch_keeps_string(self):
        self.state("new", "repo", "m1", "--run-id", "run_a")
        self.state("set", "repo", "m1", "dispatches+=123", "settled+=456")
        m = json.loads(self.read(os.path.join(self.root, "repo", "m1.json")))
        self.assertEqual((m["dispatches"], m["settled"]), (["123"], ["456"]))


class FlowTest(StateCase):
    OFF = {"live_cases": False, "wave": False, "stack": False}

    def setUp(self):
        super().setUp()
        self.flow = os.path.join(self.root, "flow.json")

    def defaults(self):
        r = self.state("flow", "list")
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    def new(self, mid, *args):
        return self.state("new", "repo", mid, "--run-id", "run_a", *args)

    def mission_path(self, mid):
        return os.path.join(self.root, "repo", f"{mid}.json")

    def mission_flow(self, mid):
        return json.loads(self.read(self.mission_path(mid)))["flow"]

    def flow_on(self, mission, name):
        """flow_on() as the other scripts call it: imported, not through the CLI."""
        code = ("import json, sys; sys.path.insert(0, sys.argv[1]); import state; "
                "print(state.flow_on(json.loads(sys.argv[2]), sys.argv[3]))")
        r = subprocess.run([sys.executable, "-I", "-c", code, os.path.dirname(STATE), json.dumps(mission), name],
                           env={**os.environ, "HOME": self.home}, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout.strip() == "True"

    def assertRefused(self, r):
        self.assertEqual(r.returncode, 3, r.stderr)
        self.assertEqual(len(r.stderr.strip().splitlines()), 1, r.stderr)

    def test_no_file_is_all_off(self):
        self.assertEqual(self.defaults(), self.OFF)
        self.assertFalse(os.path.exists(self.flow))

    def test_broken_file_is_all_off(self):
        os.makedirs(self.root, exist_ok=True)
        for raw in (b"{not json", b"[]", b"null", b'"wave"', bytes([255, 254])):
            with self.subTest(raw=raw):
                with open(self.flow, "wb") as f:
                    f.write(raw)
                self.assertEqual(self.defaults(), self.OFF)

    def test_only_true_counts_and_unknown_names_are_dropped(self):
        self.write(self.flow, json.dumps({"live_cases": "on", "wave": 1, "stack": True, "other": True}))
        self.assertEqual(self.defaults(), {**self.OFF, "stack": True})

    def test_set_on_then_off_keeps_the_others(self):
        self.assertEqual(self.state("flow", "set", "wave", "on").returncode, 0)
        self.assertEqual(self.state("flow", "set", "stack", "on").returncode, 0)
        self.assertEqual(self.defaults(), {"live_cases": False, "wave": True, "stack": True})
        self.assertEqual(self.state("flow", "set", "wave", "off").returncode, 0)
        self.assertEqual(json.loads(self.read(self.flow)), {**self.OFF, "stack": True})

    def test_set_bad_name_or_value_writes_nothing(self):
        for args in (("nope", "on"), ("wave", "true"), ("wave", "")):
            with self.subTest(args=args):
                self.assertRefused(self.state("flow", "set", *args))
                self.assertFalse(os.path.exists(self.flow))

    def test_new_with_all_off(self):
        self.assertEqual(self.new("m1").returncode, 0)
        self.assertEqual(self.mission_flow("m1"), self.OFF)

    def test_mission_keeps_its_values_after_flow_set(self):
        self.state("flow", "set", "wave", "on")
        self.new("m1")
        self.state("flow", "set", "wave", "off")
        self.state("flow", "set", "stack", "on")
        self.assertEqual(self.mission_flow("m1"), {**self.OFF, "wave": True})

    def test_new_flow_option_wins_over_the_default(self):
        self.state("flow", "set", "wave", "on")
        r = self.new("m1", "--flow", "wave=off", "--flow", "live_cases=on")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.mission_flow("m1"), {**self.OFF, "live_cases": True})
        self.assertEqual(self.defaults(), {**self.OFF, "wave": True})

    def test_new_bad_flow_option_writes_no_mission(self):
        for pair in ("nope=on", "wave=yes", "wave", "=on", "wave=on=off"):
            with self.subTest(pair=pair):
                self.assertRefused(self.new("m1", "--flow", pair))
                self.assertFalse(os.path.exists(self.mission_path("m1")))

    def new_epic(self, *args):
        return self.state("epic", "new", "repo", "e1", "--run-id", "run_a", "--children", "m1,m2", *args)

    def epic_data(self):
        return json.loads(self.read(os.path.join(self.root, "epics", "repo", "e1.json")))

    def test_epic_gives_its_choice_to_each_child(self):
        r = self.new_epic("--flow", "live_cases=on")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.epic_data()["flow"], {"live_cases": True})  # only what was chosen
        self.new("m1", "--epic", "e1")
        self.new("m2", "--epic", "e1", "--tickets", "WBS-1,WBS-2")
        self.new("m3")
        self.assertEqual(self.mission_flow("m1"), {**self.OFF, "live_cases": True})
        self.assertEqual(self.mission_flow("m2"), {**self.OFF, "live_cases": True})
        self.assertEqual(self.mission_flow("m3"), self.OFF)

    def test_child_option_wins_over_the_epic(self):
        self.new_epic("--flow", "live_cases=on")
        self.new("m1", "--epic", "e1", "--flow", "live_cases=off", "--flow", "wave=on")
        self.assertEqual(self.mission_flow("m1"), {**self.OFF, "wave": True})

    def test_epic_choice_is_on_top_of_the_defaults_of_now(self):
        self.state("flow", "set", "wave", "on")
        self.new_epic("--flow", "live_cases=on")
        self.new("m1", "--epic", "e1")
        self.state("flow", "set", "wave", "off")
        self.new("m2", "--epic", "e1")
        self.assertEqual(self.mission_flow("m1"), {**self.OFF, "live_cases": True, "wave": True})
        self.assertEqual(self.mission_flow("m2"), {**self.OFF, "live_cases": True})

    def test_epic_can_say_off_against_a_default(self):
        self.state("flow", "set", "live_cases", "on")
        self.new_epic("--flow", "live_cases=off")
        self.new("m1", "--epic", "e1")
        self.assertEqual(self.mission_flow("m1"), self.OFF)

    def test_choice_after_the_start(self):
        """SKILL.md "Flow switches": the user asks for live cases after the start."""
        self.new_epic()
        self.new("m1", "--epic", "e1")
        self.assertEqual(self.state("set", "repo", "m1", "flow.live_cases=true").returncode, 0)
        self.assertEqual(self.state("epic", "set", "repo", "e1", "flow.live_cases=true").returncode, 0)
        self.state("flow", "set", "wave", "on")
        self.new("m2", "--epic", "e1")
        self.assertEqual(self.mission_flow("m1"), {**self.OFF, "live_cases": True})
        self.assertEqual(self.mission_flow("m2"), {**self.OFF, "live_cases": True, "wave": True})

    def test_epic_without_a_choice_is_as_before(self):
        self.assertEqual(self.new_epic().returncode, 0)
        self.assertNotIn("flow", self.epic_data())
        self.state("flow", "set", "wave", "on")
        self.new("m1", "--epic", "e1")
        self.new("m2", "--epic", "no-such-epic")
        self.assertEqual(self.mission_flow("m1"), {**self.OFF, "wave": True})
        self.assertEqual(self.mission_flow("m2"), {**self.OFF, "wave": True})

    def test_epic_bad_flow_option_writes_no_epic(self):
        self.assertRefused(self.new_epic("--flow", "live_cases=yes"))
        self.assertFalse(os.path.exists(os.path.join(self.root, "epics", "repo", "e1.json")))

    def test_flow_on_reads_the_missions_own_copy(self):
        self.state("flow", "set", "wave", "on")
        self.assertTrue(self.flow_on({"flow": {"wave": True}}, "wave"))
        self.assertFalse(self.flow_on({"flow": {"wave": False}}, "wave"))
        for old in ({}, {"flow": None}, {"flow": {}}, {"flow": {"wave": "on"}}):
            with self.subTest(old=old):
                self.assertFalse(self.flow_on(old, "wave"))


class OwnerTest(StateCase):
    def test_owner_live_then_settled(self):
        self.mission("repo", "m1", dispatches=["ctx_a"], settled=[])
        r = self.state("owner", "ctx_a")
        self.assertEqual((r.returncode, r.stdout), (0, "repo m1 live\n"))
        self.mission("repo", "m1", dispatches=["ctx_a"], settled=["ctx_a"])
        r = self.state("owner", "ctx_a")
        self.assertEqual((r.returncode, r.stdout), (0, "repo m1 settled\n"))

    def test_owner_unknown_exit3(self):
        self.mission("repo", "m1", dispatches=["ctx_a"], settled=[])
        r = self.state("owner", "ctx_zz")
        self.assertEqual((r.returncode, r.stdout), (3, ""))

    def test_owner_skips_done_and_aborted(self):
        self.mission("repo", "m1", stage="done", dispatches=["ctx_a"], settled=[])
        self.mission("repo", "m2", stage="aborted", dispatches=["ctx_a"], settled=[])
        self.assertEqual(self.state("owner", "ctx_a").returncode, 3)

    def test_owner_duplicate_exit4_prints_both(self):
        self.mission("repo", "m1", dispatches=["ctx_a"], settled=[])
        self.mission("other", "m2", dispatches=["ctx_a"], settled=[])
        r = self.state("owner", "ctx_a")
        self.assertEqual(r.returncode, 4)
        self.assertEqual(sorted(r.stdout.splitlines()), ["other m2 live", "repo m1 live"])

    def test_owner_corrupt_mission_is_not_no_owner(self):
        self.mission("repo", "m1", dispatches=["ctx_a"], settled=[])
        self.write(os.path.join(self.root, "repo", "m0.json"), "{not json")
        r = self.state("owner", "ctx_a")
        self.assertNotIn(r.returncode, (0, 3))

    def test_owner_mission_without_lists(self):
        self.mission("repo", "m1")
        self.mission("repo", "m2", dispatches=["ctx_a"], settled=[])
        r = self.state("owner", "ctx_a")
        self.assertEqual((r.returncode, r.stdout), (0, "repo m2 live\n"))

    def test_owner_no_root(self):
        r = self.state("owner", "ctx_a")
        self.assertEqual((r.returncode, r.stdout), (3, ""))

    def test_owner_skips_stray_files(self):
        self.state("run", "--set", "run_a")
        self.write(os.path.join(self.root, ".DS_Store"), "x")
        self.write(os.path.join(self.root, "repo", ".DS_Store"), "x")
        self.write(os.path.join(self.root, "repo", "notes.txt"), "x")
        self.mission("repo", "m1", dispatches=["ctx_a"], settled=[])
        r = self.state("owner", "ctx_a")
        self.assertEqual((r.returncode, r.stdout), (0, "repo m1 live\n"))


def inbox(*rows):
    return json.dumps({"ok": True, "result": {"messages": list(rows)}})


def row(seq, to="run:run_a", typ="question"):
    return {"id": f"msg_{seq}", "sequence": seq, "to_handle": to, "type": typ,
            "from_handle": "term_x", "payload": None, "body": "b", "subject": "s",
            "thread_id": None, "read": 1, "created_at": "2026-11-02T11:42:58Z"}


class HandledTest(StateCase):
    def test_handled_start_answer_get(self):
        self.assertEqual(self.state("handled", "start", "msg_1", "--seq", "1", "--type", "question").returncode, 0)
        self.assertEqual(self.state("handled", "get", "msg_1").stdout, "started\n")
        self.assertEqual(self.state("handled", "answer", "msg_1").returncode, 0)
        self.assertEqual(self.state("handled", "get", "msg_1").stdout, "answered\n")
        self.assertEqual(self.state("handled", "get", "msg_2").stdout, "none\n")

    def test_handled_start_requires_positive_seq(self):
        self.assertEqual(self.state("handled", "start", "msg_1", "--type", "q").returncode, 3)
        self.assertEqual(self.state("handled", "start", "msg_1", "--seq", "0", "--type", "q").returncode, 3)
        self.assertEqual(self.state("handled", "start", "msg_1", "--seq", "x", "--type", "q").returncode, 3)

    def test_handled_answer_without_start_exit3(self):
        self.assertEqual(self.state("handled", "answer", "msg_1").returncode, 3)

    def test_handled_open_lists_only_unanswered(self):
        self.state("handled", "start", "msg_1", "--seq", "1", "--type", "question")
        self.state("handled", "start", "msg_2", "--seq", "2", "--type", "question")
        self.state("handled", "answer", "msg_1")
        r = self.state("handled", "open")
        self.assertEqual(r.returncode, 0)
        lines = [json.loads(x) for x in r.stdout.splitlines()]
        self.assertEqual([x["msg_id"] for x in lines], ["msg_2"])

    def test_handled_corrupt_exit3(self):
        path = os.path.join(self.root, "handled.jsonl")
        self.write(path, "{not json\n")
        r = self.state("handled", "get", "msg_1")
        self.assertEqual(r.returncode, 3)
        self.assertIn(path, r.stderr)


class ScanTest(StateCase):
    def scan(self, *args, stdin=""):
        return subprocess.run(
            [sys.executable, "-I", STATE, "scan", *args], input=stdin,
            env={**os.environ, "HOME": self.home}, capture_output=True, text=True,
        )

    def answer(self, seq):
        self.state("handled", "start", f"msg_{seq}", "--seq", str(seq), "--type", "question")
        self.state("handled", "answer", f"msg_{seq}")

    def pending_seqs(self, *rows, limit="100"):
        r = self.scan("pending", "--run", "run_a", "--limit", limit, stdin=inbox(*rows))
        return r, [x["sequence"] for x in json.loads(r.stdout)] if r.stdout.strip() else None

    def test_pending_refuses_unseeded(self):
        r = self.scan("pending", "--run", "run_a", "--limit", "100", stdin=inbox(row(11)))
        self.assertEqual((r.returncode, r.stdout), (3, ""))

    def test_seed_sets_max_then_refuses_second_seed(self):
        r = self.scan("seed", "--run", "run_a", stdin=inbox(row(12), row(10), row(99, to="run:other")))
        self.assertEqual(r.returncode, 0)
        self.assertEqual(self.scan("floor").stdout, "12\n")
        r = self.scan("seed", "--run", "run_a", stdin=inbox(row(20)))
        self.assertEqual(r.returncode, 3)
        self.assertEqual(self.scan("floor").stdout, "12\n")

    def test_seed_floor_below_lowest_unread(self):
        rows = [row(n) for n in (14, 13, 12, 11, 10)]
        rows[2]["read"] = 0  # seq 12
        rows[0]["read"] = False  # seq 14
        r = self.scan("seed", "--run", "run_a", stdin=inbox(*rows, {**row(5, to="run:other"), "read": 0}))
        self.assertEqual((r.returncode, r.stdout), (0, "11\n"))

    def test_seed_all_read_takes_max(self):
        r = self.scan("seed", "--run", "run_a", stdin=inbox(row(14), row(10), row(12)))
        self.assertEqual(r.stdout, "14\n")

    def test_advance_prune_uses_inbox_sequence_not_line_seq(self):
        self.scan("seed", "--run", "run_a", stdin=inbox(row(10)))
        self.answer(11)
        # msg_15 was recorded with a wrong small --seq; its real row is at 15, above the new floor
        self.state("handled", "start", "msg_15", "--seq", "11", "--type", "question")
        self.state("handled", "answer", "msg_15")
        self.state("handled", "start", "msg_12", "--seq", "12", "--type", "question")
        r = self.scan("advance", "--run", "run_a", "--limit", "100",
                      stdin=inbox(row(15), row(12), row(11), row(10)))
        self.assertEqual((r.returncode, r.stdout), (0, "11\n"))
        ids = [json.loads(x)["msg_id"] for x in self.read(os.path.join(self.root, "handled.jsonl")).splitlines()]
        self.assertNotIn("msg_11", ids)
        self.assertIn("msg_15", ids)
        self.assertIn("msg_12", ids)

    def test_floor_unseeded_exit3(self):
        self.assertEqual(self.scan("floor").returncode, 3)

    def test_pending_routes_consumed_once(self):
        self.scan("seed", "--run", "run_a", stdin=inbox(row(10)))
        r, seqs = self.pending_seqs(row(11), row(10))
        self.assertEqual((r.returncode, seqs), (0, [11]))
        self.answer(11)
        r, seqs = self.pending_seqs(row(11), row(10))
        self.assertEqual((r.returncode, seqs), (0, []))

    def test_pending_ignores_other_mailboxes(self):
        self.scan("seed", "--run", "run_a", stdin=inbox(row(10)))
        r, seqs = self.pending_seqs(row(12, to="run:other"), row(11), row(10))
        self.assertEqual(seqs, [11])

    def test_pending_oldest_first(self):
        self.scan("seed", "--run", "run_a", stdin=inbox(row(10)))
        r, seqs = self.pending_seqs(row(13), row(12), row(10))
        self.assertEqual(seqs, [12, 13])

    def test_advance_stops_at_first_unanswered(self):
        self.scan("seed", "--run", "run_a", stdin=inbox(row(10)))
        self.answer(11)
        self.state("handled", "start", "msg_12", "--seq", "12", "--type", "question")
        self.answer(13)
        r = self.scan("advance", "--run", "run_a", "--limit", "100", stdin=inbox(row(13), row(12), row(11), row(10)))
        self.assertEqual(r.returncode, 0)
        self.assertEqual(self.scan("floor").stdout, "11\n")
        ids = [json.loads(x)["msg_id"] for x in self.read(os.path.join(self.root, "handled.jsonl")).splitlines()]
        self.assertNotIn("msg_11", ids)
        self.assertIn("msg_12", ids)
        self.assertIn("msg_13", ids)

    def test_window_short_exit5(self):
        self.scan("seed", "--run", "run_a", stdin=inbox(row(10)))
        r, seqs = self.pending_seqs(row(21), row(20), limit="2")
        self.assertEqual(r.returncode, 5)
        self.assertIn("window short", r.stderr)
        self.assertEqual(seqs, [20, 21])

    def test_pending_refuses_other_run(self):
        self.scan("seed", "--run", "run_a", stdin=inbox(row(10)))
        r = self.scan("pending", "--run", "run_b", "--limit", "100", stdin=inbox(row(11, to="run:run_b")))
        self.assertEqual((r.returncode, r.stdout), (3, ""))
        self.assertTrue(r.stderr)

    def test_advance_refuses_other_run(self):
        self.scan("seed", "--run", "run_a", stdin=inbox(row(10)))
        r = self.scan("advance", "--run", "run_b", "--limit", "100", stdin=inbox(row(10)))
        self.assertEqual(r.returncode, 3)
        self.assertTrue(r.stderr)
        self.assertEqual(json.loads(self.read(os.path.join(self.root, "scan.json")))["run_id"], "run_a")

    def test_seed_new_run_overwrites(self):
        self.scan("seed", "--run", "run_a", stdin=inbox(row(10)))
        r = self.scan("seed", "--run", "run_b", stdin=inbox(row(30, to="run:run_b"), row(10)))
        self.assertEqual(r.returncode, 0)
        d = json.loads(self.read(os.path.join(self.root, "scan.json")))
        self.assertEqual((d["run_id"], d["floor"]), ("run_b", 30))

    def test_start_after_answered_refused(self):
        self.answer(11)
        before = self.read(os.path.join(self.root, "handled.jsonl"))
        r = self.state("handled", "start", "msg_11", "--seq", "11", "--type", "question")
        self.assertEqual(r.returncode, 3)
        self.assertEqual(self.read(os.path.join(self.root, "handled.jsonl")), before)
        self.assertEqual(self.state("handled", "get", "msg_11").stdout, "answered\n")

    def test_start_below_floor_refused(self):
        self.scan("seed", "--run", "run_a", stdin=inbox(row(10)))
        r = self.state("handled", "start", "msg_10", "--seq", "10", "--type", "question")
        self.assertEqual(r.returncode, 3)
        self.assertIn("below floor", r.stderr)
        self.assertFalse(os.path.exists(os.path.join(self.root, "handled.jsonl")))
        self.assertEqual(self.state("handled", "start", "msg_11", "--seq", "11", "--type", "question").returncode, 0)

    def test_get_below_floor_answered(self):
        self.scan("seed", "--run", "run_a", stdin=inbox(row(10)))
        self.assertEqual(self.state("handled", "get", "msg_9", "--seq", "9").stdout, "answered\n")
        self.assertEqual(self.state("handled", "get", "msg_11", "--seq", "11").stdout, "none\n")
        self.assertEqual(self.state("handled", "get", "msg_9").stdout, "none\n")

    def test_advance_window_short_keeps_floor(self):
        self.scan("seed", "--run", "run_a", stdin=inbox(row(10)))
        self.answer(20)
        self.answer(21)
        before = self.read(os.path.join(self.root, "handled.jsonl"))
        r = self.scan("advance", "--run", "run_a", "--limit", "2", stdin=inbox(row(21), row(20)))
        self.assertEqual(r.returncode, 5)
        self.assertIn("window short", r.stderr)
        self.assertEqual(self.scan("floor").stdout, "10\n")
        self.assertEqual(self.read(os.path.join(self.root, "handled.jsonl")), before)


class NoticeTest(StateCase):
    def test_notice_add_list_clear(self):
        r = self.state("notice", "add", "--kind", "warn", "--line", "hello", "--mission", "repo/m1")
        self.assertEqual(r.returncode, 0)
        nid = r.stdout.strip()
        self.assertRegex(nid, r"^n_\d+$")
        rows = [json.loads(x) for x in self.state("notice", "list").stdout.splitlines()]
        self.assertEqual(len(rows), 1)
        self.assertEqual((rows[0]["id"], rows[0]["kind"], rows[0]["mission"], rows[0]["line"], rows[0]["cleared"]),
                         (nid, "warn", "repo/m1", "hello", False))
        self.assertIn("at", rows[0])
        self.assertEqual(self.state("notice", "clear", nid).returncode, 0)
        self.assertEqual(self.state("notice", "list").stdout, "")
        last = json.loads(self.read(os.path.join(self.root, "notices.jsonl")).splitlines()[-1])
        self.assertEqual((last["id"], last["cleared"]), (nid, True))

    def test_notice_list_all_shows_cleared(self):
        a = self.state("notice", "add", "--kind", "k", "--line", "one").stdout.strip()
        b = self.state("notice", "add", "--kind", "k", "--line", "two").stdout.strip()
        self.assertNotEqual(a, b)
        self.state("notice", "clear", a)
        rows = [json.loads(x) for x in self.state("notice", "list", "--all").stdout.splitlines()]
        self.assertEqual({r["id"]: r["cleared"] for r in rows}, {a: True, b: False})
        self.state("notice", "clear", "--all")
        self.assertEqual(self.state("notice", "list").stdout, "")

    def test_notice_corrupt_exit3(self):
        self.write(os.path.join(self.root, "notices.jsonl"), "{not json\n")
        self.assertEqual(self.state("notice", "list").returncode, 3)


class NoteTest(StateCase):
    def test_note_show_empty_exit0(self):
        r = self.state("note", "show")
        self.assertEqual((r.returncode, r.stdout), (0, ""))

    def test_note_add_then_show(self):
        self.assertEqual(self.state("note", "add", "first thing").returncode, 0)
        self.state("note", "add", "second")
        lines = self.state("note", "show").stdout.splitlines()
        self.assertEqual(len(lines), 2)
        self.assertTrue(lines[0].startswith("- ") and lines[0].endswith(" first thing"))
        self.assertTrue(lines[1].endswith(" second"))


    def test_note_show_keeps_the_newest_notes_and_all_shows_everything(self):
        self.write(os.path.join(self.root, "coordinator-notes.md"),
                   "".join(f"- 2026-12-19T00:00:00+07:00 note {i} {'x' * 200}\n" for i in range(100)))
        out = self.state("note", "show").stdout
        self.assertLess(len(out), 8200)
        self.assertIn(" note 99 ", out)
        self.assertNotIn(" note 0 ", out)
        self.assertRegex(out.splitlines()[0], r"^\(\d+ older lines not shown")
        self.assertEqual(len(self.state("note", "show", "--all").stdout.splitlines()), 100)


class RuleTest(StateCase):
    def test_rule_is_in_force_until_it_ends_and_leads_the_notes(self):
        a = self.state("rule", "add", "Never squash a merge").stdout.strip()
        b = self.state("rule", "add", "The web decides  what the app does", "--kind", "product").stdout.strip()
        self.assertEqual((a, b), ("R1", "R2"))
        self.assertEqual(self.state("rule", "add", "Never squash a merge").stdout.strip(), "R1")  # same words, same rule
        self.state("note", "add", "a note")
        out = self.state("note", "show").stdout.splitlines()
        self.assertTrue(out[0].startswith("## Rules of the owner in force"))
        self.assertRegex(out[1], r"^- R1 \d{4}-\d\d-\d\d \(process\) Never squash a merge$")
        self.assertRegex(out[2], r"^- R2 \S+ \(product\) The web decides what the app does$")
        self.assertTrue(out[-1].endswith(" a note"))
        self.assertEqual(self.state("rule", "end", "R1", "--reason", "changed his mind").returncode, 0)
        self.assertNotIn("squash", self.state("rule", "list").stdout)
        self.assertIn("[ended ", self.state("rule", "list", "--all").stdout)
        self.assertEqual(self.state("rule", "add", "Never squash a merge").stdout.strip(), "R3")
        self.assertEqual([json.loads(x)["id"] for x in self.state("rule", "list", "--json").stdout.splitlines()], ["R2", "R3"])

    def test_many_rules_keep_the_output_short_and_say_so(self):
        self.write(os.path.join(self.root, "rules.jsonl"), "".join(json.dumps(
            {"id": f"R{i}", "at": "2026-12-20T00:00:00+07:00", "kind": "process", "text": f"{i} " + "x" * 400}) + "\n" for i in range(30)))
        self.state("note", "add", "newest note")
        out = self.state("note", "show").stdout
        self.assertLess(len(out), 8200)
        self.assertRegex(out, r"\(\d+ more rules in force: run `state.py rule list` now")
        self.assertIn("newest note", out)
        self.assertNotIn("more rules in force", self.state("note", "show", "--all").stdout)

    def test_refusals(self):
        self.assertEqual(self.state("rule", "add", "  ").returncode, 3)
        self.assertEqual(self.state("rule", "end", "R9").returncode, 3)
        for bad in ("broken\n", '{"id": "R1", "text": "no kind"}\n'):
            self.write(os.path.join(self.root, "rules.jsonl"), bad)
            self.assertEqual(self.state("rule", "list").returncode, 3, bad)

    def test_the_same_words_can_be_a_product_rule_too(self):
        ids = [self.state("rule", "add", "As the web does", *k).stdout.strip() for k in ((), ("--kind", "product"), ("--kind", "product"))]
        self.assertEqual(ids, ["R1", "R2", "R2"])


class HeartbeatTest(StateCase):
    def test_heartbeat_fields(self):
        self.assertEqual(self.state("heartbeat", "--terminal", "term_1").returncode, 0)
        d = json.loads(self.read(os.path.join(self.root, "heartbeat")))
        self.assertIsInstance(d["at"], int)
        self.assertGreater(d["at"], 10 ** 12)
        self.assertEqual(d["terminal"], "term_1")
        self.assertIn("iso", d)


class FileTest(StateCase):
    def test_file_write_and_dir(self):
        r = subprocess.run([sys.executable, "-I", STATE, "file", "write", "repo", "m1", "readings/ui.md"],
                           input="body\n", env={**os.environ, "HOME": self.home}, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0)
        p = os.path.join(self.root, "files", "repo", "m1", "readings", "ui.md")
        self.assertEqual(r.stdout.strip(), p)
        self.assertEqual(self.read(p), "body\n")
        r = self.state("file", "dir", "repo", "m2")
        d = os.path.join(self.root, "files", "repo", "m2")
        self.assertEqual((r.returncode, r.stdout.strip()), (0, d))
        self.assertTrue(os.path.isdir(d))

    def test_file_write_refuses_dotdot(self):
        for name in ("../x.md", "a/../../x.md", "/etc/x", "a/b/c.md"):
            r = self.state("file", "write", "repo", "m1", name)
            self.assertEqual(r.returncode, 3, name)
        self.assertFalse(os.path.exists(os.path.join(self.root, "files", "repo", "x.md")))

    def test_list_ignores_files_folder(self):
        self.mission("repo", "m1", dispatches=["ctx_a"], settled=[])
        self.write(os.path.join(self.root, "files", "repo", "m1", "pr.json"), json.dumps({"number": 1}))
        self.write(os.path.join(self.root, "files", "x.json"), "{not json")
        r = self.state("list")
        self.assertEqual((r.returncode, r.stdout.splitlines()), (0, ["repo/m1  stage=read  "]))
        r = self.state("owner", "ctx_a")
        self.assertEqual((r.returncode, r.stdout), (0, "repo m1 live\n"))



class VerificationLoopTest(StateCase):
    """Slice 1 of the verification loop: new stages, kind, file append, counters."""

    def new(self, *extra):
        return self.state("new", "app", "m1", "--run-id", "run_a", *extra)

    def load(self):
        return json.loads(self.read(os.path.join(self.root, "app", "m1.json")))

    def test_new_has_the_new_stages_skipped(self):
        self.assertEqual(self.new().returncode, 0)
        m = self.load()
        self.assertEqual([k for k in m["stages"]],
                         ["read", "validate", "scope", "spec", "plan", "preflight", "worktree", "build", "review", "verify", "pr",
                          "precheck", "ui_review", "handoff", "qa"])
        self.assertEqual(m["stages"]["validate"]["status"], "pending")
        for name in ("scope", "preflight", "verify"):
            self.assertEqual(m["stages"][name]["status"], "skipped")
        self.assertEqual((m["kind"], m["tier"], m["cases_hash"], m["counters"]), ("feature", "none", "", {}))

    def test_new_kind_bug(self):
        self.assertEqual(self.new("--kind", "bug").returncode, 0)
        self.assertEqual(self.load()["kind"], "bug")
        self.assertNotEqual(self.state("new", "app", "m2", "--run-id", "r", "--kind", "chore").returncode, 0)

    def test_abort_fails_an_active_new_stage_and_keeps_skipped(self):
        self.new()
        self.state("set", "app", "m1", "stages.verify.status=active")
        self.assertEqual(self.state("abort", "app", "m1").returncode, 0)
        m = self.load()
        self.assertEqual(m["stages"]["verify"]["status"], "failed")
        self.assertEqual(m["stages"]["scope"]["status"], "skipped")

    def test_abort_of_an_old_mission_without_the_new_stages(self):
        old = {"id": "m1", "stage": "build", "note": "", "events": [],
               "stages": {"build": {"status": "active"}}}
        self.write(os.path.join(self.root, "app", "m1.json"), json.dumps(old))
        self.assertEqual(self.state("abort", "app", "m1").returncode, 0)
        self.assertEqual(self.load()["stages"]["build"]["status"], "failed")

    def append(self, text, name="found-defects.md"):
        return subprocess.run([sys.executable, "-I", STATE, "file", "append", "app", "m1", name],
                              env={**os.environ, "HOME": self.home}, input=text, capture_output=True, text=True)

    def test_file_append_adds_rows_and_a_newline(self):
        self.assertEqual(self.append("- FD-01 | a").returncode, 0)
        r = self.append("- FD-02 | b\n")
        self.assertEqual(r.returncode, 0)
        self.assertEqual(self.read(r.stdout.strip()), "- FD-01 | a\n- FD-02 | b\n")

    def test_file_append_refuses_a_bad_name(self):
        self.assertEqual(self.append("x", name="../x").returncode, 3)

    def test_file_append_in_parallel_loses_no_row(self):
        env = {**os.environ, "HOME": self.home}
        procs = [subprocess.Popen([sys.executable, "-I", STATE, "file", "append", "app", "m1", "rows.md"],
                                  env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) for _ in range(8)]
        for i, p in enumerate(procs):
            p.stdin.write(f"- row {i} " + "x" * 5000)
            p.stdin.close()
        for p in procs:
            self.assertEqual(p.wait(), 0)
            p.stdout.close()
        lines = self.read(os.path.join(self.root, "files", "app", "m1", "rows.md")).splitlines()
        self.assertEqual(sorted(l[:8] for l in lines), sorted(f"- row {i} " for i in range(8)))
        self.assertTrue(all(len(l) == 5008 for l in lines))

    def test_file_append_waits_for_the_lock(self):
        import fcntl, time
        self.assertEqual(self.append("- first").returncode, 0)
        path = os.path.join(self.root, "files", "app", "m1", "found-defects.md")
        with open(path, "a") as held:
            fcntl.flock(held, fcntl.LOCK_EX)
            p = subprocess.Popen([sys.executable, "-I", STATE, "file", "append", "app", "m1", "found-defects.md"],
                                 env={**os.environ, "HOME": self.home}, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
            p.stdin.write("- second")
            p.stdin.close()
            time.sleep(1.0)
            self.assertIsNone(p.poll())  # still waiting: the write is behind the lock
            self.assertEqual(self.read(path), "- first\n")
            fcntl.flock(held, fcntl.LOCK_UN)
        self.assertEqual(p.wait(), 0)
        p.stdout.close()
        self.assertEqual(self.read(path), "- first\n- second\n")

    def test_count_stops_over_the_limit(self):
        self.new()
        r = self.state("count", "app", "m1", "spec_returns")
        self.assertEqual((r.returncode, r.stdout), (0, "1 1\n"))
        r = self.state("count", "app", "m1", "spec_returns")
        self.assertEqual((r.returncode, r.stdout), (5, "2 1\n"))
        self.assertEqual(self.load()["counters"]["spec_returns"], 2)

    def test_count_gate_is_per_stage_and_round(self):
        self.new()
        self.assertEqual(self.state("count", "app", "m1", "gate:read:0").returncode, 0)
        self.assertEqual(self.state("count", "app", "m1", "gate:spec:0").returncode, 0)
        self.assertEqual(self.state("count", "app", "m1", "gate:read:0").returncode, 5)

    def test_count_without_a_limit_and_on_an_old_mission(self):
        self.write(os.path.join(self.root, "app", "m1.json"), json.dumps({"id": "m1", "stage": "build", "note": ""}))
        r = self.state("count", "app", "m1", "workers")
        self.assertEqual((r.returncode, r.stdout), (0, "1 -\n"))

class EscalateTest(StateCase):
    KEYS = ["id", "created", "updated", "station", "mission", "question", "options", "recommendation",
            "detail_path", "route", "status", "answer", "delivery", "closed_reason"]

    def setUp(self):
        super().setUp()
        self.esc = os.path.join(self.root, "escalations")
        self.state("new", "app", "m1", "--run-id", "run_a", "--ticket", "WBS-1", "--title", "Fix it")

    def item(self, iid):
        return json.loads(self.read(os.path.join(self.esc, f"{iid}.json")))

    def escalate(self, *extra, mid="m1", station="review"):
        r = self.state("escalate", "app", mid, "--station", station, "--question", "Fix or decline?", *extra)
        return r, r.stdout.strip()

    def test_escalate_writes_an_outside_ask_item(self):
        r, iid = self.escalate("--option", "fix", "--option", "decline", "--recommendation", "fix",
                               "--detail", "rel/detail.md")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertRegex(iid, r"^\d{8}T\d{6}-m1-review-[0-9a-f]{4}$")
        it = self.item(iid)
        self.assertEqual(list(it), self.KEYS)
        self.assertEqual(it["id"], iid)
        self.assertEqual(it["created"], it["updated"])
        self.assertRegex(it["created"], r"[+-]\d{2}:\d{2}$")
        self.assertEqual(it["mission"], {"repo_slug": "app", "id": "m1", "ticket": "WBS-1", "title": "Fix it"})
        self.assertEqual((it["question"], it["options"], it["recommendation"]), ("Fix or decline?", ["fix", "decline"], "fix"))
        self.assertTrue(os.path.isabs(it["detail_path"]) and it["detail_path"].endswith("rel/detail.md"))
        self.assertEqual(it["route"], {"kind": "outside_ask", "run_id": "run_a"})
        self.assertEqual((it["status"], it["answer"], it["delivery"], it["closed_reason"]), ("open", None, None, None))
        self.assertTrue(self.read(os.path.join(self.esc, f"{iid}.json")).startswith('{\n  "id"'))  # 2-space indent

    def test_early_choices_item_holds_the_choices(self):
        p = os.path.join(self.root, "c.json")
        row = {"id": "A2", "topic": "Buttons", "marked": "Add", "others": ["Leave out"], "why": "w"}
        self.write(p, json.dumps([row]))
        ask = lambda path: self.state("escalate", "app", "m1", "--station", "early_choices", "--question", "1 choice",
                                      "--option", "Keep the marked answers", "--choices", path)
        it = self.item(ask(p).stdout.strip())
        self.assertEqual((it["choices"], it["station"], it["status"]), ([row], "early_choices", "open"))
        for bad in ("[]", "{}", '[{"id": "A1"}]', "no json"):
            self.write(p, bad)
            self.assertEqual(ask(p).returncode, 3, bad)
        self.assertEqual(ask(p + ".none").returncode, 3)
        self.write(p, json.dumps([row]))
        r = self.state("escalate", "app", "m1", "--station", "review", "--question", "x", "--choices", p)
        self.assertEqual(r.returncode, 3)

    def test_two_questions_of_one_mission_keep_two_items(self):
        ask = lambda q, *x: self.state("escalate", "app", "m1", "--station", "question", "--question", q, *x).stdout.strip()
        a = ask("Hide or grey the button?", "--msg-id", "msg_1", "--from-handle", "term_c")
        b = ask("Squash PR #7?")
        self.assertNotEqual(a, b)
        self.assertEqual(ask("Squash PR #7?"), b)  # the same question again: the same item
        c = ask("Hide or grey the button?", "--msg-id", "msg_2", "--from-handle", "term_c")
        self.assertNotEqual(a, c)  # another worker with the same words needs its own answer
        self.assertEqual(ask("Hide or grey the button?", "--msg-id", "msg_1", "--from-handle", "term_c"), a)
        self.assertEqual([self.item(x)["status"] for x in (a, b, c)], ["open"] * 3)

    def test_escalate_defaults_and_empty_ticket_is_null(self):
        self.state("new", "app", "m2", "--run-id", "run_b")
        r, iid = self.escalate(mid="m2", station="question")
        self.assertEqual(r.returncode, 0, r.stderr)
        it = self.item(iid)
        self.assertEqual((it["options"], it["recommendation"], it["detail_path"]), ([], None, None))
        self.assertEqual(it["mission"], {"repo_slug": "app", "id": "m2", "ticket": None, "title": ""})

    def test_escalate_worker_reply_route(self):
        r, iid = self.escalate("--msg-id", "msg_1", "--from-handle", "term_c", station="implementer_failed")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.item(iid)["route"],
                         {"kind": "worker_reply", "run_id": "run_a", "msg_id": "msg_1", "from_handle": "term_c"})

    def test_escalate_refusals_write_nothing(self):
        self.assertEqual(self.escalate("--msg-id", "msg_1")[0].returncode, 3)
        self.assertEqual(self.escalate("--from-handle", "term_c")[0].returncode, 3)
        self.assertEqual(self.escalate(mid="nope")[0].returncode, 3)
        self.assertNotEqual(self.escalate(station="bogus")[0].returncode, 0)
        self.mission("app", "old")  # no run_id
        self.assertEqual(self.escalate(mid="old")[0].returncode, 3)
        self.assertFalse(os.path.exists(self.esc) and os.listdir(self.esc))

    def test_escalate_two_stations_get_two_ids(self):
        a, b = self.escalate()[1], self.escalate(station="greptile")[1]
        self.assertNotEqual(a, b)
        self.assertEqual(sorted(os.listdir(self.esc)), sorted([f"{a}.json", f"{b}.json"]))

    def test_escalate_reuses_only_an_open_unanswered_item_of_the_same_station(self):
        first = self.escalate()[1]
        r, again = self.escalate()
        self.assertEqual((r.returncode, again), (0, first))
        self.assertEqual(os.listdir(self.esc), [f"{first}.json"])
        self.state("new", "app", "m2", "--run-id", "run_a")
        other = self.escalate(mid="m2")[1]  # another mission: its own item
        self.assertNotEqual(other, first)
        for status in ("answered", "closed"):  # a settled item is not reused
            self.set_status(first, status)
            new = self.escalate()[1]
            self.assertNotEqual(new, first)
            self.set_status(new, "closed")

    def test_escalate_replaces_a_sending_failed_or_answered_open_item(self):
        for status, answer in (("sending", {"text": "a", "at": "x"}), ("delivery_failed", {"text": "a", "at": "x"}),
                               ("open", {"text": "a", "at": "x"})):
            old = self.escalate()[1]
            it = self.item(old)
            it["status"], it["answer"] = status, answer
            self.write(os.path.join(self.esc, f"{old}.json"), json.dumps(it))
            r, new = self.escalate()
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertNotEqual(new, old, status)
            closed = self.item(old)
            self.assertEqual((closed["status"], closed["closed_reason"]), ("closed", "replaced by a new stop"), status)
            self.assertEqual((self.item(new)["status"], self.item(new)["answer"]), ("open", None))
            self.state("escalate-close", "app", "m1", "--item", new)
        self.assertEqual([n for n in os.listdir(self.esc) if ".lock" in n or ".tmp" in n], [])

    def test_escalate_leaves_a_locked_item_and_writes_a_new_one(self):
        old = self.escalate()[1]
        self.set_status(old, "sending")
        self.lock(old, 0)
        r, new = self.escalate()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotEqual(new, old)
        self.assertEqual(self.item(old)["status"], "sending")

    def test_escalate_close_closes_sending_with_an_unparsable_updated_time(self):
        bad, missing = self.items_of(2)
        for iid, value in ((bad, "not a time"), (missing, None)):
            it = self.item(iid)
            it["status"], it["updated"] = "sending", value
            self.write(os.path.join(self.esc, f"{iid}.json"), json.dumps(it))
        r = self.state("escalate-close", "app", "m1", "--reason", "r")
        self.assertEqual((r.returncode, r.stdout), (0, "2\n"), r.stderr)
        self.assertEqual([self.item(i)["status"] for i in (bad, missing)], ["closed", "closed"])

    def test_escalations_folder_is_not_a_mission_slug(self):
        self.escalate()
        r = self.state("list")
        self.assertEqual((r.returncode, r.stdout.splitlines()), (0, ["app/m1  stage=read  created"]))
        self.assertEqual(self.state("owner", "ctx_none").returncode, 3)

    def set_status(self, iid, status, age=0):
        it = self.item(iid)
        it["status"] = status
        if age:
            when = datetime.datetime.now().astimezone() - datetime.timedelta(seconds=age)
            it["updated"] = when.isoformat(timespec="seconds")
        self.write(os.path.join(self.esc, f"{iid}.json"), json.dumps(it))

    def items_of(self, n):
        """n items of mission m1, one per station (escalate reuses a pending item of a station)."""
        return [self.escalate(station=s)[1] for s in ("review", "greptile", "implementer_failed", "escalation",
                                                     "validate", "risk_gate", "question")[:n]]

    def test_escalate_close_closes_open_and_failed_of_that_mission_only(self):
        self.state("new", "app", "m2", "--run-id", "run_a")
        open_, failed, sending, answered, old_sending = self.items_of(5)
        self.set_status(failed, "delivery_failed")
        self.set_status(sending, "sending", age=10)
        self.set_status(answered, "answered", age=600)
        self.set_status(old_sending, "sending", age=61)
        other = self.escalate(mid="m2")[1]
        self.write(os.path.join(self.esc, "broken.json"), "{not json")
        r = self.state("escalate-close", "app", "m1", "--reason", "attention cleared")
        self.assertEqual((r.returncode, r.stdout), (0, "3\n"), r.stderr)
        for iid in (open_, failed, old_sending):
            it = self.item(iid)
            self.assertEqual((it["status"], it["closed_reason"]), ("closed", "attention cleared"))
        self.assertEqual([self.item(i)["status"] for i in (sending, answered, other)], ["sending", "answered", "open"])
        self.assertEqual([n for n in os.listdir(self.esc) if ".lock" in n or ".tmp" in n], [])
        r = self.state("escalate-close", "app", "m1")
        self.assertEqual(r.stdout, "0\n")

    def test_escalate_close_item_closes_only_that_item(self):
        self.state("new", "app", "m2", "--run-id", "run_a")
        a, b = self.items_of(2)
        other = self.escalate(mid="m2")[1]
        r = self.state("escalate-close", "app", "m1", "--item", b, "--reason", "task 2 retried")
        self.assertEqual((r.returncode, r.stdout), (0, "1\n"), r.stderr)
        self.assertEqual([self.item(i)["status"] for i in (a, b)], ["open", "closed"])
        self.assertEqual(self.item(b)["closed_reason"], "task 2 retried")
        # an item of another mission, or an unknown id, closes nothing
        self.assertEqual(self.state("escalate-close", "app", "m1", "--item", other).stdout, "0\n")
        self.assertEqual(self.state("escalate-close", "app", "m1", "--item", "nope").stdout, "0\n")
        self.assertEqual(self.item(other)["status"], "open")

    def test_escalate_close_without_reason_and_without_folder(self):
        self.assertEqual(self.state("escalate-close", "app", "m1").stdout, "0\n")
        iid = self.escalate()[1]
        self.assertEqual(self.state("escalate-close", "app", "m1").stdout, "1\n")
        self.assertEqual((self.item(iid)["status"], self.item(iid)["closed_reason"]), ("closed", None))

    def lock(self, iid, age):
        lock = os.path.join(self.esc, f"{iid}.lock")
        self.write(lock, "")
        t = os.path.getmtime(lock) - age
        os.utime(lock, (t, t))
        return lock

    def test_escalate_close_breaks_a_stale_lock_and_skips_a_live_one(self):
        stale, live = self.items_of(2)
        self.lock(stale, 60)
        self.lock(live, 0)
        r = self.state("escalate-close", "app", "m1")
        self.assertEqual((r.returncode, r.stdout), (4, f"1\nskipped {live}\n"))
        self.assertEqual((self.item(stale)["status"], self.item(live)["status"]), ("closed", "open"))
        self.assertTrue(os.path.exists(os.path.join(self.esc, f"{live}.lock")))
        self.assertEqual([n for n in os.listdir(self.esc) if ".stale-" in n or n == f"{stale}.lock"], [])

    def test_break_stale_lock_puts_back_a_fresh_lock(self):
        # Two breakers saw the same stale lock; the first broke it and a live holder took a fresh one.
        # The second breaker's rename then moves the fresh lock: it must put it back, not delete it.
        iid = self.escalate()[1]
        lock = self.lock(iid, 0)
        code = ("import importlib.util, sys; s = importlib.util.spec_from_file_location('st', sys.argv[1]);"
                " m = importlib.util.module_from_spec(s); s.loader.exec_module(m); m.break_stale_lock(sys.argv[2])")
        r = subprocess.run([sys.executable, "-I", "-c", code, STATE, lock],
                           env={**os.environ, "HOME": self.home}, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(os.path.exists(lock))
        self.assertEqual([n for n in os.listdir(self.esc) if ".stale-" in n], [])
        stale = self.lock(iid, 60)  # a stale one is removed
        subprocess.run([sys.executable, "-I", "-c", code, STATE, stale], env={**os.environ, "HOME": self.home})
        self.assertEqual([n for n in os.listdir(self.esc) if ".lock" in n], [])

    def test_pipeline_home_wins_over_home(self):
        other = os.path.join(self.home, "elsewhere")
        env = {**os.environ, "HOME": self.home, "PIPELINE_HOME": other}
        r = subprocess.run([sys.executable, "-I", STATE, "new", "app", "m9", "--run-id", "run_z"],
                           env=env, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(os.path.exists(os.path.join(other, "app", "m9.json")))
        self.assertFalse(os.path.exists(os.path.join(self.root, "app", "m9.json")))
        r = subprocess.run([sys.executable, "-I", STATE, "escalate", "app", "m9", "--station", "question",
                            "--question", "q"], env=env, capture_output=True, text=True)
        self.assertTrue(os.path.exists(os.path.join(other, "escalations", f"{r.stdout.strip()}.json")))
        # an empty PIPELINE_HOME falls back to HOME
        r = subprocess.run([sys.executable, "-I", STATE, "path", "app", "m1"],
                           env={**env, "PIPELINE_HOME": ""}, capture_output=True, text=True)
        self.assertEqual(r.stdout.strip(), os.path.join(self.root, "app", "m1.json"))



class LaneTest(StateCase):
    def setUp(self):
        super().setUp()
        r = self.state("new", "repo", "m1", "--run-id", "run_a", "--ticket", "WBS-1", "--title", "t")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.path = os.path.join(self.root, "repo", "m1.json")

    def lanes(self):
        return [e["lane"] for e in json.loads(self.read(self.path))["events"] if "lane" in e]

    def test_start_then_end_by_dispatch(self):
        self.assertEqual(self.state("lane", "repo", "m1", "start", "--role", "reader", "--name", "stopjob", "--dispatch", "ctx_1").returncode, 0)
        r = self.state("lane", "repo", "m1", "end", "--dispatch", "ctx_1")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip(), "lane end reader stopjob (succeeded)")
        ls = self.lanes()
        self.assertEqual([l["phase"] for l in ls], ["start", "end"])
        self.assertEqual(ls[1], {"phase": "end", "role": "reader", "name": "stopjob", "dispatch": "ctx_1", "outcome": "succeeded"})

    def test_end_by_role_and_name_with_outcome(self):
        self.state("lane", "repo", "m1", "start", "--role", "build", "--name", "task 1")
        r = self.state("lane", "repo", "m1", "end", "--role", "build", "--name", "task 1", "--outcome", "failed")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.lanes()[-1]["outcome"], "failed")

    def test_second_open_start_refused(self):
        self.state("lane", "repo", "m1", "start", "--role", "reader", "--name", "a", "--dispatch", "ctx_1")
        r = self.state("lane", "repo", "m1", "start", "--role", "reader", "--name", "b", "--dispatch", "ctx_1")
        self.assertEqual(r.returncode, 3)
        self.assertEqual(len(self.lanes()), 1)

    def test_start_again_after_end_ok(self):
        self.state("lane", "repo", "m1", "start", "--role", "review", "--name", "r1")
        self.state("lane", "repo", "m1", "end", "--role", "review", "--name", "r1")
        self.assertEqual(self.state("lane", "repo", "m1", "start", "--role", "review", "--name", "r1").returncode, 0)

    def test_end_without_open_lane_exit4(self):
        r = self.state("lane", "repo", "m1", "end", "--dispatch", "ctx_9")
        self.assertEqual(r.returncode, 4)
        self.assertEqual(self.lanes(), [])

    def test_start_needs_role_and_name(self):
        self.assertEqual(self.state("lane", "repo", "m1", "start", "--role", "reader").returncode, 2)
        self.assertEqual(self.state("lane", "repo", "m1", "start", "--role", "reader", "--name", "").returncode, 2)

    def test_settled_ends_its_lane_only(self):
        self.state("lane", "repo", "m1", "start", "--role", "build", "--name", "task 1", "--dispatch", "ctx_1")
        self.state("lane", "repo", "m1", "start", "--role", "build", "--name", "task 2", "--dispatch", "ctx_2")
        r = self.state("set", "repo", "m1", "settled+=ctx_1")
        self.assertEqual(r.returncode, 0, r.stderr)
        ends = [l for l in self.lanes() if l["phase"] == "end"]
        self.assertEqual([(l["dispatch"], l["outcome"]) for l in ends], [("ctx_1", "succeeded")])

    def test_settled_without_lane_adds_nothing(self):
        self.state("set", "repo", "m1", "settled+=ctx_7")
        self.assertEqual(self.lanes(), [])

    def test_done_and_abort_close_open_lanes(self):
        self.state("lane", "repo", "m1", "start", "--role", "greptile", "--name", "PR 1")
        self.assertEqual(self.state("done", "repo", "m1", "--reason", "merged").returncode, 0)
        ls = self.lanes()
        self.assertEqual((ls[-1]["phase"], ls[-1]["outcome"]), ("end", "closed"))
        events = json.loads(self.read(self.path))["events"]
        self.assertTrue(events[-1]["text"].startswith("DONE"))
        self.state("new", "repo", "m2", "--run-id", "run_a")
        self.state("lane", "repo", "m2", "start", "--role", "build", "--name", "task 1")
        self.state("abort", "repo", "m2", "--reason", "x")
        m2 = json.loads(self.read(os.path.join(self.root, "repo", "m2.json")))
        self.assertEqual([e["lane"]["outcome"] for e in m2["events"] if "lane" in e], [None, "closed"])

    def test_old_file_without_events(self):
        self.mission("repo", "old")
        r = self.state("lane", "repo", "old", "start", "--role", "reader", "--name", "x")
        self.assertEqual(r.returncode, 0, r.stderr)


class MetricsTest(StateCase):
    def setUp(self):
        super().setUp()
        self.state("new", "repo", "m1", "--run-id", "run_a", "--ticket", "WBS-1", "--title", "t")
        p = os.path.join(self.root, "repo", "m1.json")
        m = json.loads(self.read(p))
        m["created"] = "2026-12-08T10:00:00+07:00"
        m["counters"] = {"fix_review": 2}
        m["stages"]["pr"].update({"number": 7, "url": "https://x/pull/7", "greptile": "4/5"})
        m["events"] += [
            {"at": "2026-12-08T10:10:00+07:00", "text": "s", "lane": {"phase": "start", "role": "build", "name": "task 1", "dispatch": "c1"}},
            {"at": "2026-12-08T10:40:00+07:00", "text": "e", "lane": {"phase": "end", "role": "build", "name": "task 1", "dispatch": "c1", "outcome": "succeeded"}},
            {"at": "2026-12-08T10:20:00+07:00", "text": "s", "lane": {"phase": "start", "role": "review", "name": "r1", "dispatch": None}},
            {"at": "2026-12-08T10:30:00+07:00", "text": "e", "lane": {"phase": "end", "role": "review", "name": "r1", "dispatch": None, "outcome": "succeeded"}},
        ]
        self.write(p, json.dumps(m))
        self.metrics = os.path.join(self.root, "metrics.jsonl")

    def add(self, sha="abc"):
        return self.state("metrics", "add", "repo", "m1", "--merged-at", "2026-12-08T14:00:00+07:00",
                          "--merge-sha", sha, "--pr-created-at", "2026-12-08T12:30:00+07:00")

    def lines(self):
        r = self.state("metrics", "list")
        return [json.loads(x) for x in r.stdout.splitlines()]

    def test_fix_rounds_come_from_the_gate_block_log(self):
        rows = [("repo", "m1", "review")] * 3 + [("repo", "m1", "ui_review"), ("repo", "other", "review"), ("web", "m1", "review")]
        self.write(os.path.join(self.root, "gate-blocks.jsonl"),
                   "".join(json.dumps({"slug": s, "id": i, "gate": g}) + "\n" for s, i, g in rows) + "not json\n")
        self.assertEqual(self.add().returncode, 0)
        [line] = self.lines()
        self.assertEqual(line["review_fix_rounds"], 3)
        self.assertEqual(line["gate_blocks"], {"review": 3, "ui_review": 1})

    def test_add_computes_fields(self):
        r = self.add()
        self.assertEqual(r.returncode, 0, r.stderr)
        [line] = self.lines()
        self.assertEqual(line["id"], r.stdout.strip())
        self.assertEqual(line["mission"], {"repo_slug": "repo", "id": "m1", "ticket": "WBS-1", "title": "t"})
        self.assertEqual(line["pr"], {"number": 7, "url": "https://x/pull/7"})
        self.assertEqual(line["pr_open_to_merge_min"], 90.0)
        self.assertEqual(line["wall_minutes"], 240.0)
        self.assertEqual(line["agent_minutes"], 40.0)
        self.assertEqual(line["review_fix_rounds"], 2)
        self.assertEqual(line["gate_blocks"], {})
        self.assertEqual(line["greptile"], "4/5")
        self.assertEqual(line["risk"], {"agent": None, "phuc": None})
        self.assertIsNone(line["reverted"])

    def test_add_twice_same_merge_writes_once(self):
        first = self.add().stdout
        second = self.add().stdout
        self.assertEqual(first, second)
        self.assertEqual(len(self.read(self.metrics).splitlines()), 1)

    def test_add_without_pr_created_at(self):
        r = self.state("metrics", "add", "repo", "m1", "--merged-at", "2026-12-08T14:00:00+07:00", "--merge-sha", "s")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIsNone(self.lines()[0]["pr_open_to_merge_min"])

    def test_validate_verdict_becomes_result(self):
        p = os.path.join(self.root, "repo", "m1.json")
        m = json.loads(self.read(p))
        self.assertEqual(m["stages"]["validate"], {"status": "pending", "worker": "", "path": "", "verdict": ""})
        m["stages"]["validate"]["verdict"] = "unclear"
        self.write(p, json.dumps(m))
        self.add()
        self.assertEqual(self.lines()[0]["validate"], {"result": "paused", "phuc_verdict": None})

    def test_handoff_risk_score_and_precheck_gate_reach_the_line(self):
        p = os.path.join(self.root, "repo", "m1.json")
        m = json.loads(self.read(p))
        m["stages"]["handoff"].update({"risk": "Medium", "score": "5/5"})
        m["stages"]["precheck"]["gate"] = "GREEN"
        self.write(p, json.dumps(m))
        self.add()
        line = self.lines()[0]
        self.assertEqual((line["risk"]["agent"], line["handoff_score"], line["precheck_gate"]), ("Medium", "5/5", "GREEN"))

    def test_bad_handoff_risk_is_dropped(self):
        p = os.path.join(self.root, "repo", "m1.json")
        m = json.loads(self.read(p))
        m["stages"]["handoff"]["risk"] = "Huge"
        self.write(p, json.dumps(m))
        self.add()
        self.assertIsNone(self.lines()[0]["risk"]["agent"])

    def test_escalate_accepts_ui_review_and_qa_confirm_stations(self):
        for station in ("ui_review", "qa_confirm"):
            r = self.state("escalate", "repo", "m1", "--station", station, "--question", "q")
            self.assertEqual(r.returncode, 0, r.stderr)

    def test_escalate_accepts_precheck_station(self):
        r = self.state("escalate", "repo", "m1", "--station", "precheck", "--question", "q")
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_add_unknown_mission_exit3(self):
        r = self.state("metrics", "add", "repo", "nope", "--merged-at", "x", "--merge-sha", "s")
        self.assertEqual(r.returncode, 3)

    def test_set_hand_fields_and_fold(self):
        lid = self.add().stdout.strip()
        r = self.state("metrics", "set", lid, "risk.phuc=Medium", "validate.phuc_verdict=right",
                       'reverted={"at": "2026-12-09", "sha": "def"}', "tokens=1200")
        self.assertEqual(r.returncode, 0, r.stderr)
        line = self.lines()[0]
        self.assertEqual(line["risk"]["phuc"], "Medium")
        self.assertEqual(line["validate"]["phuc_verdict"], "right")
        self.assertEqual(line["reverted"], {"at": "2026-12-09", "sha": "def"})
        self.assertEqual(line["tokens"], 1200)
        self.state("metrics", "set", lid, "risk.phuc=null")
        self.assertIsNone(self.lines()[0]["risk"]["phuc"])

    def test_set_refuses_bad_field_value_or_line(self):
        lid = self.add().stdout.strip()
        self.assertEqual(self.state("metrics", "set", lid, "risk.phuc=Huge").returncode, 3)
        self.assertEqual(self.state("metrics", "set", lid, "greptile=5/5").returncode, 3)
        self.assertEqual(self.state("metrics", "set", lid, "tokens=-1").returncode, 3)
        self.assertEqual(self.state("metrics", "set", "nope", "risk.phuc=Low").returncode, 3)
        self.assertEqual(len(self.read(self.metrics).splitlines()), 1)

    def test_bad_rows_are_skipped(self):
        lid = self.add().stdout.strip()
        with open(self.metrics, "a") as f:
            f.write("{not json\n[1]\n" + json.dumps({"kind": "set", "id": lid, "field": "greptile", "value": "x"}) + "\n")
            f.write(json.dumps({"kind": "set", "id": [lid], "field": "risk.phuc", "value": "Low"}) + "\n")
            f.write(json.dumps({"kind": "set", "id": lid, "field": ["risk.phuc"], "value": "Low"}) + "\n")
        r = self.state("metrics", "list")
        self.assertEqual(r.returncode, 0, r.stderr)
        line = json.loads(r.stdout)
        self.assertEqual((line["greptile"], line["risk"]["phuc"]), ("4/5", None))

    def test_line_id_has_slug_and_bare_greptile_number_becomes_n_of_5(self):
        p = os.path.join(self.root, "repo", "m1.json")
        m = json.loads(self.read(p))
        m["stages"]["pr"]["greptile"] = 4
        self.write(p, json.dumps(m))
        lid = self.add().stdout.strip()
        self.assertTrue(lid.endswith("-repo-m1"), lid)
        self.assertEqual(self.lines()[0]["greptile"], "4/5")

    def test_reverted_needs_at(self):
        lid = self.add().stdout.strip()
        self.assertEqual(self.state("metrics", "set", lid, "reverted={}").returncode, 3)

    def test_metrics_and_proposals_are_not_missions(self):
        self.add()
        self.state("proposal", "add", "--title", "t", "--why", "w")
        r = self.state("list", "--all")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn("proposals", r.stdout)


class PrecheckTest(StateCase):
    def setUp(self):
        super().setUp()
        for mid in ("m1", "m2", "m3"):
            self.state("new", "repo", mid, "--run-id", "run_a", "--ticket", "WBS-1", "--title", "t", "--kind", "bug")
        self.metrics = os.path.join(self.root, "metrics.jsonl")

    def mission_json(self, mid="m1"):
        return json.loads(self.read(os.path.join(self.root, "repo", f"{mid}.json")))

    def put(self, mid, fn):
        p = os.path.join(self.root, "repo", f"{mid}.json")
        m = json.loads(self.read(p))
        fn(m)
        self.write(p, json.dumps(m))

    def src(self, name, doc):
        p = os.path.join(self.home, name)
        self.write(p, json.dumps(doc))
        return p

    def test_new_mission_has_method_and_metrics(self):
        pre = self.mission_json()["stages"]["precheck"]
        self.assertEqual(pre, {"status": "pending", "method": "", "worker": "", "path": "", "gate": "", "post": "", "metrics": {}})

    def test_pick_round_robin_and_idempotent(self):
        self.assertEqual(self.state("precheck-pick", "repo", "m1").stdout.strip(), "autogate")
        self.assertEqual(self.state("precheck-pick", "repo", "m1").stdout.strip(), "autogate")  # same mission: same, no move
        self.assertEqual(self.state("precheck-pick", "repo", "m2").stdout.strip(), "wb-ai-check")
        self.assertEqual(self.state("precheck-pick", "repo", "m3").stdout.strip(), "autogate")
        self.assertEqual(json.loads(self.read(self.coord))["precheck_rr"], "autogate")
        self.assertEqual(self.mission_json("m2")["stages"]["precheck"]["method"], "wb-ai-check")

    def test_pick_keeps_other_coordinator_fields(self):
        self.write(self.coord, json.dumps({"run_id": "run_x", "terminal": "term_1"}))
        self.state("precheck-pick", "repo", "m1")
        c = json.loads(self.read(self.coord))
        self.assertEqual((c["run_id"], c["terminal"], c["precheck_rr"]), ("run_x", "term_1", "autogate"))
        self.assertEqual(self.state("run").stdout.strip(), "run_x")

    def test_pick_forced_method_changes_mission_not_cursor(self):
        self.state("precheck-pick", "repo", "m1")  # autogate, cursor autogate
        r = self.state("precheck-pick", "repo", "m1", "--method", "wb-ai-check")
        self.assertEqual(r.stdout.strip(), "wb-ai-check")
        self.assertEqual(self.mission_json()["stages"]["precheck"]["method"], "wb-ai-check")
        self.assertEqual(json.loads(self.read(self.coord))["precheck_rr"], "autogate")
        self.assertEqual(self.state("precheck-pick", "repo", "m2").stdout.strip(), "wb-ai-check")

    def test_pick_unknown_mission_and_bad_method(self):
        self.assertEqual(self.state("precheck-pick", "repo", "nope").returncode, 3)
        self.assertNotEqual(self.state("precheck-pick", "repo", "m1", "--method", "other").returncode, 0)

    AUTOGATE = {
        "runId": "ag-1-abcd", "gate": "blocked", "gateReasons": ["unit test not red on base"],
        "expecteds": [{"id": "E1", "cases": ["C1"]}, {"id": "E2", "cases": []}, {"id": "E3", "cases": []}, {"id": "E4", "cases": []}],
        "cases": [
            {"id": "C1", "surface": "unit", "result": "passed"},
            {"id": "C2", "surface": "flutter", "result": "failed", "class": "bug-app", "expectedId": "E2"},
            {"id": "C3", "surface": "flutter", "result": "failed", "class": "test-drift"},
            {"id": "C4", "surface": "web", "result": "not-run"},
            {"id": "C5", "surface": "flutter", "result": "failed", "class": "unclassified"},
        ],
        "notVerified": ["x"],
    }

    def test_metrics_from_autogate_json(self):
        self.state("precheck-pick", "repo", "m1")
        r = self.state("precheck-metrics", "repo", "m1", "--from", self.src("autogate.json", self.AUTOGATE), "--duration-sec", "1800")
        self.assertEqual(r.returncode, 0, r.stderr)
        met = self.mission_json()["stages"]["precheck"]["metrics"]
        self.assertEqual(json.loads(r.stdout), met)
        self.assertEqual(met["method"], "autogate")
        self.assertEqual((met["surface"], met["kind"], met["duration_sec"]), ("both", "bug", 1800.0))
        self.assertEqual((met["cases_planned"], met["cases_run"], met["cases_passed"], met["cases_failed"],
                          met["cases_blocked"], met["cases_not_covered"]), (5, 4, 1, 3, 0, 1))
        self.assertEqual((met["bugs_found"], met["false_positives"]), (1, 1))
        self.assertEqual(met["expecteds_covered_pct"], 50.0)  # E1 by its cases list, E2 by a case's expectedId
        self.assertEqual(met["platforms"], ["flutter", "web"])
        self.assertEqual(met["blocked_reason"], "unit test not red on base")
        self.assertEqual(met["phase_sec"], {"setup_build": None, "unit_tdd": None, "e2e_walk": None, "report": None})
        self.assertIsNone(met["defect_patterns_checked"])
        self.assertIsNone(met["qa_escapes"])
        self.assertEqual(sorted(met), sorted([
            "method", "surface", "kind", "duration_sec", "phase_sec", "cases_planned", "cases_run", "cases_passed",
            "cases_failed", "cases_blocked", "cases_not_covered", "expecteds_covered_pct", "platforms",
            "defect_patterns_checked", "ui_audit_suspects", "bugs_found", "ui_defects_found", "false_positives",
            "blocked_reason", "fix_rounds_triggered", "qa_escapes"]))

    def test_metrics_from_precheck_v1_json(self):
        doc = {"schema": "precheck/v1", "method": "wb-ai-check", "gate": "RED", "surface": "field", "durationSec": 900,
               "phaseSec": {"setup_build": 300, "unit_tdd": 120, "e2e_walk": 420, "report": 60},
               "platforms": ["ios", "android"], "expectedsCoveredPct": 80, "defectPatternsChecked": ["P1", "P7", "P12"],
               "uiAuditSuspects": [{"screen": "a"}, {"screen": "b"}], "uiDefects": [{"x": 1}],
               "cases": [{"id": "C1", "result": "passed"}, {"id": "C2", "result": "failed", "class": "bug-app"},
                         {"id": "C3", "result": "failed", "class": "flaky"}, {"id": "C4", "result": "blocked"}]}
        r = self.state("precheck-metrics", "repo", "m2", "--from", self.src("precheck.json", doc), "--kind", "feature")
        self.assertEqual(r.returncode, 0, r.stderr)
        m = self.mission_json("m2")
        met = m["stages"]["precheck"]["metrics"]
        self.assertEqual(m["stages"]["precheck"]["method"], "wb-ai-check")  # no pick yet: taken from the file
        self.assertEqual((met["surface"], met["kind"], met["duration_sec"]), ("field", "feature", 900))
        self.assertEqual(met["phase_sec"], {"setup_build": 300, "unit_tdd": 120, "e2e_walk": 420, "report": 60})
        self.assertEqual((met["cases_run"], met["cases_blocked"], met["bugs_found"], met["false_positives"]), (3, 1, 1, 1))
        self.assertEqual((met["expecteds_covered_pct"], met["defect_patterns_checked"], met["ui_audit_suspects"],
                          met["ui_defects_found"]), (80, 3, 2, 1))
        self.assertEqual(met["platforms"], ["ios", "android"])
        self.assertIsNone(met["blocked_reason"])

    def test_metrics_refuses_bad_source(self):
        self.assertEqual(self.state("precheck-metrics", "repo", "m1", "--from", os.path.join(self.home, "none.json")).returncode, 3)
        self.write(os.path.join(self.home, "bad.json"), "{")
        self.assertEqual(self.state("precheck-metrics", "repo", "m1", "--from", os.path.join(self.home, "bad.json")).returncode, 3)

    def add_line(self, mid, gate, sha):
        self.put(mid, lambda m: m["stages"]["precheck"].update({"gate": gate}))
        return self.state("metrics", "add", "repo", mid, "--merged-at", "2026-12-08T14:00:00+07:00", "--merge-sha", sha).stdout.strip()

    def test_metrics_add_carries_method_and_precheck_and_qa_escapes_set(self):
        self.state("precheck-pick", "repo", "m1")
        self.state("precheck-metrics", "repo", "m1", "--from", self.src("a.json", self.AUTOGATE), "--duration-sec", "1800")
        self.put("m1", lambda m: m.setdefault("counters", {}).update({"fix_precheck": 2}))
        lid = self.add_line("m1", "BLOCKED", "s1")
        line = json.loads(self.state("metrics", "list").stdout.splitlines()[0])
        self.assertEqual(line["precheck_method"], "autogate")
        self.assertEqual(line["precheck"]["bugs_found"], 1)
        self.assertEqual(line["precheck"]["fix_rounds_triggered"], 2)
        self.assertIsNone(line["precheck"]["qa_escapes"])
        self.assertEqual(self.state("metrics", "set", lid, "precheck.qa_escapes=3").returncode, 0)
        self.assertEqual(json.loads(self.state("metrics", "list").stdout)["precheck"]["qa_escapes"], 3)
        self.assertEqual(self.state("metrics", "set", lid, "precheck.qa_escapes=-1").returncode, 3)
        self.assertEqual(self.state("metrics", "set", lid, "precheck.qa_escapes=1.5").returncode, 3)
        self.assertEqual(self.state("metrics", "set", lid, "precheck.qa_escapes=null").returncode, 0)

    def test_metrics_add_without_precheck(self):
        self.add_line("m1", "", "s1")
        line = json.loads(self.state("metrics", "list").stdout)
        self.assertIsNone(line["precheck_method"])
        self.assertEqual((line["precheck"]["fix_rounds_triggered"], line["precheck"]["qa_escapes"], line["precheck"]["bugs_found"]), (0, None, None))

    def test_precheck_compare(self):
        rows = [
            {"kind": "line", "id": "1", "precheck_method": "autogate", "precheck_gate": "GREEN",
             "precheck": {"surface": "field", "kind": "bug", "duration_sec": 1800, "bugs_found": 1, "false_positives": 1,
                          "expecteds_covered_pct": 50, "phase_sec": {"setup_build": 600, "unit_tdd": 300, "e2e_walk": 800, "report": 100},
                          "qa_escapes": 1}},
            {"kind": "line", "id": "2", "precheck_method": "autogate", "precheck_gate": "RED",
             "precheck": {"surface": "web", "kind": "feature", "duration_sec": 1800, "bugs_found": 2, "expecteds_covered_pct": 100}},
            {"kind": "line", "id": "3", "precheck_method": "wb-ai-check", "precheck_gate": "BLOCKED",
             "precheck": {"surface": "field", "kind": "bug", "duration_sec": 3600, "bugs_found": 3, "ui_defects_found": 2}},
            {"kind": "line", "id": "4", "precheck_method": None, "precheck_gate": "GREEN"},
        ]
        self.write(self.metrics, "\n".join(json.dumps(r) for r in rows) + "\n")
        out = json.loads(self.state("metrics", "precheck-compare", "--json").stdout)
        a, b = out["methods"]["autogate"], out["methods"]["wb-ai-check"]
        self.assertEqual((a["runs"], a["median_duration_sec"], a["bugs_found"], a["avg_bugs_per_run"], a["bugs_per_hour"]), (2, 1800, 3, 1.5, 3.0))
        self.assertEqual((a["green_rate"], a["red_rate"], a["blocked_rate"], a["human_interrupt_rate"]), (50, 50, 0, 50))
        self.assertEqual((a["median_coverage_pct"], a["qa_escapes"], a["false_positives"]), (75, 1, 1))
        self.assertEqual(a["median_phase_sec"], {"setup_build": 600, "unit_tdd": 300, "e2e_walk": 800, "report": 100})
        self.assertEqual((b["runs"], b["bugs_per_hour"], b["ui_defects_found"], b["blocked_rate"], b["qa_escapes"]), (1, 3.0, 2, 100, None))
        f = json.loads(self.state("metrics", "precheck-compare", "--surface", "web", "--json").stdout)
        self.assertEqual((f["methods"]["autogate"]["runs"], f["methods"]["wb-ai-check"]["runs"]), (1, 0))
        k = json.loads(self.state("metrics", "precheck-compare", "--kind", "bug", "--json").stdout)
        self.assertEqual((k["methods"]["autogate"]["runs"], k["methods"]["wb-ai-check"]["runs"]), (1, 1))
        t = self.state("metrics", "precheck-compare")
        self.assertEqual(t.returncode, 0, t.stderr)
        self.assertIn("wb-ai-check", t.stdout)
        self.assertIn("bugs per hour", t.stdout)

    def test_precheck_compare_empty_log(self):
        r = self.state("metrics", "precheck-compare", "--json")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout)["methods"]["autogate"]["runs"], 0)
        self.assertEqual(self.state("metrics", "precheck-compare").returncode, 0)


class ProposalTest(StateCase):
    def test_add_list_decide(self):
        r = self.state("proposal", "add", "--title", "Risk agent: shared widget", "--why", "3 disagreements",
                       "--evidence", "line-1", "--evidence", "line-2", "--target", "/x/SKILL.md")
        self.assertEqual(r.returncode, 0, r.stderr)
        pid = r.stdout.strip()
        [p] = [json.loads(x) for x in self.state("proposal", "list").stdout.splitlines()]
        self.assertEqual((p["id"], p["status"], p["evidence"], p["target"]), (pid, "needs_review", ["line-1", "line-2"], "/x/SKILL.md"))
        d = self.state("proposal", "decide", pid, "approved", "--note", "ok")
        self.assertEqual((d.returncode, d.stdout.strip()), (0, "approved"))
        p = json.loads(self.state("proposal", "list").stdout)
        self.assertEqual(p["decision"]["note"], "ok")
        self.assertEqual(self.state("proposal", "decide", pid, "rejected").returncode, 4)
        self.assertEqual(self.state("proposal", "decide", "../x", "rejected").returncode, 3)

    def test_decide_locked_or_null_file(self):
        pid = self.state("proposal", "add", "--title", "t", "--why", "w").stdout.strip()
        lock = os.path.join(self.root, "proposals", pid + ".lock")
        self.write(lock, "")
        self.assertEqual(self.state("proposal", "decide", pid, "approved").returncode, 4)
        os.remove(lock)
        self.write(os.path.join(self.root, "proposals", "nul.json"), "null")
        self.assertEqual(self.state("proposal", "decide", "nul", "approved").returncode, 3)
        self.assertFalse(os.path.exists(os.path.join(self.root, "proposals", "nul.lock")))


class EpicTest(StateCase):
    """state.py epic ...: the epic record, order checks, ready and blocked lists (design 2026-12-10)."""

    def epic_path(self, slug="R", eid="wbs-1"):
        return os.path.join(self.root, "epics", slug, f"{eid}.json")

    def kid(self, mid, stage="queue", waits=None, merged=False, queue="active", slug="R", epic="wbs-1"):
        m = {"id": mid, "ticket": mid.upper(), "stage": stage, "note": "", "epic": epic,
             "waits_for": waits or [], "merged": merged,
             "stages": {"queue": {"status": queue}, "recheck": {"status": "pending"}}}
        self.write(os.path.join(self.root, slug, f"{mid}.json"), json.dumps(m))

    def load_m(self, mid, slug="R"):
        return json.loads(self.read(os.path.join(self.root, slug, f"{mid}.json")))

    def new_epic(self, children="a,b,c"):
        r = self.state("epic", "new", "R", "wbs-1", "--run-id", "run_x", "--ticket", "WBS-1",
                       "--title", "Epic", "--repo", "/r", "--base-branch", "main", "--children", children)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r

    def order(self, obj):
        p = os.path.join(self.home, "order.json")
        self.write(p, json.dumps(obj))
        return p

    def set_building(self):
        self.assertEqual(self.state("epic", "set", "R", "wbs-1", "status=building").returncode, 0)

    # new / set / show / list
    def test_new_writes_record_and_refuses_twice(self):
        self.new_epic()
        e = json.loads(self.read(self.epic_path()))
        self.assertEqual(e["children"], ["a", "b", "c"])
        self.assertEqual((e["status"], e["ticket"], e["base_branch"], e["run_id"]), ("planning", "WBS-1", "main", "run_x"))
        self.assertEqual(e["order"], {"path": "", "json_path": "", "dispatches": [], "settled": [], "waits": 0, "applied_at": ""})
        r = self.state("epic", "new", "R", "wbs-1", "--run-id", "run_x", "--children", "a")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("exists", r.stderr)

    def test_set_events_and_show(self):
        self.new_epic()
        self.state("epic", "set", "R", "wbs-1", "status=ordering", "events+=order worker started")
        e = json.loads(self.state("epic", "show", "R", "wbs-1").stdout)
        self.assertEqual(e["status"], "ordering")
        self.assertEqual(e["events"][-1]["text"], "order worker started")

    def test_list_hides_done_and_mission_list_skips_epics(self):
        self.new_epic()
        self.assertIn("R/wbs-1  status=planning  children=3", self.state("epic", "list").stdout)
        self.state("epic", "set", "R", "wbs-1", "status=done")
        self.assertEqual(self.state("epic", "list").stdout, "")
        self.assertIn("status=done", self.state("epic", "list", "--all").stdout)
        r = self.state("list", "--all")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn("epics", r.stdout)

    # new mission with and without --epic
    def test_new_mission_without_epic_keeps_todays_fields(self):
        self.state("new", "R", "m1", "--run-id", "run_x")
        m = self.load_m("m1")
        for k in ("epic", "waits_for", "merged"):
            self.assertNotIn(k, m)
        self.assertNotIn("queue", m["stages"])
        self.assertNotIn("recheck", m["stages"])

    def test_new_mission_with_epic(self):
        self.state("new", "R", "m1", "--run-id", "run_x", "--epic", "wbs-1")
        m = self.load_m("m1")
        self.assertEqual((m["epic"], m["waits_for"], m["merged"]), ("wbs-1", [], False))
        self.assertEqual(m["stages"]["queue"], {"status": "pending"})
        self.assertEqual(m["stages"]["recheck"], {"status": "pending", "worker": "", "path": "", "verdict": ""})

    # status
    def test_status_waiting_then_all_planned(self):
        self.new_epic()
        self.kid("a")
        self.kid("b", stage="spec")
        self.assertEqual(self.state("epic", "status", "R", "wbs-1").stdout, "missing c\n")
        self.kid("c", stage="read")
        self.assertEqual(self.state("epic", "status", "R", "wbs-1").stdout, "waiting 2\n")  # b, c planning
        self.kid("b", stage="aborted")
        self.kid("c", stage="build")  # joined: already running
        self.assertEqual(self.state("epic", "status", "R", "wbs-1").stdout, "all-planned\n")
        self.kid("a", stage="done")
        self.kid("c", stage="aborted")
        self.assertEqual(self.state("epic", "status", "R", "wbs-1").stdout, "all-closed merged=0\n")
        self.kid("a", stage="done", merged=True)
        self.assertEqual(self.state("epic", "status", "R", "wbs-1").stdout, "all-closed merged=1\n")

    def test_status_missing_child_file(self):
        self.new_epic("a,b")
        self.kid("a")
        self.assertEqual(self.state("epic", "status", "R", "wbs-1").stdout, "missing b\n")

    # apply-order
    def test_apply_order_writes_waits(self):
        self.new_epic()
        for k in "abc":
            self.kid(k)
        p = self.order({"a": {"waits_for": [], "why": "first"}, "b": {"waits_for": ["a"], "why": "shares x.dart"},
                        "c": {"waits_for": [], "why": "no shared files"}})
        r = self.state("epic", "apply-order", "R", "wbs-1", p)
        self.assertEqual((r.returncode, r.stdout), (0, "1 waits\n"), r.stderr)
        self.assertEqual(self.load_m("b")["waits_for"], ["a"])
        self.assertEqual(self.load_m("a")["waits_for"], [])
        e = json.loads(self.read(self.epic_path()))
        self.assertEqual(e["status"], "building")
        self.assertTrue(e["order"]["applied_at"])
        self.assertEqual(e["order"]["json_path"], p)

    def assert_rejected(self, obj, word):
        p = self.order(obj)
        before = {k: self.read(os.path.join(self.root, "R", f"{k}.json")) for k in "abc"}
        r = self.state("epic", "apply-order", "R", "wbs-1", p)
        self.assertEqual(r.returncode, 3, r.stdout + r.stderr)
        self.assertIn(word, r.stderr)
        for k in "abc":
            self.assertEqual(self.read(os.path.join(self.root, "R", f"{k}.json")), before[k])
        self.assertEqual(json.loads(self.read(self.epic_path()))["status"], "planning")

    def test_apply_order_rejects_bad_orders(self):
        self.new_epic()
        for k in "abc":
            self.kid(k)
        ok = lambda: {"a": {"waits_for": []}, "b": {"waits_for": []}, "c": {"waits_for": []}}
        o = ok(); del o["c"]
        self.assert_rejected(o, "missing")
        o = ok(); o["z"] = {"waits_for": []}
        self.assert_rejected(o, "unknown")
        o = ok(); o["b"]["waits_for"] = ["z"]
        self.assert_rejected(o, "unknown")
        o = ok(); o["a"]["waits_for"] = ["a"]
        self.assert_rejected(o, "self")
        o = ok(); o["a"]["waits_for"] = ["c"]; o["b"]["waits_for"] = ["a"]; o["c"]["waits_for"] = ["b"]
        self.assert_rejected(o, "loop")
        self.assert_rejected("not an object", "object")

    def test_apply_order_drops_closed_children_and_rejects_waits_for_joined(self):
        self.new_epic()
        self.kid("a", stage="aborted")
        self.kid("b")
        self.kid("c", stage="build")
        # a closed child may be missing from the order; a wait on it is dropped with a note
        p = self.order({"b": {"waits_for": ["a"]}, "c": {"waits_for": []}})
        r = self.state("epic", "apply-order", "R", "wbs-1", p)
        self.assertEqual((r.returncode, r.stdout), (0, "0 waits\n"), r.stderr)
        self.assertIn("dropped wait on closed a", r.stderr)
        self.assertEqual(self.load_m("b")["waits_for"], [])
        self.state("epic", "set", "R", "wbs-1", "status=planning")
        p = self.order({"a": {"waits_for": []}, "b": {"waits_for": []}, "c": {"waits_for": ["b"]}})
        r = self.state("epic", "apply-order", "R", "wbs-1", p)
        self.assertEqual(r.returncode, 3)
        self.assertIn("running", r.stderr)
        # a joined child may be waited on
        p = self.order({"a": {"waits_for": []}, "b": {"waits_for": ["c"]}, "c": {"waits_for": []}})
        self.assertEqual(self.state("epic", "apply-order", "R", "wbs-1", p).returncode, 0)

    def test_apply_order_again_after_building_changes_nothing(self):
        self.new_epic()
        for k in "abc":
            self.kid(k)
        p = self.order({"a": {"waits_for": []}, "b": {"waits_for": ["a"]}, "c": {"waits_for": []}})
        self.state("epic", "apply-order", "R", "wbs-1", p)
        self.kid("b", stage="build", waits=["a"], queue="done")  # released, building
        before = self.read(os.path.join(self.root, "R", "b.json"))
        r = self.state("epic", "apply-order", "R", "wbs-1", p)
        self.assertEqual((r.returncode, r.stdout), (0, "1 waits\n"), r.stderr)
        self.assertEqual(self.read(os.path.join(self.root, "R", "b.json")), before)

    def test_owner_finds_the_orderer_on_its_epic(self):
        self.new_epic()
        self.state("epic", "set", "R", "wbs-1", "order.dispatches+=dsp_1")
        r = self.state("owner", "dsp_1")
        self.assertEqual((r.returncode, r.stdout), (0, "R wbs-1 epic-live\n"))
        self.state("epic", "set", "R", "wbs-1", "order.settled+=dsp_1")
        self.assertEqual(self.state("owner", "dsp_1").stdout, "R wbs-1 epic-settled\n")
        self.state("epic", "set", "R", "wbs-1", "status=done")
        self.assertEqual(self.state("owner", "dsp_1").returncode, 3)

    def test_apply_order_serial(self):
        self.new_epic("a,b,c,d")
        self.kid("a")
        self.kid("b", stage="aborted")
        self.kid("c")
        self.kid("d")
        r = self.state("epic", "apply-order", "R", "wbs-1", "--serial")
        self.assertEqual((r.returncode, r.stdout), (0, "2 waits\n"), r.stderr)
        self.assertEqual([self.load_m(k)["waits_for"] for k in "acd"], [[], ["a"], ["c"]])

    def test_apply_order_needs_json_or_serial(self):
        self.new_epic()
        self.assertEqual(self.state("epic", "apply-order", "R", "wbs-1").returncode, 2)

    # ready / blocked
    def test_ready_lists_queue_kids_whose_waits_merged(self):
        self.new_epic()
        self.kid("a", stage="merged", merged=True, queue="done")
        self.kid("b", waits=["a"])
        self.kid("c", waits=["b"])
        self.assertEqual(self.state("epic", "ready", "R", "wbs-1").stdout, "")  # not building yet
        self.set_building()
        self.assertEqual(self.state("epic", "ready", "R", "wbs-1").stdout, "b\n")
        self.kid("a", stage="done", merged=False, queue="done")
        self.assertEqual(self.state("epic", "ready", "R", "wbs-1").stdout, "")
        self.kid("a", stage="merged", merged=False, queue="done")  # joined at merged: still a merge
        self.assertEqual(self.state("epic", "ready", "R", "wbs-1").stdout, "b\n")

    def test_ready_waits_for_a_changed_early_choice(self):
        self.new_epic("a")
        self.kid("a")
        self.set_building()
        ready = lambda: self.state("epic", "ready", "R", "wbs-1").stdout
        self.state("set", "R", "a", "choices_pending=A2 Buttons: Leave out")
        self.assertEqual(ready(), "")
        self.state("set", "R", "a", "choices_pending=null", "choices_planner=ctx_9", "dispatches+=ctx_9")
        self.assertEqual(ready(), "")
        self.state("set", "R", "a", "settled+=ctx_9")
        self.assertEqual(ready(), "a\n")

    def test_ready_skips_kids_already_released(self):
        self.new_epic("a,b")
        self.kid("a")
        self.kid("b", queue="done")
        self.set_building()
        self.assertEqual(self.state("epic", "ready", "R", "wbs-1").stdout, "a\n")

    def test_blocked_lists_waits_that_can_never_be_met(self):
        self.new_epic()
        self.kid("a", stage="aborted")
        self.kid("b", stage="done", merged=False)
        self.kid("c", waits=["a", "b"])
        self.set_building()
        self.assertEqual(self.state("epic", "blocked", "R", "wbs-1").stdout, "c a aborted\nc b done\n")
        self.kid("b", stage="done", merged=True)
        self.assertEqual(self.state("epic", "blocked", "R", "wbs-1").stdout, "c a aborted\n")

    def test_blocked_skips_merged_and_released_and_reports_closed_pr(self):
        self.new_epic()
        self.kid("a", stage="aborted", merged=True)  # merged, then aborted at QA: still a merge
        self.kid("b", stage="build", waits=["x"], queue="done")  # released: never blocked
        self.kid("c", waits=["a"])
        self.set_building()
        self.assertEqual(self.state("epic", "blocked", "R", "wbs-1").stdout, "")
        self.kid("a", stage="ready")
        m = self.load_m("a"); m["pr_closed"] = True
        self.write(os.path.join(self.root, "R", "a.json"), json.dumps(m))
        self.assertEqual(self.state("epic", "blocked", "R", "wbs-1").stdout, "c a pr-closed\n")


class ReviewUxEscalateTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="state-review-ux-")
        self.root = self._tmp.name
        self.env = {**os.environ, "PIPELINE_HOME": self.root}
        subprocess.run(
            [sys.executable, STATE, "new", "APP", "m1", "--run-id", "run_1", "--ticket", "WBS-1",
             "--title", "Review UX", "--repo", "/tmp/APP", "--base-branch", "main"],
            env=self.env, check=True, capture_output=True, text=True,
        )

    def tearDown(self):
        self._tmp.cleanup()

    def test_escalate_captures_detail_snapshot_and_structured_options(self):
        detail_file = os.path.join(self.root, "files", "APP", "m1", "review.md")
        os.makedirs(os.path.dirname(detail_file), exist_ok=True)
        with open(detail_file, "wb") as f:
            f.write(b"# Frozen snapshot\nline 2\n")
        img_file = os.path.join(self.root, "files", "APP", "m1", "opt.png")
        with open(img_file, "wb") as f:
            f.write(b"\x89PNG\r\n\x1a\n")

        r = subprocess.run(
            [sys.executable, STATE, "escalate", "APP", "m1",
             "--station", "ui_review", "--question", "Pick layout",
             "--option", "Keep current",
             "--option-json", json.dumps({"label": "Grid", "image_path": img_file, "caption": "2-col"}),
             "--detail", detail_file],
            env={**self.env, "INBOX_NO_AUTOSTART": "1"},
            capture_output=True, text=True,
        )
        self.assertEqual(r.returncode, 0, r.stderr)
        iid = r.stdout.strip()
        item_path = os.path.join(self.root, "escalations", f"{iid}.json")
        with open(item_path, encoding="utf-8") as f:
            item = json.load(f)

        # Snapshot captured and matches SHA-256
        snap = item.get("detail_snapshot")
        self.assertIsInstance(snap, dict)
        self.assertEqual(snap["file"], f"{iid}.snapshot")
        self.assertEqual(snap["size"], len(b"# Frozen snapshot\nline 2\n"))
        snap_path = os.path.join(self.root, "escalations", snap["file"])
        self.assertTrue(os.path.isfile(snap_path))
        with open(snap_path, "rb") as f:
            self.assertEqual(f.read(), b"# Frozen snapshot\nline 2\n")

        # Structured options alongside string options
        self.assertEqual(item["options"][0], "Keep current")
        self.assertEqual(item["options"][1]["label"], "Grid")
        self.assertEqual(item["options"][1]["caption"], "2-col")
        self.assertEqual(item["options"][1]["image_path"], os.path.abspath(img_file))

    def test_autostart_guardrails_non_blocking(self):
        # Even with INBOX_FORCE_AUTOSTART=1 and a nonexistent node binary, escalate must succeed cleanly.
        r = subprocess.run(
            [sys.executable, STATE, "escalate", "APP", "m1",
             "--station", "review", "--question", "Check?"],
            env={**self.env, "INBOX_FORCE_AUTOSTART": "1", "INBOX_PORT": "59991", "INBOX_NODE_BIN": "/nonexistent/node-bin"},
            capture_output=True, text=True,
        )
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(r.stdout.strip())

    def test_role_config_defaults_and_overrides(self):
        # Default lookup + alias normalization
        r = subprocess.run(
            [sys.executable, STATE, "role", "get", "owner page"],
            env=self.env, capture_output=True, text=True, check=True,
        )
        self.assertEqual(r.stdout.strip(), "--agent claude --model opus --effort low")

        r_imp = subprocess.run(
            [sys.executable, STATE, "role", "get", "implementer", "--json"],
            env=self.env, capture_output=True, text=True, check=True,
        )
        imp = json.loads(r_imp.stdout)
        self.assertEqual(imp["effort"], "low")
        self.assertEqual(imp["source"], "default")

        # User override in PIPELINE_HOME/roles.json merges cleanly
        with open(os.path.join(self.root, "roles.json"), "w", encoding="utf-8") as f:
            json.dump({"ticket_post": {"model": "claude-haiku-5-5"}, "custom_role": {"agent": "codex", "model": "gpt-5"}}, f)
        r_ov = subprocess.run(
            [sys.executable, STATE, "role", "get", "ticket post", "--json"],
            env=self.env, capture_output=True, text=True, check=True,
        )
        ov = json.loads(r_ov.stdout)
        self.assertEqual(ov["agent"], "claude")
        self.assertEqual(ov["model"], "claude-haiku-5-5")
        self.assertEqual(ov["source"], "override")

        r_custom = subprocess.run(
            [sys.executable, STATE, "role", "get", "custom_role"],
            env=self.env, capture_output=True, text=True, check=True,
        )
        self.assertEqual(r_custom.stdout.strip(), "--agent codex --model gpt-5")

        # Unknown role exits 3
        r_bad = subprocess.run(
            [sys.executable, STATE, "role", "get", "nonexistent_role"],
            env=self.env, capture_output=True, text=True,
        )
        self.assertEqual(r_bad.returncode, 3)

    def test_provider_switch_and_mission_override(self):
        # Default provider is claude
        r0 = subprocess.run(
            [sys.executable, STATE, "provider", "get"],
            env=self.env, capture_output=True, text=True, check=True,
        )
        self.assertEqual(r0.stdout.strip(), "claude")

        # Switch global provider to codex
        r_set = subprocess.run(
            [sys.executable, STATE, "provider", "set", "codex", "--json"],
            env=self.env, capture_output=True, text=True, check=True,
        )
        self.assertEqual(json.loads(r_set.stdout)["provider"], "codex")

        r_imp = subprocess.run(
            [sys.executable, STATE, "role", "get", "implementer"],
            env=self.env, capture_output=True, text=True, check=True,
        )
        self.assertEqual(r_imp.stdout.strip(), "--agent codex --model gpt-6.2-sol --effort medium")

        r_rev = subprocess.run(
            [sys.executable, STATE, "role", "get", "reviewer"],
            env=self.env, capture_output=True, text=True, check=True,
        )
        self.assertEqual(r_rev.stdout.strip(), "--agent codex --model gpt-6.3-astra --effort high")

        # Switch global provider to antigravity (using alias agy)
        r_agy = subprocess.run(
            [sys.executable, STATE, "provider", "set", "agy"],
            env=self.env, capture_output=True, text=True, check=True,
        )
        self.assertEqual(r_agy.stdout.strip(), "antigravity")

        r_rdr = subprocess.run(
            [sys.executable, STATE, "role", "get", "reader"],
            env=self.env, capture_output=True, text=True, check=True,
        )
        self.assertEqual(r_rdr.stdout.strip(), "--agent antigravity --model gemini-4-hydrogen --effort high")

        # Per-mission provider override takes precedence over global provider
        subprocess.run(
            [sys.executable, STATE, "new", "app", "m-prov", "--run-id", "run_1", "--provider", "codex"],
            env=self.env, capture_output=True, text=True, check=True,
        )
        r_m = subprocess.run(
            [sys.executable, STATE, "role", "get", "advisor", "--mission", "app", "m-prov"],
            env=self.env, capture_output=True, text=True, check=True,
        )
        self.assertEqual(r_m.stdout.strip(), "--agent codex --model gpt-6.3-astra --effort medium --keep-open")

        # Explicit --provider flag overrides everything
        r_flag = subprocess.run(
            [sys.executable, STATE, "role", "get", "implementer", "--provider", "claude"],
            env=self.env, capture_output=True, text=True, check=True,
        )
        self.assertEqual(r_flag.stdout.strip(), "--agent claude --model opus --effort low")

        # Unknown provider exits 3
        r_err = subprocess.run(
            [sys.executable, STATE, "provider", "set", "unknown_llm"],
            env=self.env, capture_output=True, text=True,
        )
        self.assertEqual(r_err.returncode, 3)

    def test_proposal_draft_eval_and_metrics_risk_tier(self):
        r_p = subprocess.run(
            [sys.executable, STATE, "proposal", "add", "--title", "T", "--why", "W",
             "--draft-eval", "/tmp/drafts/eval-1.md"],
            env=self.env, capture_output=True, text=True, check=True,
        )
        pid = r_p.stdout.strip()
        with open(os.path.join(self.root, "proposals", f"{pid}.json"), encoding="utf-8") as f:
            prop = json.load(f)
        self.assertEqual(prop["draft_eval_path"], "/tmp/drafts/eval-1.md")
        self.assertIsNone(prop["dispatch"])

        # Fast-lane mission records risk_tier in metrics.jsonl
        subprocess.run(
            [sys.executable, STATE, "new", "APP", "m-fast", "--run-id", "run_1", "--risk-tier", "fast"],
            env=self.env, check=True, capture_output=True,
        )
        subprocess.run(
            [sys.executable, STATE, "metrics", "add", "APP", "m-fast",
             "--merged-at", "2026-12-15T01:00:00Z", "--merge-sha", "abc123"],
            env=self.env, check=True, capture_output=True,
        )
        r_ml = subprocess.run(
            [sys.executable, STATE, "metrics", "list"],
            env=self.env, capture_output=True, text=True, check=True,
        )
        lines = [json.loads(x) for x in r_ml.stdout.splitlines() if x.strip()]
        self.assertEqual(lines[-1]["risk_tier"], "fast")

    def test_multi_ticket_bundle_and_drop_ticket(self):
        # Create a multi-ticket bundle (deduping case-insensitively and preserving order)
        r = subprocess.run(
            [sys.executable, STATE, "new", "APP", "job-detail-fixes", "--run-id", "run_b",
             "--tickets", "WBS-101, WBS-102, wbs-101, WBS-103", "--title", "Job detail fixes"],
            env=self.env, capture_output=True, text=True, check=True,
        )
        m_path = r.stdout.strip()
        with open(m_path, encoding="utf-8") as f:
            m = json.load(f)
        self.assertEqual(m["ticket"], "WBS-101")
        self.assertEqual(m["tickets"], ["WBS-101", "WBS-102", "WBS-103"])
        self.assertEqual(m["dropped_tickets"], [])
        self.assertEqual(m["stages"]["precheck"]["posts"], {})
        self.assertEqual(m["stages"]["qa"]["pages"], {})

        # Escalation carries mission.tickets
        r_es = subprocess.run(
            [sys.executable, STATE, "escalate", "APP", "job-detail-fixes",
             "--station", "validate", "--question", "WBS-102 unclear"],
            env=self.env, capture_output=True, text=True, check=True,
        )
        iid = r_es.stdout.strip()
        with open(os.path.join(self.root, "escalations", f"{iid}.json"), encoding="utf-8") as f:
            item = json.load(f)
        self.assertEqual(item["mission"]["tickets"], ["WBS-101", "WBS-102", "WBS-103"])

        # Drop primary ticket (case-insensitive) shifts primary ticket to next active ticket
        r_drop = subprocess.run(
            [sys.executable, STATE, "drop-ticket", "APP", "job-detail-fixes", "wbs-101", "--reason", "unclear at validate"],
            env=self.env, capture_output=True, text=True, check=True,
        )
        out = json.loads(r_drop.stdout)
        self.assertEqual(out, {"dropped": "WBS-101", "tickets": ["WBS-102", "WBS-103"]})
        with open(m_path, encoding="utf-8") as f:
            m = json.load(f)
        self.assertEqual(m["ticket"], "WBS-102")
        self.assertEqual(m["tickets"], ["WBS-102", "WBS-103"])
        self.assertEqual(len(m["dropped_tickets"]), 1)
        self.assertEqual(m["dropped_tickets"][0]["ticket"], "WBS-101")
        self.assertEqual(m["dropped_tickets"][0]["reason"], "unclear at validate")

        # Drop second ticket leaves 1 active ticket
        subprocess.run(
            [sys.executable, STATE, "drop-ticket", "APP", "job-detail-fixes", "WBS-103"],
            env=self.env, capture_output=True, text=True, check=True,
        )
        # Cannot drop the last remaining ticket (exit 3)
        r_last = subprocess.run(
            [sys.executable, STATE, "drop-ticket", "APP", "job-detail-fixes", "WBS-102"],
            env=self.env, capture_output=True, text=True,
        )
        self.assertEqual(r_last.returncode, 3)

        # Unknown ticket exits 3
        r_unk = subprocess.run(
            [sys.executable, STATE, "drop-ticket", "APP", "job-detail-fixes", "WBS-999"],
            env=self.env, capture_output=True, text=True,
        )
        self.assertEqual(r_unk.returncode, 3)

        # Metrics line carries active tickets
        subprocess.run(
            [sys.executable, STATE, "metrics", "add", "APP", "job-detail-fixes",
             "--merged-at", "2026-12-15T02:00:00Z", "--merge-sha", "def456"],
            env=self.env, check=True, capture_output=True,
        )
        r_ml = subprocess.run(
            [sys.executable, STATE, "metrics", "list"],
            env=self.env, capture_output=True, text=True, check=True,
        )
        lines = [json.loads(x) for x in r_ml.stdout.splitlines() if x.strip()]
        self.assertEqual(lines[-1]["mission"]["tickets"], ["WBS-102"])


class EpicChunkingTest(StateCase):
    def test_epic_new_chunking_status_and_owner(self):
        r = self.state(
            "epic", "new", "APP", "wbs-900", "--run-id", "run_e",
            "--ticket", "WBS-900", "--title", "Big Epic",
            "--kept-tickets", "WBS-901,WBS-902,WBS-903", "--joined", "wbs-900a",
        )
        self.assertEqual(r.returncode, 0, r.stderr)
        e = json.loads(self.state("epic", "show", "APP", "wbs-900").stdout)
        self.assertEqual(e["status"], "chunking")
        self.assertEqual(e["children"], [])
        self.assertEqual(e["chunks"]["kept_tickets"], ["WBS-901", "WBS-902", "WBS-903"])
        self.assertEqual(e["chunks"]["joined"], ["wbs-900a"])

        st = self.state("epic", "status", "APP", "wbs-900")
        self.assertEqual((st.returncode, st.stdout.strip()), (0, "chunking"))

        self.state("epic", "set", "APP", "wbs-900", "chunks.dispatches+=disp_c1")
        ow = self.state("owner", "disp_c1")
        self.assertEqual((ow.returncode, ow.stdout.strip()), (0, "APP wbs-900 epic-chunk-live"))

        self.state("epic", "set", "APP", "wbs-900", "chunks.settled+=disp_c1")
        ow2 = self.state("owner", "disp_c1")
        self.assertEqual((ow2.returncode, ow2.stdout.strip()), (0, "APP wbs-900 epic-chunk-settled"))

    def test_apply_chunks_happy_path_collision_idempotency_and_order(self):
        # Pre-existing closed mission causes -r2 suffix on wbs-904
        self.mission("APP", "wbs-904", stage="done")
        # Already-running joined child
        self.mission("APP", "wbs-900a", stage="build")

        self.state(
            "epic", "new", "APP", "wbs-900", "--run-id", "run_e",
            "--kept-tickets", "WBS-901,WBS-902,WBS-903,WBS-904", "--joined", "wbs-900a",
        )
        cpath = os.path.join(self.home, "chunks.json")
        # Intentionally put solo chunk first in JSON to verify tie-break sorting
        self.write(cpath, json.dumps({
            "chunks": [
                {"id": "wbs-904", "title": "Offline sync", "tickets": ["WBS-904"], "why": "Large migration"},
                {"id": "wbs-901-job-ui", "title": "Job detail fixes", "tickets": ["WBS-903", "WBS-901", "wbs-902"], "why": "Same screen"},
            ]
        }))
        r = self.state("epic", "apply-chunks", "APP", "wbs-900", cpath)
        self.assertEqual(r.returncode, 0, r.stderr)
        out = json.loads(r.stdout)
        self.assertEqual([c["id"] for c in out["chunks"]], ["wbs-901-job-ui", "wbs-904-r2"])
        self.assertEqual(out["chunks"][0]["tickets"], ["WBS-901", "WBS-902", "WBS-903"])
        self.assertEqual(out["chunks"][1]["tickets"], ["WBS-904"])

        e = json.loads(self.state("epic", "show", "APP", "wbs-900").stdout)
        self.assertEqual(e["status"], "planning")
        self.assertEqual(e["children"], ["wbs-901-job-ui", "wbs-904-r2", "wbs-900a"])
        self.assertEqual(e["chunks"]["count"], 2)
        self.assertEqual(e["chunks"]["ticket_count"], 4)

        # Idempotent on second call
        r2 = self.state("epic", "apply-chunks", "APP", "wbs-900", cpath)
        self.assertEqual(r2.returncode, 0)
        self.assertEqual(json.loads(r2.stdout), out)

        # Spawn bundle + solo epic children and verify apply-order works on chunk IDs
        self.state("new", "APP", "wbs-901-job-ui", "--tickets", "WBS-901,WBS-902,WBS-903", "--title", "Job detail fixes", "--epic", "wbs-900", "--run-id", "run_e")
        self.state("new", "APP", "wbs-904-r2", "--ticket", "WBS-904", "--title", "Offline sync", "--epic", "wbs-900", "--run-id", "run_e")
        self.state("set", "APP", "wbs-901-job-ui", "stage=queue", "stages.queue.status=active")
        self.state("set", "APP", "wbs-904-r2", "stage=queue", "stages.queue.status=active")
        self.assertEqual(self.state("epic", "status", "APP", "wbs-900").stdout.strip(), "all-planned")

        opath = os.path.join(self.home, "order.json")
        self.write(opath, json.dumps({
            "wbs-901-job-ui": {"waits_for": [], "why": "independent"},
            "wbs-904-r2": {"waits_for": ["wbs-901-job-ui"], "why": "shared repo"},
            "wbs-900a": {"waits_for": [], "why": "already running"},
        }))
        ro = self.state("epic", "apply-order", "APP", "wbs-900", opath)
        self.assertEqual((ro.returncode, ro.stdout.strip()), (0, "1 waits"))

    def test_apply_chunks_validation_errors(self):
        self.state("epic", "new", "APP", "wbs-910", "--run-id", "run_e", "--kept-tickets", "WBS-1,WBS-2,WBS-3,WBS-4,WBS-5")
        cpath = os.path.join(self.home, "bad.json")

        bad_cases = [
            # missing ticket (WBS-5 omitted)
            {"chunks": [{"id": "c1", "title": "A", "tickets": ["WBS-1", "WBS-2"]}, {"id": "c2", "title": "B", "tickets": ["WBS-3", "WBS-4"]}]},
            # duplicate ticket
            {"chunks": [{"id": "c1", "title": "A", "tickets": ["WBS-1", "WBS-2", "WBS-3"]}, {"id": "c2", "title": "B", "tickets": ["WBS-3", "WBS-4", "WBS-5"]}]},
            # unknown ticket
            {"chunks": [{"id": "c1", "title": "A", "tickets": ["WBS-1", "WBS-2", "WBS-999"]}, {"id": "c2", "title": "B", "tickets": ["WBS-3", "WBS-4", "WBS-5"]}]},
            # exceeds max 4 tickets
            {"chunks": [{"id": "c1", "title": "All", "tickets": ["WBS-1", "WBS-2", "WBS-3", "WBS-4", "WBS-5"]}]},
            # duplicate chunk id
            {"chunks": [{"id": "c1", "title": "A", "tickets": ["WBS-1", "WBS-2"]}, {"id": "c1", "title": "B", "tickets": ["WBS-3", "WBS-4", "WBS-5"]}]},
            # invalid chunk id
            {"chunks": [{"id": "Bad_ID!", "title": "A", "tickets": ["WBS-1", "WBS-2"]}, {"id": "c2", "title": "B", "tickets": ["WBS-3", "WBS-4", "WBS-5"]}]},
        ]
        for payload in bad_cases:
            self.write(cpath, json.dumps(payload))
            r = self.state("epic", "apply-chunks", "APP", "wbs-910", cpath)
            self.assertEqual(r.returncode, 3, f"expected exit 3 for {payload}, got {r.returncode}: {r.stdout} {r.stderr}")

        # Epic remains in chunking after rejected attempts
        self.assertEqual(self.state("epic", "status", "APP", "wbs-910").stdout.strip(), "chunking")

    def test_apply_chunks_solo_fallback(self):
        self.mission("APP", "wbs-2", stage="done")
        self.state("epic", "new", "APP", "wbs-920", "--run-id", "run_e", "--kept-tickets", "WBS-1,WBS-2,WBS-3")
        r = self.state("epic", "apply-chunks", "APP", "wbs-920", "--solo")
        self.assertEqual(r.returncode, 0, r.stderr)
        out = json.loads(r.stdout)
        self.assertEqual([c["id"] for c in out["chunks"]], ["wbs-1", "wbs-2-r2", "wbs-3"])
        self.assertEqual([c["tickets"] for c in out["chunks"]], [["WBS-1"], ["WBS-2"], ["WBS-3"]])
        e = json.loads(self.state("epic", "show", "APP", "wbs-920").stdout)
        self.assertEqual(e["status"], "planning")
        self.assertEqual(e["children"], ["wbs-1", "wbs-2-r2", "wbs-3"])

    def test_epic_regroup_existing_epic_preserves_building_and_rechunks_prebuild(self):
        # Existing imported epic with 3 pre-build children, 1 building child, 1 aborted child
        self.state("new", "APP", "wbs-501", "--ticket", "WBS-501", "--epic", "wbs-500", "--run-id", "run_e")
        self.state("new", "APP", "wbs-502", "--ticket", "WBS-502", "--epic", "wbs-500", "--run-id", "run_e")
        self.state("new", "APP", "wbs-503", "--ticket", "WBS-503", "--epic", "wbs-500", "--run-id", "run_e")
        self.state("new", "APP", "wbs-504", "--ticket", "WBS-504", "--epic", "wbs-500", "--run-id", "run_e")
        self.state("new", "APP", "wbs-505", "--ticket", "WBS-505", "--epic", "wbs-500", "--run-id", "run_e")
        self.state("set", "APP", "wbs-501", "stage=read")
        self.state("set", "APP", "wbs-502", "stage=plan")
        self.state("set", "APP", "wbs-503", "stage=queue", "stages.queue.status=active")
        self.state("set", "APP", "wbs-504", "stage=build")
        self.state("abort", "APP", "wbs-505", "--reason", "not needed")
        self.state(
            "epic", "new", "APP", "wbs-500", "--run-id", "run_e",
            "--ticket", "WBS-500", "--children", "wbs-501,wbs-502,wbs-503,wbs-504,wbs-505",
        )

        r = self.state("epic", "regroup", "APP", "wbs-500")
        self.assertEqual(r.returncode, 0, r.stderr)
        out = json.loads(r.stdout)
        self.assertEqual(out["replace_ids"], ["wbs-501", "wbs-502", "wbs-503"])
        self.assertEqual(out["kept_tickets"], ["WBS-501", "WBS-502", "WBS-503"])
        self.assertEqual(out["joined"], ["wbs-504"])

        e = json.loads(self.state("epic", "show", "APP", "wbs-500").stdout)
        self.assertEqual(e["status"], "chunking")
        self.assertEqual(e["children"], [])
        self.assertEqual(e["chunks"]["kept_tickets"], ["WBS-501", "WBS-502", "WBS-503"])
        self.assertEqual(e["chunks"]["joined"], ["wbs-504"])

        # Refuses regroup while already chunking
        r_again = self.state("epic", "regroup", "APP", "wbs-500")
        self.assertEqual(r_again.returncode, 3)

        # Apply chunks works right after regroup (and auto-suffixes wbs-503 -> wbs-503-r2 since wbs-503 exists)
        cpath = os.path.join(self.home, "regroup-chunks.json")
        self.write(cpath, json.dumps({
            "chunks": [
                {"id": "wbs-501-ui", "title": "UI fixes", "tickets": ["WBS-501", "WBS-502"], "why": "Same screen"},
                {"id": "wbs-503", "title": "Solo fix", "tickets": ["WBS-503"], "why": "Isolated"},
            ]
        }))
        ra = self.state("epic", "apply-chunks", "APP", "wbs-500", cpath)
        self.assertEqual(ra.returncode, 0, ra.stderr)
        applied = json.loads(ra.stdout)
        self.assertEqual([c["id"] for c in applied["chunks"]], ["wbs-501-ui", "wbs-503-r2"])
        e2 = json.loads(self.state("epic", "show", "APP", "wbs-500").stdout)
        self.assertEqual(e2["status"], "planning")
        self.assertEqual(e2["children"], ["wbs-501-ui", "wbs-503-r2", "wbs-504"])

    def test_epic_regroup_refuses_when_fewer_than_two_prebuild(self):
        self.state("new", "APP", "wbs-601", "--ticket", "WBS-601", "--epic", "wbs-600", "--run-id", "run_e")
        self.state("new", "APP", "wbs-602", "--ticket", "WBS-602", "--epic", "wbs-600", "--run-id", "run_e")
        self.state("set", "APP", "wbs-601", "stage=build")
        self.state("set", "APP", "wbs-602", "stage=read")
        self.state("epic", "new", "APP", "wbs-600", "--run-id", "run_e", "--children", "wbs-601,wbs-602")
        r = self.state("epic", "regroup", "APP", "wbs-600")
        self.assertEqual(r.returncode, 3)

    def test_escalate_general_and_close(self):
        # Refuses without coordinator.json run_id
        r0 = self.state("escalate", "--general", "--question", "Which repo?")
        self.assertEqual(r0.returncode, 3)

        self.state("run", "--set", "run_coord_1")
        r1 = self.state("escalate", "--general", "--title", "Missing repo", "--question", "Which repo?", "--option", "APP")
        self.assertEqual(r1.returncode, 0, r1.stderr)
        id1 = r1.stdout.strip()
        self.assertIn("-coordinator-coordinator-", id1)

        item_path = os.path.join(self.root, "escalations", f"{id1}.json")
        with open(item_path, encoding="utf-8") as f:
            it = json.load(f)
        self.assertIsNone(it["mission"])
        self.assertEqual(it["station"], "coordinator")
        self.assertEqual(it["title"], "Missing repo")
        self.assertEqual(it["route"], {"kind": "outside_ask", "run_id": "run_coord_1"})

        # Identical open question dedups
        r1_dup = self.state("escalate", "--general", "--question", "Which repo?")
        self.assertEqual(r1_dup.returncode, 0)
        self.assertEqual(r1_dup.stdout.strip(), id1)

        # Distinct general question coexists
        r2 = self.state("escalate", "--general", "--question", "Restart coordinator?")
        self.assertEqual(r2.returncode, 0)
        id2 = r2.stdout.strip()
        self.assertNotEqual(id1, id2)

        # Close only id1
        rc1 = self.state("escalate-close", "--general", "--item", id1, "--reason", "answered")
        self.assertEqual(rc1.returncode, 0)
        self.assertEqual(rc1.stdout.strip(), "1")
        with open(item_path, encoding="utf-8") as f:
            self.assertEqual(json.load(f)["status"], "closed")
        with open(os.path.join(self.root, "escalations", f"{id2}.json"), encoding="utf-8") as f:
            self.assertEqual(json.load(f)["status"], "open")

    def test_chat_post_reply_show(self):
        empty = json.loads(self.state("chat", "show").stdout)
        self.assertEqual(empty["thread"], [])
        self.assertFalse(empty["discussing"])

        r_user = self.state("chat", "post", "--role", "user", "--text", "Status?")
        self.assertEqual(r_user.returncode, 0, r_user.stderr)
        r_agent = self.state("chat", "reply", "--text", "All clear")
        self.assertEqual(r_agent.returncode, 0, r_agent.stderr)

        shown = json.loads(self.state("chat", "show").stdout)
        self.assertEqual(len(shown["thread"]), 2)
        self.assertEqual(shown["thread"][0]["role"], "user")
        self.assertEqual(shown["thread"][0]["text"], "Status?")
        self.assertEqual(shown["thread"][1]["role"], "agent")
        self.assertEqual(shown["thread"][1]["text"], "All clear")
        self.assertFalse(shown["discussing"])

        limited = json.loads(self.state("chat", "show", "--limit", "1").stdout)
        self.assertEqual(len(limited["thread"]), 1)
        self.assertEqual(limited["thread"][0]["text"], "All clear")


if __name__ == "__main__":
    unittest.main()
