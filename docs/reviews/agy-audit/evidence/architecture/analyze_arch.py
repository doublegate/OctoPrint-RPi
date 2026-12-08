#!/usr/bin/env python3
"""Comprehensive AST and cross-reference architecture analyzer for ankerctl (Viewpoint 1)."""

import ast
import json
import os
import re
import subprocess
from collections import defaultdict
from pathlib import Path

WT = Path("<scratch>/agy-audit-wt")
OUT = Path("<scratch>/agy-scratch/vp1")


def git_tracked_files():
    res = subprocess.run(["git", "-C", str(WT), "ls-files"], capture_output=True, text=True, check=True)
    return [line.strip() for line in res.stdout.splitlines() if line.strip()]


def count_lines(path: Path):
    try:
        data = path.read_bytes()
        if b"\x00" in data[:4096]:
            return None  # binary
        return len(data.splitlines())
    except OSError:
        return None


def module_name_for(rel: str):
    if not rel.endswith(".py"):
        return None
    p = rel[:-3]
    if p.endswith("/__init__"):
        p = p[:-9]
    return p.replace("/", ".")


def top_package(mod: str):
    return mod.split(".")[0]


def analyze_python_files(tracked):
    py_files = [f for f in tracked if f.endswith(".py")]
    prod_py = [f for f in py_files if not f.startswith(("tests/", "examples/", "templates/"))]

    modules = {}
    imports_graph = defaultdict(list)  # src_mod -> list of dict(target, line, scope, is_relative)
    env_vars = defaultdict(list)  # env_name -> list of (file, line, context)
    routes = []  # list of (file, line, path, methods, func_name, kind)
    cmd_type_literals = []  # numeric commandType in dict literals or comparisons
    mqtt_msg_type_uses = defaultdict(list)
    pppp_subcmd_uses = defaultdict(list)
    web_direct_libflagship_io = []

    for rel in py_files:
        path = WT / rel
        src = path.read_text(encoding="utf-8", errors="replace")
        loc = len(src.splitlines())
        mod = module_name_for(rel)
        try:
            tree = ast.parse(src, filename=rel)
        except SyntaxError as e:
            modules[rel] = {"loc": loc, "syntax_error": str(e)}
            continue

        classes = []
        funcs = []
        for node in tree.body:
            if isinstance(node, ast.ClassDef):
                classes.append((node.name, node.lineno))
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                funcs.append((node.name, node.lineno))

        modules[rel] = {
            "module": mod,
            "loc": loc,
            "classes": classes,
            "functions": funcs,
            "size_bytes": path.stat().st_size,
        }

        # Walk with scope tracking for imports
        def walk_imports(node, scope="top"):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                new_scope = f"{scope}.{node.name}" if scope != "top" else f"func:{node.name}"
                for child in ast.iter_child_nodes(node):
                    walk_imports(child, new_scope)
                return
            elif isinstance(node, ast.ClassDef):
                new_scope = f"{scope}.{node.name}" if scope != "top" else f"class:{node.name}"
                for child in ast.iter_child_nodes(node):
                    walk_imports(child, new_scope)
                return
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    imports_graph[rel].append({
                        "target": alias.name,
                        "line": node.lineno,
                        "scope": scope,
                        "relative": False,
                    })
            elif isinstance(node, ast.ImportFrom):
                base = node.module or ""
                if node.level > 0:
                    parts = mod.split(".")
                    if not rel.endswith("__init__.py"):
                        parts = parts[:-1]
                    prefix = ".".join(parts[: max(0, len(parts) - (node.level - 1))])
                    full = f"{prefix}.{base}" if (prefix and base) else (prefix or base)
                else:
                    full = base
                imports_graph[rel].append({
                    "target": full,
                    "names": [a.name for a in node.names],
                    "line": node.lineno,
                    "scope": scope,
                    "relative": node.level > 0,
                })
            for child in ast.iter_child_nodes(node):
                walk_imports(child, scope)

        walk_imports(tree)

        # Env vars extraction
        for node in ast.walk(tree):
            # os.getenv("X") / os.environ.get("X") / os.environ["X"] / envvar="X"
            if isinstance(node, ast.Call):
                func = node.func
                fname = None
                if isinstance(func, ast.Attribute):
                    if isinstance(func.value, ast.Name) and func.value.id == "os" and func.attr == "getenv":
                        fname = "os.getenv"
                    elif isinstance(func.value, ast.Attribute) and func.value.attr == "environ" and func.attr in ("get", "setdefault", "pop"):
                        fname = f"os.environ.{func.attr}"
                if fname and node.args and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str):
                    env_vars[node.args[0].value].append((rel, node.lineno, fname))
                # click.option(..., envvar="...")
                for kw in node.keywords:
                    if kw.arg == "envvar" and isinstance(kw.value, ast.Constant) and isinstance(kw.value.value, str):
                        env_vars[kw.value.value].append((rel, node.lineno, "click.envvar"))
            elif isinstance(node, ast.Subscript):
                if isinstance(node.value, ast.Attribute) and node.value.attr == "environ":
                    sl = node.slice
                    if isinstance(sl, ast.Constant) and isinstance(sl.value, str):
                        env_vars[sl.value].append((rel, node.lineno, "os.environ[]"))

        # Flask/WS routes extraction (in web/)
        if rel.startswith("web/"):
            for node in ast.walk(tree):
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    for dec in node.decorator_list:
                        if isinstance(dec, ast.Call) and isinstance(dec.func, ast.Attribute):
                            dname = dec.func.attr
                            if dname in ("route", "get", "post", "put", "delete", "patch"):
                                path_arg = dec.args[0].value if (dec.args and isinstance(dec.args[0], ast.Constant)) else "<dynamic>"
                                methods = [dname.upper()] if dname != "route" else ["GET"]
                                for kw in dec.keywords:
                                    if kw.arg == "methods" and isinstance(kw.value, (ast.List, ast.Tuple)):
                                        methods = [e.value for e in kw.value.elts if isinstance(e, ast.Constant)]
                                kind = "ws" if (isinstance(dec.func.value, ast.Name) and dec.func.value.id == "sock") else "http"
                                routes.append({
                                    "file": rel,
                                    "line": node.lineno,
                                    "path": path_arg,
                                    "methods": methods,
                                    "func": node.name,
                                    "kind": kind,
                                })

        # commandType literal extraction and MqttMsgType/P2PSubCmdType references
        for node in ast.walk(tree):
            if isinstance(node, ast.Dict):
                for k, v in zip(node.keys, node.values):
                    if isinstance(k, ast.Constant) and k.value in ("commandType", "cmdType"):
                        if isinstance(v, ast.Constant) and isinstance(v.value, int):
                            cmd_type_literals.append((rel, node.lineno, k.value, v.value, hex(v.value)))
            elif isinstance(node, ast.Compare):
                # check commandType == 1029 etc.
                left_s = ast.unparse(node.left)
                if "commandType" in left_s or "cmd_type" in left_s or "cmd" in left_s.lower():
                    for comp in node.comparators:
                        if isinstance(comp, ast.Constant) and isinstance(comp.value, int) and comp.value >= 100:
                            cmd_type_literals.append((rel, node.lineno, "compare", comp.value, hex(comp.value)))
                        elif isinstance(comp, (ast.Tuple, ast.Set, ast.List)):
                            for elt in comp.elts:
                                if isinstance(elt, ast.Constant) and isinstance(elt.value, int) and elt.value >= 100:
                                    cmd_type_literals.append((rel, node.lineno, "compare_in", elt.value, hex(elt.value)))
            elif isinstance(node, ast.Attribute):
                if isinstance(node.value, ast.Name):
                    if node.value.id == "MqttMsgType":
                        mqtt_msg_type_uses[node.attr].append((rel, node.lineno))
                    elif node.value.id in ("P2PSubCmdType", "P2PCmdType", "Type"):
                        pppp_subcmd_uses[f"{node.value.id}.{node.attr}"].append((rel, node.lineno))

    # Build internal-only import graph for prod modules
    internal_pkgs = {"ankerctl", "cli", "libflagship", "web"}
    layer_violations = []
    lazy_imports = []
    prod_edges = defaultdict(set)

    for rel in prod_py:
        src_mod = module_name_for(rel)
        src_pkg = top_package(src_mod)
        for imp in imports_graph[rel]:
            tgt = imp["target"]
            tgt_pkg = top_package(tgt) if tgt else ""
            if tgt_pkg in internal_pkgs:
                prod_edges[src_mod].add(tgt)
                if imp["scope"] != "top":
                    lazy_imports.append({"file": rel, **imp})
                # Check strict layering:
                # 1. libflagship -> cli or web or ankerctl
                if src_pkg == "libflagship" and tgt_pkg in ("cli", "web", "ankerctl"):
                    layer_violations.append({"rule": "libflagship->upper", "file": rel, **imp})
                # 2. cli -> web or ankerctl
                if src_pkg == "cli" and tgt_pkg in ("web", "ankerctl"):
                    layer_violations.append({"rule": "cli->upper", "file": rel, **imp})
                # 3. web -> ankerctl
                if src_pkg == "web" and tgt_pkg == "ankerctl":
                    layer_violations.append({"rule": "web->ankerctl", "file": rel, **imp})

    # Detect cycles in prod_edges (resolve module prefix to actual prod module)
    prod_mods = {module_name_for(r) for r in prod_py}
    resolved_edges = defaultdict(set)
    for src_mod, tgts in prod_edges.items():
        for t in tgts:
            # match longest existing prod_mod
            cur = t
            while cur and cur not in prod_mods:
                if "." in cur:
                    cur = cur.rsplit(".", 1)[0]
                else:
                    cur = ""
            if cur and cur != src_mod:
                resolved_edges[src_mod].add(cur)

    # Simple DFS cycle finder
    cycles = []
    def find_cycles():
        visited = set()
        stack = []
        in_stack = set()

        def dfs(u):
            visited.add(u)
            stack.append(u)
            in_stack.add(u)
            for v in sorted(resolved_edges.get(u, [])):
                if v in in_stack:
                    idx = stack.index(v)
                    cyc = stack[idx:] + [v]
                    cycles.append(cyc)
                elif v not in visited:
                    dfs(v)
            stack.pop()
            in_stack.remove(u)

        for m in sorted(prod_mods):
            if m not in visited:
                dfs(m)

    find_cycles()

    # Check web/__init__.py direct imports/usage of libflagship protocol clients or direct I/O
    web_init_src = (WT / "web/__init__.py").read_text(encoding="utf-8")
    web_init_tree = ast.parse(web_init_src, filename="web/__init__.py")
    web_init_direct_io = []
    for node in web_init_tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            is_route = any(
                isinstance(d, ast.Call) and isinstance(d.func, ast.Attribute) and d.func.attr in ("route", "get", "post", "put", "delete")
                for d in node.decorator_list
            )
            calls = []
            for sub in ast.walk(node):
                if isinstance(sub, ast.Call):
                    seg = ast.unparse(sub.func)
                    if any(tok in seg for tok in (
                        "AnkerHTTP", "AnkerMQTT", "AnkerPPPP", "AnkerPPPPApi", "httpapi",
                        "mqttapi", "ppppapi", "requests.", "socket.", "subprocess.",
                        "open_lan", "send_xzyh", "upload_file", "FileUploadInfo",
                    )):
                        calls.append((sub.lineno, seg))
            if calls:
                web_init_direct_io.append({
                    "func": node.name,
                    "line": node.lineno,
                    "is_route": is_route,
                    "calls": calls,
                })

    result = {
        "modules": modules,
        "imports_graph": {k: v for k, v in imports_graph.items() if not k.startswith(("tests/", "examples/", "templates/"))},
        "resolved_edges": {k: sorted(v) for k, v in resolved_edges.items()},
        "layer_violations": layer_violations,
        "lazy_imports": lazy_imports,
        "cycles": cycles,
        "env_vars": {k: v for k, v in sorted(env_vars.items())},
        "routes": routes,
        "cmd_type_literals": cmd_type_literals,
        "mqtt_msg_type_uses": {k: v for k, v in sorted(mqtt_msg_type_uses.items())},
        "pppp_subcmd_uses": {k: v for k, v in sorted(pppp_subcmd_uses.items())},
        "web_init_direct_io": web_init_direct_io,
    }
    (OUT / "arch_ast.json").write_text(json.dumps(result, indent=2), encoding="utf-8")

    print(f"Total tracked Python files: {len(py_files)} (prod: {len(prod_py)})")
    print(f"Layer violations: {len(layer_violations)}")
    for v in layer_violations:
        print("  VIOLATION:", v)
    print(f"Cycles found: {len(cycles)}")
    for c in cycles:
        print("  CYCLE:", " -> ".join(c))
    print(f"Lazy/inside-function internal imports: {len(lazy_imports)}")
    for li in lazy_imports:
        print(f"  LAZY: {li['file']}:{li['line']} ({li['scope']}) -> {li['target']} {li.get('names', '')}")
    print(f"Routes found in web/: {len(routes)}")
    print(f"Unique env vars found in Python: {len(env_vars)}")
    print(f"web/__init__.py functions with direct protocol/network/subprocess calls: {len(web_init_direct_io)}")
    for item in web_init_direct_io:
        print(f"  {item['func']}:{item['line']} (route={item['is_route']}): {item['calls']}")


if __name__ == "__main__":
    tracked = git_tracked_files()
    analyze_python_files(tracked)
