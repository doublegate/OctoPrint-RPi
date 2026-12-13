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
    "home/pi/.config/ankerctl/camera_token.key": 0o600,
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
    backups = list((new_root / "etc/ssh").glob(".ssh_host_ed25519_key.bak-*"))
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


# --- review round: agy and Codex findings ---------------------------------------------------


def _import(capsys, archive, new_root, passfile, *extra):
    return _run(
        capsys, "import", str(archive), "--root", str(new_root),
        "--passphrase-file", str(passfile), *extra,
    )  # fmt: skip


def test_export_leaves_out_earlier_backups_so_the_archive_stays_importable(
    capsys, old_root, passfile, tmp_path
):
    (old_root / "etc/ssh/ssh_host_ed25519_key.bak-20261206191733").write_text("OLD")
    (old_root / "etc/ssh/ssh_host_ed25519_key-cert.pub").write_text("CERT")
    (old_root / "home/pi/.config/ankerctl/default.json.bak-20261206191733").write_text(
        "{}"
    )
    names = [p.name for _, p in pst.collect_paths(old_root, set(pst.CATEGORIES), True)]
    assert not [n for n in names if ".bak-" in n or n.endswith("-cert.pub")]
    archive, _ = _export(capsys, old_root, passfile, tmp_path)
    new_root = tmp_path / "new"
    new_root.mkdir()
    code, _ = _import(capsys, archive, new_root, passfile, "--dry-run")
    assert code == 0


def test_new_parent_directories_get_modes_their_readers_need(
    capsys, old_root, passfile, tmp_path
):
    archive, _ = _export(capsys, old_root, passfile, tmp_path)
    new_root = tmp_path / "new"
    new_root.mkdir()
    assert _import(capsys, archive, new_root, passfile)[0] == 0
    modes = {
        "etc/caddy": 0o755,  # the caddy user must reach the Caddyfile
        "etc/ssh": 0o755,
        "var/lib/tailscale": 0o700,
        "etc/NetworkManager/system-connections": 0o700,
        "home/pi/.ssh": 0o700,
        "home/pi/.config/ankerctl": 0o700,
    }
    for rel, mode in modes.items():
        assert stat.S_IMODE((new_root / rel).stat().st_mode) == mode, rel


def test_import_moves_stale_sqlite_side_files_aside(
    capsys, old_root, passfile, tmp_path
):
    archive, _ = _export(capsys, old_root, passfile, tmp_path)
    new_root = tmp_path / "new"
    data = new_root / "home/pi/.config/ankerctl"
    data.mkdir(parents=True)
    (data / "history.db-wal").write_text("stale")
    (data / "history.db-shm").write_text("stale")
    assert _import(capsys, archive, new_root, passfile)[0] == 0
    assert not (data / "history.db-wal").exists()
    assert not (data / "history.db-shm").exists()
    assert list(data.glob(".history.db-wal.bak-*"))
    conn = sqlite3.connect(data / "history.db")
    try:
        assert conn.execute("SELECT v FROM t").fetchall() == [("in-the-wal",)]
    finally:
        conn.close()


def test_export_fails_rather_than_copy_a_database_it_cannot_read_consistently(
    old_root, tmp_path, monkeypatch
):
    def locked(src, dst):
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(pst, "_copy_sqlite", locked)
    staging = tmp_path / "staging"
    staging.mkdir()
    with pytest.raises(SystemExit):
        pst.stage_export(old_root, staging, {"ankerctl-data"}, True)


def test_a_db_named_file_that_is_not_sqlite_is_copied_as_bytes(old_root, tmp_path):
    (old_root / "home/pi/.config/ankerctl/notes.db").write_text("plain text")
    staging = tmp_path / "staging"
    staging.mkdir()
    manifest = pst.stage_export(old_root, staging, {"ankerctl-data"}, True)
    kinds = {Path(i.path).name: i.kind for i in manifest.items}
    assert kinds["notes.db"] == "file"
    assert kinds["history.db"] == "sqlite"


