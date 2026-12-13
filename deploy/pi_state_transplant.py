#!/usr/bin/env python3
"""
pi_state_transplant.py -- Carry the reference Pi's state and secrets to a freshly built SD card.

A new SD card is built from scratch (Raspberry Pi OS plus provision_ankerctl_host.py), but some
things cannot be rebuilt: they are secrets or accumulated data. This tool moves exactly those,
encrypted, so the new card comes up as the same host:

    export  (on the OLD card, as root)   gather the items below into one gpg-encrypted archive
    import  (on the NEW card, as root)   decrypt, verify, and put every item back with its
                                          owner and mode; --dry-run shows the plan only

Items (categories; each can be skipped with --skip):

    ankerctl-env     /etc/ankerctl.env (API key, Flask secret, settings)
    ankerctl-data    ~pi/.config/ankerctl: printer keys and cloud token (default.json),
                     camera token, Flask secret file, OctoPrint application keys, their
                     HMAC secret and the UPnP UUID (ankerctl 1.19+; installed 0600, absent
                     on older versions), print history and filament databases
                     (copied with SQLite's backup API), timelapses and the G-code archive
                     (--no-media leaves those two out)
    caddy            /etc/caddy/Caddyfile (carries the basic-auth password hash; the
                     provisioning script reuses that hash)
    ssh-host-keys    /etc/ssh/ssh_host_*_key{,.pub}: the host keeps its SSH identity, so
                     clients see no "host key changed" warning
    ssh-authorized   ~pi/.ssh/authorized_keys
    tailscale        /var/lib/tailscale/tailscaled.state: the same tailnet node (name, IP,
                     HTTPS certificate) without logging in again
    wifi             /etc/NetworkManager/system-connections/*.nmconnection
    logins           password hashes from /etc/shadow (pi and root, if set) and pi's groups
    broker           the opt-in local MQTT broker (ADR 0011), only where it was set up:
                     /etc/ankerctl-broker/state.env (AP passphrase, printer MQTT login) and
                     ca.key, the broker CA certificate /etc/mosquitto/ankerctl/ca.crt and
                     ankerctl's broker password /etc/ankerctl-mqtt.password. The CA cannot be
                     regenerated without the printer trusting a new one; everything else
                     (server certificate, passwd, ACL, Mosquitto/dnsmasq/AP configs) is
                     rendered again by `provision_ankerctl_host.py --local-broker`
    octoprint        ~pi/.octoprint (off unless --with-octoprint; OctoPrint is disabled)

Security:
    * Plaintext is staged only in RAM (/dev/shm) and removed afterwards; nothing secret is
      ever printed (only paths, sizes and SHA-256 sums).
    * The archive is encrypted with `gpg --symmetric --cipher-algo AES256`. The passphrase is
      prompted twice (or read from a 0600 file with --passphrase-file) and handed to gpg on
      a pipe, never on a command line. Import requires gpg to report a successful, integrity-
      protected decryption: an unencrypted file is refused.
    * The archive is not trusted beyond its encryption: every path must match its category's
      allowlist, owners and modes come from the category (never from the archive), setuid/
      setgid/sticky and group/other write bits are dropped, password hashes are accepted for
      pi and root only, and groups only from a fixed list.
    * Files are written through directory handles opened without following symlinks, into
      exclusive 0600 temporary files that get their final mode and owner by descriptor.
    * A SHA-256 manifest inside the archive is verified before anything is written.
    * import keeps every file it replaces as the hidden file .<file>.bak-<time>.
    * The Tailscale identity is one node: never run the old and the new card at the same
      time once the new card has the old card's tailscaled.state.

Python 3.9+ standard library only (it runs on bookworm and on trixie).
"""

from __future__ import annotations

import argparse
import contextlib
import datetime as _dt
import getpass
import grp
import hashlib
import io
import json
import os
import pwd
import re
import shutil
import sqlite3
import stat
import subprocess
import sys
import tarfile
import tempfile
import urllib.parse
import zlib
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

FORMAT_VERSION = 1
SERVICE_USER = "pi"
CATEGORIES: tuple[str, ...] = (
    "ankerctl-env",
    "ankerctl-data",
    "caddy",
    "ssh-host-keys",
    "ssh-authorized",
    "tailscale",
    "wifi",
    "logins",
    "broker",
    "octoprint",
)
DEFAULT_OFF = {"octoprint"}
MEDIA_DIRS = ("captures", "gcode_archive")
SKIP_NAMES = {"__pycache__"}
SQLITE_SIDE_FILES = ("-wal", "-shm", "-journal")

