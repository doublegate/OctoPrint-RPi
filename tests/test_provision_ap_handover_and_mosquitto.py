"""Tests for the sprint 8.1 follow-ups to the local broker (ADR 0012): the wlan0 handover
(T-08.2-08) and the Mosquitto hardening (T-08.2-09: log types, auth file ownership, a topic ACL
per printer). Where Mosquitto is installed, a real broker loads the rendered files.
"""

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
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "deploy" / "provision_ankerctl_host.py"
SN = "AK7TEST0000000001"
PRINTER = f"eufy_fdm_{SN}"
TREES = ("/phone/maker", "/device/maker", "/smart/maker", "/server/maker")
ROUTES = (
    "default via 192.0.2.1 dev eth0 proto dhcp src 192.0.2.10 metric 100\n"
    "default via 198.51.100.1 dev wlan0 proto dhcp src 198.51.100.20 metric 600\n"
)


def _tool(name):
    found = shutil.which(name)
    if not found and os.access(f"/usr/sbin/{name}", os.X_OK):
        found = f"/usr/sbin/{name}"
    return found


def _missing(tool):
    if os.environ.get("ANKERCTL_TEST_REQUIRE_TOOLS") == "1":
        pytest.fail(f"{tool} is required here (ANKERCTL_TEST_REQUIRE_TOOLS=1)")
    pytest.skip(f"{tool} not installed")


