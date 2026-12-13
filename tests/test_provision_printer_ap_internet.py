"""Tests for the sprint 8.1 changes to the local broker (ADR 0012): internet for the printer AP
(NAT, DNS forwarding, DHCP router; T-08.2-06) and the MQTT redirect by address (DNAT tcp/8789;
T-08.2-07). The wlan0 handover and the Mosquitto hardening are in
test_provision_ap_handover_and_mosquitto.py.

Rendered configs are checked as text and, where the tool is installed, by the tool itself
(dnsmasq --test, nft in a private network namespace). No root is needed.
"""

import argparse
import importlib.util
import os
import shutil
import socket
import struct
import subprocess
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "deploy" / "provision_ankerctl_host.py"
PRIVATE = (
    "10.0.0.0/8",
    "172.16.0.0/12",
    "192.168.0.0/16",
    "100.64.0.0/10",
    "169.254.0.0/16",
    # special-use ranges (security review of #40)
    "0.0.0.0/8",
    "192.0.0.0/24",
    "198.18.0.0/15",
    "224.0.0.0/4",
    "240.0.0.0/4",
)
ROUTES = "default via 192.0.2.1 dev eth0 proto dhcp src 192.0.2.10 metric 100\n"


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


# --- T-08.2-06: options and recorded state ----------------------------------------------------


def test_the_internet_options_need_local_broker(prov, monkeypatch):
    monkeypatch.setattr(prov, "select_tasks", lambda args: [])
    assert prov.main(["--dry-run", "--printer-ap-internet", "off"]) == 2
    assert prov.main(["--dry-run", "--printer-ap-dns-upstream", "192.0.2.53"]) == 2


def test_internet_is_on_by_default_with_local_broker_and_recorded(prov):
    st = prov.resolve_broker_state(prov.parse_args(["--local-broker"]), {})
    assert st.internet is True
    text = prov.render_broker_state(st)
    assert "AP_INTERNET=on" in text.splitlines()
    off = prov.resolve_broker_state(
        prov.parse_args(["--local-broker", "--printer-ap-internet", "off"]), {}
    )
    assert off.internet is False
    again = prov.resolve_broker_state(
        prov.parse_args(["--local-broker"]),
        prov.parse_broker_state(prov.render_broker_state(off)),
    )
    assert again.internet is False  # a re-run without the flag keeps the choice


def test_a_state_file_from_before_t_08_2_06_describes_an_isolated_ap(prov):
    """Rules recorded before this change were rendered for an AP without internet; the undo
    and the changed-settings cleanup must rebuild exactly those."""
    old = prov.render_broker_state(_state(prov))
    old = "\n".join(
        line for line in old.splitlines() if not line.startswith("AP_INTERNET=")
    )
    assert prov.recorded_broker_state(prov.parse_broker_state(old)).internet is False
    # ...while a new --local-broker run defaults to internet on
    st = prov.resolve_broker_state(
        prov.parse_args(["--local-broker"]), prov.parse_broker_state(old)
    )
    assert st.internet is True


def test_the_new_settings_round_trip(prov):
    st = _online(
        prov,
        dns_upstream=("192.0.2.53", "2001:db8::53"),
    )
    again = prov.resolve_broker_state(
        argparse.Namespace(), prov.parse_broker_state(prov.render_broker_state(st))
    )
    assert again == st


@pytest.mark.parametrize(
    "value", ["127.0.0.1", "0.0.0.0", "::1", "224.0.0.1", "fe80::1", "dns.example", ""]
)
def test_bad_dns_upstreams_are_refused(prov, value):
    with pytest.raises(ValueError, match="--printer-ap-dns-upstream"):
        prov.validate_dns_upstream(value)


def test_dns_upstreams_are_parsed(prov):
    assert prov.validate_dns_upstream("192.0.2.53, 2001:db8::53") == (
        "192.0.2.53",
        "2001:db8::53",
    )


def test_a_dns_upstream_with_internet_off_is_refused(prov):
    args = prov.parse_args(
        [
            "--local-broker",
            "--printer-ap-internet",
            "off",
            "--printer-ap-dns-upstream",
            "192.0.2.53",
        ]
    )
    with pytest.raises(ValueError, match="--printer-ap-internet on"):
        prov.resolve_broker_state(args, {})


