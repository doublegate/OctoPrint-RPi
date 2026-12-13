"""Caddy rules for OctoPrint clients (ADR 0015, T-09.3-04).

From ankerctl 1.19 the OctoPrint-compatible API (ADR 0013) and application keys (ADR 0014)
exist, and Caddy lets a request past its basic auth only when it carries a credential that
ankerctl then validates: a key header on the listed exact paths, a webcam token on the two
camera routes, and (opt-in) nothing on the pairing endpoints. Before 1.19 the Caddyfile must be
byte-identical to what v1.18 rendered (golden copies in tests/golden).

The @protected matcher is checked with a small evaluator that follows Caddy's documented
matcher semantics (caddyserver.com/docs/caddyfile/matchers): a set ANDs different matcher
types, repeated `path` lines and repeated values of one header field are OR'ed, `path` is exact
and case-insensitive with a trailing `*` for a prefix, a header value ending in `*` is a prefix
match, and `not` blocks negate their set.
"""

import importlib.util
import json
import posixpath
import shlex
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "deploy" / "provision_ankerctl_host.py"
GOLDEN = Path(__file__).resolve().parent / "golden"
LAN = ("192.0.2.10",)
LAN_CIDR = "192.0.2.0/24"


@pytest.fixture(scope="module")
def prov():
    spec = importlib.util.spec_from_file_location("provision_ankerctl_host", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _render(prov, monkeypatch, version="1.19.0", warnings=None, **kw):
    written = {}
    checkout = Path(tempfile.mkdtemp())
    if version is not None:
        (checkout / "pyproject.toml").write_text(
            f'[project]\nname = "ankerctl"\nversion = "{version}"\n'
        )
    monkeypatch.setattr(prov, "add_apt_repo", lambda *a, **k: None)
    monkeypatch.setattr(prov, "apt_install", lambda *a, **k: None)
    monkeypatch.setattr(
        prov,
        "write_file",
        lambda ctx, path, content, **k: written.update({str(path): content}) or False,
    )
    monkeypatch.setattr(prov, "run", lambda *a, **k: "")
    monkeypatch.setattr(prov, "info", lambda *a, **k: None)
    if warnings is not None:
        monkeypatch.setattr(prov, "warn", lambda msg, *a, **k: warnings.append(msg))
    # Through the task registry, as main() runs it, not the render helpers.
    prov.TASKS["caddy"].func(
        prov.Context(
            assume_yes=True,
            dry_run=True,
            hostname="printer.example.ts.net",
            ankerctl_dir=checkout,
            **kw,
        )
    )
    return written["/etc/caddy/Caddyfile"]


# --- a minimal evaluator for the @protected matcher -----------------------------------------


def _block(text, opener):
    start = text.index(opener)
    depth = 0
    for i in range(start, len(text)):
        if text[i] == "{":
            depth += 1
        elif text[i] == "}":
            depth -= 1
            if depth == 0:
                return text[start : i + 1]
    raise AssertionError(f"unbalanced block {opener!r}")


def _matcher_set(lines):
    """Parse matcher lines into {type: [args...]} (repeated lines of one type are merged)."""
    out = {}
    for line in lines:
        tokens = shlex.split(line)
        out.setdefault(tokens[0], []).append(tokens[1:])
    return out


def _protected_sets(caddyfile):
    """The matcher sets the @protected matcher negates (one per `not` line or block)."""
    body = _block(caddyfile, "@protected {").splitlines()[1:-1]
    sets, current = [], None
    for raw in body:
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line == "not {":
            current = []
        elif line == "}":
            sets.append(_matcher_set(current))
            current = None
        elif current is not None:
            current.append(line)
        else:
            assert line.startswith("not "), line
            sets.append(_matcher_set([line[4:]]))
    assert current is None
    return sets


def _path_matches(pattern, path):
    # Caddy cleans the path (directory traversal dots, repeated slashes) before matching.
    cleaned = posixpath.normpath(path)
    if path.endswith("/") and cleaned != "/":
        cleaned += "/"
    pattern, path = pattern.lower(), cleaned.lower()
    if pattern.endswith("*"):
        return path.startswith(pattern[:-1])
    return path == pattern


def _value_matches(pattern, value):
    if pattern == "*":
        return True
    if pattern.endswith("*"):
        return value.startswith(pattern[:-1])
    return value == pattern


def _set_matches(mset, method, path, headers, query):
    for kind, lines in mset.items():
        if kind == "path":
            ok = any(_path_matches(p, path) for args in lines for p in args)
        elif kind == "method":
            ok = method in [m for args in lines for m in args]
        elif kind == "header":
            fields = {}
            for field, value in lines:
                fields.setdefault(field.lower(), []).append(value)
            ok = all(
                field in headers
                and any(_value_matches(v, headers[field]) for v in values)
                for field, values in fields.items()
            )
        elif kind == "query":
            ok = all(
                any(
                    key in query and _value_matches(val, query[key])
                    for key, val in (pair.split("=", 1) for pair in args)
                )
                for args in lines
            )
        else:
            raise AssertionError(f"evaluator does not know matcher {kind!r}")
        if not ok:
            return False
    return True


def _protected(caddyfile, method, path, headers=None, query=None):
    """True when Caddy would ask for the password (no exemption set matches)."""
    headers = {k.lower(): v for k, v in (headers or {}).items()}
    sets = _protected_sets(caddyfile)
    return not any(_set_matches(s, method, path, headers, query or {}) for s in sets)


KEY = {"X-Api-Key": "placeholder-application-key"}
BEARER = {"Authorization": "Bearer placeholder-application-key"}
BASIC = {"Authorization": "Basic cGxhY2Vob2xkZXI="}

#: Every route of ADR 0013's table that a client calls with a key (method, path).
ADR_0013_KEY_ROUTES = [
    ("GET", "/api/server"),
    ("GET", "/api/connection"),
    ("POST", "/api/connection"),
    ("GET", "/api/printer"),
    ("POST", "/api/printer/command"),
    ("POST", "/api/printer/tool"),
    ("POST", "/api/printer/bed"),
    ("POST", "/api/printer/printhead"),
    ("GET", "/api/job"),
    ("POST", "/api/job"),
    ("GET", "/api/files"),
    ("GET", "/api/files/local"),
    ("POST", "/api/files/local"),
    ("GET", "/api/files/local/benchy.gcode"),
    ("DELETE", "/api/files/local/benchy.gcode"),
    ("POST", "/api/files/local/benchy.gcode"),
    ("GET", "/api/settings"),
    ("POST", "/api/settings"),
    ("GET", "/api/printerprofiles"),
    ("GET", "/api/currentuser"),
    ("POST", "/api/login"),
    ("POST", "/api/logout"),
    ("GET", "/api/system/commands"),
    # refs.download links of /api/files entries (maintainer decision 2026-12-13): key-gated too.
    ("GET", "/downloads/files/local/benchy.gcode"),
]

#: ankerctl's own routes (and OctoPrint routes ADR 0015 leaves out) that must keep the password
#: even when a key header is present.
KEEP_PASSWORD = [
    ("GET", "/"),
    ("GET", "/api/files/printer"),
    ("POST", "/api/files/printer/print"),
    ("POST", "/api/printer/gcode"),
    ("POST", "/api/printer/control"),
    ("POST", "/api/printer/home"),
    ("GET", "/api/printer/alerts"),
    ("GET", "/api/printer/chamber"),
    ("GET", "/api/printer/sd"),
    ("GET", "/api/printers"),
    ("GET", "/api/settings/camera"),
    ("POST", "/api/settings/mqtt"),
    ("GET", "/api/printerprofiles/_default"),
    ("GET", "/api/octoprint/appkeys"),
    ("POST", "/api/octoprint/pairing"),
    ("POST", "/api/system/commands/core/shutdown"),
    ("GET", "/api/camera/stream"),
    ("GET", "/plugin/appkeys/auth/placeholder"),
    ("POST", "/plugin/appkeys/decision/placeholder"),
    ("GET", "/api/printer/"),
    ("GET", "/api/files/local/../../settings/camera"),
]


# --- the task registry -------------------------------------------------------------------------


def test_caddy_task_is_t_caddy(prov):
    assert prov.TASKS["caddy"].func is prov.t_caddy


def test_every_registered_task_takes_one_context(prov):
    """A decorator that slid onto a helper would register something main() cannot call."""
    import inspect
    import typing

    for name, entry in prov.TASKS.items():
        params = list(inspect.signature(entry.func).parameters.values())
        assert len(params) == 1, name
        hints = typing.get_type_hints(entry.func, vars(prov))
        assert hints.get(params[0].name) is prov.Context, name


# --- before 1.19: nothing changes ------------------------------------------------------------


@pytest.mark.parametrize("version", ["1.12.0", "1.17.0", "1.18.0", "1.18.9"])
@pytest.mark.parametrize(
    ("golden", "kw"),
    [
        ("Caddyfile.v1.18", {}),
        ("Caddyfile.v1.18-lan-basic", {"lan_addresses": LAN, "lan_cidr": LAN_CIDR}),
        (
            "Caddyfile.v1.18-lan-ankerctl",
            {"lan_addresses": LAN, "lan_cidr": LAN_CIDR, "lan_auth": "ankerctl"},
        ),
    ],
)
def test_caddyfile_before_1_19_is_byte_identical_to_v1_18(
    prov, monkeypatch, version, golden, kw
):
    assert _render(prov, monkeypatch, version, **kw) == (GOLDEN / golden).read_text()


@pytest.mark.parametrize("version", ["1.18.0", None])
def test_no_octoprint_exemptions_before_1_19_and_a_warning(prov, monkeypatch, version):
    warnings = []
    caddyfile = _render(prov, monkeypatch, version, warnings=warnings)
    for method, path in ADR_0013_KEY_ROUTES:
        if path == "/api/files/local":
            continue  # ADR 0008's upload exemption, X-Api-Key only
        assert _protected(caddyfile, method, path, KEY), path
    assert _protected(caddyfile, "POST", "/api/files/local", BEARER)
    assert not _protected(caddyfile, "POST", "/api/files/local", KEY)
    assert _protected(caddyfile, "GET", "/webcam/", query={"token": "t"})
    assert "token REDACTED" not in caddyfile
    assert "@octoprint_json" not in caddyfile
    assert any("older than 1.19" in w for w in warnings)


def test_pairing_requested_before_1_19_is_recorded_but_not_applied(prov, monkeypatch):
    warnings = []
    caddyfile = _render(
        prov, monkeypatch, "1.18.0", warnings=warnings, octoprint_pairing=True
    )
    assert "\n# octoprint-pairing: on\n" in caddyfile
    assert _protected(caddyfile, "GET", "/plugin/appkeys/probe")
    assert _protected(caddyfile, "POST", "/plugin/appkeys/request")
    assert any("recorded but not applied" in w for w in warnings)
    # Without the marker line the file is the v1.18 golden.
    assert (
        caddyfile.replace("\n# octoprint-pairing: on", "")
        == (GOLDEN / "Caddyfile.v1.18").read_text()
    )


# --- from 1.19: ADR 0015 -----------------------------------------------------------------------


@pytest.mark.parametrize("version", ["1.19.0", "1.19.0rc1", "1.20.3", "2.0.0"])
def test_every_adr_0013_route_passes_with_a_key_header_and_prompts_without(
    prov, monkeypatch, version
):
    caddyfile = _render(prov, monkeypatch, version)
    for method, path in ADR_0013_KEY_ROUTES:
        assert not _protected(caddyfile, method, path, KEY), (method, path)
        assert not _protected(caddyfile, method, path, BEARER), (method, path)
        assert not _protected(
            caddyfile, method, path, {"Authorization": "bearer lower-case-scheme"}
        ), (method, path)
        assert _protected(caddyfile, method, path), (method, path)
        assert _protected(caddyfile, method, path, BASIC), (method, path)


def test_native_routes_sharing_a_prefix_keep_the_password(prov, monkeypatch):
    caddyfile = _render(prov, monkeypatch, octoprint_pairing=True)
    for method, path in KEEP_PASSWORD:
        for headers in (KEY, BEARER, {**KEY, **BEARER}):
            assert _protected(caddyfile, method, path, headers, {"token": "t"}), (
                method,
                path,
                headers,
            )


def test_the_listed_paths_are_exactly_adr_0015s(prov):
    assert prov.OCTOPRINT_KEY_PATHS == (
        "/api/server",
        "/api/connection",
        "/api/printer",
        "/api/printer/command",
        "/api/printer/tool",
        "/api/printer/bed",
        "/api/printer/printhead",
        "/api/job",
        "/api/files",
        "/api/files/local",
        "/api/files/local/*",
        "/api/settings",
        "/api/printerprofiles",
        "/api/currentuser",
        "/api/login",
        "/api/logout",
        "/api/system/commands",
        "/downloads/files/local/*",  # ADR 0015 amendment, 2026-12-13
    )


def test_version_banner_and_websockets_keep_their_exemptions(prov, monkeypatch):
    caddyfile = _render(prov, monkeypatch)
    assert not _protected(caddyfile, "GET", "/api/version")
    assert not _protected(caddyfile, "GET", "/ws/mqtt")


def test_webcam_routes_need_a_token_and_get(prov, monkeypatch):
    caddyfile = _render(prov, monkeypatch)
    for path in ("/webcam/", "/downloads/camera/current"):
        assert not _protected(
            caddyfile, "GET", path, query={"token": "t", "action": "stream"}
        )
        assert _protected(caddyfile, "GET", path, query={"action": "stream"})
        assert _protected(caddyfile, "GET", path, KEY)
        assert _protected(caddyfile, "POST", path, query={"token": "t"})
    assert _protected(caddyfile, "GET", "/webcam/stream", query={"token": "t"})


def test_pairing_endpoints_keep_the_password_unless_opted_in(prov, monkeypatch):
    caddyfile = _render(prov, monkeypatch)
    assert "octoprint-pairing" not in caddyfile
    assert _protected(caddyfile, "GET", "/plugin/appkeys/probe")
    assert _protected(caddyfile, "POST", "/plugin/appkeys/request")
    assert _protected(caddyfile, "GET", "/plugin/appkeys/request/placeholder")


def test_pairing_opt_in_exempts_only_the_client_side_of_the_flow(prov, monkeypatch):
    caddyfile = _render(prov, monkeypatch, octoprint_pairing=True)
    assert not _protected(caddyfile, "GET", "/plugin/appkeys/probe")
    assert not _protected(caddyfile, "POST", "/plugin/appkeys/request")
    assert not _protected(caddyfile, "GET", "/plugin/appkeys/request/placeholder")
    assert _protected(caddyfile, "POST", "/plugin/appkeys/probe")
    assert _protected(caddyfile, "DELETE", "/plugin/appkeys/request/placeholder")
    assert _protected(caddyfile, "GET", "/plugin/appkeys/auth/placeholder")
    assert _protected(caddyfile, "POST", "/plugin/appkeys/decision/placeholder")


def test_body_caps(prov, monkeypatch):
    caddyfile = _render(prov, monkeypatch)
    proxy = _block(caddyfile, "(ankerctl_proxy) {")
    json_line = next(
        line.strip()
        for line in proxy.splitlines()
        if line.strip().startswith("@octoprint_json")
    )
    json_paths = set(json_line.split()[2:])
    assert json_paths == set(prov.OCTOPRINT_KEY_PATHS) - {"/api/files/local"}
    assert "request_body @octoprint_json {\n\t\tmax_size 64KiB\n\t}" in proxy
    assert "request_body /plugin/appkeys/request {\n\t\tmax_size 4KiB\n\t}" in proxy
    # The upload keeps ADR 0008's cap.
    assert "request_body /api/files/local {\n\t\tmax_size 105MB\n\t}" in proxy


def test_access_log_redacts_the_webcam_token(prov, monkeypatch):
    proxy = _block(_render(prov, monkeypatch), "(ankerctl_proxy) {")
    query = _block(proxy, "request>uri query {")
    assert "replace apikey REDACTED" in query
    assert "replace token REDACTED" in query
    assert "request>headers>X-Api-Key replace REDACTED" in proxy


def test_both_sites_get_the_same_rules(prov, monkeypatch):
    """The rules live in the shared snippets: the Tailscale site and a LAN site with Caddy's
    password import (ankerctl_site); a LAN site on ankerctl's own sign-in imports only the
    proxy, so it gets the caps and the redaction and needs no exemptions."""
    basic = _render(prov, monkeypatch, lan_addresses=LAN, lan_cidr=LAN_CIDR)
    assert basic.count("\timport ankerctl_site") == 2
    assert _block(basic, "192.0.2.10 {").count("import ankerctl_site") == 1
    own = _render(
        prov, monkeypatch, lan_addresses=LAN, lan_cidr=LAN_CIDR, lan_auth="ankerctl"
    )
    lan = _block(own, "192.0.2.10 {")
    assert "import ankerctl_proxy" in lan and "ankerctl_auth" not in lan
    assert "@octoprint_json" in _block(own, "(ankerctl_proxy) {")
    assert "replace token REDACTED" in _block(own, "(ankerctl_proxy) {")


def test_rendered_with_tabs_like_caddy_fmt(prov, monkeypatch):
    caddyfile = _render(prov, monkeypatch, octoprint_pairing=True)
    assert not any(line.startswith(" ") for line in caddyfile.splitlines())


# --- the recorded --octoprint-pairing choice ---------------------------------------------------


def test_pairing_flags(prov):
    assert prov.parse_args([]).octoprint_pairing is None
    assert prov.parse_args(["--octoprint-pairing"]).octoprint_pairing is True
    assert prov.parse_args(["--no-octoprint-pairing"]).octoprint_pairing is False
    with pytest.raises(SystemExit):
        prov.parse_args(["--octoprint-pairing", "--no-octoprint-pairing"])


def test_pairing_choice_is_read_back_from_the_caddyfile(prov, monkeypatch, tmp_path):
    caddyfile = tmp_path / "Caddyfile"
    assert prov.default_octoprint_pairing(caddyfile) is False
    # default_lan_site keeps private ranges only.
    private = (("192.168.1.10",), "192.168.1.0/24")
    caddyfile.write_text(
        _render(
            prov,
            monkeypatch,
            octoprint_pairing=True,
            lan_addresses=private[0],
            lan_cidr=private[1],
            lan_auth="ankerctl",
            lan_ca="caddy",
        )
    )
    assert prov.default_octoprint_pairing(caddyfile) is True
    # The LAN site's own record still parses next to it.
    assert prov.default_lan_site(caddyfile) == private
    assert prov.default_lan_options(caddyfile) == ("ankerctl", "caddy")
    caddyfile.write_text(_render(prov, monkeypatch))
    assert prov.default_octoprint_pairing(caddyfile) is False


# --- optional: Caddy itself -------------------------------------------------------------------


@pytest.mark.skipif(shutil.which("caddy") is None, reason="caddy not installed")
@pytest.mark.parametrize("pairing", [False, True])
def test_caddy_adapts_the_rendered_file(prov, monkeypatch, tmp_path, pairing):
    """`caddy adapt` parses the file (the Tailscale cert directive needs no tailscaled here)."""
    path = tmp_path / "Caddyfile"
    path.write_text(
        _render(
            prov,
            monkeypatch,
            octoprint_pairing=pairing,
            lan_addresses=LAN,
            lan_cidr=LAN_CIDR,
        )
    )
    done = subprocess.run(
        ["caddy", "adapt", "--config", str(path), "--adapter", "caddyfile"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    assert json.loads(done.stdout)["apps"]["http"]["servers"]
