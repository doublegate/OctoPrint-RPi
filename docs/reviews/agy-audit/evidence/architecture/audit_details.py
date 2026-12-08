#!/usr/bin/env python3
"""Detailed verification script for env vars, CLI commands, JS dead code, route matching, and module map."""

import ast
import json
import re
import subprocess
from collections import defaultdict
from pathlib import Path

WT = Path("<scratch>/agy-audit-wt")
OUT = Path("<scratch>/agy-scratch/vp1")


def tracked_files():
    res = subprocess.run(["git", "-C", str(WT), "ls-files"], capture_output=True, text=True, check=True)
    return [l.strip() for l in res.stdout.splitlines() if l.strip()]


def audit_env_vars_exact(files):
    """Find EVERY env var read anywhere in prod Python code (including helper calls like _env_int/_env_bool/_env_float/_get_env)."""
    prod_py = [f for f in files if f.endswith(".py") and not f.startswith(("tests/", "examples/", "templates/"))]
    env_uses = defaultdict(list)

    env_helper_names = {
        "getenv", "get", "setdefault", "pop",
        "_env_int", "_env_bool", "_env_float", "_env_str",
        "env_int", "env_bool", "env_float", "env_str",
        "_get_env", "_get_env_bool", "_get_env_int", "_get_env_float",
        "_parse_env_bool", "_parse_env_int", "_env_float_default", "_env_int_default",
        "_read_env_bool", "_read_env_int", "_read_env_float",
    }

    # First discover ALL helper function names in prod_py that call os.getenv or os.environ
    discovered_helpers = set()
    for rel in prod_py:
        src = (WT / rel).read_text(encoding="utf-8", errors="replace")
        tree = ast.parse(src, filename=rel)
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef):
                seg = ast.unparse(node)
                if "os.getenv" in seg or "os.environ" in seg:
                    # Check if first param looks like env var name
                    if node.args.args and any(k in node.args.args[0].arg.lower() for k in ("name", "key", "var", "env")):
                        discovered_helpers.add(node.name)

    all_helpers = env_helper_names | discovered_helpers
    print("Discovered env helpers:", sorted(discovered_helpers))

    for rel in prod_py:
        src = (WT / rel).read_text(encoding="utf-8", errors="replace")
        tree = ast.parse(src, filename=rel)
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                f = node.func
                fname = None
                if isinstance(f, ast.Attribute):
                    if isinstance(f.value, ast.Name) and f.value.id == "os" and f.attr == "getenv":
                        fname = "os.getenv"
                    elif isinstance(f.value, ast.Attribute) and f.value.attr == "environ" and f.attr in ("get", "setdefault", "pop"):
                        fname = f"os.environ.{f.attr}"
                    elif f.attr in discovered_helpers:
                        fname = f"helper:{f.attr}"
                elif isinstance(f, ast.Name) and f.id in all_helpers:
                    fname = f"helper:{f.id}"

                if fname and node.args:
                    for arg in node.args[:2]:
                        if isinstance(arg, ast.Constant) and isinstance(arg.value, str) and re.match(r"^[A-Z][A-Z0-9_]{2,}$", arg.value):
                            env_uses[arg.value].append((rel, node.lineno, fname))
                            break
                        elif isinstance(arg, (ast.Tuple, ast.List)):
                            for e in arg.elts:
                                if isinstance(e, ast.Constant) and isinstance(e.value, str) and re.match(r"^[A-Z][A-Z0-9_]{2,}$", e.value):
                                    env_uses[e.value].append((rel, node.lineno, fname))
                for kw in node.keywords:
                    if kw.arg == "envvar" and isinstance(kw.value, ast.Constant) and isinstance(kw.value.value, str):
                        env_uses[kw.value.value].append((rel, node.lineno, "click.envvar"))
            elif isinstance(node, ast.Subscript):
                if isinstance(node.value, ast.Attribute) and node.value.attr == "environ":
                    if isinstance(node.slice, ast.Constant) and isinstance(node.slice.value, str):
                        env_uses[node.slice.value].append((rel, node.lineno, "os.environ[]"))
            elif isinstance(node, ast.Compare):
                # "VAR" in os.environ
                if any(isinstance(c, ast.Attribute) and c.attr == "environ" for c in node.comparators):
                    if isinstance(node.left, ast.Constant) and isinstance(node.left.value, str):
                        env_uses[node.left.value].append((rel, node.lineno, "in os.environ"))

    # Also check string literals matching known env prefixes in cli/model.py, web/config.py, web/notifications.py, web/timelapse_settings.py
    prefixes = ("FLASK_", "ANKERCTL_", "PRINTER_", "UPLOAD_", "TIMELAPSE_", "PRINT_HISTORY_", "HA_", "APPRISE_", "FILAMENT_", "CAMERA_", "FFMPEG_")
    for rel in prod_py:
        src = (WT / rel).read_text(encoding="utf-8", errors="replace")
        for idx, line in enumerate(src.splitlines(), 1):
            for m in re.finditer(r"""["']([A-Z][A-Z0-9_]{3,})["']""", line):
                val = m.group(1)
                if val.startswith(prefixes) and val not in env_uses:
                    env_uses[val].append((rel, idx, "string_literal"))

    # Parse .env.example
    env_example = {}
    for idx, line in enumerate((WT / ".env.example").read_text(encoding="utf-8").splitlines(), 1):
        m = re.match(r"^#?\s*([A-Z][A-Z0-9_]+)\s*=(.*)", line)
        if m:
            env_example[m.group(1)] = (idx, m.group(2).strip())

    # Parse docs/agents/configuration.md (code block lines!)
    cfg_doc = set()
    in_code = False
    for line in (WT / "docs/agents/configuration.md").read_text(encoding="utf-8").splitlines():
        if line.startswith("```"):
            in_code = not in_code
            continue
        if in_code:
            m = re.match(r"^([A-Z][A-Z0-9_]+)", line.strip())
            if m:
                cfg_doc.add(m.group(1))
            for m2 in re.finditer(r"\b([A-Z][A-Z0-9_]{3,})\b", line):
                if m2.group(1).startswith(prefixes):
                    cfg_doc.add(m2.group(1))
        else:
            for m2 in re.finditer(r"`([A-Z][A-Z0-9_]{3,})`", line):
                if m2.group(1).startswith(prefixes):
                    cfg_doc.add(m2.group(1))

    # Parse README.md
    readme_doc = set()
    for m in re.finditer(r"`([A-Z][A-Z0-9_]{3,})`", (WT / "README.md").read_text(encoding="utf-8")):
        if m.group(1).startswith(prefixes):
            readme_doc.add(m.group(1))

    # Filter out non-ankerctl OS env vars
    os_builtins = {"LOCALAPPDATA", "APPDATA", "HOME", "USERPROFILE", "PATH", "XDG_CONFIG_HOME", "PYTHONPATH", "TZ"}
    app_code_envs = {k: v for k, v in env_uses.items() if k not in os_builtins}

    return {
        "code_envs": app_code_envs,
        "env_example": env_example,
        "cfg_doc": sorted(cfg_doc),
        "readme_doc": sorted(readme_doc),
    }


