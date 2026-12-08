#!/usr/bin/env python3
"""Comprehensive AST, Ruff, Radon, JS, typing, and test-coupling analyzer for Viewpoint 5."""

from __future__ import annotations

import ast
import json
import os
import re
from collections import Counter, defaultdict
from pathlib import Path

WT = Path(
    "<scratch>/"
    "8617623e-6e32-4540-b5b4-d4b7c5aaae9d/scratchpad/agy-audit-wt"
)
SCRATCH = Path(
    "<scratch>/"
    "8617623e-6e32-4540-b5b4-d4b7c5aaae9d/scratchpad/agy-scratch/vp5"
)

GENERATED = {
    "libflagship/pppp.py",
    "libflagship/mqtt.py",
    "libflagship/amtypes.py",
}


def rel(p: str | Path) -> str:
    try:
        return str(Path(p).resolve().relative_to(WT.resolve()))
    except ValueError:
        return str(p)


def section(title: str) -> None:
    print(f"\n{'=' * 80}\n{title}\n{'=' * 80}")


def analyze_ruff() -> None:
    section("1. RUFF DANGEROUS & NOTABLE HITS")
    high_interest_codes = {
        "F821", "F811", "E722", "E721", "B006", "B023", "B008",
        "PLW1508", "PLW1510", "RUF012", "SIM115", "W605", "F841",
        "B904", "B009", "S112", "G010", "TRY201", "RUF059",
    }

    for fname in ["ruff_017_full.json", "ruff_ef_full.json", "ruff_ext_runtime_core.json"]:
        path = SCRATCH / fname
        if not path.exists():
            continue
        data = json.loads(path.read_text())
        print(f"\n--- {fname}: total={len(data)} ---")
        by_code = defaultdict(list)
        for item in data:
            rfile = rel(item["filename"])
            by_code[item["code"]].append((rfile, item["location"]["row"], item["location"]["column"], item["message"]))

        for code in sorted(high_interest_codes):
            hits = by_code.get(code, [])
            if not hits:
                continue
            print(f"\n  [{code}] ({len(hits)} hits):")
            for rfile, row, col, msg in hits[:40]:
                print(f"    {rfile}:{row}:{col} — {msg}")

        # Also summarize BLE001, S110, LOG015, E402, F401, C901 by file
        for code in ["BLE001", "S110", "LOG015", "E402", "F401", "C901", "SIM105"]:
            hits = by_code.get(code, [])
            if not hits:
                continue
            c = Counter(h[0] for h in hits)
            top = ", ".join(f"{f}({n})" for f, n in c.most_common(10))
            print(f"\n  [{code}] total={len(hits)} | top files: {top}")
            if code == "C901":
                for rfile, row, col, msg in hits:
                    print(f"    {rfile}:{row} — {msg}")


