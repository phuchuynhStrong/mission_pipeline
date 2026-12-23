"""Tests of the three switches together: live cases, the wave and the stack. Run from the repo root:
python3 -I scripts/flow_joined_test.py -v

Each test runs the real commands on temp repos (StackCase). The walk that they follow is in
docs/superpowers/plans/2026-12-23-live-proof-joined.md.
"""
import json
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import flow_rules  # noqa: E402
import gates  # noqa: E402
from stack_test import StackCase, git  # noqa: E402
from wave_test import cases_text  # noqa: E402

NAMES = "# Spec\n\n## Names\napp: lib\nserver: no\nscreen: Rows\n\n## Design\nx\n"


class JoinedCase(StackCase):
    """c is built on a (and b); its switches are given to child_of."""

    def files(self, mid, name=""):
        return os.path.join(self.root, "files", "app", mid, name)

    def read(self, path):
        with open(path) as f:
            return f.read()

    def gh(self):
        return self.read(self.gh_log).splitlines() if os.path.exists(self.gh_log) else []

    def stages(self, mid, **by_stage):
        m = self.load(mid)
        for name, fields in by_stage.items():
            m["stages"].setdefault(name, {}).update(fields)
        self.change(mid, stages=m["stages"])

    def child_of(self, *waits, live=True, wave=True, stack=True, mid="c"):
        self.child(mid, *waits, stack=stack)
        self.change(mid, flow={"live_cases": live, "wave": wave, "stack": stack}, risk_tier="full")
        self.worktree(mid, self.ops("stack-start", mid) if waits else "origin/main")
        self.write(os.path.join(self.root, "live-cases.json"), json.dumps(
            {"repo": "app", "app": "lib", "shared": [], "roles": ["technician"], "driver": "", "prover_minutes": 45, "writer_minutes": 20}))
        self.commit(self.wt(mid), "docs/superpowers/specs/spec.md", NAMES, "docs: spec")
        self.commit(self.wt(mid), f"lib/{mid}.dart", f"{mid} 1\n", f"feat: {mid}")
        self.stages(mid, spec={"path": os.path.join(self.wt(mid), "docs/superpowers/specs/spec.md")}, build={"status": "done", "done": 1},
                    preflight={"status": "active" if live else "skipped"})
        if live:
            self.freeze(cases_text(3), mid)

    def freeze(self, text, mid="c"):
        self.write(self.files(mid, "cases.md"), text)
        self.change(mid, cases_hash="")
        self.ops("freeze-cases", mid)
        self.stages(mid, preflight={"writer": "done"})

    def result(self, name, **results):
        p = self.files("c", name)
        self.write(p, json.dumps({"gate": "GREEN", "cases": [{"case": k.replace("_", "-"), "id": k.replace("_", "-"), "result": v, "reason": "r"}
                                                             for k, v in results.items()]}))
        return p

    def base_run(self, **results):
        self.assertEqual(self.ops("base-needed", "c").split(":")[0], "run")
        self.ops("base-worktree", "c")
        r = self.run_script("mission_ops.py", "base-verdict", "app", "c", "--from", self.result("base-part.json", **results))
        self.stages("c", preflight={"status": "done", "prover": "done"})
        return r.stdout.split(":")[0]

    def live_loop(self, **results):
        self.ops("live-start", "c")
        self.stages("c", build={"live": "active"})
        self.assertEqual(self.ops("live-round", "c", "--from", self.result("live-part.json", **(results or dict(VC_01="pass", VC_02="pass", VC_03="pass")))), "pass")
        self.ops("live-verdict", "c")
        self.stages("c", build={"live": "done"})

    def wave(self, mid="c"):
        out = json.loads(self.ops("wave-start", mid))
        self.change(mid, stage="pr")
        return out

    def store(self, gate, word, *args, mid="c"):
        return self.run_script("mission_ops.py", "wave-store", "app", mid, "--gate", gate, "--verdict", word, "--head", self.load(mid)["wave"]["head"], *args)

    def wave_passes(self, greptile="GREPTILE_OK:"):
        for gate in self.load("c")["wave"]["open"]:
            if gate in self.load("c")["wave"]["open"]:
                r = self.store(gate, {"precheck": "go", "greptile": greptile}.get(gate, "APPROVED"))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def precheck(self, *who, **results):
        m = self.load("c")
        who = who or (("--head", m["wave"]["head"]) if (m.get("flow") or {}).get("wave") else ())
        return self.run_script("mission_ops.py", "precheck-verdict", "app", "c", *who, "--from",
                               self.result("precheck.json", **(results or dict(VC_01="pass", VC_02="pass", VC_03="pass"))))

    def code(self, *args, mid="c"):
        return self.run_script("mission_ops.py", args[0], "app", mid, *args[1:]).returncode

    def lane(self, dispatch, at, role="precheck", name="gate", phase="start"):
        row = {"at": at, "text": "", "lane": {"phase": phase, "role": role, "name": name, "dispatch": dispatch, "outcome": None}}
        self.change("c", events=[*self.load("c")["events"], row])

    def page(self):
        self.ops("gate-needed", "c", "--gate", "owner_page")
        self.ops("gate-pass", "c", "--gate", "owner_page")
        self.stages("c", handoff={"status": "pending"})
        self.change("c", stage="ready")

    def whole_way(self):
        self.base_run(VC_01="fail", VC_02="fail", VC_03="fail")
        self.live_loop()
        self.stages("c", pr={"number": 9, "draft": True})
        self.wave()
        self.precheck()
        self.wave_passes()
        self.page()

    def parent_fix(self, mid="a", path="lib/a.dart"):
        head = self.commit(self.wt(mid), path, "a new\n", "fix: a")
        self.prove(mid)
        return head


