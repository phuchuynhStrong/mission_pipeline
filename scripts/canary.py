#!/usr/bin/env python3
"""Deterministic Canary Mission E2E Suite for mission_pipeline.

Runs 3 end-to-end mission lifecycle scenarios against isolated temp PIPELINE_HOME
directories and synthetic git fixture repos, exercising state.py, mission_ops.py,
quality_gates.py, render.py, and role config resolution with zero live LLM spend.

Usage:
  python3 -I scripts/canary.py [--canary A|B|C|all] [--json]
"""
import argparse
import json
import os
import subprocess
import sys
import tempfile

SCRIPTS = os.path.dirname(os.path.abspath(__file__))
STATE = os.path.join(SCRIPTS, "state.py")
OPS = os.path.join(SCRIPTS, "mission_ops.py")
RENDER = os.path.join(SCRIPTS, "render.py")


def _run(cmd, env, cwd=None, stdin_text=None, check=True):
    r = subprocess.run(
        cmd,
        env=env,
        cwd=cwd,
        input=stdin_text,
        capture_output=True,
        text=True,
    )
    if check and r.returncode != 0:
        raise AssertionError(
            f"Command failed (exit {r.returncode}): {' '.join(cmd)}\n"
            f"STDOUT: {r.stdout}\nSTDERR: {r.stderr}"
        )
    return r


def _init_fixture_repo(repo_dir):
    os.makedirs(repo_dir, exist_ok=True)
    _run(["git", "init", "-b", "main"], os.environ, cwd=repo_dir)
    _run(["git", "config", "user.email", "canary@mission-pipeline.local"], os.environ, cwd=repo_dir)
    _run(["git", "config", "user.name", "Canary Bot"], os.environ, cwd=repo_dir)
    os.makedirs(os.path.join(repo_dir, "src"), exist_ok=True)
    with open(os.path.join(repo_dir, "src", "app.py"), "w", encoding="utf-8") as f:
        f.write("def greet(name):\n    return f'hello {name}'\n")
    with open(os.path.join(repo_dir, "src", "app_test.py"), "w", encoding="utf-8") as f:
        f.write("from src.app import greet\nassert greet('world') == 'hello world'\n")
    _run(["git", "add", "."], os.environ, cwd=repo_dir)
    _run(["git", "commit", "-m", "chore: initial fixture"], os.environ, cwd=repo_dir)
    _run(["git", "remote", "add", "origin", "https://github.com/example/canary-app.git"], os.environ, cwd=repo_dir)


def _write_valid_spec(path, title="Canary feature"):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(
            f"# {title}\n\n"
            "## Goal\nFix greeting edge case when name is empty.\n\n"
            "## Scope and non-goals\nOnly `src/app.py` and `src/app_test.py`.\n\n"
            "## Acceptance criteria\n"
            "- AC-1: Given empty name, when greet('') is called, then return 'hello there'.\n\n"
            "## Current behaviour\n`src/app.py:1` returns `'hello '`.\n\n"
            "## Design\nDefault empty name to `'there'`.\n\n"
            "## UI\nNone.\n\n"
            "## Edge cases\n- Empty string `''` defaults to `'there'`.\n\n"
            "## Test list\n- Unit test for empty string in `src/app_test.py`.\n\n"
            "## Assumptions\nnone\n\n"
            "## Tasks\n1. Update `src/app.py` and add unit test in `src/app_test.py`.\n"
        )


