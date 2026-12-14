#!/usr/bin/env python3
"""SwiftBar / xbar plugin for Factory Mission Control (refreshes every 30s).

Install:
  ln -sf /path/to/mission_pipeline/workos/menubar/factory.30s.py ~/SwiftBar/factory.30s.py
"""
import os
import shlex
import sys

HERE = os.path.dirname(os.path.abspath(os.path.realpath(__file__)))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
SCRIPTS_DIR = os.path.join(ROOT, "scripts")
if SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, SCRIPTS_DIR)

import workos  # noqa: E402

ORCA_BIN = "/Applications/Orca.app/Contents/Resources/bin/orca"


def _escape_bar_text(text):
    return str(text or "").replace("|", "/").replace("\n", " ").strip()


def format_header(status):
    waiting = int(status.get("waiting_count") or 0)
    moving = int(status.get("open_missions_count") or 0)
    coord = status.get("coordinator") or {}
    coord_state = coord.get("status") or "unknown"
    inbox_alive = bool((status.get("inbox") or {}).get("alive"))

    if coord.get("paused"):
        return "⚠ paused | color=#dc2626"
    if waiting > 0:
        return f"⚡ {waiting} | color=#d97706"
    if not inbox_alive and moving > 0:
        return f"● {moving} (inbox off) | color=#64748b"
    if moving > 0:
        return f"● {moving} | color=#4f46e5"
    if coord_state == "stale":
        return "○ stale | color=#d97706"
    return "○ | color=#64748b"


def render_swiftbar(status, factory_bin=None, orca_bin=ORCA_BIN):
    fbin = factory_bin or os.path.join(ROOT, "bin", "factory")
    lines = [format_header(status), "---"]

    # Primary actions
    lines.append(f"Open Factory | bash={shlex.quote(fbin)} param1=open terminal=false")
    if status.get("hub_url"):
        lines.append(f"Open Fleet Hub | bash={shlex.quote(fbin)} param1=open param2=--hub terminal=false")
    lines.append("Focus Orca | bash=/usr/bin/open param1=-a param2=Orca terminal=false")

    # Waiting escalations
    waiting = status.get("waiting") or []
    lines.append("---")
    if waiting:
        lines.append(f"Waiting for you ({len(waiting)}) | color=#d97706")
        for item in waiting[:8]:
            label = _escape_bar_text(item.get("ticket") or item.get("mission_id") or item.get("id"))
            station = _escape_bar_text(item.get("station") or "stop")
            q = _escape_bar_text(item.get("question") or "")[:64]
            title = f"{label} [{station}] — {q}" if q else f"{label} [{station}]"
            lines.append(f"--{title} | bash={shlex.quote(fbin)} param1=open terminal=false")
    else:
        lines.append("No pending stops | color=#059669")

    # Open missions
    missions = status.get("missions") or []
    lines.append("---")
    if missions:
        lines.append(f"Open Missions ({len(missions)})")
        for m in missions[:10]:
            label = _escape_bar_text(m.get("ticket") or m.get("id"))
            stage = _escape_bar_text(m.get("stage") or "")
            mtitle = _escape_bar_text(m.get("title") or "")[:48]
            row = f"{label} ({stage})" + (f" · {mtitle}" if mtitle else "")
            term = m.get("worker_terminal")
            if term:
                lines.append(
                    f"--{row} ↗ | bash={shlex.quote(orca_bin)} param1=terminal param2=switch param3=--terminal param4={shlex.quote(str(term))} terminal=false"
                )
            else:
                lines.append(f"--{row} | bash={shlex.quote(fbin)} param1=open terminal=false")
    else:
        lines.append("No active missions")

    # System health
    coord = status.get("coordinator") or {}
    inbox = status.get("inbox") or {}
    lines.append("---")
    lines.append(f"Coordinator: {_escape_bar_text(coord.get('status') or 'unknown')}")
    lines.append(f"Inbox: {'running (:' + str(inbox.get('port')) + ')' if inbox.get('alive') else 'stopped'}")
    lines.append(f"Run WorkOS Setup | bash={shlex.quote(fbin)} param1=setup terminal=true")
    lines.append(f"Run WorkOS Doctor | bash={shlex.quote(fbin)} param1=doctor terminal=true")
    lines.append("Refresh | refresh=true")
    return "\n".join(lines) + "\n"


def main():
    st = workos.collect_status()
    sys.stdout.write(render_swiftbar(st))
    return 0


if __name__ == "__main__":
    sys.exit(main())
