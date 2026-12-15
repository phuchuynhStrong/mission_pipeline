#!/usr/bin/env python3
"""Deterministic quality gates and factory-memory lessons engine. No AI, stdlib only.

Provides three high-leverage quality mechanisms for mission_ops.py:
  1. check_spec(spec_path)          — Intent Contract audit: required sections, AC-N scenarios,
                                      UI state/layout coverage, and [HIGH]/[LOW] risk assumptions.
  2. check_diff(worktree, base, ...) — Pre-review static diff hygiene: debug artifacts, workflow
                                      jargon leaks, test coverage signal, diff size/focus, and
                                      AC-to-plan traceability.
  3. build_lessons(home, slug, ...) — Extracts recent repo-specific gate blocks and failure
                                      patterns into a concise checklist for planner/implementer.
"""
import datetime as dt
import json
import os
import re
import subprocess
from collections import Counter

REQUIRED_SPEC_SECTIONS = (
    ("Goal", re.compile(r"^##\s+Goal\b", re.M | re.I)),
    ("Scope", re.compile(r"^##\s+Scope\b", re.M | re.I)),
    ("Design", re.compile(r"^##\s+Design\b", re.M | re.I)),
    ("Edge cases", re.compile(r"^##\s+Edge cases\b", re.M | re.I)),
    ("Test list", re.compile(r"^##\s+Test list\b", re.M | re.I)),
    ("Assumptions", re.compile(r"^##\s+Assumptions\b", re.M | re.I)),
)

AC_ID_RE = re.compile(r"\b(AC-\d+)\b")
ASSUMPTION_LINE_RE = re.compile(r"^\s*(?:[-*]\s*)?(A\d+)\.\s*(.+)$")
RISK_TAG_RE = re.compile(r"\[(HIGH|LOW)\]", re.I)

PROD_EXTS = (
    ".dart", ".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs",
    ".py", ".go", ".rs", ".swift", ".kt", ".java", ".rb",
)
TEST_PATH_RE = re.compile(
    r"(?:^|/)(?:test|tests|__tests__|spec|specs)/|"
    r"(?:_test|\.test|\.spec)\.[A-Za-z0-9]+$",
    re.I,
)
DEBUG_PATTERNS = (
    ("DEBUG-PRINT", re.compile(r"\b(?:debugPrint|console\.log|console\.debug|System\.out\.println)\s*\(")),
    ("DEBUG-PRINT", re.compile(r"(?:^|[^A-Za-z0-9_.])print\s*\(")),
    ("DEBUGGER", re.compile(r"\bdebugger\b\s*;?")),
    ("TODO-LEFT", re.compile(r"(?://|#)\s*(?:TODO|FIXME|HACK|XXX)\b")),
)
WORKFLOW_LEAK_RE = re.compile(
    r"\b(?:mission_pipeline|worker_done|pipeline coordinator|~/.claude/pipeline)\b",
    re.I,
)
UI_NONE_RE = re.compile(r"^\s*(?:none|n/?a|no ui changes?\.?)\s*$", re.I)
UI_STATE_HINT_RE = re.compile(
    r"\b(?:state|mode|empty|loading|error|disabled|indent|spacing|padding|alignment|layout|hierarchy|matrix)\b",
    re.I,
)
FAST_LANE_MAX_LINES = 150
FAST_LANE_MAX_FILES = 4
PROTECTED_PATH_RE = re.compile(
    r"(^|/)(auth|login|oauth|token|secret|payment|payments|billing|stripe|migration|migrations|schema|prisma|security|rbac|permissions|acl|crypto|password)([/._-]|$)",
    re.I,
)


def evaluate_fast_lane(files):
    """Evaluate whether a fast-lane diff must auto-promote to the full pipeline."""
    counted = [
        f for f in (files or [])
        if not str(f.get("path") or "").startswith("docs/superpowers/")
    ]
    code_files = len(counted)
    code_lines = sum(int(f.get("added") or 0) + int(f.get("deleted") or 0) for f in counted)
    protected = [f["path"] for f in counted if PROTECTED_PATH_RE.search(str(f.get("path") or ""))]
    reasons = []
    if code_lines > FAST_LANE_MAX_LINES:
        reasons.append(f"diff size {code_lines} lines > {FAST_LANE_MAX_LINES}")
    if code_files > FAST_LANE_MAX_FILES:
        reasons.append(f"files changed {code_files} > {FAST_LANE_MAX_FILES}")
    if protected:
        reasons.append(f"touches protected paths: {', '.join(protected[:4])}")
    return {
        "promote": len(reasons) > 0,
        "reasons": reasons,
        "code_files": code_files,
        "code_lines": code_lines,
        "protected_files": protected,
        "max_lines": FAST_LANE_MAX_LINES,
        "max_files": FAST_LANE_MAX_FILES,
    }


