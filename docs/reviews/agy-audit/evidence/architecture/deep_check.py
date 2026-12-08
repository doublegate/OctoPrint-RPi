#!/usr/bin/env python3
"""Deep cross-reference analyzer for Viewpoint 1:
- Direct printer/network I/O in web request handlers
- Env vars: code vs .env.example vs docs/agents/configuration.md vs README vs hassio-addon
- Routes: web/__init__.py vs static JS/HTML vs tests vs docs
- Spec constants (mqtt.stf, pppp.stf) vs code usage + magic numeric literals
- Dead code: unused Python modules/defs/classes, unused HTML templates, unused JS files/functions
- Module map with exact LOC
"""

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


def parse_stf_enums(stf_path: Path):
    """Parse enum blocks and constants from .stf file."""
    enums = {}
    cur_enum = None
    for idx, line in enumerate(stf_path.read_text(encoding="utf-8").splitlines(), 1):
        m_enum = re.match(r"^enum\s+(\w+)", line)
        if m_enum:
            cur_enum = m_enum.group(1)
            enums[cur_enum] = {}
            continue
        if re.match(r"^(?:struct|packet|block|type)\s+", line):
            cur_enum = None
            continue
        if cur_enum and line.startswith((" ", "\t")):
            stripped = line.strip()
            if not stripped or stripped.startswith("#") or stripped.startswith("@"):
                continue
            m_const = re.match(r"^(\w+)\s*=\s*(0x[0-9a-fA-F]+|\d+)", stripped)
            if m_const:
                name, val_s = m_const.group(1), m_const.group(2)
                enums[cur_enum][name] = (int(val_s, 0), idx)
    return enums


def check_web_direct_io():
    """Find every reference in web/__init__.py to cli.*, libflagship.*, requests, socket, subprocess, open_lan, mqtt_open, etc."""
    src = (WT / "web/__init__.py").read_text(encoding="utf-8")
    tree = ast.parse(src, filename="web/__init__.py")

    # Collect imported names from cli / libflagship / requests / socket / subprocess / urllib
    watched_imports = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                top = a.name.split(".")[0]
                if top in ("cli", "libflagship", "requests", "socket", "subprocess", "urllib", "paho"):
                    watched_imports[a.asname or a.name] = (a.name, node.lineno)
        elif isinstance(node, ast.ImportFrom):
            mod = node.module or ""
            top = mod.split(".")[0]
            if top in ("cli", "libflagship", "requests", "socket", "subprocess", "urllib", "paho"):
                for a in node.names:
                    watched_imports[a.asname or a.name] = (f"{mod}.{a.name}", node.lineno)

    findings = []
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            decs = [ast.unparse(d) for d in node.decorator_list]
            is_route = any(any(k in d for k in (".route(", ".get(", ".post(", ".put(", ".delete(")) for d in decs)
            hits = []
            for sub in ast.walk(node):
                if isinstance(sub, ast.Call):
                    cal = ast.unparse(sub.func)
                    # Check if call root is a watched import or interesting method
                    root = cal.split(".")[0]
                    if root in watched_imports or any(x in cal for x in (
                        "mqtt_open", "pppp_open", "httpapi", "mqttapi", "ppppapi",
                        "AnkerHTTP", "AnkerMQTT", "AnkerPPPP", "client_api", "app_api",
                        "subprocess", "socket", "requests.", "urlopen", "fetch_config",
                        "login(", "capture_camera", "open_external",
                    )):
                        hits.append((sub.lineno, cal))
            if hits:
                findings.append({
                    "func": node.name,
                    "line": node.lineno,
                    "is_route": is_route,
                    "decorators": decs,
                    "calls": hits,
                })
    return watched_imports, findings