def canary_a():
    """Canary A: Happy path on Fast Lane (spec-is-plan, small diff stays fast, metrics recorded)."""
    with tempfile.TemporaryDirectory(prefix="canary-a-") as td:
        home = os.path.join(td, "home")
        repo = os.path.join(td, "canary-app")
        os.makedirs(home)
        _init_fixture_repo(repo)
        env = {**os.environ, "PIPELINE_HOME": home, "INBOX_NO_AUTOSTART": "1"}

        # 1. Intake + role config check
        _run([sys.executable, "-I", STATE, "role", "get", "implementer"], env)
        _run([sys.executable, "-I", STATE, "new", "canary-app", "can-1",
              "--ticket", "CAN-1", "--title", "Handle empty greet name",
              "--repo", repo, "--base-branch", "main", "--run-id", "run_canary",
              "--risk-tier", "fast"], env)
        _run([sys.executable, "-I", STATE, "file", "write", "canary-app", "can-1", "mission.md"],
             env, stdin_text="Fix greet('') to return 'hello there'.\n")
        owner = _run([sys.executable, "-I", OPS, "owner-repo", repo], env).stdout.strip()
        assert owner == "example/canary-app", owner

        # 2. Read + Validate (CLEAR [tier: fast]) + Senior (spec-is-plan: yes, skip planner)
        _run([sys.executable, "-I", STATE, "lane", "canary-app", "can-1", "start",
              "--dispatch", "disp_val", "--role", "validator", "--name", "ticket"], env)
        _run([sys.executable, "-I", STATE, "set", "canary-app", "can-1",
              "stage=validate", "stages.validate.status=done", "stages.validate.verdict=clear",
              "risk_tier=fast", "settled+=disp_val"], env)

        spec_rel = "docs/superpowers/specs/2026-12-15-can-1-greet-design.md"
        spec_abs = os.path.join(repo, spec_rel)
        _write_valid_spec(spec_abs, "CAN-1 Empty greet name")
        _run([sys.executable, "-I", STATE, "set", "canary-app", "can-1",
              "stage=plan", f"stages.spec.path={spec_abs}", "stages.spec.status=done",
              f"stages.plan.path={spec_abs}", "stages.plan.status=done",
              "stages.plan.tasks=1", "stages.plan.parallel=false"], env)

        sc = json.loads(_run([sys.executable, "-I", OPS, "spec-check", "canary-app", "can-1"], env).stdout)
        assert sc["ok"] is True, sc

        # 3. Real git worktree + docs-commit + small build
        wt = os.path.join(td, "wt-can-1")
        _run(["git", "worktree", "add", "--detach", wt, "main"], env, cwd=repo)
        _run([sys.executable, "-I", STATE, "set", "canary-app", "can-1",
              "stage=worktree", f"stages.worktree.path={wt}", "stages.worktree.branch=feature/can-1-greet"], env)
        _run([sys.executable, "-I", OPS, "docs-commit", "canary-app", "can-1", "--scope", "greet"], env)

        with open(os.path.join(wt, "src", "app.py"), "w", encoding="utf-8") as f:
            f.write("def greet(name):\n    target = name or 'there'\n    return f'hello {target}'\n")
        with open(os.path.join(wt, "src", "app_test.py"), "w", encoding="utf-8") as f:
            f.write("from src.app import greet\nassert greet('world') == 'hello world'\nassert greet('') == 'hello there'\n")
        _run(["git", "add", "src/app.py", "src/app_test.py"], env, cwd=wt)
        _run(["git", "commit", "-m", "fix(greet): default empty name"], env, cwd=wt)

        # 4. diff-check stays fast (<= 150 lines, <= 4 files, no protected path)
        dc = json.loads(_run([sys.executable, "-I", OPS, "diff-check", "canary-app", "can-1"], env).stdout)
        assert dc["ok"] is True, dc
        assert dc["promoted_to_full"] is False, dc

        # 5. Review APPROVED + pr-split + skip owner page (fast lane) + metrics + done
        _run([sys.executable, "-I", STATE, "file", "write", "canary-app", "can-1", "pr-body.md"],
             env, stdin_text="#CAN-1 fix(greet): default empty name\n\n## Summary\nHandles empty string.\n")
        title = _run([sys.executable, "-I", OPS, "pr-split", "canary-app", "can-1", "--scope", "greet"], env).stdout.strip()
        assert title == "#CAN-1 fix(greet): default empty name", title
        _run([sys.executable, "-I", STATE, "set", "canary-app", "can-1",
              "stage=ready", "stages.review.status=done", "stages.handoff.status=skipped",
              "stages.handoff.risk=Low", "stages.pr.number=101",
              "stages.pr.url=https://github.com/example/canary-app/pull/101"], env)
        _run([sys.executable, "-I", STATE, "metrics", "add", "canary-app", "can-1",
              "--merged-at", "2026-12-15T10:00:00Z", "--merge-sha", "sha_can_a",
              "--pr-created-at", "2026-12-15T09:50:00Z"], env)
        _run([sys.executable, "-I", STATE, "done", "canary-app", "can-1", "--reason", "MERGED"], env)

        m = json.loads(_run([sys.executable, "-I", STATE, "show", "canary-app", "can-1"], env).stdout)
        assert m["stage"] == "done"
        assert m["risk_tier"] == "fast"
        mlines = [json.loads(x) for x in _run([sys.executable, "-I", STATE, "metrics", "list"], env).stdout.splitlines() if x.strip()]
        assert len(mlines) == 1
        assert mlines[0]["risk_tier"] == "fast"
        assert mlines[0]["review_fix_rounds"] == 0
        return {"canary": "A", "ok": True, "risk_tier": m["risk_tier"], "metrics_lines": len(mlines)}


