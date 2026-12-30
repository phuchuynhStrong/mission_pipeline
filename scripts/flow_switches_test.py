"""The eight combinations of the switches live_cases, wave and stack, and "all off" against the code before them.
Run from the repo root: python3 -I scripts/flow_switches_test.py -v
"""
import itertools
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from flow_joined_test import JoinedCase, NAMES  # noqa: E402
from stack_test import git  # noqa: E402
from wave_test import cases_text  # noqa: E402

REPO = os.path.dirname(HERE)
BEFORE = "f2ceab0"  # main before the three parts


class EachCombinationTest(JoinedCase):
    def test_what_each_switch_decides(self):
        for live, wave, stack in itertools.product((False, True), repeat=3):
            with self.subTest(live=live, wave=wave, stack=stack):
                self.tearDown()
                self.setUp()
                self.one(live, wave, stack)

    def code(self, *args):
        return self.run_script("mission_ops.py", args[0], "app", "c", *args[1:]).returncode

    def one(self, live, wave, stack):
        self.proved("a")
        # the release of a child: on a proved mission only with stack
        self.child("c", "a", stack=stack)
        self.change("c", flow={"live_cases": live, "wave": wave, "stack": stack})
        self.write(os.path.join(self.root, "epics", "app", "e1.json"), json.dumps(
            {"id": "e1", "repo_slug": "app", "status": "building", "children": ["a", "c"], "events": []}))
        self.assertEqual(self.run_script("state.py", "epic", "ready", "app", "e1").stdout.split(), ["c"] if stack else [])
        self.assertEqual(self.code("stack-start"), 0 if stack else 3)
        if stack:
            self.ops("stack-drop", "c")  # child_of begins again with a new state
        else:
            self.merge("a")
        self.child_of("a", live=live, wave=wave, stack=stack) if stack else self.child_of(live=live, wave=wave, stack=False)
        self.write(self.files("c", "cases.md"), self.read(self.files("c", "cases.md")) if live else "")
        # live cases: only with the switch
        self.assertEqual(self.code("live-needed"), 0 if live else 4)
        if live:
            self.base_run(VC_01="fail", VC_02="fail", VC_03="fail")
        # the pull request: draft with a wave or a stack; its base is the branch under it only with a stack
        self.write(self.files("c", "pr-title.txt"), "t\n")
        self.write(self.files("c", "pr-body-rest.md"), "b\n")
        self.assertEqual(self.code("pr-create", *(["--draft", "--scope", "x"] if wave else [])), 0)
        call = next(x for x in self.gh() if x.startswith("pr create"))
        self.assertEqual(("--draft" in call, "--base " + ("feature/a" if stack else "main") + " " in call), (wave or stack, True), call)
        self.stages("c", pr={"number": 9, **({"draft": True} if stack else {})})
        # the wave: only with its switch, and with live cases only after the live loop
        self.assertEqual(self.code("wave-start"), 3 if live or not wave else 0)
        if live:
            self.live_loop()
        if wave:
            self.wave()
        # the precheck: only with live cases a case with no row is on the list
        for gate in ("review", "greptile", "precheck"):
            self.code("gate-needed", "--gate", gate)
        r = self.precheck(VC_01="pass", VC_02="pass")
        self.assertEqual((r.returncode, "1 not checked" in r.stdout), (0, live), r.stdout)
        if wave:
            self.wave_passes()
        else:
            for gate in ("review", "greptile", "precheck"):
                self.assertEqual(self.code("gate-pass", "--gate", gate), 0)
            self.stages("c", ui_review={"status": "skipped"})
        self.page()
        git(self.wt("c"), "push", "-q", "origin", "feature/c")
        # the end of the draft has one command, and no way out while the mission is built on another one
        ends = {"pr-ready": self.code("pr-ready"), "stack-pr": self.code("stack-pr", "--ready")}
        self.assertEqual(ends, {"pr-ready": 0 if wave and not stack else 3, "stack-pr": 3 if wave or stack else 0})
        card = self.run_script("state.py", "escalate", "app", "c", "--station", "risk_gate", "--question", "q", "--option", "I will merge")
        self.assertEqual(card.returncode, 3 if stack else 0, card.stderr)
        # proved, so that a child of this one can start: in every combination
        self.child("d", "c")
        self.assertEqual(self.run_script("mission_ops.py", "stack-start", "app", "d").returncode, 0)