def audit_cli_commands():
    """Extract all Click groups, commands, and options from ankerctl.py."""
    src = (WT / "ankerctl.py").read_text(encoding="utf-8")
    tree = ast.parse(src, filename="ankerctl.py")
    cmds = []
    for node in tree.body:
        if isinstance(node, ast.FunctionDef):
            decs = [ast.unparse(d) for d in node.decorator_list]
            if any(".group(" in d or ".command(" in d for d in decs):
                cmds.append({
                    "func": node.name,
                    "line": node.lineno,
                    "decorators": decs,
                })
    return cmds


def audit_js_dead_code(files):
    """Scan static/ankersrv.js and other non-vendor JS for unused top-level functions and unmatched API calls."""
    js_files = [f for f in files if f.startswith("static/") and not f.startswith("static/vendor/") and f.endswith(".js")]
    html_files = [f for f in files if f.startswith("static/") and f.endswith(".html")]
    all_front = "\n".join((WT / f).read_text(encoding="utf-8", errors="replace") for f in js_files + html_files if f != "static/libflagship.js")

    dead_js_funcs = []
    for jf in js_files:
        if jf == "static/libflagship.js":
            continue
        text = (WT / jf).read_text(encoding="utf-8", errors="replace")
        for idx, line in enumerate(text.splitlines(), 1):
            m = re.match(r"^\s*(?:async\s+)?function\s+([A-Za-z_$][A-Za-z0-9_$]*)\s*\(", line)
            if m:
                fname = m.group(1)
                hits = len(re.findall(rf"\b{re.escape(fname)}\b", all_front))
                if hits <= 1:
                    dead_js_funcs.append((jf, idx, fname))

    # Match JS /api/... and /ws/... URLs against Flask routes
    arch = json.loads((OUT / "arch_ast.json").read_text(encoding="utf-8"))
    route_patterns = []
    for r in arch["routes"]:
        # Convert /api/history/<int:id>/reprint -> regex
        pat = re.sub(r"<[^>]+>", r"[^/]+", r["path"])
        route_patterns.append((r["path"], re.compile(rf"^{pat}$")))

    unmatched_js_urls = []
    for f in js_files + html_files:
        if f == "static/libflagship.js":
            continue
        text = (WT / f).read_text(encoding="utf-8", errors="replace")
        for idx, line in enumerate(text.splitlines(), 1):
            for m in re.finditer(r"""['"`](/(?:api|ws)/[^'"`\s?]+)['"`]""", line):
                raw_url = m.group(1)
                # Replace ${...} with placeholder
                norm = re.sub(r"\$\{[^}]+\}", "PLACEHOLDER", raw_url)
                if norm.endswith("/"):
                    # prefix concatenation like `/api/filaments/${id}` or "/api/history/" + id
                    matched = any(r["path"].startswith(norm) for r in arch["routes"])
                else:
                    matched = any(rx.match(norm) for _, rx in route_patterns)
                if not matched:
                    unmatched_js_urls.append((f, idx, raw_url, line.strip()[:120]))

    return {"dead_js_funcs": dead_js_funcs, "unmatched_js_urls": unmatched_js_urls}


