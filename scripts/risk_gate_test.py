"""Who reaches the risk gate: one table for every kind of mission. Run from the repo root: python3 -I scripts/risk_gate_test.py -v

WholeWayTest: one mission for each of the eight combinations of the switches goes the whole way from the end of the build with the real
commands, in the order of SKILL.md (steps 7, 8, 8b, 8c), wave.md (W1 to W8), live-cases.md (L3, L4) and stack.md (the hold, the end of
the draft). Then risk-gate and the card must say yes.
TableTest: each kind of mission with each combination, with the state that such a way leaves. It must pass, and then one thing at a time is
taken away and must be named. The table is also in the plan 2026-12-23-live-proof-joined.md.
"""
import itertools
import json
import os
import sys
import unittest
from concurrent import futures
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from flow_joined_test import JoinedCase  # noqa: E402
import stack  # noqa: E402
import state  # noqa: E402
from stack_test import StackCase, git  # noqa: E402

UI = "lib/widgets/row.dart"
# lane, UI file in the change, owner page, risk, pull request, mission
KINDS = (
    ("full", "yes", "passed", "Medium", "normal", "single"),
    ("fast", "no", "fast lane", "Low", "draft", "bundle"),
    ("full", "taken out", "passed", "Low", "closed and open again", "epic child"),
    ("full", "added", "failed", "Medium", "draft", "parent merged"),
    ("fast", "yes", "fast lane", "Low", "normal", "no field flow"),
    ("full", "no", "skipped", "Medium", "draft", "single"),
)