class ProvedTest(JoinedCase):
    def proved_head(self, **change):
        return flow_rules.proved_head({**self.load("c"), **change})

    def test_the_live_loop_the_frozen_list_and_the_wave_count(self):
        self.proved("a")
        self.child_of("a")
        self.whole_way()
        head = git(self.wt("c"), "rev-parse", "HEAD")
        self.assertEqual(self.proved_head(), head)
        m = self.load("c")
        build = m["stages"]["build"]
        for live, seen, want in (("", head, ""), ("active", head, ""), ("failed", head, ""), ("done", head, head), ("skipped", "", head),
                                 ("done", "", head), ("done", "older", "")):  # done with no head = a broken setup: the precheck is the proof
            m["stages"]["build"] = {**build, "live": live, "live_passed_head": seen}
            self.assertEqual(flow_rules.proved_head(m), want, (live, seen))
        self.assertEqual(self.proved_head(cases_hash="another"), "")  # the precheck and the page saw another list
        self.assertEqual(self.proved_head(cases_hash="another", flow={"live_cases": False, "wave": True}), head)
        self.assertEqual(self.proved_head(wave={**self.load("c")["wave"], "end": "", "open": ["ui_review"]}), "")

    def test_a_wave_without_pictures_can_be_proved(self):
        self.child_of(live=False, stack=False)
        self.commit(self.wt("c"), "lib/widgets/row.dart", "class R {}\n")
        self.stages("c", pr={"number": 9})
        self.change("c", ticket="")  # no ticket: no precheck and no pictures
        self.assertNotIn("ui_review", self.wave()["open"])
        self.wave_passes()
        self.page()
        self.assertEqual(self.proved_head(), git(self.wt("c"), "rev-parse", "HEAD"))

    def test_a_check_that_runs_again_on_his_word_takes_the_proof_away(self):
        self.proved("a")
        self.child_of("a")
        self.whole_way()
        self.change("c", wave={**self.load("c")["wave"], "end": ""})
        self.ops("wave-again", "c", "--gate", "precheck", code=4)
        self.assertEqual(self.proved_head(), "")
        self.assertEqual(self.load("c")["stages"]["precheck"]["started_head"], self.load("c")["wave"]["head"])


class ParentFixTest(JoinedCase):
    """The awaited mission gets a new commit while the child is at work."""

    def setUp(self):
        super().setUp()
        self.proved("a")
        self.child_of("a")
        self.stages("c", pr={"number": 9, "draft": True})

    def test_the_base_run_of_a_stacked_child_is_the_stack(self):
        self.ops("base-needed", "c")
        out = json.loads(self.ops("base-worktree", "c"))
        self.assertEqual(git(out["path"], "rev-parse", "HEAD"), self.ref("stack/c"))
        self.assertTrue(os.path.exists(os.path.join(out["path"], "lib/a.dart")))

    def test_the_stack_does_not_move_under_a_live_loop(self):
        self.base_run(VC_01="fail", VC_02="fail", VC_03="fail")
        self.ops("live-start", "c")
        self.stages("c", build={"live": "active"})
        self.ops("live-round", "c", "--from", self.result("live-part.json", VC_01="pass", VC_02="pass", VC_03="pass"))
        new = self.parent_fix()
        self.assertIn("live loop", self.ops("stack-sync", "c", code=4))
        self.assertTrue(self.ops("live-verdict", "c").startswith("done"))
        self.stages("c", build={"live": "done"})
        self.assertNotIn("base run again", self.ops("stack-sync", "c"))  # no older defect: nothing that the new parent can change
        self.assertEqual(self.load("c")["stack"]["on"], {"a": new})
        self.assertEqual(self.load("c")["stages"]["build"]["live"], "done")
        self.assertEqual(self.ops("live-start", "c", code=4).split(":")[0], "skip")
        self.assertEqual(set(self.wave()["open"]) >= {"review", "precheck", "greptile"}, True)

    def test_the_stack_does_not_move_under_an_open_wave_and_then_only_the_review_runs(self):
        self.base_run(VC_01="fail", VC_02="fail", VC_03="fail")
        self.live_loop()
        self.wave()
        new = self.parent_fix()
        self.assertIn("wave", self.ops("stack-sync", "c", code=4))
        self.precheck()
        self.wave_passes()
        self.ops("stack-sync", "c")
        self.assertEqual(self.load("c")["stack"]["on"], {"a": new})
        self.assertEqual(self.ops("wave-result", "c", code=7).split(":")[0], "old")
        self.assertEqual(self.wave()["open"], ["review"])
        self.wave_passes()
        self.page()
        self.assertTrue(flow_rules.proved_head(self.load("c"), lambda gate, seen, head: gate != "review"))

    def test_a_new_parent_before_the_loop_makes_the_whole_base_run_again(self):
        self.base_run(VC_01="fail", VC_02="fail", VC_03="fail")
        first = self.load("c")["stages"]["preflight"]["commit"]
        self.parent_fix(path="docs/plans/x.md")
        self.assertNotIn("base run again", self.ops("stack-sync", "c"))  # no app sees a document
        self.parent_fix()
        self.assertIn("base run again: VC-01, VC-02, VC-03", self.ops("stack-sync", "c"))
        pre = self.load("c")["stages"]["preflight"]
        self.assertEqual((pre["status"], pre["commit"] != first), ("active", True))
        self.assertEqual(self.ops("base-needed", "c"), "run: VC-01, VC-02, VC-03")
        out = json.loads(self.ops("base-worktree", "c"))
        self.assertEqual(git(out["path"], "rev-parse", "HEAD"), self.ref("stack/c"))
        self.assertIn("base run again", self.ops("stack-sync", "c"))  # it says so until the base run is over
        self.base_run(VC_01="fail", VC_02="fail", VC_03="fail")
        self.assertNotIn("base run again", self.ops("stack-sync", "c"))

    def test_after_the_loop_only_an_older_defect_is_looked_at_again(self):
        self.freeze(cases_text(3).replace("base: fails", "base: passes", 1))
        self.stages("c", preflight={"rewrite": "done"})
        self.base_run(VC_01="fail", VC_02="fail", VC_03="fail")
        self.live_loop(VC_01="fail", VC_02="pass", VC_03="pass")  # it failed before: it does not block
        self.parent_fix()
        self.assertIn("base run again: VC-01", self.ops("stack-sync", "c"))
        self.assertEqual(self.load("c")["stages"]["build"]["live"], "")
        self.ops("wave-start", "c", code=3)  # the live loop comes first
        self.assertEqual(self.base_run(VC_01="pass"), "ok")
        self.assertEqual(self.ops("live-start", "c").split(":")[0], "run changed")  # now it is a defect of this change
        self.assertIn("VC-01", self.read(self.files("c", "changed-since-live.md")))