def check_env_vars(files):
    # Extract env vars from code (Python + sh + yaml/Dockerfile)
    code_envs = defaultdict(list)
    py_prod = [f for f in files if f.endswith(".py") and not f.startswith(("tests/", "examples/", "templates/"))]
    for rel in py_prod:
        src = (WT / rel).read_text(encoding="utf-8", errors="replace")
        tree = ast.parse(src, filename=rel)
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                f = node.func
                kind = None
                if isinstance(f, ast.Attribute):
                    if isinstance(f.value, ast.Name) and f.value.id == "os" and f.attr == "getenv":
                        kind = "os.getenv"
                    elif isinstance(f.value, ast.Attribute) and f.value.attr == "environ" and f.attr in ("get", "setdefault", "pop"):
                        kind = f"os.environ.{f.attr}"
                if kind and node.args and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str):
                    default = ast.unparse(node.args[1]) if len(node.args) > 1 else None
                    code_envs[node.args[0].value].append((rel, node.lineno, kind, default))
                for kw in node.keywords:
                    if kw.arg == "envvar" and isinstance(kw.value, ast.Constant) and isinstance(kw.value.value, str):
                        code_envs[kw.value.value].append((rel, node.lineno, "click.envvar", None))
            elif isinstance(node, ast.Subscript):
                if isinstance(node.value, ast.Attribute) and node.value.attr == "environ":
                    if isinstance(node.slice, ast.Constant) and isinstance(node.slice.value, str):
                        code_envs[node.slice.value].append((rel, node.lineno, "os.environ[]", None))

    # Check shell scripts (entrypoint.sh, hassio-addon/run.sh, docker-import.sh)
    for sh in ("entrypoint.sh", "hassio-addon/run.sh", "docker-import.sh", "Dockerfile", "docker-compose.yaml", "docker-compose_offline.yaml"):
        p = WT / sh
        if p.exists():
            for idx, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1):
                for m in re.finditer(r"\b([A-Z][A-Z0-9_]{2,})\b", line):
                    name = m.group(1)
                    if any(name.startswith(pfx) for pfx in (
                        "FLASK_", "ANKERCTL_", "PRINTER_", "UPLOAD_", "TIMELAPSE_",
                        "PRINT_HISTORY_", "HA_MQTT_", "APPRISE_", "CAMERA_", "FFMPEG_",
                        "MQTT_", "PPPP_", "TZ", "DATA_DIR", "CONFIG_", "OFFLINE_",
                    )):
                        code_envs[name].append((sh, idx, "infra_file", None))

    # Parse .env.example
    env_example = set()
    for line in (WT / ".env.example").read_text(encoding="utf-8").splitlines():
        m = re.match(r"^#?\s*([A-Z][A-Z0-9_]+)\s*=", line)
        if m:
            env_example.add(m.group(1))

    # Parse docs/agents/configuration.md
    cfg_doc = set(re.findall(r"`([A-Z][A-Z0-9_]{2,})`", (WT / "docs/agents/configuration.md").read_text(encoding="utf-8")))
    readme_doc = set(re.findall(r"`([A-Z][A-Z0-9_]{2,})`", (WT / "README.md").read_text(encoding="utf-8")))

    return {
        "code_envs": {k: v for k, v in sorted(code_envs.items())},
        "env_example": sorted(env_example),
        "cfg_doc": sorted(cfg_doc),
        "readme_doc": sorted(readme_doc),
    }