def analyze_radon() -> None:
    section("2. RADON COMPLEXITY & MAINTAINABILITY")
    cc_data = json.loads((SCRATCH / "radon_cc.json").read_text())
    mi_data = json.loads((SCRATCH / "radon_mi.json").read_text())
    raw_data = json.loads((SCRATCH / "radon_raw.json").read_text())

    blocks = []
    grade_counts_all = Counter()
    grade_counts_hw = Counter()
    for fpath, items in cc_data.items():
        rfile = rel(fpath)
        is_gen = rfile in GENERATED
        for it in items:
            if it["type"] == "class":
                # Include class methods individually; track class separately?
                # Radon returns classes AND methods (or nested methods inside class)
                pass
            rank = it["rank"]
            grade_counts_all[rank] += 1
            if not is_gen:
                grade_counts_hw[rank] += 1
            if it["type"] in ("function", "method"):
                loc = it["endline"] - it["lineno"] + 1
                fullname = f"{it['classname']}.{it['name']}" if it.get("classname") else it["name"]
                blocks.append({
                    "file": rfile,
                    "lineno": it["lineno"],
                    "endline": it["endline"],
                    "loc": loc,
                    "name": fullname,
                    "cc": it["complexity"],
                    "rank": rank,
                    "gen": is_gen,
                })

    blocks.sort(key=lambda x: (-x["cc"], -x["loc"]))
    print(f"Total blocks (all): {sum(grade_counts_all.values())} | grades: {dict(sorted(grade_counts_all.items()))}")
    print(f"Total blocks (hand-written): {sum(grade_counts_hw.values())} | grades: {dict(sorted(grade_counts_hw.items()))}")
    print("\n--- TOP 30 HIGHEST CC FUNCTIONS/METHODS ---")
    for i, b in enumerate(blocks[:30], 1):
        gen_tag = " [GEN]" if b["gen"] else ""
        print(f"{i:2d}. {b['file']}:{b['lineno']}-{b['endline']} | {b['name']} | CC={b['cc']} ({b['rank']}) | {b['loc']} LOC{gen_tag}")

    print("\n--- TOP 20 LONGEST FUNCTIONS/METHODS BY LOC ---")
    for i, b in enumerate(sorted(blocks, key=lambda x: -x["loc"])[:20], 1):
        gen_tag = " [GEN]" if b["gen"] else ""
        print(f"{i:2d}. {b['file']}:{b['lineno']}-{b['endline']} | {b['name']} | {b['loc']} LOC | CC={b['cc']} ({b['rank']}){gen_tag}")

    print("\n--- LOWEST MAINTAINABILITY INDEX FILES (sorted ascending) ---")
    mi_rows = []
    for fpath, info in mi_data.items():
        rfile = rel(fpath)
        r = raw_data.get(fpath, {})
        mi_rows.append((info["mi"], info["rank"], rfile, r.get("loc", 0), r.get("sloc", 0), r.get("lloc", 0), r.get("comments", 0)))
    mi_rows.sort()
    for mi, rank, rfile, loc, sloc, lloc, comments in mi_rows[:20]:
        print(f"  MI={mi:6.2f} ({rank}) | {rfile:45s} | LOC={loc:5d} SLOC={sloc:5d} LLOC={lloc:5d} Cmt={comments:4d}")


def analyze_web_init() -> None:
    section("3. AST CATALOG OF web/__init__.py")
    p = WT / "web/__init__.py"
    src = p.read_text(encoding="utf-8")
    tree = ast.parse(src)
    lines = src.splitlines()
    print(f"Total lines in web/__init__.py: {len(lines)}")

    routes = []
    funcs = []
    classes = []
    globals_list = []

    def deco_str(d: ast.expr) -> str:
        return ast.unparse(d)

    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            decos = [deco_str(d) for d in node.decorator_list]
            loc = node.end_lineno - node.lineno + 1
            entry = {
                "name": node.name,
                "start": node.lineno,
                "end": node.end_lineno,
                "loc": loc,
                "decos": decos,
            }
            funcs.append(entry)
            if any("route(" in d or "before_request" in d or "after_request" in d or "errorhandler" in d or "context_processor" in d for d in decos):
                routes.append(entry)
        elif isinstance(node, ast.ClassDef):
            loc = node.end_lineno - node.lineno + 1
            classes.append({
                "name": node.name,
                "start": node.lineno,
                "end": node.end_lineno,
                "loc": loc,
                "methods": [n.name for n in node.body if isinstance(n, ast.FunctionDef)],
            })
        elif isinstance(node, (ast.Assign, ast.AnnAssign)):
            targets = []
            if isinstance(node, ast.Assign):
                for t in node.targets:
                    targets.append(ast.unparse(t))
            else:
                targets.append(ast.unparse(node.target))
            globals_list.append((node.lineno, node.end_lineno, ", ".join(targets)))

    print(f"Top-level functions: {len(funcs)} (of which route/hook-decorated: {len(routes)})")
    print(f"Top-level classes: {len(classes)}")
    print(f"Top-level assignments: {len(globals_list)}")

    # Save full catalog JSON for detailed planning
    catalog = {
        "total_lines": len(lines),
        "classes": classes,
        "functions": funcs,
        "globals": globals_list,
    }
    (SCRATCH / "web_init_catalog.json").write_text(json.dumps(catalog, indent=2))

    print("\n--- TOP-LEVEL CLASSES IN web/__init__.py ---")
    for c in classes:
        print(f"  L{c['start']}-L{c['end']} ({c['loc']} LOC) class {c['name']} methods={c['methods']}")

    print("\n--- TOP-LEVEL GLOBALS/CONSTANTS IN web/__init__.py ---")
    for s, e, t in globals_list:
        print(f"  L{s}-L{e}: {t}")

    print("\n--- ALL TOP-LEVEL FUNCTIONS IN web/__init__.py ---")
    for f in funcs:
        dtxt = " | ".join(f["decos"]) if f["decos"] else "(helper)"
        print(f"  L{f['start']:4d}-L{f['end']:4d} ({f['loc']:3d} LOC) {f['name']:45s} :: {dtxt}")