class WholeWayTest(JoinedCase):
    def code(self, *args):
        return self.run_script("mission_ops.py", args[0], "app", "c", *args[1:]).returncode

    def of(self, stage, key):
        return (self.load("c")["stages"].get(stage) or {}).get(key)

    # ---------- the way ----------
    def begin(self):
        lane, ui, _, _, pr, kind = self.kind
        stacked = kind == "parent merged" and self.stack
        if kind == "parent merged":
            self.proved("a")
            if not self.stack:
                self.merge("a")
        self.child_of(*(["a"] if stacked else []), live=self.live, wave=self.wave_on, stack=self.stack)
        m = self.load("c")
        if kind == "bundle":
            m.update(ticket="", tickets=["T-1", "T-2"])
        if kind not in ("epic child", "parent merged"):
            m.pop("epic")
            m["waits_for"] = []
        if kind == "parent merged":
            m["waits_for"] = ["a"]
        if kind == "no field flow" and not (self.live or self.wave_on or self.stack):
            m.pop("flow")
        self.change_all(m, risk_tier=lane)
        if ui in ("yes", "taken out"):
            self.commit(self.wt("c"), UI, "class R {}\n")
        self.run_script("mission_ops.py", "wave-config", f"draft_pr={'off' if pr == 'normal' else 'on'}")
        gh = os.path.join(self.t, "bin", "gh")
        text = self.read(gh)
        if "api)" not in text:
            self.write(gh, text.replace('case "$1 $2" in', 'case "$1" in api) echo \'{"title": "t", "body": "b"}\'; exit;; esac\ncase "$1 $2" in', 1))
            os.chmod(gh, 0o755)
        self.write(self.files("c", "pr-body.md"), "feat: c\n\nbody\n")
        if self.live:
            self.base_run(VC_01="fail", VC_02="fail", VC_03="fail")

    def change_all(self, m, **kv):
        self.write(self.path("c"), json.dumps({**m, **kv}))

    def loop(self):
        """L4."""
        if not self.live:
            return
        self.assertEqual(self.code("live-needed"), 0)
        r = self.run_script("mission_ops.py", "live-start", "app", "c")
        if r.returncode == 0:
            self.stages("c", build={"live": "active"})
            self.assertEqual(self.ops("live-round", "c", "--from", self.result("live-part.json", VC_01="pass", VC_02="pass", VC_03="pass")), "pass")
            self.ops("live-verdict", "c")
        self.stages("c", build={"live": "done"})

    def back_to_build(self, change):
        """8c points 2 and 3, with what stack.md and live-cases.md (L7) add, and the builder."""
        self.stages("c", build={"status": "active", **({"live": ""} if self.live else {})})
        if self.stack:
            self.stages("c", ui_review={"status": "pending"}, handoff={"status": "pending"})
        self.change("c", stage="build", attention=None)
        change()
        self.stages("c", build={"status": "done"})
        self.loop()

    def fix(self):
        """The change of the fix round, one time."""
        ui, self.fix_left = self.kind[1], False

        def change():
            if ui == "added":
                self.commit(self.wt("c"), UI, "class R {}\n", "fix: row")
            else:
                git(self.wt("c"), "rm", "-q", UI)
                git(self.wt("c"), "commit", "-q", "-m", "fix: no row")
        return change

    def open_pr(self):
        if not self.of("pr", "number"):
            if not self.wave_on:
                self.ops("pr-split", "c", "--scope", "x")
            self.ops("pr-create", "c", *(["--draft", "--scope", "x"] if self.wave_on else []))
            self.stages("c", pr={"number": 9, **({"draft": True} if self.load("c").get("stack") and not self.wave_on else {})})

    def sync(self):
        if self.load("c").get("stack"):
            self.ops("stack-sync", "c")

    def checks_of_a_wave(self):
        """W1 to W8 point 3."""
        while True:
            self.sync()
            self.ops("base-check", "c")
            self.code("diff-check")
            self.ops("push", "c")
            self.open_pr()
            opened = self.wave()["open"]
            for gate in opened:
                if gate not in self.load("c")["wave"]["open"]:
                    continue  # no pictures: closed with the precheck
                word = {"greptile": "none" if self.of("pr", "draft") else "GREPTILE_OK:", "precheck": "go"}.get(gate, "APPROVED")
                if gate == "precheck":
                    self.assertEqual(self.precheck().returncode, 0)
                if self.fix_left and gate == ("review" if self.kind[1] == "added" else "ui_code"):
                    word = "FIX:"
                self.store(gate, word)
            word = self.run_script("mission_ops.py", "wave-result", "app", "c").stdout.split(":")[0]
            if word == "fix":
                self.ops("wave-fix", "c")
                self.back_to_build(self.fix())
                continue
            self.assertEqual(word, "pass")
            self.ops("pr-text", "c", "--scope", "x")
            if not self.load("c").get("stack") and self.ops("pr-ready", "c").startswith("greptile"):
                continue
            self.change("c", stage="ready")
            return

    def run_gate(self, gate, work=lambda: None):
        """8b: does this gate run? A skip counts as a pass."""
        code = self.code("gate-needed", "--gate", gate)
        if code == 0:
            work()
            self.ops("gate-pass", "c", "--gate", gate)
        self.assertIn(code, (0, 4))

    def checks_one_by_one(self):
        """Steps 7, 8 and 8b points 1 and 1c."""
        while True:
            self.sync()
            self.ops("base-check", "c")
            self.code("diff-check")
            review = self.code("gate-needed", "--gate", "review")
            changed = self.ops("ui-changed", "c").startswith("yes")
            ui_code = self.code("gate-needed", "--gate", "ui_code") if changed and not self.of("pr", "number") else 4
            if self.fix_left:
                self.ops("gate-block", "c", "--gate", "review" if self.kind[1] == "added" else "ui_review", "--line", "x")
                self.back_to_build(self.fix())
                continue
            for gate, code in (("review", review), ("ui_code", ui_code)):
                if code == 0:
                    self.ops("gate-pass", "c", "--gate", gate)
            break
        self.ops("push", "c")
        self.open_pr()
        silent = bool(self.of("pr", "draft"))
        self.run_gate("greptile", lambda: self.stages("c", pr={"greptile_draft": True}) if silent else None)
        self.change("c", stage="ready")
        self.run_gate("precheck", lambda: self.assertEqual(self.precheck().returncode, 0))
        self.stages("c", precheck={"status": "done"})
        no_pictures = self.kind[1] != "yes"
        if no_pictures and self.code("gate-needed", "--gate", "ui_code") == 4:  # 1c, literally: first this question, then ui-changed
            self.stages("c", ui_review={"status": "done"})
        elif self.ops("ui-changed", "c") == "no":
            self.stages("c", ui_review={"status": "skipped"})
        else:
            self.run_gate("ui_review")
            self.stages("c", ui_review={"status": "done"})

    def checks(self):
        self.checks_of_a_wave() if self.wave_on else self.checks_one_by_one()

    def page_and_draft(self):
        """8b.2, the hold, and the end of the draft. The fast lane in the order of "Flow switches"."""
        while True:
            if self.load("c")["risk_tier"] == "fast":
                self.stages("c", handoff={"status": "skipped", "risk": "Low"})
            else:
                code = self.code("gate-needed", "--gate", "owner_page")
                if code == 0:
                    if self.kind[2] == "failed":
                        self.stages("c", handoff={"status": "active", "risk": "High", "page_failed": True})
                    else:
                        self.stages("c", handoff={"status": "active", "risk": self.kind[3], "line": "x"})
                        self.ops("gate-pass", "c", "--gate", "owner_page")
            if self.load("c").get("stack"):
                if self.of("handoff", "status") != "skipped":
                    self.stages("c", handoff={"status": "pending"})
                self.assertIn("the merge of the missions", self.gate(3))
                self.merge("a")
                self.ops("stack-pr", "c")
                self.ops("stack-sync", "c")
                self.checks()
                if not self.wave_on:
                    self.ops("stack-pr", "c")
                continue
            if self.wave_on or not self.of("pr", "draft"):
                return
            self.assertIn("the end of the draft", self.gate(3))
            self.ops("stack-pr", "c", "--ready")
            again = self.of("pr", "greptile_draft")
            self.stages("c", pr={"draft": False})
            if again:
                self.stages("c", pr={"passed_head": None})
                self.run_gate("greptile", lambda: self.stages("c", pr={"greptile_draft": False}))

    def gate(self, want):
        """risk-gate and the card give one answer."""
        r = self.run_script("mission_ops.py", "risk-gate", "app", "c")
        card = self.run_script("state.py", "escalate", "app", "c", "--station", "risk_gate", "--question", "q", "--option", "I will merge")
        self.assertEqual((r.returncode, card.returncode), (want, want), r.stderr + card.stderr)
        if want == 0:
            self.run_script("state.py", "escalate-close", "app", "c", "--reason", "x")
        return r.stderr

    def way(self, live, wave, stack, kind):
        self.live, self.wave_on, self.stack, self.kind = live, wave, stack, kind
        self.fix_left = kind[1] in ("taken out", "added")
        self.begin()
        self.loop()
        self.checks()
        if kind[4] == "closed and open again":
            self.change("c", pr_closed=True)
            self.assertIn("an open pull request", self.gate(3))
            self.assertEqual(self.run_script("state.py", "pr-reopened", "app", "c").returncode, 0)  # SKILL.md step 8, CLOSED: he says go on, and it is open again
            self.checks()
        self.page_and_draft()
        if kind[2] == "skipped":  # a later commit that no gate has to see
            self.commit(self.wt("c"), "docs/plans/x.md", "x\n", "docs: x")
            self.checks()
            self.assertEqual(self.code("gate-needed", "--gate", "owner_page"), 4)
        self.gate(0)
        self.commit(self.wt("c"), "lib/c_service.dart", "late\n")
        on = live or wave or stack
        self.assertTrue("review" in self.gate(3 if on else 0) or not on)