@pytest.fixture(scope="module")
def prov():
    spec = importlib.util.spec_from_file_location("provision_ap_internet", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    yield module
    sys.modules.pop(spec.name, None)


def _state(prov, **kw):
    kw.setdefault("psk", "test-passphrase-1")
    return prov.BrokerState(**kw)


def _online(prov, **kw):
    kw.setdefault("internet", True)
    kw.setdefault("uplink", "eth0")
    return _state(prov, **kw)


def _record(prov, monkeypatch, outputs=None):
    calls = []

    def fake_run(ctx, cmd, check=True, capture=False, **kw):
        calls.append(cmd)
        for prefix, out in (outputs or {}).items():
            if " ".join(cmd).startswith(prefix):
                return out
        return ""

    monkeypatch.setattr(prov, "run", fake_run)
    monkeypatch.setattr(prov, "probe", lambda cmd: fake_run(None, cmd))
    return calls


@pytest.fixture
def files(prov, monkeypatch, tmp_path):
    """Writes recorded as path -> (content, mode, owner); state and drop-ins under tmp_path."""
    written = {}

    def fake_write(ctx, target, content, mode=0o644, owner=None):
        written[target] = (content, mode, owner)
        return True

    monkeypatch.setattr(prov, "write_file", fake_write)
    monkeypatch.setattr(prov, "BROKER_STATE_DIR", tmp_path / "state")
    monkeypatch.setattr(prov, "BROKER_STATE_FILE", tmp_path / "state" / "state.env")
    monkeypatch.setattr(prov, "FORWARD_SYSCTL_FILE", tmp_path / "91-forward.conf")
    monkeypatch.setattr(prov, "DNSMASQ_LEASES", tmp_path / "leases" / "dnsmasq.leases")
    monkeypatch.setattr(prov, "NM_AP_KEYFILE", tmp_path / "absent.nmconnection")
    monkeypatch.setattr(prov, "CHRONY_DROP_IN", tmp_path / "absent-chrony.conf")
    monkeypatch.setattr(prov, "apt_install", lambda ctx, pkgs, **kw: None)
    monkeypatch.setattr(prov, "have_cmd", lambda name: True)
    monkeypatch.setattr(prov, "forwarding_set_elsewhere", lambda **kw: None)
    return written


# --- T-08.2-08: wlan0 handover ----------------------------------------------------------------


ACTIVE = "Home\\:Net:802-11-wireless:wlan0\nWired:802-3-ethernet:eth0\n"


def test_active_station_connections_are_parsed(prov, monkeypatch):
    _record(
        prov,
        monkeypatch,
        {
            "nmcli -t -f NAME,TYPE,DEVICE connection show --active": ACTIVE,
            "nmcli -g 802-11-wireless.mode connection show id Home:Net": "infrastructure\n",
        },
    )
    assert prov.station_connection("wlan0") == ("Home:Net", "infrastructure")
    assert prov.station_connection("wlan1") is None


def test_the_ap_itself_is_not_a_station(prov, monkeypatch):
    _record(
        prov,
        monkeypatch,
        {
            "nmcli -t -f NAME,TYPE,DEVICE": f"{prov.NM_AP_NAME}:802-11-wireless:wlan0\n",
        },
    )
    assert prov.station_connection("wlan0") is None


@pytest.mark.parametrize(
    "routes",
    [
        "default via 198.51.100.1 dev wlan0 metric 600\n",  # the only uplink
        (  # the primary one
            "default via 198.51.100.1 dev wlan0 metric 50\n"
            "default via 192.0.2.1 dev eth0 metric 100\n"
        ),
    ],
)
def test_wlan0_as_the_primary_or_only_uplink_is_refused(prov, monkeypatch, routes):
    _record(prov, monkeypatch, {"ip -4 route": routes})
    monkeypatch.setattr(
        prov, "station_connection", lambda iface: ("Home", "infrastructure")
    )
    with pytest.raises(prov.TaskError, match="default route"):
        prov.check_ap_interface(_state(prov))


def test_a_secondary_wlan0_route_without_a_station_connection_is_refused(
    prov, monkeypatch
):
    _record(prov, monkeypatch, {"ip -4 route": ROUTES})
    monkeypatch.setattr(prov, "station_connection", lambda iface: None)
    with pytest.raises(prov.TaskError, match="NetworkManager"):
        prov.check_ap_interface(_state(prov))


def test_a_secondary_wlan0_station_is_handed_over(prov, monkeypatch, files, capsys):
    calls = _record(prov, monkeypatch, {"ip -4 route": ROUTES})
    monkeypatch.setattr(
        prov, "station_connection", lambda iface: ("Home Net", "infrastructure")
    )
    st = _state(prov)
    prov.check_ap_interface(st)  # no refusal: eth0 keeps the Pi online
    prov.t_printer_ap(prov.Context(assume_yes=True, broker=st))
    modify = [
        "nmcli",
        "connection",
        "modify",
        "id",
        "Home Net",
        "connection.autoconnect",
        "no",
    ]
    down = ["nmcli", "connection", "down", "id", "Home Net"]
    up = ["nmcli", "connection", "up", prov.NM_AP_NAME]
    assert calls.index(modify) < calls.index(down) < calls.index(up)
    assert "AP_HANDOVER_CONNECTION=Home Net" in files[prov.BROKER_STATE_FILE][0]
    assert "Home Net" in capsys.readouterr().out


def test_the_handover_is_recorded_before_the_connection_goes_down(
    prov, monkeypatch, files
):
    order = []
    calls = _record(prov, monkeypatch, {"ip -4 route": ROUTES})
    monkeypatch.setattr(
        prov, "station_connection", lambda iface: ("Home", "infrastructure")
    )
    real_write = prov.write_file

    def write(ctx, target, content, **kw):
        if (
            target == prov.BROKER_STATE_FILE
            and "AP_HANDOVER_CONNECTION=Home" in content
        ):
            order.append(("state", len(calls)))
        return real_write(ctx, target, content, **kw)

    monkeypatch.setattr(prov, "write_file", write)
    prov.t_printer_ap(prov.Context(assume_yes=True, broker=_state(prov)))
    down_at = calls.index(["nmcli", "connection", "down", "id", "Home"])
    assert order and order[0][1] <= down_at


def test_a_dry_run_previews_the_handover_without_running_it(
    prov, monkeypatch, files, capsys
):
    monkeypatch.setattr(
        prov, "probe", lambda cmd: ROUTES if cmd[:2] == ["ip", "-4"] else ""
    )
    monkeypatch.setattr(
        prov, "station_connection", lambda iface: ("Home", "infrastructure")
    )

    def refuse(*a, **kw):
        raise AssertionError("a dry run must not run anything")

    monkeypatch.setattr(prov.subprocess, "run", refuse)
    prov.t_printer_ap(prov.Context(assume_yes=True, dry_run=True, broker=_state(prov)))
    out = capsys.readouterr().out
    assert "would run: nmcli connection down id Home" in out


def test_a_handover_survives_reruns(prov):
    recorded = prov.parse_broker_state(
        prov.render_broker_state(_state(prov, handover="Home"))
    )
    st = prov.resolve_broker_state(prov.parse_args(["--local-broker"]), recorded)
    assert st.handover == "Home"


@pytest.mark.parametrize("bad", ["", "a\nb", "x" * 256, "tab\there"])
def test_odd_connection_names_are_refused(prov, bad):
    with pytest.raises(ValueError):
        prov.validate_connection_name(bad)


# --- --cloud-broker brings wlan0 back -- ----------------------------------------------------------


def test_cloud_broker_restores_wlan0_after_the_ap_is_down(
    prov, monkeypatch, files, tmp_path, capsys
):
    st = _online(prov, handover="Home Net")
    prov.BROKER_STATE_FILE.parent.mkdir()
    prov.BROKER_STATE_FILE.write_text(prov.render_broker_state(st))
    prov.FORWARD_SYSCTL_FILE.write_text("net.ipv4.ip_forward = 1\n")
    prov.NM_AP_KEYFILE.write_text("x")
    calls = _record(prov, monkeypatch)
    prov.t_cloud_broker(prov.Context(assume_yes=True, cloud_broker=True))
    joined = [" ".join(c) for c in calls]
    assert f"systemctl disable --now {prov.PRINTER_NAT_UNIT.name}" in joined
    assert "nft delete table ip ankerctl_printer" in joined
    assert not prov.FORWARD_SYSCTL_FILE.exists()
    assert "sysctl -w net.ipv4.ip_forward=0" in joined
    low, high = prov.ephemeral_port_range()
    for rule in prov.printer_ap_ufw_rules(st, low, high):
        assert prov.ufw_delete_command(rule) in calls
    ap_down = joined.index(f"nmcli connection down {prov.NM_AP_NAME}")
    auto = joined.index(
        "nmcli connection modify id Home Net connection.autoconnect yes"
    )
    up = joined.index("nmcli connection up id Home Net")
    assert ap_down < auto < up
    assert "may rejoin" not in capsys.readouterr().out
    assert "AP_HANDOVER_CONNECTION=\n" in files[prov.BROKER_STATE_FILE][0]


def test_cloud_broker_keeps_the_record_if_wlan0_does_not_come_back(
    prov, monkeypatch, files, tmp_path, capsys
):
    prov.BROKER_STATE_FILE.parent.mkdir()
    prov.BROKER_STATE_FILE.write_text(
        prov.render_broker_state(_state(prov, handover="Home"))
    )
    calls = []

    def fake_run(ctx, cmd, check=True, capture=False, **kw):
        calls.append(cmd)
        if cmd[:3] == ["nmcli", "connection", "up"] and check:
            raise prov.TaskError("no such connection")
        return ""

    monkeypatch.setattr(prov, "run", fake_run)
    monkeypatch.setattr(prov, "probe", lambda cmd: "")
    prov.t_cloud_broker(prov.Context(assume_yes=True, cloud_broker=True))
    assert prov.BROKER_STATE_FILE not in files
    assert "nmcli connection up id Home" in capsys.readouterr().out


# --- T-08.2-09: Mosquitto hardening -----------------------------------------------------------


def test_mosquitto_logs_connections_explicitly(prov):
    for st in (_state(prov), _state(prov, printer_auth="anonymous")):
        lines = prov.mosquitto_conf(st).splitlines()
        for kind in ("error", "warning", "notice", "information"):
            assert f"log_type {kind}" in lines
        assert "connection_messages true" in lines
        assert "log_type all" not in lines and "log_type debug" not in lines


@pytest.mark.parametrize(
    "user",
    ["printer", "eufy_fdm_", "eufy_fdm_AB/C", "eufy_fdm_AB+C", "eufy_fdm_" + "A" * 33],
)
def test_printer_logins_must_name_a_serial(prov, user):
    with pytest.raises(ValueError, match="eufy_fdm_"):
        prov.validate_mqtt_credentials(f"{user}:pw")


def test_the_serial_comes_from_the_printer_login(prov):
    assert prov.printer_serial(PRINTER) == SN
    assert prov.validate_mqtt_credentials(f"{PRINTER}:pw") == (PRINTER, "pw")


def _acl_blocks(text):
    blocks, current = {}, None
    for line in text.splitlines():
        if not line or line.startswith("#"):
            continue
        if line.startswith("user "):
            current = line[len("user ") :]
            blocks[current] = []
        else:
            blocks.setdefault(current, []).append(line)
    return blocks


def test_the_acl_scopes_each_login_to_its_printer(prov):
    st = _state(prov, printer_user=PRINTER, printer_password="pw")
    blocks = _acl_blocks(prov.broker_acl(st))
    mine = [f"topic readwrite {t}/{SN}/#" for t in TREES]
    assert blocks[PRINTER] == mine
    assert blocks["ankerctl"] == mine
    assert None not in blocks  # no anonymous section without the fallback
    assert "pattern" not in prov.broker_acl(st)


def test_the_fallback_keeps_the_anonymous_trees(prov):
    st = _state(prov, printer_auth="anonymous")
    blocks = _acl_blocks(prov.broker_acl(st))
    anonymous = [f"topic readwrite {t}/#" for t in TREES]
    # pattern lines apply to every client, so an unknown login the AP listener admits keeps
    # the printer trees too (Codex review of #41)
    assert blocks[None] == anonymous + [f"pattern readwrite {t}/#" for t in TREES]
    # no printer serial known: ankerctl gets the printer trees as before
    assert blocks["ankerctl"] == [f"topic readwrite {t}/#" for t in TREES]


def test_the_mosquitto_task_gives_its_auth_files_to_mosquitto(prov, monkeypatch, files):
    _record(prov, monkeypatch)
    monkeypatch.setattr(prov, "ensure_broker_tls", lambda ctx, st: False)
    monkeypatch.setattr(prov, "install_broker_renewal", lambda ctx: None)
    monkeypatch.setattr(prov, "ankerctl_broker_account", lambda ctx: ("ankerctl", "a"))
    monkeypatch.setattr(prov, "BROKER_PASSWD", Path("/nonexistent/passwd"))
    owned = []
    monkeypatch.setattr(
        prov,
        "ensure_owner",
        lambda ctx, path, owner, mode: owned.append((path, owner, mode)),
    )
    st = _state(prov, printer_user=PRINTER, printer_password="pw")
    prov.t_mosquitto(prov.Context(assume_yes=True, broker=st))
    for path in (Path("/nonexistent/passwd"), prov.BROKER_ACL):
        _, mode, owner = files[path]
        assert (mode, owner) == (0o600, "mosquitto:mosquitto")
        assert (path, "mosquitto:mosquitto", 0o600) in owned  # also when left unchanged


def test_ensure_owner_fixes_an_unchanged_file(prov, monkeypatch, tmp_path):
    path = tmp_path / "acl"
    path.write_text("x")
    path.chmod(0o644)
    chowned = []
    monkeypatch.setattr(prov.os, "geteuid", lambda: 0)
    monkeypatch.setattr(prov.os, "chown", lambda p, u, g: chowned.append((p, u, g)))
    monkeypatch.setattr(
        prov.pwd, "getpwnam", lambda n: type("P", (), {"pw_uid": 101, "pw_gid": 102})
    )
    monkeypatch.setattr(prov.grp, "getgrnam", lambda n: type("G", (), {"gr_gid": 103}))
    prov.ensure_owner(prov.Context(), path, "mosquitto:mosquitto", 0o600)
    assert (path.stat().st_mode & 0o777) == 0o600
    assert chowned == [(path, 101, 103)]
    chowned.clear()
    prov.ensure_owner(prov.Context(dry_run=True), path, "mosquitto:mosquitto", 0o600)
    assert chowned == []


# --- A real Mosquitto: no permission warnings, per-printer ACL ---------------------------------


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
def real_broker(prov, monkeypatch, tmp_path, request):
    """A real Mosquitto with the rendered files; the 'AP' listener is 127.0.0.2. Indirect
    parameter: the printer auth mode (default password)."""
    mosquitto = _tool("mosquitto")
    if not (mosquitto and shutil.which("mosquitto_sub") and shutil.which("openssl")):
        _missing("mosquitto, mosquitto-clients and openssl")
    monkeypatch.setattr(prov.os, "geteuid", lambda: 1000)
    tls_dir = tmp_path / "tls"
    monkeypatch.setattr(prov, "BROKER_TLS_DIR", tls_dir)
    monkeypatch.setattr(prov, "BROKER_PASSWD", tls_dir / "passwd")
    monkeypatch.setattr(prov, "BROKER_ACL", tls_dir / "acl")
    st = _state(
        prov,
        address=ipaddress.IPv4Interface("127.0.0.2/24"),
        printer_user=PRINTER,
        printer_password="printer-pw",
        printer_auth=getattr(request, "param", "password"),
    )
    with contextlib.redirect_stdout(io.StringIO()):
        prov.ensure_broker_tls(
            prov.Context(assume_yes=True),
            st,
            tls_dir=tls_dir,
            ca_key=tmp_path / "ca.key",
        )
    for path, text in (
        (
            tls_dir / "passwd",
            prov.broker_passwd(
                [("ankerctl", "acct-pw"), (PRINTER, "printer-pw"), ("reader", "r")]
            ),
        ),
        # a test-only account that may read every printer tree, to see what gets through
        (
            tls_dir / "acl",
            prov.broker_acl(st) + "user reader\ntopic read /phone/maker/#\n",
        ),
    ):
        path.write_text(text)
        path.chmod(prov.BROKER_AUTH_FILE_MODE)
    port = _free_port()
    conf = tmp_path / "mosquitto.conf"
    rendered = prov.mosquitto_conf(st, port=port)
    conf.write_text(
        "log_dest stderr\n" + rendered.replace(f"bind_interface {st.interface}\n", "")
    )
    binary = tmp_path / "mosquitto-bin"
    shutil.copy2(mosquitto, binary)
    proc = subprocess.Popen(
        [str(binary), "-c", str(conf)],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        text=True,
    )
    if not _wait_port(port):
        proc.kill()
        pytest.fail(f"mosquitto did not start: {proc.stderr.read()}")

    def stop():
        proc.terminate()
        return proc.communicate(timeout=10)[1]

    yield port, tls_dir, stop
    if proc.poll() is None:
        proc.kill()


def test_a_real_mosquitto_loads_the_auth_files_without_warnings(real_broker):
    _, _, stop = real_broker
    log = stop()
    assert "Warning: File" not in log, log
    assert "New client" in log or "mosquitto version" in log


def _client(tool, tls_dir, port, user, password, topic, *extra, host="localhost"):
    login = ["-u", user, "-P", password] if user else []
    return [
        tool,
        "-h",
        host,
        "-p",
        str(port),
        "--cafile",
        str(tls_dir / "ca.crt"),
        *login,
        "-t",
        topic,
        *extra,
    ]


def _delivered(port, tls_dir, user, password, topic, host="localhost"):
    """True if a message `user` publishes on `topic` (at `host`) reaches the test reader."""
    sub = subprocess.Popen(
        _client(
            "mosquitto_sub", tls_dir, port, "reader", "r", topic, "-C", "1", "-W", "4"
        ),
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
    )
    time.sleep(0.8)
    subprocess.run(
        _client(
            "mosquitto_pub",
            tls_dir,
            port,
            user,
            password,
            topic,
            "-m",
            "hello",
            host=host,
        ),
        capture_output=True,
        check=False,
        timeout=20,
    )
    out = sub.communicate(timeout=20)[0]
    return out.strip() == "hello"


@pytest.mark.parametrize("real_broker", ["anonymous"], indirect=True)
def test_the_fallback_delivers_a_printer_that_sends_an_unknown_login(real_broker):
    """Codex review of #41: on the fallback's AP listener a printer that keeps sending a login
    the broker does not know is admitted, and Mosquitto then checks the ACL for that user
    name; its messages must still get through, as without a login."""
    port, tls_dir, _ = real_broker
    topic = f"/phone/maker/{SN}/notice"
    assert _delivered(
        port, tls_dir, "eufy_fdm_UNKNOWN0001", "built-in", topic, host="127.0.0.2"
    )
    assert _delivered(port, tls_dir, None, None, topic, host="127.0.0.2")


def test_a_real_mosquitto_keeps_the_printer_on_its_own_topics(real_broker):
    port, tls_dir, _ = real_broker
    assert _delivered(port, tls_dir, PRINTER, "printer-pw", f"/phone/maker/{SN}/notice")
    other = "/phone/maker/AK7OTHER00000002/notice"
    assert not _delivered(port, tls_dir, PRINTER, "printer-pw", other)