class AllOffTest(JoinedCase):
    """The same commands with the scripts of main and with these: the same words, exit codes and state."""

    @classmethod
    def setUpClass(cls):
        cls.old = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.old.cleanup)
        tree = subprocess.run(["git", "-C", REPO, "archive", BEFORE], capture_output=True)
        if tree.returncode:
            raise unittest.SkipTest(f"{BEFORE} is not in this clone")
        subprocess.run(["tar", "-x", "-C", cls.old.name], input=tree.stdout, check=True)

    def script(self, where, *args):
        env = {**os.environ, "PIPELINE_HOME": self.root, "GH_LOG": self.gh_log, "PATH": os.path.join(self.t, "bin") + os.pathsep + os.environ["PATH"]}
        r = subprocess.run([sys.executable, "-I", os.path.join(where, "scripts", args[0]), *args[1:]], env=env, capture_output=True, text=True)
        self.assertNotIn("Traceback", r.stderr)
        return [" ".join(args), r.returncode, r.stdout, r.stderr]

    def mission_of_today(self, where):
        log = []
        do = lambda *args: log.append(self.script(where, *args))
        ops = lambda name, *args, mid="m": do("mission_ops.py", name, "app", mid, *args)
        do("state.py", "flow", "list")
        do("state.py", "new", "app", "m", "--ticket", "ABC-1", "--title", "Add a row", "--repo", self.repo, "--base-branch", "main", "--run-id", "run_1")
        spec = os.path.join(self.repo, "docs/superpowers/specs/m.md")
        self.write(spec, NAMES + "## Assumptions\n- [HIGH] A1 x\n")
        git(self.repo, "worktree", "add", "-q", "--detach", self.wt("m"), "origin/main")
        do("state.py", "set", "app", "m", "owner_repo=o/r", f"stages.worktree.path={self.wt('m')}", "stages.worktree.branch=feature/m",
           f"stages.spec.path={spec}", f"stages.plan.path={spec}")
        ops("spec-check")
        ops("choices")
        ops("docs-commit", "--scope", "core")
        do("state.py", "set", "app", "m", f"stages.spec.path={self.wt('m')}/docs/superpowers/specs/m.md", "stages.build.status=done")
        ops("freeze-cases")
        with open(f"{self.wt('m')}/docs/superpowers/specs/m.md", "a") as f:
            f.write("\n" + cases_text(2))
        ops("freeze-cases")
        ops("gate", "spec")
        git(self.wt("m"), "commit", "-q", "-am", "#ABC-1 docs(core): cases")
        ops("fetch-base")
        for path in ("lib/widgets/row.dart", "lib/svc.dart"):
            self.commit(self.wt("m"), path, "x\n", "#ABC-1 feat(core): x")
        gates = ("review", "ui_code", "greptile", "precheck", "ui_review", "owner_page")
        ops("base-check")
        ops("diff-check")
        ops("diff-check", "--check-only")
        ops("ui-changed")
        for gate in gates:
            ops("gate-needed", "--gate", gate)
            ops("gate-pass", "--gate", gate)
        ops("push")
        self.write(os.path.join(self.root, "files", "app", "m", "pr-body.md"), "#ABC-1 feat(core): row\n\nbody\n")
        ops("pr-split", "--scope", "core")
        ops("pr-create")
        do("state.py", "set", "app", "m", "stage=ready", "stages.pr.number=9")
        ops("greptile-wait", "--deadline", "0", "--interval", "0")
        for result in ("passed", "failed", "blocked"):
            p = os.path.join(self.root, "files", "app", "m", f"{result}.json")
            self.write(p, json.dumps({"cases": [{"id": "VC-01", "title": "VC-01 row", "result": result}, {"title": "b", "result": "blocked"}]}))
            ops("precheck-verdict", "--from", p)
        self.commit(self.wt("m"), "docs/plans/x.md", "x\n")
        for gate in gates:
            ops("gate-needed", "--gate", gate)
        self.commit(self.wt("m"), "lib/widgets/row.dart", "y\n")
        for gate in gates:
            ops("gate-needed", "--gate", gate)
        ops("gate-block", "--gate", "review", "--line", "x")
        ops("gate", "spec")
        ops("lessons")
        ops("no-such-step")
        do("state.py", "escalate", "app", "m", "--station", "risk_gate", "--question", "q", "--option", "I will merge")
        do("state.py", "epic", "new", "app", "e", "--run-id", "run_1", "--children", "m,k", "--ticket", "E-1", "--title", "e", "--repo", self.repo, "--base-branch", "main")
        do("state.py", "new", "app", "k", "--ticket", "ABC-2", "--title", "k", "--repo", self.repo, "--base-branch", "main", "--run-id", "run_1", "--epic", "e")
        do("state.py", "set", "app", "k", "stage=queue", "stages.queue.status=active", 'waits_for=["m"]')
        for act in ("ready", "blocked", "status"):
            do("state.py", "epic", act, "app", "e")
        do("state.py", "set", "app", "m", "stage=merged", "merged=true")
        do("state.py", "epic", "ready", "app", "e")
        do("state.py", "done", "app", "m", "--reason", "x")
        files = {}
        for d, _, names in os.walk(self.root):
            files.update({os.path.relpath(os.path.join(d, n), self.root): self.read(os.path.join(d, n)) for n in names})
        return self.plain(log), self.plain(files), self.plain(self.gh())

    def plain(self, value):
        """Without what differs from run to run: folders, times, ids of commits and items."""
        text = json.dumps(value, indent=1, sort_keys=True).replace(self.t, "T").replace(os.path.realpath(self.old.name), "S").replace(self.old.name, "S").replace(REPO, "S")
        text = re.sub(r"\d{4}-\d\d-\d\dT[\d:.]+(?:[+-]\d\d:?\d\d|Z)?", "AT", text)
        text = re.sub(r"\{[a-z-]+(?:,[a-z-]+){20,}\}", "{commands}", text)  # argparse names every command that exists
        text = re.sub(r"\(choose from [^)]*\)", "(choose)", text)
        text = re.sub(r"\b[0-9a-f]{7,40}\b", "SHA", text)
        text = re.sub(r"\d{8}T\d{6}(-[\w-]+?)-[0-9a-f]{4}\b", r"ID\1", text)
        return re.sub(r"\b(\w+)-\d{8,}[\w-]*", r"\1-ID", text)

    def test_the_same_words_exit_codes_and_state(self):
        self.maxDiff = 4000
        old = self.mission_of_today(self.old.name)
        self.tearDown()
        self.setUp()
        new = self.mission_of_today(REPO)
        for a, b in zip(old, new):
            self.assertEqual(a.splitlines(), b.splitlines())

    def test_the_texts_of_the_workers_and_of_the_coordinator(self):
        refs = os.path.join("skills", "pipeline")
        was, now = ({n: self.read(os.path.join(root, refs, n)) for n in ("SKILL.md", "references/roles.md")} for root in (self.old.name, REPO))
        # the advisor works only with autopilot=true, so its role, its section and its table row may change
        for text in (was, now):
            for name, start, end in (("references/roles.md", "## advisor\n", "## discuss\n"), ("SKILL.md", "## Auto-pilot (Advisor)\n", "## Waiting\n")):
                a = text[name].index(start)
                text[name] = text[name][:a] + text[name][text[name].index(end, a):]
            text["SKILL.md"] = re.sub(r"(?m)^\| advisor \(autopilot\).*\n", "", text["SKILL.md"])
        # what every mission gets: the text of the Linear project in mission.md
        text = now["SKILL.md"]
        a = text.index("     **Before it, save what the ticket is built for**")
        now["SKILL.md"] = text[:a] + text[text.index("   - **No ticket:**", a):]
        for new in (": also its `linear-project.json`", " what the work is built for,", " (`autopilot=true` and Low or Medium: Auto-pilot (Advisor) first.)", ", except with `advisor-merge` in Auto-pilot"):
            self.assertIn(new, now["SKILL.md"])
            now["SKILL.md"] = now["SKILL.md"].replace(new, "")
        # a mission without a stack: {base_ref} is origin/<base>; the blocks and roles of live cases are used only with their switch
        roles = now["references/roles.md"].replace("{base_ref}", "origin/{base_branch}")
        a, b = roles.index("## live cases: added blocks"), roles.index("## ticket post")
        roles = roles[:a] + roles[b:]
        # what also a mission with all switches off gets: a bug needs proof before the spec (validator Q6)
        self.assertEqual(roles.count(", and Q6 for a bug"), 1)
        roles = roles.replace(", and Q6 for a bug", "")
        for start, end in (("A ticket that reports a bug gets a sixth question", "Write {validate_path}"),
                           ("  Q6 is Missing for a ticket →", "```")):
            self.assertEqual(roles.count(start), 1, start)
            a = roles.index(start)
            roles = roles[:a] + roles[roles.index(end, a):]
        self.assertEqual(roles, was["references/roles.md"])
        skill = re.sub(r" `\{base_ref\}` \(what a diff starts from\).*?\(`stack\.ref`\)\.", "", now["SKILL.md"])
        skill = re.sub(r"(?m)^   3\. `flow\..*\n      `orca", "   3. `orca", skill)
        skill = re.sub(r"(?m)^(?:- |   )`flow\.(?:live_cases|wave|stack)`.*\n", "", skill)  # each new line starts with its switch
        # what also a mission with all switches off gets: a PR that was closed is open again
        for new in (" They go on and the PR is open again → `state.py pr-reopened <repo-basename> <id>` (with `epic`, then Epics E4), and arm the watcher again.",
                    " (one that is older than `epic wait over <awaited>` or `started again on …` does not count)"):
            self.assertIn(new, skill)
            skill = skill.replace(new, "", 1)
        a = skill.index("   - `UNCLEAR:` with `[not proven: <list>]`")
        b = skill.index("   - `UNCLEAR:` → ", a)  # before the general case, so that it is seen first
        for words in ("--option 'Park the mission' --option 'Build anyway'", "`Park the mission` → step 10 with the reason", "never\n     step 3"):
            self.assertIn(words, skill[a:b])
        skill = skill[:a] + skill[b:]
        # the choice of the launch form, and of an epic for its children: used only when the ask names a switch
        a = skill.index("- The ask has a line `flow: <name>=on`")
        b = skill.index("- The user asks to change the default", a)
        for words in ("last `autopilot:` line", "at `state.py epic new` only", "`mission_ops.py live-config` ends with exit 3 → leave the option out",
                      "`state.py set <repo-basename> <id> flow.live_cases=true`"):
            self.assertIn(words, skill[a:b])
        skill = skill[:a] + skill[b:]
        for new, times in ((" [--flow <name>=on]", 1), (" [--flow <name>=on|off]", 2),
                           ("; it keeps its own `flow`: with `--flow <name>=on` for this epic, and not true in the child → a notice `<child id>: joined, without <name>`", 1)):
            self.assertEqual(skill.count(new), times, new)
            skill = skill.replace(new, "")
        self.assertEqual(skill, was["SKILL.md"])


if __name__ == "__main__":
    unittest.main()