class StartAgainTest(JoinedCase):
    """stack-restart with live cases and a wave: nothing of the old branch counts for the new one."""

    def setUp(self):
        super().setUp()
        self.proved("a")
        self.child_of("a")
        self.stages("c", pr={"number": 9, "draft": True})

    def restart(self):
        self.change("a", stage="aborted")
        self.assertEqual(self.ops("stack-restart", "c"), "origin/main")
        return self.load("c")

    def test_the_frozen_list_stays_and_every_result_goes(self):
        self.whole_way()
        for name in ("pr-title.txt", "pr-body-rest.md", "pr-text-last.json", "pr-body.md", "accepted.md", "precheck-part-1.json", "review.md"):
            self.write(self.files("c", name), "old\n")
        frozen = self.load("c")["cases_hash"]
        st = self.restart()["stages"]
        self.assertEqual(self.load("c")["cases_hash"], frozen)
        self.assertEqual((st["build"].get("live"), st["build"].get("live_passed_head")), (None, None))
        self.assertEqual(st["preflight"], {"status": "active", "writer": "done"})
        self.assertEqual(sorted(x for x in os.listdir(self.files("c")) if os.path.isfile(self.files("c", x))),
                         ["cases-frozen.md", "cases.md", "precheck.json", "review.md", "wave.lock"])  # precheck.json: the test put it there
        old = self.files("c", "before-feature-c-r2")
        self.assertTrue({"base-run.json", "live-run.json", "precheck-cases.json", "pr-body.md"} <= set(os.listdir(old)))
        self.assertEqual(self.ops("base-needed", "c"), "run: VC-01, VC-02, VC-03")
        out = json.loads(self.ops("base-worktree", "c"))
        self.assertEqual(git(out["path"], "rev-parse", "HEAD"), git(self.repo, "rev-parse", "origin/main"))
        self.commit(self.wt("c"), "lib/c.dart", "again\n")
        self.assertEqual(self.ops("live-start", "c"), "run all")
        self.stages("c", build={"status": "done"})
        self.ops("wave-start", "c", code=3)  # no live loop on the new code yet

    def test_a_loop_that_was_dropped_gets_a_new_chance(self):
        self.ops("live-drop", "c", "--why", "x", code=5)
        self.assertEqual(self.load("c")["stages"]["build"]["live"], "skipped")
        st = self.restart()["stages"]
        self.assertEqual((st["build"].get("live"), st["preflight"]["status"]), (None, "active"))

    def test_without_a_frozen_list_it_begins_at_the_first_step(self):
        self.change("c", cases_hash="")
        self.stages("c", build={"live": "skipped"}, preflight={"status": "skipped", "writer": "first", "timed_out": True})
        self.assertEqual(self.restart()["stages"]["preflight"], {"status": "skipped"})

    def test_a_writer_that_was_stopped(self):
        for writer, want in (("choices", "choices"), ("rewrite", "done"), ("wrong", "done")):
            named = "" if writer == "choices" else "VC-01"
            m = {"cases_hash": "x", "flow": {"live_cases": True}, "stages": {"preflight": {"status": "active", "writer": writer, "named": named, "choices": "A1: x"}}}
            import live_cases
            live_cases.start_again(m)
            pre = m["stages"]["preflight"]
            self.assertEqual((pre["writer"], pre["named"], pre["choices"], pre["status"]), (want, "", "A1: x", "active"))

    def test_a_late_verdict_of_the_old_wave_writes_nothing(self):
        self.base_run(VC_01="fail", VC_02="fail", VC_03="fail")
        self.live_loop()
        self.wave()
        old = self.load("c")
        lane = {"at": old["wave"]["at"], "text": "", "lane": {"phase": "start", "role": "review", "name": "r1", "dispatch": "ctx_old", "outcome": None}}
        end = {**lane, "lane": {**lane["lane"], "phase": "end", "outcome": "failed"}}
        self.change("c", events=[*old["events"], lane, end], dispatches=["ctx_old"], settled=["ctx_old"])
        tree = json.loads(self.ops("precheck-worktree", "c"))["path"]
        before = self.restart()
        self.assertNotIn("wave", before)
        late = lambda: self.run_script("mission_ops.py", "wave-store", "app", "c", "--gate", "review", "--verdict", "APPROVED", "--dispatch", "ctx_old")
        self.assertEqual(late().returncode, 3)
        self.assertEqual(self.load("c"), before)
        self.commit(self.wt("c"), "lib/c.dart", "again\n")
        self.stages("c", build={"status": "done", "live": "skipped"}, pr={"number": 10, "draft": True})
        self.change("c", events=[{**e, "at": "2026-01-01T00:00:00+00:00"} if e.get("lane") else e for e in self.load("c")["events"]])
        self.wave()
        before = self.load("c")
        self.assertEqual(late().returncode, 10)
        r = self.run_script("mission_ops.py", "wave-store", "app", "c", "--gate", "greptile", "--verdict", "none", "--head", old["wave"]["head"])
        self.assertEqual((r.returncode, self.load("c")), (10, before))
        again = json.loads(self.ops("precheck-worktree", "c"))["path"]
        self.assertEqual((again, git(again, "rev-parse", "HEAD")), (tree, before["wave"]["head"]))  # no folder has the name of the branch

    def test_no_worktree_of_the_old_branch_is_left_behind(self):
        self.base_run(VC_01="fail", VC_02="fail", VC_03="fail")
        self.live_loop()
        self.wave()
        base, check = (json.loads(self.ops(x, "c"))["path"] for x in ("base-worktree", "precheck-worktree"))
        self.restart()
        self.assertEqual(self.ops("base-worktree", "c", "--remove"), f"removed: {base}")
        self.assertEqual(self.ops("precheck-worktree-remove", "c"), f"removed: {check}")
        self.assertFalse(os.path.exists(base) or os.path.exists(check))


class EndOfDraftTest(JoinedCase):
    """One command ends a draft: pr-ready with a wave, stack-pr --ready without one. Both refuse for the same reasons."""

    def leave(self, wave):
        self.proved("a")
        self.child_of("a", live=False, wave=wave)
        self.stages("c", pr={"number": 9, "draft": True, "greptile_draft": True})
        self.end = ("pr-ready", "c") if wave else ("stack-pr", "c", "--ready")
        self.passes(wave)
        self.assertIn("not merged", self.refused())
        self.merge("a")
        self.ops("stack-sync", "c")

    def passes(self, wave):
        if wave:
            self.wave()
            self.wave_passes("none" if self.load("c")["stages"]["pr"]["draft"] else "GREPTILE_OK:")
        self.prove("c") if not wave else None

    def refused(self):
        r = self.run_script("mission_ops.py", self.end[0], "app", *self.end[1:])
        self.assertEqual(r.returncode, 3, r.stdout + r.stderr)
        return r.stderr

    def test_the_same_reasons_and_greptile_again(self):
        for wave in (True, False):
            with self.subTest(wave=wave):
                if not wave:
                    self.tearDown()
                    self.setUp()
                self.leave(wave)
                self.refused()  # the merge of the base is a commit that no review saw
                self.passes(wave)
                self.assertIn("not pushed", self.refused())
                git(self.wt("c"), "push", "-q", "origin", "feature/c")
                said = self.ops(*self.end)
                log = self.gh()
                self.assertIn("pr edit 9 --repo o/r --base main", log)  # not against a branch that is gone
                self.assertLess(log.index("pr edit 9 --repo o/r --base main"), log.index("pr ready 9 --repo o/r"))
                pr = self.load("c")["stages"]["pr"]
                self.assertTrue(pr["greptile_draft"])  # it is over only after Greptile had its turn
                if wave:
                    self.assertTrue(said.startswith("greptile:"))
                    self.assertEqual((pr["draft"], self.wave()["open"]), (False, ["greptile"]))
                    self.wave_passes("none")
                    self.assertEqual(self.ops("pr-ready", "c"), "ready")
                    self.assertFalse(self.load("c")["stages"]["pr"]["greptile_draft"])

    def test_the_other_command_is_refused_and_writes_nothing(self):
        self.leave(True)
        before = self.load("c")
        self.assertIn("pr-ready", self.ops_error("stack-pr", "c", "--ready"))
        self.assertEqual(self.load("c"), before)
        self.tearDown()
        self.setUp()
        self.leave(False)
        before = self.load("c")
        self.ops_error("pr-ready", "c")
        self.assertEqual(self.load("c"), before)

    def ops_error(self, name, *args):
        r = self.run_script("mission_ops.py", name, "app", *args)
        self.assertEqual((r.returncode, "pr ready 9 --repo o/r" in self.gh()), (3, False))
        return r.stderr


