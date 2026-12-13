"""Tests for the opt-in local MQTT broker (phase 8, ADR 0011): the printer AP, its DNS/DHCP and
time, Mosquitto, the AP firewall rules, the ankerctl env lines and the one-step switch-back.

The default run must not change at all: the task list and /etc/ankerctl.env are compared with
golden copies captured from v1.17.0. Rendered configs are checked as text and, where the tool
is installed locally, by the tool itself (dnsmasq --test, chronyd -p, a real Mosquitto with
TLS and password logins). No root, apt, systemd or network access is needed.
"""

import argparse
import configparser
import contextlib
import importlib.util
import io
import ipaddress
import os
import shutil
import socket
import subprocess
import sys
import time
import types
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "deploy" / "provision_ankerctl_host.py"
GOLDEN = Path(__file__).resolve().parent / "golden"
BROKER_TASK_NAMES = [
    "printer-firewall",
    "printer-nat",
    "printer-ap",
    "printer-dns",
    "printer-time",
    "mosquitto",
]


def _tool(name):
    """`name` on PATH or in /usr/sbin (where Debian and Ubuntu install the daemons)."""
    found = shutil.which(name)
    if not found and os.access(f"/usr/sbin/{name}", os.X_OK):
        found = f"/usr/sbin/{name}"
    return found


def _missing(tool):
    """Skip without the tool, unless CI asks for every validator (then fail loudly)."""
    if os.environ.get("ANKERCTL_TEST_REQUIRE_TOOLS") == "1":
        pytest.fail(f"{tool} is required here (ANKERCTL_TEST_REQUIRE_TOOLS=1)")
    pytest.skip(f"{tool} not installed")


