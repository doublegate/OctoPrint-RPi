"""Tests for the provisioning tasks that close gaps found by the reference Pi's root inventory.

- tailscale-cert: Caddy fetches the *.ts.net certificate from tailscaled, which allows it only
  with TS_PERMIT_CERT_UID=caddy in /etc/default/tailscaled; nothing set it on a fresh card.
- ssh: a drop-in disables root login and X11 forwarding. Password logins stay enabled on
  purpose (the maintainer's fallback), and a config sshd rejects is never left in place.
- wifi-powersave: NetworkManager keeps Wi-Fi power saving off, which drops packets on the Pi 3B.
"""

import importlib.util
import sys
import tempfile
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "deploy" / "provision_ankerctl_host.py"


@pytest.fixture(scope="module")
def prov():
    spec = importlib.util.spec_from_file_location("provision_ankerctl_host", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _ctx(prov, **kw):
    kw.setdefault("assume_yes", True)
    return prov.Context(**kw)


def _record(prov, monkeypatch, fail_on=()):
    calls = []

    def fake_run(ctx, cmd, check=True, capture=False, **kw):
        calls.append(cmd)
        if any(" ".join(cmd).startswith(f) for f in fail_on) and check:
            raise prov.TaskError(f"command failed: {' '.join(cmd)}")
        return ""

    monkeypatch.setattr(prov, "run", fake_run)
    monkeypatch.setattr(prov, "have_cmd", lambda name: True)
    return calls


# --- tailscale-cert --------------------------------------------------------------------------

DEFAULTS = (
    "# Set the port to listen on for incoming VPN packets.\n"
    'PORT="41641"\n'
    "\n"
    'FLAGS=""\n'
    "TS_PERMIT_CERT_UID=caddy\n"
    "TS_PERMIT_CERT_UID=caddy\n"
)


@pytest.mark.parametrize(
    "before, after",
    [
        (
            DEFAULTS,
            '# Set the port to listen on for incoming VPN packets.\nPORT="41641"\n\nFLAGS=""\nTS_PERMIT_CERT_UID=caddy\n',
        ),
        (
            'PORT="41641"\nFLAGS=""',
            'PORT="41641"\nFLAGS=""\nTS_PERMIT_CERT_UID=caddy\n',
        ),
        ("TS_PERMIT_CERT_UID=root\n", "TS_PERMIT_CERT_UID=caddy\n"),
    ],
)
def test_env_line_is_set_exactly_once(prov, before, after):
    assert prov.with_env_line(before, "TS_PERMIT_CERT_UID", "caddy") == after


def test_tailscale_cert_permits_caddy_and_restarts_tailscaled(
    prov, tmp_path, monkeypatch
):
    defaults = tmp_path / "tailscaled"
    defaults.write_text('PORT="41641"\nFLAGS=""\n')
    defaults.chmod(0o640)  # an unusual mode (the Pi's is 0444; root writes it anyway)
    monkeypatch.setattr(prov, "TAILSCALED_DEFAULTS", defaults)
    calls = _record(prov, monkeypatch)
    ctx = _ctx(prov)
    prov.t_tailscale_cert(ctx)
    assert defaults.read_text().endswith("TS_PERMIT_CERT_UID=caddy\n")
    assert (defaults.stat().st_mode & 0o777) == 0o640, "the file keeps its mode"
    assert ["systemctl", "try-restart", "tailscaled"] in calls
    assert ["systemctl", "try-reload-or-restart", "caddy"] in calls, (
        "caddy retries at once"
    )
    assert ctx.changed
    calls.clear()
    prov.t_tailscale_cert(_ctx(prov))
    assert calls == [], "nothing to do the second time"


def test_tailscale_cert_skips_without_tailscale(prov, tmp_path, monkeypatch):
    monkeypatch.setattr(prov, "TAILSCALED_DEFAULTS", tmp_path / "absent")
    calls = _record(prov, monkeypatch)
    prov.t_tailscale_cert(_ctx(prov))
    assert calls == []


# --- ssh -------------------------------------------------------------------------------------


def test_ssh_drop_in_keeps_password_logins(prov, tmp_path, monkeypatch):
    drop_in = tmp_path / "sshd_config.d" / "10-ankerctl.conf"
    monkeypatch.setattr(prov, "SSHD_DROP_IN", drop_in)
    monkeypatch.setattr(prov, "_unit_active", lambda ctx, unit: True)
    calls = _record(prov, monkeypatch)
    prov.t_ssh(_ctx(prov))
    text = drop_in.read_text()
    assert "PermitRootLogin no" in text
    assert "X11Forwarding no" in text
    assert "PasswordAuthentication" not in text, "left to the operator by default"
    assert ["sshd", "-t"] in calls
    assert ["systemctl", "reload", "ssh"] in calls


def test_ssh_drop_in_rejected_by_sshd_is_removed(prov, tmp_path, monkeypatch):
    drop_in = tmp_path / "sshd_config.d" / "10-ankerctl.conf"
    monkeypatch.setattr(prov, "SSHD_DROP_IN", drop_in)
    calls = _record(prov, monkeypatch, fail_on=("sshd -t",))
    with pytest.raises(prov.TaskError):
        prov.t_ssh(_ctx(prov))
    assert not drop_in.exists(), "sshd must never be left with a config it rejects"
    assert not [c for c in calls if c[:2] == ["systemctl", "reload"]]


def test_ssh_dry_run_changes_nothing(prov, tmp_path, monkeypatch):
    drop_in = tmp_path / "10-ankerctl.conf"
    monkeypatch.setattr(prov, "SSHD_DROP_IN", drop_in)
    _record(prov, monkeypatch)
    ctx = _ctx(prov, dry_run=True)
    prov.t_ssh(ctx)
    assert not drop_in.exists() and ctx.changed == []


# --- wifi-powersave --------------------------------------------------------------------------


def test_wifi_powersave_is_turned_off(prov, tmp_path, monkeypatch):
    conf_dir = tmp_path / "conf.d"
    conf_dir.mkdir()
    monkeypatch.setattr(
        prov, "NM_POWERSAVE_CONF", conf_dir / "90-ankerctl-wifi-powersave.conf"
    )
    _record(prov, monkeypatch)
    ctx = _ctx(prov)
    prov.t_wifi_powersave(ctx)
    text = (conf_dir / "90-ankerctl-wifi-powersave.conf").read_text()
    assert "[connection]" in text and "wifi.powersave = 2" in text
    assert ctx.changed


def test_wifi_powersave_skips_without_networkmanager(prov, tmp_path, monkeypatch):
    monkeypatch.setattr(prov, "NM_POWERSAVE_CONF", tmp_path / "absent" / "x.conf")
    _record(prov, monkeypatch)
    ctx = _ctx(prov)
    prov.t_wifi_powersave(ctx)
    assert ctx.changed == []


def test_new_tasks_run_in_a_sensible_order(prov):
    names = list(prov.TASKS)
    assert (
        names.index("tailscale") < names.index("tailscale-cert") < names.index("verify")
    )
    assert names.index("ssh") < names.index("firewall")


@pytest.mark.parametrize(
    "text",
    ['FLAGS=""\nTS_PERMIT_CERT_UID=caddy\nPORT=1\n', 'TS_PERMIT_CERT_UID="caddy"\n'],
)
def test_env_line_already_right_is_left_alone(prov, text):
    assert prov.with_env_line(text, "TS_PERMIT_CERT_UID", "caddy") == text


def test_tailscale_cert_dry_run_changes_nothing(prov, tmp_path, monkeypatch):
    defaults = tmp_path / "tailscaled"
    defaults.write_text("PORT=1\n")
    monkeypatch.setattr(prov, "TAILSCALED_DEFAULTS", defaults)
    calls = _record(prov, monkeypatch)
    ctx = _ctx(prov, dry_run=True)
    prov.t_tailscale_cert(ctx)
    assert defaults.read_text() == "PORT=1\n" and calls == [] and ctx.changed == []


def test_wifi_powersave_reloads_networkmanager_config_without_reconnecting(
    prov, tmp_path, monkeypatch
):
    conf_dir = tmp_path / "conf.d"
    conf_dir.mkdir()
    monkeypatch.setattr(
        prov, "NM_POWERSAVE_CONF", conf_dir / "90-ankerctl-wifi-powersave.conf"
    )
    calls = _record(prov, monkeypatch)
    prov.t_wifi_powersave(_ctx(prov))
    assert ["nmcli", "general", "reload", "conf"] in calls
    assert not [c for c in calls if "up" in c or "down" in c or "reapply" in c]


def test_wifi_powersave_dry_run_changes_nothing(prov, tmp_path, monkeypatch):
    conf_dir = tmp_path / "conf.d"
    conf_dir.mkdir()
    monkeypatch.setattr(prov, "NM_POWERSAVE_CONF", conf_dir / "x.conf")
    calls = _record(prov, monkeypatch)
    ctx = _ctx(prov, dry_run=True)
    prov.t_wifi_powersave(ctx)
    assert list(conf_dir.iterdir()) == [] and calls == [] and ctx.changed == []


def test_ssh_rejected_update_restores_the_previous_drop_in(prov, tmp_path, monkeypatch):
    drop_in = tmp_path / "sshd_config.d" / "10-ankerctl.conf"
    drop_in.parent.mkdir()
    drop_in.write_text("# earlier version\n")
    monkeypatch.setattr(prov, "SSHD_DROP_IN", drop_in)
    _record(prov, monkeypatch, fail_on=("sshd -t",))
    with pytest.raises(prov.TaskError):
        prov.t_ssh(_ctx(prov))
    assert drop_in.read_text() == "# earlier version\n"


def test_ssh_not_running_is_not_reloaded(prov, tmp_path, monkeypatch):
    monkeypatch.setattr(
        prov, "SSHD_DROP_IN", tmp_path / "sshd_config.d" / "10-ankerctl.conf"
    )
    calls = _record(prov, monkeypatch)
    monkeypatch.setattr(prov, "_unit_active", lambda ctx, unit: False)
    prov.t_ssh(_ctx(prov))
    assert ["sshd", "-t"] in calls and not [
        c for c in calls if c[:2] == ["systemctl", "reload"]
    ]


def test_ssh_skips_without_openssh_server(prov, tmp_path, monkeypatch):
    drop_in = tmp_path / "sshd_config.d" / "10-ankerctl.conf"
    monkeypatch.setattr(prov, "SSHD_DROP_IN", drop_in)
    calls = _record(prov, monkeypatch)
    monkeypatch.setattr(prov, "have_cmd", lambda name: name != "sshd")
    prov.t_ssh(_ctx(prov))
    assert calls == [] and not drop_in.exists()


def test_unit_active_goes_through_run(prov, monkeypatch):
    calls = []
    monkeypatch.setattr(prov, "have_cmd", lambda name: True)
    monkeypatch.setattr(
        prov, "run", lambda ctx, cmd, **kw: calls.append(cmd) or "active\n"
    )
    assert prov._unit_active(_ctx(prov), "ssh") is True
    assert calls == [["systemctl", "is-active", "ssh"]]


def test_ssh_password_fallback_is_opt_in(prov, tmp_path, monkeypatch):
    drop_in = tmp_path / "sshd_config.d" / "10-ankerctl.conf"
    monkeypatch.setattr(prov, "SSHD_DROP_IN", drop_in)
    _record(prov, monkeypatch)
    monkeypatch.setattr(prov, "_unit_active", lambda ctx, unit: False)
    prov.t_ssh(_ctx(prov, ssh_password_fallback=True))
    assert "PasswordAuthentication yes" in drop_in.read_text()
    assert prov.parse_args(["--ssh-password-fallback"]).ssh_password_fallback is True
    assert (
        prov.parse_args(["--no-ssh-password-fallback"]).ssh_password_fallback is False
    )
    assert prov.parse_args([]).ssh_password_fallback is None, "None keeps the choice"


def _drop_in_with_fallback(prov, tmp_path, monkeypatch):
    """Provision once with the fallback, as the rebuild runbook does."""
    drop_in = tmp_path / "sshd_config.d" / "10-ankerctl.conf"
    monkeypatch.setattr(prov, "SSHD_DROP_IN", drop_in)
    monkeypatch.setattr(prov, "_unit_active", lambda ctx, unit: False)
    _record(prov, monkeypatch)
    prov.t_ssh(_ctx(prov, ssh_password_fallback=True))
    return drop_in


def test_ssh_run_without_the_flag_keeps_an_existing_fallback(
    prov, tmp_path, monkeypatch, capsys
):
    drop_in = _drop_in_with_fallback(prov, tmp_path, monkeypatch)
    before = drop_in.read_text()
    capsys.readouterr()
    ctx = _ctx(prov)
    prov.t_ssh(ctx)
    assert drop_in.read_text() == before, "a plain run must not drop the fallback"
    assert ctx.changed == []
    assert "keeping the existing password fallback" in capsys.readouterr().out
    assert list(drop_in.parent.iterdir()) == [drop_in], "no backup: nothing changed"


def test_ssh_dry_run_without_the_flag_reports_keeping_the_fallback(
    prov, tmp_path, monkeypatch, capsys
):
    drop_in = _drop_in_with_fallback(prov, tmp_path, monkeypatch)
    before = drop_in.read_text()
    capsys.readouterr()
    ctx = _ctx(prov, dry_run=True)
    prov.t_ssh(ctx)
    out = capsys.readouterr().out
    assert "keeping the existing password fallback" in out
    assert "would write" not in out and "would back up" not in out
    assert drop_in.read_text() == before and ctx.changed == []


def test_ssh_explicit_off_removes_an_existing_fallback(prov, tmp_path, monkeypatch):
    drop_in = _drop_in_with_fallback(prov, tmp_path, monkeypatch)
    prov.t_ssh(_ctx(prov, ssh_password_fallback=False))
    text = drop_in.read_text()
    assert "PasswordAuthentication" not in text
    assert "PermitRootLogin no" in text


def test_ssh_no_drop_in_and_no_flag_adds_no_fallback(prov, tmp_path, monkeypatch):
    drop_in = tmp_path / "sshd_config.d" / "10-ankerctl.conf"
    monkeypatch.setattr(prov, "SSHD_DROP_IN", drop_in)
    monkeypatch.setattr(prov, "_unit_active", lambda ctx, unit: False)
    _record(prov, monkeypatch)
    prov.t_ssh(_ctx(prov, ssh_password_fallback=None))
    assert "PasswordAuthentication" not in drop_in.read_text()


def test_ssh_commented_out_fallback_line_is_not_kept(prov, tmp_path, monkeypatch):
    drop_in = tmp_path / "sshd_config.d" / "10-ankerctl.conf"
    drop_in.parent.mkdir()
    drop_in.write_text("# PasswordAuthentication yes\nPermitRootLogin no\n")
    monkeypatch.setattr(prov, "SSHD_DROP_IN", drop_in)
    monkeypatch.setattr(prov, "_unit_active", lambda ctx, unit: False)
    _record(prov, monkeypatch)
    prov.t_ssh(_ctx(prov))
    lines = drop_in.read_text().splitlines()
    assert "PasswordAuthentication yes" not in lines


CADDYFILE_SAMPLE = """\
# /etc/caddy/Caddyfile -- managed by provision_ankerctl_host.py
{
\tservers {
\t\ttimeouts {
\t\t\tread_header 10s
\t\t}
\t}
}

pi.example-tailnet.ts.net {
\treverse_proxy 127.0.0.1:4470
}
"""


def test_hostname_defaults_to_the_site_already_in_the_caddyfile(prov, tmp_path):
    """A partial re-run (`--only caddy`) without --hostname must not replace the site name
    with the built-in default: that took the Pi's HTTPS site off its tailnet name."""
    caddyfile = tmp_path / "Caddyfile"
    caddyfile.write_text(CADDYFILE_SAMPLE)
    assert prov.default_hostname(caddyfile) == "pi.example-tailnet.ts.net"


def test_hostname_falls_back_without_a_caddyfile(prov, tmp_path):
    assert prov.default_hostname(tmp_path / "missing") == "printer.lan"


def test_hostname_ignores_a_caddyfile_without_a_site(prov, tmp_path):
    caddyfile = tmp_path / "Caddyfile"
    caddyfile.write_text("{\n\tadmin off\n}\n")
    assert prov.default_hostname(caddyfile) == "printer.lan"


def test_an_explicit_hostname_wins(prov, monkeypatch, tmp_path):
    caddyfile = tmp_path / "Caddyfile"
    caddyfile.write_text(CADDYFILE_SAMPLE)
    monkeypatch.setattr(prov, "CADDYFILE", caddyfile)
    assert prov.parse_args(["--hostname", "other.lan"]).hostname == "other.lan"
    assert prov.parse_args([]).hostname is None


def test_hostname_tracks_nesting_not_indentation(prov, tmp_path):
    """Caddy ignores indentation: an unindented `servers {` inside the global options block
    is not a site, and neither is a snippet."""
    caddyfile = tmp_path / "Caddyfile"
    caddyfile.write_text(
        "{\nservers {\ntimeouts {\nidle 2m\n}\n}\n}\n"
        "(common) {\nencode gzip\n}\n"
        "# old.example.ts.net {\n"
        "pi.example-tailnet.ts.net {\nimport common\n}\n"
    )
    assert prov.default_hostname(caddyfile) == "pi.example-tailnet.ts.net"


def _render_caddyfile(
    prov,
    monkeypatch,
    hostname="printer.example.ts.net",
    ankerctl_version="1.12.0",
    tmp_path=None,
):
    written = {}
    checkout = Path(tempfile.mkdtemp()) if tmp_path is None else tmp_path
    if ankerctl_version is not None:
        (checkout / "pyproject.toml").write_text(
            f'[project]\nname = "ankerctl"\nversion = "{ankerctl_version}"\n'
        )

    def fake_write_file(ctx, path, content, **kw):
        written[str(path)] = content
        return False

    monkeypatch.setattr(prov, "add_apt_repo", lambda *a, **k: None)
    monkeypatch.setattr(prov, "apt_install", lambda *a, **k: None)
    monkeypatch.setattr(prov, "write_file", fake_write_file)
    monkeypatch.setattr(prov, "run", lambda *a, **k: "")
    prov.t_caddy(
        prov.Context(
            assume_yes=True, dry_run=True, hostname=hostname, ankerctl_dir=checkout
        )
    )
    return written["/etc/caddy/Caddyfile"]


def _protected_block(caddyfile):
    start = caddyfile.index("@protected {")
    depth = 0
    for i in range(start, len(caddyfile)):
        if caddyfile[i] == "{":
            depth += 1
        elif caddyfile[i] == "}":
            depth -= 1
            if depth == 0:
                return caddyfile[start : i + 1]
    raise AssertionError("unbalanced @protected block")


def test_caddy_leaves_websockets_to_ankerctls_own_pre_upgrade_auth(prov, monkeypatch):
    """Browsers do not answer basic auth on a WebSocket handshake, so the UI's /ws/* sockets
    looped on the password dialog. ankerctl 1.12 authenticates /ws/* before the upgrade
    (same origin, then a session or the API key, with the lockout), so Caddy skips them."""
    block = _protected_block(_render_caddyfile(prov, monkeypatch))
    assert "not path /ws/*" in block


@pytest.mark.parametrize("version", ["1.11.2", "1.9.0", None])
def test_caddy_keeps_websockets_behind_basic_auth_before_ankerctl_1_12(
    prov, monkeypatch, version
):
    """Older ankerctl upgrades WebSockets before authenticating and checks no Origin, so the
    exemption is only safe from 1.12 (ADR 0008). Unknown version: keep the protection."""
    block = _protected_block(
        _render_caddyfile(prov, monkeypatch, ankerctl_version=version)
    )
    assert "/ws/" not in block


@pytest.mark.parametrize("version", ["1.12.0", "1.13.0", "1.20.1", "2.0.0"])
def test_caddy_exempts_websockets_from_ankerctl_1_12(prov, monkeypatch, version):
    block = _protected_block(
        _render_caddyfile(prov, monkeypatch, ankerctl_version=version)
    )
    assert "not path /ws/*" in block


def test_caddy_still_protects_everything_else(prov, monkeypatch):
    caddyfile = _render_caddyfile(prov, monkeypatch)
    block = _protected_block(caddyfile)
    # Exactly three exemptions: the version banner, keyed uploads and the websockets.
    assert block.count("not ") == 3
    assert "basic_auth @protected" in caddyfile


# --- optional LAN site (devices on the LAN without Tailscale) -------------------------------


def _render_with_lan(prov, monkeypatch, addresses, cidr):
    written = {}
    checkout = Path(tempfile.mkdtemp())
    (checkout / "pyproject.toml").write_text(
        '[project]\nname = "ankerctl"\nversion = "1.14.0"\n'
    )
    monkeypatch.setattr(prov, "add_apt_repo", lambda *a, **k: None)
    monkeypatch.setattr(prov, "apt_install", lambda *a, **k: None)
    monkeypatch.setattr(
        prov,
        "write_file",
        lambda ctx, path, content, **kw: written.update({str(path): content}),
    )
    monkeypatch.setattr(prov, "run", lambda *a, **k: "")
    prov.t_caddy(
        prov.Context(
            assume_yes=True,
            dry_run=True,
            hostname="printer.example.ts.net",
            ankerctl_dir=checkout,
            lan_addresses=tuple(addresses),
            lan_cidr=cidr,
        )
    )
    return written["/etc/caddy/Caddyfile"]


def _site_block(caddyfile, opener):
    start = caddyfile.index(opener)
    depth = 0
    for i in range(start, len(caddyfile)):
        if caddyfile[i] == "{":
            depth += 1
        elif caddyfile[i] == "}":
            depth -= 1
            if depth == 0:
                return caddyfile[start : i + 1]
    raise AssertionError(f"unbalanced block {opener!r}")


def test_no_lan_site_by_default(prov, monkeypatch):
    caddyfile = _render_caddyfile(prov, monkeypatch)
    assert "lan-site:" not in caddyfile and "remote_ip" not in caddyfile


def test_lan_site_shares_the_main_sites_rules(prov, monkeypatch):
    caddyfile = _render_with_lan(
        prov, monkeypatch, ["192.168.1.20", "printer.lan"], "192.168.1.0/24"
    )
    main = _site_block(caddyfile, "printer.example.ts.net {")
    lan = _site_block(caddyfile, "192.168.1.20, printer.lan {")
    for block in (main, lan):
        assert "import ankerctl_site" in block
    # The rules live once: basic auth in one snippet, the proxy in another, both in ankerctl_site.
    auth = _site_block(caddyfile, "(ankerctl_auth) {")
    proxy = _site_block(caddyfile, "(ankerctl_proxy) {")
    site = _site_block(caddyfile, "(ankerctl_site) {")
    assert "basic_auth @protected" in auth and "header X-Api-Key *" in auth
    assert (
        "replace apikey REDACTED" in proxy and "request_body /api/files/local" in proxy
    )
    assert "import ankerctl_auth" in site and "import ankerctl_proxy" in site


def test_lan_site_uses_the_local_ca_and_refuses_other_networks(prov, monkeypatch):
    caddyfile = _render_with_lan(prov, monkeypatch, ["192.168.1.20"], "192.168.1.0/24")
    lan = _site_block(caddyfile, "192.168.1.20 {")
    assert "tls internal" in lan
    assert "@outside_lan not remote_ip 192.168.1.0/24" in lan
    assert lan.index("abort @outside_lan") < lan.index("import ankerctl_site")
    main = _site_block(caddyfile, "printer.example.ts.net {")
    assert "tls internal" not in main and "remote_ip" not in main


def test_lan_site_is_recorded_so_a_rerun_keeps_it(prov, monkeypatch, tmp_path):
    caddyfile = _render_with_lan(
        prov, monkeypatch, ["192.168.1.20", "printer.lan"], "192.168.1.0/24"
    )
    path = tmp_path / "Caddyfile"
    path.write_text(caddyfile)
    assert prov.default_lan_site(path) == (
        ("192.168.1.20", "printer.lan"),
        "192.168.1.0/24",
    )
    assert prov.default_hostname(path) == "printer.example.ts.net"


def test_no_recorded_lan_site(prov, tmp_path):
    assert prov.default_lan_site(tmp_path / "missing") == ((), None)
    path = tmp_path / "Caddyfile"
    path.write_text("printer.example.ts.net {\n}\n")
    assert prov.default_lan_site(path) == ((), None)


@pytest.mark.parametrize(
    ("addresses", "cidr"),
    [
        (["192.168.1.20"], "0.0.0.0/0"),  # the whole internet
        (["203.0.113.5"], "203.0.113.0/24"),  # public range
        (
            ["192.168.1.20"],
            "192.168.0.0/8",
        ),  # wider than any private range: not private
        (["10.0.0.5"], "192.168.1.0/24"),  # address outside the allowed network
        (["https://192.168.1.20"], "192.168.1.0/24"),  # a URL, not an address
        (["printer.lan;"], "192.168.1.0/24"),  # Caddyfile syntax smuggled in a name
        ([], "192.168.1.0/24"),
        (["192.168.1.20"], "not-a-network"),
    ],
)
def test_lan_site_rejects_unsafe_input(prov, addresses, cidr):
    with pytest.raises(ValueError):
        prov.validate_lan_site(addresses, cidr)


def test_lan_site_accepts_private_addresses_and_names(prov):
    assert prov.validate_lan_site(
        ["192.168.1.20", "Printer.LAN"], "192.168.1.0/24"
    ) == (
        ("192.168.1.20", "printer.lan"),
        "192.168.1.0/24",
    )
    assert prov.validate_lan_site(["10.1.2.3"], "10.1.2.0/24") == (
        ("10.1.2.3",),
        "10.1.2.0/24",
    )


def test_lan_site_options(prov):
    args = prov.parse_args(
        ["--lan-site", "192.168.1.20,printer.lan", "--lan-cidr", "192.168.1.0/24"]
    )
    assert (
        args.lan_site == "192.168.1.20,printer.lan"
        and args.lan_cidr == "192.168.1.0/24"
    )
    assert prov.parse_args(["--no-lan-site"]).no_lan_site is True


# --- publishing Caddy's local CA root (runs as root, reads a caddy-writable directory) -------

_CERT = (
    "-----BEGIN CERTIFICATE-----\n"
    "MIIBszCCAVmgAwIBAgIQGh5vQzXl9F5+ZMpLmpfj1DAKBggqhkjOPQQDAjAwMS4w\n"
    "LAYDVQQDEyVDYWRkeSBMb2NhbCBBdXRob3JpdHkgLSAyMDI2IEVDQyBSb290MB4X\n"
    "DTI2MTIxMTAwMDAwMFoXDTM2MTAyMDAwMDAwMFowMDEuMCwGA1UEAxMlQ2FkZHkg\n"
    "TG9jYWwgQXV0aG9yaXR5IC0gMjAyNiBFQ0MgUm9vdDBZMBMGByqGSM49AgEGCCqG\n"
    "SM49AwEHA0IABHmJ6uYlx2Y0C9i2xGqU1n3wF2b1oQ1rF6sA4A3yZ1QF8b8n1wqk\n"
    "-----END CERTIFICATE-----\n"
)


def test_ca_root_reader_accepts_only_pem_certificates(prov, tmp_path):
    good = tmp_path / "root.crt"
    good.write_text(_CERT)
    assert prov.read_ca_root(good) == _CERT
    for bad in ("root:$y$j9T$hash:20000:0:99999:7:::\n", _CERT + "trailing junk\n", ""):
        good.write_text(bad)
        with pytest.raises(ValueError):
            prov.read_ca_root(good)


def test_ca_root_reader_refuses_symlinks_and_odd_files(prov, tmp_path):
    secret = tmp_path / "shadow"
    secret.write_text("root:secret\n")
    link = tmp_path / "root.crt"
    link.symlink_to(secret)
    with pytest.raises(ValueError):
        prov.read_ca_root(link)
    big = tmp_path / "big.crt"
    big.write_text(_CERT * 200)
    with pytest.raises(ValueError):
        prov.read_ca_root(big)
    with pytest.raises(ValueError):
        prov.read_ca_root(tmp_path)


@pytest.mark.parametrize("lan", [False, True])
def test_ts_net_site_always_takes_its_certificate_from_tailscale(
    prov, monkeypatch, lan
):
    # With a second site using `tls internal`, Caddy stopped adding the Tailscale certificate
    # manager implicitly and tried ACME for the tailnet name, which fails (seen 2026-12-11).
    if lan:
        caddyfile = _render_with_lan(
            prov, monkeypatch, ["192.168.1.20"], "192.168.1.0/24"
        )
    else:
        caddyfile = _render_caddyfile(prov, monkeypatch)
    main = _site_block(caddyfile, "printer.example.ts.net {")
    assert "get_certificate tailscale" in main


# --- LAN site options: ankerctl's own sign-in, and a name-constrained LAN CA --------------------


def _render_lan_opts(prov, monkeypatch, version="1.15.0", **kw):
    written = {}
    checkout = Path(tempfile.mkdtemp())
    (checkout / "pyproject.toml").write_text(
        f'[project]\nname = "ankerctl"\nversion = "{version}"\n'
    )
    monkeypatch.setattr(prov, "add_apt_repo", lambda *a, **k: None)
    monkeypatch.setattr(prov, "apt_install", lambda *a, **k: None)
    monkeypatch.setattr(
        prov,
        "write_file",
        lambda ctx, path, content, **k: written.update({str(path): content}),
    )
    monkeypatch.setattr(prov, "run", lambda *a, **k: "")
    prov.t_caddy(
        prov.Context(
            assume_yes=True,
            dry_run=True,
            hostname="printer.example.ts.net",
            ankerctl_dir=checkout,
            lan_addresses=("192.168.1.20",),
            lan_cidr="192.168.1.0/24",
            **kw,
        )
    )
    return written["/etc/caddy/Caddyfile"]


def test_lan_auth_ankerctl_drops_basic_auth_on_the_lan_site_only(prov, monkeypatch):
    caddyfile = _render_lan_opts(prov, monkeypatch, lan_auth="ankerctl")
    lan = _site_block(caddyfile, "192.168.1.20 {")
    main = _site_block(caddyfile, "printer.example.ts.net {")
    assert "import ankerctl_proxy" in lan and "import ankerctl_site" not in lan
    assert "basic_auth" not in lan
    assert "import ankerctl_site" in main  # the Tailscale site keeps basic auth
    assert lan.index("abort @outside_lan") < lan.index("import ankerctl_proxy")
    assert "auth=ankerctl" in caddyfile


def test_lan_auth_ankerctl_needs_ankerctl_1_12(prov, monkeypatch):
    caddyfile = _render_lan_opts(
        prov, monkeypatch, version="1.11.2", lan_auth="ankerctl"
    )
    lan = _site_block(caddyfile, "192.168.1.20 {")
    assert "import ankerctl_site" in lan and "auth=basic" in caddyfile


def test_lan_ca_pi_serves_the_pis_own_certificate(prov, monkeypatch):
    caddyfile = _render_lan_opts(prov, monkeypatch, lan_ca="pi")
    lan = _site_block(caddyfile, "192.168.1.20 {")
    assert "tls /etc/caddy/lan-tls/leaf.crt /etc/caddy/lan-tls/leaf.key" in lan
    assert "tls internal" not in lan and "ca=pi" in caddyfile


def test_lan_options_are_recorded(prov, monkeypatch, tmp_path):
    path = tmp_path / "Caddyfile"
    path.write_text(
        _render_lan_opts(prov, monkeypatch, lan_auth="ankerctl", lan_ca="pi")
    )
    assert prov.default_lan_options(path) == ("ankerctl", "pi")
    assert prov.default_lan_site(path) == (("192.168.1.20",), "192.168.1.0/24")
    old = tmp_path / "old"
    old.write_text(
        "# lan-site: 192.168.1.20 from 192.168.1.0/24\nprinter.example.ts.net {\n}\n"
    )
    assert prov.default_lan_options(old) == (None, None)
    assert prov.default_lan_site(old) == (("192.168.1.20",), "192.168.1.0/24")


def test_lan_option_flags(prov):
    args = prov.parse_args(["--lan-auth", "ankerctl", "--lan-ca", "pi"])
    assert (args.lan_auth, args.lan_ca) == ("ankerctl", "pi")
    with pytest.raises(SystemExit):
        prov.parse_args(["--lan-auth", "none"])


def test_lan_ca_config_constrains_names(prov):
    cfg = prov.lan_ca_config(["192.168.1.20", "printer.lan"])
    assert "basicConstraints = critical, CA:TRUE, pathlen:0" in cfg
    assert (
        "nameConstraints = critical, permitted;IP:192.168.1.20/255.255.255.255, "
        "permitted;DNS:printer.lan" in cfg
    )
    leaf = prov.lan_leaf_config(["192.168.1.20", "printer.lan"])
    assert "subjectAltName = IP:192.168.1.20, DNS:printer.lan" in leaf
    assert "extendedKeyUsage = serverAuth" in leaf


def _openssl(*args, cwd):
    import subprocess

    return subprocess.run(
        ["openssl", *args], check=False, cwd=cwd, capture_output=True, text=True
    )


@pytest.mark.skipif(
    __import__("shutil").which("openssl") is None, reason="needs openssl"
)
def test_lan_ca_signs_only_for_the_lan_names(prov, monkeypatch, tmp_path):
    monkeypatch.setattr(prov, "write_file", lambda *a, **k: False)
    tls = tmp_path / "lan-tls"
    ctx = prov.Context(assume_yes=True)
    assert prov.ensure_lan_tls(ctx, ("192.168.1.20", "printer.lan"), tls_dir=tls)
    ca, leaf = tls / "ca.crt", tls / "leaf.crt"
    assert (
        _openssl("verify", "-CAfile", str(ca), str(leaf), cwd=tmp_path).returncode == 0
    )
    assert oct((tls / "ca.key").stat().st_mode & 0o777) == "0o600"

    # A certificate for any other name, signed with the same CA key, must not verify.
    for san in ("DNS:bank.example", "IP:192.168.1.21"):
        (tmp_path / "x.cnf").write_text(f"[x]\nsubjectAltName = {san}\n")
        _openssl(
            "genpkey",
            "-algorithm",
            "EC",
            "-pkeyopt",
            "ec_paramgen_curve:P-256",
            "-out",
            "x.key",
            cwd=tmp_path,
        )
        _openssl(
            "req",
            "-new",
            "-key",
            "x.key",
            "-subj",
            "/CN=x",
            "-out",
            "x.csr",
            cwd=tmp_path,
        )
        _openssl(
            "x509",
            "-req",
            "-in",
            "x.csr",
            "-CA",
            str(ca),
            "-CAkey",
            str(tls / "ca.key"),
            "-set_serial",
            "7",
            "-days",
            "30",
            "-extfile",
            "x.cnf",
            "-extensions",
            "x",
            "-out",
            "x.crt",
            cwd=tmp_path,
        )
        rogue = _openssl("verify", "-CAfile", str(ca), "x.crt", cwd=tmp_path)
        assert rogue.returncode != 0, san
        assert "subtree" in rogue.stdout + rogue.stderr

    # A re-run with the same names changes nothing; new names make a new CA.
    before = ca.read_bytes()
    assert not prov.ensure_lan_tls(ctx, ("192.168.1.20", "printer.lan"), tls_dir=tls)
    assert ca.read_bytes() == before
    assert prov.ensure_lan_tls(ctx, ("192.168.1.30",), tls_dir=tls)
    assert ca.read_bytes() != before


def test_lan_ca_pi_does_not_publish_caddys_unconstrained_root(prov, monkeypatch):
    published = []
    monkeypatch.setattr(prov, "publish_local_ca_root", lambda ctx: published.append(1))
    _render_lan_opts(prov, monkeypatch, lan_ca="pi")
    assert published == []
    _render_lan_opts(prov, monkeypatch, lan_ca="caddy")
    assert published == [1]


# --- automatic renewal of the LAN certificate ------------------------------------------------


def test_lan_ca_pi_installs_a_weekly_renewal_timer(prov, monkeypatch):
    written = {}
    calls = []
    checkout = Path(tempfile.mkdtemp())
    (checkout / "pyproject.toml").write_text(
        '[project]\nname = "ankerctl"\nversion = "1.15.0"\n'
    )
    monkeypatch.setattr(prov, "add_apt_repo", lambda *a, **k: None)
    monkeypatch.setattr(prov, "apt_install", lambda *a, **k: None)

    def fake_write(ctx, path, content, **kw):
        written[str(path)] = (content, kw)
        return True

    monkeypatch.setattr(prov, "write_file", fake_write)
    monkeypatch.setattr(prov, "run", lambda ctx, cmd, **k: calls.append(cmd) or "")
    prov.t_caddy(
        prov.Context(
            assume_yes=True,
            dry_run=True,
            hostname="printer.example.ts.net",
            ankerctl_dir=checkout,
            lan_addresses=("192.168.1.20",),
            lan_cidr="192.168.1.0/24",
            lan_ca="pi",
        )
    )
    script, script_kw = written[str(prov.LAN_RENEW_SCRIPT)]
    assert script_kw == {
        "mode": 0o755,
        "owner": "root:root",
    }  # root never runs a user's copy
    assert "def renew_lan_cert" in script
    service, _ = written[str(prov.LAN_RENEW_SERVICE)]
    assert (
        f"ExecStart=/usr/bin/python3 {prov.LAN_RENEW_SCRIPT} --yes --renew-lan-cert"
        in service
    )
    assert "ProtectSystem=strict" in service and "ReadWritePaths=/etc/caddy" in service
    timer, _ = written[str(prov.LAN_RENEW_TIMER)]
    assert "OnCalendar=weekly" in timer and "Persistent=true" in timer
    assert ["systemctl", "enable", "--now", "ankerctl-lan-cert.timer"] in calls


def test_renewal_reloads_caddy_only_when_a_certificate_was_issued(
    prov, monkeypatch, tmp_path
):
    caddyfile = tmp_path / "Caddyfile"
    caddyfile.write_text(
        "# lan-site: 192.168.1.20 from 192.168.1.0/24 auth=basic ca=pi\n"
    )
    monkeypatch.setattr(prov, "CADDYFILE", caddyfile)
    calls = []
    monkeypatch.setattr(prov, "run", lambda ctx, cmd, **k: calls.append(cmd) or "")
    seen = []
    for issued in (False, True):
        monkeypatch.setattr(
            prov,
            "ensure_lan_tls",
            lambda ctx, addrs, issued=issued: seen.append(addrs) or issued,
        )
        assert prov.renew_lan_cert(prov.Context(assume_yes=True)) == 0
    assert seen == [("192.168.1.20",), ("192.168.1.20",)]
    assert calls == [["systemctl", "reload", "caddy"]]


def test_renewal_does_nothing_without_the_pis_own_ca(prov, monkeypatch, tmp_path):
    caddyfile = tmp_path / "Caddyfile"
    caddyfile.write_text(
        "# lan-site: 192.168.1.20 from 192.168.1.0/24 auth=basic ca=caddy\n"
    )
    monkeypatch.setattr(prov, "CADDYFILE", caddyfile)
    monkeypatch.setattr(
        prov, "ensure_lan_tls", lambda *a: pytest.fail("must not issue")
    )
    assert prov.renew_lan_cert(prov.Context(assume_yes=True)) == 0


@pytest.mark.skipif(
    __import__("shutil").which("openssl") is None, reason="needs openssl"
)
@pytest.mark.parametrize(
    ("lan", "rogue"),
    [
        (("192.168.1.20",), "DNS:bank.example"),  # IP-only CA: no DNS name at all
        (("192.168.1.20",), "IP:fd00::1"),  # IPv4-only CA: no IPv6 address
        (("printer.lan",), "IP:192.168.1.20"),  # name-only CA: no IP address
        (("printer.lan",), "DNS:bank.example"),
        (("192.168.1.20",), "email:a@bank.example"),
        (("192.168.1.20",), "URI:https://bank.example/"),
    ],
)
def test_lan_ca_constrains_every_name_type(prov, monkeypatch, tmp_path, lan, rogue):
    monkeypatch.setattr(prov, "write_file", lambda *a, **k: False)
    tls = tmp_path / "lan-tls"
    prov.ensure_lan_tls(prov.Context(assume_yes=True), lan, tls_dir=tls)
    ca = tls / "ca.crt"
    (tmp_path / "x.cnf").write_text(f"[x]\nsubjectAltName = {rogue}\n")
    for args in (
        (
            "genpkey",
            "-algorithm",
            "EC",
            "-pkeyopt",
            "ec_paramgen_curve:P-256",
            "-out",
            "x.key",
        ),
        ("req", "-new", "-key", "x.key", "-subj", "/CN=x", "-out", "x.csr"),
        (
            "x509",
            "-req",
            "-in",
            "x.csr",
            "-CA",
            str(ca),
            "-CAkey",
            str(tls / "ca.key"),
            "-set_serial",
            "9",
            "-days",
            "30",
            "-extfile",
            "x.cnf",
            "-extensions",
            "x",
            "-out",
            "x.crt",
        ),
    ):
        assert _openssl(*args, cwd=tmp_path).returncode == 0, args
    result = _openssl("verify", "-CAfile", str(ca), "x.crt", cwd=tmp_path)
    assert result.returncode != 0, f"{rogue} verified under a CA for {lan}"


@pytest.mark.skipif(
    __import__("shutil").which("openssl") is None, reason="needs openssl"
)
@pytest.mark.parametrize(
    "lan",
    [
        ("192.168.1.20",),
        ("printer.lan",),
        ("fd00::20",),
        ("192.168.1.20", "printer.lan"),
    ],
)
def test_lan_leaf_verifies_under_its_constrained_ca(prov, monkeypatch, tmp_path, lan):
    monkeypatch.setattr(prov, "write_file", lambda *a, **k: False)
    tls = tmp_path / "lan-tls"
    prov.ensure_lan_tls(prov.Context(assume_yes=True), lan, tls_dir=tls)
    result = _openssl(
        "verify", "-CAfile", str(tls / "ca.crt"), str(tls / "leaf.crt"), cwd=tmp_path
    )
    assert result.returncode == 0, result.stdout + result.stderr


@pytest.mark.parametrize("issued", [True, False])
def test_caddy_reloads_when_only_the_lan_certificate_changed(prov, monkeypatch, issued):
    calls = []
    checkout = Path(tempfile.mkdtemp())
    (checkout / "pyproject.toml").write_text(
        '[project]\nname = "ankerctl"\nversion = "1.15.0"\n'
    )
    monkeypatch.setattr(prov, "add_apt_repo", lambda *a, **k: None)
    monkeypatch.setattr(prov, "apt_install", lambda *a, **k: None)
    monkeypatch.setattr(
        prov, "write_file", lambda *a, **k: False
    )  # Caddyfile unchanged
    monkeypatch.setattr(prov, "ensure_lan_tls", lambda ctx, addrs: issued)
    monkeypatch.setattr(prov, "install_lan_renewal", lambda ctx: None)
    monkeypatch.setattr(prov, "run", lambda ctx, cmd, **k: calls.append(cmd) or "")
    prov.t_caddy(
        prov.Context(
            assume_yes=True,
            dry_run=True,
            hostname="printer.example.ts.net",
            ankerctl_dir=checkout,
            lan_addresses=("192.168.1.20",),
            lan_cidr="192.168.1.0/24",
            lan_ca="pi",
        )
    )
    assert (["systemctl", "reload", "caddy"] in calls) is issued


@pytest.mark.skipif(
    __import__("shutil").which("openssl") is None, reason="needs openssl"
)
def test_lan_tls_permissions_ignore_a_strict_umask(prov, monkeypatch, tmp_path):
    import os

    monkeypatch.setattr(prov, "write_file", lambda *a, **k: False)
    tls = tmp_path / "lan-tls"
    old = os.umask(0o077)
    try:
        prov.ensure_lan_tls(
            prov.Context(assume_yes=True), ("192.168.1.20",), tls_dir=tls
        )
    finally:
        os.umask(old)
    mode = {p.name: oct(p.stat().st_mode & 0o777) for p in (tls, *tls.iterdir())}
    assert mode["lan-tls"] == "0o750"  # Caddy (group) must traverse it
    assert mode["leaf.key"] == "0o640" and mode["ca.key"] == "0o600"
    assert mode["leaf.crt"] == "0o644"


def test_a_failed_reload_is_retried_until_it_succeeds(prov, monkeypatch, tmp_path):
    caddyfile = tmp_path / "Caddyfile"
    caddyfile.write_text(
        "# lan-site: 192.168.1.20 from 192.168.1.0/24 auth=basic ca=pi\n"
    )
    tls = tmp_path / "lan-tls"
    tls.mkdir()
    monkeypatch.setattr(prov, "CADDYFILE", caddyfile)
    monkeypatch.setattr(prov, "LAN_TLS_DIR", tls)
    issued = [True, False, False]

    def fake_issue(ctx, addrs):
        if issued.pop(0):
            (tls / "reload-pending").touch()
            return True
        return False

    monkeypatch.setattr(prov, "ensure_lan_tls", fake_issue)
    outcomes = [prov.TaskError("caddy rejected the config"), None]
    reloads = []

    def fake_run(ctx, cmd, check=True, **k):
        reloads.append((cmd, check))
        outcome = outcomes.pop(0)
        if outcome is not None and check:
            raise outcome
        return ""

    monkeypatch.setattr(prov, "run", fake_run)
    ctx = prov.Context(assume_yes=True)
    assert (
        prov.renew_lan_cert(ctx) == 1
    )  # issued, reload failed: the unit fails visibly
    assert (tls / "reload-pending").exists()
    assert (
        prov.renew_lan_cert(ctx) == 0
    )  # nothing new issued, but the reload is retried
    assert not (tls / "reload-pending").exists()
    assert reloads == [(["systemctl", "reload", "caddy"], True)] * 2
    assert prov.renew_lan_cert(ctx) == 0  # nothing pending: no reload
    assert len(reloads) == 2
