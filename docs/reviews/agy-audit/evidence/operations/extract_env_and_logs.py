import ast
import os
import re
from pathlib import Path

WT = Path("<scratch>/agy-audit-wt")
OUT = Path("<scratch>/agy-scratch/vp6")
OUT.mkdir(parents=True, exist_ok=True)

EXCLUDE_DIRS = {".git", "transwarp", "__pycache__", ".tmp", "tests", "examples"}

py_files = []
for root, dirs, files in os.walk(WT):
    dirs[:] = [d for d in dirs if d not in EXCLUDE_DIRS]
    for f in sorted(files):
        if f.endswith(".py"):
            py_files.append(Path(root) / f)

env_hits = []
env_pattern = re.compile(
    r"""(?:os\.getenv|os\.environ(?:\.get|\[)|(?<!\.)\benviron(?:\.get|\[)|envvar\s*=|MQTT_CA_CERT_ENVVAR|resolve_upload_rate_mbps|_env_|_parse_env)""",
)

# Also AST scan for all getenv / environ / envvar references
for path in sorted(py_files):
    rel = path.relative_to(WT)
    text = path.read_text(encoding="utf-8", errors="replace")
    lines = text.splitlines()
    for idx, line in enumerate(lines, 1):
        if env_pattern.search(line):
            # Capture context (next 2 lines too for multi-line calls)
            ctx = line.strip()
            if ctx.endswith("(") or ctx.endswith(","):
                for j in range(1, 4):
                    if idx - 1 + j < len(lines):
                        ctx += " " + lines[idx - 1 + j].strip()
            env_hits.append(f"{rel}:{idx}: {ctx}")

(OUT / "env_refs_code.txt").write_text("\n".join(env_hits) + "\n")

# Extract ALL UPPER_SNAKE env-like names mentioned in .py code near getenv/environ/envvar
var_re = re.compile(r"""['"]([A-Z][A-Z0-9_]{2,})['"]""")
code_vars = {}
for path in sorted(py_files):
    rel = path.relative_to(WT)
    text = path.read_text(encoding="utf-8", errors="replace")
    try:
        tree = ast.parse(text, filename=str(rel))
    except SyntaxError:
        continue
    for node in ast.walk(tree):
        # Call: os.getenv("X", ...), os.environ.get("X", ...), environ.get("X", ...), _get_env*("X")
        if isinstance(node, ast.Call):
            fn = ""
            if isinstance(node.func, ast.Attribute):
                fn = node.func.attr
            elif isinstance(node.func, ast.Name):
                fn = node.func.id
            is_env_call = False
            if fn == "getenv":
                is_env_call = True
            elif fn in ("get", "pop", "setdefault") and isinstance(node.func, ast.Attribute):
                val = node.func.value
                if (isinstance(val, ast.Attribute) and val.attr == "environ") or (
                    isinstance(val, ast.Name) and val.id == "environ"
                ):
                    is_env_call = True
            elif "env" in fn.lower():
                is_env_call = True
            if is_env_call and node.args and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str):
                v = node.args[0].value
                code_vars.setdefault(v, []).append(f"{rel}:{node.lineno}")
            for kw in node.keywords:
                if kw.arg in ("envvar", "env_var") and isinstance(kw.value, ast.Constant) and isinstance(kw.value.value, str):
                    v = kw.value.value
                    code_vars.setdefault(v, []).append(f"{rel}:{node.lineno}")
        # Subscript: os.environ["X"] or environ["X"]
        elif isinstance(node, ast.Subscript):
            val = node.value
            if (isinstance(val, ast.Attribute) and val.attr == "environ") or (
                isinstance(val, ast.Name) and val.id == "environ"
            ):
                sl = node.slice
                if isinstance(sl, ast.Constant) and isinstance(sl.value, str):
                    v = sl.value
                    code_vars.setdefault(v, []).append(f"{rel}:{node.lineno}")
        # Compare: "X" in os.environ
        elif isinstance(node, ast.Compare):
            if isinstance(node.left, ast.Constant) and isinstance(node.left.value, str):
                for comp in node.comparators:
                    if (isinstance(comp, ast.Attribute) and comp.attr == "environ") or (
                        isinstance(comp, ast.Name) and comp.id == "environ"
                    ):
                        v = node.left.value
                        code_vars.setdefault(v, []).append(f"{rel}:{node.lineno}")

