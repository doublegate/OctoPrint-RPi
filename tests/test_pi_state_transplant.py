"""Tests for deploy/pi_state_transplant.py: export and import against fake root trees.

The tool is run in-process with the hidden --root option, so nothing needs root: ownership
changes are skipped off the live root, and gpg runs with a throwaway home directory.
"""

import importlib.util
import io
import json
import os
import shutil
import sqlite3
import stat
import subprocess
import sys
import tarfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SPEC = importlib.util.spec_from_file_location(
    "pi_state_transplant", ROOT / "deploy" / "pi_state_transplant.py"
)
assert SPEC is not None and SPEC.loader is not None
pst = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = pst  # dataclasses resolve their module through sys.modules
SPEC.loader.exec_module(pst)

pytestmark = pytest.mark.skipif(shutil.which("gpg") is None, reason="gpg not installed")

SECRETS = {
    "etc/ankerctl.env": "ANKERCTL_API_KEY=SECRET-API-KEY-111\nFLASK_SECRET_KEY=SECRET-FLASK-222\n",
    "home/pi/.config/ankerctl/default.json": '{"mqtt_key": "SECRET-MQTT-333"}',
    "home/pi/.config/ankerctl/camera_token.key": "SECRET-CAM-444",
    "etc/caddy/Caddyfile": "basic_auth { printer $2a$14$SECRETHASH555 }\n",
    "etc/ssh/ssh_host_ed25519_key": "SECRET-HOSTKEY-666",
    "etc/ssh/ssh_host_ed25519_key.pub": "ssh-ed25519 AAAAPUBLIC host",
    "home/pi/.ssh/authorized_keys": "ssh-ed25519 AAAAUSER user@desk\n",
    "var/lib/tailscale/tailscaled.state": '{"node": "SECRET-TS-777"}',
    "etc/NetworkManager/system-connections/wifi.nmconnection": "[wifi-security]\npsk=SECRET-PSK-888\n",
    "home/pi/.config/ankerctl/captures/print.mp4": "VIDEO",
}
MODES = {
    "etc/ankerctl.env": 0o600,
    "home/pi/.config/ankerctl/default.json": 0o600,
    "etc/ssh/ssh_host_ed25519_key": 0o600,
    "etc/ssh/ssh_host_ed25519_key.pub": 0o644,
    "etc/NetworkManager/system-connections/wifi.nmconnection": 0o600,
    "var/lib/tailscale/tailscaled.state": 0o600,
}
SHADOW_HASH = "$y$j9T$SECRETSALT$SECRETSHADOWHASH999"
MARKERS = ("SECRET-", "SECRETHASH", "SECRETSHADOW")


@pytest.fixture
def old_root(tmp_path):
    root = tmp_path / "old"
    for rel, content in SECRETS.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content)
        os.chmod(p, MODES.get(rel, 0o644))
    (root / "etc/shadow").write_text(
        f"root:*:20000::::::\npi:{SHADOW_HASH}:20000:0:99999:7:::\n"
    )
    (root / "etc/group").write_text(
        "sudo:x:27:pi\nvideo:x:44:pi,webcam\ndialout:x:20:pi\npi:x:1000:\n"
    )
    (root / "etc/os-release").write_text(
        'PRETTY_NAME="Raspbian GNU/Linux 12 (bookworm)"\n'
    )
    db = root / "home/pi/.config/ankerctl/history.db"
    conn = sqlite3.connect(db)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("CREATE TABLE t (v TEXT)")
    conn.execute("INSERT INTO t VALUES ('in-the-wal')")
    conn.commit()  # stays in the -wal file while this connection is open
    yield root
    conn.close()


@pytest.fixture
def passfile(tmp_path):
    p = tmp_path / "pass"
    p.write_text("correct horse battery staple\n")
    os.chmod(p, 0o600)
    return p


def _run(capsys, *argv):
    code = pst.main(list(argv))
    out = capsys.readouterr()
    return code, out.out + out.err


