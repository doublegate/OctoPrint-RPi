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
                     camera token, Flask secret file, print history and filament databases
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
    octoprint        ~pi/.octoprint (off unless --with-octoprint; OctoPrint is disabled)

Security:
    * Plaintext is staged only in RAM (/dev/shm) and removed afterwards; nothing secret is
      ever printed (only paths, sizes and SHA-256 sums).
    * The archive is encrypted with `gpg --symmetric --cipher-algo AES256`. The passphrase is
      prompted twice (or read from a 0600 file with --passphrase-file) and handed to gpg on
      a pipe, never on a command line.
    * A SHA-256 manifest inside the archive is verified before anything is written.
    * import keeps every file it replaces as <file>.bak-<time>.
    * The Tailscale identity is one node: never run the old and the new card at the same
      time once the new card has the old card's tailscaled.state.

Python 3.9+ standard library only (it runs on bookworm and on trixie).
"""

from __future__ import annotations

import argparse
import datetime as _dt
import getpass
import grp
import hashlib
import io
import json
import os
import pwd
import shutil
import sqlite3
import stat
import subprocess
import sys
import tarfile
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

FORMAT_VERSION = 1
SERVICE_USER = "pi"
CATEGORIES = (
    "ankerctl-env",
    "ankerctl-data",
    "caddy",
    "ssh-host-keys",
    "ssh-authorized",
    "tailscale",
    "wifi",
    "logins",
    "octoprint",
)
DEFAULT_OFF = {"octoprint"}
MEDIA_DIRS = ("captures", "gcode_archive")
SKIP_NAMES = {"__pycache__"}
SQLITE_SUFFIXES = (".db",)
SQLITE_SIDE_FILES = ("-wal", "-shm", "-journal")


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


def _host_path(root: Path, path: str) -> Path:
    return root / path.lstrip("/")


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
    """(category, host path) pairs that exist, in a stable order."""
    home = _home(root)
    found: list[tuple[str, Path]] = []

    def add(cat: str, p: Path) -> None:
        if cat in categories and p.is_file() and not p.is_symlink():
            found.append((cat, p))

    def add_tree(cat: str, base: Path, skip_dirs: tuple[str, ...] = ()) -> None:
        if cat not in categories or not base.is_dir():
            return
        for dirpath, dirnames, filenames in os.walk(base, followlinks=False):
            rel = Path(dirpath).relative_to(base)
            dirnames[:] = sorted(
                d
                for d in dirnames
                if d not in SKIP_NAMES and not (rel == Path(".") and d in skip_dirs)
            )
            for name in sorted(filenames):
                if name.endswith(SQLITE_SIDE_FILES):
                    continue  # the backup API copy of the .db carries their content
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


def _copy_sqlite(src: Path, dst: Path) -> None:
    """Consistent copy of a live SQLite database (WAL content included) via the backup API."""
    source = sqlite3.connect(f"file:{src}?mode=ro", uri=True)
    try:
        target = sqlite3.connect(dst)
        try:
            source.backup(target)
        finally:
            target.close()
    finally:
        source.close()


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
        if host_path.suffix in SQLITE_SUFFIXES:
            try:
                _copy_sqlite(host_path, dst)
                kind = "sqlite"
            except sqlite3.DatabaseError:
                shutil.copyfile(host_path, dst)  # not a database after all: raw bytes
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
        if stat.S_IMODE(p.stat().st_mode) & 0o077:
            fail(f"{p} must not be readable by group or others (chmod 600)")
        value = p.read_text().strip()
    else:
        value = getpass.getpass("Archive passphrase: ")
        if confirm and getpass.getpass("Repeat passphrase: ") != value:
            fail("passphrases do not match")
    if len(value) < 12:
        fail("use a passphrase of at least 12 characters")
    return value


def _gpg(args_list: list[str], passphrase: str, data: bytes) -> bytes:
    """Run gpg with the passphrase on a pipe (never on the command line or in the environment)."""
    read_fd, write_fd = os.pipe()
    try:
        with tempfile.TemporaryDirectory(
            prefix="gpghome-", dir=_ram_dir()
        ) as gnupghome:
            os.chmod(gnupghome, 0o700)
            proc = subprocess.Popen(
                [
                    "gpg",
                    "--homedir",
                    gnupghome,
                    "--batch",
                    "--yes",
                    "--quiet",
                    "--pinentry-mode",
                    "loopback",
                    "--passphrase-fd",
                    str(read_fd),
                    *args_list,
                ],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                pass_fds=(read_fd,),
            )
            os.close(read_fd)
            read_fd = -1
            os.write(write_fd, (passphrase + "\n").encode())
            os.close(write_fd)
            write_fd = -1
            out, errout = proc.communicate(data)
            if proc.returncode != 0:
                msg = errout.decode(errors="replace").strip().splitlines()[-1:] or [
                    "gpg failed"
                ]
                fail(f"gpg: {msg[0]}")
            return out
    finally:
        for fd in (read_fd, write_fd):
            if fd >= 0:
                os.close(fd)


def _ram_dir() -> str | None:
    shm = Path("/dev/shm")
    return str(shm) if shm.is_dir() and os.access(shm, os.W_OK) else None


# --------------------------------------------------------------------------------------------
# Import
# --------------------------------------------------------------------------------------------


def _safe_members(tar: tarfile.TarFile) -> list[tarfile.TarInfo]:
    members = []
    for m in tar.getmembers():
        name = Path(m.name)
        if name.is_absolute() or ".." in name.parts or not (m.isfile() or m.isdir()):
            fail(f"refusing archive member {m.name!r}")
        members.append(m)
    return members


def unpack(blob: bytes, staging: Path) -> Manifest:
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
            with open(target, "wb") as fh:
                shutil.copyfileobj(src, fh)
            os.chmod(target, 0o600)
    raw = json.loads((staging / "manifest.json").read_text())
    if raw.get("format") != FORMAT_VERSION:
        fail(f"unsupported archive format {raw.get('format')!r}")
    manifest = Manifest(
        created=raw["created"],
        source_host=raw["source_host"],
        source_os=raw["source_os"],
        items=[Item(**i) for i in raw["items"]],
        groups=raw.get("groups", {}),
    )
    shadow_file = staging / "shadow.json"
    if shadow_file.is_file():
        manifest.shadow = json.loads(shadow_file.read_text())
    for item in manifest.items:
        staged = staging / "files" / item.path.lstrip("/")
        if not staged.is_file() or _sha256(staged) != item.sha256:
            fail(f"checksum mismatch for {item.path}: archive damaged or tampered with")
    return manifest


def _uid_gid(owner: str, group: str) -> tuple[int, int]:
    try:
        user = pwd.getpwnam(owner)
    except KeyError:
        fail(f"user {owner!r} does not exist on this host; create it first")
        raise  # unreachable: fail() exits
    try:
        gid = grp.getgrnam(group).gr_gid
    except KeyError:
        gid = user.pw_gid
    return user.pw_uid, gid


def _install(staged: Path, target: Path, item: Item, chown: bool, stamp: str) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists() or target.is_symlink():
        backup = target.with_name(f"{target.name}.bak-{stamp}")
        os.replace(target, backup)
    tmp = target.with_name(f".{target.name}.transplant-tmp")
    with open(staged, "rb") as src, open(tmp, "wb") as dst:
        shutil.copyfileobj(src, dst)
        dst.flush()
        os.fsync(dst.fileno())
    os.chmod(tmp, item.mode)
    if chown:
        uid, gid = _uid_gid(item.owner, item.group)
        os.chown(tmp, uid, gid)
    os.replace(tmp, target)


POST_ACTIONS = {
    "ssh-host-keys": ["systemctl restart ssh"],
    "tailscale": ["systemctl restart tailscaled"],
    "wifi": ["nmcli connection reload"],
    "ankerctl-data": ["systemctl restart ankerctl (if installed)"],
    "caddy": ["systemctl reload caddy (if installed)"],
}
PRE_ACTIONS = {
    "tailscale": ["systemctl stop tailscaled (if installed)"],
    "ankerctl-data": ["systemctl stop ankerctl (if installed)"],
}


def _systemctl(*args: str) -> None:
    subprocess.run(["systemctl", *args], check=False)


def apply_import(
    root: Path, staging: Path, manifest: Manifest, categories: set[str], dry_run: bool
) -> None:
    live = root == Path("/")
    stamp = _dt.datetime.now().strftime("%Y%m%d%H%M%S")
    chosen = [i for i in manifest.items if i.category in categories]
    cats = sorted(
        {i.category for i in chosen}
        | ({"logins"} if "logins" in categories and manifest.shadow else set())
    )
    say(
        f"archive from {manifest.source_host} ({manifest.source_os}), created {manifest.created}"
    )
    for cat in cats:
        for action in PRE_ACTIONS.get(cat, []):
            say(f"{'would run' if dry_run else 'run'}: {action}")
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
        if "tailscale" in cats and shutil.which("tailscaled"):
            _systemctl("stop", "tailscaled")
        if "ankerctl-data" in cats:
            _systemctl("stop", "ankerctl")
    for item in chosen:
        _install(
            staging / "files" / item.path.lstrip("/"),
            _host_path(root, item.path),
            item,
            live,
            stamp,
        )
    if "logins" in categories and live:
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
            existing = [g for g in groups if _group_exists(g)]
            if existing:
                subprocess.run(
                    ["usermod", "-aG", ",".join(existing), user], check=False
                )
    if live:
        if "ssh-host-keys" in cats:
            _systemctl("restart", "ssh")
        if "tailscale" in cats and shutil.which("tailscaled"):
            _systemctl("start", "tailscaled")
        if "wifi" in cats and shutil.which("nmcli"):
            subprocess.run(["nmcli", "connection", "reload"], check=False)
        if "caddy" in cats and shutil.which("caddy"):
            _systemctl("reload", "caddy")
        if "ankerctl-data" in cats:
            _systemctl("start", "ankerctl")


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
        if "tailscale" in cats:
            warn(
                "the archive carries this node's Tailscale identity: never run both cards at once"
            )
        passphrase = _passphrase(args, confirm=True)
        with tempfile.TemporaryDirectory(prefix="pi-state-", dir=_ram_dir()) as tmp:
            staging = Path(tmp)
            os.chmod(staging, 0o700)
            manifest = stage_export(root, staging, cats, not args.no_media)
            blob = _gpg(
                ["--symmetric", "--cipher-algo", "AES256", "--output", "-"],
                passphrase,
                _tar_dir(staging),
            )
        out = Path(args.output) if args.output else _default_output(root)
        fd = os.open(out, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "wb") as fh:
            fh.write(blob)
        _give_to_invoking_user(out, live)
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
    blob = _gpg(["--decrypt"], passphrase, archive.read_bytes())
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
        say("done; every replaced file was kept as <file>.bak-<time>")
    return 0


def _default_output(root: Path) -> Path:
    stamp = _dt.date.today().isoformat()
    return _home(root) / f"pi-state-{os.uname().nodename.lower()}-{stamp}.tar.gpg"


def _give_to_invoking_user(path: Path, live: bool) -> None:
    """Make the archive owned by the sudo caller so it can be copied off with scp."""
    user = os.environ.get("SUDO_USER")
    if live and user and os.geteuid() == 0:
        try:
            pw = pwd.getpwnam(user)
            os.chown(path, pw.pw_uid, pw.pw_gid)
        except KeyError:
            pass


if __name__ == "__main__":
    sys.exit(main())