class StartIsNoPassTest(JoinedCase):
    """What a gate stores when it starts is no proof: started and not passed = it runs again."""

    def ready(self):
        self.child_of()
        self.whole_way()
        git(self.wt("c"), "push", "-q", "origin", "feature/c")
        self.assertEqual(self.ops("pr-ready", "c"), "ready")
        self.stages("c", preflight={"writer": "wrong", "named": "VC-02"})
        text = self.read(self.files("c", "cases.md"))
        at = text.index("expected: ", text.index("### VC-02")) + len("expected: ")
        self.write(self.files("c", "cases.md"), text[:at] + "now " + text[at:])
        self.ops("freeze-cases", "c")
        self.stages("c", preflight={"writer": "done", "named": ""}, build={"live": ""})
        self.ops("live-start", "c")
        self.stages("c", build={"live": "active"})
        self.ops("live-round", "c", "--from", self.result("live-part.json", VC_02="pass"))
        self.ops("live-verdict", "c")
        self.stages("c", build={"live": "done"})

    def test_a_precheck_that_failed_on_the_new_list_runs_again(self):
        self.ready()
        self.assertEqual(self.wave()["open"], ["precheck"])
        self.assertEqual(self.precheck(VC_01="pass", VC_02="fail", VC_03="pass").returncode, 5)
        self.store("precheck", "stop", "--line", "VC-02 failed")
        self.ops("wave-fix", "c")
        self.commit(self.wt("c"), "test/c_test.dart", "t\n", "test: c")
        self.assertIn("precheck", self.wave()["open"])
        self.assertIn("VC-02", self.read(self.files("c", "changed-since-precheck.md")))
        self.precheck()
        self.wave_passes()
        self.assertEqual(self.code("gate-needed", "--gate", "precheck"), 4)

    def test_a_second_start_with_nothing_between_says_the_same(self):
        self.ready()
        for gate in ("precheck", "owner_page"):
            first = self.ops("gate-needed", "c", "--gate", gate)
            self.assertEqual(self.ops("gate-needed", "c", "--gate", gate), first)
        self.assertEqual(self.wave()["open"], ["precheck"])
        self.ops("gate-pass", "c", "--gate", "owner_page")
        self.assertEqual(self.code("gate-needed", "--gate", "owner_page"), 4)

    def test_a_start_whose_reason_is_gone_still_runs(self):
        self.child_of(live=False)
        head = git(self.wt("c"), "rev-parse", "HEAD")
        for flow, want in ((True, 0), (False, 4)):  # with all switches off the answer is the one of before
            self.change("c", flow={"live_cases": False, "wave": flow, "stack": False})
            self.stages("c", review={"passed_head": head, "started_head": head})
            self.assertEqual(self.code("gate-needed", "--gate", "review"), want)


class LateResultTest(JoinedCase):
    """The result of a worker that was replaced writes nothing, also no file."""

    def snapshot(self):
        return {n: self.read(self.files("c", n)) for n in sorted(os.listdir(self.files("c"))) if n != "precheck.json"}, self.load("c")

    def test_a_late_precheck(self):
        self.child_of()
        self.base_run(VC_01="fail", VC_02="fail", VC_03="fail")
        self.live_loop()
        self.stages("c", pr={"number": 9})
        self.wave()
        self.lane("ctx_old", "2026-01-01T00:00:00+00:00")
        self.lane("ctx_new", "2099-01-01T00:00:00+00:00")
        self.assertEqual(self.precheck("--dispatch", "ctx_new", VC_01="pass", VC_02="pass", VC_03="blocked").returncode, 0)
        before = self.snapshot()
        for who in (("--dispatch", "ctx_old"), ("--head", "another")):
            self.assertEqual(self.precheck(*who).returncode, 10)
        self.assertEqual(self.run_script("mission_ops.py", "precheck-verdict", "app", "c", "--from", self.files("c", "precheck.json")).returncode, 3)
        self.assertEqual(self.snapshot(), before)
        self.store("precheck", "go")
        self.assertEqual(self.precheck("--dispatch", "ctx_new").returncode, 10)  # it has its verdict
        self.assertEqual(self.snapshot()[0], before[0])

    def test_a_late_precheck_without_a_wave(self):
        self.child_of(wave=False)
        self.lane("ctx_old", "2026-01-01T00:00:00+00:00")
        self.lane("ctx_new", "2026-01-01T01:00:00+00:00")
        self.precheck("--dispatch", "ctx_new", VC_01="pass", VC_02="pass", VC_03="blocked")
        before = self.snapshot()
        self.assertEqual(self.precheck("--dispatch", "ctx_old").returncode, 3)
        self.assertEqual(self.snapshot(), before)

    def test_a_late_base_run_and_a_late_live_loop(self):
        self.child_of(wave=False)
        self.ops("base-needed", "c")
        self.ops("base-worktree", "c")
        self.lane("p1", "2026-01-01T00:00:00+00:00", "prover", "base run")
        self.lane("p2", "2026-01-01T01:00:00+00:00", "prover", "base run")
        part = self.result("base-part.json", VC_01="fail", VC_02="fail", VC_03="fail")
        before = self.snapshot()
        self.assertEqual(self.code("base-verdict", "--from", part, "--dispatch", "p1"), 3)
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(self.code("base-verdict", "--from", part, "--dispatch", "p2"), 0)
        self.stages("c", preflight={"status": "done", "prover": "done"})
        self.ops("live-start", "c")
        self.stages("c", build={"live": "active"})
        self.lane("l1", "2026-01-01T02:00:00+00:00", "live", "loop")
        self.lane("l2", "2026-01-01T03:00:00+00:00", "live", "loop")
        part = self.result("live-part.json", VC_01="pass", VC_02="pass", VC_03="pass")
        before = self.snapshot()
        self.assertEqual(self.code("live-round", "--from", part, "--dispatch", "l1"), 3)
        self.assertEqual(self.code("live-verdict", "--dispatch", "l1"), 3)
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(self.code("live-round", "--from", part, "--dispatch", "l2"), 0)
        self.assertEqual(self.code("live-verdict", "--dispatch", "l2"), 0)