def check_spec_vs_code(files):
    mqtt_enums = parse_stf_enums(WT / "specification/mqtt.stf")
    pppp_enums = parse_stf_enums(WT / "specification/pppp.stf")

    mqtt_msg_types = mqtt_enums.get("MqttMsgType", {})
    mqtt_val_to_names = defaultdict(list)
    for name, (val, line) in mqtt_msg_types.items():
        mqtt_val_to_names[val].append(name)

    p2p_cmd_types = pppp_enums.get("P2PCmdType", {})
    p2p_subcmd_types = pppp_enums.get("P2PSubCmdType", {})
    pppp_types = pppp_enums.get("Type", {})

    # Scan all prod python + static JS (excl vendor) for enum names and numeric commandType
    scan_files = [
        f for f in files
        if (f.endswith(".py") or f.endswith(".js"))
        and not f.startswith(("tests/", "examples/", "templates/", "static/vendor/"))
        and f not in ("libflagship/mqtt.py", "libflagship/pppp.py", "libflagship/amtypes.py", "static/libflagship.js")
    ]

    used_mqtt_names = defaultdict(list)
    used_p2p_cmd = defaultdict(list)
    used_p2p_subcmd = defaultdict(list)
    magic_cmd_types = []

    for rel in scan_files:
        text = (WT / rel).read_text(encoding="utf-8", errors="replace")
        for name in mqtt_msg_types:
            if name in text:
                for idx, line in enumerate(text.splitlines(), 1):
                    if re.search(rf"\b{re.escape(name)}\b", line):
                        used_mqtt_names[name].append((rel, idx))
        for name in p2p_cmd_types:
            if name in text:
                for idx, line in enumerate(text.splitlines(), 1):
                    if re.search(rf"\b{re.escape(name)}\b", line):
                        used_p2p_cmd[name].append((rel, idx))
        for name in p2p_subcmd_types:
            if name in text:
                for idx, line in enumerate(text.splitlines(), 1):
                    if re.search(rf"\b{re.escape(name)}\b", line):
                        used_p2p_subcmd[name].append((rel, idx))

        # Look for numeric commandType / ct literals (e.g. "commandType": 1000, commandType === 1003, ct == 1029, case 1004:)
        for idx, line in enumerate(text.splitlines(), 1):
            for m in re.finditer(r"""(?:["']commandType["']\s*:\s*|commandType\s*===?\s*|cmd_type\s*===?\s*|\bct\s*===?\s*|cmd_type\s+in\s*\([^)]*|\bct\s+in\s*\([^)]*)(0x[0-9a-fA-F]+|\d{3,5})""", line):
                val = int(m.group(1), 0)
                magic_cmd_types.append({
                    "file": rel,
                    "line": idx,
                    "raw": m.group(1),
                    "val": val,
                    "hex": hex(val),
                    "in_stf": mqtt_val_to_names.get(val, []),
                    "snippet": line.strip()[:120],
                })
            # Also JS switch cases inside mqtt handler (case 1000:, case 0x03e9:)
            if rel.endswith(".js"):
                for m in re.finditer(r"\bcase\s+(0x[0-9a-fA-F]+|\d{3,4})\s*:", line):
                    val = int(m.group(1), 0)
                    if 900 <= val <= 4000:
                        magic_cmd_types.append({
                            "file": rel,
                            "line": idx,
                            "raw": m.group(1),
                            "val": val,
                            "hex": hex(val),
                            "in_stf": mqtt_val_to_names.get(val, []),
                            "snippet": line.strip()[:120],
                        })

    # Also check Python AST for integer literals >= 1000 in web/service/mqtt.py and web/__init__.py
    py_magic_extra = []
    for rel in ("web/service/mqtt.py", "web/__init__.py", "cli/mqtt.py", "ankerctl.py", "web/service/homeassistant.py"):
        src = (WT / rel).read_text(encoding="utf-8")
        lines = src.splitlines()
        tree = ast.parse(src, filename=rel)
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, int) and 1000 <= node.value <= 4000:
                ln = lines[node.lineno - 1].strip()
                if any(k in ln.lower() for k in ("command", "cmd", "ct", "mqtt", "case", "type", "payload", "msg", "0x03", "0x04", "0x05", "100", "101", "102", "103", "104", "105", "106", "107", "108")):
                    if not any(k in ln.lower() for k in ("port", "1024", "1000.0", "timeout", "sleep", "ms", "width", "height", "1080", "1920", "1883", "3600", "2048", "1000)", "/ 1000", "* 1000", "*1000", "/1000")):
                        py_magic_extra.append({
                            "file": rel,
                            "line": node.lineno,
                            "val": node.value,
                            "hex": hex(node.value),
                            "in_stf": mqtt_val_to_names.get(node.value, []),
                            "snippet": ln[:120],
                        })

    unused_mqtt = sorted(set(mqtt_msg_types.keys()) - set(used_mqtt_names.keys()))
    unused_p2p_cmd = sorted(set(p2p_cmd_types.keys()) - set(used_p2p_cmd.keys()))
    unused_p2p_subcmd = sorted(set(p2p_subcmd_types.keys()) - set(used_p2p_subcmd.keys()))

    return {
        "mqtt_enum_count": len(mqtt_msg_types),
        "mqtt_used_count": len(used_mqtt_names),
        "mqtt_unused_count": len(unused_mqtt),
        "mqtt_unused_sample": unused_mqtt,
        "p2p_cmd_count": len(p2p_cmd_types),
        "p2p_cmd_used": sorted(used_p2p_cmd.keys()),
        "p2p_cmd_unused_count": len(unused_p2p_cmd),
        "p2p_subcmd_count": len(p2p_subcmd_types),
        "p2p_subcmd_used": sorted(used_p2p_subcmd.keys()),
        "p2p_subcmd_unused": unused_p2p_subcmd,
        "magic_cmd_types": magic_cmd_types,
        "py_magic_extra": py_magic_extra,
    }