def _read_text(path):
    if not path:
        return None
    try:
        with open(path, encoding="utf-8") as f:
            return f.read()
    except (OSError, UnicodeDecodeError):
        return None


def _extract_section(text, heading_name):
    """Return body text of `## <heading_name>...` up to the next `## ` heading."""
    m = re.search(rf"^##\s+{re.escape(heading_name)}\b[^\n]*\n(.*?)(?=^##\s+|\Z)", text, re.M | re.S | re.I)
    return m.group(1).strip() if m else ""


def check_spec(spec_path):
    """Audit a spec file for Intent Contract completeness and high-risk assumptions."""
    text = _read_text(spec_path)
    if text is None:
        return {
            "ok": False,
            "errors": [{"code": "SPEC-MISSING", "message": f"{spec_path}: cannot be read"}],
            "warnings": [],
            "ac_ids": [],
            "high_risk_assumptions": [],
            "assumptions_count": 0,
        }

    errors = []
    warnings = []

    for label, pat in REQUIRED_SPEC_SECTIONS:
        if not pat.search(text):
            errors.append({"code": "SPEC-SECTION-MISSING", "message": f"missing required section '## {label}'"})

    ac_found = AC_ID_RE.findall(text)
    ac_ids = []
    seen_ac = set()
    for cid in ac_found:
        if cid not in seen_ac:
            seen_ac.add(cid)
            ac_ids.append(cid)
    if not ac_ids:
        warnings.append({
            "code": "SPEC-NO-AC",
            "message": "no numbered acceptance criteria (AC-1, AC-2, ...) found; add traceable ACs for reviewer verification",
        })

    # Inspect Assumptions section for [HIGH] / [LOW] risk tags
    assumptions_body = _extract_section(text, "Assumptions")
    high_risk = []
    assumptions_count = 0
    for line in assumptions_body.splitlines():
        m = ASSUMPTION_LINE_RE.match(line)
        if not m:
            continue
        assumptions_count += 1
        aid, rest = m.group(1), m.group(2).strip()
        tag = RISK_TAG_RE.search(rest)
        if not tag:
            warnings.append({
                "code": "SPEC-ASSUMPTION-UNTAGGED",
                "message": f"{aid} has no [LOW] or [HIGH] risk tag",
            })
        elif tag.group(1).upper() == "HIGH":
            high_risk.append({"id": aid, "text": rest})

    # If UI section is present and non-trivial, check for state/layout specificity
    ui_body = _extract_section(text, "UI")
    if ui_body and not UI_NONE_RE.match(ui_body):
        if not UI_STATE_HINT_RE.search(ui_body):
            warnings.append({
                "code": "SPEC-UI-UNDERSPECIFIED",
                "message": "UI section lacks explicit state/mode or layout/spacing details",
            })

    return {
        "ok": len(errors) == 0,
        "errors": errors,
        "warnings": warnings,
        "ac_ids": ac_ids,
        "high_risk_assumptions": high_risk,
        "assumptions_count": assumptions_count,
    }


def _git(worktree, *args):
    return subprocess.run(["git", "-C", worktree, *args], capture_output=True, text=True)


def _is_prod_code(path):
    if TEST_PATH_RE.search(path):
        return False
    low = path.lower()
    if low.endswith((".g.dart", ".freezed.dart", ".mocks.dart")):
        return False
    return low.endswith(PROD_EXTS)