def analyze_large_services() -> None:
    section("4. AST OVERVIEW OF web/service/mqtt.py, timelapse.py, video.py, history.py, filament.py")
    for relpath in [
        "web/service/mqtt.py",
        "web/service/timelapse.py",
        "web/service/video.py",
        "web/service/history.py",
        "web/service/filament.py",
        "web/camera.py",
        "web/notifications.py",
    ]:
        p = WT / relpath
        src = p.read_text(encoding="utf-8")
        tree = ast.parse(src)
        nlines = len(src.splitlines())
        print(f"\n--- {relpath} ({nlines} LOC) ---")
        for node in tree.body:
            if isinstance(node, ast.ClassDef):
                methods = [n for n in node.body if isinstance(n, ast.FunctionDef)]
                print(f"  class {node.name} L{node.lineno}-L{node.end_lineno} ({node.end_lineno - node.lineno + 1} LOC, {len(methods)} methods):")
                for m in methods:
                    mloc = m.end_lineno - m.lineno + 1
                    if mloc >= 40:
                        print(f"    def {m.name} L{m.lineno}-L{m.end_lineno} ({mloc} LOC)")
            elif isinstance(node, ast.FunctionDef):
                floc = node.end_lineno - node.lineno + 1
                if floc >= 30:
                    print(f"  def {node.name} L{node.lineno}-L{node.end_lineno} ({floc} LOC)")