def test_side_files_the_copy_creates_belong_to_the_database_owner(
    tmp_path, monkeypatch
):
    db = tmp_path / "closed.db"
    conn = sqlite3.connect(db)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("CREATE TABLE t (v)")
    conn.commit()
    conn.close()  # the last close removes -wal and -shm
    before = {p.name for p in tmp_path.iterdir()}
    chowned = []
    monkeypatch.setattr(
        pst.os,
        "chown",
        lambda p, u, g, follow_symlinks=True: chowned.append((Path(p).name, u, g)),
    )
    pst._copy_sqlite(db, tmp_path / "copy.db")
    created = {p.name for p in tmp_path.iterdir()} - before - {"copy.db"}
    st = db.stat()
    assert {name for name, _, _ in chowned} == created
    assert all((u, g) == (st.st_uid, st.st_gid) for _, u, g in chowned)


@pytest.mark.parametrize(
    "manifest_text", ["not json", '{"format": 1, "items": "x"}', None]
)
def test_malformed_manifest_is_refused_cleanly(tmp_path, manifest_text):
    staging = tmp_path / "staging"
    staging.mkdir()
    if manifest_text is not None:
        (staging / "manifest.json").write_text(manifest_text)
    (staging / "placeholder").write_text("x")
    with pytest.raises(SystemExit):
        pst.unpack(pst._tar_dir(staging), tmp_path / "out")


def test_duplicate_manifest_paths_are_refused(tmp_path):
    staging = tmp_path / "staging"
    (staging / "files/etc").mkdir(parents=True)
    (staging / "files/etc/ankerctl.env").write_text("x")
    item = _item(sha256=pst._sha256(staging / "files/etc/ankerctl.env"))
    manifest = {"format": pst.FORMAT_VERSION, "items": [item, item], "groups": {}}
    (staging / "manifest.json").write_text(json.dumps(manifest))
    with pytest.raises(SystemExit):
        pst.unpack(pst._tar_dir(staging), tmp_path / "out")


def test_plaintext_is_never_staged_on_disk(monkeypatch, tmp_path):
    monkeypatch.setattr(pst, "SHM", tmp_path / "no-shm")
    with pytest.raises(SystemExit):
        pst._ram_dir()


def test_export_refuses_when_staging_would_not_fit_in_ram(
    capsys, old_root, passfile, tmp_path, monkeypatch
):
    monkeypatch.setattr(pst, "_ram_free", lambda: 10)
    with pytest.raises(SystemExit):
        _export(capsys, old_root, passfile, tmp_path)
    assert "--no-media" in capsys.readouterr().err


def test_existing_output_is_refused_before_any_work(old_root, passfile, tmp_path):
    out = tmp_path / "exists.tar.gpg"
    out.write_text("keep me")
    with pytest.raises(SystemExit):
        pst.main(
            [
                "export",
                "--root",
                str(old_root),
                "--passphrase-file",
                str(passfile),
                "--output",
                str(out),
            ]
        )
    assert out.read_text() == "keep me"


def test_passphrase_file_keeps_inner_and_boundary_spaces(tmp_path):
    p = tmp_path / "pass"
    p.write_text("  spaced passphrase here  \n")
    os.chmod(p, 0o600)
    args = pst.parse_args(["import", "x", "--passphrase-file", str(p)])
    assert pst._passphrase(args, confirm=False) == "  spaced passphrase here  "


def test_only_services_that_were_running_are_stopped_and_started_again(monkeypatch):
    calls = []
    monkeypatch.setattr(pst, "_systemctl", lambda *a: calls.append(a) or 0)
    monkeypatch.setattr(pst, "_is_active", lambda unit: unit == "ankerctl")
    monkeypatch.setattr(pst.shutil, "which", lambda name: "/usr/bin/" + name)
    with (
        pytest.raises(RuntimeError),
        pst.services_stopped({"ankerctl-env", "tailscale"}),
    ):
        calls.append(("body",))
        raise RuntimeError("install failed")
    assert calls == [("stop", "ankerctl"), ("body",), ("start", "ankerctl")]


# --- review round 3 -------------------------------------------------------------------------