class OlderDefectTest(JoinedCase):
    """VC-01 must pass before the change, but it fails there: a defect of the awaited mission a."""

    def setUp(self):
        super().setUp()
        self.proved("a")
        self.child_of("a")
        self.stages("c", pr={"number": 9, "draft": True})
        self.freeze(cases_text(3).replace("base: fails", "base: passes", 1))
        self.stages("c", preflight={"rewrite": "done"})
        self.base_run(VC_01="fail", VC_02="fail", VC_03="fail")

    def test_the_fix_comes_in_together_with_the_merge(self):
        self.live_loop(VC_01="fail", VC_02="pass", VC_03="pass")
        self.parent_fix()
        self.merge("a")
        said = self.ops("stack-sync", "c")
        self.assertIn("all awaited missions are merged", said)
        self.assertIn("base run again: VC-01", said)
        self.assertIn("base run again: VC-01", self.ops("stack-sync", "c"))  # a stop before the line was read
        self.assertEqual(self.load("c")["stages"]["build"]["live"], "")
        self.assertEqual(self.base_run(VC_01="pass"), "ok")
        out = json.loads(self.ops("base-worktree", "c"))
        self.assertEqual(git(out["path"], "rev-parse", "HEAD"), git(self.repo, "rev-parse", "origin/main"))
        self.assertEqual(self.ops("live-start", "c").split(":")[0], "run changed")
        # a later merge of the base is no reason
        up = os.path.join(self.t, "server")
        self.commit(up, "lib/other.dart", "x\n")
        git(up, "push", "-q", "origin", "main")
        git(self.wt("c"), "fetch", "-q", "origin")
        git(self.wt("c"), "merge", "-q", "--no-edit", "origin/main")
        self.assertEqual(self.ops("stack-sync", "c"), "no stack")

    def test_a_dropped_loop_runs_the_precheck_and_the_page_again(self):
        self.ops("live-drop", "c", "--why", "x", code=5)
        self.wave()
        self.assertEqual(self.precheck(VC_01="fail", VC_02="pass", VC_03="pass").returncode, 0)
        self.wave_passes()
        self.page()
        self.parent_fix()
        self.assertIn("base run again", self.ops("stack-sync", "c"))
        self.base_run(VC_01="pass", VC_02="fail", VC_03="fail")
        self.assertIn("precheck", self.wave()["open"])
        self.assertEqual(self.precheck(VC_01="fail", VC_02="pass", VC_03="pass").returncode, 5)
        self.assertEqual(self.code("gate-needed", "--gate", "owner_page"), 0)
        self.child("d", "c")
        self.ops("stack-start", "d", code=4)

    def test_a_stop_after_the_state_is_repaired_by_the_same_command(self):
        self.live_loop(VC_01="fail", VC_02="pass", VC_03="pass")
        rows = self.read(self.files("c", "base-run.json"))
        self.parent_fix()
        self.ops("stack-sync", "c")
        self.assertEqual(self.read(self.files("c", "base-run.json")), rows)  # one write, the state: there is no middle
        self.assertIn("base run again: VC-01", self.ops("stack-sync", "c"))
        self.assertEqual(self.ops("base-needed", "c"), "run: VC-01")


class TwoMovesTest(OlderDefectTest):
    """The stack moves again before the base run of the first move has ended."""
    test_the_fix_comes_in_together_with_the_merge = test_a_dropped_loop_runs_the_precheck_and_the_page_again = None
    test_a_stop_after_the_state_is_repaired_by_the_same_command = None

    def test_the_waiting_case_waits_for_the_newest_commit(self):
        for merged in (False, True):
            with self.subTest(merged=merged):
                if merged:
                    self.tearDown()
                    self.setUp()
                self.live_loop(VC_01="fail", VC_02="pass", VC_03="pass")
                self.parent_fix()
                self.assertIn("base run again: VC-01", self.ops("stack-sync", "c"))
                self.parent_fix(path="lib/a2.dart")
                if merged:
                    self.merge("a")
                self.assertIn("base run again: VC-01", self.ops("stack-sync", "c"))
                self.assertEqual(self.base_run(VC_01="fail"), "ok")
                self.assertEqual(self.code("base-needed"), 4)
                self.assertNotIn("base run again", self.ops("stack-sync", "c"))
                self.assertEqual(self.ops("live-start", "c", code=4).split(":")[0], "skip")  # still an older defect

    def test_a_result_of_the_older_commit_does_not_count(self):
        self.stages("c", preflight={"status": "active"})
        os.remove(self.files("c", "base-run.json"))  # the first base run: no result was read yet
        self.ops("base-needed", "c")
        self.ops("base-worktree", "c")
        self.stages("c", preflight={"prover": "active"})
        part = self.result("base-part.json", VC_01="fail", VC_02="fail", VC_03="fail")
        self.parent_fix()
        self.ops("stack-sync", "c")
        said = self.ops("base-verdict", "c", "--from", part, code=7)
        self.assertTrue(said.startswith("again: VC-01, VC-02, VC-03") and "older commit" in said, said)
        self.assertEqual(self.ops("base-needed", "c"), "run: VC-01, VC-02, VC-03")
        self.assertEqual(self.base_run(VC_01="pass", VC_02="fail", VC_03="fail"), "ok")