# Where each category may write, and who owns what it writes. The archive's own owner and
# mode fields are informational only: a crafted archive must not choose where root writes.
_HOME = f"/home/{SERVICE_USER}"
ALLOWED_PATHS = {
    "ankerctl-env": re.compile(r"/etc/ankerctl\.env"),
    "ankerctl-data": re.compile(rf"{_HOME}/\.config/ankerctl/[^\x00]+"),
    "caddy": re.compile(r"/etc/caddy/Caddyfile"),
    "ssh-host-keys": re.compile(r"/etc/ssh/ssh_host_[a-z0-9]+_key(\.pub)?"),
    "ssh-authorized": re.compile(rf"{_HOME}/\.ssh/authorized_keys"),
    "tailscale": re.compile(r"/var/lib/tailscale/tailscaled\.state"),
    "wifi": re.compile(
        r"/etc/NetworkManager/system-connections/[^/\x00]+\.nmconnection"
    ),
    "octoprint": re.compile(rf"{_HOME}/\.octoprint/[^\x00]+"),
    "broker": re.compile(
        r"/etc/ankerctl-broker/(state\.env|ca\.key)"
        r"|/etc/mosquitto/ankerctl/ca\.crt"
        r"|/etc/ankerctl-mqtt\.password"
    ),
}
ROOT_OWNED = {"ankerctl-env", "caddy", "ssh-host-keys", "tailscale", "wifi", "broker"}
# Root-owned files other users read: (group, mode). The group SERVICE_USER means the service
# user's primary group (ankerctl reads its broker password); everything else is root:root.
SHARED_ROOT_FILES = {
    "/etc/mosquitto/ankerctl/ca.crt": ("root", 0o644),
    "/etc/ankerctl-mqtt.password": (SERVICE_USER, 0o640),
}
# ankerctl's own secrets in its configuration directory: always installed 0600 for the service
# user, whatever mode the archive records (ankerctl writes the UPnP UUID with the process umask).
# Files an older ankerctl does not have are simply absent from the archive.
_ANKERCTL_DIR = f"{_HOME}/.config/ankerctl"
PRIVATE_ANKERCTL_FILES = {
    f"{_ANKERCTL_DIR}/{name}"
    for name in (
        "default.json",
        "camera_token.key",
        "flask_secret.key",
        "octoprint_app_keys.json",
        "octoprint_app_keys.secret",
        "octoprint_upnp_uuid",
    )
}
# Directories the import may have to create, and who may enter them. Everything else it
# creates is 0755: the caddy user, for one, must reach /etc/caddy/Caddyfile.
PRIVATE_DIRS = {
    f"{_HOME}/.ssh",
    f"{_HOME}/.config/ankerctl",
    f"{_HOME}/.octoprint",
    "/var/lib/tailscale",
    "/etc/NetworkManager/system-connections",
    "/etc/ankerctl-broker",
}
# Services whose files a category replaces; stopped while it writes, if they were running.
SERVICE_OF = {
    "tailscale": "tailscaled",
    "ankerctl-data": "ankerctl",
    "ankerctl-env": "ankerctl",
    "broker": "mosquitto",
}
# Files this tool leaves behind (.<file>.bak-<time>, temporary files); never exported again.
LEFTOVER_NAME = re.compile(r"\.bak-\d{14}$|\.transplant-\d+$")


def backup_name(name: str, stamp: str) -> str:
    """Hidden backup name: NetworkManager and similar loaders read every visible file in
    their directory and would load a replaced profile next to the restored one."""
    return f".{name}.bak-{stamp}"


SQLITE_MAGIC = b"SQLite format 3\x00"
SHM = Path("/dev/shm")
SHADOW_USERS = {SERVICE_USER, "root"}
SHADOW_HASH = re.compile(r"\$[0-9a-z]+\$[^:\s]+")
ALLOWED_GROUPS = {
    "adm", "audio", "bluetooth", "cdrom", "dialout", "games", "gpio", "i2c", "input",
    "lpadmin", "netdev", "plugdev", "render", "spi", "sudo", "systemd-journal", "tty",
    "users", "video",
}  # fmt: skip


def say(msg: str) -> None:
    print(f"[*] {msg}")


def warn(msg: str) -> None:
    print(f"[!] {msg}")


def fail(msg: str) -> None:
    print(f"[E] {msg}", file=sys.stderr)
    raise SystemExit(1)


# --------------------------------------------------------------------------------------------
# Item model
# --------------------------------------------------------------------------------------------


@dataclass
class Item:
    category: str
    path: str  # absolute path on the host, e.g. /etc/ankerctl.env
    owner: str
    group: str
    mode: int
    sha256: str = ""
    size: int = 0
    kind: str = "file"  # file | sqlite


@dataclass
class Manifest:
    format: int = FORMAT_VERSION
    created: str = ""
    source_host: str = ""
    source_os: str = ""
    items: list[Item] = field(default_factory=list)
    shadow: dict[str, str] = field(default_factory=dict)  # user -> password hash
    groups: dict[str, list[str]] = field(
        default_factory=dict
    )  # user -> supplementary groups

    def to_json(self) -> str:
        data = {
            "format": self.format,
            "created": self.created,
            "source_host": self.source_host,
            "source_os": self.source_os,
            "items": [item.__dict__ for item in self.items],
            "shadow_users": sorted(self.shadow),
            "groups": self.groups,
        }
        return json.dumps(data, indent=2, sort_keys=True)


def _owner_of(st: os.stat_result) -> tuple[str, str]:
    try:
        owner = pwd.getpwuid(st.st_uid).pw_name
    except KeyError:
        owner = str(st.st_uid)
    try:
        group = grp.getgrgid(st.st_gid).gr_name
    except KeyError:
        group = str(st.st_gid)
    return owner, group


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


# --------------------------------------------------------------------------------------------
# Export
# --------------------------------------------------------------------------------------------


def _home(root: Path) -> Path:
    return root / "home" / SERVICE_USER


