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

    def precheck(self, **results):
        return self.run_script("mission_ops.py", "precheck-verdict", "app", "c", "--from",
                               self.result("precheck.json", **(results or dict(VC_01="pass", VC_02="pass", VC_03="pass"))))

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
        self.assertNotIn("base run again", self.ops("stack-sync", "c"))  # one time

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


if __name__ == "__main__":
    unittest.main()