class OpenAgainTest(JoinedCase):
    """The pull request of an awaited mission was closed and is open again: one command ends the wait of each child."""

    def wait_for(self, mid, awaited, station="epic_wait"):
        """What the coordinator does for a line of epic blocked, or for exit 7 of stack-sync."""
        self.run_script("state.py", "set", "app", mid, f"events+=epic wait {awaited}",
                        f"attention.reason=built on T-{awaited}, which is pr-closed without a merge")
        r = self.run_script("state.py", "escalate", "app", mid, "--station", station, "--question", "q", "--option", "Abort mission")
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout.strip()

    def item(self, iid):
        for d, _, names in os.walk(self.root):
            if f"{iid}.json" in names:
                with open(os.path.join(d, f"{iid}.json")) as f:
                    return json.load(f)["status"]

    def open_again(self, mid="a", code=0):
        r = self.run_script("state.py", "pr-reopened", "app", mid)
        self.assertEqual(r.returncode, code, r.stdout + r.stderr)
        return r.stdout

    def texts(self, mid):
        return [e["text"] for e in self.load(mid)["events"]]

    def test_a_stacked_child_goes_on(self):
        self.proved("a")
        self.child_of("a", live=False)
        self.change("a", pr_closed=True)
        self.assertIn("a pr-closed", self.ops("stack-sync", "c", code=7))
        iid = self.wait_for("c", "a")
        self.assertIn("c", self.open_again())
        m = self.load("c")
        self.assertEqual((self.load("a")["pr_closed"], m["attention"], self.item(iid)), (None, None, "closed"))
        self.assertEqual(self.texts("c")[-1], "epic wait over a")
        self.ops("stack-sync", "c")
        before = m
        self.open_again()  # a second run changes nothing
        self.assertEqual(self.load("c")["events"], before["events"])
        self.change("a", stage="aborted")  # later it is closed for good: exit 7, and the newest event says that nobody was asked yet
        self.ops("stack-sync", "c", code=7)
        self.assertEqual(self.texts("c")[-1], "epic wait over a")
        self.open_again(code=3)
        self.wait_for("c", "a")
        self.assertEqual([x for x in self.texts("c") if x.startswith("epic wait")], ["epic wait a", "epic wait over a", "epic wait a"])

    def test_a_child_in_the_queue_with_all_switches_off(self):
        self.child("a", stack=False)
        self.child("k", "a", stack=False)
        self.child("other", stack=False)
        for mid in ("a", "k", "other"):
            m = self.load(mid)
            m.pop("flow")
            self.write(self.path(mid), json.dumps(m))
        self.change("a", pr_closed=True)
        iid = self.wait_for("k", "a")
        other = self.load("other")
        self.open_again()
        self.assertEqual((self.load("k")["attention"], self.item(iid), self.load("k")["stage"]), (None, "closed", "queue"))
        self.assertEqual(self.load("other"), other)

    def test_only_the_card_and_the_attention_of_this_wait(self):
        self.child("a", stack=False)
        self.child("k", "a", stack=False)
        self.child("never", "a", stack=False)
        self.change("a", pr_closed=True)
        iid = self.wait_for("k", "a")
        mine = self.run_script("state.py", "escalate", "app", "k", "--station", "question", "--question", "q").stdout.strip()
        self.change("k", attention={"terminal": "t1", "reason": "a builder failed"})
        never = self.load("never")
        self.open_again()
        self.assertEqual((self.load("k")["attention"]["reason"], self.item(iid), self.item(mine)), ("a builder failed", "closed", "open"))
        self.assertEqual(self.load("never"), never)  # nobody was asked about it

    def test_two_awaited_missions_were_closed(self):
        for mid in ("a", "b"):
            self.child(mid, stack=False)
            self.change(mid, pr_closed=True)
        self.child("k", "a", "b", stack=False)
        self.wait_for("k", "a")
        self.wait_for("k", "b")  # the same card
        self.open_again()
        self.assertEqual(self.texts("k")[-2:], ["epic wait over a", "epic wait over b"])  # so the next E4 asks about b alone
        self.assertIsNone(self.load("k")["attention"])

    def test_an_answer_that_is_on_its_way_and_a_wait_that_was_dropped(self):
        self.child("a", stack=False)
        self.child("k", "a", stack=False)
        self.child("dropped", stack=False)
        self.change("a", pr_closed=True)
        iid = self.wait_for("k", "a")
        self.wait_for("dropped", "a")
        path = next(os.path.join(d, f"{iid}.json") for d, _, names in os.walk(self.root) if f"{iid}.json" in names)
        item = json.loads(self.read(path))
        self.write(path, json.dumps({**item, "status": "sending", "updated": "2099-01-01T00:00:00+00:00"}))
        before = self.load("k"), self.load("dropped")
        self.assertIn(f"skipped {iid}", self.open_again(code=4))
        self.assertEqual((self.load("k"), self.load("dropped")), before)
        self.write(path, json.dumps({**item, "status": "answered"}))
        self.open_again()  # the same command does the rest
        self.assertEqual(self.texts("k")[-1], "epic wait over a")

    def test_a_wait_of_the_old_branch_is_over_already(self):
        self.child("a", stack=False)
        self.child("k", "a", stack=False)
        self.wait_for("k", "a")
        self.run_script("state.py", "set", "app", "k", "events+=started again on feature/k-r2", "attention=null")
        before = self.load("k")
        self.open_again()
        self.assertEqual(self.load("k"), before)


class NewTextAfterAMoveTest(OlderDefectTest):
    test_the_fix_comes_in_together_with_the_merge = test_a_dropped_loop_runs_the_precheck_and_the_page_again = None
    test_a_stop_after_the_state_is_repaired_by_the_same_command = None

    def test_a_case_with_a_new_text_ends_after_one_base_run(self):
        self.parent_fix()
        self.ops("stack-sync", "c")
        self.assertEqual(self.base_run(VC_01="fail", VC_02="fail", VC_03="fail"), "ok")  # rows and "again" of commit 1
        self.live_loop(VC_01="fail", VC_02="pass", VC_03="pass")
        self.parent_fix(path="lib/a2.dart")
        self.ops("stack-sync", "c")  # commit 2: VC-02 is no older defect, its row stays
        self.stages("c", preflight={"writer": "wrong", "named": "VC-02", "status": "active"})
        p = self.files("c", "cases.md")
        self.write(p, self.read(p).replace("### VC-02 case 2", "### VC-02 another", 1))
        self.ops("freeze-cases", "c")
        self.stages("c", preflight={"writer": "done", "named": ""})
        self.assertIn("VC-02", self.ops("base-needed", "c"))
        self.assertEqual(self.base_run(VC_01="fail", VC_02="fail"), "ok")
        self.assertEqual(self.code("base-needed"), 4)


class UnreadResultTest(JoinedCase):
    def test_a_result_of_the_older_stack_for_a_case_with_a_new_text(self):
        self.proved("a")
        self.child_of("a")
        self.stages("c", pr={"number": 9, "draft": True})
        self.base_run(VC_01="fail", VC_02="fail", VC_03="fail")
        self.live_loop()
        self.stages("c", build={"live": ""}, preflight={"writer": "wrong", "named": "VC-02", "status": "active", "rewrite": "done"})
        p = self.files("c", "cases.md")
        text = self.read(p)
        at = text.index("### VC-02")
        self.write(p, text[:at] + text[at:].replace("base: fails", "base: passes", 1))
        self.ops("freeze-cases", "c")
        self.stages("c", preflight={"writer": "done", "named": ""})
        self.assertEqual(self.ops("base-needed", "c"), "run: VC-02")
        self.ops("base-worktree", "c")
        part = self.result("base-part.json", VC_02="fail")
        self.parent_fix()
        self.ops("stack-sync", "c")
        self.assertTrue(self.ops("base-verdict", "c", "--from", part, code=7).startswith("again: VC-02"))
        self.assertEqual(self.ops("base-needed", "c"), "run: VC-02")