def collect_paths(
    root: Path, categories: set[str], with_media: bool
) -> list[tuple[str, Path]]:
    """(category, host path) pairs that exist, in a stable order. Symlinks are never followed."""
    home = _home(root)
    found: list[tuple[str, Path]] = []

    def add(cat: str, p: Path) -> None:
        if cat not in categories or not p.is_file() or p.is_symlink():
            return
        # Export only what import accepts: earlier backups and names outside the category's
        # allowlist (an SSH certificate, say) would make the whole archive unimportable.
        if LEFTOVER_NAME.search(p.name):
            return
        if not ALLOWED_PATHS[cat].fullmatch("/" + p.relative_to(root).as_posix()):
            return
        found.append((cat, p))

    def add_tree(cat: str, base: Path, skip_dirs: tuple[str, ...] = ()) -> None:
        if cat not in categories or not base.is_dir():
            return
        if base.is_symlink():
            warn(f"{base} is a symlink; not following it")
            return
        for dirpath, dirnames, filenames in os.walk(base, followlinks=False):
            rel = Path(dirpath).relative_to(base)
            dirnames[:] = sorted(
                d
                for d in dirnames
                if d not in SKIP_NAMES and not (rel == Path(".") and d in skip_dirs)
            )
            for name in sorted(filenames):
                if _is_sqlite_side_file(Path(dirpath) / name):
                    continue  # the backup API copy of the database carries their content
                add(cat, Path(dirpath) / name)

    add("ankerctl-env", root / "etc/ankerctl.env")
    add_tree(
        "ankerctl-data", home / ".config/ankerctl", () if with_media else MEDIA_DIRS
    )
    add("caddy", root / "etc/caddy/Caddyfile")
    if "ssh-host-keys" in categories:
        for p in sorted((root / "etc/ssh").glob("ssh_host_*_key*")):
            add("ssh-host-keys", p)
    add("ssh-authorized", home / ".ssh/authorized_keys")
    add("tailscale", root / "var/lib/tailscale/tailscaled.state")
    if "wifi" in categories:
        for p in sorted(
            (root / "etc/NetworkManager/system-connections").glob("*.nmconnection")
        ):
            add("wifi", p)
    add_tree("octoprint", home / ".octoprint", ("logs", "generated"))
    # Most hosts have no local broker: absent files are simply not collected.
    for rel in (
        "etc/ankerctl-broker/state.env",
        "etc/ankerctl-broker/ca.key",
        "etc/mosquitto/ankerctl/ca.crt",
        "etc/ankerctl-mqtt.password",
    ):
        add("broker", root / rel)
    return found


def read_shadow(
    root: Path, users: tuple[str, ...] = (SERVICE_USER, "root")
) -> dict[str, str]:
    """Password hashes of `users` that have a real one (not locked/empty)."""
    hashes: dict[str, str] = {}
    shadow = root / "etc/shadow"
    if not shadow.is_file():
        return hashes
    for line in shadow.read_text().splitlines():
        parts = line.split(":")
        if len(parts) > 1 and parts[0] in users and parts[1].startswith("$"):
            hashes[parts[0]] = parts[1]
    return hashes


def read_groups(root: Path, user: str = SERVICE_USER) -> list[str]:
    group_file = root / "etc/group"
    if not group_file.is_file():
        return []
    members = []
    for line in group_file.read_text().splitlines():
        parts = line.split(":")
        if len(parts) == 4 and user in parts[3].split(","):
            members.append(parts[0])
    return sorted(members)


def _is_sqlite(path: Path) -> bool:
    """SQLite is recognised by its header, whatever the file is called (.db, .sqlite3, ...)."""
    try:
        with open(path, "rb") as fh:
            return fh.read(len(SQLITE_MAGIC)) == SQLITE_MAGIC
    except OSError:
        return False


def _is_sqlite_side_file(path: Path) -> bool:
    """A -wal/-shm/-journal file whose base file is a SQLite database."""
    for suffix in SQLITE_SIDE_FILES:
        if path.name.endswith(suffix):
            base = path.with_name(path.name[: -len(suffix)])
            return base.is_file() and not base.is_symlink() and _is_sqlite(base)
    return False


def _copy_sqlite(src: Path, dst: Path) -> None:
    """Consistent copy of a live SQLite database (WAL content included) via the backup API.

    Opening a WAL database can create its -wal/-shm files. Run as root, they would be
    root-owned and lock the service user out of its own database on this card (the rollback
    card), so any side file the copy creates is handed to the database's owner.
    """
    side = [Path(f"{src}{suffix}") for suffix in SQLITE_SIDE_FILES]
    existed = {p for p in side if os.path.lexists(p)}
    try:
        uri = (
            "file:" + urllib.parse.quote(str(src)) + "?mode=ro"
        )  # "#" or "?" in a name
        source = sqlite3.connect(uri, uri=True)
        try:
            target = sqlite3.connect(dst)
            try:
                source.backup(target)
            finally:
                target.close()
        finally:
            source.close()
    finally:
        st = src.stat()
        for p in side:
            if p not in existed and os.path.lexists(p) and not p.is_symlink():
                try:
                    os.chown(p, st.st_uid, st.st_gid, follow_symlinks=False)
                except OSError as exc:
                    warn(f"could not give {p} back to its owner: {exc.strerror}")