# Also catch constant-referenced env vars like MQTT_CA_CERT_ENVVAR or dicts of env vars
lines_out = []
for v in sorted(code_vars):
    lines_out.append(f"{v}: {', '.join(sorted(set(code_vars[v])))}")
(OUT / "env_vars_ast.txt").write_text("\n".join(lines_out) + "\n")

# Extract env vars documented in .env.example, docs/agents/configuration.md, README.md, hassio-addon/run.sh
def extract_doc_vars(filepath):
    txt = filepath.read_text(encoding="utf-8", errors="replace")
    found = set()
    for m in re.finditer(r"\b((?:ANKERCTL|FLASK|PRINTER|UPLOAD|PRINT_HISTORY|TIMELAPSE|HA|APPRISE|FILAMENT|MQTT|PPPP|VIDEO|SNAPSHOT|CAMERA|OCTOPRINT|DEBUG|LOG|SSL|TLS|CORS|SESSION|PROXY)[A-Z0-9_]*)\b", txt):
        found.add(m.group(1))
    return sorted(found)

for name, relpath in [
    ("env_example", ".env.example"),
    ("config_md", "docs/agents/configuration.md"),
    ("readme_md", "README.md"),
    ("hassio_run", "hassio-addon/run.sh"),
    ("dockerfile", "Dockerfile"),
]:
    p = WT / relpath
    if p.exists():
        (OUT / f"vars_{name}.txt").write_text("\n".join(extract_doc_vars(p)) + "\n")

# Scan for signal handling, sqlite, file permissions, secret logging
interesting_re = re.compile(
    r"(signal\.|atexit|SIGTERM|SIGINT|ProxyFix|Werkzeug|werkzeug|app\.run|sqlite3\.connect|PRAGMA|user_version|chmod|0o[0-7]{3}|flask_secret|RotatingFileHandler|FileHandler|console_buffer|CONSOLE_BUFFER|max_content_length|MAX_CONTENT_LENGTH|UPLOAD_MAX)",
    re.IGNORECASE,
)
misc_hits = []
for path in sorted(py_files):
    rel = path.relative_to(WT)
    for idx, line in enumerate(path.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
        if interesting_re.search(line):
            misc_hits.append(f"{rel}:{idx}: {line.strip()}")
(OUT / "ops_patterns.txt").write_text("\n".join(misc_hits) + "\n")

# Scan logging statements mentioning potentially sensitive fields
log_sens_re = re.compile(
    r"(?:log|logger|logging)\.(?:debug|info|warning|warn|error|critical|exception|fatal)\b.*?(?:token|secret|key|pass|auth|user_id|dsk|cookie|header|apikey|url|email|credential|session|bearer|basic)",
    re.IGNORECASE,
)
sens_hits = []
for path in sorted(py_files):
    rel = path.relative_to(WT)
    text = path.read_text(encoding="utf-8", errors="replace")
    lines = text.splitlines()
    for idx, line in enumerate(lines, 1):
        window = line
        if re.search(r"(?:log|logger|logging)\.(?:debug|info|warning|warn|error|critical|exception|fatal)\s*\(", line):
            # join up to 4 lines if multiline
            if line.count("(") > line.count(")"):
                window = " ".join(l.strip() for l in lines[idx-1:idx+4])
            if log_sens_re.search(window):
                sens_hits.append(f"{rel}:{idx}: {window.strip()}")
(OUT / "log_sensitive.txt").write_text("\n".join(sens_hits) + "\n")

print(f"Scanned {len(py_files)} python files.")
print(f"env_refs_code: {len(env_hits)} lines")
print(f"env_vars_ast: {len(code_vars)} unique vars")
print(f"ops_patterns: {len(misc_hits)} lines")
print(f"log_sensitive: {len(sens_hits)} lines")
