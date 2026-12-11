"""Tests for the provisioning script's firewall task (deploy/provision_ankerctl_host.py).

The task runs as root but reads a config file the service user controls, so these tests pin
the input validation and the rule set it produces.  No ufw or root access is needed: ``run``
is replaced by a recorder.
"""

import importlib.util
import json
import os
import sys
import types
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


@pytest.fixture
def home(tmp_path, prov, monkeypatch):
    cfg_dir = tmp_path / ".config" / "ankerctl"
    cfg_dir.mkdir(parents=True)
    monkeypatch.setattr(
        prov.pwd,
        "getpwnam",
        lambda user: types.SimpleNamespace(pw_dir=str(tmp_path), pw_uid=os.getuid()),
    )
    return cfg_dir


def _ctx(**kw):
    return types.SimpleNamespace(
        **{
            "service_user": "pi",
            "dry_run": False,
            "enable_firewall": False,
            "note": print,
            **kw,
        }
    )


def _write(cfg_dir, printers):
    (cfg_dir / "default.json").write_text(json.dumps({"printers": printers}))


# --- printer_lan_ips -----------------------------------------------------------------------


def test_accepts_only_rfc1918_hosts_canonically(prov, home):
    _write(
        home,
        [
            {"ip_addr": "192.168.1.10"},
            {"ip_addr": "10.0.0.7"},
            {"ip_addr": "172.16.5.1"},
            {"ip_addr": "192.168.1.10"},  # duplicate
            {"ip_addr": "0.0.0.0"},
            {"ip_addr": "255.255.255.255"},
            {"ip_addr": "127.0.0.1"},
            {"ip_addr": "8.8.8.8"},
            {"ip_addr": "192.0.2.20"},
            {"ip_addr": "240.0.0.1"},
            {"ip_addr": "100.64.0.1"},
            {"ip_addr": "192.168.0.0"},
            {"ip_addr": "10.255.255.255"},
            {"ip_addr": "; rm -rf /"},
            {"ip_addr": "printer.lan"},
            {"ip_addr": ""},
            {},
        ],
    )
    assert prov.printer_lan_ips(_ctx()) == ["192.168.1.10", "10.0.0.7", "172.16.5.1"]


@pytest.mark.parametrize(
    "payload",
    [
        "[]",
        '"x"',
        "null",
        '{"printers": "x"}',
        '{"printers": [1, "a", null]}',
        "{bad json",
    ],
)
def test_malformed_config_yields_nothing(prov, home, payload):
    (home / "default.json").write_text(payload)
    assert prov.printer_lan_ips(_ctx()) == []


def test_missing_service_user_yields_nothing(prov, monkeypatch):
    def missing(user):
        raise KeyError(user)

    monkeypatch.setattr(prov.pwd, "getpwnam", missing)
    assert prov.printer_lan_ips(_ctx()) == []


def test_refuses_symlinked_parent_directory(prov, home, tmp_path):
    elsewhere = tmp_path / "elsewhere" / "ankerctl"
    elsewhere.mkdir(parents=True)
    (elsewhere / "default.json").write_text(
        json.dumps({"printers": [{"ip_addr": "192.168.1.5"}]})
    )
    (home / "default.json").unlink(missing_ok=True)
    home.rmdir()
    home.symlink_to(elsewhere)  # ~/.config/ankerctl -> elsewhere
    assert prov.printer_lan_ips(_ctx()) == []


def test_refuses_symlinked_config(prov, home, tmp_path):
    real = tmp_path / "elsewhere.json"
    real.write_text(json.dumps({"printers": [{"ip_addr": "192.168.1.5"}]}))
    (home / "default.json").symlink_to(real)
    assert prov.printer_lan_ips(_ctx()) == []


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="needs mkfifo")
def test_refuses_fifo_without_blocking(prov, home):
    os.mkfifo(home / "default.json")
    assert prov.printer_lan_ips(_ctx()) == []  # returns instead of hanging