def check_protected_get_paths():
    """Verify every GET route vs _PROTECTED_GET_PATHS and prefix checks in web/__init__.py."""
    src = (WT / "web/__init__.py").read_text(encoding="utf-8")
    tree = ast.parse(src, filename="web/__init__.py")
    protected_set = set()
    for node in tree.body:
        if isinstance(node, ast.Assign):
            for t in node.targets:
                if isinstance(t, ast.Name) and t.id == "_PROTECTED_GET_PATHS":
                    if isinstance(node.value, (ast.Set, ast.List, ast.Tuple)):
                        for e in node.value.elts:
                            if isinstance(e, ast.Constant):
                                protected_set.add(e.value)
    return sorted(protected_set)


if __name__ == "__main__":
    files = tracked_files()
    env_audit = audit_env_vars_exact(files)
    cli_cmds = audit_cli_commands()
    js_audit = audit_js_dead_code(files)
    prot_gets = check_protected_get_paths()

    out = {
        "env_audit": {
            "code_envs": env_audit["code_envs"],
            "env_example": env_audit["env_example"],
            "cfg_doc": env_audit["cfg_doc"],
            "readme_doc": env_audit["readme_doc"],
        },
        "cli_cmds": cli_cmds,
        "js_audit": js_audit,
        "protected_get_paths": prot_gets,
    }
    (OUT / "audit_details.json").write_text(json.dumps(out, indent=2), encoding="utf-8")

    code_set = set(env_audit["code_envs"].keys())
    ex_set = set(env_audit["env_example"].keys())
    cfg_set = set(env_audit["cfg_doc"])

    print(f"\n=== EXACT ENV AUDIT (code={len(code_set)}, .env.example={len(ex_set)}, config.md={len(cfg_set)}) ===")
    print("In CODE, NOT in .env.example:")
    for k in sorted(code_set - ex_set):
        print(f"  {k}: {env_audit['code_envs'][k]}")
    print("In .env.example, NOT in CODE:")
    for k in sorted(ex_set - code_set):
        print(f"  {k}: line {env_audit['env_example'][k]}")
    print("In CODE, NOT in docs/agents/configuration.md:")
    for k in sorted(code_set - cfg_set):
        print(f"  {k}: {env_audit['code_envs'][k]}")
    print("In docs/agents/configuration.md, NOT in CODE:")
    for k in sorted(cfg_set - code_set):
        print(f"  {k}")

    print(f"\n=== CLI COMMANDS ({len(cli_cmds)}) ===")
    for c in cli_cmds:
        print(f"  L{c['line']} {c['func']}: {c['decorators']}")

    print(f"\n=== DEAD JS TOP-LEVEL FUNCTIONS ({len(js_audit['dead_js_funcs'])}) ===")
    for item in js_audit["dead_js_funcs"]:
        print(" ", item)

    print(f"\n=== UNMATCHED JS API/WS URLS ({len(js_audit['unmatched_js_urls'])}) ===")
    for item in js_audit["unmatched_js_urls"]:
        print(" ", item)

    print(f"\n=== _PROTECTED_GET_PATHS ({len(prot_gets)}) ===")
    print(" ", prot_gets)