def test_system_resolvers_skip_tailscale_and_fall_back_to_networkmanager(
    prov, tmp_path
):
    """Tailscale rewrites /etc/resolv.conf to its own resolver (100.100.100.100 and
    fd7a:115c:a1e0::53). Forwarding the printer's lookups there would let it resolve tailnet
    names and fail whenever tailscaled is down (found on the reference Pi, sprint 8.1 follow-up).
    NetworkManager keeps the real servers in /run/NetworkManager/resolv.conf."""
    etc = tmp_path / "resolv.conf"
    etc.write_text(
        "# resolv.conf(5) file generated by tailscale\n"
        "nameserver 100.100.100.100\nnameserver fd7a:115c:a1e0::53\nsearch example.ts.net\n"
    )
    nm = tmp_path / "nm-resolv.conf"
    nm.write_text("# Generated by NetworkManager\nnameserver 192.0.2.1\n")
    assert prov.system_resolvers((etc, nm)) == ["192.0.2.1"]
    assert prov.system_resolvers((etc,)) == []
    assert Path("/run/NetworkManager/resolv.conf") in prov.RESOLV_CONFS


def test_system_resolvers_skip_loopback(prov, tmp_path):
    etc = tmp_path / "resolv.conf"
    etc.write_text(
        "# generated\nnameserver 127.0.0.53\nnameserver 192.0.2.53\n"
        "nameserver ::1\nnameserver fe80::1%eth0\nnameserver 198.51.100.53\n"
    )
    assert prov.system_resolvers((etc,)) == ["192.0.2.53", "198.51.100.53"]
    stub = tmp_path / "stub.conf"
    stub.write_text("nameserver 127.0.0.53\noptions edns0\n")
    real = tmp_path / "real.conf"
    real.write_text("nameserver 203.0.113.53\n")
    # systemd-resolved: the stub file has only loopback, the real list is the next file
    assert prov.system_resolvers((stub, real)) == ["203.0.113.53"]
    assert prov.system_resolvers((stub, tmp_path / "missing")) == []


# --- T-08.2-06: dnsmasq -----------------------------------------------------------------------


def test_dnsmasq_with_internet_forwards_upstream_and_hands_out_a_router(prov):
    lines = prov.dnsmasq_conf(
        _online(prov), upstreams=["192.0.2.53", "2001:db8::53"]
    ).splitlines()
    assert "server=192.0.2.53" in lines and "server=2001:db8::53" in lines
    assert "no-resolv" in lines  # only the listed upstreams, never /etc/resolv.conf
    assert "address=/#/" not in lines
    assert "dhcp-option=option:router,10.207.0.1" in lines
    assert "dhcp-option=option:router" not in lines
    # still overridden: Anker's MQTT names and the time servers
    assert "address=/make-mqtt.ankermake.com/10.207.0.1" in lines
    assert "address=/make-mqtt-eu.ankermake.com/10.207.0.1" in lines
    assert "address=/pool.ntp.org/10.207.0.1" in lines
    assert "stop-dns-rebind" in lines


def test_dnsmasq_without_internet_is_the_isolated_ap(prov):
    st = _state(prov, internet=False)
    assert prov.dnsmasq_conf(st) == prov.dnsmasq_conf(st, upstreams=["192.0.2.53"])
    lines = prov.dnsmasq_conf(st).splitlines()
    assert "address=/#/" in lines and "dhcp-option=option:router" in lines
    assert not [line for line in lines if line.startswith("server=")]


def test_dnsmasq_with_internet_needs_an_upstream(prov):
    with pytest.raises(ValueError, match="upstream"):
        prov.dnsmasq_conf(_online(prov), upstreams=[])


@pytest.mark.parametrize("internet", [True, False])
def test_dnsmasq_overridden_names_are_local_for_every_type(prov, internet):
    # dnsmasq >= 2.86 forwards a query whose type the address= line does not cover (AAAA for
    # an IPv4 address); local=/name/ beside it restores the local NODATA answer (man page,
    # --address).
    st = _online(prov) if internet else _state(prov, internet=False)
    lines = prov.dnsmasq_conf(st, upstreams=["192.0.2.53"]).splitlines()
    for host in (*prov.ANKER_MQTT_HOSTS, *prov.PRINTER_NTP_HOSTS):
        assert f"address=/{host}/10.207.0.1" in lines
        assert f"local=/{host}/" in lines