def test_refuses_oversized_config(prov, home, monkeypatch):
    monkeypatch.setattr(prov, "_PRINTER_CONFIG_MAX_BYTES", 64)
    _write(home, [{"ip_addr": "192.168.1.5", "pad": "x" * 200}])
    assert prov.printer_lan_ips(_ctx()) == []


# --- stale rule pruning --------------------------------------------------------------------

ADDED = """Added user rules (see 'ufw status' for running firewall):
ufw allow 22/tcp comment 'ssh'
ufw allow 443/tcp comment 'caddy https'
ufw deny from 192.168.1.10 to any port 41641 proto udp comment 'not tailscaled from 192.168.1.10'
ufw allow from 192.168.1.10 to any port 32768:60999 proto udp comment 'ankerctl pppp 192.168.1.10'
ufw deny from 192.168.1.20 to any port 41641 proto udp comment 'not tailscaled from 192.168.1.20'
ufw allow from 192.168.1.20 to any port 32768:60999 proto udp comment 'ankerctl pppp 192.168.1.20'
ufw allow from 192.168.1.30 to any port 8080 proto tcp comment 'someone else'
"""


def test_prunes_rules_for_printers_no_longer_configured(prov):
    stale = prov.stale_pppp_rules(ADDED, ["192.168.1.10"], 32768, 60999)
    assert stale == [
        [
            "allow",
            "from",
            "192.168.1.20",
            "to",
            "any",
            "port",
            "32768:60999",
            "proto",
            "udp",
        ],
        ["deny", "from", "192.168.1.20", "to", "any", "port", "41641", "proto", "udp"],
    ]


def test_prunes_allow_rules_for_a_changed_port_range(prov):
    stale = prov.stale_pppp_rules(ADDED, ["192.168.1.10", "192.168.1.20"], 32768, 61000)
    assert [r[0] for r in stale] == ["allow", "allow"]


def test_port_range_match_is_exact(prov):
    near_miss = ADDED.replace("32768:60999", "32768:6099")
    stale = prov.stale_pppp_rules(
        near_miss, ["192.168.1.10", "192.168.1.20"], 32768, 60999
    )
    assert [r[0] for r in stale] == ["allow", "allow"]


def test_never_touches_other_rules(prov):
    stale = prov.stale_pppp_rules(ADDED, [], 32768, 60999)
    assert all("8080" not in r and "22/tcp" not in r for r in stale)
    assert len(stale) == 4


# --- the task ------------------------------------------------------------------------------


def _record(prov, monkeypatch, fail_on=None, added=""):
    calls = []

    def fake_run(ctx, cmd, check=True, capture=False, **kw):
        calls.append(cmd)
        if cmd[:3] == ["ufw", "show", "added"]:
            return added
        if fail_on and fail_on in cmd and check:
            raise prov.TaskError(f"failed: {cmd}")
        return ""

    monkeypatch.setattr(prov, "run", fake_run)
    monkeypatch.setattr(prov, "have_cmd", lambda name: True)
    monkeypatch.setattr(prov, "ephemeral_port_range", lambda: (32768, 60999))
    return calls


def test_rule_order_deny_before_allow(prov, home, monkeypatch):
    _write(home, [{"ip_addr": "192.168.1.10"}])
    calls = _record(prov, monkeypatch)
    prov.t_firewall(_ctx())
    pppp = [c for c in calls if "192.168.1.10" in c]
    assert pppp[0][:4] == ["ufw", "insert", "1", "deny"] and "41641" in pppp[0]
    assert pppp[1][:2] == ["ufw", "allow"] and "32768:60999" in pppp[1]


def test_deny_failure_fails_closed(prov, home, monkeypatch):
    _write(home, [{"ip_addr": "192.168.1.10"}])
    calls = _record(prov, monkeypatch, fail_on="deny")
    with pytest.raises(prov.TaskError):
        prov.t_firewall(_ctx())
    assert not any(c[:2] == ["ufw", "allow"] and "192.168.1.10" in c for c in calls)


def test_no_printer_means_no_pppp_rule(prov, home, monkeypatch):
    calls = _record(prov, monkeypatch)
    prov.t_firewall(_ctx())
    assert not any(c[1] in ("allow", "insert") and "udp" in c for c in calls)