def check_routes_and_templates(files):
    # Extract routes from arch_ast.json
    arch = json.loads((OUT / "arch_ast.json").read_text(encoding="utf-8"))
    routes = arch["routes"]

    # Read all static/ JS and HTML files (excl vendor) + tests + docs
    static_text = {}
    for f in files:
        if f.startswith("static/") and not f.startswith("static/vendor/") and f.endswith((".js", ".html", ".css")):
            static_text[f] = (WT / f).read_text(encoding="utf-8", errors="replace")

    all_static_blob = "\n".join(static_text.values())
    all_tests_blob = "\n".join(
        (WT / f).read_text(encoding="utf-8", errors="replace")
        for f in files if f.startswith("tests/") and f.endswith(".py")
    )
    all_prod_blob = "\n".join(
        (WT / f).read_text(encoding="utf-8", errors="replace")
        for f in files if f.endswith(".py") and not f.startswith(("tests/", "examples/", "templates/")) and f != "web/__init__.py"
    )
    web_init_text = (WT / "web/__init__.py").read_text(encoding="utf-8")

    # For each route, normalize path params <...> -> wildcard check
    route_usage = []
    for r in routes:
        path = r["path"]
        # Prefix before first <
        static_prefix = path.split("<")[0].rstrip("/") or "/"
        in_static = (static_prefix in all_static_blob) if static_prefix != "/" else True
        in_tests = (static_prefix in all_tests_blob)
        in_other_py = (static_prefix in all_prod_blob)
        route_usage.append({
            **r,
            "prefix": static_prefix,
            "in_static": in_static,
            "in_tests": in_tests,
            "in_other_py": in_other_py,
        })

    # Check HTML templates in static/
    html_files = sorted(f for f in files if f.startswith("static/") and f.endswith(".html"))
    template_refs = {}
    for hf in html_files:
        rel_name = hf[len("static/"):]
        refs = []
        if rel_name in web_init_text:
            refs.append("web/__init__.py")
        for sf, stext in static_text.items():
            if sf != hf and rel_name in stext:
                refs.append(sf)
        template_refs[hf] = refs

    # Check JS and CSS files in static/ (non-vendor)
    asset_files = sorted(f for f in files if f.startswith("static/") and not f.startswith("static/vendor/") and f.endswith((".js", ".css")))
    asset_refs = {}
    for af in asset_files:
        basename = Path(af).name
        rel_name = af[len("static/"):]
        refs = []
        for sf, stext in static_text.items():
            if sf != af and (rel_name in stext or basename in stext):
                refs.append(sf)
        if rel_name in web_init_text or basename in web_init_text:
            refs.append("web/__init__.py")
        asset_refs[af] = refs

    # Check JS fetch/WS endpoints called in static/*.js that do NOT match any Flask route
    js_endpoints = set()
    for sf, stext in static_text.items():
        if sf.endswith(".js") or sf.endswith(".html"):
            for m in re.finditer(r"""['"`](/(?:api|ws)/[a-zA-Z0-9_/${}.-]+)['"`]""", stext):
                js_endpoints.add((sf, m.group(1)))

    return {
        "route_usage": route_usage,
        "template_refs": template_refs,
        "asset_refs": asset_refs,
        "js_endpoints": sorted(js_endpoints),
    }