@pytest.fixture(scope="module")
def prov():
    spec = importlib.util.spec_from_file_location("provision_local_broker", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    yield module
    sys.modules.pop(spec.name, None)


def _args(prov, argv):
    return prov.parse_args(argv)


def _state(prov, **kw):
    kw.setdefault("psk", "test-passphrase-1")
    return prov.BrokerState(**kw)


@pytest.fixture
def env(prov, monkeypatch, tmp_path):
    """t_ankerctl_env writing to a temporary file with fixed secrets (the golden's)."""
    path = tmp_path / "ankerctl.env"
    path.write_text(
        "FLASK_SECRET_KEY=golden-flask-secret\nANKERCTL_API_KEY=golden-api-key\n"
    )
    monkeypatch.setattr(prov, "ENV_FILE", path)

    def fake_write(ctx, target, content, **kw):
        if target.exists() and target.read_text() == content:
            return False
        target.write_text(content)
        return True

    monkeypatch.setattr(prov, "write_file", fake_write)
    monkeypatch.setattr(prov, "ensure_service_dir", lambda ctx, p: None)

    def run_task(**kw):
        with contextlib.redirect_stdout(io.StringIO()):
            prov.t_ankerctl_env(
                prov.Context(
                    assume_yes=True, captures_dir=Path("/srv/golden/captures"), **kw
                )
            )
        return path.read_text()

    return run_task


# --- The default run does not change ----------------------------------------------------------


def test_the_default_task_list_is_unchanged(prov, capsys):
    assert prov.main(["--list"]) == 0
    assert capsys.readouterr().out == (GOLDEN / "task-list.default").read_text()
    assert not set(BROKER_TASK_NAMES) & set(prov.TASKS)


def test_the_default_selection_has_no_broker_task(prov):
    names = [t.name for t in prov.select_tasks(_args(prov, []))]
    assert names == list(prov.TASKS)


def test_the_default_env_file_is_byte_identical_to_v1_17(env):
    assert env() == (GOLDEN / "ankerctl.env.default").read_text()


def test_the_default_env_has_no_broker_setting(env):
    assert "ANKERCTL_MQTT" not in env()


@pytest.mark.parametrize(
    "argv",
    [
        ["--printer-ap-ssid", "x"],
        ["--printer-mac", "02:00:00:00:00:01"],
        ["--broker-printer-auth", "anonymous"],
    ],
)
def test_broker_options_need_local_broker(prov, monkeypatch, argv):
    ran = []
    monkeypatch.setattr(prov, "select_tasks", lambda args: ran.append(args) or [])
    assert prov.main(["--dry-run", *argv]) == 2
    assert ran == []


def test_only_cannot_name_a_broker_task_without_local_broker(prov, capsys):
    with pytest.raises(SystemExit) as exc:
        prov.select_tasks(_args(prov, ["--only", "mosquitto"]))
    assert exc.value.code == 2
    assert "--local-broker" in capsys.readouterr().err


def test_local_and_cloud_broker_are_exclusive(prov):
    with pytest.raises(SystemExit):
        _args(prov, ["--local-broker", "--cloud-broker"])


# --- Task selection with --local-broker -------------------------------------------------------


def test_local_broker_inserts_its_tasks_before_ankerctl_env(prov):
    names = [t.name for t in prov.select_tasks(_args(prov, ["--local-broker"]))]
    at = names.index("ankerctl-env")
    # the firewall task moves ahead of them: SSH allowed and ufw enabled (with
    # --enable-firewall) before the AP exists and before the anonymous-listener check (Codex)
    group = ["firewall"] + BROKER_TASK_NAMES
    assert names[at - len(group) : at] == group
    rest = [n for n in prov.TASKS if n != "firewall"]
    assert [n for n in names if n not in group] == rest


def test_a_fresh_anonymous_run_reaches_the_broker(prov, monkeypatch):
    """Fresh host, ufw inactive and without rules, --broker-printer-auth anonymous
    --enable-firewall: the firewall task enables ufw before mosquitto checks it (Codex, #36)."""
    names = [
        t.name
        for t in prov.select_tasks(
            _args(prov, ["--local-broker", "--broker-printer-auth", "anonymous"])
        )
    ]
    assert names.index("firewall") < names.index("printer-firewall")
    assert names.index("printer-firewall") < names.index("printer-ap")
    assert names.index("printer-firewall") < names.index("mosquitto")


def test_only_selects_broker_tasks_with_local_broker(prov):
    args = _args(
        prov, ["--local-broker", "--only", "mosquitto,ankerctl-env,printer-ap"]
    )
    assert [t.name for t in prov.select_tasks(args)] == [
        "printer-ap",
        "mosquitto",
        "ankerctl-env",
    ]


def test_list_with_local_broker_names_the_opt_in_tasks(prov, capsys):
    assert prov.main(["--list", "--local-broker"]) == 0
    out = capsys.readouterr().out
    assert out.startswith((GOLDEN / "task-list.default").read_text())
    for name in BROKER_TASK_NAMES:
        assert f"  {name} " in out


def test_cloud_broker_runs_its_fixed_steps(prov, monkeypatch):
    seen = []
    monkeypatch.setattr(prov.os, "geteuid", lambda: 0)

    def fake_func(name):
        return lambda ctx: seen.append((name, ctx.cloud_broker))

    monkeypatch.setattr(
        prov,
        "CLOUD_BROKER_TASK",
        prov.Task("cloud-broker", "s", fake_func("cloud-broker")),
    )
    for name in ("ankerctl-env", "ankerctl-service"):
        monkeypatch.setitem(prov.TASKS, name, prov.Task(name, "s", fake_func(name)))
    assert prov.main(["--cloud-broker", "--yes"]) == 0
    assert seen == [
        ("cloud-broker", True),
        ("ankerctl-env", True),
        ("ankerctl-service", True),
    ]


def test_cloud_broker_refuses_only_and_skip(prov):
    assert prov.main(["--cloud-broker", "--dry-run", "--only", "caddy"]) == 2
    assert prov.main(["--cloud-broker", "--dry-run", "--skip", "caddy"]) == 2


# --- ankerctl env lines -----------------------------------------------------------------------


def _set_lines(text):
    return dict(
        line.split("=", 1)
        for line in text.splitlines()
        if line and not line.startswith("#") and "=" in line
    )


def test_local_broker_renders_the_broker_settings(prov, env):
    values = _set_lines(env(local_broker=True))
    assert values["ANKERCTL_MQTT_BROKER"] == "local"
    # the fork's names (cli/broker.py, PR #102): ANKERCTL_MQTT_LOCAL_*
    assert values["ANKERCTL_MQTT_LOCAL_HOST"] == "127.0.0.1"
    assert values["ANKERCTL_MQTT_LOCAL_PORT"] == "8789"
    assert values["ANKERCTL_MQTT_LOCAL_CA_CERT"] == str(prov.BROKER_CA_CERT)
    assert values["ANKERCTL_MQTT_LOCAL_USERNAME"] == "ankerctl"
    assert values["ANKERCTL_MQTT_LOCAL_PASSWORD_FILE"] == str(
        prov.ANKERCTL_BROKER_PASSWORD_FILE
    )
    assert (
        "ANKERCTL_MQTT_CA_CERT" not in values
    )  # that one is the cloud path's override
    assert set(prov.BROKER_ENV_KEYS) <= set(values)


def test_the_broker_setting_is_kept_on_a_rerun_and_dropped_by_cloud_broker(env):
    env(local_broker=True)
    assert _set_lines(env())["ANKERCTL_MQTT_BROKER"] == "local"
    back = env(cloud_broker=True)
    assert back == (GOLDEN / "ankerctl.env.default").read_text()


def test_the_broker_block_changes_nothing_else(env):
    local = env(local_broker=True).splitlines()
    default = (GOLDEN / "ankerctl.env.default").read_text().splitlines()
    added = [line for line in local if line not in default]
    assert all(line == "" or line.startswith(("#", "ANKERCTL_MQTT_")) for line in added)
    assert [line for line in default if line not in local] == []


# --- Validation and recorded settings ---------------------------------------------------------


@pytest.mark.parametrize(
    "value",
    [
        "8.8.8.1/24",
        "10.207.0.0/24",
        "10.207.0.255/24",
        "10.0.0.1/8",
        "10.1.1.1/30",
        "x",
    ],
)
def test_bad_ap_addresses_are_refused(prov, value):
    with pytest.raises(ValueError):
        prov.validate_ap_address(value)


def test_the_default_ap_address_is_valid(prov):
    iface = prov.validate_ap_address(prov.DEFAULT_AP_ADDRESS)
    assert iface.network.prefixlen == 24 and iface.network.is_private


@pytest.mark.parametrize("bad", ["", " lead", "x" * 33, "tab\there"])
def test_bad_ssids_are_refused(prov, bad):
    with pytest.raises(ValueError):
        prov.validate_ssid(bad)


@pytest.mark.parametrize("bad", ["short", "x" * 64, "café-café-x"])
def test_bad_passphrases_are_refused_without_echo(prov, bad):
    with pytest.raises(ValueError) as exc:
        prov.validate_psk(bad)
    assert bad not in str(exc.value)


@pytest.mark.parametrize("bad", [0, 12, 14, "six"])
def test_channels_are_2_4_ghz_everywhere(prov, bad):
    with pytest.raises(ValueError):
        prov.validate_channel(bad)


def test_mac_addresses_are_normalised(prov):
    assert prov.validate_mac("02-AB-00-00-00-01") == "02:ab:00:00:00:01"
    with pytest.raises(ValueError):
        prov.validate_mac("02:ab:00:00:00")


@pytest.mark.parametrize(
    "text", ["nocolon", ":pw", "user:", "us er:pw", "a:b\nc:d", "user:p\x01w"]
)
def test_bad_printer_credentials_are_refused_without_echo(prov, text):
    with pytest.raises(ValueError) as exc:
        prov.validate_mqtt_credentials(text)
    assert "pw" not in str(exc.value)


def test_generated_passphrases_are_valid_and_unambiguous(prov):
    psk = prov.generate_psk()
    assert prov.validate_psk(psk) == psk and len(psk) == 20
    assert not set(psk) & set("0O1lI")


def test_resolution_prefers_flags_then_recorded_then_defaults(prov, tmp_path):
    recorded = prov.parse_broker_state(
        prov.render_broker_state(
            _state(
                prov,
                ssid="recorded-ssid",
                channel=11,
                psk="recorded-passphrase",
                printer_user="eufy_fdm_SN0000",
                printer_password="printer:pass",
            )
        )
    )
    st = prov.resolve_broker_state(
        _args(prov, ["--local-broker", "--printer-ap-ssid", "flag-ssid"]), recorded
    )
    assert (st.ssid, st.channel, st.psk) == ("flag-ssid", 11, "recorded-passphrase")
    assert (st.printer_user, st.printer_password) == ("eufy_fdm_SN0000", "printer:pass")
    fresh = prov.resolve_broker_state(_args(prov, ["--local-broker"]), {})
    assert fresh.ssid == prov.DEFAULT_AP_SSID and fresh.interface == "wlan0"
    assert str(fresh.address) == prov.DEFAULT_AP_ADDRESS
    assert prov.validate_psk(fresh.psk) and fresh.printer_auth == "password"


def test_passphrase_and_credentials_come_from_files(prov, tmp_path):
    psk = tmp_path / "psk"
    psk.write_text("from-a-file-123\n")
    creds = tmp_path / "creds"
    creds.write_text("eufy_fdm_SN0000:s3cret\n")
    st = prov.resolve_broker_state(
        _args(
            prov,
            [
                "--local-broker",
                "--printer-ap-psk-file",
                str(psk),
                "--broker-printer-credentials",
                str(creds),
            ],
        ),
        {},
    )
    assert st.psk == "from-a-file-123"
    assert (st.printer_user, st.printer_password) == ("eufy_fdm_SN0000", "s3cret")


def test_the_state_file_round_trips(prov):
    st = _state(
        prov,
        printer_mac="02:00:00:00:00:01",
        printer_auth="anonymous",
        printer_user="eufy_fdm_SN0000",
        printer_password="p=w",
    )
    again = prov.resolve_broker_state(
        argparse.Namespace(), prov.parse_broker_state(prov.render_broker_state(st))
    )
    assert again == st


def test_dhcp_range_and_reserved_printer_address(prov):
    st = _state(prov)
    assert st.dhcp_range() == ("10.207.0.11", "10.207.0.51")
    assert st.printer_ip == "10.207.0.11"
    small = _state(prov, address=ipaddress.IPv4Interface("10.9.9.1/28"))
    first, last = small.dhcp_range()
    assert ipaddress.ip_address(first) < ipaddress.ip_address(last)
    assert ipaddress.ip_address(last) in small.network


# --- Rendered configs -------------------------------------------------------------------------


def test_the_ap_profile_is_wpa2_manual_ipv4_without_nat(prov):
    text = prov.nm_ap_keyfile(_state(prov, printer_mac="02:00:00:00:00:01"))
    cfg = configparser.ConfigParser(interpolation=None)
    cfg.read_string(text)
    assert cfg["connection"]["type"] == "wifi"
    assert cfg["connection"]["interface-name"] == "wlan0"
    assert cfg["wifi"]["mode"] == "ap" and cfg["wifi"]["band"] == "bg"
    assert cfg["wifi"]["channel"] == "6" and cfg["wifi"]["ssid"] == "ankerctl-printer"
    sec = cfg["wifi-security"]
    assert sec["key-mgmt"] == "wpa-psk" and sec["proto"] == "rsn"
    assert sec["pairwise"] == "ccmp" and sec["group"] == "ccmp"
    assert sec["psk"] == "test-passphrase-1"
    # manual, not "shared": no NetworkManager dnsmasq, no forwarding, no NAT
    assert cfg["ipv4"]["method"] == "manual"
    assert cfg["ipv4"]["address1"] == "10.207.0.1/24"
    assert cfg["ipv4"]["never-default"] == "true"
    assert cfg["ipv6"]["method"] == "disabled"
    assert "shared" not in text
    # stable identity across re-runs
    assert prov.nm_ap_keyfile(_state(prov)) == prov.nm_ap_keyfile(_state(prov))


def test_dnsmasq_answers_only_the_anker_and_time_names(prov):
    st = _state(prov, printer_mac="02:00:00:00:00:01")
    text = prov.dnsmasq_conf(st)
    lines = text.splitlines()
    assert "interface=wlan0" in lines and "except-interface=lo" in lines
    assert "bind-dynamic" in lines and "no-resolv" in lines
    assert not [line for line in lines if line.startswith("server=")]
    assert "address=/make-mqtt.ankermake.com/10.207.0.1" in lines
    assert "address=/make-mqtt-eu.ankermake.com/10.207.0.1" in lines
    assert "address=/pool.ntp.org/10.207.0.1" in lines
    assert "address=/#/" in lines  # everything else: NXDOMAIN
    assert "dhcp-option=option:router" in lines  # no gateway
    assert "dhcp-option=option:ntp-server,10.207.0.1" in lines
    assert "dhcp-range=10.207.0.11,10.207.0.51,255.255.255.0,12h" in lines
    assert "dhcp-host=02:00:00:00:00:01,10.207.0.11" in lines
    assert "dhcp-host" not in prov.dnsmasq_conf(_state(prov))


def test_dnsmasq_accepts_the_config(prov, tmp_path):
    dnsmasq = _tool("dnsmasq")
    if not dnsmasq:
        _missing("dnsmasq")
    # On stdin: a confined dnsmasq (AppArmor) may not read files under a temp directory.
    proc = subprocess.run(
        [dnsmasq, "--test", "--conf-file=-"],
        input=prov.dnsmasq_conf(_state(prov, printer_mac="02:00:00:00:00:01")),
        check=False,
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0, proc.stderr
    assert "syntax check OK" in proc.stderr + proc.stdout


def test_the_dnsmasq_unit_checks_the_config_before_starting(prov):
    unit = prov.dnsmasq_unit()
    assert (
        f"ExecStartPre=/usr/sbin/dnsmasq --test --conf-file={prov.DNSMASQ_CONF}" in unit
    )
    assert "--keep-in-foreground" in unit and "Restart=on-failure" in unit


def test_chrony_serves_the_ap_subnet_only(prov):
    text = prov.chrony_drop_in(_state(prov))
    lines = text.splitlines()
    assert "allow 10.207.0.0/24" in lines and "binddevice wlan0" in lines
    assert not [line for line in lines if line.startswith(("server", "pool"))]


def test_chronyd_accepts_the_config(prov, tmp_path):
    chronyd = _tool("chronyd")
    if not chronyd:
        _missing("chronyd")
    conf = tmp_path / "chrony.conf"
    conf.write_text(prov.chrony_drop_in(_state(prov)))
    # A copy of the binary: AppArmor profiles attach by path and keep chronyd out of /tmp.
    copy = tmp_path / "chronyd"
    shutil.copy2(chronyd, copy)
    proc = subprocess.run(
        [str(copy), "-p", "-f", str(conf)], check=False, capture_output=True, text=True
    )
    assert proc.returncode == 0, proc.stderr
    assert "allow 10.207.0.0/24" in proc.stdout


def test_mosquitto_is_tls_only_and_authenticated(prov):
    text = prov.mosquitto_conf(_state(prov))
    lines = text.splitlines()
    assert "allow_anonymous false" in lines and "allow_anonymous true" not in lines
    assert "per_listener_settings false" in lines
    assert [line for line in lines if line.startswith("listener")] == [
        "listener 8789 127.0.0.1",
        "listener 8789 10.207.0.1",
    ]
    assert lines.count("tls_version tlsv1.2") == 2
    assert lines.count(f"certfile {prov.BROKER_TLS_DIR / 'server.crt'}") == 2
    assert f"password_file {prov.BROKER_PASSWD}" in lines
    assert "listener 1883" not in text and "0.0.0.0" not in text


def test_the_anonymous_fallback_is_limited_to_the_ap_listener(prov):
    lines = prov.mosquitto_conf(_state(prov, printer_auth="anonymous")).splitlines()
    assert lines[0] == "per_listener_settings true"
    loop = lines.index("listener 8789 127.0.0.1")
    ap = lines.index("listener 8789 10.207.0.1")
    assert lines[loop + 2] == "allow_anonymous false"
    assert "allow_anonymous true" in lines[ap:]
    assert "allow_anonymous true" not in lines[:ap]


def test_the_acl_has_no_pattern_for_every_client(prov):
    """T-08.2-09 replaced the global `pattern` lines with per-login blocks (see
    test_provision_printer_ap_internet.py); the four printer trees stay the only topics."""
    st = _state(prov, printer_user="eufy_fdm_SN0000", printer_password="pw")
    text = prov.broker_acl(st)
    assert "pattern" not in text and "/+/" not in text
    trees = ("/phone/maker/", "/device/maker/", "/smart/maker/", "/server/maker/")
    topics = [line for line in text.splitlines() if line.startswith("topic")]
    assert topics and all(line.split()[2].startswith(trees) for line in topics)
    anonymous = prov.broker_acl(_state(prov, printer_auth="anonymous"))
    first_user = anonymous.index("user ")
    assert [
        line for line in anonymous[:first_user].splitlines() if line.startswith("topic")
    ] == [f"topic readwrite {tree}#" for tree in trees]


def test_password_lines_use_mosquittos_pbkdf2_format(prov):
    line = prov.mosquitto_password_line("u", "pw", salt=b"\x00" * 12)
    user, _, hashed = line.partition(":")
    _, kind, rounds, salt, digest = hashed.split("$")
    assert (user, kind, rounds, salt) == ("u", "7", "1000", "AAAAAAAAAAAAAAAA")
    assert "pw" not in digest
    assert prov.mosquitto_password_line("u", "pw") != prov.mosquitto_password_line(
        "u", "pw"
    )  # fresh salt


def test_the_broker_certificate_names(prov):
    names = prov.broker_leaf_names(_state(prov))
    assert names == [  # the fork's setup-certs.sh defaults plus the AP address
        "DNS:make-mqtt.ankermake.com",
        "DNS:make-mqtt-eu.ankermake.com",
        "DNS:localhost",
        "IP:127.0.0.1",
        "IP:::1",
        "IP:10.207.0.1",
    ]
    assert "nameConstraints" not in prov.broker_ca_config()


def test_ufw_rules_cover_the_ap_services_and_deny_routing(prov):
    rules = [" ".join(r) for r in prov.printer_ap_ufw_rules(_state(prov), 32768, 60999)]
    net = "10.207.0.0/24"
    expected_ports = {("udp", "67"), ("udp", "53"), ("tcp", "53"), ("udp", "123")}
    expected_ports |= {("tcp", "8789"), ("udp", "32768:60999")}
    found = set()
    for rule in rules:
        words = rule.split()
        if words[0] == "allow":
            assert words[1:4] == ["in", "on", "wlan0"]
            found.add((words[words.index("proto") + 1], words[words.index("port") + 1]))
            assert words[words.index("from") + 1] in (net, "any")
    assert found == expected_ports
    assert any(r.startswith("deny in on wlan0 proto udp from " + net) for r in rules)
    assert "route deny in on wlan0 comment ankerctl printer-ap no routing" in rules
    assert "route deny out on wlan0 comment ankerctl printer-ap no routing" in rules
    assert all("ankerctl printer-ap" in r for r in rules)


def test_no_tailscaled_deny_when_its_port_is_outside_the_range(prov):
    rules = prov.printer_ap_ufw_rules(_state(prov), 49152, 50000)
    assert not [r for r in rules if "41641" in r]


# --- Tasks ------------------------------------------------------------------------------------


def _record(prov, monkeypatch, outputs=None):
    calls = []

    def fake_run(ctx, cmd, check=True, capture=False, **kw):
        calls.append(cmd)
        for prefix, out in (outputs or {}).items():
            if " ".join(cmd).startswith(prefix):
                return out
        return ""

    def fake_probe(cmd):
        return fake_run(None, cmd)

    monkeypatch.setattr(prov, "run", fake_run)
    monkeypatch.setattr(prov, "probe", fake_probe)
    return calls


@pytest.fixture
def files(prov, monkeypatch, tmp_path):
    """Every path the broker tasks write, moved under tmp_path; writes recorded."""
    written = {}

    def fake_write(ctx, target, content, mode=0o644, owner=None):
        written[target] = (content, mode)
        return True

    monkeypatch.setattr(prov, "write_file", fake_write)
    monkeypatch.setattr(prov, "BROKER_STATE_DIR", tmp_path / "state")
    monkeypatch.setattr(prov, "BROKER_STATE_FILE", tmp_path / "state" / "state.env")
    monkeypatch.setattr(prov, "apt_install", lambda ctx, pkgs, **kw: None)
    monkeypatch.setattr(prov, "have_cmd", lambda name: True)
    return written


@pytest.mark.parametrize("dry_run", [False, True])  # the preview refuses it too
def test_the_ap_task_refuses_the_uplink_interface(prov, monkeypatch, files, dry_run):
    _record(
        prov, monkeypatch, {"ip -4 route": "default via 10.0.0.1 dev wlan0 proto dhcp"}
    )
    ctx = prov.Context(assume_yes=True, dry_run=dry_run, broker=_state(prov))
    with pytest.raises(prov.TaskError, match="default route"):
        prov.t_printer_ap(ctx)
    assert files == {}


def test_the_ap_task_refuses_an_overlapping_subnet(prov, monkeypatch, files):
    _record(
        prov,
        monkeypatch,
        {
            "ip -4 route": "default via 192.0.2.1 dev eth0",
            "ip -4 -o addr": "2: eth0    inet 10.207.0.5/16 brd 10.207.255.255 scope global",
        },
    )
    with pytest.raises(prov.TaskError, match="overlaps"):
        prov.t_printer_ap(prov.Context(assume_yes=True, broker=_state(prov)))


def test_the_ap_task_never_prints_the_passphrase(prov, monkeypatch, files, capsys):
    calls = _record(
        prov, monkeypatch, {"ip -4 route": "default via 192.0.2.1 dev eth0"}
    )
    st = _state(prov, psk="never-printed-passphrase")
    prov.t_printer_ap(prov.Context(assume_yes=True, broker=st))
    out = capsys.readouterr()
    assert "never-printed-passphrase" not in out.out + out.err
    assert not any("never-printed-passphrase" in " ".join(c) for c in calls)
    keyfile, mode = files[prov.NM_AP_KEYFILE]
    assert mode == 0o600 and "psk=never-printed-passphrase" in keyfile
    state, state_mode = files[prov.BROKER_STATE_FILE]
    assert state_mode == 0o600 and "AP_PSK=never-printed-passphrase" in state
    assert ["nmcli", "connection", "up", prov.NM_AP_NAME] in calls


def test_broker_tasks_refuse_to_run_without_local_broker(prov):
    with pytest.raises(prov.TaskError, match="--local-broker"):
        prov.t_printer_dns(prov.Context(assume_yes=True))


def test_the_mosquitto_task_writes_hashes_never_passwords(
    prov, monkeypatch, files, capsys
):
    _record(prov, monkeypatch)
    monkeypatch.setattr(prov, "ensure_broker_tls", lambda ctx, st: False)
    monkeypatch.setattr(prov, "install_broker_renewal", lambda ctx: None)
    monkeypatch.setattr(
        prov,
        "ankerctl_broker_account",
        lambda ctx: ("ankerctl", "acct-broker-password"),
    )
    monkeypatch.setattr(prov, "BROKER_PASSWD", Path("/nonexistent/passwd"))
    st = _state(prov, printer_user="eufy_fdm_SN0000", printer_password="printer-secret")
    prov.t_mosquitto(prov.Context(assume_yes=True, broker=st))
    out = capsys.readouterr()
    for secret in ("acct-broker-password", "printer-secret"):
        assert secret not in out.out + out.err
    passwd, mode = files[Path("/nonexistent/passwd")]
    assert mode == 0o600  # T-08.2-09: no group access either
    assert [line.split(":", 1)[0] for line in passwd.splitlines()] == [
        "ankerctl",
        "eufy_fdm_SN0000",
    ]
    assert "printer-secret" not in passwd and "acct-broker-password" not in passwd


def test_ankerctl_gets_its_own_broker_account(prov, monkeypatch, tmp_path, capsys):
    """Its own login (the fork's ANKERCTL_MQTT_LOCAL_*), never the Anker cloud credentials:
    generated once into a file the service user can read, kept on later runs, never printed."""
    path = tmp_path / "ankerctl-mqtt.password"
    monkeypatch.setattr(prov, "ANKERCTL_BROKER_PASSWORD_FILE", path)
    monkeypatch.setattr(
        prov.pwd,
        "getpwnam",
        lambda name: types.SimpleNamespace(
            pw_dir=str(tmp_path), pw_uid=os.getuid(), pw_gid=os.getgid()
        ),
    )
    monkeypatch.setattr(prov.os, "geteuid", lambda: 1000)  # no chown in the test
    user, password = prov.ankerctl_broker_account(prov.Context(assume_yes=True))
    assert user == "ankerctl" and len(password) >= 24
    assert path.read_text() == password + "\n"
    assert (path.stat().st_mode & 0o777) == 0o640
    again = prov.ankerctl_broker_account(prov.Context(assume_yes=True))
    assert again == (user, password)
    assert password not in capsys.readouterr().out


def test_a_dry_run_generates_no_account(prov, monkeypatch, tmp_path):
    path = tmp_path / "ankerctl-mqtt.password"
    monkeypatch.setattr(prov, "ANKERCTL_BROKER_PASSWORD_FILE", path)
    assert prov.ankerctl_broker_account(prov.Context(dry_run=True)) is None
    assert not path.exists()


def test_lan_renewal_removal_keeps_the_script_the_broker_timer_needs(
    prov, monkeypatch, tmp_path
):
    for name in ("LAN_RENEW_TIMER", "LAN_RENEW_SERVICE", "LAN_RENEW_SCRIPT"):
        path = tmp_path / name
        path.write_text("x")
        monkeypatch.setattr(prov, name, path)
    broker_timer = tmp_path / "broker.timer"
    broker_timer.write_text("x")
    monkeypatch.setattr(prov, "BROKER_RENEW_TIMER", broker_timer)
    _record(prov, monkeypatch)
    prov.remove_lan_renewal(prov.Context(assume_yes=True))
    assert prov.LAN_RENEW_SCRIPT.exists() and not prov.LAN_RENEW_TIMER.exists()
    broker_timer.unlink()
    prov.LAN_RENEW_TIMER.write_text("x")
    prov.remove_lan_renewal(prov.Context(assume_yes=True))
    assert not prov.LAN_RENEW_SCRIPT.exists()


def _is_ufw_delete(call):
    return call[:2] == ["ufw", "delete"] or call[:3] == ["ufw", "route", "delete"]


def test_route_rules_are_deleted_with_ufw_route_delete(prov):
    """ufw rejects `ufw delete route ...` ("Invalid syntax"); a route rule is removed with
    `ufw route delete ...` (found on the Pi in the sprint 8.1 teardown)."""
    rules = prov.printer_ap_ufw_rules(_state(prov), 32768, 60999)
    route = [r for r in rules if r[0] == "route"]
    assert route  # the AP's two "no routing" denials
    for rule in route:
        assert prov.ufw_delete_command(rule) == ["ufw", "route", "delete", *rule[1:]]
    for rule in (r for r in rules if r[0] != "route"):
        assert prov.ufw_delete_command(rule) == ["ufw", "delete", *rule]


def test_cloud_broker_stops_everything_and_removes_the_rules(
    prov, monkeypatch, tmp_path, capsys
):
    state = tmp_path / "state.env"
    state.write_text(prov.render_broker_state(_state(prov)))
    monkeypatch.setattr(prov, "BROKER_STATE_FILE", state)
    monkeypatch.setattr(prov, "have_cmd", lambda name: True)
    calls = _record(prov, monkeypatch)
    prov.t_cloud_broker(prov.Context(dry_run=True, cloud_broker=True))
    joined = [" ".join(c) for c in calls]
    for unit in ("mosquitto.service", "ankerctl-printer-dns.service"):
        assert f"systemctl disable --now {unit}" in joined
    assert f"nmcli connection down {prov.NM_AP_NAME}" in joined
    deletes = [c for c in calls if _is_ufw_delete(c)]
    assert deletes == [
        prov.ufw_delete_command(r)
        for r in prov.printer_ap_ufw_rules(_state(prov), *prov.ephemeral_port_range())
    ]
    assert not [c for c in calls if c[:3] == ["ufw", "delete", "route"]]
    assert "test-passphrase-1" not in capsys.readouterr().out


# --- Real tools: certificates and a running Mosquitto ------------------------------------------


@pytest.fixture
def tls(prov, monkeypatch, tmp_path):
    if not shutil.which("openssl"):
        _missing("openssl")
    monkeypatch.setattr(prov.os, "geteuid", lambda: 1000)  # no chown to mosquitto
    tls_dir, ca_key = tmp_path / "tls", tmp_path / "state" / "ca.key"

    def issue(st):
        with contextlib.redirect_stdout(io.StringIO()):
            return prov.ensure_broker_tls(
                prov.Context(assume_yes=True), st, tls_dir=tls_dir, ca_key=ca_key
            )

    return issue, tls_dir, ca_key


def test_the_broker_ca_and_certificate(prov, tls):
    issue, tls_dir, ca_key = tls
    st = _state(prov)
    assert issue(st) is True
    text = subprocess.run(
        ["openssl", "x509", "-noout", "-text", "-in", str(tls_dir / "server.crt")],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    for name in ("make-mqtt.ankermake.com", "make-mqtt-eu.ankermake.com", "10.207.0.1"):
        assert name in text
    assert "TLS Web Server Authentication" in text
    verify = subprocess.run(
        [
            "openssl",
            "verify",
            "-CAfile",
            str(tls_dir / "ca.crt"),
            str(tls_dir / "server.crt"),
        ],
        check=False,
        capture_output=True,
        text=True,
    )
    assert verify.returncode == 0, verify.stderr
    assert (ca_key.stat().st_mode & 0o777) == 0o600
    assert ((tls_dir / "server.key").stat().st_mode & 0o777) == 0o640
    assert ((tls_dir / "ca.crt").stat().st_mode & 0o777) == 0o644
    # a re-run changes nothing; a new AP address reissues the leaf, never the CA
    ca_before = (tls_dir / "ca.crt").read_bytes()
    assert issue(st) is False
    assert issue(_state(prov, address=ipaddress.IPv4Interface("10.208.0.1/24"))) is True
    assert (tls_dir / "ca.crt").read_bytes() == ca_before


def test_a_restored_ca_reissues_a_leaf_it_did_not_sign(prov, tls, tmp_path):
    """A transplanted CA (pi_state_transplant's broker category) replaces ca.key/ca.crt on a
    card that already had a broker: its old server certificate must not survive."""
    issue, tls_dir, ca_key = tls
    st = _state(prov)
    assert issue(st) is True
    # a second, unrelated CA, as an import from another card would bring
    other_dir, other_key = tmp_path / "other-tls", tmp_path / "other-state" / "ca.key"
    with contextlib.redirect_stdout(io.StringIO()):
        prov.ensure_broker_tls(
            prov.Context(assume_yes=True), st, tls_dir=other_dir, ca_key=other_key
        )
    shutil.copyfile(other_key, ca_key)
    shutil.copyfile(other_dir / "ca.crt", tls_dir / "ca.crt")
    assert issue(st) is True
    verify = subprocess.run(
        [
            "openssl",
            "verify",
            "-CAfile",
            str(tls_dir / "ca.crt"),
            str(tls_dir / "server.crt"),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert verify.returncode == 0, verify.stderr
    assert issue(st) is False  # and then it is stable


def _free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _wait_port(port, host="127.0.0.1", timeout=10.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        with contextlib.suppress(OSError), socket.create_connection((host, port), 0.2):
            return True
        time.sleep(0.1)
    return False


@pytest.fixture
def broker(prov, tls, monkeypatch, tmp_path):
    """A real Mosquitto with the rendered config (loopback + 127.0.0.2 as the 'AP')."""
    mosquitto = _tool("mosquitto")
    if not (mosquitto and shutil.which("mosquitto_pub")):
        _missing("mosquitto")
    issue, tls_dir, _ = tls
    monkeypatch.setattr(prov, "BROKER_TLS_DIR", tls_dir)
    monkeypatch.setattr(prov, "BROKER_PASSWD", tls_dir / "passwd")
    monkeypatch.setattr(prov, "BROKER_ACL", tls_dir / "acl")
    procs = []

    def start(st):
        issue(st)
        (tls_dir / "passwd").write_text(
            prov.broker_passwd(
                [("ankerctl", "acct-broker-password"), ("eufy_fdm_SN0000", "pw2")]
            )
        )
        (tls_dir / "acl").write_text(prov.broker_acl(st))
        port = _free_port()
        conf = tmp_path / "mosquitto.conf"
        # The 'AP' here is 127.0.0.2, not an address of an interface of its own, so its
        # bind_interface line is dropped (Mosquitto checks the pair); loopback keeps its line.
        rendered = prov.mosquitto_conf(st, port=port)
        assert f"bind_interface {st.interface}\n" in rendered
        conf.write_text(
            "log_dest stderr\n"
            + rendered.replace(f"bind_interface {st.interface}\n", "")
        )
        # A copy of the binary: AppArmor profiles attach by path (Ubuntu confines mosquitto
        # to its own directories, so it could not read this config in a temp directory).
        binary = tmp_path / "mosquitto-bin"
        if not binary.exists():
            shutil.copy2(mosquitto, binary)
        proc = subprocess.Popen(
            [str(binary), "-c", str(conf)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            text=True,
        )
        procs.append(proc)
        if not _wait_port(port) or not _wait_port(port, st.ap_ip):
            proc.kill()
            pytest.fail(f"mosquitto did not start: {proc.stderr.read()}")
        return port

    yield start, tls_dir
    for proc in procs:
        proc.terminate()
        proc.wait(timeout=10)


def _pub(tls_dir, host, port, *auth, topic="/phone/maker/SN0000/notice"):
    cmd = [
        "mosquitto_pub",
        "-h",
        host,
        "-p",
        str(port),
        "--cafile",
        str(tls_dir / "ca.crt"),
        "-t",
        topic,
        "-m",
        "x",
        "-q",
        "1",
    ]
    if auth:
        cmd += ["-u", auth[0], "-P", auth[1]]
    return subprocess.run(
        cmd, check=False, capture_output=True, text=True, timeout=20
    ).returncode


def test_a_real_mosquitto_accepts_only_tls_and_known_logins(prov, broker):
    start, tls_dir = broker
    st = _state(
        prov,
        address=ipaddress.IPv4Interface("127.0.0.2/24"),
        printer_user="eufy_fdm_SN0000",
        printer_password="pw2",
    )
    port = start(st)
    assert _pub(tls_dir, "localhost", port, "ankerctl", "acct-broker-password") == 0
    assert _pub(tls_dir, "127.0.0.2", port, "eufy_fdm_SN0000", "pw2") == 0
    assert _pub(tls_dir, "localhost", port, "eufy_fdm_SN0000", "wrong") != 0
    assert _pub(tls_dir, "localhost", port) != 0  # anonymous
    assert _pub(tls_dir, "127.0.0.2", port) != 0  # anonymous on the AP listener too
    plain = subprocess.run(
        ["mosquitto_pub", "-h", "127.0.0.1", "-p", str(port), "-t", "t", "-m", "x"],
        check=False,
        capture_output=True,
        timeout=20,
    )
    assert plain.returncode != 0  # no plaintext MQTT


def test_a_real_mosquitto_with_the_fallback_admits_anonymous_on_the_ap_only(
    prov, broker
):
    start, tls_dir = broker
    st = _state(
        prov,
        address=ipaddress.IPv4Interface("127.0.0.2/24"),
        printer_auth="anonymous",
    )
    port = start(st)
    assert _pub(tls_dir, "127.0.0.2", port) == 0
    assert _pub(tls_dir, "localhost", port) != 0
    # a printer that keeps sending a login nobody knows is still admitted on the AP only
    assert _pub(tls_dir, "127.0.0.2", port, "eufy_unknown", "not-in-passwd") == 0
    assert _pub(tls_dir, "localhost", port, "eufy_unknown", "not-in-passwd") != 0
    assert _pub(tls_dir, "localhost", port, "ankerctl", "acct-broker-password") == 0


# --- Security review follow-ups ---------------------------------------------------------------


def test_passwd_is_current_only_when_every_login_verifies(prov):
    entries = [("ankerctl", "acct-broker-password"), ("printer", "pw2")]
    text = prov.broker_passwd(entries)
    assert prov.passwd_is_current(text, entries)
    assert prov.passwd_is_current(text, list(reversed(entries)))
    # a rotated password for an existing user must be written
    assert not prov.passwd_is_current(text, [entries[0], ("printer", "rotated")])
    assert not prov.passwd_is_current(text, entries[:1])
    assert not prov.passwd_is_current(text, entries + [("new", "x")])
    assert not prov.passwd_is_current(None, entries)
    assert not prov.passwd_is_current("printer:$6$junk\n", [("printer", "pw2")])


def test_a_rotated_printer_password_rewrites_the_passwd_file(
    prov, monkeypatch, files, tmp_path, capsys
):
    _record(prov, monkeypatch)
    monkeypatch.setattr(prov, "ensure_broker_tls", lambda ctx, st: False)
    monkeypatch.setattr(prov, "install_broker_renewal", lambda ctx: None)
    monkeypatch.setattr(prov, "ankerctl_broker_account", lambda ctx: None)
    passwd = tmp_path / "passwd"
    passwd.write_text(prov.broker_passwd([("eufy_fdm_SN0000", "old-password")]))
    monkeypatch.setattr(prov, "BROKER_PASSWD", passwd)
    st = _state(prov, printer_user="eufy_fdm_SN0000", printer_password="new-password")
    prov.t_mosquitto(prov.Context(assume_yes=True, broker=st))
    assert passwd in files
    assert prov.passwd_is_current(
        files[passwd][0], [("eufy_fdm_SN0000", "new-password")]
    )
    out = capsys.readouterr().out
    assert "new-password" not in out and "$7$" not in out


def test_an_unchanged_passwd_file_is_left_alone(prov, monkeypatch, files, tmp_path):
    _record(prov, monkeypatch)
    monkeypatch.setattr(prov, "ensure_broker_tls", lambda ctx, st: False)
    monkeypatch.setattr(prov, "install_broker_renewal", lambda ctx: None)
    monkeypatch.setattr(prov, "ankerctl_broker_account", lambda ctx: None)
    passwd = tmp_path / "passwd"
    passwd.write_text(prov.broker_passwd([("eufy_fdm_SN0000", "same")]))
    monkeypatch.setattr(prov, "BROKER_PASSWD", passwd)
    st = _state(prov, printer_user="eufy_fdm_SN0000", printer_password="same")
    prov.t_mosquitto(prov.Context(assume_yes=True, broker=st))
    assert passwd not in files


# --- Hash parity with the fork's scripts/mqtt_broker_tool.py ----------------------------------


def _fork_verify_password(password, hashed):
    """The fork's verify_password (scripts/mqtt_broker_tool.py, PR #102), copied verbatim in
    logic: split the $7$ entry, recompute PBKDF2-SHA512 with the stored salt and count."""
    import base64
    import hashlib
    import hmac

    try:
        _, kind, iterations, salt, digest = hashed.split("$")
        if kind != "7":
            return False
        expected = base64.b64decode(digest)
        actual = hashlib.pbkdf2_hmac(
            "sha512", password.encode("utf-8"), base64.b64decode(salt), int(iterations)
        )
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(actual, expected)


def _legacy_line(user, password, rounds=101, salt=b"\x01" * 12):
    """A $7$ line as #36 (and mosquitto_passwd 2.0) wrote it: 101 iterations."""
    import base64
    import hashlib

    digest = hashlib.pbkdf2_hmac("sha512", password.encode(), salt, rounds)
    b64 = base64.b64encode
    return f"{user}:$7${rounds}${b64(salt).decode()}${b64(digest).decode()}"


def test_written_hashes_use_the_forks_1000_iterations(prov):
    assert prov.MOSQUITTO_PBKDF2_ITERATIONS == 1000
    line = prov.mosquitto_password_line("printer", "pw")
    _, _, hashed = line.partition(":")
    assert hashed.split("$")[2] == "1000"
    assert _fork_verify_password("pw", hashed)
    assert not _fork_verify_password("other", hashed)


def test_an_old_101_iteration_hash_still_verifies(prov):
    _, _, hashed = _legacy_line("printer", "pw").partition(":")
    assert prov.mosquitto_hash_verifies("pw", hashed)
    assert not prov.mosquitto_hash_verifies("other", hashed)
    # the fork's tool accepts the same entry
    assert _fork_verify_password("pw", hashed)


def test_an_old_iteration_count_is_not_current(prov):
    # verifies, but is rewritten once at the fork's count (see t_mosquitto)
    text = _legacy_line("printer", "pw") + "\n"
    assert not prov.passwd_is_current(text, [("printer", "pw")])
    assert prov.passwd_is_current(
        prov.broker_passwd([("printer", "pw")]), [("printer", "pw")]
    )


def test_an_old_passwd_file_is_migrated_once_then_left_alone(
    prov, monkeypatch, files, tmp_path, capsys
):
    _record(prov, monkeypatch)
    monkeypatch.setattr(prov, "ensure_broker_tls", lambda ctx, st: False)
    monkeypatch.setattr(prov, "install_broker_renewal", lambda ctx: None)
    monkeypatch.setattr(prov, "ankerctl_broker_account", lambda ctx: None)
    passwd = tmp_path / "passwd"
    passwd.write_text(_legacy_line("eufy_fdm_SN0000", "same") + "\n")
    monkeypatch.setattr(prov, "BROKER_PASSWD", passwd)
    st = _state(prov, printer_user="eufy_fdm_SN0000", printer_password="same")
    prov.t_mosquitto(prov.Context(assume_yes=True, broker=st))
    assert passwd in files
    migrated = files[passwd][0]
    _, _, hashed = migrated.strip().partition(":")
    assert hashed.split("$")[2] == "1000"
    assert _fork_verify_password("same", hashed)
    out = capsys.readouterr().out
    assert "$7$" not in out
    # second run on the migrated file: nothing is rewritten
    passwd.write_text(migrated)
    files.clear()
    prov.t_mosquitto(prov.Context(assume_yes=True, broker=st))
    assert passwd not in files


@pytest.mark.parametrize("auth", ["password", "anonymous"])
def test_each_listener_is_bound_to_its_interface(prov, auth):
    lines = prov.mosquitto_conf(_state(prov, printer_auth=auth)).splitlines()
    loop = lines.index("listener 8789 127.0.0.1")
    ap = lines.index("listener 8789 10.207.0.1")
    assert lines[loop + 1] == "bind_interface lo"
    assert lines[ap + 1] == "bind_interface wlan0"


def _anonymous_ctx(prov, **kw):
    return prov.Context(
        assume_yes=True, broker=_state(prov, printer_auth="anonymous"), **kw
    )


@pytest.mark.parametrize(
    "outputs",
    [
        {"ufw status": "Status: inactive"},  # rules staged but not in force
        {"ufw status": "Status: active", "ufw show added": "ufw allow 22/tcp"},
    ],
)
def test_anonymous_printer_auth_needs_the_ap_firewall_in_force(
    prov, monkeypatch, files, outputs
):
    _record(prov, monkeypatch, outputs)
    monkeypatch.setattr(prov, "ensure_broker_tls", lambda ctx, st: False)
    monkeypatch.setattr(prov, "install_broker_renewal", lambda ctx: None)
    monkeypatch.setattr(prov, "ankerctl_broker_account", lambda ctx: None)
    with pytest.raises(prov.TaskError, match="anonymous"):
        prov.t_mosquitto(_anonymous_ctx(prov))
    assert prov.MOSQUITTO_CONF not in files


def test_anonymous_printer_auth_runs_with_the_ap_firewall_in_force(
    prov, monkeypatch, files
):
    rule = " ".join(["ufw"] + prov.printer_ap_ufw_rules(_state(prov), 32768, 60999)[4])
    _record(
        prov,
        monkeypatch,
        {
            "ufw status": "Status: active",
            "ufw show added": f"Added user rules:\n{rule}",
        },
    )
    monkeypatch.setattr(prov, "ensure_broker_tls", lambda ctx, st: False)
    monkeypatch.setattr(prov, "install_broker_renewal", lambda ctx: None)
    monkeypatch.setattr(prov, "ankerctl_broker_account", lambda ctx: None)
    prov.t_mosquitto(_anonymous_ctx(prov))
    assert "allow_anonymous true" in files[prov.MOSQUITTO_CONF][0]


def test_a_missing_ufw_fails_the_firewall_task_with_anonymous_auth(
    prov, monkeypatch, files
):
    _record(prov, monkeypatch)
    monkeypatch.setattr(prov, "have_cmd", lambda name: name != "ufw")
    with pytest.raises(prov.TaskError, match="anonymous"):
        prov.t_printer_firewall(_anonymous_ctx(prov))


def test_the_firewall_task_runs_before_the_broker(prov):
    names = list(prov.BROKER_TASKS)
    assert names.index("printer-firewall") < names.index("mosquitto")


SSH_RULE = "ufw allow in 22/tcp comment 'ssh'"  # what the firewall task manages


@pytest.mark.parametrize("enable", [False, True])
def test_the_firewall_task_enables_ufw_only_when_asked(
    prov, monkeypatch, files, enable
):
    calls = _record(
        prov,
        monkeypatch,
        {
            "ufw status": "Status: inactive",
            "ufw show added": f"Added user rules:\n{SSH_RULE}",
        },
    )
    prov.t_printer_firewall(
        prov.Context(assume_yes=True, enable_firewall=enable, broker=_state(prov))
    )
    assert (["ufw", "--force", "enable"] in calls) is enable


def _final_order(calls):
    """The ufw rule list the calls produce: `insert 1` prepends, anything else appends."""
    rules = []
    for cmd in calls:
        if cmd[:1] != ["ufw"] or cmd[1:2] in (
            ["status"],
            ["show"],
            ["--force"],
            ["delete"],
        ):
            continue
        if cmd[1:3] == ["insert", "1"]:
            rules.insert(0, cmd[3:])
        else:
            rules.append(cmd[1:])
    return rules


@pytest.mark.parametrize("existing", ["", SSH_RULE])
def test_the_ap_accepts_only_the_printer_services_ahead_of_global_rules(
    prov, monkeypatch, files, existing
):
    """Security review of #36: nothing else (SSH, HTTPS, anything) is reachable on the AP
    interface, even though the firewall task's global SSH and HTTPS allows exist."""
    calls = _record(
        prov, monkeypatch, {"ufw show added": f"Added user rules:\n{existing}"}
    )
    prov.t_printer_firewall(prov.Context(assume_yes=True, broker=_state(prov)))
    order = [r for r in _final_order(calls) if r[0] != "route"]
    assert order == [
        r
        for r in prov.printer_ap_ufw_rules(_state(prov), *prov.ephemeral_port_range())
        if r[0] != "route"
    ]
    if existing:  # ahead of the global rules: every rule was inserted at the top
        assert all(
            c[1:3] == ["insert", "1"]
            for c in calls
            if c[1:2] in (["allow"], ["deny"]) or c[1:3] == ["insert", "1"]
        )
    last = order[-1]
    assert last[:4] == ["deny", "in", "on", "wlan0"] and "port" not in last  # catch-all
    ssh = [r for r in order if "22" in r]
    assert ssh and ssh[0][0] == "deny"
    assert not any(r[0] == "allow" and "22/tcp" in r for r in order)
    assert not any("22/tcp" in c and "allow" in c for c in calls)  # no global SSH allow


def test_enabling_ufw_waits_for_the_firewall_tasks_ssh_rule(
    prov, monkeypatch, files, capsys
):
    """No SSH rule yet (a fresh host: the firewall task runs later in the same run and enables
    ufw itself): printer-firewall must neither enable ufw nor abort the run (Codex, #36)."""
    calls = _record(
        prov,
        monkeypatch,
        {"ufw status": "Status: inactive", "ufw show added": "Added user rules:"},
    )
    prov.t_printer_firewall(
        prov.Context(assume_yes=True, enable_firewall=True, broker=_state(prov))
    )
    assert ["ufw", "--force", "enable"] not in calls
    assert "firewall task" in capsys.readouterr().out


def test_a_dry_run_with_enable_firewall_previews_without_aborting(
    prov, monkeypatch, files
):
    calls = _record(prov, monkeypatch)  # a dry run's queries return nothing
    prov.t_printer_firewall(
        prov.Context(dry_run=True, enable_firewall=True, broker=_state(prov))
    )
    assert ["ufw", "--force", "enable"] not in calls


def test_switching_back_to_local_re_enables_the_renewal_timer(
    prov, monkeypatch, files, tmp_path
):
    """--cloud-broker disables the timer; --local-broker must enable it again even though the
    unit files themselves did not change (Codex review of #36)."""
    calls = _record(prov, monkeypatch)
    monkeypatch.setattr(prov, "write_file", lambda *a, **kw: False)  # nothing changed
    prov.install_broker_renewal(prov.Context(assume_yes=True))
    assert [
        "systemctl",
        "enable",
        "--now",
        prov.BROKER_RENEW_TIMER.name,
    ] in calls


@pytest.mark.parametrize(
    "psk", ["abcdefgh\\s123", " leading-space", "back\\\\slash x", "plain-passphrase"]
)
def test_the_ap_passphrase_survives_keyfile_escaping(prov, psk):
    """Codex review of #36: GLib keyfile escapes (\\s, \\\\, a leading space) must not change
    the passphrase NetworkManager reads."""
    text = prov.nm_ap_keyfile(_state(prov, psk=prov.validate_psk(psk)))
    line = next(x for x in text.splitlines() if x.startswith("psk="))
    assert prov.glib_keyfile_unescape(line[len("psk=") :]) == psk
    try:
        import gi

        gi.require_version("GLib", "2.0")
        from gi.repository import GLib
    except (ImportError, ValueError):
        return
    kf = GLib.KeyFile()
    kf.load_from_data(text, len(text.encode()), GLib.KeyFileFlags.NONE)
    assert kf.get_string("wifi-security", "psk") == psk  # the real GLib reader


def test_ssids_that_keyfiles_would_misread_are_refused(prov):
    with pytest.raises(ValueError):
        prov.validate_ssid("semi;colon")
    with pytest.raises(ValueError):
        prov.validate_ssid("back\\slash")


def test_the_firewall_task_installs_ufw_first(prov, monkeypatch, files):
    """Codex review of #36: without ufw, stage the AP rules after installing it, not never."""
    present = {"ufw": False}
    monkeypatch.setattr(prov, "have_cmd", lambda name: present.get(name, True))
    installed = []

    def fake_install(ctx, pkgs, **kw):
        installed.extend(pkgs)
        present["ufw"] = True

    monkeypatch.setattr(prov, "apt_install", fake_install)
    calls = _record(prov, monkeypatch)
    prov.t_printer_firewall(prov.Context(assume_yes=True, broker=_state(prov)))
    assert installed == ["ufw"]
    assert any(c[:1] == ["ufw"] and "ankerctl printer-ap mqtt" in c for c in calls)


@pytest.mark.parametrize("dry_run", [False, True])
def test_the_firewall_task_refuses_the_uplink_before_any_rule(
    prov, monkeypatch, files, dry_run
):
    """Codex review of #36: the AP's SSH and catch-all denials must never land on the uplink."""
    calls = _record(
        prov, monkeypatch, {"ip -4 route": "default via 10.0.0.1 dev wlan0 proto dhcp"}
    )
    with pytest.raises(prov.TaskError, match="default route"):
        prov.t_printer_firewall(
            prov.Context(assume_yes=True, dry_run=dry_run, broker=_state(prov))
        )
    assert not [c for c in calls if c[:1] == ["ufw"]]


def test_the_firewall_task_refuses_an_overlapping_subnet(prov, monkeypatch, files):
    calls = _record(
        prov,
        monkeypatch,
        {
            "ip -4 route": "default via 192.0.2.1 dev eth0",
            "ip -4 -o addr": "2: eth0    inet 10.207.0.5/16 brd 10.207.255.255 scope global",
        },
    )
    with pytest.raises(prov.TaskError, match="overlaps"):
        prov.t_printer_firewall(prov.Context(assume_yes=True, broker=_state(prov)))
    assert not [c for c in calls if c[:1] == ["ufw"]]


def test_a_changed_ap_interface_removes_the_old_rules_first(
    prov, monkeypatch, files, tmp_path
):
    """Codex review of #36: wlan0 -> wlan1 must not leave wlan0's SSH and catch-all denials."""
    state = tmp_path / "state.env"
    state.write_text(prov.render_broker_state(_state(prov, interface="wlan0")))
    monkeypatch.setattr(prov, "BROKER_STATE_FILE", state)
    calls = _record(prov, monkeypatch)
    new = _state(prov, interface="wlan1")
    prov.t_printer_firewall(prov.Context(assume_yes=True, broker=new))
    low, high = prov.ephemeral_port_range()
    deletes = [c for c in calls if _is_ufw_delete(c)]
    assert deletes == [
        prov.ufw_delete_command(r)
        for r in prov.printer_ap_ufw_rules(_state(prov, interface="wlan0"), low, high)
    ]
    first_add = next(i for i, c in enumerate(calls) if "wlan1" in c)
    assert all(i < first_add for i, c in enumerate(calls) if _is_ufw_delete(c))
    assert "AP_INTERFACE=wlan1" in files[state][0]  # recorded at once


def test_an_unchanged_ap_interface_deletes_nothing(prov, monkeypatch, files, tmp_path):
    state = tmp_path / "state.env"
    state.write_text(prov.render_broker_state(_state(prov)))
    monkeypatch.setattr(prov, "BROKER_STATE_FILE", state)
    calls = _record(prov, monkeypatch)
    prov.t_printer_firewall(prov.Context(assume_yes=True, broker=_state(prov)))
    assert not [c for c in calls if c[:2] == ["ufw", "delete"]]


def test_the_fallback_ap_listener_does_not_check_passwords(prov):
    """Codex review of #36: allow_anonymous does not bypass a password file for a client that
    sends credentials, so the AP listener of the fallback has none (the ACL stays)."""
    lines = prov.mosquitto_conf(_state(prov, printer_auth="anonymous")).splitlines()
    ap = lines.index("listener 8789 10.207.0.1")
    assert f"password_file {prov.BROKER_PASSWD}" not in lines[ap:]
    assert f"acl_file {prov.BROKER_ACL}" in lines[ap:]
    loop = lines.index("listener 8789 127.0.0.1")
    assert f"password_file {prov.BROKER_PASSWD}" in lines[loop:ap]
