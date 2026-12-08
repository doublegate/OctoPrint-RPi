#!/usr/bin/env python3
"""Deep duplication, env-parsing, web/__init__.py complete AST map, and test-coupling analyzer."""

from __future__ import annotations

import ast
import json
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


def rel(p: Path) -> str:
    return str(p.resolve().relative_to(WT.resolve()))


def section(title: str) -> None:
    print(f"\n{'=' * 80}\n{title}\n{'=' * 80}")


def audit_ffmpeg_duplication() -> None:
    section("1. FFMPEG RESOLUTION & SUBPROCESS CALL SITES")
    for p in sorted(WT.rglob("*.py")):
        r = rel(p)
        if r.startswith(("tests/", "examples/", "transwarp/")):
            continue
        for idx, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1):
            if "ffmpeg" in line.lower() or "subprocess." in line:
                print(f"  {r}:{idx}: {line.strip()[:120]}")


def audit_env_parsing() -> None:
    section("2. ENV VAR PARSING PATTERNS (BOOL / INT / FLOAT)")
    bool_variants = defaultdict(list)
    for p in sorted(WT.rglob("*.py")):
        r = rel(p)
        if r.startswith(("tests/", "examples/", "transwarp/")):
            continue
        lines = p.read_text(encoding="utf-8").splitlines()
        for idx, line in enumerate(lines, 1):
            if "os.getenv" in line or "os.environ" in line:
                s = line.strip()
                if any(tok in s for tok in (".lower()", "bool(", "in (", "== \"true\"", "== 'true'", "1\", \"yes\"", "env_bool")):
                    # classify pattern
                    if '== "true"' in s or "== 'true'" in s:
                        kind = '== "true" (strict)'
                    elif '"on"' in s or "'on'" in s:
                        kind = 'in ("1","true","yes","on")'
                    elif '"yes"' in s or "'yes'" in s:
                        kind = 'in ("true","1","yes")'
                    elif '"1"' in s or "'1'" in s:
                        kind = 'in ("1",...)'
                    else:
                        kind = "other-bool"
                    bool_variants[kind].append(f"{r}:{idx}: {s[:110]}")
    for kind, hits in sorted(bool_variants.items()):
        print(f"\n  Pattern [{kind}] ({len(hits)} sites):")
        for h in hits:
            print(f"    {h}")


def audit_route_boilerplate() -> None:
    section("3. ROUTE BOILERPLATE COUNTS IN web/__init__.py")
    src = (WT / "web/__init__.py").read_text(encoding="utf-8")
    tree = ast.parse(src)
    lines = src.splitlines()

    patterns = {
        "_requested_printer_index()": r"_requested_printer_index\(",
        "borrow_mqtt(...)": r"with\s+borrow_mqtt\(",
        "borrow_pppp(...)": r"with\s+borrow_pppp\(",
        "borrow_videoqueue(...)": r"with\s+borrow_videoqueue\(",
        "Service unavailable 503": r'"Service unavailable".*503|503.*"Service unavailable"',
        "request.get_json(silent=True)": r"request\.get_json\(silent=True\)",
        "jsonify({error...})": r'jsonify\(\s*\{\s*"error"',
        'return {"error": ...}': r'return\s+\{\s*"error"',
        "getattr(..., is_printing)": r'is_printing',
        "os.getenv(...)": r"os\.getenv\(",
        "except Exception": r"except\s+Exception",
    }
    for name, pat in patterns.items():
        cnt = len(re.findall(pat, src))
        print(f"  {name:35s}: {cnt:3d}")

    # Collect ALL routes including nested (e.g. inside `if ANKERCTL_DEV_MODE:`)
    all_routes = []
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef):
            for d in node.decorator_list:
                ds = ast.unparse(d)
                if any(ds.startswith(p) for p in ("app.get(", "app.post(", "app.put(", "app.delete(", "app.route(", "sock.route(", "app.before_request", "app.after_request", "app.context_processor", "app.errorhandler")):
                    all_routes.append((node.lineno, node.end_lineno, node.end_lineno - node.lineno + 1, node.name, ds))
    all_routes.sort()
    print(f"\n  TOTAL decorated routes/hooks (including nested): {len(all_routes)}")
    http_routes = [r for r in all_routes if r[4].startswith(("app.get(", "app.post(", "app.put(", "app.delete(", "app.route("))]
    ws_routes = [r for r in all_routes if r[4].startswith("sock.route(")]
    hooks = [r for r in all_routes if r not in http_routes and r not in ws_routes]
    print(f"    HTTP routes: {len(http_routes)} | WebSocket routes: {len(ws_routes)} | Hooks/context_processors: {len(hooks)}")
    for r in all_routes:
        if r[0] >= 5835:
            print(f"    [DEV/HOOK] L{r[0]}-L{r[1]} ({r[2]:2d} LOC) {r[3]:40s} :: {r[4]}")