def check_dead_python_code(files):
    """Find top-level functions/classes in prod Python modules that have zero references anywhere in the repo (excluding tests/examples or including them)."""
    prod_py = [f for f in files if f.endswith(".py") and not f.startswith(("tests/", "examples/", "templates/"))]
    all_py_text = {f: (WT / f).read_text(encoding="utf-8", errors="replace") for f in files if f.endswith(".py")}
    all_prod_text = {f: all_py_text[f] for f in prod_py}

    unused_in_prod = []
    completely_unused = []

    for rel in prod_py:
        if rel in ("libflagship/mqtt.py", "libflagship/pppp.py", "libflagship/amtypes.py"):
            continue  # generated files handled separately
        src = all_prod_text[rel]
        tree = ast.parse(src, filename=rel)
        for node in tree.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                name = node.name
                # Skip click commands, Flask routes/hooks, dunders
                decs = [ast.unparse(d) for d in getattr(node, "decorator_list", [])]
                if any(k in " ".join(decs) for k in ("route", "before_request", "after_request", "context_processor", "errorhandler", "command", "group", "app.", "sock.", "main.")):
                    continue
                if name.startswith("__") and name.endswith("__"):
                    continue
                if name == "main":
                    continue
                # Count occurrences across all prod files
                pat = re.compile(rf"\b{re.escape(name)}\b")
                prod_hits_self = len(pat.findall(src))
                prod_hits_other = sum(len(pat.findall(t)) for f, t in all_prod_text.items() if f != rel)
                test_hits = sum(len(pat.findall(t)) for f, t in all_py_text.items() if f.startswith("tests/"))
                example_hits = sum(len(pat.findall(t)) for f, t in all_py_text.items() if f.startswith("examples/"))
                # Self count == 1 means ONLY the def/class header itself mentions it!
                if prod_hits_self <= 1 and prod_hits_other == 0:
                    entry = {
                        "file": rel,
                        "line": node.lineno,
                        "kind": "class" if isinstance(node, ast.ClassDef) else "func",
                        "name": name,
                        "test_hits": test_hits,
                        "example_hits": example_hits,
                    }
                    unused_in_prod.append(entry)
                    if test_hits == 0 and example_hits == 0:
                        completely_unused.append(entry)

    # Also check module-level usage (are any prod Python modules never imported by other prod Python files?)
    arch = json.loads((OUT / "arch_ast.json").read_text(encoding="utf-8"))
    imported_targets = set()
    for src_f, imps in arch["imports_graph"].items():
        for imp in imps:
            imported_targets.add(imp["target"])
            for n in imp.get("names", []):
                imported_targets.add(f"{imp['target']}.{n}")

    orphan_modules = []
    for rel in prod_py:
        mod = arch["modules"][rel]["module"]
        if rel in ("ankerctl.py", "cli/__init__.py", "libflagship/__init__.py", "web/__init__.py", "web/lib/__init__.py", "web/service/__init__.py", "libflagship/notifications/__init__.py"):
            continue
        # Check if mod is referenced in any import target
        used = any(t == mod or t.startswith(mod + ".") for t in imported_targets)
        if not used:
            orphan_modules.append((rel, mod))

    return {
        "orphan_modules": orphan_modules,
        "unused_in_prod": unused_in_prod,
        "completely_unused": completely_unused,
    }


def build_module_map(files):
    by_dir = defaultdict(list)
    for f in files:
        p = WT / f
        top = "(root)" if "/" not in f else f.split("/")[0]
        if f.startswith("web/lib/"):
            top = "web/lib"
        elif f.startswith("web/service/"):
            top = "web/service"
        elif f.startswith("libflagship/notifications/"):
            top = "libflagship/notifications"
        elif f.startswith("static/vendor/"):
            top = "static/vendor"
        elif f.startswith("static/tabs/"):
            top = "static/tabs"
        elif f.startswith("static/img/"):
            top = "static/img"
        size = p.stat().st_size
        try:
            data = p.read_bytes()
            loc = None if b"\x00" in data[:4096] else len(data.splitlines())
        except OSError:
            loc = None
        by_dir[top].append({"file": f, "loc": loc, "bytes": size})
    return dict(by_dir)


