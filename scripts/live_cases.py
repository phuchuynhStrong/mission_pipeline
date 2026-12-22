#!/usr/bin/env python3
"""Rules of the live cases (design 2026-12-23, part 3). No model. mission_ops.py is the only caller.

  config      which app gets live cases, its logins and its driver: ROOT/live-cases.json, no default in this repo
  needed      may this mission have live cases, and why not
  results     rows of a worker -> one row for each frozen case; a row counts only for the text it was made with
  base table  what goes back to the case writer, what failed before the mission, what the setup could not run
  loop        fix, full, pass or bench; its limits
  proof       the table with the pictures inside the file
"""
import json
import os

CONFIG = "live-cases.json"
CASES = "cases.md"
CASES_MAX, CASES_MAX_FAST = 24, 6


def read_config(root):
    """{"repo", "app", "shared", "roles", "driver"} or None: no file, a bad file or no repo, app or role."""
    try:
        with open(os.path.join(root, CONFIG), encoding="utf-8") as f:
            raw = json.load(f)
    except (OSError, ValueError):
        return None
    if not isinstance(raw, dict):
        return None
    names = lambda key: [x for x in raw.get(key) or [] if isinstance(x, str) and x] if isinstance(raw.get(key) or [], list) else []
    word = lambda key: raw.get(key) if isinstance(raw.get(key), str) else ""
    cfg = {"repo": word("repo"), "app": word("app").strip("/"), "shared": names("shared"), "roles": names("roles"),
           "driver": word("driver")}
    return cfg if cfg["repo"] and cfg["app"] and cfg["roles"] else None


def case_limit(m):
    return CASES_MAX_FAST if m.get("risk_tier") == "fast" else CASES_MAX