def stage_export(
    root: Path, staging: Path, categories: set[str], with_media: bool
) -> Manifest:
    manifest = Manifest(
        created=_dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds"),
        source_host=os.uname().nodename,
        source_os=_os_name(root),
    )
    files_dir = staging / "files"
    for cat, host_path in collect_paths(root, categories, with_media):
        st = host_path.stat()
        owner, group = _owner_of(st)
        rel = host_path.relative_to(root)
        dst = files_dir / rel
        dst.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        kind = "file"
        if _is_sqlite(host_path):
            try:
                _copy_sqlite(host_path, dst)
            except sqlite3.Error as exc:
                fail(
                    f"cannot copy {host_path} consistently ({exc}); stop ankerctl and retry"
                )
            kind = "sqlite"
        else:
            shutil.copyfile(host_path, dst)
        os.chmod(dst, 0o600)
        manifest.items.append(
            Item(
                category=cat,
                path="/" + str(rel),
                owner=owner,
                group=group,
                mode=stat.S_IMODE(st.st_mode),
                sha256=_sha256(dst),
                size=dst.stat().st_size,
                kind=kind,
            )
        )
    if "logins" in categories:
        manifest.shadow = read_shadow(root)
        manifest.groups = {SERVICE_USER: read_groups(root)}
        (staging / "shadow.json").write_text(json.dumps(manifest.shadow))
        os.chmod(staging / "shadow.json", 0o600)
    (staging / "manifest.json").write_text(manifest.to_json())
    return manifest


def _os_name(root: Path) -> str:
    osr = root / "etc/os-release"
    if osr.is_file():
        for line in osr.read_text().splitlines():
            if line.startswith("PRETTY_NAME="):
                return line.split("=", 1)[1].strip('"')
    return "unknown"


def _tar_dir(staging: Path) -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        for path in sorted(staging.rglob("*")):
            info = tar.gettarinfo(str(path), arcname=str(path.relative_to(staging)))
            info.uid = info.gid = 0
            info.uname = info.gname = "root"
            if path.is_file():
                with open(path, "rb") as fh:
                    tar.addfile(info, fh)
            else:
                tar.addfile(info)
    return buf.getvalue()


# --------------------------------------------------------------------------------------------
# gpg
# --------------------------------------------------------------------------------------------


def _passphrase(args: argparse.Namespace, confirm: bool) -> str:
    if args.passphrase_file:
        p = Path(args.passphrase_file)
        try:
            loose = stat.S_IMODE(p.stat().st_mode) & 0o077
            value = p.read_text().rstrip("\r\n")
        except (OSError, UnicodeDecodeError) as exc:
            fail(f"cannot read the passphrase file {p}: {exc}")
            raise AssertionError  # unreachable: fail() exits
        if loose:
            fail(f"{p} must not be readable by group or others (chmod 600)")
        if "\n" in value or "\r" in value:
            fail(
                f"{p} must hold the passphrase on a single line (gpg reads only the first)"
            )
    else:
        value = getpass.getpass("Archive passphrase: ")
        if confirm and getpass.getpass("Repeat passphrase: ") != value:
            fail("passphrases do not match")
    if len(value) < 12:
        fail("use a passphrase of at least 12 characters")
    return value


def _gpg(args_list: list[str], passphrase: str, data: bytes) -> tuple[bytes, list[str]]:
    """Run gpg with the passphrase on a pipe (never argv or the environment).

    Returns gpg's output and its machine-readable status lines. Status goes to a file in the
    private, RAM-backed gpg home, not a pipe, so a chatty gpg cannot fill a pipe and deadlock.
    """
    with tempfile.TemporaryDirectory(prefix="gpghome-", dir=_ram_dir()) as gnupghome:
        os.chmod(gnupghome, 0o700)
        pass_r, pass_w = os.pipe()
        try:
            with open(os.path.join(gnupghome, "status"), "w+b") as status_fh:
                try:
                    proc = subprocess.Popen(
                        [
                            "gpg",
                            "--homedir",
                            gnupghome,
                            "--batch",
                            "--yes",
                            "--quiet",
                            "--no-symkey-cache",
                            "--pinentry-mode",
                            "loopback",
                            "--passphrase-fd",
                            str(pass_r),
                            "--status-fd",
                            str(status_fh.fileno()),
                            *args_list,
                        ],
                        stdin=subprocess.PIPE,
                        stdout=subprocess.PIPE,
                        stderr=subprocess.PIPE,
                        pass_fds=(pass_r, status_fh.fileno()),
                    )
                except FileNotFoundError:
                    fail("gpg is not installed (apt install gnupg)")
                    raise AssertionError  # unreachable: fail() exits
                os.close(pass_r)
                pass_r = -1
                try:
                    os.write(pass_w, (passphrase + "\n").encode())
                except BrokenPipeError:
                    pass  # gpg exited early; its error is reported below
                os.close(pass_w)
                pass_w = -1
                out, errout = proc.communicate(data)
                status_fh.seek(0)
                status = status_fh.read().decode(errors="replace").splitlines()
        finally:
            # No gpg-agent may outlive the temporary home (or hold anything in memory).
            if shutil.which("gpgconf"):
                try:
                    subprocess.run(
                        ["gpgconf", "--homedir", gnupghome, "--kill", "gpg-agent"],
                        check=False,
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                    )
                except OSError:
                    pass  # best effort: the agent exits with its home directory anyway
            for fd in (pass_r, pass_w):
                if fd >= 0:
                    os.close(fd)
    if proc.returncode != 0:
        msg = errout.decode(errors="replace").strip().splitlines()[-1:] or [
            "gpg failed"
        ]
        fail(f"gpg: {msg[0]}")
    return out, status