def test_allow_rule_accepts_any_printer_source_port(prov, home, monkeypatch):
    # On the reference Pi (2026-12-11) the printer answered PPPP sessions from source ports
    # 10583, 11838, 13868 and 15744, never 32108, so a source-port rule dropped every reply.
    _write(home, [{"ip_addr": "192.168.1.10"}])
    calls = _record(prov, monkeypatch)
    prov.t_firewall(_ctx())
    allow = [c for c in calls if c[:2] == ["ufw", "allow"] and "192.168.1.10" in c]
    assert allow == [
        [
            "ufw",
            "allow",
            "in",
            "proto",
            "udp",
            "from",
            "192.168.1.10",
            "to",
            "any",
            "port",
            "32768:60999",
            "comment",
            "ankerctl pppp 192.168.1.10",
        ]
    ]


LEGACY = (
    "ufw allow from 192.168.1.10 port 32108 to any port 32768:60999 proto udp"
    " comment 'ankerctl pppp 192.168.1.10'\n"
)


def test_legacy_source_port_rule_is_replaced(prov):
    stale = prov.stale_pppp_rules(LEGACY, ["192.168.1.10"], 32768, 60999)
    assert stale == [
        [
            "allow",
            "from",
            "192.168.1.10",
            "port",
            "32108",
            "to",
            "any",
            "port",
            "32768:60999",
            "proto",
            "udp",
        ]
    ]


def test_current_rule_is_kept(prov):
    current = LEGACY.replace(" port 32108 to", " to")
    assert prov.stale_pppp_rules(current, ["192.168.1.10"], 32768, 60999) == []


def test_task_prunes_stale_rules(prov, home, monkeypatch):
    _write(home, [{"ip_addr": "192.168.1.10"}])
    calls = _record(prov, monkeypatch, added=ADDED)
    prov.t_firewall(_ctx())
    deletes = [c for c in calls if c[:2] == ["ufw", "delete"] and "192.168.1.20" in c]
    assert len(deletes) == 2


def test_failed_stale_allow_delete_keeps_its_deny(prov, home, monkeypatch):
    _write(home, [{"ip_addr": "192.168.1.10"}])
    calls = _record(prov, monkeypatch, fail_on="delete", added=ADDED)
    with pytest.raises(prov.TaskError):
        prov.t_firewall(_ctx())
    deletes = [c for c in calls if c[:2] == ["ufw", "delete"] and "192.168.1.20" in c]
    assert deletes and deletes[0][2] == "allow"
    assert not any(c[2] == "deny" for c in deletes), (
        "deny deleted after its allow failed"
    )


# --- the "ufw not enabled" warning ---------------------------------------------------------


def _warnings(prov, monkeypatch, status):
    calls = _record(prov, monkeypatch)
    real_run = prov.run

    def fake_run(ctx, cmd, check=True, capture=False, **kw):
        if cmd[:2] == ["ufw", "status"]:
            calls.append(cmd)
            return status
        return real_run(ctx, cmd, check=check, capture=capture, **kw)

    monkeypatch.setattr(prov, "run", fake_run)
    warned = []
    monkeypatch.setattr(prov, "warn", lambda msg: warned.append(msg))
    prov.t_firewall(_ctx())
    return [w for w in warned if "not enabled" in w]


def test_no_not_enabled_warning_when_ufw_is_active(prov, home, monkeypatch):
    # Seen on the reference Pi 2026-12-11: ufw had been on for days, yet the task said
    # "rules staged but ufw not enabled".
    assert _warnings(prov, monkeypatch, "Status: active\n\nTo   Action   From\n") == []


def test_not_enabled_warning_when_ufw_is_inactive(prov, home, monkeypatch):
    assert len(_warnings(prov, monkeypatch, "Status: inactive\n")) == 1


def test_not_enabled_warning_when_status_is_unknown(prov, home, monkeypatch):
    # A dry run or a failed `ufw status` returns nothing: keep warning rather than guess.
    assert len(_warnings(prov, monkeypatch, "")) == 1