WAYS = {(0, 0, 0): 4, (1, 0, 0): 2, (0, 1, 0): 5, (0, 0, 1): 3, (1, 1, 0): 0, (1, 0, 1): 1, (0, 1, 1): 2, (1, 1, 1): 3}
name_of = lambda on: "_".join(n for n, x in zip(("live", "wave", "stack"), on) if x) or "all_off"


class EachSwitchTest(unittest.TestCase):
    def test_the_whole_way(self):
        """The eight ways beside each other: each has its own folder, and the time is spent in git and python processes."""
        def one(on):
            case = WholeWayTest("way")
            case.setUp()
            try:
                case.way(*map(bool, on), KINDS[WAYS[on]])
            finally:
                case.tearDown()

        with futures.ThreadPoolExecutor(4) as pool:
            runs = {on: pool.submit(one, on) for on in WAYS}
        for on, run in runs.items():
            with self.subTest(on=name_of(on), kind=KINDS[WAYS[on]]):
                run.result()


class TableTest(StackCase):
    def heads(self):
        """One repo for all: a worktree on each of the changes. {UI value: (path, head)}"""
        out = {}
        for ui in ("yes", "no", "taken out", "added"):
            mid = "c-" + ui.replace(" ", "-")
            path = self.wt(mid)
            git(self.repo, "worktree", "add", "-q", "-b", f"feature/{mid}", path, "origin/main")
            for present in {"yes": (True,), "no": (), "taken out": (True, False), "added": (None, True)}[ui]:
                if present is False:
                    git(path, "rm", "-q", UI)
                    git(path, "commit", "-q", "-m", "fix: no row")
                elif present:
                    self.commit(path, UI, "class R {}\n")
                self.commit(path, "lib/c.dart", f"{present}\n")
            head = self.commit(path, "lib/d.dart", "d\n")
            out[ui] = (path, f"feature/{mid}", head)
        return out

    def mission(self, on, kind, heads):
        live, wave, stack_on = map(bool, on)
        lane, ui, page, _, _, who = kind
        path, branch, head = heads[ui]
        has_ui, listed = ui in ("yes", "added"), {"cases_hash": "list"} if live else {}
        ui_review = {"passed_head": head, "status": "done"} if has_ui else {"status": "skipped", "code_started_head": head}  # 1c asks before it knows
        m = {"id": "c", "ticket": "T-1", "repo": self.repo, "base_branch": "main", "stage": "ready", "risk_tier": lane, "waits_for": [],
             "flow": {"live_cases": live, "wave": wave, "stack": stack_on}, **listed,
             "stages": {"worktree": {"path": path, "branch": branch}, "review": {"passed_head": head}, "pr": {"number": 9, "passed_head": head, "draft": False},
                        "precheck": {"passed_head": head, "status": "done", **listed}, "ui_review": ui_review,
                        "build": {"status": "done", **({"live": "done", "live_passed_head": head} if live else {})},
                        "handoff": {"fast lane": {"status": "skipped", "started_head": head}, "failed": {"status": "waiting_user", "started_head": head, "page_failed": True}}.get(
                            page, {"status": "done", "passed_head": head, **listed})}}
        if wave:
            m["wave"] = {"head": head, "open": [], "end": "pass", "results": {"review": {"verdict": "pass"}}}
        if who == "bundle":
            m.update(ticket="", tickets=["T-1", "T-2"])
        if who in ("epic child", "parent merged"):
            m.update(epic="e1", waits_for=["a"] if who == "parent merged" else [])
        if who == "no field flow" and not any(on):
            m.pop("flow")
        return m

    def rows(self, good, on, kind):
        """(the name that must be said, the change that takes it away)"""
        live, wave, stack_on = on
        st = good["stages"]
        stage = lambda name, **fields: {"stages": {**st, name: {**st[name], **fields}}}
        rows = [("review", stage("review", passed_head="")), ("greptile", stage("pr", passed_head="")), ("precheck", stage("precheck", passed_head="")),
                ("review", stage("review", started_head="x")), ("the build", stage("build", status="active")), ("the build", {"stage": "build"}),
                ("a changed early choice", {"choices_pending": "A1: x"}), ("an open pull request", {"pr_closed": True}),
                ("the end of the draft", stage("pr", draft=True)), ("the end of the draft", stage("pr", greptile_draft=True))]
        if kind[0] == "fast":
            rows += [("owner_page", {"risk_tier": "full"}), ("owner_page", stage("handoff", status="pending"))]
        else:  # only the fast lane may skip the page
            rows += [("owner_page", stage("handoff", passed_head="", page_failed=False)),
                     ("owner_page", stage("handoff", status="skipped", passed_head="", page_failed=False))]
        if kind[1] in ("yes", "added"):
            rows += [("ui_review", stage("ui_review", passed_head="", status=word)) for word in ("done", "skipped")]  # skipped: of a round without a UI file
        if live:
            rows += [("the live loop", stage("build", live="active")), ("the live loop", stage("build", live="")), ("precheck", {"cases_hash": "another"})]
        if wave:
            rows += [("the wave of checks", {"wave": {**good["wave"], "end": "", "open": ["review"]}}),
                     ("the wave of checks", {"wave": {**good["wave"], "end": "", "results": {"user_review": {"verdict": "fix"}}}})]
        if stack_on:
            rows += [("the merge of the missions", {"stack": {"ref": "", "on": {}, "head": "", "base": ""}})]
        return rows

    def test_every_kind_with_every_switch(self):
        self.child("a")
        self.change("a", stage="merged", merged=True, merge_sha="x")
        heads, count, real, seen = self.heads(), 0, stack.ui_now, {}

        def ui_now(m):  # git is asked one time for each worktree: its head does not move here
            path = m["stages"]["worktree"]["path"]
            seen.setdefault(path, real(m) if path not in seen else None)
            return seen[path]

        with mock.patch.object(state, "ROOT", self.root), mock.patch.object(stack, "ui_now", ui_now):
            for on, kind in itertools.product(WAYS, KINDS):
                good = self.mission(on, kind, heads)
                with self.subTest(on=name_of(on), kind=kind):
                    self.assertEqual(stack.risk_gate("app", good), [])
                for name, change in self.rows(good, on, kind):
                    count += 1
                    with self.subTest(on=name_of(on), kind=kind, taken=name, change=str(list(change))):
                        said = stack.risk_gate("app", {**good, **change})
                        self.assertEqual(any(x.startswith(name) for x in said), any(on), said)
                        self.assertTrue(any(on) or said == [])
        self.assertGreater(count, 500)

    def test_each_pair_of_a_switch_and_a_value_is_there(self):
        for column in range(6):
            self.assertGreaterEqual(len({k[column] for k in KINDS}), 2)
        self.assertEqual({k[1] for k in KINDS}, {"yes", "no", "taken out", "added"})
        self.assertEqual({k[2] for k in KINDS}, {"passed", "skipped", "fast lane", "failed"})
        self.assertEqual({k[5] for k in KINDS}, {"single", "bundle", "epic child", "parent merged", "no field flow"})
        self.assertEqual(len(WAYS), 8)
        self.assertEqual(set(WAYS.values()), set(range(len(KINDS))))


if __name__ == "__main__":
    unittest.main()