def analyze_js() -> None:
    section("5. STRUCTURAL ANALYSIS OF static/ankersrv.js")
    p = WT / "static/ankersrv.js"
    lines = p.read_text(encoding="utf-8").splitlines()
    print(f"Total lines: {len(lines)}")

    # Find top-level comments / section headers, function declarations, classes, fetch calls
    section_headers = []
    func_decls = []
    class_decls = []
    fetch_lines = []
    statustext_lines = []
    global_vars = []
    max_indent = 0
    deep_lines = []

    func_re = re.compile(r"^(\s*)(async\s+)?function\s+([A-Za-z0-9_$]+)\s*\(")
    const_fn_re = re.compile(r"^(\s*)(?:const|let|var)\s+([A-Za-z0-9_$]+)\s*=\s*(?:async\s*)?(?:\([^)]*\)|[A-Za-z0-9_$]+)\s*=>")
    class_re = re.compile(r"^(\s*)class\s+([A-Za-z0-9_$]+)")
    dom_ready_re = re.compile(r"addEventListener\(['\"]DOMContentLoaded|\$\(function\s*\(|\$\(document\)\.ready")
    banner_re = re.compile(r"^\s*//\s*[-=]{4,}")

    # Brace-based rough function length tracker
    brace_depth = 0
    active_blocks = []  # (name, start_line, start_depth)
    completed_blocks = []

    for idx, line in enumerate(lines, 1):
        stripped = line.lstrip()
        indent = len(line) - len(stripped)
        if indent > max_indent and stripped:
            max_indent = indent
        if indent >= 28 and stripped and not stripped.startswith("//") and not stripped.startswith("*"):
            deep_lines.append((idx, indent, stripped[:80]))

        if banner_re.match(line):
            # Capture next line if comment
            next_l = lines[idx].strip() if idx < len(lines) else ""
            if next_l.startswith("//"):
                section_headers.append((idx, next_l))

        if "fetch(" in line:
            fetch_lines.append((idx, stripped[:110]))
        if "statusText" in line:
            statustext_lines.append((idx, stripped[:110]))
        if dom_ready_re.search(line):
            print(f"  DOM-ready block at L{idx}: {stripped[:100]}")

        m_cls = class_re.match(line)
        if m_cls:
            class_decls.append((idx, m_cls.group(2), len(m_cls.group(1))))

        m_fn = func_re.match(line)
        m_cfn = const_fn_re.match(line)
        if m_fn:
            func_decls.append((idx, m_fn.group(3), len(m_fn.group(1))))
            active_blocks.append((m_fn.group(3), idx, brace_depth))
        elif m_cfn:
            func_decls.append((idx, m_cfn.group(2), len(m_cfn.group(1))))
            active_blocks.append((m_cfn.group(2), idx, brace_depth))

        # Rough brace tracking (ignoring strings/comments imperfectly, good for estimates)
        no_str = re.sub(r"'[^']*'|\"[^\"]*\"|`[^`]*`|//.*", "", line)
        opens = no_str.count("{")
        closes = no_str.count("}")
        brace_depth += opens - closes
        while active_blocks and brace_depth <= active_blocks[-1][2] and closes > 0:
            name, start_l, _ = active_blocks.pop()
            completed_blocks.append((name, start_l, idx, idx - start_l + 1))

        if indent == 0 and re.match(r"^(const|let|var)\s+[A-Za-z0-9_$]+", line):
            global_vars.append((idx, stripped[:80]))

    print(f"Named functions/arrow-consts found: {len(func_decls)}")
    print(f"Classes found: {class_decls}")
    print(f"Top-level var/let/const declarations (indent 0): {len(global_vars)}")
    print(f"fetch() call sites: {len(fetch_lines)}")
    print(f"statusText references: {len(statustext_lines)}")
    for lno, txt in statustext_lines:
        print(f"    L{lno}: {txt}")
    print(f"Max indentation: {max_indent} spaces; lines with indent >= 28 spaces: {len(deep_lines)}")

    completed_blocks.sort(key=lambda x: -x[3])
    print("\n--- TOP 25 LARGEST JS FUNCTIONS (approx brace span) ---")
    for name, s, e, span in completed_blocks[:25]:
        print(f"  L{s:4d}-L{e:4d} ({span:4d} LOC) {name}")

    print("\n--- SECTION HEADERS IN static/ankersrv.js ---")
    for lno, hdr in section_headers[:60]:
        print(f"  L{lno:4d}: {hdr}")

    (SCRATCH / "js_functions.json").write_text(
        json.dumps({"funcs": func_decls, "blocks": completed_blocks, "fetches": fetch_lines, "statusText": statustext_lines}, indent=2)
    )