class RiskGateTest(JoinedCase):
    """No card and no "merge when you like" for a head that is not proved, when a switch is on."""

    def gate(self):
        r = self.run_script("mission_ops.py", "risk-gate", "app", "c")
        card = self.run_script("state.py", "escalate", "app", "c", "--station", "risk_gate", "--question", "q", "--option", "I will merge")
        self.assertEqual(r.returncode, card.returncode, r.stderr + card.stderr)
        self.assertEqual(r.stderr, card.stderr)
        self.run_script("state.py", "escalate-close", "app", "c", "--reason", "x")
        return r.returncode, r.stderr

    def by_hand(self):
        """The gates of the flow without a wave."""
        for gate in ("review", "greptile", "precheck", "owner_page"):
            self.ops("gate-needed", "c", "--gate", gate)
            self.ops("gate-pass", "c", "--gate", gate)
        self.stages("c", ui_review={"status": "skipped"})
        self.change("c", stage="ready")

    def test_live_cases_alone(self):
        self.child_of(wave=False, stack=False)
        self.base_run(VC_01="fail", VC_02="fail", VC_03="fail")
        self.live_loop()
        self.by_hand()
        self.assertEqual(self.gate()[0], 0)
        self.stages("c", build={"live": "active"}, precheck={"started_head": "x"})
        code, said = self.gate()
        self.assertEqual((code, "live loop" in said, "precheck" in said, "greptile" in said), (3, True, True, False), said)

    def test_a_stack_that_is_gone_before_the_pull_request(self):
        self.proved("a")
        self.child_of("a", live=False, wave=False)
        self.merge("a")
        self.ops("stack-sync", "c")
        self.change("c", stage="ready")
        self.assertIn("review", self.gate()[1])
        self.by_hand()
        self.assertEqual(self.gate()[0], 0)

    def test_a_commit_after_the_wave_and_a_page_that_failed(self):
        self.child_of(live=False, stack=False)
        self.stages("c", pr={"number": 9})
        self.wave()
        self.wave_passes()
        git(self.wt("c"), "push", "-q", "origin", "feature/c")
        self.ops("pr-ready", "c")
        self.ops("gate-needed", "c", "--gate", "owner_page")
        self.change("c", stage="ready")
        self.assertIn("owner_page", self.gate()[1])
        self.stages("c", handoff={"page_failed": True})
        self.assertEqual(self.gate()[0], 0)
        self.commit(self.wt("c"), "lib/c_service.dart", "late\n")
        code, said = self.gate()
        self.assertEqual((code, "review" in said, "precheck" in said, "owner_page" in said), (3, True, True, True), said)  # that page was of older code
        self.ops("gate-needed", "c", "--gate", "owner_page")  # a new page starts
        self.assertNotIn("page_failed", self.load("c")["stages"]["handoff"])

    def test_all_switches_off(self):
        self.child_of(live=False, wave=False, stack=False)
        self.assertEqual(self.gate(), (0, ""))

    def test_a_ui_check_that_is_not_needed_any_more(self):
        self.child_of(live=False, stack=False)
        self.stages("c", pr={"number": 9})
        self.commit(self.wt("c"), "lib/widgets/row.dart", "class R {}\n")
        self.wave()
        for gate, word in (("review", "APPROVED"), ("greptile", "GREPTILE_OK:"), ("ui_code", "FIX:"), ("precheck", "go"), ("ui_review", "APPROVED")):
            self.store(gate, word)
        self.ops("wave-fix", "c")
        git(self.wt("c"), "rm", "-q", "lib/widgets/row.dart")
        git(self.wt("c"), "commit", "-q", "-m", "fix: no row")
        self.wave()
        self.wave_passes()
        self.page()
        self.assertEqual(self.gate()[0], 0)


class StopBetweenTwoWritesTest(JoinedCase):
    def interrupted(self, *args):
        """The command, killed at its state.save (before = the save did not happen) or right after it."""
        code = ("import sys; sys.path.insert(0, sys.argv.pop(1)); when = sys.argv.pop(1)\nimport mission_ops, state\nreal = state.save\n"
                "def save(*a):\n    if when == 'after': real(*a)\n    raise KeyboardInterrupt\nstate.save = save\nmission_ops.main()\n")
        import subprocess
        for when in ("before", "after"):
            yield when, lambda: subprocess.run([sys.executable, "-c", code, HERE, when, *args], capture_output=True,
                                               env={**os.environ, "PIPELINE_HOME": self.root})

    def test_freeze_and_remove(self):
        for command in (("freeze-cases", "app", "c"), ("live-remove", "app", "c", "--case", "VC-03")):
            for when, run in self.interrupted(*command):
                with self.subTest(command=command[0], when=when):
                    self.tearDown()
                    self.setUp()
                    self.child_of(wave=False)
                    if command[0] == "freeze-cases":
                        self.stages("c", preflight={"writer": "wrong", "named": "VC-02"})
                        p = self.files("c", "cases.md")
                        self.write(p, self.read(p).replace("### VC-02", "### VC-02 changed", 1))
                    self.assertNotEqual(run().returncode, 0)
                    self.ops(command[0], *command[2:])
                    self.assertEqual(self.ops("freeze-cases", "c", "--check"), "same")
                    self.assertEqual(self.read(self.files("c", "cases.md")), self.read(self.files("c", "cases-frozen.md")))
                    self.assertEqual("VC-02 changed" in self.read(self.files("c", "cases.md")), command[0] == "freeze-cases")
                    self.assertEqual("### VC-03" in self.read(self.files("c", "cases.md")), command[0] == "freeze-cases")
                    self.assertEqual(self.code("live-drop", "--why", "x"), 5)