def canary_b():
    """Canary B: Ambiguous ticket -> UNCLEAR -> frozen snapshot escalation -> answer -> resume."""
    with tempfile.TemporaryDirectory(prefix="canary-b-") as td:
        home = os.path.join(td, "home")
        repo = os.path.join(td, "canary-app")
        os.makedirs(home)
        _init_fixture_repo(repo)
        env = {**os.environ, "PIPELINE_HOME": home, "INBOX_NO_AUTOSTART": "1"}

        _run([sys.executable, "-I", STATE, "new", "canary-app", "can-2",
              "--ticket", "CAN-2", "--title", "Ambiguous UI tweak",
              "--repo", repo, "--base-branch", "main", "--run-id", "run_canary"], env)
        files_dir = _run([sys.executable, "-I", STATE, "file", "dir", "canary-app", "can-2"], env).stdout.strip()
        os.makedirs(files_dir, exist_ok=True)

        # Validator emits UNCLEAR with ak-render validate page
        spec_yaml = os.path.join(files_dir, "validate.spec.yaml")
        html_out = os.path.join(files_dir, "validate.html")
        with open(spec_yaml, "w", encoding="utf-8") as f:
            f.write(
                "title: CAN-2 Validation Questions\n"
                "blocks:\n"
                "  - type: hero\n"
                "    title: CAN-2 Validation Questions\n"
                "    description: 1 question needs clarification\n"
                "  - type: callout\n"
                "    tone: warning\n"
                "    title: Q1 What changes\n"
                "    text: Should empty state show a button or plain text?\n"
            )
        _run([sys.executable, "-I", RENDER, "compile", spec_yaml, "--out", html_out], env)
        assert os.path.isfile(html_out)

        iid = _run([sys.executable, "-I", STATE, "escalate", "canary-app", "can-2",
                    "--station", "validate",
                    "--question", "Ticket unclear: Q1 empty state behavior.",
                    "--option", "Show button", "--option", "Plain text",
                    "--detail", html_out], env).stdout.strip()
        item_path = os.path.join(home, "escalations", f"{iid}.json")
        with open(item_path, encoding="utf-8") as f:
            item = json.load(f)
        assert item["status"] == "open"
        assert item["detail_snapshot"]["file"] == f"{iid}.snapshot"
        assert os.path.isfile(os.path.join(home, "escalations", item["detail_snapshot"]["file"]))

        # Simulate user answer + close escalation + resume
        _run([sys.executable, "-I", STATE, "file", "write", "canary-app", "can-2", "validate-answers.md"],
             env, stdin_text="Show button.\n")
        _run([sys.executable, "-I", STATE, "escalate-close", "canary-app", "can-2",
              "--item", iid, "--reason", "answered in canary"], env)
        _run([sys.executable, "-I", STATE, "set", "canary-app", "can-2",
              "stage=spec", "stages.validate.status=done", "stages.validate.verdict=unclear",
              "attention=null"], env)
        _run([sys.executable, "-I", STATE, "done", "canary-app", "can-2", "--reason", "canary complete"], env)

        with open(item_path, encoding="utf-8") as f:
            closed_item = json.load(f)
        assert closed_item["status"] == "closed"
        return {"canary": "B", "ok": True, "escalation_id": iid, "snapshot": True}


