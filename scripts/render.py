#!/usr/bin/env python3
"""Factory wrapper around @bestagentkits/render (ak-render).

Compiles declarative Page Specs (YAML/JSON) into deterministic, offline,
CSP-locked HTML artifacts for every Factory station, serves Factory starter
recipes, and checks local toolchain health.

Usage:
  render.py compile <spec.yaml|spec.json|-> --out <file.html> [--theme <preset>] [--public] [--skip-validate] [--json]
  render.py validate <spec.yaml|spec.json|-> [--json]
  render.py recipes [--json]
  render.py recipe <name> [--out <file.yaml>]
  render.py catalog [--category <cat>] [--json]
  render.py search-catalog <terms...> [--json]
  render.py describe <type...> [--compact] [--json]
  render.py themes [--json]
  render.py doctor [--json]
  render.py install
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
PLUGIN_ROOT = os.path.dirname(HERE)
RECIPES_DIR = os.path.join(PLUGIN_ROOT, "skills", "pipeline", "references", "recipes")
DEFAULT_THEME = "swiss-clean"
MIN_NODE = (20, 11)
PACKAGE_NAME = "@bestagentkits/render"

GENERATOR_META_RE = re.compile(r'<meta\s+name=["\']generator["\'][^>]*>\s*\n?', re.IGNORECASE)

FACTORY_RECIPE_DESCRIPTIONS = {
    "validate": "Validator UNCLEAR questions page: missing questions, codebase evidence, options, recommendation.",
    "plan": "Implementation plan page: header, file map, tasks, AC traceability, case-tasks block, review focus.",
    "epic-order": "Epic dependency wave board: kanban columns per wave, waits, reasons, dropped links.",
    "fix-proposals": "Review / Greptile / brainstorm decision & fix cards with trade-offs and recommendation.",
    "owner-page": "PR owner handoff & risk gate page: risk KPI, diff summary, risk matrix, verification.",
    "qa-handoff": "Tester handoff page: open CONFIRM checklist, test walkthrough steps, not-checked scope.",
    "weekly-report": "Weekly factory health & A/B precheck report: KPIs, gate blocks, benchmark comparison, proposals.",
}


def parse_node_version(raw):
    """Parse 'v24.4.1' -> (24, 4, 1) or None."""
    m = re.match(r"^v?(\d+)\.(\d+)(?:\.(\d+))?", (raw or "").strip())
    if not m:
        return None
    return (int(m.group(1)), int(m.group(2)), int(m.group(3) or 0))


def check_node(run_cmd=subprocess.run):
    """Return (ok, version_str, message)."""
    node_bin = shutil.which("node")
    if not node_bin:
        return False, None, "node not found on PATH (need Node >= 20.11)"
    try:
        res = run_cmd([node_bin, "-v"], capture_output=True, text=True, timeout=5, check=False)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return False, None, f"node check failed: {exc}"
    if res.returncode != 0:
        return False, None, f"node -v exited {res.returncode}"
    ver_str = (res.stdout or "").strip()
    parsed = parse_node_version(ver_str)
    if not parsed:
        return False, ver_str, f"unrecognized node version: {ver_str}"
    if parsed[:2] < MIN_NODE:
        return False, ver_str, f"node {ver_str} is below minimum v{MIN_NODE[0]}.{MIN_NODE[1]}"
    return True, ver_str, f"node {ver_str}"


def resolve_ak_render(env=None, which=shutil.which):
    """Return (argv_prefix, mode) where mode is 'env' | 'global' | 'local' | 'npx' | 'missing'."""
    env = os.environ if env is None else env
    override = (env.get("AK_RENDER_BIN") or "").strip()
    if override:
        return [override], "env"
    global_bin = which("ak-render")
    if global_bin:
        return [global_bin], "global"
    local_bin = os.path.join(PLUGIN_ROOT, "node_modules", ".bin", "ak-render")
    if os.path.isfile(local_bin) and os.access(local_bin, os.X_OK):
        return [local_bin], "local"
    npx_bin = which("npx")
    if npx_bin:
        return [npx_bin, "--yes", PACKAGE_NAME], "npx"
    return None, "missing"


def list_factory_recipes(recipes_dir=RECIPES_DIR):
    """Return sorted list of {'name', 'path', 'description', 'source'}."""
    out = []
    if not os.path.isdir(recipes_dir):
        return out
    for fname in sorted(os.listdir(recipes_dir)):
        if not fname.endswith(".yaml") and not fname.endswith(".yml"):
            continue
        name = os.path.splitext(fname)[0]
        out.append({
            "name": name,
            "path": os.path.join(recipes_dir, fname),
            "description": FACTORY_RECIPE_DESCRIPTIONS.get(name, "Factory Page Spec recipe."),
            "source": "factory",
        })
    return out


def find_factory_recipe(name, recipes_dir=RECIPES_DIR):
    """Return absolute path to a Factory recipe YAML if present, else None."""
    safe = os.path.basename(name)
    if safe != name or not safe:
        return None
    for ext in (".yaml", ".yml"):
        p = os.path.join(recipes_dir, safe + ext)
        if os.path.isfile(p):
            return p
    return None


def strip_generator_meta(html_text):
    """Strip <meta name='generator' ...> so public docs carry zero tool metadata."""
    return GENERATOR_META_RE.sub("", html_text)


def _write_atomic(path, text):
    parent = os.path.dirname(os.path.abspath(path))
    os.makedirs(parent, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".render-", dir=parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
        os.replace(tmp, path)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _run_ak(args, run_cmd=subprocess.run, env=None, which=shutil.which, stdin_text=None):
    prefix, mode = resolve_ak_render(env=env, which=which)
    if not prefix:
        raise RuntimeError(
            "ak-render not found and npx is unavailable; install Node >= 20.11 and run: "
            f"npm install -g {PACKAGE_NAME}"
        )
    cmd = [*prefix, *args]
    res = run_cmd(cmd, input=stdin_text, capture_output=True, text=True, check=False)
    return res, mode


def diagnose(run_cmd=subprocess.run, env=None, which=shutil.which):
    """Check Node version and ak-render installation."""
    node_ok, node_ver, node_msg = check_node(run_cmd=run_cmd)
    prefix, mode = resolve_ak_render(env=env, which=which)
    ak_version = None
    if mode in ("env", "global", "local") and prefix:
        try:
            r = run_cmd([*prefix, "--version"], capture_output=True, text=True, timeout=5, check=False)
            if r.returncode == 0:
                ak_version = (r.stdout or "").strip()
        except (OSError, subprocess.TimeoutExpired):
            pass

    if not node_ok:
        status = "error"
        msg = node_msg
    elif mode in ("env", "global", "local"):
        status = "ok"
        ver_part = f" ({ak_version})" if ak_version else ""
        msg = f"ak-render ready via {mode}{ver_part}; {node_msg}"
    elif mode == "npx":
        status = "warn"
        msg = f"ak-render not installed globally (will fall back to npx); run `npm install -g {PACKAGE_NAME}` for offline instant renders"
    else:
        status = "error"
        msg = f"ak-render and npx missing; install Node >= 20.11 and run `npm install -g {PACKAGE_NAME}`"

    return {
        "ok": status == "ok",
        "status": status,
        "message": msg,
        "node_ok": node_ok,
        "node_version": node_ver,
        "ak_render_mode": mode,
        "ak_render_version": ak_version,
        "factory_recipes": [r["name"] for r in list_factory_recipes()],
    }


def cmd_compile(args, run_cmd=subprocess.run):
    stdin_text = sys.stdin.read() if args.spec == "-" else None

    if not args.skip_validate:
        val_args = ["validate", args.spec, "--json"]
        val_res, _ = _run_ak(val_args, run_cmd=run_cmd, stdin_text=stdin_text)
        if val_res.returncode != 0:
            if val_res.stdout:
                sys.stdout.write(val_res.stdout)
            if val_res.stderr:
                sys.stderr.write(val_res.stderr)
            return val_res.returncode

    out_dir = os.path.dirname(os.path.abspath(args.out))
    if out_dir:
        os.makedirs(out_dir, exist_ok=True)

    comp_args = [args.spec, "--out", args.out, "--json"]
    if args.theme:
        comp_args.extend(["--theme", args.theme])

    res, _ = _run_ak(comp_args, run_cmd=run_cmd, stdin_text=stdin_text)
    if res.returncode != 0:
        if res.stdout:
            sys.stdout.write(res.stdout)
        if res.stderr:
            sys.stderr.write(res.stderr)
        return res.returncode

    if args.public and os.path.isfile(args.out):
        with open(args.out, "r", encoding="utf-8") as fh:
            html_text = fh.read()
        cleaned = strip_generator_meta(html_text)
        if cleaned != html_text:
            _write_atomic(args.out, cleaned)

    if args.as_json:
        try:
            payload = json.loads(res.stdout)
            payload["public"] = bool(args.public)
            print(json.dumps(payload, indent=2))
        except ValueError:
            sys.stdout.write(res.stdout)
    else:
        try:
            payload = json.loads(res.stdout)
            print(
                f"rendered {payload.get('out', args.out)} "
                f"({payload.get('nodes', '?')} nodes, {payload.get('bytes', '?')} bytes, "
                f"theme={payload.get('theme', args.theme or 'default')})"
            )
        except ValueError:
            sys.stdout.write(res.stdout)
    return 0


def cmd_validate(args, run_cmd=subprocess.run):
    stdin_text = sys.stdin.read() if args.spec == "-" else None
    ak_args = ["validate", args.spec]
    if args.as_json:
        ak_args.append("--json")
    res, _ = _run_ak(ak_args, run_cmd=run_cmd, stdin_text=stdin_text)
    if res.stdout:
        sys.stdout.write(res.stdout)
    if res.stderr:
        sys.stderr.write(res.stderr)
    return res.returncode


def cmd_recipes(args, run_cmd=subprocess.run):
    factory = list_factory_recipes()
    builtin = []
    try:
        res, _ = _run_ak(["recipes", "--json"], run_cmd=run_cmd)
        if res.returncode == 0 and res.stdout:
            data = json.loads(res.stdout)
            if isinstance(data, list):
                builtin = data
            elif isinstance(data, dict) and isinstance(data.get("recipes"), list):
                builtin = data["recipes"]
    except Exception:
        pass

    if args.as_json:
        print(json.dumps({"factory": factory, "builtin": builtin}, indent=2))
        return 0

    print("Factory recipes:")
    for r in factory:
        print(f"  {r['name']:18s} {r['description']}")
    if builtin:
        print("\nBuilt-in ak-render recipes:")
        for item in builtin:
            if isinstance(item, dict):
                print(f"  {str(item.get('name', '')):18s} {item.get('description', '')}")
            else:
                print(f"  {item}")
    return 0


def cmd_recipe(args, run_cmd=subprocess.run):
    local_path = find_factory_recipe(args.name)
    if local_path:
        with open(local_path, "r", encoding="utf-8") as fh:
            content = fh.read()
    else:
        res, _ = _run_ak(["recipe", args.name], run_cmd=run_cmd)
        if res.returncode != 0:
            if res.stderr:
                sys.stderr.write(res.stderr)
            return res.returncode
        content = res.stdout

    if args.out:
        _write_atomic(args.out, content)
        print(f"wrote {args.out}")
    else:
        sys.stdout.write(content)
    return 0


def cmd_passthrough(ak_args, run_cmd=subprocess.run):
    res, _ = _run_ak(ak_args, run_cmd=run_cmd)
    if res.stdout:
        sys.stdout.write(res.stdout)
    if res.stderr:
        sys.stderr.write(res.stderr)
    return res.returncode


def cmd_doctor(args, run_cmd=subprocess.run):
    rep = diagnose(run_cmd=run_cmd)
    if args.as_json:
        print(json.dumps(rep, indent=2))
    else:
        tag = {"ok": "OK  ", "warn": "WARN", "error": "ERR "}.get(rep["status"], rep["status"])
        print(f"[{tag}] ak-render: {rep['message']}")
        print(f"       factory recipes ({len(rep['factory_recipes'])}): {', '.join(rep['factory_recipes'])}")
    return 0 if rep["status"] != "error" else 1


def cmd_install(args, run_cmd=subprocess.run):
    npm_bin = shutil.which("npm")
    if not npm_bin:
        print("ERROR: npm not found on PATH", file=sys.stderr)
        return 1
    res = run_cmd([npm_bin, "install", "-g", PACKAGE_NAME], check=False)
    return res.returncode


def main(argv=None):
    p = argparse.ArgumentParser(prog="render.py", description="Factory Page Spec compiler wrapper for ak-render.")
    sub = p.add_subparsers(dest="cmd", required=True)

    c = sub.add_parser("compile", help="Validate and compile a Page Spec to standalone HTML.")
    c.add_argument("spec", help="Path to spec.yaml / spec.json, or '-' for stdin.")
    c.add_argument("--out", required=True, help="Output HTML file path.")
    c.add_argument("--theme", default=None, help=f"Optional theme preset override (factory default: {DEFAULT_THEME}).")
    c.add_argument("--public", action="store_true", help="Strip generator metadata for public/committed artifacts.")
    c.add_argument("--skip-validate", action="store_true", help="Skip pre-compile validation pass.")
    c.add_argument("--json", action="store_true", dest="as_json")

    v = sub.add_parser("validate", help="Validate a Page Spec without compiling.")
    v.add_argument("spec")
    v.add_argument("--json", action="store_true", dest="as_json")

    rs = sub.add_parser("recipes", help="List Factory and built-in ak-render recipes.")
    rs.add_argument("--json", action="store_true", dest="as_json")

    r = sub.add_parser("recipe", help="Print or write a starter Page Spec recipe.")
    r.add_argument("name")
    r.add_argument("--out", default=None)

    cat = sub.add_parser("catalog", help="List available ak-render block types.")
    cat.add_argument("--category", default=None)
    cat.add_argument("--json", action="store_true", dest="as_json")

    sc = sub.add_parser("search-catalog", help="Search ak-render block types by intent.")
    sc.add_argument("terms", nargs="+")
    sc.add_argument("--json", action="store_true", dest="as_json")

    desc = sub.add_parser("describe", help="Show contract for 1-12 ak-render block types.")
    desc.add_argument("types", nargs="+")
    desc.add_argument("--compact", action="store_true")
    desc.add_argument("--json", action="store_true", dest="as_json")

    th = sub.add_parser("themes", help="List available ak-render theme presets.")
    th.add_argument("--json", action="store_true", dest="as_json")

    doc = sub.add_parser("doctor", help="Check Node and ak-render availability.")
    doc.add_argument("--json", action="store_true", dest="as_json")

    sub.add_parser("install", help=f"Install {PACKAGE_NAME} globally via npm.")

    args = p.parse_args(argv)
    try:
        if args.cmd == "compile":
            return cmd_compile(args)
        if args.cmd == "validate":
            return cmd_validate(args)
        if args.cmd == "recipes":
            return cmd_recipes(args)
        if args.cmd == "recipe":
            return cmd_recipe(args)
        if args.cmd == "catalog":
            ak = ["catalog"]
            if args.category:
                ak.extend(["--category", args.category])
            if args.as_json:
                ak.append("--json")
            return cmd_passthrough(ak)
        if args.cmd == "search-catalog":
            ak = ["search-catalog", *args.terms]
            if args.as_json:
                ak.append("--json")
            return cmd_passthrough(ak)
        if args.cmd == "describe":
            ak = ["describe", *args.types]
            if args.compact:
                ak.append("--compact")
            if args.as_json:
                ak.append("--json")
            return cmd_passthrough(ak)
        if args.cmd == "themes":
            ak = ["themes"]
            if args.as_json:
                ak.append("--json")
            return cmd_passthrough(ak)
        if args.cmd == "doctor":
            return cmd_doctor(args)
        if args.cmd == "install":
            return cmd_install(args)
    except RuntimeError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    return 1


if __name__ == "__main__":
    sys.exit(main())