def _decrypt(passphrase: str, ciphertext: bytes) -> bytes:
    """Decrypt, insisting on a real, integrity-protected decryption.

    `gpg --decrypt` also prints the contents of an *unencrypted* OpenPGP message, which would
    let a crafted file bypass the passphrase; DECRYPTION_OKAY is only reported for a
    successful decryption whose integrity check passed.
    """
    plaintext, status = _gpg(["--decrypt"], passphrase, ciphertext)
    tokens = {
        line.split()[1]
        for line in status
        if line.startswith("[GNUPG:] ") and len(line.split()) > 1
    }
    if "DECRYPTION_OKAY" not in tokens or tokens & {
        "DECRYPTION_FAILED",
        "NO_MDC_WARNING",
        "BADMDC",
    }:
        fail("the archive is not an intact gpg-encrypted file; refusing it")
    return plaintext


def _ram_dir() -> str:
    """The RAM-backed directory plaintext is staged in; refuse rather than fall back to disk."""
    if SHM.is_dir() and os.access(SHM, os.W_OK):
        return str(SHM)
    fail(f"{SHM} is missing or not writable; refusing to stage secrets on disk")
    raise AssertionError  # unreachable: fail() exits


def _ram_free() -> int:
    return shutil.disk_usage(_ram_dir()).free


# --------------------------------------------------------------------------------------------
# Import: validation
# --------------------------------------------------------------------------------------------


def _safe_members(tar: tarfile.TarFile) -> list[tarfile.TarInfo]:
    members = []
    for m in tar.getmembers():
        name = Path(m.name)
        if (
            name.is_absolute()
            or ".." in name.parts
            or not (m.isfile() or m.isdir())
            or (m.isfile() and name.parts in ((), (".",)))
        ):
            fail(f"refusing archive member {m.name!r}")
        members.append(m)
    return members


def validate_item(raw: dict) -> Item:
    """Turn one manifest entry into an Item the import may act on, or refuse the archive."""
    category = raw.get("category")
    path = raw.get("path")
    if (
        not isinstance(category, str)
        or category not in ALLOWED_PATHS
        or not isinstance(path, str)
    ):
        fail(f"refusing manifest entry with category {category!r}")
        raise AssertionError  # unreachable: fail() exits
    norm = str(PurePosixPath(path))
    if (
        norm != path
        or not path.startswith("/")
        or "/../" in f"{path}/"
        or "/./" in f"{path}/"
    ):
        fail(f"refusing non-normalised path {path!r}")
    if not ALLOWED_PATHS[category].fullmatch(path):
        fail(f"refusing {path!r}: outside what {category!r} may write")
    if raw.get("kind", "file") not in ("file", "sqlite"):
        fail(f"refusing {path!r}: unknown kind")
    try:
        mode = int(raw.get("mode", 0o600))
        size = int(raw.get("size", 0))
    except (TypeError, ValueError):
        fail(f"refusing {path!r}: malformed mode or size")
        raise AssertionError  # unreachable: fail() exits
    owner = group = "root" if category in ROOT_OWNED else SERVICE_USER
    if category == "caddy" or path.endswith(".pub"):
        mode = 0o644
    elif category == "broker" and path in SHARED_ROOT_FILES:
        group, mode = SHARED_ROOT_FILES[path]
    elif category in ROOT_OWNED or path in PRIVATE_ANKERCTL_FILES:
        mode = 0o600
    else:
        mode &= 0o755  # no setuid/setgid/sticky, no group/other write
    return Item(
        category=category,
        path=path,
        owner=owner,
        group=group,
        mode=mode,
        sha256=str(raw.get("sha256", "")),
        size=size,
        kind=raw.get("kind", "file"),
    )


def validate_logins(
    shadow: dict, groups: dict
) -> tuple[dict[str, str], dict[str, list[str]]]:
    if not isinstance(shadow, dict) or not isinstance(groups, dict):
        fail("refusing malformed login data")
    for user, hashed in shadow.items():
        if user not in SHADOW_USERS:
            fail(
                f"refusing a password hash for {user!r}: only {sorted(SHADOW_USERS)} are carried"
            )
        if not isinstance(hashed, str) or not SHADOW_HASH.fullmatch(hashed):
            fail(f"refusing a malformed password hash for {user!r}")
    clean_groups: dict[str, list[str]] = {}
    for user, names in groups.items():
        if user != SERVICE_USER or not isinstance(names, list):
            fail(f"refusing group data for {user!r}")
        clean_groups[user] = sorted(
            n for n in names if isinstance(n, str) and n in ALLOWED_GROUPS
        )
    return dict(shadow), clean_groups


def unpack(blob: bytes, staging: Path) -> Manifest:
    try:
        _extract(blob, staging)
    except (tarfile.TarError, EOFError, zlib.error, OSError) as exc:
        fail(f"the archive is damaged: {exc}")
    return _read_manifest(staging)


def _extract(blob: bytes, staging: Path) -> None:
    with tarfile.open(fileobj=io.BytesIO(blob), mode="r:gz") as tar:
        members = _safe_members(tar)
        for m in members:
            target = staging / m.name
            if m.isdir():
                target.mkdir(parents=True, exist_ok=True, mode=0o700)
                continue
            target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            src = tar.extractfile(m)
            if src is None:
                fail(f"cannot read archive member {m.name!r}")
                raise AssertionError  # unreachable: fail() exits
            with open(target, "wb") as fh:
                shutil.copyfileobj(src, fh)
            os.chmod(target, 0o600)