def canary_c():
    """Canary C: Fast-lane mission hits review FIX -> auto-promotes to full -> fix round -> metrics."""
    with tempfile.TemporaryDirectory(prefix="canary-c-") as td:
        home = os.path.join(td, "home")
        repo = os.path.join(td, "canary-app")
        os.makedirs(home)
        _init_fixture_repo(repo)
        env = {**os.environ, "PIPELINE_HOME": home, "INBOX_NO_AUTOSTART": "1"}

        _run([sys.executable, "-I", STATE, "new", "canary-app", "can-3",
              "--ticket", "CAN-3", "--title", "Fix greeting whitespace",
              "--repo", repo, "--base-branch", "main", "--run-id", "run_canary",
              "--risk-tier", "fast"], env)
        _run([sys.executable, "-I", STATE, "set", "canary-app", "can-3",
              f"stages.worktree.path={repo}", "stages.worktree.branch=feature/can-3"], env)

        # Reviewer emits FIX -> gate-block auto-promotes risk_tier from fast to full
        _run([sys.executable, "-I", STATE, "lane", "canary-app", "can-3", "start",
              "--dispatch", "disp_rev1", "--role", "review", "--name", "r1"], env)
        _run([sys.executable, "-I", STATE, "set", "canary-app", "can-3", "settled+=disp_rev1"], env)
        _run([sys.executable, "-I", STATE, "count", "canary-app", "can-3", "fix_review"], env)
        gb = json.loads(_run([sys.executable, "-I", OPS, "gate-block", "canary-app", "can-3",
                              "--gate", "review", "--line", "strip whitespace before greeting"], env).stdout)
        assert gb["round"] == 1
        assert gb["promoted_to_full"] is True, gb
        assert os.path.isfile(gb["path"])

        # Fix round succeeds -> metrics records review_fix_rounds=1 and risk_tier=full
        _run([sys.executable, "-I", STATE, "lane", "canary-app", "can-3", "start",
              "--dispatch", "disp_fix1", "--role", "build", "--name", "fix 1"], env)
        _run([sys.executable, "-I", STATE, "set", "canary-app", "can-3",
              "settled+=disp_fix1", "stage=ready", "stages.review.status=done",
              "stages.handoff.risk=Medium"], env)
        _run([sys.executable, "-I", STATE, "metrics", "add", "canary-app", "can-3",
              "--merged-at", "2026-12-15T11:00:00Z", "--merge-sha", "sha_can_c"], env)
        _run([sys.executable, "-I", STATE, "done", "canary-app", "can-3", "--reason", "MERGED"], env)

        m = json.loads(_run([sys.executable, "-I", STATE, "show", "canary-app", "can-3"], env).stdout)
        assert m["risk_tier"] == "full"
        assert any("promoted to full lane: review gate block" in e["text"] for e in m["events"])
        mlines = [json.loads(x) for x in _run([sys.executable, "-I", STATE, "metrics", "list"], env).stdout.splitlines() if x.strip()]
        assert mlines[0]["review_fix_rounds"] == 1
        assert mlines[0]["risk_tier"] == "full"
        with open(os.path.join(home, "gate-blocks.jsonl"), encoding="utf-8") as f:
            blocks = [json.loads(x) for x in f if x.strip()]
        assert len(blocks) == 1 and blocks[0]["gate"] == "review"
        return {"canary": "C", "ok": True, "promoted_to_full": True, "review_fix_rounds": 1}


CANARIES = {"A": canary_a, "B": canary_b, "C": canary_c}


def run_canaries(selection="all"):
    keys = ["A", "B", "C"] if selection == "all" else [selection.upper()]
    results = []
    for k in keys:
        results.append(CANARIES[k]())
    return results


def main():
    p = argparse.ArgumentParser(description="Deterministic Canary Mission E2E Suite")
    p.add_argument("--canary", choices=["A", "B", "C", "all"], default="all")
    p.add_argument("--json", dest="as_json", action="store_true")
    p.add_argument("--live", action="store_true", help="Print live smoke-canary instructions instead of mocked run")
    a = p.parse_args()
    if a.live:
        print(
            "Live smoke canary is opt-in (costs model tokens). To run one:\n"
            "  1. Register a tiny synthetic repo with `orca repo add --path <dir>`.\n"
            "  2. Dispatch a single low-risk mission via `/pipeline` or `POST /api/launch`.\n"
            "  3. Verify `state.py show` + `metrics.jsonl` after dry-run review."
        )
        return
    results = run_canaries(a.canary)
    if a.as_json:
        print(json.dumps({"ok": True, "results": results}, indent=2))
    else:
        for r in results:
            print(f"PASS Canary {r['canary']}: {json.dumps(r)}")


if __name__ == "__main__":
    main()