class FixRoundTest(JoinedCase):
    """A fix round runs in a mission whose last wave passed and has no end, because the draft of a stacked mission stays."""

    def test_no_command_of_the_wave_acts_on_the_old_pass(self):
        self.proved("a")
        self.child_of("a", live=False)
        self.stages("c", pr={"number": 9, "draft": True})
        self.wave()
        self.wave_passes()
        self.page()
        self.commit(self.wt("a"), "lib/c.dart", "of a\n", "fix: a")
        self.prove("a")
        self.ops("stack-sync", "c", code=5)
        self.ops("gate-block", "c", "--gate", "conflict", "--line", "x")
        self.change("c", stage="build")
        self.stages("c", build={"status": "active"})
        before = self.load("c")
        for command in (("wave-result",), ("wave-accept",), ("wave-again", "--gate", "review"), ("wave-fix",), ("pr-ready",)):
            r = self.run_script("mission_ops.py", command[0], "app", "c", *command[1:])
            self.assertEqual((r.returncode, "a fix round runs" in r.stderr, len(r.stderr.splitlines())), (3, True, 1), command)
        ask = ("--gate", "user_review", "--verdict", "fix", "--line", "x", "--user-text", "y")
        r = self.run_script("mission_ops.py", "wave-store", "app", "c", *ask)
        self.assertEqual((r.returncode, "a fix round runs" in r.stdout), (10, True))
        self.assertEqual(self.load("c"), before)

    def test_the_request_of_a_fix_round_that_lost_its_builder(self):
        self.child_of(live=False, stack=False)
        self.stages("c", pr={"number": 9})
        self.wave()
        for gate, word in (("review", "FIX:"), ("greptile", "GREPTILE_OK:"), ("precheck", "go")):
            self.store(gate, word)
        request = self.ops("wave-fix", "c")
        self.stages("c", build={"status": "active"})
        self.assertEqual(self.ops("wave-fix", "c"), request)
        self.assertEqual(len([f for f in os.listdir(self.files("c")) if f.startswith("fix-request-")]), 1)


class OwnerTest(JoinedCase):
    """Words of the owner, and branches and worktrees of the owner."""

    def test_a_wish_in_an_open_wave_takes_the_proof_away(self):
        self.proved("a")
        self.child_of("a", live=False)
        self.stages("c", pr={"number": 9, "draft": True})
        self.wave()
        self.wave_passes()
        self.page()
        self.parent_fix()
        self.ops("stack-sync", "c")
        self.assertEqual(self.wave()["open"], ["review"])
        self.run_script("mission_ops.py", "wave-store", "app", "c", "--gate", "user_review", "--verdict", "fix", "--line", "x", "--user-text", "y")
        self.store("review", "APPROVED")
        self.change("c", stage="ready")
        self.child("d", "c")
        self.ops("stack-start", "d", code=4)
        self.ops("wave-fix", "c")
        self.ops("stack-start", "d", code=4)  # also before the build has started

    def test_a_message_that_comes_during_a_command_is_kept(self):
        self.child_of(live=False, stack=False)
        self.stages("c", pr={"number": 9, "draft": True})
        real_git, real_gh = [os.path.join(self.t, "bin", n) for n in ("git", "gh")]
        import shutil
        say = (f'if [ -e "{self.t}/say" ]; then rm "{self.t}/say"; "{sys.executable}" -I "{HERE}/state.py" mission-reply app c --role user --text "$SAY" >/dev/null; fi\n')
        self.write(real_git, f'#!/bin/sh\ncase "$*" in *"$SAY_AT"*) {say} ;; esac\nexec "{shutil.which("git")}" "$@"\n')
        self.write(real_gh, self.read(real_gh).replace("#!/bin/sh\n", f"#!/bin/sh\n{say}", 1))
        for p in (real_git, real_gh):
            os.chmod(p, 0o755)

        def during(word, at, *command, code=0):
            self.write(os.path.join(self.t, "say"), "")
            os.environ.update(SAY=word, SAY_AT=at)
            try:
                self.assertEqual(self.run_script("mission_ops.py", command[0], "app", "c", *command[1:]).returncode, code, word)
            finally:
                del os.environ["SAY"], os.environ["SAY_AT"]
            self.assertFalse(os.path.exists(os.path.join(self.t, "say")), word)
            self.assertIn(word, json.dumps(self.load("c")), word)

        during("in-start", "rev-parse HEAD", "wave-start")
        during("in-tree", "worktree add", "precheck-worktree")
        self.change("c", stage="pr")
        for gate, word in (("review", "APPROVED"), ("greptile", "GREPTILE_OK:"), ("precheck", "stop")):
            self.store(gate, word)
        during("in-accept", "rev-parse HEAD", "wave-accept")
        git(self.wt("c"), "push", "-q", "origin", "feature/c")
        during("in-ready", "no such call", "pr-ready")
        self.assertEqual((self.load("c")["stages"]["pr"]["draft"], self.load("c")["wave"]["end"]), (False, "pass"))

    def test_a_branch_with_the_name_of_the_stack(self):
        self.proved("a")
        self.child("c", "a")
        git(self.repo, "branch", "stack/c", "main")
        before = self.ref("stack/c")
        self.assertIn("stack/c", self.run_script("mission_ops.py", "stack-start", "app", "c").stderr)
        self.assertEqual((self.ref("stack/c"), "stack" in self.load("c")), (before, False))
        git(self.repo, "branch", "-D", "stack/c")
        self.assertEqual(self.ops("stack-start", "c"), "stack/c")
        git(self.repo, "branch", "-D", "stack/c")  # a stop between the state and the branch
        self.assertEqual(self.ops("stack-start", "c"), "stack/c")
        self.assertTrue(self.ref("stack/c"))

    def test_worktrees_with_work_that_only_they_hold(self):
        self.child_of(stack=False)
        self.stages("c", pr={"number": 9})
        mine = os.path.join(self.t, "wt", "c-base")
        git(self.repo, "worktree", "add", "-q", "-b", "my-work", mine, "main")
        out = json.loads(self.ops("base-worktree", "c"))
        self.assertEqual(out["path"], mine + "-2")
        self.assertIn(mine, " ".join(out["warnings"]))
        self.assertEqual(git(mine, "branch", "--show-current"), "my-work")
        self.assertEqual(self.ops("base-worktree", "c", "--remove", code=5).splitlines()[1], f"removed: {mine}-2")
        self.assertTrue(os.path.isdir(mine))
        self.stages("c", build={"live": "skipped"})
        self.wave()
        tree = json.loads(self.ops("precheck-worktree", "c"))["path"]
        self.commit(tree, "lib/work.dart", "work\n", "work of a worker")
        self.store("precheck", "failed")
        self.assertIn(f"kept: {tree}", self.ops("precheck-worktree-remove", "c", code=5))
        self.assertTrue(os.path.exists(os.path.join(tree, "lib/work.dart")))
        self.ops("wave-again", "c", "--gate", "precheck", code=4)
        self.assertNotEqual(json.loads(self.ops("precheck-worktree", "c"))["path"], tree)

    def test_a_merge_with_no_commit_is_refused(self):
        self.proved("a")
        self.child_of("a", live=False, wave=False)
        self.change("a", stage="merged", merged=True)
        self.assertIn("merge_sha", self.run_script("mission_ops.py", "stack-sync", "app", "c").stderr)
        self.assertTrue(os.path.exists(os.path.join(self.wt("c"), "lib/a.dart")))


if __name__ == "__main__":
    unittest.main()