def test_backups_are_hidden_so_networkmanager_never_loads_them(
    capsys, old_root, passfile, tmp_path
):
    archive, _ = _export(capsys, old_root, passfile, tmp_path)
    new_root = tmp_path / "new"
    nm = new_root / "etc/NetworkManager/system-connections"
    nm.mkdir(parents=True)
    (nm / "wifi.nmconnection").write_text("[connection]\nid=imager\n")
    assert _import(capsys, archive, new_root, passfile)[0] == 0
    visible = sorted(p.name for p in nm.iterdir() if not p.name.startswith("."))
    assert visible == ["wifi.nmconnection"]
    hidden = [p for p in nm.iterdir() if p.name.startswith(".wifi.nmconnection.bak-")]
    assert hidden and hidden[0].read_text() == "[connection]\nid=imager\n"
    names = [p.name for _, p in pst.collect_paths(new_root, set(pst.CATEGORIES), True)]
    assert not [n for n in names if ".bak-" in n]


def test_a_failed_write_leaves_the_original_file_in_place(tmp_path, monkeypatch):
    root = tmp_path / "root"
    (root / "etc").mkdir(parents=True)
    (root / "etc/ankerctl.env").write_text("ORIGINAL")
    staged = tmp_path / "staged"
    staged.write_text("NEW")

    def disk_full(src, dst, length=0):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(pst.shutil, "copyfileobj", disk_full)
    with pytest.raises(OSError):
        pst._install(staged, root, pst.validate_item(_item()), chown=False, stamp="t")
    assert (root / "etc/ankerctl.env").read_text() == "ORIGINAL"
    assert [p.name for p in (root / "etc").iterdir()] == ["ankerctl.env"]


def test_a_service_that_will_not_stop_aborts_the_import(monkeypatch):
    calls = []

    def systemctl(*args):
        calls.append(args)
        return 1 if args == ("stop", "tailscaled") else 0

    monkeypatch.setattr(pst, "_systemctl", systemctl)
    monkeypatch.setattr(pst, "_is_active", lambda unit: True)
    with (
        pytest.raises(SystemExit),
        pst.services_stopped({"ankerctl-data", "tailscale"}),
    ):
        calls.append(("body",))
    assert ("body",) not in calls
    assert calls[-1] == ("start", "ankerctl"), "what was stopped is started again"


def test_multi_line_passphrase_files_are_refused(tmp_path):
    p = tmp_path / "pass"
    p.write_text("x\nthis second line would be ignored by gpg\n")
    os.chmod(p, 0o600)
    args = pst.parse_args(["import", "x", "--passphrase-file", str(p)])
    with pytest.raises(SystemExit):
        pst._passphrase(args, confirm=False)


# --- review round 4 -------------------------------------------------------------------------


def test_sqlite_is_detected_by_content_not_suffix(capsys, old_root, passfile, tmp_path):
    db = old_root / "home/pi/.octoprint/data/store.sqlite3"
    db.parent.mkdir(parents=True)
    conn = sqlite3.connect(db)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("CREATE TABLE t (v TEXT)")
    conn.execute("INSERT INTO t VALUES ('octo-wal')")
    conn.commit()  # stays in store.sqlite3-wal while the connection is open
    (old_root / "home/pi/.octoprint/notes-wal").write_text("not a side file")
    try:
        archive, out = _export(capsys, old_root, passfile, tmp_path, "--with-octoprint")
    finally:
        conn.close()
    assert "notes-wal" in out, (
        "a -wal name without a SQLite base file is an ordinary file"
    )
    new_root = tmp_path / "new"
    new_root.mkdir()
    assert _import(capsys, archive, new_root, passfile, "--with-octoprint")[0] == 0
    copy = sqlite3.connect(new_root / "home/pi/.octoprint/data/store.sqlite3")
    try:
        assert copy.execute("SELECT v FROM t").fetchall() == [("octo-wal",)]
    finally:
        copy.close()


def test_database_names_with_uri_characters_are_copied(tmp_path):
    src = tmp_path / "odd#name?.db"
    conn = sqlite3.connect(src)
    conn.execute("CREATE TABLE t (v)")
    conn.execute("INSERT INTO t VALUES (1)")
    conn.commit()
    conn.close()
    pst._copy_sqlite(src, tmp_path / "copy.db")
    copy = sqlite3.connect(tmp_path / "copy.db")
    try:
        assert copy.execute("SELECT v FROM t").fetchall() == [(1,)]
    finally:
        copy.close()