if __name__ == "__main__":
    files = tracked_files()
    watched_imports, web_io = check_web_direct_io()
    env_res = check_env_vars(files)
    spec_res = check_spec_vs_code(files)
    route_res = check_routes_and_templates(files)
    dead_res = check_dead_python_code(files)
    mod_map = build_module_map(files)

    full = {
        "web_watched_imports": watched_imports,
        "web_direct_io": web_io,
        "env_vars": env_res,
        "spec_vs_code": spec_res,
        "routes_and_templates": route_res,
        "dead_python": dead_res,
        "module_map": mod_map,
    }
    (OUT / "deep_check.json").write_text(json.dumps(full, indent=2), encoding="utf-8")

    print("=== WEB WATCHED IMPORTS ===")
    for k, v in sorted(watched_imports.items()):
        print(f"  {k}: {v}")
    print(f"=== WEB DIRECT IO FUNCTIONS ({len(web_io)}) ===")
    for item in web_io:
        print(f"  {item['func']}:{item['line']} route={item['is_route']} calls={item['calls']}")
    print("=== ORPHAN PROD MODULES ===")
    print(" ", dead_res["orphan_modules"])
    print(f"=== COMPLETELY UNUSED TOP-LEVEL DEFS/CLASSES ({len(dead_res['completely_unused'])}) ===")
    for d in dead_res["completely_unused"]:
        print(f"  {d['file']}:{d['line']} {d['kind']} {d['name']}")
    print(f"=== UNUSED IN PROD BUT TESTED ({len(dead_res['unused_in_prod']) - len(dead_res['completely_unused'])}) ===")
    for d in dead_res["unused_in_prod"]:
        if d["test_hits"] > 0 or d["example_hits"] > 0:
            print(f"  {d['file']}:{d['line']} {d['kind']} {d['name']} (tests={d['test_hits']}, examples={d['example_hits']})")
    print("=== TEMPLATE REFS ===")
    for k, v in route_res["template_refs"].items():
        if not v:
            print(f"  UNUSED TEMPLATE: {k}")
    print("=== ASSET REFS ===")
    for k, v in route_res["asset_refs"].items():
        if not v:
            print(f"  UNUSED ASSET: {k}")
    print("=== ROUTES NOT REFERENCED IN static/ ===")
    for r in route_res["route_usage"]:
        if not r["in_static"]:
            print(f"  {r['kind']} {r['methods']} {r['path']} ({r['func']}:{r['line']}) tests={r['in_tests']} other_py={r['in_other_py']}")
    print("=== ENV VAR DRIFT ===")
    code_set = set(env_res["code_envs"].keys())
    ex_set = set(env_res["env_example"])
    cfg_set = set(env_res["cfg_doc"])
    print("  In code, NOT in .env.example:", sorted(code_set - ex_set))
    print("  In .env.example, NOT in code:", sorted(ex_set - code_set))
    print("  In code, NOT in docs/agents/configuration.md:", sorted(code_set - cfg_set))
    print("  In docs/agents/configuration.md, NOT in code:", sorted(cfg_set - code_set))
    print("=== SPEC DRIFT SUMMARY ===")
    print(f"  MqttMsgType: {spec_res['mqtt_used_count']}/{spec_res['mqtt_enum_count']} used, {spec_res['mqtt_unused_count']} unused")
    print(f"  P2PCmdType: {len(spec_res['p2p_cmd_used'])}/{spec_res['p2p_cmd_count']} used")
    print(f"  P2PSubCmdType: {len(spec_res['p2p_subcmd_used'])}/{spec_res['p2p_subcmd_count']} used (unused: {spec_res['p2p_subcmd_unused']})")
    not_in_stf = [m for m in spec_res["magic_cmd_types"] if not m["in_stf"]]
    print(f"  Magic commandType literals found: {len(spec_res['magic_cmd_types'])} (NOT in mqtt.stf: {len(not_in_stf)})")
    for m in not_in_stf:
        print(f"    UNSPECIFIED: {m['file']}:{m['line']} {m['val']} ({m['hex']}): {m['snippet']}")
    extra_not_in_stf = [m for m in spec_res["py_magic_extra"] if not m["in_stf"]]
    print(f"  Extra py numeric literals 1000..4000 not in mqtt.stf: {len(extra_not_in_stf)}")
    for m in extra_not_in_stf[:40]:
        print(f"    EXTRA: {m['file']}:{m['line']} {m['val']} ({m['hex']}): {m['snippet']}")