def check_diff(worktree, base_branch, spec_path="", plan_path="", tickets=None):
    """Deterministic pre-review static quality audit of `git diff base_branch...HEAD`."""
    if not worktree or not base_branch:
        return {
            "ok": False,
            "errors": [{"code": "DIFF-NO-WORKTREE", "message": "worktree or base_branch missing"}],
            "warnings": [],
            "stats": {},
        }

    numstat = _git(worktree, "diff", "--numstat", f"{base_branch}...HEAD")
    if numstat.returncode != 0:
        return {
            "ok": False,
            "errors": [{"code": "DIFF-GIT-ERROR", "message": (numstat.stderr or numstat.stdout).strip()}],
            "warnings": [],
            "stats": {},
        }

    files = []
    total_added = 0
    total_deleted = 0
    largest_file = ("", 0)
    prod_files = []
    test_files = []

    for line in numstat.stdout.splitlines():
        parts = line.split("\t")
        if len(parts) < 3:
            continue
        add_s, del_s, path = parts[0], parts[1], parts[2]
        added = int(add_s) if add_s.isdigit() else 0
        deleted = int(del_s) if del_s.isdigit() else 0
        files.append({"path": path, "added": added, "deleted": deleted})
        total_added += added
        total_deleted += deleted
        if added + deleted > largest_file[1]:
            largest_file = (path, added + deleted)
        if TEST_PATH_RE.search(path):
            test_files.append(path)
        elif _is_prod_code(path):
            prod_files.append(path)

    diff_r = _git(worktree, "diff", "-U0", f"{base_branch}...HEAD")
    errors = []
    warnings = []

    cur_file = ""
    cur_line = 0
    for raw in diff_r.stdout.splitlines():
        if raw.startswith("+++ b/"):
            cur_file = raw[6:]
            continue
        if raw.startswith("@@ "):
            m = re.search(r"\+(\d+)", raw)
            cur_line = int(m.group(1)) if m else 0
            continue
        if raw.startswith("+") and not raw.startswith("+++"):
            added_text = raw[1:]
            if WORKFLOW_LEAK_RE.search(added_text) and not cur_file.startswith("docs/"):
                errors.append({
                    "code": "DIFF-WORKFLOW-LEAK",
                    "file": cur_file,
                    "line": cur_line,
                    "message": f"{cur_file}:{cur_line}: internal workflow term leaked into code",
                })
            if _is_prod_code(cur_file):
                for code, pat in DEBUG_PATTERNS:
                    if pat.search(added_text):
                        if code == "TODO-LEFT":
                            warnings.append({
                                "code": code,
                                "file": cur_file,
                                "line": cur_line,
                                "message": f"{cur_file}:{cur_line}: leftover TODO/FIXME/HACK marker added",
                            })
                        else:
                            errors.append({
                                "code": code,
                                "file": cur_file,
                                "line": cur_line,
                                "message": f"{cur_file}:{cur_line}: debug artifact added in production code",
                            })
            cur_line += 1

    # Check commit messages for workflow jargon leaks (and bundle ticket separation)
    active_tickets = [t.strip() for t in (tickets or []) if isinstance(t, str) and t.strip()]
    is_bundle = len(active_tickets) > 1
    bundle_counts = {t: 0 for t in active_tickets}
    bundle_untagged = []
    bundle_mixed = []
    log_r = _git(worktree, "log", "--format=%h %s", f"{base_branch}..HEAD")
    if log_r.returncode == 0:
        for line in log_r.stdout.splitlines():
            if WORKFLOW_LEAK_RE.search(line):
                errors.append({
                    "code": "DIFF-COMMIT-LEAK",
                    "message": f"commit message contains internal workflow term: {line}",
                })
            if is_bundle:
                parts = line.split(" ", 1)
                sha = parts[0] if parts else ""
                subj = parts[1].strip() if len(parts) > 1 else ""
                if re.match(r"^(?:#[A-Za-z]+-\d+\s+)?docs\(", subj, re.IGNORECASE):
                    continue
                matched = [t for t in active_tickets if re.search(rf"(?:#|\b){re.escape(t)}\b", subj, re.IGNORECASE)]
                if len(matched) == 0:
                    bundle_untagged.append(line)
                    warnings.append({
                        "code": "DIFF-BUNDLE-COMMIT-UNTAGGED",
                        "message": f"commit {sha} has no #<TICKET> tag from bundle ({', '.join(active_tickets)}): {subj}",
                    })
                elif len(matched) > 1:
                    bundle_mixed.append(line)
                    for t in matched:
                        bundle_counts[t] += 1
                    warnings.append({
                        "code": "DIFF-BUNDLE-COMMIT-MIXED",
                        "message": f"commit {sha} references multiple bundle tickets ({', '.join(matched)}); keep commits separated per ticket",
                    })
                else:
                    bundle_counts[matched[0]] += 1
    if is_bundle:
        missing_tickets = [t for t, c in bundle_counts.items() if c == 0]
        if missing_tickets:
            warnings.append({
                "code": "DIFF-BUNDLE-TICKET-MISSING",
                "message": f"bundle ticket(s) have no commits: {', '.join(missing_tickets)}",
            })

    if prod_files and not test_files:
        warnings.append({
            "code": "DIFF-NO-TESTS",
            "message": f"{len(prod_files)} production file(s) changed with 0 test files touched",
        })

    if total_added > 500 or len(files) > 15:
        warnings.append({
            "code": "DIFF-LARGE",
            "message": f"large diff ({len(files)} files, +{total_added}/-{total_deleted} lines); verify scope and split if needed",
        })

    # AC traceability check between spec and plan
    missing_acs = []
    if spec_path and plan_path and spec_path != plan_path:
        spec_text = _read_text(spec_path) or ""
        plan_text = _read_text(plan_path) or ""
        spec_acs = sorted(set(AC_ID_RE.findall(spec_text)))
        if spec_acs and plan_text:
            plan_acs = set(AC_ID_RE.findall(plan_text))
            missing_acs = [c for c in spec_acs if c not in plan_acs]
            if missing_acs:
                warnings.append({
                    "code": "DIFF-AC-UNMAPPED",
                    "message": f"spec ACs not referenced in plan: {', '.join(missing_acs)}",
                })

    fast_lane = evaluate_fast_lane(files)

    stats = {
        "files_changed": len(files),
        "prod_files": len(prod_files),
        "test_files": len(test_files),
        "lines_added": total_added,
        "lines_deleted": total_deleted,
        "largest_file": largest_file[0],
        "largest_file_lines": largest_file[1],
        "missing_plan_acs": missing_acs,
    }
    if is_bundle:
        stats["bundle_commits"] = {
            "per_ticket": bundle_counts,
            "untagged": bundle_untagged,
            "mixed": bundle_mixed,
        }

    return {
        "ok": len(errors) == 0,
        "errors": errors,
        "warnings": warnings,
        "fast_lane": fast_lane,
        "stats": stats,
    }