@pytest.mark.parametrize("over", [{"mode": "rwx"}, {"size": None}])
def test_non_numeric_manifest_fields_are_refused_cleanly(over):
    with pytest.raises(SystemExit):
        pst.validate_item(_item(**over))


def test_a_corrupt_archive_stream_is_refused_cleanly(tmp_path):
    with pytest.raises(SystemExit):
        pst.unpack(b"\x1f\x8b\x08\x00 definitely not gzip", tmp_path / "out")


def test_a_missing_passphrase_file_is_refused_cleanly(tmp_path):
    args = pst.parse_args(
        ["import", "x", "--passphrase-file", str(tmp_path / "absent")]
    )
    with pytest.raises(SystemExit):
        pst._passphrase(args, confirm=False)


def test_missing_gpg_is_reported_not_a_traceback(monkeypatch):
    def no_gpg(*a, **k):
        raise FileNotFoundError("gpg")

    monkeypatch.setattr(pst.subprocess, "Popen", no_gpg)
    with pytest.raises(SystemExit):
        pst._gpg(["--decrypt"], "correct horse battery staple", b"")


# --- Local MQTT broker state (phase 8, ADR 0011) -----------------------------------------------

BROKER_FILES = {
    "etc/ankerctl-broker/state.env": ("AP_PSK=SECRET-AP-PSK\n", 0o600),
    "etc/ankerctl-broker/ca.key": ("SECRET-BROKER-CA-KEY", 0o600),
    "etc/mosquitto/ankerctl/ca.crt": ("BROKER-CA-CERT", 0o644),
    "etc/ankerctl-mqtt.password": ("SECRET-ANKERCTL-MQTT-PW\n", 0o640),
}
#: Rendered by provisioning from the files above: never carried.
BROKER_RENDERED = (
    "etc/mosquitto/ankerctl/server.key",
    "etc/mosquitto/ankerctl/server.crt",
    "etc/mosquitto/ankerctl/passwd",
    "etc/mosquitto/ankerctl/acl",
    "etc/mosquitto/ankerctl/names",
    "etc/mosquitto/conf.d/ankerctl-local-broker.conf",
)


def _add_broker(root):
    (root / "etc/ankerctl-broker").mkdir(parents=True, mode=0o700)
    for rel, (content, mode) in BROKER_FILES.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content)
        os.chmod(p, mode)
    for rel in BROKER_RENDERED:
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("SECRET-RENDERED")


def test_hosts_without_a_broker_export_no_broker_items(old_root):
    found = pst.collect_paths(old_root, set(pst.CATEGORIES), True)
    assert "broker" in pst.CATEGORIES
    assert not [p for cat, p in found if cat == "broker"]


def test_broker_state_round_trips_with_modes_and_nothing_rendered(
    capsys, old_root, passfile, tmp_path
):
    _add_broker(old_root)
    found = {
        p.relative_to(old_root).as_posix()
        for cat, p in pst.collect_paths(old_root, set(pst.CATEGORIES), True)
        if cat == "broker"
    }
    assert found == set(BROKER_FILES)
    archive, out = _export(capsys, old_root, passfile, tmp_path)
    assert "SECRET" not in out
    new_root = tmp_path / "new"
    new_root.mkdir()
    code, out = _import(capsys, archive, new_root, passfile)
    assert code == 0 and "SECRET" not in out
    for rel, (content, mode) in BROKER_FILES.items():
        restored = new_root / rel
        assert restored.read_text() == content, rel
        assert stat.S_IMODE(restored.stat().st_mode) == mode, rel
    for rel in BROKER_RENDERED:
        assert not (new_root / rel).exists(), rel
    # the root-only state directory is created private; the Mosquitto one readable
    assert stat.S_IMODE((new_root / "etc/ankerctl-broker").stat().st_mode) == 0o700
    assert stat.S_IMODE((new_root / "etc/mosquitto/ankerctl").stat().st_mode) == 0o755