def _export(capsys, old_root, passfile, tmp_path, *extra):
    archive = tmp_path / "state.tar.gpg"
    code, out = _run(
        capsys,
        "export",
        "--root",
        str(old_root),
        "--passphrase-file",
        str(passfile),
        "--output",
        str(archive),
        *extra,
    )
    assert code == 0
    return archive, out


def test_list_names_every_category_without_secrets(capsys, old_root):
    code, out = _run(capsys, "export", "--root", str(old_root), "--list")
    assert code == 0
    for rel in (
        "etc/ankerctl.env",
        "tailscaled.state",
        "wifi.nmconnection",
        "ssh_host_ed25519_key",
        "history.db",
    ):
        assert rel in out
    assert not any(m in out for m in MARKERS)


def test_round_trip_restores_bytes_and_modes(capsys, old_root, passfile, tmp_path):
    archive, out = _export(capsys, old_root, passfile, tmp_path)
    assert stat.S_IMODE(archive.stat().st_mode) == 0o600
    blob = archive.read_bytes()
    assert not any(m.encode() in blob for m in MARKERS), "the archive must be encrypted"
    assert not any(m in out for m in MARKERS)

    new_root = tmp_path / "new"
    (new_root / "etc/ssh").mkdir(parents=True)
    (new_root / "etc/ssh/ssh_host_ed25519_key").write_text("NEW-CARD-KEY")
    code, out = _run(
        capsys,
        "import",
        str(archive),
        "--root",
        str(new_root),
        "--passphrase-file",
        str(passfile),
    )
    assert code == 0
    assert not any(m in out for m in MARKERS)
    for rel, content in SECRETS.items():
        restored = new_root / rel
        assert restored.read_text() == content, rel
        assert stat.S_IMODE(restored.stat().st_mode) == MODES.get(rel, 0o644), rel
    backups = list((new_root / "etc/ssh").glob("ssh_host_ed25519_key.bak-*"))
    assert backups and backups[0].read_text() == "NEW-CARD-KEY", (
        "replaced files are kept"
    )


def test_sqlite_copy_includes_uncheckpointed_wal(capsys, old_root, passfile, tmp_path):
    archive, _ = _export(capsys, old_root, passfile, tmp_path)
    new_root = tmp_path / "new"
    new_root.mkdir()  # the import writes below an existing root, as on a real card
    _run(
        capsys,
        "import",
        str(archive),
        "--root",
        str(new_root),
        "--passphrase-file",
        str(passfile),
    )
    db = new_root / "home/pi/.config/ankerctl/history.db"
    conn = sqlite3.connect(db)
    try:
        assert conn.execute("SELECT v FROM t").fetchall() == [("in-the-wal",)]
    finally:
        conn.close()
    assert not (new_root / "home/pi/.config/ankerctl/history.db-wal").exists()


def test_no_media_leaves_captures_out(capsys, old_root, passfile, tmp_path):
    _archive, out = _export(capsys, old_root, passfile, tmp_path, "--no-media")
    assert "print.mp4" not in out
    assert "default.json" in out


def test_dry_run_writes_nothing(capsys, old_root, passfile, tmp_path):
    archive, _ = _export(capsys, old_root, passfile, tmp_path)
    new_root = tmp_path / "new"
    new_root.mkdir()
    code, out = _run(
        capsys,
        "import",
        str(archive),
        "--root",
        str(new_root),
        "--passphrase-file",
        str(passfile),
        "--dry-run",
    )
    assert code == 0
    assert "would install /etc/ankerctl.env" in out
    assert "would set the password hash of 'pi'" in out
    assert list(new_root.iterdir()) == []