def _read_manifest(staging: Path) -> Manifest:
    try:
        raw = json.loads((staging / "manifest.json").read_text())
        shadow_file = staging / "shadow.json"
        shadow = json.loads(shadow_file.read_text()) if shadow_file.is_file() else {}
    except (OSError, ValueError):
        fail("the archive has no readable manifest")
        raise AssertionError  # unreachable: fail() exits
    if not isinstance(raw, dict) or raw.get("format") != FORMAT_VERSION:
        fail("unsupported or malformed archive manifest")
    raw_items = raw.get("items", [])
    if not isinstance(raw_items, list) or not all(
        isinstance(i, dict) for i in raw_items
    ):
        fail("malformed item list in the archive manifest")
    manifest = Manifest(
        created=str(raw.get("created", "")),
        source_host=str(raw.get("source_host", "")),
        source_os=str(raw.get("source_os", "")),
        items=[validate_item(i) for i in raw_items],
    )
    paths = [i.path for i in manifest.items]
    if len(paths) != len(set(paths)):
        fail("the archive manifest lists a path twice; refusing it")
    manifest.shadow, manifest.groups = validate_logins(shadow, raw.get("groups", {}))
    for item in manifest.items:
        staged = staging / "files" / item.path.lstrip("/")
        if not staged.is_file() or _sha256(staged) != item.sha256:
            fail(f"checksum mismatch for {item.path}: archive damaged or tampered with")
    return manifest


# --------------------------------------------------------------------------------------------
# Import: writing
# --------------------------------------------------------------------------------------------


def _uid_gid(owner: str, group: str) -> tuple[int, int]:
    try:
        user = pwd.getpwnam(owner)
    except KeyError:
        fail(f"user {owner!r} does not exist on this host; create it first")
        raise  # unreachable: fail() exits
    try:
        gid = grp.getgrnam(group).gr_gid
    except KeyError:
        # A group named after the service user means its primary group, whatever its name;
        # never fall back to the owner's (root's) group for a file the service must read.
        if group == SERVICE_USER and owner != SERVICE_USER:
            try:
                gid = pwd.getpwnam(SERVICE_USER).pw_gid
            except KeyError:
                fail(
                    f"user {SERVICE_USER!r} does not exist on this host; create it first"
                )
                raise  # unreachable: fail() exits
        else:
            gid = user.pw_gid
    return user.pw_uid, gid


def _open_parent_dir(
    root: Path, rel_parts: tuple[str, ...], owner: tuple[int, int] | None
) -> int:
    """Open (creating if needed) root/rel_parts as a directory fd, never following symlinks.

    Each component is opened relative to the previous one with O_NOFOLLOW, so a symlink planted
    anywhere along the path (for example in a directory the service user controls) is refused
    instead of redirecting a root write. A new directory gets 0700 if it is in PRIVATE_DIRS and
    0755 otherwise (set by descriptor, whatever the umask), and `owner` if it is inside the
    service user's home.
    """
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    fd = os.open(str(root), os.O_RDONLY | os.O_DIRECTORY)
    try:
        for i, part in enumerate(rel_parts):
            abs_path = "/" + "/".join(rel_parts[: i + 1])
            try:
                nxt = os.open(part, flags, dir_fd=fd)
            except FileNotFoundError:
                os.mkdir(part, 0o700, dir_fd=fd)
                nxt = os.open(part, flags, dir_fd=fd)
                os.fchmod(nxt, 0o700 if abs_path in PRIVATE_DIRS else 0o755)
                if owner is not None and abs_path.startswith(_HOME + "/"):
                    os.fchown(nxt, *owner)
            except OSError as exc:
                fail(
                    f"refusing to write below {part!r}: not a plain directory ({exc.strerror})"
                )
                raise  # unreachable
            os.close(fd)
            fd = nxt
        return fd
    except BaseException:
        os.close(fd)
        raise


def _install(staged: Path, root: Path, item: Item, chown: bool, stamp: str) -> None:
    """Write the new file completely, then swap it in; the old one is never missing.

    The replacement is written, synced and given its owner and mode as a temporary file first.
    Only then is the current file hard-linked to its hidden backup name and replaced by an
    atomic rename, so a failed write (a full disk, say) leaves the original untouched.
    """
    rel = PurePosixPath(item.path).relative_to("/")
    ids = _uid_gid(item.owner, item.group) if chown else None
    dir_owner = ids if (chown and item.owner == SERVICE_USER) else None
    dfd = _open_parent_dir(root, rel.parent.parts, dir_owner)
    name = rel.name
    tmp_name = f".{name}.transplant-{os.getpid()}"

    def exists(entry: str) -> bool:
        try:
            os.stat(entry, dir_fd=dfd, follow_symlinks=False)
            return True
        except FileNotFoundError:
            return False

    try:
        fd = os.open(
            tmp_name,
            os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
            0o600,
            dir_fd=dfd,
        )
        with os.fdopen(fd, "wb") as out, open(staged, "rb") as src:
            shutil.copyfileobj(src, out, 1 << 20)  # loops until every byte is written
            out.flush()
            os.fsync(out.fileno())
            if ids is not None:
                os.fchown(out.fileno(), *ids)
            os.fchmod(out.fileno(), item.mode)
        if exists(name):
            # A hard link keeps the old file (or a planted symlink, itself) as the backup while
            # the name still points at it; the rename below then swaps atomically.
            os.link(
                name,
                backup_name(name, stamp),
                src_dir_fd=dfd,
                dst_dir_fd=dfd,
                follow_symlinks=False,
            )
        os.replace(tmp_name, name, src_dir_fd=dfd, dst_dir_fd=dfd)
        if item.kind == "sqlite":
            # Stale -wal/-shm files beside the restored database would be replayed into it.
            # Moved only now, so a failed swap leaves the old database with its own WAL.
            for side in (name + suffix for suffix in SQLITE_SIDE_FILES):
                if exists(side):
                    os.replace(
                        side, backup_name(side, stamp), src_dir_fd=dfd, dst_dir_fd=dfd
                    )
    except BaseException:
        try:
            os.unlink(tmp_name, dir_fd=dfd)
        except FileNotFoundError:
            pass
        raise
    finally:
        os.close(dfd)