def test_broker_items_take_owner_and_mode_from_the_category():
    def item(path, **over):
        return pst.validate_item(
            _item(category="broker", path=path, owner="pi", group="pi", mode=0o4777,
                  **over)
        )  # fmt: skip

    expected = {
        "/etc/ankerctl-broker/state.env": ("root", "root", 0o600),
        "/etc/ankerctl-broker/ca.key": ("root", "root", 0o600),
        "/etc/mosquitto/ankerctl/ca.crt": ("root", "root", 0o644),
        # ankerctl (the service user's group) reads its own broker password
        "/etc/ankerctl-mqtt.password": ("root", pst.SERVICE_USER, 0o640),
    }
    for path, want in expected.items():
        got = item(path)
        assert (got.owner, got.group, got.mode) == want, path


@pytest.mark.parametrize(
    "path",
    [
        "/etc/mosquitto/ankerctl/server.key",
        "/etc/mosquitto/ankerctl/passwd",
        "/etc/mosquitto/conf.d/evil.conf",
        "/etc/ankerctl-broker/other",
        "/etc/ankerctl-broker/../shadow",
    ],
)
def test_broker_paths_outside_the_allowlist_are_refused(path):
    with pytest.raises(SystemExit):
        pst.validate_item(_item(category="broker", path=path))


def test_broker_password_group_falls_back_to_the_service_users_group(monkeypatch):
    import types

    users = {
        "root": types.SimpleNamespace(pw_uid=0, pw_gid=0),
        pst.SERVICE_USER: types.SimpleNamespace(pw_uid=1000, pw_gid=1000),
    }
    monkeypatch.setattr(pst.pwd, "getpwnam", lambda name: users[name])

    def no_group(name):
        raise KeyError(name)

    monkeypatch.setattr(pst.grp, "getgrnam", no_group)
    # no group named after the service user: its primary group, never root's
    assert pst._uid_gid("root", pst.SERVICE_USER) == (0, 1000)


# ankerctl v1.19 (ADR 0013/0014): OctoPrint application keys, their HMAC secret and the
# installation's UPnP UUID live beside default.json. ankerctl writes the UUID with the
# process umask, so the archive may say 0644: the import must still install all three 0600.
APPKEY_FILES = {
    "home/pi/.config/ankerctl/octoprint_app_keys.json": ('[{"hash": "SECRET-APPKEY-HASH"}]', 0o600),
    "home/pi/.config/ankerctl/octoprint_app_keys.secret": ("SECRET-APPKEY-HMAC", 0o600),
    "home/pi/.config/ankerctl/octoprint_upnp_uuid": ("00000000-0000-4000-8000-000000000000\n", 0o644),
}  # fmt: skip


def test_octoprint_app_key_files_round_trip_as_0600(
    capsys, old_root, passfile, tmp_path
):
    for rel, (content, mode) in APPKEY_FILES.items():
        p = old_root / rel
        p.write_text(content)
        os.chmod(p, mode)
    code, listed = _run(capsys, "export", "--root", str(old_root), "--list")
    assert code == 0
    for rel in APPKEY_FILES:
        assert Path(rel).name in listed
    assert "SECRET-APPKEY" not in listed
    archive, out = _export(capsys, old_root, passfile, tmp_path)
    assert b"SECRET-APPKEY" not in archive.read_bytes()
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
    )
    assert code == 0 and "SECRET-APPKEY" not in out
    for rel, (content, _mode) in APPKEY_FILES.items():
        restored = new_root / rel
        assert restored.read_text() == content, rel
        assert stat.S_IMODE(restored.stat().st_mode) == 0o600, rel


@pytest.mark.parametrize("rel", sorted(APPKEY_FILES))
def test_octoprint_app_key_files_are_private_whatever_the_archive_says(rel):
    item = pst.validate_item(
        _item(category="ankerctl-data", path="/" + rel, owner="root", mode=0o755)
    )
    assert (item.owner, item.group, item.mode) == ("pi", "pi", 0o600)


def test_older_ankerctl_without_app_key_files_exports_silently(capsys, old_root):
    code, out = _run(capsys, "export", "--root", str(old_root), "--list")
    assert code == 0
    assert "octoprint_" not in out
    assert "warning" not in out.lower()