def _dns_query(name, qtype, port):
    """One UDP DNS query to 127.0.0.1:port; returns (rcode, answer count)."""
    qname = b"".join(bytes([len(label)]) + label.encode() for label in name.split("."))
    packet = struct.pack(">HHHHHH", 0x1234, 0x0100, 1, 0, 0, 0)
    packet += qname + b"\x00" + struct.pack(">HH", qtype, 1)
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.settimeout(3)
        sock.sendto(packet, ("127.0.0.1", port))
        reply, _ = sock.recvfrom(4096)
    flags, _qd, ancount = struct.unpack(">HHH", reply[2:8])
    return flags & 0xF, ancount


def _free_udp_port():
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


@pytest.mark.parametrize("internet", [True, False])
def test_dnsmasq_answers_aaaa_for_overridden_names_without_forwarding(
    prov, tmp_path, internet
):
    """Behavioural: the real dnsmasq, unprivileged on a loopback port, with the rendered
    name lines and an upstream that would show up in the query log if anything went to it."""
    dnsmasq = _tool("dnsmasq")
    if not dnsmasq:
        _missing("dnsmasq")
    st = _online(prov) if internet else _state(prov, internet=False)
    rendered = prov.dnsmasq_conf(st, upstreams=["192.0.2.53"]).splitlines()
    names = [
        line
        for line in rendered
        if line.startswith(("address=", "local=", "server=", "stop-dns-rebind"))
    ]
    port = _free_udp_port()
    conf = tmp_path / "dnsmasq.conf"
    conf.write_text(
        "\n".join(
            [
                "listen-address=127.0.0.1",
                "bind-interfaces",
                f"port={port}",
                "no-resolv",
                "no-hosts",
                "log-queries",
                *names,
                # with internet, forwarded queries go to a dead loopback port (logged)
                *([] if not internet else ["server=127.0.0.1#9"]),
            ]
        )
        + "\n"
    )
    log = tmp_path / "dnsmasq.log"
    with log.open("w") as out:
        proc = subprocess.Popen(
            [dnsmasq, "--keep-in-foreground", "--pid-file=", "--log-facility=-"]
            + ["--conf-file=-"],
            stdin=subprocess.PIPE,
            stdout=out,
            stderr=subprocess.STDOUT,
        )
    proc.stdin.write(conf.read_bytes())
    proc.stdin.close()
    try:
        deadline = time.monotonic() + 5
        while "started" not in log.read_text():
            if proc.poll() is not None or time.monotonic() > deadline:
                pytest.fail(f"dnsmasq did not start: {log.read_text()}")
            time.sleep(0.05)
        for host in ("make-mqtt.ankermake.com", "pool.ntp.org"):
            assert _dns_query(host, 1, port) == (0, 1), "A: the Pi's address"
            assert _dns_query(host, 28, port) == (0, 0), "AAAA: NODATA, locally"
    finally:
        proc.terminate()
        proc.wait(timeout=5)
    text = log.read_text()
    assert "query[AAAA] make-mqtt.ankermake.com" in text
    assert "forwarded" not in text, text