def _systemctl(*args: str) -> int:
    return subprocess.run(["systemctl", *args], check=False).returncode


def _is_active(unit: str) -> bool:
    if not shutil.which("systemctl"):
        return False
    return (
        subprocess.run(
            ["systemctl", "is-active", "--quiet", unit], check=False
        ).returncode
        == 0
    )


@contextlib.contextmanager
def services_stopped(categories: set[str]):
    """Stop the services whose files are replaced, if they run; start them again afterwards.

    Services that were not running stay stopped (an import must not start what the operator
    stopped or what provisioning has not set up yet), and the restart happens even when an
    install fails.
    """
    units = [SERVICE_OF[c] for c in sorted(categories) if c in SERVICE_OF]
    running = [u for u in dict.fromkeys(units) if _is_active(u)]
    stopped: list[str] = []
    try:
        for unit in running:
            if _systemctl("stop", unit):
                fail(f"could not stop {unit}; nothing was written")
            stopped.append(unit)
        yield
    finally:
        for unit in stopped:
            _systemctl("start", unit)


def apply_import(
    root: Path, staging: Path, manifest: Manifest, categories: set[str], dry_run: bool
) -> None:
    live = root == Path("/")
    stamp = _dt.datetime.now().strftime("%Y%m%d%H%M%S")
    chosen = [i for i in manifest.items if i.category in categories]
    cats = {i.category for i in chosen}
    say(
        f"archive from {manifest.source_host} ({manifest.source_os}), created {manifest.created}"
    )
    for unit in dict.fromkeys(SERVICE_OF[c] for c in sorted(cats) if c in SERVICE_OF):
        say(
            f"{'would stop' if dry_run else 'stop'} {unit} while writing, if it is running"
        )
    for item in chosen:
        verb = "would install" if dry_run else "install"
        say(
            f"{verb} {item.path} ({item.size} bytes, {item.owner}:{item.group} {item.mode:04o})"
        )
    if "logins" in categories:
        for user in sorted(manifest.shadow):
            say(f"{'would set' if dry_run else 'set'} the password hash of {user!r}")
        for user, groups in manifest.groups.items():
            say(
                f"{'would add' if dry_run else 'add'} {user!r} to existing groups among: {', '.join(groups)}"
            )
    if dry_run:
        return
    if live:
        for owner, group in sorted({(i.owner, i.group) for i in chosen}):
            _uid_gid(owner, group)  # a missing user stops the import before any write
    with services_stopped(cats) if live else contextlib.nullcontext():
        for item in chosen:
            _install(staging / "files" / item.path.lstrip("/"), root, item, live, stamp)
        if "logins" in categories and live:
            _apply_logins(manifest)
    if live:
        if "ssh-host-keys" in cats and _is_active("ssh"):
            _systemctl("restart", "ssh")
        if "wifi" in cats and shutil.which("nmcli"):
            subprocess.run(["nmcli", "connection", "reload"], check=False)
        if "caddy" in cats and _is_active("caddy"):
            _systemctl("reload", "caddy")


def _apply_logins(manifest: Manifest) -> None:
    for user, hashed in sorted(manifest.shadow.items()):
        try:
            pwd.getpwnam(user)
        except KeyError:
            warn(f"user {user!r} does not exist here; password hash not applied")
            continue
        # chpasswd -e reads "user:hash" on stdin, so the hash never appears in argv.
        subprocess.run(
            ["chpasswd", "-e"], input=f"{user}:{hashed}\n", text=True, check=True
        )
    for user, groups in manifest.groups.items():
        try:
            pwd.getpwnam(user)
        except KeyError:
            warn(f"user {user!r} does not exist here; groups not applied")
            continue
        existing = [g for g in groups if _group_exists(g)]
        if (
            existing
            and subprocess.run(
                ["usermod", "-aG", ",".join(existing), user], check=False
            ).returncode
        ):
            warn(f"could not add {user!r} to: {', '.join(existing)}")


def _group_exists(name: str) -> bool:
    try:
        grp.getgrnam(name)
        return True
    except KeyError:
        return False


