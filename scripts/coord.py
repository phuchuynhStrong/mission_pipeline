#!/usr/bin/env python3
"""The persistent coordinator's Orca calls, so its allowlist needs one rule and no redirects.

  coord.py take --run R --out PATH        # heartbeat (last wake), then one consuming check, no wait;
                                          # stdout -> PATH. Run it on every Orca notice; Orca error:
                                          # output passes through, nothing written, no sleep
  coord.py scan --run R [--limit 100]     # inbox -> pending rows as JSON; window short: exit 5
  coord.py advance --run R [--limit 100]  # inbox -> state.py scan advance
  coord.py seed --run R [--limit 100]     # inbox -> state.py scan seed

A non-zero Orca exit passes through with Orca's output. state.py exit codes pass
through too: 3 bad/missing file or refused, 5 scan window too short.
"""
import argparse, os, subprocess, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)  # python3 -I drops the script folder
import state  # noqa: E402

STATE = os.path.join(HERE, "state.py")


def inbox_argv(run: str, limit: int) -> list:
    return ["orca", "orchestration", "inbox", "--terminal", f"run:{run}", "--limit", str(limit), "--full", "--json"]


def take_argv(run: str) -> list:
    # No --wait: Orca types a notice into the idle terminal when mail lands, so the coordinator
    # never blocks. No --types: without --wait Orca returned a status message anyway (live test
    # N4, 2026-12-01), and Routing already turns any non-question, non-Dispatch message into a notice.
    return ["orca", "orchestration", "check", "--run", run, "--full", "--json"]


def orca(argv):
    """Run Orca; on a non-zero exit print its output and exit with its code."""
    r = subprocess.run(argv, capture_output=True, text=True)
    if r.returncode != 0:
        sys.stdout.write(r.stdout)
        sys.stderr.write(r.stderr)
        sys.exit(r.returncode)
    return r.stdout


def state_scan(action, run, stdin, limit=None):
    argv = [sys.executable, "-I", STATE, "scan", action, "--run", run]
    if limit is not None:
        argv += ["--limit", str(limit)]
    r = subprocess.run(argv, input=stdin, capture_output=True, text=True)
    sys.stdout.write(r.stdout)
    sys.stderr.write(r.stderr)
    return r.returncode


def cmd_take(a):
    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    state.write_heartbeat(os.environ.get("ORCA_TERMINAL_HANDLE", ""))
    r = subprocess.run(take_argv(a.run), capture_output=True, text=True)
    if r.returncode != 0:
        sys.stdout.write(r.stdout)
        sys.stderr.write(r.stderr)
        sys.exit(r.returncode)
    with open(a.out, "w") as f:
        f.write(r.stdout)


def cmd_scan(a):
    # No notice here: the caller retries with --limit 500 and writes the notice only if that fails too.
    sys.exit(state_scan("pending", a.run, orca(inbox_argv(a.run, a.limit)), a.limit))


def cmd_advance(a):
    sys.exit(state_scan("advance", a.run, orca(inbox_argv(a.run, a.limit)), a.limit))


def cmd_seed(a):
    sys.exit(state_scan("seed", a.run, orca(inbox_argv(a.run, a.limit))))


def parser():
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="cmd", required=True)
    t = sub.add_parser("take"); t.add_argument("--run", required=True); t.add_argument("--out", required=True)
    t.set_defaults(fn=cmd_take)
    for name, fn in (("scan", cmd_scan), ("advance", cmd_advance), ("seed", cmd_seed)):
        s = sub.add_parser(name); s.add_argument("--run", required=True)
        s.add_argument("--limit", type=int, default=100); s.set_defaults(fn=fn)
    return p


def main():
    a = parser().parse_args()
    a.fn(a)


if __name__ == "__main__":
    main()