def test_wrong_passphrase_is_refused(capsys, old_root, passfile, tmp_path):
    archive, _ = _export(capsys, old_root, passfile, tmp_path)
    other = tmp_path / "other"
    other.write_text("a different passphrase entirely\n")
    os.chmod(other, 0o600)
    with pytest.raises(SystemExit):
        pst.main(
            [
                "import",
                str(archive),
                "--root",
                str(tmp_path / "new"),
                "--passphrase-file",
                str(other),
            ]
        )


def test_readable_passphrase_file_and_short_passphrase_are_refused(old_root, tmp_path):
    loose = tmp_path / "loose"
    loose.write_text("correct horse battery staple\n")
    os.chmod(loose, 0o644)
    with pytest.raises(SystemExit):
        pst.main(
            [
                "export",
                "--root",
                str(old_root),
                "--passphrase-file",
                str(loose),
                "--output",
                str(tmp_path / "a"),
            ]
        )
    short = tmp_path / "short"
    short.write_text("tooshort\n")
    os.chmod(short, 0o600)
    with pytest.raises(SystemExit):
        pst.main(
            [
                "export",
                "--root",
                str(old_root),
                "--passphrase-file",
                str(short),
                "--output",
                str(tmp_path / "b"),
            ]
        )


def test_tampered_file_fails_the_manifest_check(tmp_path):
    staging = tmp_path / "staging"
    (staging / "files/etc").mkdir(parents=True)
    (staging / "files/etc/ankerctl.env").write_text("changed")
    manifest = {
        "format": pst.FORMAT_VERSION,
        "created": "x",
        "source_host": "h",
        "source_os": "o",
        "items": [
            {
                "category": "ankerctl-env",
                "path": "/etc/ankerctl.env",
                "owner": "root",
                "group": "root",
                "mode": 384,
                "sha256": "0" * 64,
                "size": 7,
                "kind": "file",
            }
        ],
        "shadow_users": [],
        "groups": {},
    }
    (staging / "manifest.json").write_text(json.dumps(manifest))
    blob = pst._tar_dir(staging)
    with pytest.raises(SystemExit):
        pst.unpack(blob, tmp_path / "out")


def test_path_traversal_members_are_refused(tmp_path):
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        data = b"evil"
        info = tarfile.TarInfo("../escape")
        info.size = len(data)
        tar.addfile(info, io.BytesIO(data))
    (tmp_path / "out").mkdir()
    with pytest.raises(SystemExit):
        pst.unpack(buf.getvalue(), tmp_path / "out")
    assert not (tmp_path / "escape").exists()


def test_logins_carry_the_hash_and_groups_but_never_print_them(
    capsys, old_root, passfile, tmp_path
):
    archive, out = _export(capsys, old_root, passfile, tmp_path)
    assert "password hashes for: pi" in out
    assert SHADOW_HASH not in out
    code, out = _run(
        capsys,
        "import",
        str(archive),
        "--root",
        str(tmp_path / "new"),
        "--passphrase-file",
        str(passfile),
        "--dry-run",
    )
    assert code == 0
    assert (
        "dialout, pi, sudo, video" not in out
    )  # 'pi' is pi's own group, not a member list entry
    assert "sudo" in out and "video" in out
    assert SHADOW_HASH not in out


# --- hardening: the archive is not trusted beyond its encryption ----------------------------


def _item(**over):
    raw = {
        "category": "ankerctl-env",
        "path": "/etc/ankerctl.env",
        "owner": "root",
        "group": "root",
        "mode": 0o600,
        "sha256": "0" * 64,
        "size": 1,
        "kind": "file",
    }
    raw.update(over)
    return raw


def test_unencrypted_openpgp_input_is_refused(tmp_path, passfile):
    plain = tmp_path / "plain.gpg"
    subprocess.run(
        ["gpg", "--homedir", str(tmp_path), "--batch", "--quiet", "--store",
         "--output", str(plain)],
        input=b"not encrypted",
        check=True,
    )  # fmt: skip
    with pytest.raises(SystemExit):
        pst.main(
            ["import", str(plain), "--root", str(tmp_path / "new"),
             "--passphrase-file", str(passfile), "--dry-run"]
        )  # fmt: skip


