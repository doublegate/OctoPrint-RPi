"""The provisioning script never prints a secret.

It once printed ANKERCTL_API_KEY and the generated Caddy password to the terminal, where they
end up in scrollback, session logs and pasted transcripts.  This walks the script's syntax tree
and fails if any output call interpolates a secret-bearing variable.
"""

import ast
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "deploy" / "provision_ankerctl_host.py"
OUTPUT_CALLS = {"ok", "info", "warn", "skip", "note", "print", "fail"}
SECRET_PARTS = ("api_key", "password", "secret", "token", "passwd")
SECRET_KEYS = {
    "ANKERCTL_API_KEY",
    "FLASK_SECRET_KEY",
    "HA_MQTT_PASSWORD",
    "APPRISE_KEY",
}


def _is_secret(node: ast.AST) -> bool:
    """A variable, attribute or mapping key that names a secret (substring match)."""
    if isinstance(node, ast.Name):
        name = node.id.lower()
    elif isinstance(node, ast.Attribute):
        name = node.attr.lower()
    elif isinstance(node, ast.Subscript) and isinstance(node.slice, ast.Constant):
        return str(node.slice.value) in SECRET_KEYS
    else:
        return False
    return any(part in name for part in SECRET_PARTS) and not name.endswith(
        ("_file", "_path", "_generated")
    )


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
                if _is_secret(inner):
                    offenders.append(
                        f"line {node.lineno}: {_call_name(node)}(... {ast.unparse(inner)} ...)"
                    )
    assert not offenders, "secrets reach output:\n" + "\n".join(offenders)