def analyze_typing() -> None:
    section("6. TYPE ANNOTATION COVERAGE (AST)")
    groups = {
        "ankerctl.py": [WT / "ankerctl.py"],
        "cli/": sorted((WT / "cli").glob("*.py")),
        "libflagship/ (hand-written)": sorted(
            p for p in (WT / "libflagship").rglob("*.py") if rel(p) not in GENERATED
        ),
        "libflagship/ (generated)": [WT / g for g in sorted(GENERATED)],
        "web/__init__.py": [WT / "web/__init__.py"],
        "web/*.py + web/lib/": sorted(
            p for p in (WT / "web").rglob("*.py")
            if p != WT / "web/__init__.py" and "service" not in p.parts
        ),
        "web/service/": sorted((WT / "web/service").glob("*.py")),
    }

    totals = Counter()
    for gname, files in groups.items():
        g = Counter()
        for f in files:
            tree = ast.parse(f.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    g["funcs"] += 1
                    has_ret = node.returns is not None
                    if has_ret:
                        g["ret_ann"] += 1
                    args = node.args
                    all_args = list(args.posonlyargs) + list(args.args) + list(args.kwonlyargs)
                    if args.vararg:
                        all_args.append(args.vararg)
                    if args.kwarg:
                        all_args.append(args.kwarg)
                    # exclude self/cls
                    non_self = [a for i, a in enumerate(all_args) if not (i == 0 and a.arg in ("self", "cls"))]
                    ann_params = sum(1 for a in non_self if a.annotation is not None)
                    g["params"] += len(non_self)
                    g["params_ann"] += ann_params
                    if len(non_self) == ann_params and (has_ret or len(non_self) > 0):
                        if has_ret and len(non_self) == ann_params:
                            g["fully_ann"] += 1
                    if has_ret or ann_params > 0:
                        g["any_ann"] += 1
        ret_pct = 100.0 * g["ret_ann"] / g["funcs"] if g["funcs"] else 0.0
        param_pct = 100.0 * g["params_ann"] / g["params"] if g["params"] else 0.0
        full_pct = 100.0 * g["fully_ann"] / g["funcs"] if g["funcs"] else 0.0
        any_pct = 100.0 * g["any_ann"] / g["funcs"] if g["funcs"] else 0.0
        print(
            f"  {gname:30s} | funcs={g['funcs']:4d} | full={g['fully_ann']:3d} ({full_pct:5.1f}%) "
            f"| ret={g['ret_ann']:3d} ({ret_pct:5.1f}%) | params={g['params_ann']:4d}/{g['params']:4d} ({param_pct:5.1f}%) "
            f"| any={any_pct:5.1f}%"
        )
        if "generated" not in gname:
            totals += g

    ret_pct = 100.0 * totals["ret_ann"] / totals["funcs"]
    param_pct = 100.0 * totals["params_ann"] / totals["params"]
    full_pct = 100.0 * totals["fully_ann"] / totals["funcs"]
    any_pct = 100.0 * totals["any_ann"] / totals["funcs"]
    print(
        f"  {'TOTAL HAND-WRITTEN CORE':30s} | funcs={totals['funcs']:4d} | full={totals['fully_ann']:3d} ({full_pct:5.1f}%) "
        f"| ret={totals['ret_ann']:3d} ({ret_pct:5.1f}%) | params={totals['params_ann']:4d}/{totals['params']:4d} ({param_pct:5.1f}%) "
        f"| any={any_pct:5.1f}%"
    )


def analyze_tests() -> None:
    section("7. TEST SUITE COUPLING TO web/__init__.py & SKIPS")
    web_private_patches = Counter()
    web_public_patches = Counter()
    all_patch_targets = []
    skip_hits = []
    patch_by_file = Counter()

    for tf in sorted((WT / "tests").glob("*.py")):
        src = tf.read_text(encoding="utf-8")
        lines = src.splitlines()
        rfile = rel(tf)
        for idx, line in enumerate(lines, 1):
            if "pytest.skip" in line or "mark.skip" in line or "skipif" in line:
                skip_hits.append((rfile, idx, line.strip()[:100]))

        # Parse monkeypatch.setattr calls
        tree = ast.parse(src)
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                func_str = ast.unparse(node.func)
                if func_str.endswith("setattr") and len(node.args) >= 2:
                    target_obj = ast.unparse(node.args[0])
                    attr_node = node.args[1]
                    if isinstance(attr_node, ast.Constant) and isinstance(attr_node.value, str):
                        attr = attr_node.value
                        if any(k in target_obj for k in ("web", "web_mod", "web_module", "app")):
                            patch_by_file[rfile] += 1
                            all_patch_targets.append((rfile, node.lineno, target_obj, attr))
                            if attr.startswith("_"):
                                web_private_patches[attr] += 1
                            else:
                                web_public_patches[attr] += 1
                elif "patch(" in func_str or func_str.endswith(".patch"):
                    if node.args and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str):
                        val = node.args[0].value
                        if val.startswith("web."):
                            patch_by_file[rfile] += 1
                            attr = val.split(".", 1)[1]
                            all_patch_targets.append((rfile, node.lineno, "mock.patch", val))
                            if attr.startswith("_"):
                                web_private_patches[attr] += 1
                            else:
                                web_public_patches[attr] += 1

    print(f"Total monkeypatch/patch calls touching web/app: {len(all_patch_targets)}")
    print(f"  Private (_*) symbols patched: {sum(web_private_patches.values())} calls across {len(web_private_patches)} unique symbols")
    print(f"  Public symbols patched:       {sum(web_public_patches.values())} calls across {len(web_public_patches)} unique symbols")
    print("\n--- TOP PATCHED PRIVATE SYMBOLS IN web/__init__.py ---")
    for sym, cnt in web_private_patches.most_common(35):
        print(f"  {sym:45s}: {cnt}")
    print("\n--- TOP PATCHED PUBLIC SYMBOLS IN web/__init__.py ---")
    for sym, cnt in web_public_patches.most_common(25):
        print(f"  {sym:45s}: {cnt}")
    print("\n--- PATCHES TO web BY TEST FILE ---")
    for f, cnt in patch_by_file.most_common(20):
        print(f"  {f:50s}: {cnt}")
    print("\n--- SKIP CALLS/DECORATORS IN tests/ ---")
    for f, lno, txt in skip_hits:
        print(f"  {f}:{lno} — {txt}")