def audit_test_coupling() -> None:
    section("4. EXHAUSTIVE TEST COUPLING TO web/__init__.py")
    web_init_src = (WT / "web/__init__.py").read_text(encoding="utf-8")
    web_tree = ast.parse(web_init_src)
    web_defined = set()
    for node in web_tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            web_defined.add(node.name)
        elif isinstance(node, ast.Assign):
            for t in node.targets:
                if isinstance(t, ast.Name):
                    web_defined.add(t.id)
    # Also include nested debug route function names
    for node in ast.walk(web_tree):
        if isinstance(node, ast.FunctionDef) and node.lineno >= 5839:
            web_defined.add(node.name)

    monkeypatch_calls = []
    direct_private_refs = Counter()
    direct_public_refs = Counter()
    file_coupling = defaultdict(set)

    for tf in sorted((WT / "tests").glob("*.py")):
        src = tf.read_text(encoding="utf-8")
        rfile = rel(tf)
        tree = ast.parse(src)

        # Find aliases for `web` module (e.g., `import web`, `import web as web_mod`, `from web import ...`)
        web_aliases = {"web", "web_mod", "web_module"}
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for a in node.names:
                    if a.name == "web":
                        web_aliases.add(a.asname or "web")
            elif isinstance(node, ast.ImportFrom) and node.module == "web":
                for a in node.names:
                    if a.name in web_defined:
                        file_coupling[rfile].add(f"import:{a.name}")
                        if a.name.startswith("_"):
                            direct_private_refs[a.name] += 1
                        else:
                            direct_public_refs[a.name] += 1

        # Scan all attribute accesses `alias.attr` and `monkeypatch.setattr(...)` / `patch(...)`
        for node in ast.walk(tree):
            if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
                if node.value.id in web_aliases and node.attr in web_defined:
                    file_coupling[rfile].add(f"attr:{node.attr}")
                    if node.attr.startswith("_"):
                        direct_private_refs[node.attr] += 1
                    else:
                        direct_public_refs[node.attr] += 1
            elif isinstance(node, ast.Call):
                fstr = ast.unparse(node.func)
                if fstr.endswith("setattr"):
                    # 2-arg form: monkeypatch.setattr("web.foo", val)
                    if len(node.args) >= 2 and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str):
                        s = node.args[0].value
                        if s.startswith("web."):
                            sym = s.split(".", 1)[1]
                            monkeypatch_calls.append((rfile, node.lineno, "setattr-str", sym))
                            file_coupling[rfile].add(f"mp:{sym}")
                    # 3-arg form: monkeypatch.setattr(web, "foo", val)
                    elif len(node.args) >= 3 and isinstance(node.args[1], ast.Constant) and isinstance(node.args[1].value, str):
                        tgt = ast.unparse(node.args[0])
                        sym = node.args[1].value
                        if tgt in web_aliases or tgt == "app" or tgt.endswith(".app"):
                            monkeypatch_calls.append((rfile, node.lineno, f"setattr({tgt})", sym))
                            file_coupling[rfile].add(f"mp:{sym}")
                elif fstr.endswith(".patch") or fstr == "patch" or fstr.endswith(".patch.object"):
                    if node.args and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str):
                        s = node.args[0].value
                        if s.startswith("web."):
                            sym = s.split(".", 1)[1]
                            monkeypatch_calls.append((rfile, node.lineno, "mock.patch", sym))
                            file_coupling[rfile].add(f"mp:{sym}")
                    elif len(node.args) >= 2 and isinstance(node.args[1], ast.Constant) and isinstance(node.args[1].value, str):
                        tgt = ast.unparse(node.args[0])
                        if tgt in web_aliases or tgt == "app":
                            sym = node.args[1].value
                            monkeypatch_calls.append((rfile, node.lineno, f"patch.object({tgt})", sym))
                            file_coupling[rfile].add(f"mp:{sym}")

    mp_sym_counts = Counter(x[3] for x in monkeypatch_calls)
    mp_priv = {k: v for k, v in mp_sym_counts.items() if k.startswith("_")}
    mp_pub = {k: v for k, v in mp_sym_counts.items() if not k.startswith("_")}
    print(f"Total monkeypatch/mock.patch calls on web/app: {len(monkeypatch_calls)}")
    print(f"  Private (_*): {sum(mp_priv.values())} calls across {len(mp_priv)} unique symbols")
    print(f"  Public:       {sum(mp_pub.values())} calls across {len(mp_pub)} unique symbols")

    print("\n  Top monkeypatched symbols on web/app:")
    for sym, cnt in mp_sym_counts.most_common(45):
        print(f"    {sym:48s}: {cnt:3d}")

    print(f"\n  Direct imports/attribute refs to web._* private symbols: {sum(direct_private_refs.values())} refs across {len(direct_private_refs)} symbols")
    for sym, cnt in direct_private_refs.most_common(35):
        print(f"    {sym:48s}: {cnt:3d}")

    print("\n  Coupling per test file (unique web symbols touched):")
    for f, syms in sorted(file_coupling.items(), key=lambda kv: -len(kv[1])):
        priv_n = sum(1 for s in syms if ":_" in s)
        print(f"    {f:50s}: {len(syms):3d} unique ({priv_n:2d} private)")

    (SCRATCH / "test_web_coupling.json").write_text(json.dumps({
        "monkeypatch_calls": monkeypatch_calls,
        "mp_sym_counts": dict(mp_sym_counts.most_common()),
        "direct_private_refs": dict(direct_private_refs.most_common()),
        "direct_public_refs": dict(direct_public_refs.most_common()),
    }, indent=2))