# --------------------------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------------------------


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    p = argparse.ArgumentParser(
        description=(__doc__ or "").split("\n\n")[0].strip(),
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="Run `export` on the old card and `import` on the new card, both as root.",
    )
    sub = p.add_subparsers(dest="command", required=True)
    for name in ("export", "import"):
        s = sub.add_parser(name)
        s.add_argument(
            "--skip",
            action="append",
            default=[],
            choices=CATEGORIES,
            help="leave a category out",
        )
        s.add_argument(
            "--only",
            action="append",
            default=[],
            choices=CATEGORIES,
            help="only these categories",
        )
        s.add_argument(
            "--with-octoprint", action="store_true", help="include ~pi/.octoprint"
        )
        s.add_argument(
            "--passphrase-file", help="read the passphrase from this 0600 file"
        )
        s.add_argument(
            "--root", default="/", help=argparse.SUPPRESS
        )  # tests: operate on a fake tree
    exp = sub.choices["export"]
    exp.add_argument(
        "--output", help="archive path (default: ~pi/pi-state-<host>-<date>.tar.gpg)"
    )
    exp.add_argument(
        "--no-media",
        action="store_true",
        help="leave timelapses and the G-code archive out",
    )
    exp.add_argument(
        "--list", action="store_true", help="list what would be exported; write nothing"
    )
    imp = sub.choices["import"]
    imp.add_argument("archive")
    imp.add_argument(
        "--dry-run",
        action="store_true",
        help="decrypt and verify, then show the plan only",
    )
    return p.parse_args(argv)


def selected(args: argparse.Namespace) -> set[str]:
    cats: set[str] = set(args.only) if args.only else set(CATEGORIES) - DEFAULT_OFF
    if args.with_octoprint:
        cats.add("octoprint")
    return cats - set(args.skip)


def _write_archive(out: Path, blob: bytes, live: bool) -> None:
    """Create the archive exclusively (never through a symlink), 0600, owned by the sudo caller."""
    fd = os.open(out, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(
                blob
            )  # a buffered file writes every byte, unlike a bare os.write()
            fh.flush()
            os.fsync(fh.fileno())
            user = os.environ.get("SUDO_USER")
            if live and user and os.geteuid() == 0:
                try:
                    pw = pwd.getpwnam(user)
                    os.fchown(
                        fh.fileno(), pw.pw_uid, pw.pw_gid
                    )  # so it can be copied off with scp
                except KeyError:
                    pass
    except BaseException:
        out.unlink(missing_ok=True)  # never leave a truncated archive behind
        raise


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    root = Path(args.root)
    live = root == Path("/")
    cats = selected(args)
    needs_root = live and not (args.command == "export" and args.list)
    if needs_root and os.geteuid() != 0:
        fail("run as root (sudo); it reads and writes root-only files")

    if args.command == "export":
        found = collect_paths(root, cats, not args.no_media)
        if args.list:
            for cat, path in found:
                say(f"{cat:15} /{path.relative_to(root)} ({path.stat().st_size} bytes)")
            if "logins" in cats:
                say(
                    "logins          password hashes of pi and root (if set), pi's groups"
                )
            return 0
        out = Path(args.output) if args.output else _default_output(root)
        if os.path.lexists(out):
            fail(f"{out} already exists; choose another --output or move it away")
        needed = 3 * sum(
            path.stat().st_size for _, path in found
        )  # staged + tar + ciphertext
        if needed > _ram_free():
            fail(
                f"the export needs about {needed >> 20} MiB of RAM in {SHM}, which has "
                f"{_ram_free() >> 20} MiB free; leave timelapses and G-code out with --no-media"
            )
        if "tailscale" in cats:
            warn(
                "the archive carries this node's Tailscale identity: never run both cards at once"
            )
        passphrase = _passphrase(args, confirm=True)
        with tempfile.TemporaryDirectory(prefix="pi-state-", dir=_ram_dir()) as tmp:
            staging = Path(tmp)
            os.chmod(staging, 0o700)
            manifest = stage_export(root, staging, cats, not args.no_media)
            blob, _status = _gpg(
                ["--symmetric", "--cipher-algo", "AES256", "--output", "-"],
                passphrase,
                _tar_dir(staging),
            )
        _write_archive(out, blob, live)
        for item in manifest.items:
            say(f"{item.category:15} {item.path} ({item.size} bytes)")
        if manifest.shadow:
            say(
                f"logins          password hashes for: {', '.join(sorted(manifest.shadow))}"
            )
        say(
            f"wrote {out} ({out.stat().st_size} bytes, sha256 {_sha256(out)[:16]}...), mode 0600"
        )
        say(
            "copy it off the card; it is the only way to bring these secrets to the new card"
        )
        return 0

    archive = Path(args.archive)
    passphrase = _passphrase(args, confirm=False)
    blob = _decrypt(passphrase, archive.read_bytes())
    with tempfile.TemporaryDirectory(prefix="pi-state-", dir=_ram_dir()) as tmp:
        staging = Path(tmp)
        os.chmod(staging, 0o700)
        manifest = unpack(blob, staging)
        say(f"verified {len(manifest.items)} file(s) against the manifest")
        if "tailscale" in cats and any(
            i.category == "tailscale" for i in manifest.items
        ):
            warn(
                "this card takes over the old card's Tailscale identity: keep the old card powered off"
            )
        apply_import(root, staging, manifest, cats, args.dry_run)
    if not args.dry_run:
        say("done; every replaced file was kept as .<file>.bak-<time>")
    return 0


def _default_output(root: Path) -> Path:
    stamp = _dt.date.today().isoformat()
    return _home(root) / f"pi-state-{os.uname().nodename.lower()}-{stamp}.tar.gpg"


if __name__ == "__main__":
    sys.exit(main())