def analyze_language_inconsistency() -> None:
    section("8. GERMAN vs ENGLISH LANGUAGE/LOCALE INCONSISTENCY SCAN")
    # Common distinctive German words/umlauts that wouldn't appear in normal English code
    de_pattern = re.compile(
        r"\b(Drucker|Einstellungen|nicht|wird|für|über|keine|Fehler|Verzeichnis|Dateien|"
        r"Aufnahme|Benachrichtigung|Fortschritt|Licht|Kamera|Geschwindigkeit|Verbindung|"
        r"Neustart|Speichern|Pflicht|Empfohlen|Schreiboperationen|Standardmäßig|ungültig|"
        r"Temperatur|Grafik|Prüfung|warten|Sekunden|Einträge|Löschen|Erfordert|Hinweis|"
        r"Achtung|Beispiel|Befund|Umfang|Datum|Aufwand|Kosmetik|Korrektheit)\b|[äöüÄÖÜß]",
        re.IGNORECASE,
    )
    hits_by_file = defaultdict(list)
    scan_paths = [
        WT / ".env.example",
        WT / "CODE_REVIEW_REPORT.md",
        WT / "IMPLEMENTATION_PLAN.md",
        WT / "PROGRESS.md",
        WT / "README.md",
        WT / "CHANGELOG.md",
    ]
    for d in ["web", "cli", "libflagship", "static", "documentation", "docs"]:
        dp = WT / d
        if dp.exists():
            for f in dp.rglob("*"):
                if f.is_file() and f.suffix in (".py", ".js", ".html", ".css", ".md", ".yaml", ".yml"):
                    scan_paths.append(f)

    for f in scan_paths:
        if not f.exists():
            continue
        try:
            text = f.read_text(encoding="utf-8")
        except Exception:
            continue
        rfile = rel(f)
        for idx, line in enumerate(text.splitlines(), 1):
            # Ignore degree symbol / vendor libs if any
            if "static/vendor" in rfile or "static/lib" in rfile or "chart" in rfile.lower():
                continue
            m = de_pattern.search(line)
            if m:
                # Filter false positives like "naïve" or "café" (none match äöüß) or author names
                hits_by_file[rfile].append((idx, m.group(0), line.strip()[:110]))

    for rfile, hits in sorted(hits_by_file.items(), key=lambda kv: -len(kv[1])):
        print(f"  {rfile:50s}: {len(hits):4d} lines")
        for idx, tok, snippet in hits[:5]:
            print(f"      L{idx} ({tok}): {snippet}")


if __name__ == "__main__":
    analyze_ruff()
    analyze_radon()
    analyze_web_init()
    analyze_large_services()
    analyze_js()
    analyze_typing()
    analyze_tests()
    analyze_language_inconsistency()