def audit_js_fetch_and_sections() -> None:
    section("5. static/ankersrv.js FETCH / AJAX / ERROR HANDLING & DOMAIN MAP")
    lines = (WT / "static/ankersrv.js").read_text(encoding="utf-8").splitlines()
    ajax_calls = [(i, l.strip()[:100]) for i, l in enumerate(lines, 1) if "$.ajax" in l or "$.get" in l or "$.post" in l]
    fetch_sites = [i for i, l in enumerate(lines, 1) if "fetch(" in l]
    xhr_sites = [i for i, l in enumerate(lines, 1) if "XMLHttpRequest" in l]
    print(f"fetch() sites: {len(fetch_sites)} | $.ajax/get/post: {len(ajax_calls)} | XMLHttpRequest: {len(xhr_sites)}")

    # Inspect 15 lines after each fetch() to classify error handling
    err_patterns = Counter()
    statustext_details = []
    for lno in fetch_sites:
        window = "\n".join(lines[lno - 1 : min(len(lines), lno + 22)])
        has_status_text = "statusText" in window
        has_data_error = "data.error" in window or "err.error" in window or "payload.error" in window or "body.error" in window or "json().catch" in window
        has_ok_check = "resp.ok" in window or "res.ok" in window or "response.ok" in window
        if has_status_text and not has_data_error:
            err_patterns["statusText-only (HTTP/2 blank bug!)"] += 1
            statustext_details.append((lno, lines[lno - 1].strip()[:100]))
        elif has_status_text and has_data_error:
            err_patterns["data.error || statusText (HTTP/2 blank fallback)"] += 1
            statustext_details.append((lno, lines[lno - 1].strip()[:100]))
        elif has_data_error:
            err_patterns["parses JSON error with string fallback"] += 1
        elif has_ok_check:
            err_patterns["checks resp.ok with custom/status message"] += 1
        else:
            err_patterns["no resp.ok check or silent catch"] += 1
    for k, v in err_patterns.most_common():
        print(f"  {k:55s}: {v:3d}")
    print("\n  Fetch sites using statusText:")
    for lno, txt in statustext_details:
        print(f"    L{lno}: {txt}")

    # Also find all major comment headers or domain clusters every ~500 lines
    print("\n  Major comments in static/ankersrv.js (indent <= 4):")
    for idx, line in enumerate(lines, 1):
        if re.match(r"^\s{0,4}//\s+[A-Z0-9=_-]", line):
            s = line.strip()
            if len(s) > 10:
                print(f"    L{idx:4d}: {s[:100]}")


def audit_filament_store_locking() -> None:
    section("6. FilamentStore LOCKING AUDIT vs PrintHistory")
    p = WT / "web/service/filament.py"
    src = p.read_text(encoding="utf-8")
    tree = ast.parse(src)
    for node in tree.body:
        if isinstance(node, ast.ClassDef) and node.name == "FilamentStore":
            for m in node.body:
                if isinstance(m, ast.FunctionDef):
                    msrc = ast.get_source_segment(src, m) or ""
                    uses_connect = "self._connect()" in msrc
                    uses_lock = "self._lock" in msrc
                    print(f"  FilamentStore.{m.name:28s} L{m.lineno:3d}-L{m.end_lineno:3d} | _connect={str(uses_connect):5s} | _lock={str(uses_lock):5s}")


if __name__ == "__main__":
    audit_ffmpeg_duplication()
    audit_env_parsing()
    audit_route_boilerplate()
    audit_test_coupling()
    audit_js_fetch_and_sections()
    audit_filament_store_locking()