def test_dnsmasq_accepts_the_internet_config(prov):
    dnsmasq = _tool("dnsmasq")
    if not dnsmasq:
        _missing("dnsmasq")
    proc = subprocess.run(
        [dnsmasq, "--test", "--conf-file=-"],
        input=prov.dnsmasq_conf(
            _online(prov, printer_mac="02:00:00:00:00:01"),
            upstreams=["192.0.2.53", "2001:db8::53"],
        ),
        check=False,
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0, proc.stderr
    assert "syntax check OK" in proc.stderr + proc.stdout


def test_the_dns_task_uses_the_recorded_upstream_first(prov, monkeypatch, files):
    _record(prov, monkeypatch)
    monkeypatch.setattr(prov, "system_resolvers", lambda paths=None: ["192.0.2.99"])
    prov.t_printer_dns(
        prov.Context(
            assume_yes=True, broker=_online(prov, dns_upstream=("192.0.2.53",))
        )
    )
    conf = files[prov.DNSMASQ_CONF][0].splitlines()
    assert "server=192.0.2.53" in conf and "server=192.0.2.99" not in conf


def test_the_dns_task_falls_back_to_the_system_resolvers(prov, monkeypatch, files):
    _record(prov, monkeypatch)
    monkeypatch.setattr(prov, "system_resolvers", lambda paths=None: ["192.0.2.99"])
    prov.t_printer_dns(prov.Context(assume_yes=True, broker=_online(prov)))
    assert "server=192.0.2.99" in files[prov.DNSMASQ_CONF][0].splitlines()


def test_the_dns_task_fails_clearly_without_an_upstream(prov, monkeypatch, files):
    _record(prov, monkeypatch)
    monkeypatch.setattr(prov, "system_resolvers", lambda paths=None: [])
    with pytest.raises(prov.TaskError, match="--printer-ap-dns-upstream"):
        prov.t_printer_dns(prov.Context(assume_yes=True, broker=_online(prov)))
    assert prov.DNSMASQ_CONF not in files


# --- T-08.2-06: uplink, firewall --------------------------------------------------------------


@pytest.mark.parametrize(
    "routes, uplink",
    [
        (ROUTES, "eth0"),
        ("default via 192.0.2.1 dev eth0 proto dhcp\n", "eth0"),
        (
            (
                "default via 192.0.2.1 dev eth0 metric 700\n"
                "default via 198.51.100.1 dev usb0 metric 50\n"
            ),
            "usb0",
        ),
    ],
)
def test_the_uplink_is_the_primary_default_route(prov, monkeypatch, routes, uplink):
    _record(prov, monkeypatch, {"ip -4 route": routes})
    assert prov.ap_uplink(_online(prov, uplink=None)) == uplink


def test_internet_refuses_without_an_uplink(prov, monkeypatch):
    _record(prov, monkeypatch, {"ip -4 route": ""})
    with pytest.raises(prov.TaskError, match="--printer-ap-internet off"):
        prov.ap_uplink(_online(prov, uplink=None))


def _route_rules(rules):
    return [" ".join(r) for r in rules if r[0] == "route"]


def test_ufw_routes_the_ap_to_the_internet_but_never_to_private_ranges(prov):
    route = _route_rules(prov.printer_ap_ufw_rules(_online(prov), 32768, 60999))
    net = "10.207.0.0/24"
    allow = f"route allow in on wlan0 out on eth0 from {net} comment ankerctl printer-ap internet"
    assert allow in route
    at = route.index(allow)
    for rng in PRIVATE:
        deny = f"route deny in on wlan0 from {net} to {rng} comment ankerctl printer-ap no lan"
        assert route.index(deny) < at  # ufw: the first matching route rule wins
    # anything else stays denied, behind the allow
    assert (
        route.index("route deny in on wlan0 comment ankerctl printer-ap no routing")
        > at
    )
    assert "route deny out on wlan0 comment ankerctl printer-ap no routing" in route


def test_ufw_without_internet_keeps_the_isolated_rules(prov):
    route = _route_rules(prov.printer_ap_ufw_rules(_state(prov), 32768, 60999))
    assert route == [
        "route deny in on wlan0 comment ankerctl printer-ap no routing",
        "route deny out on wlan0 comment ankerctl printer-ap no routing",
    ]


def test_internet_rules_need_the_uplink(prov):
    with pytest.raises(ValueError):
        prov.printer_ap_ufw_rules(_online(prov, uplink=None), 32768, 60999)


def test_turning_internet_on_replaces_the_isolated_rules(
    prov, monkeypatch, files, tmp_path
):
    """A state file from #36/#38 (no AP_INTERNET key): its 'no routing' denials come first in
    ufw's route list and would shadow the new allow, so they are removed before it is added."""
    state = tmp_path / "state" / "state.env"
    state.parent.mkdir()
    old_text = "\n".join(
        line
        for line in prov.render_broker_state(_state(prov)).splitlines()
        if not line.startswith("AP_INTERNET=")
    )
    state.write_text(old_text + "\n")
    calls = _record(prov, monkeypatch, {"ip -4 route": ROUTES})
    prov.t_printer_firewall(
        prov.Context(assume_yes=True, broker=_online(prov, uplink=None))
    )
    deletes = [
        c
        for c in calls
        if c[:2] == ["ufw", "delete"] or c[:3] == ["ufw", "route", "delete"]
    ]
    low, high = prov.ephemeral_port_range()
    assert deletes == [
        prov.ufw_delete_command(r)
        for r in prov.printer_ap_ufw_rules(_state(prov), low, high)
    ]
    first_allow = calls.index(
        [
            "ufw",
            "route",
            "allow",
            "in",
            "on",
            "wlan0",
            "out",
            "on",
            "eth0",
            "from",
            "10.207.0.0/24",
            "comment",
            "ankerctl printer-ap internet",
        ]
    )
    assert all(calls.index(d) < first_allow for d in deletes)
    recorded = files[prov.BROKER_STATE_FILE][0].splitlines()
    assert "AP_INTERNET=on" in recorded and "AP_UPLINK=eth0" in recorded


# --- T-08.2-06/07: the nftables table ----------------------------------------------------------


DNAT = (
    'iifname "wlan0" ip saddr 10.207.0.0/24 ip daddr != 10.207.0.1 tcp dport 8789 '
    "dnat to 10.207.0.1:8789"
)


def test_the_ruleset_redirects_mqtt_and_masquerades_with_internet(prov):
    text = prov.printer_nat_ruleset(_online(prov, uplink_nets=("203.0.113.0/24",)))
    lines = [line.strip() for line in text.splitlines()]
    assert DNAT in lines
    assert 'oifname "eth0" ip saddr 10.207.0.0/24 masquerade' in lines
    assert "table ip ankerctl_printer" in lines
    assert "delete table ip ankerctl_printer" in lines  # atomic replace on reload


def _forward(text):
    lines = [line.strip() for line in text.splitlines()]
    start = lines.index("chain forward {")
    return lines[start + 2 : lines.index("}", start)]


def test_the_forward_filter_isolates_the_ap_without_ufw(prov):
    """Security review of #40: the isolation must not depend on ufw being active. Drop rules
    only (a drop in any table is final), policy accept so other forwarding on the host, such
    as Tailscale or containers, is untouched."""
    text = prov.printer_nat_ruleset(_online(prov, uplink_nets=("203.0.113.0/24",)))
    assert "type filter hook forward priority filter; policy accept;" in text
    rules = _forward(text)
    assert all(rule.endswith(" drop") for rule in rules), rules
    assert 'iifname "wlan0" ip saddr != 10.207.0.0/24 drop' in rules
    assert 'iifname "wlan0" oifname != "eth0" drop' in rules
    assert 'oifname "wlan0" ct state != { established, related } drop' in rules
    blocked = next(r for r in rules if r.startswith('iifname "wlan0" ip daddr {'))
    for rng in (*PRIVATE, "203.0.113.0/24"):
        assert rng in blocked


def test_the_ruleset_without_internet_still_redirects_mqtt(prov):
    text = prov.printer_nat_ruleset(_state(prov))
    lines = [x.strip() for x in text.splitlines()]
    assert DNAT in lines  # T-08.2-07: harmless without a route, kept for a later switch
    assert not [x for x in lines if "masquerade" in x]
    assert _forward(text) == ['iifname "wlan0" drop', 'oifname "wlan0" drop']


def test_ufw_also_denies_the_uplinks_own_networks(prov):
    st = _online(prov, uplink_nets=("203.0.113.0/24",))
    route = _route_rules(prov.printer_ap_ufw_rules(st, 32768, 60999))
    deny = (
        "route deny in on wlan0 from 10.207.0.0/24 to 203.0.113.0/24 "
        "comment ankerctl printer-ap no lan"
    )
    allow = next(r for r in route if r.startswith("route allow"))
    assert route.index(deny) < route.index(allow)


ADDRS = (
    "2: eth0    inet 203.0.113.10/24 brd 203.0.113.255 scope global dynamic eth0\n"
    "2: eth0    inet 192.168.77.5/24 scope global secondary eth0\n"
)
LINK_ROUTES = (
    "203.0.113.0/24 proto kernel scope link src 203.0.113.10\n"
    "198.51.100.0/25 proto static scope link\n"
    "198.51.100.129 proto static scope link\n"
    "garbage line\n"
    "300.1.2.0/24 scope link\n"
    "0.0.0.0/0 scope link\n"
)


def test_the_uplinks_networks_are_discovered_and_validated(prov, monkeypatch):
    """A LAN with public addressing on the uplink stays unreachable: its on-link networks
    join the denials. Covered ones (192.168/16) are not repeated; junk is ignored."""
    _record(
        prov,
        monkeypatch,
        {
            "ip -4 -o addr show dev eth0": ADDRS,
            "ip -4 route show dev eth0": LINK_ROUTES,
        },
    )
    assert prov.uplink_networks("eth0") == (
        "203.0.113.0/24",
        "198.51.100.0/25",
        "198.51.100.129/32",
    )


def test_the_uplink_networks_are_recorded_for_the_undo(prov, monkeypatch):
    _record(
        prov,
        monkeypatch,
        {
            "ip -4 route show default": ROUTES,
            "ip -4 -o addr show dev eth0": ADDRS,
            "ip -4 route show dev eth0": "",
        },
    )
    st = _online(prov, uplink=None)
    prov.resolve_uplink(prov.Context(), st)
    assert (st.uplink, st.uplink_nets) == ("eth0", ("203.0.113.0/24",))
    text = prov.render_broker_state(st)
    assert "AP_UPLINK_NETS=203.0.113.0/24" in text.splitlines()
    again = prov.recorded_broker_state(prov.parse_broker_state(text))
    assert again.uplink_nets == ("203.0.113.0/24",)


@pytest.mark.parametrize("bad", ["203.0.113.5/24", "nope", "0.0.0.0/0", "10.0.0.0/33"])
def test_recorded_uplink_networks_are_validated(prov, bad):
    text = prov.render_broker_state(_online(prov))
    text = text.replace("AP_UPLINK_NETS=", f"AP_UPLINK_NETS={bad}")
    with pytest.raises(ValueError):
        prov.recorded_broker_state(prov.parse_broker_state(text))


def _netns_nft():
    nft, unshare = _tool("nft"), shutil.which("unshare")
    if not (nft and unshare):
        _missing("nft and unshare")
    probe = subprocess.run(
        [unshare, "-rn", nft, "list", "ruleset"], capture_output=True, check=False
    )
    if probe.returncode != 0:
        _missing("unprivileged network namespaces for nft")
    return [unshare, "-rn", "sh", "-c"], nft


@pytest.mark.parametrize("online", [True, False])
def test_nft_loads_the_ruleset_twice_in_a_private_namespace(prov, tmp_path, online):
    """The real nft: the file loads, loads again over itself (the unit's restart), and lists
    the DNAT rule. In a throwaway user and network namespace, never the host's."""
    sh, nft = _netns_nft()
    st = _online(prov, uplink_nets=("203.0.113.0/24",)) if online else _state(prov)
    path = tmp_path / "printer-nat.nft"
    path.write_text(prov.printer_nat_ruleset(st))
    proc = subprocess.run(
        sh
        + [
            f'{nft} -c -f "$1" && {nft} -f "$1" && {nft} -f "$1" && {nft} list ruleset',
            "sh",
            str(path),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    assert "dnat to 10.207.0.1:8789" in proc.stdout
    assert ("masquerade" in proc.stdout) is online
    assert proc.stdout.count("table ip ankerctl_printer") == 1


def test_the_nat_unit_loads_after_ufw_and_removes_its_table_on_stop(prov):
    unit = prov.printer_nat_unit()
    assert f"ExecStart=/usr/sbin/nft -f {prov.PRINTER_NAT_RULES}" in unit
    assert "ExecStop=/usr/sbin/nft delete table ip ankerctl_printer" in unit
    assert "RemainAfterExit=yes" in unit and "Type=oneshot" in unit
    after = next(x for x in unit.splitlines() if x.startswith("After="))
    assert "ufw.service" in after and "nftables.service" in after
    assert "Before=network-pre.target" in unit
    assert "WantedBy=multi-user.target" in unit


def test_the_nat_task_installs_the_table_and_turns_forwarding_on(
    prov, monkeypatch, files
):
    calls = _record(prov, monkeypatch, {"ip -4 route": ROUTES})
    st = _online(prov, uplink=None)
    prov.t_printer_nat(prov.Context(assume_yes=True, broker=st))
    assert st.uplink == "eth0"
    ruleset, mode, _ = files[prov.PRINTER_NAT_RULES]
    assert mode == 0o600 and "masquerade" in ruleset
    assert prov.PRINTER_NAT_UNIT in files
    forward, _, _ = files[prov.FORWARD_SYSCTL_FILE]
    assert "net.ipv4.ip_forward = 1" in forward.splitlines()
    joined = [" ".join(c) for c in calls]
    assert f"nft -c -f {prov.PRINTER_NAT_RULES}" in joined
    assert f"systemctl restart {prov.PRINTER_NAT_UNIT.name}" in joined
    assert f"sysctl -p {prov.FORWARD_SYSCTL_FILE}" in joined


def test_the_nat_task_without_internet_drops_its_forwarding(prov, monkeypatch, files):
    prov.FORWARD_SYSCTL_FILE.write_text("net.ipv4.ip_forward = 1\n")
    calls = _record(prov, monkeypatch, {"ip -4 route": ROUTES})
    prov.t_printer_nat(prov.Context(assume_yes=True, broker=_state(prov)))
    assert "masquerade" not in files[prov.PRINTER_NAT_RULES][0]
    assert not prov.FORWARD_SYSCTL_FILE.exists()
    assert ["sysctl", "-w", "net.ipv4.ip_forward=0"] in calls


def test_forwarding_stays_on_when_something_else_sets_it(prov, monkeypatch, files):
    prov.FORWARD_SYSCTL_FILE.write_text("net.ipv4.ip_forward = 1\n")
    calls = _record(prov, monkeypatch)
    monkeypatch.setattr(
        prov, "forwarding_set_elsewhere", lambda **kw: Path("/etc/sysctl.d/99-x.conf")
    )
    prov.disable_forwarding(prov.Context(assume_yes=True))
    assert not prov.FORWARD_SYSCTL_FILE.exists()
    assert ["sysctl", "-w", "net.ipv4.ip_forward=0"] not in calls


def test_forwarding_set_elsewhere_reads_sysctl_and_ufw_files(prov, tmp_path):
    d = tmp_path / "sysctl.d"
    d.mkdir()
    ours = d / "91-ankerctl-printer-ap.conf"
    ours.write_text("net.ipv4.ip_forward = 1\n")
    (d / "50-other.conf").write_text("# net.ipv4.ip_forward = 1\nvm.swappiness=1\n")
    assert prov.forwarding_set_elsewhere(dirs=(d,), files=(), exclude=ours) is None
    ts = d / "99-tailscale.conf"
    ts.write_text("net.ipv4.ip_forward = 1\n")
    assert prov.forwarding_set_elsewhere(dirs=(d,), files=(), exclude=ours) == ts
    ts.unlink()
    ufw = tmp_path / "ufw-sysctl.conf"
    ufw.write_text("net/ipv4/ip_forward=1\n")
    assert prov.forwarding_set_elsewhere(dirs=(d,), files=(ufw,), exclude=ours) == ufw
    ufw.write_text("net.ipv4.conf.all.forwarding=1\n")
    assert prov.forwarding_set_elsewhere(dirs=(d,), files=(ufw,), exclude=ours) == ufw
    ufw.write_text("net.ipv4.ip_forward=0\n")
    assert prov.forwarding_set_elsewhere(dirs=(d,), files=(ufw,), exclude=ours) is None


def test_the_forwarding_drop_in_is_not_the_sysctl_tasks_file(prov):
    assert prov.FORWARD_SYSCTL_FILE != prov.SYSCTL_FILE
    assert prov.FORWARD_SYSCTL_FILE.parent == prov.SYSCTL_FILE.parent


def test_the_nat_task_runs_before_the_ap_and_after_the_firewall(prov):
    names = list(prov.BROKER_TASKS)
    assert names.index("printer-firewall") < names.index("printer-nat")
    assert names.index("printer-nat") < names.index("printer-ap")


# --- --cloud-broker undoes it -----------------------------------------------------------------


def test_cloud_broker_removes_nat_forwarding_and_routes(prov, monkeypatch, files):
    st = _online(prov)
    prov.BROKER_STATE_FILE.parent.mkdir()
    prov.BROKER_STATE_FILE.write_text(prov.render_broker_state(st))
    prov.FORWARD_SYSCTL_FILE.write_text("net.ipv4.ip_forward = 1\n")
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