def format_diff_check_md(result):
    """Render diff-check JSON into a compact markdown report for workers."""
    st = result.get("stats") or {}
    lines = [
        "# Pre-Review Diff Quality Check",
        "",
        f"- **Status:** {'PASS' if result.get('ok') else 'FAIL'}",
        f"- **Files:** {st.get('files_changed', 0)} total ({st.get('prod_files', 0)} prod, {st.get('test_files', 0)} test)",
        f"- **Lines:** +{st.get('lines_added', 0)} / -{st.get('lines_deleted', 0)}",
    ]
    if st.get("largest_file"):
        lines.append(f"- **Largest edit:** `{st['largest_file']}` ({st.get('largest_file_lines', 0)} lines)")
    errs = result.get("errors") or []
    warns = result.get("warnings") or []
    if errs:
        lines.extend(["", "## Errors (must fix)"])
        for e in errs:
            lines.append(f"- **{e['code']}**: {e['message']}")
    if warns:
        lines.extend(["", "## Warnings (verify before approval)"])
        for w in warns:
            lines.append(f"- **{w['code']}**: {w['message']}")
    fl = result.get("fast_lane") or {}
    if fl.get("promote"):
        lines.extend(["", "## Fast Lane Auto-Promotion"])
        for r in fl.get("reasons") or []:
            lines.append(f"- {r}")
    if not errs and not warns:
        lines.extend(["", "No static quality issues detected."])
    return "\n".join(lines) + "\n"


def _parse_iso(s):
    if not isinstance(s, str) or not s:
        return None
    try:
        v = s.replace("Z", "+00:00")
        d = dt.datetime.fromisoformat(v)
        if d.tzinfo is None:
            d = d.replace(tzinfo=dt.timezone.utc)
        return d.astimezone(dt.timezone.utc)
    except ValueError:
        return None


def build_lessons(home, slug, days=30, limit=8, now=None):
    """Extract recent repo-specific gate blocks & failure lessons into markdown + metadata."""
    now_dt = now or dt.datetime.now(dt.timezone.utc)
    cutoff = now_dt - dt.timedelta(days=days)

    gate_blocks = []
    gb_path = os.path.join(home, "gate-blocks.jsonl")
    raw_gb = _read_text(gb_path)
    if raw_gb:
        for line in raw_gb.splitlines():
            if not line.strip():
                continue
            try:
                row = json.loads(line)
            except ValueError:
                continue
            if not isinstance(row, dict):
                continue
            if row.get("slug") != slug:
                continue
            at = _parse_iso(row.get("at"))
            if at is not None and at < cutoff:
                continue
            gate_blocks.append(row)

    by_gate = Counter(r.get("gate") or "unknown" for r in gate_blocks)
    recent = gate_blocks[-limit:][::-1]

    md_lines = [
        f"# Factory Lessons for {slug}",
        "",
        f"Recent gate blocks in the last {days} days ({len(gate_blocks)} total). Verify your plan and implementation do not repeat these:",
        "",
    ]
    if not gate_blocks:
        md_lines.append("- No recent gate blocks recorded for this repository.")
    else:
        summary = ", ".join(f"{g}: {c}" for g, c in by_gate.most_common())
        md_lines.append(f"**By gate:** {summary}")
        md_lines.append("")
        for r in recent:
            ticket = r.get("ticket") or r.get("id") or "mission"
            gate = r.get("gate") or "gate"
            msg = (r.get("line") or "").strip()
            md_lines.append(f"- **[{gate}]** ({ticket}): {msg}")

    return {
        "slug": slug,
        "days": days,
        "count": len(gate_blocks),
        "by_gate": dict(by_gate),
        "markdown": "\n".join(md_lines) + "\n",
    }