@pytest.mark.parametrize(
    "over",
    [
        {"path": "/etc/cron.d/evil"},  # outside the category's allowlist
        {"category": "caddy", "path": "/etc/caddy/../sudoers"},
        {
            "category": "ankerctl-data",
            "path": "/home/pi/.config/ankerctl/../../.bashrc",
        },
        {"category": "ankerctl-data", "path": "/home/pi/.config/ankerctl/./x"},
        {
            "category": "wifi",
            "path": "/etc/NetworkManager/system-connections/a/b.nmconnection",
        },
        {"category": "no-such-category"},
        {"path": 5},
        {"kind": "symlink"},
    ],
)
def test_manifest_paths_outside_the_category_are_refused(over):
    with pytest.raises(SystemExit):
        pst.validate_item(_item(**over))


def test_owner_and_mode_come_from_the_category_not_the_archive():
    data = pst.validate_item(
        _item(category="ankerctl-data", path="/home/pi/.config/ankerctl/x",
              owner="root", group="shadow", mode=0o6777)
    )  # fmt: skip
    assert (data.owner, data.group, data.mode) == ("pi", "pi", 0o755)
    env = pst.validate_item(_item(owner="pi", mode=0o4777))
    assert (env.owner, env.group, env.mode) == ("root", "root", 0o600)
    caddy = pst.validate_item(
        _item(category="caddy", path="/etc/caddy/Caddyfile", mode=0o777)
    )
    assert caddy.mode == 0o644


def test_logins_accept_only_pi_and_root_with_well_formed_hashes():
    good = "$y$j9T$salt$hash"
    shadow, groups = pst.validate_logins(
        {"pi": good, "root": good}, {"pi": ["sudo", "video", "shadow", "docker", 3]}
    )
    assert shadow == {"pi": good, "root": good}
    assert groups == {"pi": ["sudo", "video"]}
    for bad_shadow in (
        {"mallory": good},
        {"pi": "$y$a:b"},
        {"pi": "$y$a b"},
        {"pi": "plain"},
    ):
        with pytest.raises(SystemExit):
            pst.validate_logins(bad_shadow, {})
    with pytest.raises(SystemExit):
        pst.validate_logins({}, {"root": ["sudo"]})


def test_install_refuses_a_symlink_in_the_parent_chain(tmp_path):
    root = tmp_path / "root"
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (root / "home/pi").mkdir(parents=True)
    (root / "home/pi/.config").symlink_to(elsewhere)
    staged = tmp_path / "staged"
    staged.write_text("data")
    item = pst.validate_item(
        _item(category="ankerctl-data", path="/home/pi/.config/ankerctl/default.json")
    )
    with pytest.raises(SystemExit):
        pst._install(staged, root, item, chown=False, stamp="t")
    assert list(elsewhere.iterdir()) == []


def test_install_replaces_a_planted_symlink_instead_of_writing_through_it(tmp_path):
    root = tmp_path / "root"
    target = tmp_path / "victim"
    target.write_text("untouched")
    (root / "etc").mkdir(parents=True)
    (root / "etc/ankerctl.env").symlink_to(target)
    staged = tmp_path / "staged"
    staged.write_text("new")
    pst._install(staged, root, pst.validate_item(_item()), chown=False, stamp="t")
    assert target.read_text() == "untouched"
    installed = root / "etc/ankerctl.env"
    assert not installed.is_symlink() and installed.read_text() == "new"
    assert stat.S_IMODE(installed.stat().st_mode) == 0o600


def test_export_does_not_follow_a_symlinked_data_directory(tmp_path):
    root = tmp_path / "root"
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret").write_text("x")
    (root / "home/pi/.config").mkdir(parents=True)
    (root / "home/pi/.config/ankerctl").symlink_to(outside)
    assert pst.collect_paths(root, {"ankerctl-data"}, with_media=True) == []
