"""The provisioning script never prints a secret.

It once printed ANKERCTL_API_KEY and the generated Caddy password to the terminal, where they
end up in scrollback, session logs and pasted transcripts.  This walks the script's syntax tree
and fails if any output call interpolates a secret-bearing variable.
"""

import ast
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "deploy" / "provision_ankerctl_host.py"
OUTPUT_CALLS = {"ok", "info", "warn", "skip", "note", "print", "fail"}
SECRET_NAMES = {"api_key", "password", "secret_key", "token", "secret", "flask_secret"}


def _call_name(node: ast.Call) -> str:
    func = node.func
    if isinstance(func, ast.Name):
        return func.id
    if isinstance(func, ast.Attribute):
        return func.attr
    return ""


def test_no_output_call_interpolates_a_secret():
    tree = ast.parse(SCRIPT.read_text(encoding="utf-8"))
    offenders = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call) or _call_name(node) not in OUTPUT_CALLS:
            continue
        for arg in [*node.args, *(k.value for k in node.keywords)]:
            for inner in ast.walk(arg):
                if isinstance(inner, ast.Name) and inner.id in SECRET_NAMES:
                    offenders.append(
                        f"line {node.lineno}: {_call_name(node)}(... {inner.id} ...)"
                    )
    assert not offenders, "secrets reach output:\n" + "\n".join(offenders)
