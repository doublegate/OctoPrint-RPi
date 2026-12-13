#!/usr/bin/env python3
"""
provision_ankerctl_host.py -- Provision a Raspberry Pi 3B as a dedicated, hardened
                              AnkerMake M5 control host running `ankerctl`.

OVERVIEW
========
This script automates the supporting infrastructure around an existing `ankerctl`
installation (the doublegate fork of Ankermgmt/ankermake-m5-protocol).  With
--install-ankerctl it also clones ankerctl at --ankerctl-ref and builds its virtualenv
(as the service user); otherwise clone it and create the venv yourself.  Importing your
account stays manual (or comes from pi_state_transplant.py).  Supported: Raspberry Pi OS
bookworm and trixie, 32- or 64-bit.  What this script builds is everything *around* it:

    * a hardened systemd unit for ankerctl, driven by a root-only environment file
    * a Caddy reverse proxy terminating TLS with HTTP basic auth in front of the
      otherwise-unauthenticated Flask development server
    * SD-card wear mitigation (volatile journald + log2ram + relocated capture dirs)
    * a systemd hardware watchdog so a wedged Pi reboots itself unattended
    * UFW rules that keep PPPP's UDP/32108 replies from being silently dropped
    * Tailscale for remote access without port-forwarding
    * a scheduled backup of ~/.config/ankerctl to a NAS path (mode 0600, not encrypted)
    * removal of the OctoPrint remnants that cannot drive an M5 anyway

DESIGN NOTES
============
Idempotency:    Every task is safe to re-run.  Files are only rewritten when their
                content actually differs, and generated secrets are read back from
                an existing file rather than regenerated (regenerating FLASK_SECRET_KEY
                would invalidate every browser session; regenerating ANKERCTL_API_KEY
                would break your slicer configuration).

Safety:         Nothing is overwritten without first writing a timestamped `.bak`
                alongside it.  `--dry-run` prints every action without executing it
                and does not require root.  Firewall enablement is opt-in behind an
                explicit flag because enabling UFW remotely can lock you out.

Dependencies:   Python 3.9+ standard library only.  No pip packages, no third-party
                modules.  External commands (apt-get, systemctl, ufw, caddy) are
                invoked through a single audited wrapper.

Ordering:       Tasks execute in registration order.  That order is deliberate:
                packages before the units that need them, the env file before the
                service that reads it, the service before the proxy that fronts it.

USAGE
=====
    # See what would happen -- no root needed, nothing is changed
    ./provision_ankerctl_host.py --dry-run

    # List the available task names and exit
    ./provision_ankerctl_host.py --list

    # Full run (interactive confirmation before each mutating task)
    sudo ./provision_ankerctl_host.py \
        --ankerctl-dir /home/pi/ankerctl \
        --service-user pi \
        --hostname printer.lan \
        --captures-dir /mnt/nas/ankerctl/captures \
        --backup-dir /mnt/nas/backups/ankerctl

    # Only a subset, no prompts
    sudo ./provision_ankerctl_host.py --yes --only journald,watchdog,firewall

    # Everything except the third-party apt repositories
    sudo ./provision_ankerctl_host.py --yes --skip caddy,log2ram,tailscale

EXIT CODES
==========
    0   all selected tasks succeeded or were skipped as already-satisfied
    1   a task failed (the failure is reported and execution stops)
    2   invalid invocation (bad arguments, not root when root is required)

AUTHOR / LICENCE
================
Generated as operator tooling; no warranty.  Review before running as root --
that is the correct posture for any script that rewrites systemd units.
"""

from __future__ import annotations

import argparse
import base64
import contextlib
import grp
import hashlib
import hmac
import ipaddress
import json
import os
import pwd
import re
import secrets
import shlex
import shutil
import ssl
import stat
import subprocess
import sys
import tempfile
import time
import uuid
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Callable

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

#: Path of the root-only environment file consumed by the ankerctl systemd unit.
#: Mode 0600 -- it holds FLASK_SECRET_KEY, ANKERCTL_API_KEY and optionally the
#: MQTT broker password.
ENV_FILE = Path("/etc/ankerctl.env")
CADDY_PASSWORD_FILE = Path("/root/caddy-basic-auth-password.txt")

#: systemd unit for ankerctl itself.
ANKERCTL_UNIT = Path("/etc/systemd/system/ankerctl.service")

#: Loopback bind address for the Flask server.  Caddy is the only thing that
#: should be able to reach it directly; everything else goes through the proxy.
FLASK_BIND_HOST = "127.0.0.1"
FLASK_BIND_PORT = 4470

#: The printer's PPPP port. Since ankerctl 1.11.2 the Pi's own PPPP sockets use
#: OS-assigned (ephemeral) ports, and the printer's session replies come from other source
#: ports too, so the firewall allows UDP from each printer's address to the ephemeral range
#: (see t_firewall). Rules from earlier versions that named this port are removed.
PPPP_LAN_PORT = 32108

#: UPLOAD_MAX_MB rendered into /etc/ankerctl.env; Caddy's body cap follows it.
UPLOAD_MAX_MB_RENDERED = 100
TAILSCALED_UDP_PORT = (
    41641  # tailscaled's default WireGuard port (inside the ephemeral range)
)

#: Backup helper + timer paths.
BACKUP_SCRIPT = Path("/usr/local/sbin/ankerctl-backup.py")
BACKUP_SERVICE = Path("/etc/systemd/system/ankerctl-backup.service")
BACKUP_TIMER = Path("/etc/systemd/system/ankerctl-backup.timer")

#: Release information. Read directly: trixie Lite images ship no lsb_release.
OS_RELEASE = Path("/etc/os-release")

#: Kernel command line (one line). Memory limits in the ankerctl unit need the memory cgroup
#: controller, which Raspberry Pi kernels leave off unless cgroup_enable=memory is set.
CMDLINE = Path("/boot/firmware/cmdline.txt")
CMDLINE_FLAGS = ("cgroup_enable=memory",)

#: Kernel tunables. trixie's systemd-sysctl no longer reads /etc/sysctl.conf.
SYSCTL_FILE = Path("/etc/sysctl.d/90-ankerctl.conf")

#: tailscaled's defaults file; TS_PERMIT_CERT_UID there lets Caddy fetch the *.ts.net certificate.
TAILSCALED_DEFAULTS = Path("/etc/default/tailscaled")

#: sshd drop-in. sshd uses the first value it reads and includes sshd_config.d/*.conf in name
#: order before its own settings, so a low number wins over cloud-init's 50-cloud-init.conf.
SSHD_DROP_IN = Path("/etc/ssh/sshd_config.d/10-ankerctl.conf")

#: NetworkManager setting that keeps Wi-Fi power saving off (conf.d: the last value read wins).
NM_POWERSAVE_CONF = Path("/etc/NetworkManager/conf.d/90-ankerctl-wifi-powersave.conf")

#: log2ram comes from azlux; the pin keeps it there even if Debian ships its own package.
LOG2RAM_PIN = Path("/etc/apt/preferences.d/log2ram-azlux")
LOG2RAM_CONF = Path("/etc/log2ram.conf")

#: The ankerctl fork the install task clones by default.
DEFAULT_ANKERCTL_REPO = "https://github.com/doublegate/ankermake-m5-protocol.git"


#: ANSI colours, disabled automatically when stdout is not a TTY.
class C:
    if sys.stdout.isatty():
        BOLD, DIM, RED, GRN, YEL, CYN, OFF = (
            "\033[1m",
            "\033[2m",
            "\033[31m",
            "\033[32m",
            "\033[33m",
            "\033[36m",
            "\033[0m",
        )
    else:
        BOLD = DIM = RED = GRN = YEL = CYN = OFF = ""


# ---------------------------------------------------------------------------
# Execution context
# ---------------------------------------------------------------------------


@dataclass
class Context:
    """Runtime configuration shared by every task.

    Attributes:
        dry_run:       Print actions instead of performing them.
        assume_yes:    Skip the per-task confirmation prompt.
        ankerctl_dir:  Checkout directory of the ankerctl fork (must contain
                       ankerctl.py and a .venv/ created with `python3 -m venv`).
        service_user:  Unix user the ankerctl service runs as.  Must own
                       ankerctl_dir and ~/.config/ankerctl.
        hostname:      Hostname Caddy serves on; also the TLS certificate subject.
        lan_addresses: Optional second Caddy site for LAN devices without Tailscale: the
                       Pi's LAN IP and/or local names it answers on (validated).
        lan_cidr:      The private network allowed to use the LAN site; others are refused.
        lan_auth:      "basic" (Caddy's password, as on the Tailscale site) or "ankerctl"
                       (ankerctl's own sign-in only) for the LAN site.
        lan_ca:        "caddy" (Caddy's internal CA) or "pi" (this Pi's own CA, name-constrained
                       to the LAN addresses, safe to add to an OS trust store).
        octoprint_pairing: Let OctoPrint's app-key pairing endpoints past Caddy's basic auth
                       (ADR 0015, ankerctl 1.19+); recorded in the Caddyfile and kept on
                       later runs.
        captures_dir:  Where timelapse frames/videos land.  Point this at a NAS
                       mount to keep continuous JPEG writes off the SD card.
        backup_dir:    Destination directory for the nightly config tarball.
        log2ram_size:  Size of the /var/log tmpfs.  40M is ample for this workload
                       on a 1 GB Pi; larger just steals RAM from ankerctl.
        enable_firewall: Actually run `ufw enable`.  Off by default -- see the
                       firewall task for the lockout rationale.
        install_tailscale: Add the Tailscale repo and install the daemon.
        install_ankerctl: Clone (or update) the ankerctl checkout at ankerctl_ref and
                       build its virtualenv, as the service user.
        ankerctl_repo: Git URL the install task clones from.
        ankerctl_ref:  Tag, branch or commit the install task checks out.
        disk_quotas:   Opt-in disk limits for /etc/ankerctl.env (DISK_QUOTA_VARS), as given
                       on the command line; recorded ones are kept on later runs.
        clear_disk_quotas: Drop the disk limits recorded in /etc/ankerctl.env.
        local_broker:  Opt-in local MQTT broker (ADR 0011): the printer AP, its DNS/DHCP and
                       time, Mosquitto, the AP firewall rules, ankerctl pointed at the broker.
        cloud_broker:  Switch back: stop the local broker stack, ankerctl back to the cloud.
        broker:        The resolved printer AP / broker settings (with --local-broker).
        changed:       Human-readable log of what was modified, printed at the end.
    """

    dry_run: bool = False
    assume_yes: bool = False
    ankerctl_dir: Path = Path("/home/pi/ankerctl")
    service_user: str = "pi"
    hostname: str = "printer.lan"
    lan_addresses: tuple[str, ...] = ()
    lan_cidr: str | None = None
    lan_auth: str = "basic"
    lan_ca: str = "caddy"
    octoprint_pairing: bool = False
    captures_dir: Path | None = None
    backup_dir: Path | None = None
    log2ram_size: str = "40M"
    enable_firewall: bool = False
    install_tailscale: bool = False
    install_ankerctl: bool = False
    # None (neither flag): keep the choice the existing drop-in records.
    ssh_password_fallback: bool | None = None
    ankerctl_repo: str = DEFAULT_ANKERCTL_REPO
    ankerctl_ref: str = "main"
    disk_quotas: dict[str, str] = field(default_factory=dict)
    clear_disk_quotas: bool = False
    local_broker: bool = False
    cloud_broker: bool = False
    broker: BrokerState | None = None
    changed: list[str] = field(default_factory=list)

    def note(self, msg: str) -> None:
        """Record a change for the closing summary."""
        self.changed.append(msg)


# ---------------------------------------------------------------------------
# Output helpers
# ---------------------------------------------------------------------------


def info(msg: str) -> None:
    print(f"{C.CYN}[*]{C.OFF} {msg}")


def ok(msg: str) -> None:
    print(f"{C.GRN}[+]{C.OFF} {msg}")


def warn(msg: str) -> None:
    print(f"{C.YEL}[!]{C.OFF} {msg}")


def err(msg: str) -> None:
    print(f"{C.RED}[E]{C.OFF} {msg}", file=sys.stderr)


def skip(msg: str) -> None:
    print(f"{C.DIM}[=] {msg}{C.OFF}")


def ensure_service_dir(ctx: Context, path: Path) -> None:
    """Create `path` as a directory owned by the service user, safely when running as root.

    Inside the service user's home, the user controls every path component and could plant a
    symlink, so the directory is created *as that user* and root never follows it. Elsewhere
    (an operator-chosen NAS path), root creates it, refuses anything that is not a real
    directory, and changes ownership without following symlinks.
    """
    pw = pwd.getpwnam(ctx.service_user)
    try:
        path.relative_to(pw.pw_dir)
    except ValueError:
        path.mkdir(parents=True, exist_ok=True)
        st = os.lstat(path)
        if stat.S_ISLNK(st.st_mode) or not stat.S_ISDIR(st.st_mode):
            raise TaskError(
                f"{path} is not a real directory; refusing to change its owner"
            )
        os.chown(path, pw.pw_uid, pw.pw_gid, follow_symlinks=False)
        return
    run(ctx, ["runuser", "-u", ctx.service_user, "--", "mkdir", "-p", "--", str(path)])


class TaskError(RuntimeError):
    """Raised by a task when it cannot complete.  Aborts the run."""


# ---------------------------------------------------------------------------
# Primitive operations -- every mutation funnels through these so that
# --dry-run is honoured in exactly one place per operation type.
# ---------------------------------------------------------------------------


def run(
    ctx: Context,
    cmd: list[str],
    *,
    check: bool = True,
    capture: bool = False,
    input_text: str | None = None,
) -> str:
    """Execute an external command.

    Args:
        ctx:        Execution context (consulted for dry_run).
        cmd:        Argument vector; never a shell string, so no quoting hazards.
        check:      Raise TaskError on a non-zero exit status.
        capture:    Return stdout instead of letting it stream to the terminal.
        input_text: Optional stdin payload.

    Returns:
        Captured stdout when `capture` is True, otherwise an empty string.
        In dry-run mode always returns an empty string.
    """
    pretty = " ".join(cmd)
    if ctx.dry_run:
        print(f"{C.DIM}    would run: {pretty}{C.OFF}")
        return ""
    proc = subprocess.run(
        cmd,
        check=False,
        input=input_text,
        text=True,
        stdout=subprocess.PIPE if capture else None,
        stderr=subprocess.PIPE if capture else None,
    )
    if check and proc.returncode != 0:
        detail = (proc.stderr or "").strip()
        raise TaskError(f"command failed ({proc.returncode}): {pretty}\n{detail}")
    return (proc.stdout or "") if capture else ""


def have_cmd(name: str) -> bool:
    """True if `name` resolves on PATH (checked even during a dry run)."""
    return shutil.which(name) is not None


def write_file(
    ctx: Context,
    path: Path,
    content: str,
    *,
    mode: int = 0o644,
    owner: str | None = None,
) -> bool:
    """Write `content` to `path`, backing up any differing existing file.

    The file is only touched when the desired content differs from what is
    already on disk, which is what makes repeated runs cheap and non-destructive.

    Args:
        ctx:     Execution context.
        path:    Destination path; parent directories are created as needed.
        content: Full desired file content.
        mode:    Permission bits applied after writing.
        owner:   Optional "user" or "user:group" to chown to.

    Returns:
        True if the file was created or modified, False if already correct.
    """
    if path.exists():
        try:
            if path.read_text() == content:
                # Content matches; still reconcile the mode, which is cheap.
                if not ctx.dry_run and (path.stat().st_mode & 0o777) != mode:
                    path.chmod(mode)
                skip(f"{path} already up to date")
                return False
        except (UnicodeDecodeError, PermissionError):
            pass  # Binary or unreadable -- fall through and overwrite.
        backup = path.with_suffix(path.suffix + f".bak.{time.strftime('%Y%m%d%H%M%S')}")
        if ctx.dry_run:
            print(f"{C.DIM}    would back up {path} -> {backup}{C.OFF}")
        else:
            shutil.copy2(path, backup)
            info(f"backed up {path} -> {backup.name}")

    if ctx.dry_run:
        print(
            f"{C.DIM}    would write {path} ({len(content)} bytes, mode {mode:o}){C.OFF}"
        )
        return True

    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content)
    path.chmod(mode)
    if owner:
        user, _, group = owner.partition(":")
        uid = pwd.getpwnam(user).pw_uid
        gid = grp.getgrnam(group).gr_gid if group else pwd.getpwnam(user).pw_gid
        os.chown(path, uid, gid)
    ok(f"wrote {path}")
    return True


def ensure_owner(ctx: Context, path: Path, owner: str, mode: int) -> None:
    """Reconcile the owner ("user:group") and mode of an existing file; nothing in a dry run,
    and no chown unless root."""
    if ctx.dry_run or not path.exists():
        return
    if (path.stat().st_mode & 0o777) != mode:
        path.chmod(mode)
    if os.geteuid() == 0:
        user, _, group = owner.partition(":")
        uid = pwd.getpwnam(user).pw_uid
        gid = grp.getgrnam(group).gr_gid if group else pwd.getpwnam(user).pw_gid
        os.chown(path, uid, gid)


def apt_install(ctx: Context, packages: list[str], *, required: bool = True) -> None:
    """Install packages non-interactively, reporting those already present.

    Args:
        packages: Package names.
        required: When False, a failed install is downgraded to a warning.  Used
                  for packages that may be absent from a given suite (ustreamer
                  is not in every Raspberry Pi OS release, for example).
    """
    missing = [p for p in packages if not _dpkg_installed(ctx, p)]
    if not missing:
        skip(f"already installed: {', '.join(packages)}")
        return
    info(f"installing: {', '.join(missing)}")
    env_prefix = ["env", "DEBIAN_FRONTEND=noninteractive"]
    # Keep configuration files that are already in place (the state transplant installs
    # /etc/caddy/Caddyfile before Caddy itself; this script renders others). Without these
    # options dpkg stops at its conffile prompt, which fails without a terminal.
    keep_conffiles = [
        "-o",
        "Dpkg::Options::=--force-confdef",
        "-o",
        "Dpkg::Options::=--force-confold",
    ]
    try:
        run(
            ctx,
            env_prefix
            + ["apt-get", "install", "-y", "--no-install-recommends"]
            + keep_conffiles
            + missing,
        )
        ctx.note(f"installed packages: {', '.join(missing)}")
    except TaskError:
        if required:
            raise
        warn(f"optional packages unavailable, continuing: {', '.join(missing)}")


def _dpkg_installed(ctx: Context, pkg: str) -> bool:
    """True if dpkg reports `pkg` in the 'installed' state."""
    if ctx.dry_run and not have_cmd("dpkg-query"):
        return False
    proc = subprocess.run(
        ["dpkg-query", "-W", "-f=${Status}", pkg],
        check=False,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
    )
    return proc.returncode == 0 and "install ok installed" in proc.stdout


def add_apt_repo(
    ctx: Context, name: str, key_url: str, repo_line: str, *, dearmor: bool = True
) -> None:
    """Register a third-party apt repository the modern, non-deprecated way.

    The signing key lands in its own file under /usr/share/keyrings and the
    sources entry binds to it with `signed-by=`, so the key is trusted for this
    repository only -- never system-wide via the legacy /etc/apt/trusted.gpg.

    Args:
        name:      Short slug used for the keyring and list filenames.
        key_url:   URL of the signing key (ASCII-armoured or binary).
        repo_line: The deb line, with `{keyring}` as a placeholder for the path.
        dearmor:   Pipe the key through `gpg --dearmor` (needed for ASCII keys).
    """
    keyring = Path(f"/usr/share/keyrings/{name}-archive-keyring.gpg")
    listfile = Path(f"/etc/apt/sources.list.d/{name}.list")

    if keyring.exists() and listfile.exists():
        skip(f"apt repository '{name}' already configured")
        return

    info(f"adding apt repository '{name}'")
    if ctx.dry_run:
        print(f"{C.DIM}    would fetch {key_url} -> {keyring}{C.OFF}")
    else:
        raw = subprocess.run(
            ["curl", "-fsSL", key_url],
            stdout=subprocess.PIPE,
            check=True,
        ).stdout
        keyring.parent.mkdir(parents=True, exist_ok=True)
        if dearmor:
            subprocess.run(
                ["gpg", "--dearmor", "--yes", "-o", str(keyring)],
                input=raw,
                check=True,
            )
        else:
            keyring.write_bytes(raw)
        keyring.chmod(0o644)
        ok(f"installed keyring {keyring}")

    write_file(ctx, listfile, repo_line.format(keyring=keyring) + "\n")
    run(ctx, ["apt-get", "update"])
    ctx.note(f"added apt repository: {name}")


def systemd_reload(ctx: Context) -> None:
    """Reload unit definitions after writing or removing a unit file."""
    run(ctx, ["systemctl", "daemon-reload"])


def systemd_enable(ctx: Context, unit: str, *, now: bool = True) -> None:
    """Enable (and optionally start) a systemd unit."""
    args = ["systemctl", "enable"] + (["--now"] if now else []) + [unit]
    run(ctx, args)
    ctx.note(f"enabled unit: {unit}")


def confirm(ctx: Context, prompt: str) -> bool:
    """Ask before a mutating task unless --yes or --dry-run is in effect."""
    if ctx.assume_yes or ctx.dry_run:
        return True
    try:
        answer = input(f"{C.BOLD}==>{C.OFF} {prompt} [y/N] ").strip().lower()
    except EOFError:
        return False
    return answer in ("y", "yes")


# ---------------------------------------------------------------------------
# Release and boot helpers
# ---------------------------------------------------------------------------


def os_release(path: Path | None = None) -> dict[str, str]:
    """KEY=value pairs of /etc/os-release (quotes removed); {} if it cannot be read."""
    result: dict[str, str] = {}
    try:
        text = (path or OS_RELEASE).read_text()
    except OSError:
        return result
    for line in text.splitlines():
        key, sep, value = line.partition("=")
        if sep and key.strip() and not key.lstrip().startswith("#"):
            result[key.strip()] = value.strip().strip('"').strip("'")
    return result


def tailscale_repo(osr: dict[str, str]) -> tuple[str, str]:
    """(distribution path, suite) of the Tailscale apt repository for this release.

    Tailscale publishes Raspberry Pi OS 32-bit (ID=raspbian, ARMv6-compatible armhf) under
    `raspbian` and the 64-bit image (ID=debian) under `debian`.
    """
    distro = osr.get("ID", "")
    codename = osr.get("VERSION_CODENAME", "")
    if distro not in ("raspbian", "debian") or not codename:
        raise TaskError(
            f"unsupported release (ID={distro or '?'}, VERSION_CODENAME={codename or '?'}); "
            "expected Raspberry Pi OS bookworm or trixie"
        )
    return distro, codename


def with_env_line(text: str, key: str, value: str) -> str:
    """`text` (a KEY=value file) with exactly one `key=value` line.

    Unchanged when it already has exactly one such line (quoted or not), wherever it is, so
    the caller does not rewrite the file or restart a service for nothing.
    """
    pattern = re.compile(rf"\s*{re.escape(key)}\s*=\s*(.*?)\s*$")
    matches = [m for m in map(pattern.match, text.splitlines()) if m]
    if len(matches) == 1 and matches[0].group(1).strip("\"'") == value:
        return text
    lines = [line for line in text.splitlines() if not pattern.match(line)]
    return "\n".join(lines + [f"{key}={value}"]) + "\n"


def _unit_active(ctx: Context, unit: str) -> bool:
    """True when systemd reports `unit` active (through run(); False on a dry run)."""
    if not have_cmd("systemctl"):
        return False
    return (
        run(ctx, ["systemctl", "is-active", unit], check=False, capture=True).strip()
        == "active"
    )


def with_cmdline_flags(line: str, flags: tuple[str, ...]) -> str:
    """The kernel command line with every flag present once; always a single line."""
    words = line.split()
    words += [f for f in flags if f not in words]
    return " ".join(words) + "\n"


_REF_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._/-]{0,199}")


def validate_git_ref(ref: str) -> str:
    """Accept a plain tag, branch or commit name; refuse anything git could read as an option."""
    if not _REF_RE.fullmatch(ref or "") or ".." in ref:
        raise TaskError(f"refusing git ref {ref!r}: use a tag, branch or commit name")
    return ref


_REQUIRES_PYTHON = re.compile(
    r"""^\s*requires-python\s*=\s*["']\s*>=\s*(\d+)\.(\d+)""", re.MULTILINE
)
MARKER_SNIPPET = "import sys; open(sys.argv[1], 'w').write(sys.argv[2] + '\\n')"
PY_VERSION_SNIPPET = "import sys; print('%d.%d' % sys.version_info[:2])"


def required_python_text(text: str) -> tuple[int, int] | None:
    """The minimum (major, minor) from pyproject.toml text (requires-python = ">=X.Y")."""
    m = _REQUIRES_PYTHON.search(text or "")
    return (int(m.group(1)), int(m.group(2))) if m else None


_PROJECT_VERSION = re.compile(r'^version\s*=\s*"(\d+)\.(\d+)', re.MULTILINE)
# ankerctl authenticates WebSocket handshakes itself (Origin, then session or key) from 1.12.
WS_SELF_AUTH_VERSION = (1, 12)
# ankerctl 1.17 serves with gunicorn (`webserver run --server gunicorn`) and stops cleanly on
# SIGTERM; older releases have neither, so their unit keeps the development server and SIGINT.
GUNICORN_VERSION = (1, 17)
# ankerctl 1.19 serves the OctoPrint-compatible API (ADR 0013) with application keys (ADR 0014);
# only then does Caddy render the OctoPrint exemptions of ADR 0015.
OCTOPRINT_API_VERSION = (1, 19)
#: ADR 0015 item 1: the exact OctoPrint-compatible paths that skip basic auth when the request
#: carries an X-Api-Key or Bearer key. ankerctl's own routes that share a prefix
#: (/api/printer/gcode, /api/files/printer, /api/settings/camera, ...) are deliberately absent,
#: as are /api/printer/chamber and /api/printer/sd (no client needs them).
OCTOPRINT_KEY_PATHS = (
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
    # The refs.download links of /api/files entries (read scope; maintainer decision 2026-12-13).
    "/downloads/files/local/*",
)
#: ADR 0015 item 3: GET routes a webcam token (?token=) unlocks; players send no headers.
OCTOPRINT_WEBCAM_PATHS = ("/webcam/", "/downloads/camera/current")
#: ADR 0015 item 4 (--octoprint-pairing): OctoPrint's app-key flow, without the approval routes.
OCTOPRINT_PAIRING_GET_PATHS = ("/plugin/appkeys/probe", "/plugin/appkeys/request/*")
OCTOPRINT_PAIRING_POST_PATH = "/plugin/appkeys/request"
#: ADR 0015 item 5: body caps (the upload keeps the UPLOAD_MAX_MB_RENDERED cap).
OCTOPRINT_JSON_MAX_BODY = "64KiB"
OCTOPRINT_PAIRING_MAX_BODY = "4KiB"

#: Hash-pinned installs (fork 1.17+, as its armv7 CI job): piwheels first for the Pi's armv7
#: wheels, PyPI for the rest; wheels only, so pip never builds (or runs) package code.
PIWHEELS_INDEX = "https://www.piwheels.org/simple"
PYPI_INDEX = "https://pypi.org/simple"
_LOCK_HASH = re.compile(r"--hash=sha256:[0-9a-f]{64}\b")


def lock_has_hashes(text: str) -> bool:
    """True when a requirements file pins its packages by hash (fork 1.17+)."""
    return bool(_LOCK_HASH.search(text or ""))


def pip_install_cmd(venv_python: Path, reqs: Path) -> list[str]:
    """The pip command that installs `reqs` into the venv of `venv_python`.

    A lock with hashes is installed in pip's hash-checking mode from wheels only; any other
    file (an older release's lock or requirements.txt) is installed as before.
    """
    cmd = [str(venv_python), "-m", "pip", "install"]
    try:
        hashed = (
            not reqs.is_symlink()
            and reqs.name == "requirements.lock"
            and lock_has_hashes(reqs.read_text())
        )
    except (OSError, UnicodeDecodeError):
        hashed = False
    if hashed:
        cmd += [
            "--only-binary=:all:",
            "--require-hashes",
            "--index-url",
            PIWHEELS_INDEX,
            "--extra-index-url",
            PYPI_INDEX,
        ]
    return cmd + ["-r", str(reqs)]


#: Opt-in disk limits (fork 1.17+), rendered into /etc/ankerctl.env only when chosen. ankerctl
#: leaves them off by default, so an upgrade deletes nothing; older releases ignore them.
DISK_QUOTA_VARS = {
    "PRINT_HISTORY_MAX_ARCHIVE_MB": "int",
    "TIMELAPSE_MAX_STORAGE_MB": "int",
    "ANKERCTL_MIN_FREE_MB": "int",
    "TIMELAPSE_KEEP_RAW_FRAMES": "bool",
}
_TRUE_WORDS = ("1", "true", "yes", "on")
_FALSE_WORDS = ("0", "false", "no", "off")
_QUOTA_MB_MAX = 10_000_000  # 10 TB: far beyond any card or NAS share, rejects typos


def disk_quota_value(key: str, raw: str) -> str:
    """The canonical value of disk-limit variable `key`, or ValueError.

    Megabyte limits are whole numbers from 0 (ankerctl's "off"); the flag takes ankerctl's
    boolean words and is written as true/false.
    """
    text = (raw or "").strip().strip("\"'").strip().lower()
    if DISK_QUOTA_VARS[key] == "bool":
        if text in _TRUE_WORDS:
            return "true"
        if text in _FALSE_WORDS:
            return "false"
        raise ValueError(f"{key} takes true or false")
    if not text.isdigit() or int(text) > _QUOTA_MB_MAX:
        raise ValueError(f"{key} takes a whole number of MB from 0 to {_QUOTA_MB_MAX}")
    return str(int(text))


def disk_quota_settings(
    existing: dict[str, str], given: dict[str, str], *, clear: bool = False
) -> dict[str, str]:
    """The disk-limit variables to render: the ones given now, else the ones recorded.

    A value recorded in /etc/ankerctl.env by an earlier run is kept, so a re-run without the
    flags does not drop a limit; `clear` drops every recorded one. An unreadable recorded value
    is dropped with a warning that names the variable, never its value.
    """
    chosen: dict[str, str] = {}
    for key in DISK_QUOTA_VARS:
        if key in given:
            chosen[key] = disk_quota_value(key, given[key])
        elif key in existing and not clear:
            try:
                chosen[key] = disk_quota_value(key, existing[key])
            except ValueError:
                warn(f"dropping the unreadable recorded {key} from {ENV_FILE}")
    return chosen


def ankerctl_version(checkout: Path) -> tuple[int, int] | None:
    """The (major, minor) version of the ankerctl checkout, from its pyproject.toml."""
    try:
        m = _PROJECT_VERSION.search((checkout / "pyproject.toml").read_text())
    except OSError:
        return None
    return (int(m.group(1)), int(m.group(2))) if m else None


def required_python(checkout: Path) -> tuple[int, int] | None:
    """The minimum (major, minor) from the checkout's pyproject.toml requires-python, if any."""
    try:
        return required_python_text((checkout / "pyproject.toml").read_text())
    except OSError:
        return None


def python_version_text(text: str) -> tuple[int, int] | None:
    m = re.fullmatch(r"\s*(\d+)\.(\d+)\s*", text or "")
    return (int(m.group(1)), int(m.group(2))) if m else None


def check_python_for(checkout: Path, have: tuple[int, int]) -> None:
    """Refuse to build a venv the checkout cannot run on (for example v1.14+ on bookworm)."""
    refuse_old_python(required_python(checkout), have, str(checkout))


def refuse_old_python(
    need: tuple[int, int] | None, have: tuple[int, int], what: str
) -> None:
    if need and tuple(have) < need:
        raise TaskError(
            f"{what} needs Python {need[0]}.{need[1]}+, this system has "
            f"{have[0]}.{have[1]}; install Raspberry Pi OS trixie (Python 3.13) or check out "
            "an older ankerctl release"
        )


# ---------------------------------------------------------------------------
# Task registry
# ---------------------------------------------------------------------------

TASKS: dict[str, Task] = {}


@dataclass
class Task:
    """A single named provisioning step."""

    name: str
    summary: str
    func: Callable[[Context], None]
    needs_root: bool = True


def task(name: str, summary: str, *, needs_root: bool = True):
    """Decorator registering a function as a named task, preserving order."""

    def wrapper(func: Callable[[Context], None]):
        TASKS[name] = Task(name=name, summary=summary, func=func, needs_root=needs_root)
        return func

    return wrapper


# ---------------------------------------------------------------------------
# Tasks
# ---------------------------------------------------------------------------


@task("preflight", "Validate the host, user, and ankerctl checkout", needs_root=False)
def t_preflight(ctx: Context) -> None:
    """Fail fast on the assumptions every later task depends on."""
    model = Path("/proc/device-tree/model")
    if model.exists():
        info(f"host model: {model.read_text().strip(chr(0))}")

    # Runtime guard for hosts older than the lint target; keep it despite UP036.
    if sys.version_info < (3, 9):  # noqa: UP036
        raise TaskError("this script needs Python 3.9+ on the provisioning host")

    try:
        pwd.getpwnam(ctx.service_user)
    except KeyError:
        raise TaskError(f"service user {ctx.service_user!r} does not exist")

    entry = ctx.ankerctl_dir / "ankerctl.py"
    venv_python = ctx.ankerctl_dir / ".venv" / "bin" / "python"
    if not (entry.exists() and venv_python.exists()):
        if not ctx.install_ankerctl:
            if not entry.exists():
                raise TaskError(
                    f"{entry} not found -- clone the fork, or pass --install-ankerctl"
                )
            raise TaskError(
                f"{venv_python} not found -- create the venv first:\n"
                f"    cd {ctx.ankerctl_dir} && python3 -m venv .venv && "
                f".venv/bin/pip install -r requirements.txt\n"
                "or pass --install-ankerctl"
            )
        info(f"{ctx.ankerctl_dir} will be installed by the ankerctl-install task")
    else:
        ok("ankerctl checkout and virtualenv look sane")

    # A second ankerctl holding UDP/32108 is the classic cause of PPPP never
    # leaving 'Connecting' -- the new bind raises 'already in use'.
    if not have_cmd("pgrep"):
        skip("pgrep not found; cannot check for a running ankerctl")
        return
    stale = subprocess.run(
        ["pgrep", "-fa", "ankerctl.py"],
        check=False,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
    )
    if stale.returncode == 0 and stale.stdout.strip():
        warn("an ankerctl process is already running:")
        for line in stale.stdout.strip().splitlines():
            warn(f"    {line}")
        warn(
            "stop it before starting the managed service, or PPPP will fail "
            f"to bind UDP/{PPPP_LAN_PORT}"
        )


@task("prune-octoprint", "Disable OctoPrint remnants that cannot drive an M5")
def t_prune_octoprint(ctx: Context) -> None:
    """Reclaim RAM from the OctoPi image's stock services.

    OctoPrint drives printers over serial gcode.  The M5 exposes no serial
    interface (its USB-C port is a host port for a flash drive), so these
    services can never be useful here and just consume memory on a 1 GB board.
    Services are disabled rather than purged so the decision stays reversible.
    """
    if not confirm(ctx, "Disable octoprint and webcamd services?"):
        skip("left OctoPrint services untouched")
        return
    if not have_cmd("systemctl"):
        skip("systemctl not found (no systemd here); nothing to disable")
        return

    for unit in ("octoprint", "webcamd", "streamer_select"):
        present = subprocess.run(
            ["systemctl", "list-unit-files", f"{unit}.service"],
            check=False,
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
        )
        if unit in (present.stdout or ""):
            run(ctx, ["systemctl", "disable", "--now", f"{unit}.service"], check=False)
            ctx.note(f"disabled unit: {unit}.service")
        else:
            skip(f"{unit}.service not present")

    # The CSI-camera stack is dead weight unless a ribbon camera is attached.
    if not Path("/dev/video0").exists():
        run(ctx, ["apt-get", "autoremove", "-y"], check=False)


@task("packages", "Install ffmpeg, ustreamer, and supporting utilities")
def t_packages(ctx: Context) -> None:
    """Install the userland the later tasks and ankerctl features depend on.

    ffmpeg is a hard requirement for the fork's automatic timelapse assembly.
    ustreamer is only needed if a USB webcam is later added as an external
    camera source; it is markedly lighter than mjpg-streamer because it can
    pass MJPEG through without re-encoding.
    """
    run(ctx, ["apt-get", "update"])
    apt_install(
        ctx, ["ffmpeg", "curl", "gnupg", "ca-certificates", "git", "python3-venv"]
    )
    apt_install(ctx, ["ustreamer"], required=False)


@task(
    "ankerctl-install",
    "Clone ankerctl at a ref and build its virtualenv (--install-ankerctl)",
)
def t_ankerctl_install(ctx: Context) -> None:
    """Install or update the ankerctl checkout, so a fresh card needs no manual steps.

    Everything runs as the service user (runuser), never as root: the checkout and its venv
    belong to that user, and pip never executes package build code as root. The target ref's
    Python requirement is checked *before* the checkout changes, so a bookworm host is never
    left on a release it cannot run. An existing checkout with local changes is refused; an
    existing checkout keeps its own `origin` (--ankerctl-repo applies to fresh clones). Nothing
    is reinstalled when the checkout is already at the ref and the venv matches the system
    Python; a venv built for another Python minor version is moved next to the checkout (not
    into it) and rebuilt. A running ankerctl.service is restarted after a change.
    """
    if not ctx.install_ankerctl:
        skip("ankerctl install not requested (--install-ankerctl)")
        return
    ref = validate_git_ref(ctx.ankerctl_ref)
    target = ctx.ankerctl_dir
    as_user = ["runuser", "-u", ctx.service_user, "--"]
    git = as_user + ["git", "-C", str(target)]

    fresh = not (target / ".git").exists()
    existed = target.exists()
    if fresh:
        run(
            ctx,
            as_user
            + ["git", "clone", "--no-checkout", "--", ctx.ankerctl_repo, str(target)],
        )
    else:
        if run(ctx, git + ["status", "--porcelain"], capture=True).strip():
            raise TaskError(
                f"{target} has local changes; commit or move them, then re-run"
            )
        run(ctx, git + ["fetch", "--tags", "origin"])

    try:
        # A branch name must mean the fetched origin/<branch>, not a stale local branch.
        remote = run(
            ctx,
            git + ["rev-parse", "--verify", "--quiet", f"origin/{ref}^{{commit}}"],
            check=False,
            capture=True,
        )
        checkout = f"origin/{ref}" if remote.strip() else ref
        want = run(
            ctx,
            git + ["rev-parse", "--verify", "--quiet", f"{checkout}^{{commit}}"],
            check=False,
            capture=True,
        ).strip()
        if not want and not ctx.dry_run:
            raise TaskError(
                f"{ref!r} is not a branch, tag or commit of {target}'s origin"
            )

        # The interpreter the venv is built from is the service user's python3.
        have = (
            python_version_text(
                run(
                    ctx,
                    as_user + ["python3", "-c", PY_VERSION_SNIPPET],
                    check=False,
                    capture=True,
                )
            )
            or sys.version_info[:2]
        )
        pyproject = run(
            ctx, git + ["show", f"{checkout}:pyproject.toml"], check=False, capture=True
        )
        refuse_old_python(
            required_python_text(pyproject), (have[0], have[1]), f"ankerctl at {ref}"
        )

        head = (
            ""
            if fresh
            else run(
                ctx, git + ["rev-parse", "HEAD"], check=False, capture=True
            ).strip()
        )
        code_changed = fresh or not want or head != want
        if code_changed:
            run(ctx, git + ["checkout", "--detach", checkout])
    except BaseException:
        # A failed fresh install must not leave a half-made clone that the next run would
        # refuse as a checkout with local changes (it has no working tree yet).
        if fresh and not existed and not ctx.dry_run and target.exists():
            # As the service user: it owns the clone, and root never walks a tree it controls.
            run(ctx, as_user + ["rm", "-rf", "--", str(target)], check=False)
            warn(f"removed the incomplete clone {target}")
        raise

    venv = target / ".venv"
    venv_python = venv / "bin" / "python"
    stale = venv.exists() and not any((venv / "lib").glob(f"python{have[0]}.{have[1]}"))
    if stale:
        aside = (
            target.parent / f".{target.name}-venv.bak.{time.strftime('%Y%m%d%H%M%S')}"
        )
        info(f"venv was built for another Python; moving it to {aside}")
        # As the service user, like everything else here: root never moves paths that user controls.
        run(ctx, as_user + ["mv", "-T", "--", str(venv), str(aside)])
    venv_changed = stale or not venv_python.exists()
    if venv_changed:
        run(ctx, as_user + ["python3", "-m", "venv", str(venv)])

    # Written only after pip succeeded, so an interrupted install is redone on the next run.
    marker = venv / ".provisioned-commit"
    installed = (
        marker.read_text().strip()
        if marker.is_file() and not marker.is_symlink()
        else ""
    )
    if not (code_changed or venv_changed) and want and installed == want:
        skip(f"ankerctl already at {ref} ({want[:12]}) with a matching venv")
        return
    # The lock pins every package to what CI tested (fork v1.14.0 on); older releases have none.
    # From 1.17 it carries hashes too, and pip then checks every wheel against them.
    lock = target / "requirements.lock"
    reqs = (
        lock
        if lock.is_file() and not lock.is_symlink()
        else target / "requirements.txt"
    )
    pip = pip_install_cmd(venv_python, reqs)
    if "--require-hashes" in pip:
        info("installing from the hash-pinned lock (wheels only, piwheels then PyPI)")
    run(ctx, as_user + pip)
    if ctx.dry_run:
        return
    # Written by the service user: root must not write into a directory that user controls.
    run(ctx, as_user + ["python3", "-c", MARKER_SNIPPET, str(marker), want])
    ctx.note(f"ankerctl at {ref} ({want[:12]}), virtualenv {venv}")
    if have_cmd("systemctl"):
        run(ctx, ["systemctl", "try-restart", "ankerctl.service"], check=False)


@task("ankerctl-env", "Generate /etc/ankerctl.env with persistent secrets")
def t_ankerctl_env(ctx: Context) -> None:
    """Write the root-only environment file the ankerctl unit reads.

    Two values must persist across restarts:

      FLASK_SECRET_KEY  -- regenerated on every start if unset, which silently
                           invalidates browser sessions and makes saving settings
                           in the UI fail with 'Unauthorized'.
      ANKERCTL_API_KEY  -- gates write operations and sensitive API endpoints.
                           Your slicer sends it as the X-Api-Key header, and a
                           browser adopts it once via ?apikey=<value>.

    Both are therefore generated once and read back on subsequent runs.
    """
    existing: dict[str, str] = {}
    if ENV_FILE.exists():
        for line in ENV_FILE.read_text().splitlines():
            m = re.match(r"^([A-Z0-9_]+)=(.*)$", line.strip())
            if m:
                existing[m.group(1)] = m.group(2)

    secret_key = existing.get("FLASK_SECRET_KEY") or secrets.token_urlsafe(32)
    api_key_generated = not existing.get("ANKERCTL_API_KEY")
    api_key = existing.get("ANKERCTL_API_KEY") or secrets.token_urlsafe(24)

    captures = ctx.captures_dir or (
        Path(f"~{ctx.service_user}").expanduser() / ".config" / "ankerctl" / "captures"
    )

    try:
        quotas = disk_quota_settings(
            existing, ctx.disk_quotas, clear=ctx.clear_disk_quotas
        )
    except ValueError as exc:
        raise TaskError(str(exc))
    if quotas:
        disk_lines = "\n".join(f"{key}={value}" for key, value in quotas.items())
    else:
        disk_lines = "# (none chosen: ankerctl's defaults apply)"
    # The local broker (--local-broker) is recorded in the file itself and kept on later runs;
    # --cloud-broker drops it. Without either, nothing is rendered: cloud stays the default.
    recorded_local = existing.get("ANKERCTL_MQTT_BROKER", "").strip("\"'") == "local"
    use_local = ctx.local_broker or (recorded_local and not ctx.cloud_broker)
    broker_lines = broker_env_block() if use_local else ""

    content = f"""\
# /etc/ankerctl.env -- environment for ankerctl.service
#
# Managed by provision_ankerctl_host.py.  Mode 0600: contains secrets.
# Reference for every variable: the fork's README "Environment Variables" table.

# --- Server -----------------------------------------------------------------
# Bound to loopback on purpose.  Caddy terminates TLS and basic auth on 443 and
# proxies here; nothing else should reach the web server directly.
FLASK_HOST={FLASK_BIND_HOST}
FLASK_PORT={FLASK_BIND_PORT}
# gunicorn's request threads (ankerctl 1.17+, default 32): each open websocket or
# camera stream holds one, a browser tab five.
#ANKERCTL_WEB_THREADS=32
# Caddy is the only way in, so its X-Forwarded-* headers are trusted (ankerctl 1.12+): the
# session cookie becomes HTTPS-only and the wrong-key lockout sees each client, not Caddy.
# Older ankerctl ignores it.
ANKERCTL_TRUST_PROXY=true
FLASK_SECRET_KEY={secret_key}
PRINTER_INDEX=0

# --- Security ---------------------------------------------------------------
# Required for write operations and sensitive /api endpoints.  Enter this same
# value in the slicer's "API Key" field.
ANKERCTL_API_KEY={api_key}

# Leave ANKERCTL_DEV_MODE off: the Debug tab exposes internal state and can
# inject simulated events.
ANKERCTL_DEV_MODE=false

# File logging stays disabled -- journald (volatile) is the log sink here, so
# ankerctl does not write a second copy to the SD card, and no logrotate file is
# installed (ankerctl 1.17+ rotates its own files when ANKERCTL_LOG_DIR is set).
# ANKERCTL_LOG_DIR=/var/log/ankerctl

# --- Upload -----------------------------------------------------------------
# Measured on a Pi 3B with ankerctl 1.11.2: an upload peaks at about 1.5x its size, so
# 100 MB peaks near 175 MB and leaves room for a timelapse ffmpeg under MemoryMax.
# (ankerctl's own default, 512, predates the streaming upload path.)
UPLOAD_MAX_MB={UPLOAD_MAX_MB_RENDERED}
# Valid choices are 5, 10, 25, 50, 100 (Mbit/s).  The Pi 3B's Ethernet shares
# the USB 2.0 bus, so 25 is a realistic ceiling for sustained transfer.
UPLOAD_RATE_MBPS=25

# --- Print history ----------------------------------------------------------
# Backed by SQLite at ~/.config/ankerctl/history.db.  Keep the retention modest:
# every write lands on flash.
PRINT_HISTORY_RETENTION_DAYS=90
PRINT_HISTORY_MAX_ENTRIES=500

# --- Timelapse (requires ffmpeg) --------------------------------------------
TIMELAPSE_ENABLED=true
TIMELAPSE_INTERVAL_SEC=30
TIMELAPSE_MAX_VIDEOS=10
TIMELAPSE_SAVE_PERSISTENT=true
TIMELAPSE_CAMERA_SOURCE=follow
# Frame captures are continuous JPEG writes -- keep them off the SD card.
TIMELAPSE_CAPTURES_DIR={captures}

# --- Disk space (ankerctl 1.17+) ----------------------------------------------
# Opt-in: set with --history-archive-max-mb, --timelapse-max-storage-mb,
# --min-free-mb and --timelapse-keep-raw-frames; later runs keep them, and
# --no-disk-quotas drops them. Without them the archive and timelapse quotas are
# off and ankerctl keeps 64 MB free.
{disk_lines}{broker_lines}

# --- Home Assistant MQTT Discovery ------------------------------------------
# Point these at the broker your existing Home Assistant already uses; there is
# no reason to run a second Mosquitto on this Pi.
HA_MQTT_ENABLED=false
#HA_MQTT_HOST=mqtt.lan
#HA_MQTT_PORT=1883
#HA_MQTT_USER=
#HA_MQTT_PASSWORD=
#HA_MQTT_DISCOVERY_PREFIX=homeassistant
#HA_MQTT_TOPIC_PREFIX=ankerctl

# --- Apprise notifications --------------------------------------------------
# Requires an Apprise API server (container), not just the CLI package. Run it
# on the NAS rather than here.
APPRISE_ENABLED=false
#APPRISE_SERVER_URL=http://apprise.lan:8000
#APPRISE_KEY=ankerctl
"""
    changed = write_file(ctx, ENV_FILE, content, mode=0o600, owner="root:root")
    # Secrets are never printed: terminal output ends up in scrollback, session logs and
    # pasted transcripts. Say where the key is and how to read it instead.
    if changed and not ctx.dry_run:
        state = "generated a new" if api_key_generated else "kept the existing"
        ok(f"{ENV_FILE} written (mode 0600); {state} ANKERCTL_API_KEY")
        info(
            f"read it for your slicer in your own terminal: sudo grep '^ANKERCTL_API_KEY=' {ENV_FILE}"
        )
        ctx.note(f"ANKERCTL_API_KEY in {ENV_FILE} ({state} key; never printed)")
        if quotas:
            ctx.note(f"disk limits in {ENV_FILE}: {', '.join(quotas)}")

    # Create the captures directory if it is local; a NAS mount must already be
    # mounted, and silently creating a directory on top of an absent mountpoint
    # would quietly fill the SD card instead.
    if not ctx.dry_run:
        if ctx.captures_dir and not ctx.captures_dir.parent.exists():
            warn(
                f"{ctx.captures_dir.parent} does not exist -- is the NAS mounted? "
                "timelapse frames will fall back to the SD card"
            )
        else:
            ensure_service_dir(ctx, captures)


def ankerctl_unit(ctx: Context, version: tuple[int, int] | None, home: Path) -> str:
    """The ankerctl.service text for the checkout's ankerctl `version`.

    From 1.17 (fork packaging/linux/ankerctl.service) the unit runs gunicorn and stops with
    SIGTERM; for older releases, or an unknown version, it keeps the development server and
    SIGINT, the only signal those releases shut down cleanly on. Limits and sandboxing are
    the same for every release.
    """
    venv_python = ctx.ankerctl_dir / ".venv" / "bin" / "python"
    entry = ctx.ankerctl_dir / "ankerctl.py"
    gunicorn = version is not None and version >= GUNICORN_VERSION
    if gunicorn:
        server = f"""\
# -q is a group-level option and must precede the subcommand. gunicorn: one process with
# one threaded worker (the fork's docs/agents/adr/0001-production-web-server.md); no access
# log, Caddy keeps one.
ExecStart={venv_python} {entry} -q webserver run --server gunicorn
Restart=on-failure
RestartSec=10
# SIGTERM to the main process only: gunicorn passes it to its worker, which stops the
# services (PPPP last, at most 10 s), closes open websockets and exits; gunicorn waits up to
# 15 s for it. The rest of the cgroup (an ffmpeg child) is killed only if anything is left.
KillSignal=SIGTERM
KillMode=mixed
TimeoutStopSec=30"""
    else:
        server = f"""\
# -q is a group-level option and must precede the subcommand.
ExecStart={venv_python} {entry} -q webserver run
Restart=on-failure
RestartSec=10
TimeoutStopSec=20
# ankerctl before 1.17 has no SIGTERM handler (audit OPS-03), so systemd's default SIGTERM
# skips its ServiceManager shutdown. SIGINT raises KeyboardInterrupt and runs the teardown.
KillSignal=SIGINT"""
    return f"""\
[Unit]
Description=ankerctl -- local control for AnkerMake M5
Documentation=https://github.com/doublegate/ankermake-m5-protocol
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User={ctx.service_user}
WorkingDirectory={ctx.ankerctl_dir}
EnvironmentFile={ENV_FILE}
{server}

# --- Limits (Pi 3B, 1 GB) ------------------------------------------------------
# The memory limit covers ankerctl's children too, including ffmpeg for timelapse assembly
# (up to 275 MB measured) and the camera. Since 1.11.2 an upload peaks near 1.5x its size
# (about 7x before), and UPLOAD_MAX_MB keeps it bounded. MemoryHigh is a soft limit: above it
# the kernel throttles and reclaims instead of killing. MemoryMax is the hard stop for a
# runaway, sized so an upload overlapping a timelapse assembly still fits, and the OS, Caddy
# and Tailscale keep about 230 MB. Enforced only with cgroup_enable=memory on the kernel
# command line (the cgroup task).
MemoryHigh=448M
MemoryMax=640M
# ankerctl itself used at most about 54 % of one core (one camera viewer while printing);
# timelapse assembly is the only multi-core load. Three of four cores keeps one free for
# SSH, Caddy and Tailscale even then.
CPUQuota=300%
# The request threads (gunicorn's 32 from 1.17, one per open websocket), the services and
# ffmpeg children stay far below this; it bounds a thread leak.
TasksMax=256

# --- Sandboxing -------------------------------------------------------------
# Files ankerctl creates (config, history, captures) are readable by its user only.
UMask=0077
NoNewPrivileges=true
PrivateTmp=true
ProtectSystem=full
ProtectControlGroups=true
ProtectKernelTunables=true
ProtectKernelModules=true
RestrictNamespaces=true
RestrictRealtime=true
LockPersonality=true
# ankerctl needs its config dir, and the captures dir when timelapse is enabled (under the
# home directory or on a NAS mount, both writable under ProtectSystem=full). Logs go to the
# journal, so there is no LogsDirectory.
ReadWritePaths={home}/.config/ankerctl
# AF_INET is required for both the MQTT TLS socket and the PPPP UDP sockets.
RestrictAddressFamilies=AF_INET AF_INET6 AF_UNIX

[Install]
WantedBy=multi-user.target
"""


@task("ankerctl-service", "Install the hardened ankerctl systemd unit")
def t_ankerctl_service(ctx: Context) -> None:
    """Write and enable ankerctl.service, then (re)start it.

    Notes on the unit:
      * `-q` lowers the log level from INFO to WARNING.  At INFO, ankerctl logs
        one line per MQTT status notice, which on an always-on host is a
        continuous journald write stream.
      * Ordering uses network-online.target because the PPPP LAN socket binds a
        fixed port and MQTT resolves a cloud hostname at startup.
      * The sandboxing directives are the strongest set compatible with raw UDP
        broadcast and a writable ~/.config/ankerctl.
      * The web server and stop signal follow the checkout's version (ankerctl_unit).
    """
    home = Path(pwd.getpwnam(ctx.service_user).pw_dir)
    version = ankerctl_version(ctx.ankerctl_dir)
    found = ".".join(map(str, version)) if version else "unknown"
    if version is not None and version >= GUNICORN_VERSION:
        info(f"ankerctl {found}: gunicorn, stopped with SIGTERM")
    else:
        info(
            f"ankerctl {found}: development server, stopped with SIGINT (gunicorn from 1.17)"
        )
    changed = write_file(ctx, ANKERCTL_UNIT, ankerctl_unit(ctx, version, home))
    if changed:
        systemd_reload(ctx)
        # enable --now would leave a running service on the old unit; restart applies it.
        systemd_enable(ctx, "ankerctl.service", now=False)
    # A new unit that cannot start (no env file yet, a broken checkout) fails the task.
    run(ctx, ["systemctl", "restart", "ankerctl.service"], check=changed)


def octoprint_caddy_rules(pairing: bool) -> tuple[str, str]:
    """ADR 0015's Caddy rules for ankerctl 1.19+: (@protected exemptions, proxy body caps).

    Every exemption needs a credential the request carries (a key header, a Bearer key or a
    webcam token), which ankerctl validates; only the opt-in pairing endpoints need none, and
    ankerctl answers those only inside a pairing window a signed-in user opened. The text uses
    the template's four-space indentation (t_caddy converts it to tabs).
    """

    def block(*matchers: str) -> str:
        inner = "".join(f"\n            {m}" for m in matchers)
        return f"\n        not {{{inner}\n        }}"

    paths = [f"path {p}" for p in OCTOPRINT_KEY_PATHS]
    auth = (
        "\n        # OctoPrint clients (ADR 0015): these exact paths of ankerctl's OctoPrint-"
        "compatible\n        # API skip it when the request carries X-Api-Key or a Bearer key, "
        "which ankerctl then\n        # validates. ankerctl's own routes that share a prefix "
        "(/api/files/printer,\n        # /api/printer/gcode, /api/settings/camera, ...) are not "
        "listed and keep the password."
        + block(*paths, "header X-Api-Key *")
        + block(
            *paths, 'header Authorization "Bearer *"', 'header Authorization "bearer *"'
        )
        + "\n        # Webcam URLs carry the per-key webcam token instead (players send no headers)."
        + block(
            "method GET", f"path {' '.join(OCTOPRINT_WEBCAM_PATHS)}", "query token=*"
        )
    )
    if pairing:
        auth += (
            "\n        # --octoprint-pairing: OctoPrint's app-key flow (Home Assistant). ankerctl "
            "answers only\n        # while a signed-in user has opened the pairing window; "
            "approving keeps the password."
            + block("method GET", f"path {' '.join(OCTOPRINT_PAIRING_GET_PATHS)}")
            + block("method POST", f"path {OCTOPRINT_PAIRING_POST_PATH}")
        )
    json_paths = " ".join(p for p in OCTOPRINT_KEY_PATHS if p != "/api/files/local")
    proxy = f"""

    # OctoPrint-compatible JSON routes and the pairing request take small bodies (ADR 0015).
    @octoprint_json path {json_paths}
    request_body @octoprint_json {{
        max_size {OCTOPRINT_JSON_MAX_BODY}
    }}
    request_body {OCTOPRINT_PAIRING_POST_PATH} {{
        max_size {OCTOPRINT_PAIRING_MAX_BODY}
    }}"""
    return auth, proxy


@task("caddy", "Reverse proxy ankerctl behind TLS and basic auth")
def t_caddy(ctx: Context) -> None:
    """Front the unauthenticated Flask server with Caddy.

    ankerctl's API key protects write operations, but the read-only UI, the
    websocket endpoints and the camera stream remain open to anyone on the LAN.
    Basic auth at the proxy closes that, and `tls internal` gives a real
    certificate from Caddy's local CA so the browser is not training you to
    click through warnings.  Websockets are proxied transparently -- no special
    configuration is required for /ws/mqtt, /ws/ctrl, /ws/video or /ws/pppp-state.
    Those skip basic auth (browsers do not send it on a WebSocket handshake); ankerctl 1.12
    authenticates them itself before the upgrade.
    """
    add_apt_repo(
        ctx,
        name="caddy-stable",
        key_url="https://dl.cloudsmith.io/public/caddy/stable/gpg.key",
        repo_line=(
            "deb [signed-by={keyring}] "
            "https://dl.cloudsmith.io/public/caddy/stable/deb/debian any-version main"
        ),
    )
    apt_install(ctx, ["caddy"])

    caddyfile_path = CADDYFILE

    # Reuse the existing bcrypt hash so a re-run keeps the password the user
    # already has.  Generating a fresh one every run (the old behaviour) changed
    # the credentials -- and rewrote the file -- on each invocation.
    password = None
    hashed = None
    try:
        match = re.search(
            r"^\s*printer\s+(\$2[aby]\$\S+)\s*$",
            caddyfile_path.read_text(),
            re.MULTILINE,
        )
        if match:
            hashed = match.group(1)
    except (FileNotFoundError, PermissionError, UnicodeDecodeError):
        pass
    if hashed is None:
        password = secrets.token_urlsafe(18)
        if ctx.dry_run:
            hashed = "<bcrypt-hash>"
        else:
            hashed = run(
                ctx, ["caddy", "hash-password", "--plaintext", password], capture=True
            ).strip()

    # Only ankerctl 1.12+ authenticates /ws/* before the upgrade (ADR 0008); for an older or
    # unknown checkout the WebSockets stay behind basic auth (the UI then asks for the password).
    version = ankerctl_version(ctx.ankerctl_dir)
    ws_self_auth = version is not None and version >= WS_SELF_AUTH_VERSION
    if ws_self_auth:
        ws_exemption = "\n        not path /ws/*"
    else:
        ws_exemption = ""
        found = ".".join(map(str, version)) if version else "unknown"
        warn(
            f"ankerctl at {ctx.ankerctl_dir} is {found}, older than 1.12 or unreadable: keeping "
            "/ws/* behind basic auth. Upgrade ankerctl, then re-run --only caddy."
        )

    # ADR 0015: the OctoPrint-compatible API exists only from ankerctl 1.19; before that the
    # Caddyfile stays exactly as it was (ADR 0008's exemptions).
    upload_exemption = """
        not {
            path /api/files/local
            header X-Api-Key *
        }"""
    octoprint_body_caps = ""
    octoprint_log_redaction = ""
    octoprint = version is not None and version >= OCTOPRINT_API_VERSION
    if octoprint:
        upload_exemption, octoprint_body_caps = octoprint_caddy_rules(
            ctx.octoprint_pairing
        )
        octoprint_log_redaction = "\n                replace token REDACTED"
    else:
        found = ".".join(map(str, version)) if version else "unknown"
        warn(
            f"ankerctl at {ctx.ankerctl_dir} is {found}, older than 1.19 or unreadable: the "
            "OctoPrint-compatible paths stay behind basic auth (ADR 0015)"
            + (
                "; --octoprint-pairing is recorded but not applied"
                if ctx.octoprint_pairing
                else ""
            )
        )
    pairing_marker = "\n# octoprint-pairing: on" if ctx.octoprint_pairing else ""

    # *.ts.net names get a publicly trusted certificate from Tailscale
    # automatically; any other name falls back to Caddy's internal CA.
    if ctx.hostname.endswith(".ts.net"):
        # Say so explicitly: Caddy adds the Tailscale certificate manager implicitly only while no
        # other site configures TLS, so with the LAN site (tls internal) it fell back to ACME,
        # which cannot validate a tailnet name, and the site served no certificate at all.
        tls_block = """\
    # The publicly trusted certificate for this *.ts.net name comes from the local tailscaled.
    tls {
        get_certificate tailscale
    }"""
    else:
        tls_block = """\
    # Caddy's internal CA issues and renews this certificate automatically.
    # Import /var/lib/caddy/.local/share/caddy/pki/authorities/local/root.crt
    # into your browsers and phones to silence the trust warning.
    tls internal"""

    lan_auth = ctx.lan_auth
    lan_tls_changed = False
    if ctx.lan_addresses and lan_auth == "ankerctl" and not ws_self_auth:
        warn(
            "--lan-auth ankerctl needs ankerctl 1.12 or later (its own sign-in page and API "
            "authentication); keeping Caddy's basic auth on the LAN site"
        )
        lan_auth = "basic"
    if ctx.lan_addresses:
        lan_marker = (
            f"\n# lan-site: {','.join(ctx.lan_addresses)} from {ctx.lan_cidr}"
            f" auth={lan_auth} ca={ctx.lan_ca}"
        )
        if ctx.lan_ca == "pi":
            lan_tls_changed = ensure_lan_tls(ctx, ctx.lan_addresses)
            lan_tls = f"""\
    # A certificate from this Pi's own CA, which is name-constrained to the addresses below,
    # so clients can trust it (/etc/caddy/lan-ca.crt) without trusting it for anything else.
    tls {LAN_TLS_DIR}/leaf.crt {LAN_TLS_DIR}/leaf.key"""
        else:
            lan_tls = """\
    # Caddy's internal CA issues this certificate; slicers use /etc/caddy/local-ca-root.crt
    # as their HTTPS CA file (it is not name-constrained: keep it out of OS trust stores).
    tls internal"""
        if lan_auth == "ankerctl":
            lan_rules = """\
    # No basic auth here: ankerctl's own sign-in page (API key, session, lockout) is the gate,
    # so OrcaSlicer's embedded device view and browsers sign in once. Every API, camera and
    # WebSocket request without a session or key gets 401 from ankerctl.
    import ankerctl_proxy"""
        else:
            lan_rules = "    import ankerctl_site"
        lan_site = f"""
# LAN site: for devices on the local network without Tailscale; only {ctx.lan_cidr} may connect.
{", ".join(ctx.lan_addresses)} {{
{lan_tls}

    @outside_lan not remote_ip {ctx.lan_cidr}
    abort @outside_lan

{lan_rules}
}}
"""
    else:
        lan_marker = ""
        lan_site = ""

    caddyfile = f"""\
# /etc/caddy/Caddyfile -- managed by provision_ankerctl_host.py
#
# Serves the ankerctl UI over HTTPS with basic auth.  The upstream listens on
# loopback only, so this proxy is the sole path in.{lan_marker}{pairing_marker}
{{
    servers {{
        # A slow client must not hold a connection (and the backend thread behind it) open.
        timeouts {{
            read_header 10s
            idle 2m
        }}
    }}
}}

# Caddy's basic auth for the UI, with the slicer and WebSocket exemptions.
(ankerctl_auth) {{
    # Slicers (OrcaSlicer, PrusaSlicer: OctoPrint host type) send only X-Api-Key and
    # cannot answer basic auth.  /api/version (a version banner) skips it; uploads to
    # /api/files/local skip it only when they carry an X-Api-Key header, which ankerctl then
    # validates.  Anonymous requests get basic auth here and never reach ankerctl.
    # Browsers do not answer basic auth on a WebSocket handshake, so /ws/* is left to
    # ankerctl, which refuses cross-origin and unauthenticated handshakes before the upgrade.
    @protected {{
        not path /api/version{ws_exemption}{upload_exemption}
    }}

    basic_auth @protected {{
        printer {hashed}
    }}
}}

# The proxy itself: the upload cap, ankerctl behind it, compression and log redaction.
(ankerctl_proxy) {{
    # Cap upload bodies at the proxy, slightly above UPLOAD_MAX_MB for multipart framing.
    request_body /api/files/local {{
        max_size {UPLOAD_MAX_MB_RENDERED + 5}MB
    }}{octoprint_body_caps}

    # Generous timeouts: gcode uploads to the printer are slow, and the camera
    # websocket is long-lived.
    reverse_proxy {FLASK_BIND_HOST}:{FLASK_BIND_PORT} {{
        flush_interval -1
    }}

    encode zstd gzip
    log {{
        output stderr
        # Never log the ankerctl API key: browsers pass it once as ?apikey=, slicers
        # send it as X-Api-Key on every upload.  Caddy already redacts Authorization,
        # Cookie and Set-Cookie by default.
        format filter {{
            wrap json
            request>uri query {{
                replace apikey REDACTED{octoprint_log_redaction}
            }}
            request>headers>X-Api-Key replace REDACTED
        }}
    }}
}}

# Everything a site with Caddy's basic auth in front of ankerctl needs.
(ankerctl_site) {{
    import ankerctl_auth
    import ankerctl_proxy
}}

{ctx.hostname} {{
{tls_block}

    import ankerctl_site
}}
{lan_site}"""
    # Caddy's canonical format (`caddy fmt`) indents with tabs; emit it that way so
    # `caddy validate` stays quiet and a hand-run `caddy fmt` changes nothing.
    caddyfile = re.sub(
        r"^((?:    )+)",
        lambda m: "\t" * (len(m.group(1)) // 4),
        caddyfile,
        flags=re.MULTILINE,
    )
    caddyfile_changed = write_file(ctx, caddyfile_path, caddyfile)
    if caddyfile_changed:
        systemd_enable(ctx, "caddy.service")
        run(ctx, ["systemctl", "reload", "caddy"], check=False)
    # A renewed LAN certificate needs a reload even when the Caddyfile is unchanged, or Caddy
    # keeps serving the certificate it loaded before; a failure is left pending for the renewal
    # timer to retry.
    lan_reload_due = (
        ctx.lan_addresses
        and ctx.lan_ca == "pi"
        and (lan_tls_changed or (LAN_TLS_DIR / "reload-pending").exists())
    )
    if lan_reload_due and reload_caddy_for_lan_cert(ctx, renewed=True):
        warn("the LAN certificate reload is pending; the weekly timer retries it")
    if caddyfile_changed:
        if ctx.dry_run and password is not None:
            info(
                f"would store a new basic-auth password in {CADDY_PASSWORD_FILE} (root, 0600)"
            )
        if not ctx.dry_run:
            if password is not None:
                # Only the bcrypt hash is kept in the Caddyfile, so the new password has to reach
                # the operator once: via a root-only file, never the terminal. Remove an old file
                # first, so write_file() does not keep its plaintext as a .bak copy.
                CADDY_PASSWORD_FILE.unlink(missing_ok=True)
                write_file(
                    ctx,
                    CADDY_PASSWORD_FILE,
                    password + "\n",
                    mode=0o600,
                    owner="root:root",
                )
                ok(
                    f"Caddy basic-auth user {C.BOLD}printer{C.OFF}: new password stored in {CADDY_PASSWORD_FILE}"
                )
                warn(
                    f"read it once (sudo cat {CADDY_PASSWORD_FILE}), save it in your password "
                    f"manager, then delete the file (sudo rm {CADDY_PASSWORD_FILE})"
                )
                ctx.note(
                    f"new Caddy password in {CADDY_PASSWORD_FILE}: read it once, then delete it"
                )
            else:
                ok("Caddy basic-auth password unchanged (existing hash reused)")
            ctx.note(f"Caddy serving https://{ctx.hostname}/ with basic auth")
    if ctx.lan_addresses:
        if ctx.lan_ca != "pi":
            publish_local_ca_root(ctx)
        elif not ctx.dry_run:
            ok(
                f"LAN clients: import {LAN_CA_PUBLIC} (name-constrained to "
                f"{', '.join(ctx.lan_addresses)}) into the OS trust store or as the slicer's "
                f"HTTPS CA file; fetch it with: scp <pi>:{LAN_CA_PUBLIC} ."
            )
        ctx.note(
            f"LAN site https://{ctx.lan_addresses[0]}/ for {ctx.lan_cidr} "
            f"(auth={lan_auth}, ca={ctx.lan_ca})"
        )
    if ctx.lan_addresses and ctx.lan_ca == "pi":
        install_lan_renewal(ctx)
    else:
        remove_lan_renewal(ctx)


@task("journald", "Cap and de-persist the systemd journal")
def t_journald(ctx: Context) -> None:
    """Keep the journal in RAM so routine logging never touches flash.

    Storage=volatile means logs vanish on reboot.  That is the right trade for
    an appliance whose logs are diagnostic rather than forensic; anything you
    genuinely need to keep should be shipped off-box.
    """
    drop_in = Path("/etc/systemd/journald.conf.d/50-ankerctl-sdcard.conf")
    content = """\
# Managed by provision_ankerctl_host.py
# Volatile storage keeps journal writes in tmpfs instead of on the SD card.
[Journal]
Storage=volatile
RuntimeMaxUse=32M
RuntimeMaxFileSize=8M
SystemMaxUse=32M
ForwardToSyslog=no
"""
    if write_file(ctx, drop_in, content):
        run(ctx, ["systemctl", "restart", "systemd-journald"], check=False)


@task("log2ram", "Buffer /var/log in RAM, flushing on a schedule")
def t_log2ram(ctx: Context) -> None:
    """Install log2ram for anything that writes outside journald.

    Redundant with Storage=volatile for journald alone, but Caddy's access log,
    apt's history, and any future service still write to /var/log directly.
    """
    suite = os_release().get("VERSION_CODENAME") or "stable"
    add_apt_repo(
        ctx,
        name="azlux",
        key_url="https://azlux.fr/repo.gpg",
        repo_line=f"deb [signed-by={{keyring}}] http://packages.azlux.fr/debian/ {suite} main",
    )
    # Prefer azlux's log2ram over any same-named Debian package, whatever its version.
    if (
        write_file(
            ctx,
            LOG2RAM_PIN,
            "# Managed by provision_ankerctl_host.py\n"
            "Package: log2ram\n"
            "Pin: origin packages.azlux.fr\n"
            "Pin-Priority: 1001\n",
        )
        and not ctx.dry_run
    ):
        ctx.note(f"pinned log2ram to azlux ({LOG2RAM_PIN})")
    apt_install(ctx, ["log2ram"], required=False)

    conf = LOG2RAM_CONF
    if conf.exists() and not ctx.dry_run:
        text = conf.read_text()
        # Only the size matters here; leave the rest of the shipped config alone.
        text = re.sub(
            r"^SIZE=.*$", f"SIZE={ctx.log2ram_size}", text, flags=re.MULTILINE
        )
        text = re.sub(r"^ZL2R=.*$", "ZL2R=true", text, flags=re.MULTILINE)
        write_file(ctx, conf, text)
    elif not conf.exists():
        skip("log2ram not installed; nothing to configure")


@task("watchdog", "Enable the BCM2835 hardware watchdog via systemd")
def t_watchdog(ctx: Context) -> None:
    """Reboot the Pi automatically if the kernel stops petting the watchdog.

    RuntimeWatchdogSec makes systemd pet /dev/watchdog; if it cannot, the SoC
    resets the board.  RebootWatchdogSec bounds a hung shutdown.  This is what
    turns an unattended print host from 'went dark until I walked over' into
    'recovered on its own'.
    """
    if not Path("/dev/watchdog").exists():
        warn(
            "/dev/watchdog missing -- ensure 'dtparam=watchdog=on' is set in "
            "/boot/firmware/config.txt, then reboot and re-run this task"
        )

    drop_in = Path("/etc/systemd/system.conf.d/50-watchdog.conf")
    content = """\
# Managed by provision_ankerctl_host.py
[Manager]
RuntimeWatchdogSec=15
RebootWatchdogSec=2min
ShutdownWatchdogSec=2min
"""
    if write_file(ctx, drop_in, content):
        run(ctx, ["systemctl", "daemon-reexec"], check=False)
        ctx.note("hardware watchdog armed (15s runtime timeout)")


@task("sysctl", "Keep a memory reserve for network buffers (sysctl.d)")
def t_sysctl(ctx: Context) -> None:
    """vm.min_free_kbytes: keep 16 MiB free so Wi-Fi and USB buffers never starve on 1 GB.

    Written to /etc/sysctl.d: trixie no longer reads /etc/sysctl.conf.
    """
    content = """\
# Managed by provision_ankerctl_host.py
# Keep a reserve for atomic allocations (Wi-Fi, USB) on a 1 GB board.
vm.min_free_kbytes = 16384
"""
    if not write_file(ctx, SYSCTL_FILE, content):
        return
    if not have_cmd("sysctl"):
        warn(f"sysctl not found; {SYSCTL_FILE} applies at the next boot")
    else:
        try:
            run(ctx, ["sysctl", "-p", str(SYSCTL_FILE)])
        except TaskError as exc:
            warn(f"could not apply it now ({exc}); it applies at the next boot")
    if not ctx.dry_run:
        ctx.note("sysctl: vm.min_free_kbytes = 16384")


@task("cgroup", "Enable the memory cgroup controller on the kernel command line")
def t_cgroup(ctx: Context) -> None:
    """Add cgroup_enable=memory so the unit's MemoryHigh/MemoryMax are enforced.

    Without it the limits are accepted but silently not applied. Takes effect after a reboot.
    The file is left alone when the flag is already there, however it is spaced.
    """
    if not CMDLINE.exists():
        skip(f"{CMDLINE} not found (not a Raspberry Pi OS boot partition)")
        return
    current = CMDLINE.read_text()
    if all(flag in current.split() for flag in CMDLINE_FLAGS):
        skip("memory cgroup controller already enabled on the command line")
        return
    # /boot/firmware is FAT: keep whatever mode the mount presents, never chmod it.
    mode = stat.S_IMODE(CMDLINE.stat().st_mode)
    if (
        write_file(ctx, CMDLINE, with_cmdline_flags(current, CMDLINE_FLAGS), mode=mode)
        and not ctx.dry_run
    ):
        ctx.note(f"{CMDLINE}: added {' '.join(CMDLINE_FLAGS)} (reboot to apply)")


_RFC1918 = tuple(
    ipaddress.IPv4Network(net)
    for net in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")
)
_PRINTER_CONFIG_MAX_BYTES = 1 << 20


class UnsafeConfig(Exception):
    """The service user's config exists but fails a safety or validity check."""


def _read_service_user_file(
    home: Path, parts: tuple[str, ...], uid: int, limit: int
) -> bytes | None:
    """Read ``home/parts...`` as root without trusting anything the service user controls.

    The service user owns every component below its home, so each directory is opened
    relative to its parent with ``O_NOFOLLOW | O_DIRECTORY`` (a symlinked ``.config`` or
    ``ankerctl`` cannot redirect the read), and the file with ``O_NOFOLLOW | O_NONBLOCK``.
    Every component must be owned by root or the service user, the file must be regular, and
    at most ``limit`` bytes are read.  Returns None if the file does not exist; raises
    UnsafeConfig for anything else that fails.
    """
    fds = []
    try:
        try:
            fds.append(
                os.open(home, os.O_RDONLY | os.O_DIRECTORY)
            )  # path from passwd (root's)
            for name in parts[:-1]:
                fds.append(
                    os.open(
                        name,
                        os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW,
                        dir_fd=fds[-1],
                    )
                )
            fds.append(
                os.open(
                    parts[-1],
                    os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK,
                    dir_fd=fds[-1],
                )
            )
        except FileNotFoundError:
            return None
        except OSError as exc:  # ELOOP (symlink), ENOTDIR, EACCES, ...
            raise UnsafeConfig(f"cannot open safely: {exc.strerror}") from exc
        for fd in fds[1:]:
            owner = os.fstat(fd).st_uid
            if owner not in (0, uid):
                raise UnsafeConfig(f"a path component is owned by uid {owner}")
        if not stat.S_ISREG(os.fstat(fds[-1]).st_mode):
            raise UnsafeConfig("not a regular file")
        with os.fdopen(fds[-1], "rb", closefd=False) as fh:
            data = fh.read(limit + 1)
        if len(data) > limit:
            raise UnsafeConfig(f"larger than {limit} bytes")
        return data
    finally:
        for fd in fds:
            os.close(fd)


def printer_lan_ips(ctx: Context) -> list[str]:
    """Return the printers' LAN addresses from ankerctl's config (addresses only, never keys).

    The config is owned by the (less privileged) service user and root acts on it, so only
    RFC 1918 unicast host addresses are accepted, in canonical form; anything else is skipped
    with a warning.  A missing user, file or malformed JSON yields no addresses.
    """
    try:
        pw = pwd.getpwnam(ctx.service_user)
    except KeyError:
        return []  # fresh host: the service user does not exist yet
    parts = (".config", "ankerctl", "default.json")
    config = Path(pw.pw_dir).joinpath(*parts)
    try:
        raw_bytes = _read_service_user_file(
            Path(pw.pw_dir), parts, pw.pw_uid, _PRINTER_CONFIG_MAX_BYTES
        )
        if raw_bytes is None:
            return []  # not configured yet
        data = json.loads(raw_bytes.decode("utf-8"))
    except (UnsafeConfig, UnicodeDecodeError, ValueError) as exc:
        warn(f"ignoring {config}: {exc}; no PPPP firewall rule will be added")
        return []
    printers = data.get("printers") if isinstance(data, dict) else None
    ips: list[str] = []
    for printer in printers if isinstance(printers, list) else []:
        raw = printer.get("ip_addr") if isinstance(printer, dict) else None
        if not raw:
            continue
        if not isinstance(raw, str) or len(raw) > 64:
            warn(f"ignoring a malformed printer address in {config}")
            continue
        try:
            addr = ipaddress.IPv4Address(str(raw).strip())
        except ValueError:
            warn(f"ignoring printer address {raw!r} in {config}: not an IPv4 address")
            continue
        net = next((n for n in _RFC1918 if addr in n), None)
        if net is None or addr in (net.network_address, net.broadcast_address):
            warn(
                f"ignoring printer address {raw!r} in {config}: not a private (RFC 1918) host"
            )
            continue
        if str(addr) not in ips:
            ips.append(str(addr))
    return ips


def stale_pppp_rules(
    added: str, keep: list[str], low: int, high: int
) -> list[list[str]]:
    """Rules this task created earlier that no longer match the current printers or range.

    ``added`` is the output of ``ufw show added``.  Only rules carrying this task's comments
    ("ankerctl pppp <ip>", "not tailscaled from <ip>") are considered, so nothing else is
    touched.  Returns the ufw arguments (without "ufw" and the comment) for ``ufw delete``.
    """
    stale = []
    for line in added.splitlines():
        line = line.strip()
        m = re.search(
            r"\scomment '(ankerctl pppp|not tailscaled from) ([0-9.]+)'$", line
        )
        if not m or not line.startswith("ufw "):
            continue
        args = shlex.split(line[len("ufw ") : m.start()])
        ranges = {args[i + 1] for i, a in enumerate(args[:-1]) if a == "port"}
        # An allow rule is current only if its sole port is the whole ephemeral range: rules
        # from before 2026-12 also named the printer's source port 32108 and must be replaced.
        current = m.group(2) in keep and (
            m.group(1) != "ankerctl pppp" or ranges == {f"{low}:{high}"}
        )
        if not current:
            stale.append(args)
    # Delete allow rules before deny rules: never leave an allow without its deny.
    return sorted(stale, key=lambda a: a[0] != "allow")


def ufw_active(ctx: Context) -> bool:
    """True if ``ufw status`` reports the firewall active.

    False in a dry run or when ufw cannot be queried, so callers keep warning rather than guess.
    """
    out = run(ctx, ["ufw", "status"], capture=True, check=False)
    return any(line.strip().lower() == "status: active" for line in out.splitlines())


def ephemeral_port_range() -> tuple[int, int]:
    """Return the kernel's local (ephemeral) UDP port range, the default if unreadable."""
    try:
        low, high = (
            int(v)
            for v in Path("/proc/sys/net/ipv4/ip_local_port_range").read_text().split()
        )
    except (OSError, ValueError):
        return 32768, 60999
    return low, high


def _drop_in_has_password_fallback(text: str) -> bool:
    """True if an sshd drop-in turns password logins on (an uncommented directive)."""
    for line in text.splitlines():
        words = line.split("#", 1)[0].split()
        if len(words) >= 2 and words[0].lower() == "passwordauthentication":
            return words[1].lower() == "yes"
    return False


@task(
    "ssh",
    "SSH: no root login, no X11 (password logins only with --ssh-password-fallback)",
)
def t_ssh(ctx: Context) -> None:
    """Narrow sshd without risking a lockout.

    Root login and X11 forwarding go. Password authentication is left to the operator (or
    Imager's cloud-init choice) unless --ssh-password-fallback asks for it: then it is enabled
    explicitly, overriding a key-only choice (cloud-init's drop-in sorts after this one, and
    sshd keeps the first value it reads). That is a deliberate trade: a fallback login when no
    key is at hand, against password guessing from wherever port 22 is reachable. Without
    either flag, the choice an earlier run wrote into the drop-in is kept, so a plain run
    never removes the fallback; --no-ssh-password-fallback removes it. The drop-in is checked with `sshd -t` before sshd is
    reloaded; if that fails for any reason the previous state is restored.
    """
    if not have_cmd("sshd") or not SSHD_DROP_IN.parent.parent.is_dir():
        skip("openssh-server not installed")
        return
    previous = SSHD_DROP_IN.read_text() if SSHD_DROP_IN.is_file() else None
    fallback = ctx.ssh_password_fallback
    if fallback is None:
        # Neither flag given: keep what an earlier run chose, so a plain run (one without the
        # rebuild runbook's flags) never silently takes the owner's fallback login away.
        fallback = previous is not None and _drop_in_has_password_fallback(previous)
        if fallback:
            info(
                "ssh: keeping the existing password fallback "
                "(--no-ssh-password-fallback turns it off)"
            )
    content = (
        "# Managed by provision_ankerctl_host.py\n"
        "# Read before cloud-init's 50-cloud-init.conf; sshd keeps the first value it reads.\n"
    )
    if fallback:
        content += (
            "# --ssh-password-fallback: password logins on purpose, as a fallback when no SSH\n"
            "# key is at hand.\n"
            "PasswordAuthentication yes\n"
        )
    content += "PermitRootLogin no\nX11Forwarding no\n"
    if not write_file(ctx, SSHD_DROP_IN, content) or ctx.dry_run:
        return
    try:
        run(ctx, ["sshd", "-t"])
    except BaseException:
        if previous is None:
            SSHD_DROP_IN.unlink(missing_ok=True)
        else:
            SSHD_DROP_IN.write_text(previous)
        raise
    if _unit_active(ctx, "ssh"):
        run(ctx, ["systemctl", "reload", "ssh"])
    login_mode = "with a password fallback" if fallback else "as configured"
    ctx.note(
        f"sshd: root login and X11 forwarding off, logins {login_mode} ({SSHD_DROP_IN})"
    )


@task("wifi-powersave", "Keep Wi-Fi power saving off (NetworkManager)")
def t_wifi_powersave(ctx: Context) -> None:
    """Power saving on the Pi 3B's Wi-Fi drops and delays packets (PPPP, MQTT, SSH).

    NetworkManager re-reads its configuration (`nmcli general reload conf`, which keeps every
    connection up); the setting then applies when the Wi-Fi connection is next activated, at
    the latest on the next boot. The task never reconnects, so a remote session is not cut.
    """
    if not NM_POWERSAVE_CONF.parent.is_dir():
        skip(f"{NM_POWERSAVE_CONF.parent} not found (NetworkManager not installed)")
        return
    content = """\
# Managed by provision_ankerctl_host.py
# 2 = disable Wi-Fi power saving for every connection.
[connection]
wifi.powersave = 2
"""
    if not write_file(ctx, NM_POWERSAVE_CONF, content) or ctx.dry_run:
        return
    if have_cmd("nmcli"):
        run(ctx, ["nmcli", "general", "reload", "conf"], check=False)
    ctx.note(
        "Wi-Fi power saving off from the next Wi-Fi activation (reboot to apply now)"
    )


@task("firewall", "Allow SSH, HTTPS, and PPPP replies from the printers under ufw")
def t_firewall(ctx: Context) -> None:
    """Configure ufw so PPPP replies are not silently dropped.

    Since ankerctl 1.11.2 (upstream Django1982 PR #110) every PPPP session and discovery probe
    uses its own OS-assigned local UDP port, so a rule for destination port 32108 no longer
    matches anything.  The printer does not answer only from its UDP/32108: on the reference
    Pi its session replies came from other, changing source ports (10583, 11838, 13868,
    15744), which connection tracking does not match and a source-port rule dropped, so the
    camera never connected.  Allow UDP from each printer's address, any source port, to the
    kernel's ephemeral range only.

    The rule names the printer's address, so the printer needs a fixed address (a DHCP
    reservation on the router): if it moves, its replies are dropped again, and ankerctl's LAN
    search cannot find it to update the saved address.

    Enabling ufw is deliberately opt-in: turning it on over SSH without an
    allow rule for 22 is the classic way to lock yourself out of a headless box.
    """
    if not have_cmd("ufw") and not ctx.dry_run:
        apt_install(ctx, ["ufw"], required=False)
        if not have_cmd("ufw"):
            skip("ufw unavailable; skipping firewall configuration")
            return

    run(ctx, ["ufw", "allow", "in", "22/tcp", "comment", "ssh"], check=False)
    run(ctx, ["ufw", "allow", "in", "443/tcp", "comment", "caddy https"], check=False)

    port = str(PPPP_LAN_PORT)
    # Rules from earlier versions: the pre-1.11.2 destination-port rule matches nothing now,
    # and an "any host, source port 32108" rule is spoofable. Remove both if present.
    run(
        ctx,
        ["ufw", "delete", "allow", "in", "proto", "udp", "to", "any", "port", port],
        check=False,
    )
    run(
        ctx,
        ["ufw", "delete", "allow", "in", "proto", "udp", "from", "any", "port", port],
        check=False,
    )

    ips = printer_lan_ips(ctx)
    low, high = ephemeral_port_range()
    # Prune this task's own earlier rules for printers that moved (DHCP) or were removed, or
    # for a changed port range: a device later given an old address must not inherit access.
    added = run(ctx, ["ufw", "show", "added"], capture=True, check=False)
    # These rules were just listed, so they exist: a failed delete is a real error. Fail closed,
    # so a deny is never removed after its allow failed to go.
    for rule in stale_pppp_rules(added, ips, low, high):
        run(ctx, ["ufw", "delete", *rule], check=True)
    if not ips:
        warn(
            "no printer address in ankerctl's config yet, so no PPPP rule was added; "
            "re-run this task after `ankerctl config` (discovery replies are dropped until then)"
        )
    # Only the kernel's ephemeral range, where ankerctl's per-session PPPP sockets live. Other
    # UDP sockets can sit in that range too: tailscaled's fixed 41641 is denied explicitly ahead
    # of the allow; randomly bound system sockets cannot be pinned, which is why ankerctl should
    # bind PPPP to a dedicated range (T-02.5-10) that this rule can then name exactly.
    for ip in ips:
        if low <= TAILSCALED_UDP_PORT <= high:
            run(
                ctx,
                [
                    "ufw",
                    "insert",
                    "1",
                    "deny",
                    "in",
                    "proto",
                    "udp",
                    "from",
                    ip,
                    "to",
                    "any",
                    "port",
                    str(TAILSCALED_UDP_PORT),
                    "comment",
                    f"not tailscaled from {ip}",
                ],
                check=True,  # fail closed: never allow without the deny
            )
        run(
            ctx,
            [
                "ufw",
                "allow",
                "in",
                "proto",
                "udp",
                "from",
                ip,
                "to",
                "any",
                "port",
                f"{low}:{high}",
                "comment",
                f"ankerctl pppp {ip}",
            ],
            check=True,
        )
    if ips:
        warn(
            f"the PPPP rule names {', '.join(ips)}: reserve that address for the printer on "
            "the router (DHCP reservation). If the printer's address changes, the camera stops "
            "connecting until ankerctl's saved address is updated and this task is re-run"
        )
    ctx.note(
        "ufw rules added for 22/tcp, 443/tcp"
        + (f", UDP from {', '.join(ips)} to {low}:{high}" if ips else "; no PPPP rule")
    )

    if ctx.enable_firewall:
        if confirm(ctx, "Enable ufw now? (SSH on 22/tcp is already allowed)"):
            run(ctx, ["ufw", "--force", "enable"], check=False)
    elif ufw_active(ctx):
        ok("ufw is already active: the rules are in force")
    else:
        warn("rules staged but ufw not enabled -- pass --enable-firewall to activate")


@task("tailscale", "Install Tailscale for remote access without port-forwarding")
def t_tailscale(ctx: Context) -> None:
    """Add the Tailscale repo and install the daemon.

    Skipped unless --install-tailscale is given, since it is a genuine choice
    rather than a default.  `tailscale up` is left to you: it is interactive and
    ties the node to your tailnet.
    """
    if not ctx.install_tailscale:
        skip("tailscale not requested (--install-tailscale)")
        return

    try:
        distro, codename = tailscale_repo(os_release())
    except TaskError as exc:
        if not ctx.dry_run:
            raise
        warn(f"{exc}; previewing with placeholders")
        distro, codename = "<distribution>", "<release>"
    add_apt_repo(
        ctx,
        name="tailscale",
        key_url=f"https://pkgs.tailscale.com/stable/{distro}/{codename}.noarmor.gpg",
        repo_line=(
            "deb [signed-by={keyring}] "
            f"https://pkgs.tailscale.com/stable/{distro} {codename} main"
        ),
        dearmor=False,  # .noarmor.gpg is already binary
    )
    apt_install(ctx, ["tailscale"])
    systemd_enable(ctx, "tailscaled")
    warn("run 'sudo tailscale up' to join your tailnet (interactive)")


@task("tailscale-cert", "Let Caddy fetch the *.ts.net certificate from tailscaled")
def t_tailscale_cert(ctx: Context) -> None:
    """Set TS_PERMIT_CERT_UID=caddy so Caddy can obtain the tailnet HTTPS certificate.

    Runs whenever tailscaled is installed (with or without --install-tailscale): without the
    setting, Caddy's TLS for <host>.<tailnet>.ts.net fails on a freshly built card. The line
    is written exactly once (the reference Pi had it twice) and the file keeps its mode.
    tailscaled is restarted, then Caddy reloaded so it retries the certificate at once.
    Restarting tailscaled ends a Tailscale SSH session: run this over the LAN or the console.
    """
    if not TAILSCALED_DEFAULTS.is_file():
        skip(f"{TAILSCALED_DEFAULTS} not found (tailscale not installed)")
        return
    current = TAILSCALED_DEFAULTS.read_text()
    wanted = with_env_line(current, "TS_PERMIT_CERT_UID", "caddy")
    if wanted == current:
        skip("tailscaled already lets caddy fetch certificates")
        return
    mode = stat.S_IMODE(TAILSCALED_DEFAULTS.stat().st_mode)
    if not write_file(ctx, TAILSCALED_DEFAULTS, wanted, mode=mode) or ctx.dry_run:
        return
    if have_cmd("systemctl"):
        warn("restarting tailscaled: Tailscale connections pause for a few seconds")
        run(ctx, ["systemctl", "try-restart", "tailscaled"])
        run(ctx, ["systemctl", "try-reload-or-restart", "caddy"])
    ctx.note("tailscaled: TS_PERMIT_CERT_UID=caddy")


@task("backup", "Install a nightly backup of ~/.config/ankerctl")
def t_backup(ctx: Context) -> None:
    """Install a backup helper plus a systemd timer.

    What gets backed up matters more than the mechanism: ~/.config/ankerctl
    holds default.json (account, printer DUIDs, PPPP and MQTT keys), the API
    key, and history.db.  The user_id inside it functions as your MQTT password,
    which is why the archive is written 0600 and why the config directory itself
    is mode 0700.
    """
    if ctx.backup_dir is None:
        skip("no --backup-dir given; skipping backup installation")
        return

    home = Path(pwd.getpwnam(ctx.service_user).pw_dir)
    source = home / ".config" / "ankerctl"

    helper = f'''#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
ankerctl-backup.py -- snapshot the ankerctl configuration directory.

Creates a timestamped, mode-0600 tar.gz of {source} in
{ctx.backup_dir}, then prunes archives older than the retention window.

The source contains credentials (the account user_id doubles as the MQTT
password), so the destination should be a private share, not a public one.
Invoked by ankerctl-backup.timer; safe to run by hand at any time.
"""

import os
import sys
import tarfile
import time
from pathlib import Path

SOURCE = Path("{source}")
DEST = Path("{ctx.backup_dir}")
RETAIN_DAYS = 30


def main() -> int:
    if not SOURCE.is_dir():
        print(f"source {{SOURCE}} missing", file=sys.stderr)
        return 1
    if not DEST.is_dir():
        # A missing destination usually means an unmounted NAS share. Failing
        # loudly beats silently filling the SD card with 'backups'.
        print(f"destination {{DEST}} not mounted", file=sys.stderr)
        return 1

    stamp = time.strftime("%Y%m%d-%H%M%S")
    archive = DEST / f"ankerctl-config-{{stamp}}.tar.gz"

    # Exclude the capture directory: timelapse videos are large, replaceable,
    # and may already live on the NAS.
    def _filter(info: tarfile.TarInfo):
        return None if "/captures/" in info.name else info

    # Created 0600 from the first byte (never world-readable, even briefly); O_EXCL refuses
    # to write through an existing file or symlink. The archive is NOT encrypted.
    fd = os.open(archive, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as raw, tarfile.open(fileobj=raw, mode="w:gz") as tar:
        tar.add(SOURCE, arcname="ankerctl", filter=_filter)
    print(f"wrote {{archive}}")

    cutoff = time.time() - RETAIN_DAYS * 86400
    for old in DEST.glob("ankerctl-config-*.tar.gz"):
        if old.stat().st_mtime < cutoff:
            old.unlink()
            print(f"pruned {{old.name}}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
'''
    write_file(ctx, BACKUP_SCRIPT, helper, mode=0o750)

    service = f"""\
[Unit]
Description=Back up the ankerctl configuration directory
After=network-online.target

[Service]
Type=oneshot
User={ctx.service_user}
ExecStart=/usr/bin/python3 {BACKUP_SCRIPT}
"""
    timer = """\
[Unit]
Description=Nightly ankerctl configuration backup

[Timer]
OnCalendar=daily
RandomizedDelaySec=30m
Persistent=true

[Install]
WantedBy=timers.target
"""
    write_file(ctx, BACKUP_SERVICE, service)
    if write_file(ctx, BACKUP_TIMER, timer):
        systemd_reload(ctx)
        systemd_enable(ctx, "ankerctl-backup.timer")

    # Tighten the source directory itself; ankerctl creates it 0700 but a
    # restored or hand-copied config may not be.
    if not ctx.dry_run and source.exists():
        source.chmod(0o700)


@task("verify", "Re-check service health and print next steps", needs_root=False)
def t_verify(ctx: Context) -> None:
    """Report what is running and what still needs a human decision."""
    for unit in ("ankerctl.service", "caddy.service", "ankerctl-backup.timer"):
        if not have_cmd("systemctl"):
            warn(f"{unit}: unknown (systemctl not found)")
            continue
        state = (
            subprocess.run(
                ["systemctl", "is-active", unit],
                check=False,
                text=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
            ).stdout.strip()
            or "unknown"
        )
        marker = ok if state == "active" else warn
        marker(f"{unit}: {state}")

    print()
    info("Remaining manual steps:")
    print(f"""\
  1. Discover the printer's LAN address if config show has no 'ip:' field.
     This fork persists the result automatically -- there is no --store flag:
         cd {ctx.ankerctl_dir} && .venv/bin/python ankerctl.py pppp lan-search
         .venv/bin/python ankerctl.py config show
     Look for "[saved to default.json]" in the output. PPPPService reads the
     stored ip_addr at startup and refuses to start without it. Note that a
     grey/secondary PPPP badge means "dormant" (nothing has requested video,
     timelapse or an upload yet), not "failed".

  2. Trust Caddy's local CA on the machines you browse from:
         /var/lib/caddy/.local/share/caddy/pki/authorities/local/root.crt

  3. Point your slicer at https://{ctx.hostname}/ as an OctoPrint host and paste
     ANKERCTL_API_KEY from {ENV_FILE} into its API Key field.

  4. If Home Assistant integration is wanted, set HA_MQTT_ENABLED=true and the
     HA_MQTT_* variables in {ENV_FILE}, then restart ankerctl.""")


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------


CADDYFILE = Path("/etc/caddy/Caddyfile")
DEFAULT_HOSTNAME = "printer.lan"


#: Caddy's internal CA root, and the world-readable copy clients import for the LAN site.
LOCAL_CA_ROOT = Path("/var/lib/caddy/.local/share/caddy/pki/authorities/local/root.crt")
LOCAL_CA_ROOT_COPY = Path("/etc/caddy/local-ca-root.crt")

#: RFC 1918 and IPv6 unique-local ranges. (ipaddress's is_private also counts documentation and
#: other special ranges, which are not LANs.)
_LAN_RANGES = tuple(
    ipaddress.ip_network(n)
    for n in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "fc00::/7")
)

_LAN_NAME = re.compile(
    r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)*"
)


def validate_lan_site(addresses, cidr) -> tuple[tuple[str, ...], str]:
    """Check the LAN site's addresses and network; return them normalised.

    The network must lie inside an RFC 1918 or IPv6 ULA range, so the site can never be opened to the
    internet; IP addresses must lie inside it; names must be plain DNS labels, so nothing can
    smuggle Caddyfile syntax into the rendered file. Raises ValueError otherwise.
    """
    try:
        network = ipaddress.ip_network(str(cidr), strict=False)
    except ValueError as exc:
        raise ValueError(f"--lan-cidr {cidr!r} is not a network") from exc
    if not any(
        network.version == lan.version and network.subnet_of(lan) for lan in _LAN_RANGES
    ):
        raise ValueError(f"--lan-cidr {network} is not inside a private LAN range")
    result = []
    for raw in addresses:
        value = str(raw).strip().lower()
        try:
            ip = ipaddress.ip_address(value)
        except ValueError:
            if not _LAN_NAME.fullmatch(value):
                raise ValueError(
                    f"--lan-site {raw!r} is neither an IP address nor a host name"
                )
        else:
            if ip not in network:
                raise ValueError(f"--lan-site {ip} is outside --lan-cidr {network}")
        result.append(value)
    if not result:
        raise ValueError("--lan-site needs at least one address or name")
    return tuple(result), str(network)


#: This Pi's own LAN CA and the certificate it issues for the LAN site (lan_ca == "pi").
LAN_TLS_DIR = Path("/etc/caddy/lan-tls")
LAN_CA_PUBLIC = Path("/etc/caddy/lan-ca.crt")
LAN_LEAF_DAYS = 397  # within every client's limit for a server certificate
LAN_CA_DAYS = 3650
LAN_RENEW_SECONDS = 30 * 86400

_PAIRING_MARKER = re.compile(r"^# octoprint-pairing: on$", re.MULTILINE)
_LAN_MARKER = re.compile(
    r"^# lan-site: (\S+) from (\S+)(?: auth=(basic|ankerctl))?(?: ca=(caddy|pi))?$",
    re.MULTILINE,
)


def _lan_names(addresses) -> list[str]:
    """subjectAltName / nameConstraints entries for the LAN addresses."""
    names = []
    for value in addresses:
        try:
            ip = ipaddress.ip_address(value)
        except ValueError:
            names.append(f"DNS:{value}")
        else:
            names.append(f"IP:{ip}")
    return names


def lan_ca_config(addresses) -> str:
    """openssl config for the LAN CA: a CA that may sign only for the LAN site's own names.

    nameConstraints (critical) permits exactly these IP addresses (/32 or /128) and DNS names
    (and their subdomains), so the CA cannot vouch for any other site even if its key leaked;
    pathlen 0 forbids intermediates.
    """
    permitted = []
    has_ip = has_dns = False
    for value in addresses:
        try:
            ip = ipaddress.ip_address(value)
        except ValueError:
            permitted.append(f"permitted;DNS:{value}")
            has_dns = True
        else:
            mask = "255.255.255.255" if ip.version == 4 else "ffff:" * 7 + "ffff"
            permitted.append(f"permitted;IP:{ip}/{mask}")
            has_ip = True
    # A name type with no permitted subtree is unconstrained, so every type the LAN site does
    # not use is closed explicitly: an IP-only CA must not sign bank.example, and a name-only
    # CA must not sign 8.8.8.8. ".invalid" is reserved and never resolves (RFC 6761).
    if not has_ip:
        permitted += ["excluded;IP:0.0.0.0/0.0.0.0", "excluded;IP:::/::"]
    if not has_dns:
        permitted.append("permitted;DNS:invalid")
    permitted += ["permitted;email:invalid", "permitted;URI:invalid"]
    return f"""\
[req]
distinguished_name = dn
prompt = no
[dn]
CN = ankerctl LAN CA
[v3_ca]
basicConstraints = critical, CA:TRUE, pathlen:0
keyUsage = critical, keyCertSign, cRLSign
subjectKeyIdentifier = hash
nameConstraints = critical, {", ".join(permitted)}
"""


def lan_leaf_config(addresses) -> str:
    """openssl extensions for the LAN site's server certificate."""
    return f"""\
[v3_leaf]
basicConstraints = critical, CA:FALSE
keyUsage = critical, digitalSignature
extendedKeyUsage = serverAuth
subjectAltName = {", ".join(_lan_names(addresses))}
authorityKeyIdentifier = keyid
subjectKeyIdentifier = hash
"""


def ensure_lan_tls(ctx: Context, addresses, tls_dir: Path = LAN_TLS_DIR) -> bool:
    """Create or renew the LAN CA and its server certificate; True if anything changed.

    The CA is regenerated only when the LAN names change (clients must then import it again);
    the server certificate is reissued when missing, within 30 days of expiry, or for new names.
    ca.key stays root-only; leaf.key is readable by the caddy group so Caddy can serve it.
    """
    names = ",".join(addresses)
    if ctx.dry_run:
        info(
            f"would create or renew the LAN CA and certificate in {tls_dir} for {names}"
        )
        return False
    if not have_cmd("openssl"):
        apt_install(ctx, ["openssl"])
    tls_dir.mkdir(mode=0o750, parents=True, exist_ok=True)
    os.chmod(tls_dir, 0o750)  # mkdir's mode is masked by the umask (0077 left it 0700)
    ca_key, ca_crt = tls_dir / "ca.key", tls_dir / "ca.crt"
    leaf_key, leaf_crt = tls_dir / "leaf.key", tls_dir / "leaf.crt"
    names_file = tls_dir / "names"
    old_names = names_file.read_text().strip() if names_file.is_file() else None
    changed = False
    with tempfile.TemporaryDirectory() as tmp:
        cfg = Path(tmp) / "ca.cnf"
        ext = Path(tmp) / "leaf.cnf"
        csr = Path(tmp) / "leaf.csr"
        cfg.write_text(lan_ca_config(addresses))
        ext.write_text(lan_leaf_config(addresses))
        if old_names != names or not (ca_key.is_file() and ca_crt.is_file()):
            if old_names is not None and old_names != names:
                warn(
                    "the LAN names changed: a new LAN CA is created; import it again on clients"
                )
            run(
                ctx,
                [
                    "openssl",
                    "genpkey",
                    "-algorithm",
                    "EC",
                    "-pkeyopt",
                    "ec_paramgen_curve:P-256",
                    "-out",
                    str(ca_key),
                ],
                capture=True,
            )
            os.chmod(ca_key, 0o600)
            run(
                ctx,
                [
                    "openssl",
                    "req",
                    "-x509",
                    "-new",
                    "-key",
                    str(ca_key),
                    "-sha256",
                    "-days",
                    str(LAN_CA_DAYS),
                    "-config",
                    str(cfg),
                    "-extensions",
                    "v3_ca",
                    "-out",
                    str(ca_crt),
                ],
                capture=True,
            )
            leaf_crt.unlink(missing_ok=True)
            changed = True
        renew = not leaf_crt.is_file() or not leaf_key.is_file()
        if not renew:
            proc = subprocess.run(
                [
                    "openssl",
                    "x509",
                    "-checkend",
                    str(LAN_RENEW_SECONDS),
                    "-noout",
                    "-in",
                    str(leaf_crt),
                ],
                capture_output=True,
                check=False,
            )
            renew = proc.returncode != 0
        if renew:
            run(
                ctx,
                [
                    "openssl",
                    "genpkey",
                    "-algorithm",
                    "EC",
                    "-pkeyopt",
                    "ec_paramgen_curve:P-256",
                    "-out",
                    str(leaf_key),
                ],
                capture=True,
            )
            run(
                ctx,
                [
                    "openssl",
                    "req",
                    "-new",
                    "-key",
                    str(leaf_key),
                    "-subj",
                    "/O=ankerctl LAN site",
                    "-out",
                    str(csr),
                ],
                capture=True,
            )
            run(
                ctx,
                [
                    "openssl",
                    "x509",
                    "-req",
                    "-in",
                    str(csr),
                    "-CA",
                    str(ca_crt),
                    "-CAkey",
                    str(ca_key),
                    "-set_serial",
                    "0x" + secrets.token_hex(16),
                    "-sha256",
                    "-days",
                    str(LAN_LEAF_DAYS),
                    "-extfile",
                    str(ext),
                    "-extensions",
                    "v3_leaf",
                    "-out",
                    str(leaf_crt),
                ],
                capture=True,
            )
            changed = True
            # Cleared only after Caddy reloads successfully, so a failed reload is retried.
            (tls_dir / "reload-pending").touch()
    names_file.write_text(names + "\n")
    os.chmod(leaf_key, 0o640)
    if os.geteuid() == 0:
        caddy_gid = grp.getgrnam("caddy").gr_gid
        os.chown(tls_dir, 0, caddy_gid)
        os.chown(leaf_key, 0, caddy_gid)
        os.chown(ca_key, 0, 0)
    for path in (leaf_crt, ca_crt, names_file):
        os.chmod(path, 0o644)
    if tls_dir == LAN_TLS_DIR:
        write_file(
            ctx, LAN_CA_PUBLIC, ca_crt.read_text(), mode=0o644, owner="root:root"
        )
    if changed:
        ctx.note(f"LAN certificate issued by the name-constrained LAN CA in {tls_dir}")
    return changed


#: The automatic renewal of the LAN certificate: a root-owned copy of this script (never the
#: operator's copy in a home directory, which root must not execute) and a weekly timer.
LAN_RENEW_SCRIPT = Path("/usr/local/lib/ankerctl-provision/provision_ankerctl_host.py")
LAN_RENEW_SERVICE = Path("/etc/systemd/system/ankerctl-lan-cert.service")
LAN_RENEW_TIMER = Path("/etc/systemd/system/ankerctl-lan-cert.timer")


def install_lan_renewal(ctx: Context) -> None:
    """Install a weekly timer that renews the LAN certificate within 30 days of expiry."""
    write_file(
        ctx, LAN_RENEW_SCRIPT, Path(__file__).read_text(), mode=0o755, owner="root:root"
    )
    service = f"""\
[Unit]
Description=Renew the ankerctl LAN site certificate (name-constrained LAN CA)
After=caddy.service

[Service]
Type=oneshot
ExecStart=/usr/bin/python3 {LAN_RENEW_SCRIPT} --yes --renew-lan-cert
NoNewPrivileges=yes
PrivateTmp=yes
ProtectHome=yes
ProtectSystem=strict
ReadWritePaths=/etc/caddy
"""
    timer = """\
[Unit]
Description=Weekly check of the ankerctl LAN site certificate

[Timer]
OnCalendar=weekly
RandomizedDelaySec=6h
Persistent=true

[Install]
WantedBy=timers.target
"""
    changed = write_file(ctx, LAN_RENEW_SERVICE, service)
    changed = write_file(ctx, LAN_RENEW_TIMER, timer) or changed
    if changed:
        systemd_reload(ctx)
        systemd_enable(ctx, LAN_RENEW_TIMER.name)


def remove_lan_renewal(ctx: Context) -> None:
    """Remove the renewal timer when the LAN site no longer uses the Pi's own CA."""
    if not (LAN_RENEW_TIMER.exists() or LAN_RENEW_SERVICE.exists()):
        return
    run(ctx, ["systemctl", "disable", "--now", LAN_RENEW_TIMER.name], check=False)
    if not ctx.dry_run:
        for path in (LAN_RENEW_TIMER, LAN_RENEW_SERVICE):
            path.unlink(missing_ok=True)
        # The local broker's renewal timer runs the same root-owned copy.
        if not BROKER_RENEW_TIMER.exists():
            LAN_RENEW_SCRIPT.unlink(missing_ok=True)
    systemd_reload(ctx)
    ctx.note("removed the LAN certificate renewal timer")


def renew_lan_cert(ctx: Context) -> int:
    """--renew-lan-cert: reissue the LAN certificate if due and reload Caddy (the timer's job)."""
    addresses, _cidr = default_lan_site(CADDYFILE)
    _, ca = default_lan_options(CADDYFILE)
    if not addresses or ca != "pi":
        info("no LAN site using the Pi's own CA: nothing to renew")
        return 0
    try:
        changed = ensure_lan_tls(ctx, addresses)
    except TaskError as exc:
        err(str(exc))
        return 1
    return reload_caddy_for_lan_cert(ctx, renewed=changed)


def reload_caddy_for_lan_cert(ctx: Context, *, renewed: bool) -> int:
    """Reload Caddy while a newly issued LAN certificate is pending; 1 if the reload failed.

    The pending marker survives a failed reload, so the next timer run retries even though
    nothing new is issued then; the failure also fails the unit (visible in systemctl --failed).
    """
    pending = LAN_TLS_DIR / "reload-pending"
    if not (renewed or pending.exists()):
        info("LAN certificate still valid for more than 30 days")
        return 0
    try:
        run(ctx, ["systemctl", "reload", "caddy"], check=True)
    except TaskError as exc:
        err(f"Caddy did not reload, so it still serves the old LAN certificate: {exc}")
        return 1
    if not ctx.dry_run:
        pending.unlink(missing_ok=True)
    ok("LAN certificate in use; Caddy reloaded")
    return 0


def default_lan_options(caddyfile: Path) -> tuple[str | None, str | None]:
    """The LAN site's recorded auth and CA choices (None when not recorded)."""
    try:
        m = _LAN_MARKER.search(caddyfile.read_text())
    except (FileNotFoundError, PermissionError, UnicodeDecodeError):
        return None, None
    return (m.group(3), m.group(4)) if m else (None, None)


def default_octoprint_pairing(caddyfile: Path) -> bool:
    """Whether the managed Caddyfile records --octoprint-pairing (False when unreadable)."""
    try:
        return _PAIRING_MARKER.search(caddyfile.read_text()) is not None
    except (FileNotFoundError, PermissionError, UnicodeDecodeError):
        return False


def default_lan_site(caddyfile: Path) -> tuple[tuple[str, ...], str | None]:
    """The LAN site the managed Caddyfile records, so a re-run without --lan-site keeps it."""
    try:
        text = caddyfile.read_text()
    except (FileNotFoundError, PermissionError, UnicodeDecodeError):
        return (), None
    m = _LAN_MARKER.search(text)
    if not m:
        return (), None
    try:
        return validate_lan_site(m.group(1).split(","), m.group(2))
    except ValueError:
        return (), None


_PEM_CERT = re.compile(
    r"-----BEGIN CERTIFICATE-----\n[A-Za-z0-9+/=\n]+?-----END CERTIFICATE-----\n"
)


def read_ca_root(path: Path, limit: int = 16384) -> str:
    """Read Caddy's CA root safely: this runs as root on a file in a caddy-writable directory.

    No symlink is followed, the file must be a small regular file, and its whole content must be
    PEM certificates, so a swapped-in link or file (say, to /etc/shadow) is never copied out as
    world-readable. Raises ValueError otherwise.
    """
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError as exc:
        raise ValueError(f"cannot open {path} without following links: {exc}") from exc
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or st.st_size > limit:
            raise ValueError(f"{path} is not a regular file of at most {limit} bytes")
        data = os.read(fd, limit + 1)
    finally:
        os.close(fd)
    try:
        text = data.decode("ascii")
    except UnicodeDecodeError as exc:
        raise ValueError(f"{path} is not a PEM certificate") from exc
    blocks = _PEM_CERT.findall(text)
    if not blocks or "".join(blocks) != text:
        raise ValueError(f"{path} holds something other than PEM certificates")
    for block in blocks:
        ssl.PEM_cert_to_DER_cert(block)  # raises ValueError on a malformed block
    return text


def publish_local_ca_root(ctx: Context) -> None:
    """Copy Caddy's local CA root where LAN clients can fetch it (a public certificate)."""
    if ctx.dry_run:
        info(
            f"would copy {LOCAL_CA_ROOT} to {LOCAL_CA_ROOT_COPY} (0644) for LAN clients"
        )
        return
    # Caddy creates its CA when it first issues an internal certificate, just after the reload.
    for _ in range(20):
        if LOCAL_CA_ROOT.exists() or LOCAL_CA_ROOT.is_symlink():
            break
        time.sleep(0.5)
    else:
        warn(f"{LOCAL_CA_ROOT} not created yet; re-run --only caddy to publish it")
        return
    try:
        root = read_ca_root(LOCAL_CA_ROOT)
    except ValueError as exc:
        warn(f"not publishing Caddy's CA root: {exc}")
        return
    write_file(ctx, LOCAL_CA_ROOT_COPY, root, mode=0o644, owner="root:root")
    ok(
        f"LAN clients: set {LOCAL_CA_ROOT_COPY} as OrcaSlicer's HTTPS CA file (fetch it with: "
        f"scp <pi>:{LOCAL_CA_ROOT_COPY} .); do not add it to an OS trusted root store"
    )


def default_hostname(caddyfile: Path) -> str:
    """The site name the Caddyfile already serves, so a partial re-run keeps it.

    Without this, `--only caddy` without --hostname rewrote the site as printer.lan and took
    HTTPS off the Pi's real name. Caddy ignores indentation, so nesting is tracked by braces:
    the first block opened at the top level that is neither the global options block (`{`)
    nor a snippet (`(name) {`) is the site.
    """
    try:
        text = caddyfile.read_text()
    except (FileNotFoundError, PermissionError, UnicodeDecodeError):
        return DEFAULT_HOSTNAME
    depth = 0
    for raw in text.splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        if depth == 0 and line.endswith("{"):
            name = line[:-1].strip()
            if re.fullmatch(r"[A-Za-z0-9*][A-Za-z0-9.*-]*(?::\d+)?", name):
                return name
        depth = max(0, depth + line.count("{") - line.count("}"))
    return DEFAULT_HOSTNAME


# ---------------------------------------------------------------------------
# Local MQTT broker (opt-in, --local-broker; ADR 0011, phase 8)
# ---------------------------------------------------------------------------
#
# The printer joins an access point on the Pi's otherwise unused wlan0. dnsmasq (bound to that
# interface only) hands it an address and answers Anker's MQTT host names with the Pi's AP
# address, chrony serves it time, and Mosquitto terminates its MQTT/TLS connection on 8789.
# Nothing here runs unless --local-broker is given; --cloud-broker undoes it in one step.

#: Root-only state of the broker setup: AP settings, the AP passphrase, the printer's MQTT
#: credentials and the broker CA key. Recorded so a re-run without flags keeps them.
BROKER_STATE_DIR = Path("/etc/ankerctl-broker")
BROKER_STATE_FILE = BROKER_STATE_DIR / "state.env"
BROKER_CA_KEY = BROKER_STATE_DIR / "ca.key"
#: What Mosquitto (and ankerctl, for the CA) reads.
BROKER_TLS_DIR = Path("/etc/mosquitto/ankerctl")
BROKER_CA_CERT = BROKER_TLS_DIR / "ca.crt"
BROKER_PASSWD = BROKER_TLS_DIR / "passwd"
BROKER_ACL = BROKER_TLS_DIR / "acl"
MOSQUITTO_CONF = Path("/etc/mosquitto/conf.d/ankerctl-local-broker.conf")
MOSQUITTO_DROP_IN = Path("/etc/systemd/system/mosquitto.service.d/ankerctl.conf")
#: The printer-only access point (a NetworkManager keyfile; it holds the passphrase: 0600).
NM_AP_NAME = "ankerctl-printer-ap"
NM_AP_KEYFILE = Path(
    f"/etc/NetworkManager/system-connections/{NM_AP_NAME}.nmconnection"
)
#: dnsmasq from dnsmasq-base under its own unit, so the dnsmasq package's catch-all service
#: (every interface, port 53) is never installed.
#: The config sits where Debian's dnsmasq AppArmor profile allows reads but the dnsmasq
#: package's own service (conf-dir /etc/dnsmasq.d) would never load it.
DNSMASQ_CONF = Path("/etc/dnsmasq.d-available/ankerctl-printer-ap.conf")
DNSMASQ_PID = Path("/run/ankerctl-printer-dnsmasq.pid")
DNSMASQ_LEASES = Path("/var/lib/ankerctl-broker/dnsmasq.leases")
DNSMASQ_UNIT = Path("/etc/systemd/system/ankerctl-printer-dns.service")
CHRONY_DROP_IN = Path("/etc/chrony/conf.d/ankerctl-printer-ap.conf")
BROKER_RENEW_SERVICE = Path("/etc/systemd/system/ankerctl-broker-cert.service")
BROKER_RENEW_TIMER = Path("/etc/systemd/system/ankerctl-broker-cert.timer")
#: ADR 0012: the MQTT redirect (DNAT tcp/8789) and, with internet, the NAT and the forward
#: filter of the AP subnet, in an nftables table of our own that ufw never touches. Loaded by
#: its own oneshot unit (not nftables.service, whose /etc/nftables.conf flushes the whole
#: ruleset, ufw's iptables-nft tables included).
PRINTER_NAT_TABLE = "ankerctl_printer"
PRINTER_NAT_RULES = BROKER_STATE_DIR / "printer-nat.nft"
PRINTER_NAT_UNIT = Path("/etc/systemd/system/ankerctl-printer-nat.service")
#: IPv4 forwarding for the AP's internet; this task's own drop-in, never the sysctl task's file.
FORWARD_SYSCTL_FILE = Path("/etc/sysctl.d/91-ankerctl-printer-ap.conf")
#: Where else forwarding may be switched on (a Tailscale subnet router or exit node, ufw's own
#: sysctl file): --cloud-broker then leaves it on.
SYSCTL_DIRS = (
    Path("/etc/sysctl.d"),
    Path("/run/sysctl.d"),
    Path("/usr/local/lib/sysctl.d"),
    Path("/usr/lib/sysctl.d"),
    Path("/lib/sysctl.d"),
)
SYSCTL_FILES = (Path("/etc/sysctl.conf"), Path("/etc/ufw/sysctl.conf"))
#: Where the AP's DNS forwarding finds the Pi's own resolvers (systemd-resolved keeps the real
#: list in the second file when the first holds only its loopback stub).
RESOLV_CONFS = (
    Path("/etc/resolv.conf"),
    Path("/run/systemd/resolve/resolv.conf"),
    # NetworkManager keeps the real servers here when Tailscale owns /etc/resolv.conf
    Path("/run/NetworkManager/resolv.conf"),
)
#: Tailscale's MagicDNS resolver: not an upstream for the printer (tailnet names, and it
#: fails whenever tailscaled is down)
TAILSCALE_RESOLVERS = frozenset(
    {
        ipaddress.ip_address("100.100.100.100"),
        ipaddress.ip_address("fd7a:115c:a1e0::53"),
    }
)
#: Routed AP traffic may reach the internet only: never the home LAN, link-local, the
#: tailnet (CGNAT range) or a special-use range (this network, IETF protocol assignments,
#: benchmarking, multicast, reserved). Denied in ufw ahead of the route allow, and in the
#: nftables table; the uplink's own on-link networks are added at provisioning time.
AP_BLOCKED_RANGES = (
    "10.0.0.0/8",
    "172.16.0.0/12",
    "192.168.0.0/16",
    "100.64.0.0/10",
    "169.254.0.0/16",
    "0.0.0.0/8",
    "192.0.0.0/24",
    "198.18.0.0/15",
    "224.0.0.0/4",
    "240.0.0.0/4",
)
#: At most this many on-link networks of the uplink are denied (a sanity bound).
UPLINK_NETS_MAX = 16
#: Mosquitto 2.x warns (and "future versions will refuse") unless the password and ACL files
#: are owned by the user and group it runs as and are not world readable; no group access
#: either, as no other user needs them.
BROKER_AUTH_FILE_OWNER = "mosquitto:mosquitto"
BROKER_AUTH_FILE_MODE = 0o600

#: Anker's MQTT/TLS port, which the printer firmware dials; the local broker listens on it too.
BROKER_PORT = 8789
#: The names the printer and ankerctl use for Anker's broker (the fork's cli/mqtt.py servertable
#: and offline/setup-certs.sh). dnsmasq answers only these with the Pi's AP address.
ANKER_MQTT_HOSTS = ("make-mqtt.ankermake.com", "make-mqtt-eu.ankermake.com")
#: Time servers the printer was seen asking for (bigminer's capture); answered with the Pi.
PRINTER_NTP_HOSTS = (
    "pool.ntp.org",
    "time.nist.gov",
    "time.google.com",
    "time4.google.com",
    "time.apple.com",
    "time.windows.com",
)
DEFAULT_AP_ADDRESS = (
    "10.207.0.1/24"  # a documentation-free private /24, rarely used by routers
)
DEFAULT_AP_SSID = "ankerctl-printer"
DEFAULT_AP_CHANNEL = 6
BROKER_LEAF_DAYS = 397
BROKER_CA_DAYS = 3650
BROKER_RENEW_SECONDS = 30 * 86400
#: Mosquitto's PBKDF2-SHA512 password hash ($7$<iterations>$<salt>$<hash>). 1000 iterations,
#: as the fork's scripts/mqtt_broker_tool.py writes; Mosquitto 2.0 and 2.1 read the count from
#: each entry. An entry with another count (#36 wrote 101) still verifies and is rewritten
#: once at this count on the next run (passwd_is_current).
MOSQUITTO_PBKDF2_ITERATIONS = 1000
#: Rendered into /etc/ankerctl.env with --local-broker (names to reconcile with the fork's
#: broker setting, T-08.3-01). ankerctl connects over loopback, so the broker certificate also
#: carries localhost/127.0.0.1.
BROKER_ENV_KEYS = (
    "ANKERCTL_MQTT_BROKER",
    "ANKERCTL_MQTT_LOCAL_HOST",
    "ANKERCTL_MQTT_LOCAL_PORT",
    "ANKERCTL_MQTT_LOCAL_CA_CERT",
    "ANKERCTL_MQTT_LOCAL_USERNAME",
    "ANKERCTL_MQTT_LOCAL_PASSWORD_FILE",
)
#: ankerctl's own broker account (the fork's default user name) and its password file, which
#: the service user must read: outside the root-only state directory.
ANKERCTL_BROKER_USER = "ankerctl"
ANKERCTL_BROKER_PASSWORD_FILE = Path("/etc/ankerctl-mqtt.password")

_IFACE_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,14}")
_MAC_RE = re.compile(r"(?:[0-9a-f]{2}:){5}[0-9a-f]{2}")
_PSK_ALPHABET = "abcdefghjkmnpqrstuvwxyzACDEFGHJKLMNPQRSTUVWXYZ23456789"


def validate_ap_address(value: str) -> ipaddress.IPv4Interface:
    """The Pi's address on the printer AP with its prefix, e.g. 10.207.0.1/24 (ValueError)."""
    try:
        iface = ipaddress.IPv4Interface((value or "").strip())
    except ValueError as exc:
        raise ValueError(f"--printer-ap-address: {exc}") from None
    net = iface.network
    if not any(net.subnet_of(n) for n in _RFC1918):
        raise ValueError("--printer-ap-address must be in a private (RFC 1918) network")
    if not 16 <= net.prefixlen <= 28:
        raise ValueError("--printer-ap-address needs a prefix from /16 to /28")
    if iface.ip in (net.network_address, net.broadcast_address):
        raise ValueError("--printer-ap-address must be a host address of its network")
    if net.num_addresses - 2 < 12:
        raise ValueError("--printer-ap-address leaves too few addresses for DHCP")
    return iface


def validate_ssid(value: str) -> str:
    """A printable-ASCII SSID of 1 to 32 bytes (no leading/trailing space)."""
    if not value or len(value) > 32 or value != value.strip():
        raise ValueError("--printer-ap-ssid takes 1 to 32 characters, no outer spaces")
    if not all(" " <= ch <= "~" for ch in value) or set(value) & set("\\;"):
        raise ValueError(
            "--printer-ap-ssid takes printable ASCII only, without backslash or semicolon"
        )
    return value


def glib_keyfile_escape(value: str) -> str:
    """A string value in GLib keyfile syntax (NetworkManager's keyfiles): backslash, a leading
    space and control characters escaped, so the reader returns exactly `value`."""
    out = (
        value.replace("\\", "\\\\")
        .replace("\n", "\\n")
        .replace("\t", "\\t")
        .replace("\r", "\\r")
    )
    return "\\s" + out[1:] if out.startswith(" ") else out


def glib_keyfile_unescape(text: str) -> str:
    """The inverse of glib_keyfile_escape (GLib's g_key_file_parse_value_as_string)."""
    out, i = [], 0
    while i < len(text):
        ch = text[i]
        if ch == "\\" and i + 1 < len(text):
            out.append(
                {"s": " ", "n": "\n", "t": "\t", "r": "\r", "\\": "\\"}.get(
                    text[i + 1], ""
                )
            )
            i += 2
            continue
        out.append(ch)
        i += 1
    return "".join(out)


def validate_psk(value: str) -> str:
    """A WPA2 passphrase: 8 to 63 printable ASCII characters. The message never echoes it."""
    if not 8 <= len(value or "") <= 63 or not all(" " <= ch <= "~" for ch in value):
        raise ValueError("the AP passphrase must be 8 to 63 printable ASCII characters")
    return value


def validate_mac(value: str) -> str:
    mac = (value or "").strip().lower().replace("-", ":")
    if not _MAC_RE.fullmatch(mac):
        raise ValueError("--printer-mac takes a MAC address such as 02:00:00:00:00:01")
    return mac


def validate_channel(value) -> int:
    try:
        channel = int(value)
    except (TypeError, ValueError):
        raise ValueError("--printer-ap-channel takes 1 to 11") from None
    if not 1 <= channel <= 11:
        raise ValueError("--printer-ap-channel takes 1 to 11 (2.4 GHz, all regions)")
    return channel


def validate_iface(value: str) -> str:
    if not _IFACE_RE.fullmatch(value or ""):
        raise ValueError("--printer-ap-interface takes an interface name such as wlan0")
    return value


def validate_mqtt_credentials(text: str) -> tuple[str, str]:
    """`username:password` (one line) for the printer's MQTT login; ValueError otherwise."""
    line = (text or "").strip("\r\n")
    user, sep, password = line.partition(":")
    if not sep or not user or not password or "\n" in line:
        raise ValueError(
            "the printer credentials file takes one line: username:password"
        )
    if len(user) > 128 or len(password) > 256:
        raise ValueError("the printer credentials are too long")
    if any(ch.isspace() or ch in "#:" for ch in user) or not user.isprintable():
        raise ValueError("the printer's MQTT user name has an unsupported character")
    if not password.isprintable():
        raise ValueError("the printer's MQTT password has an unprintable character")
    printer_serial(user)
    return user, password


def validate_uplink_net(value: str) -> str:
    """One IPv4 network in canonical CIDR form, host bits clear, not the default route."""
    try:
        net = ipaddress.IPv4Network(value.strip(), strict=True)
    except ValueError:
        raise ValueError(f"not an IPv4 network: {value.strip()[:40]!r}") from None
    if net.prefixlen == 0:
        raise ValueError("the default route is not an on-link network")
    return str(net)


#: The printer logs in as eufy_fdm_<serial> (sprint 8.1); the serial scopes its topic ACL, so
#: it may hold nothing an ACL line or topic could misread (no '/', '+', '#', spaces).
PRINTER_USER_PREFIX = "eufy_fdm_"
_SERIAL_RE = re.compile(r"[A-Za-z0-9]{4,32}")


def printer_serial(user: str) -> str:
    """The printer serial in its MQTT user name eufy_fdm_<serial> (ValueError otherwise)."""
    serial = user[len(PRINTER_USER_PREFIX) :]
    if not user.startswith(PRINTER_USER_PREFIX) or not _SERIAL_RE.fullmatch(serial):
        raise ValueError(
            f"the printer's MQTT user name must be {PRINTER_USER_PREFIX}<serial> "
            "(4 to 32 letters and digits)"
        )
    return serial


def validate_dns_upstream(value: str) -> tuple[str, ...]:
    """--printer-ap-dns-upstream IP[,IP]: 1 to 4 unicast addresses, not loopback/link-local."""
    out = []
    for part in (value or "").split(","):
        try:
            addr = ipaddress.ip_address(part.strip())
        except ValueError:
            raise ValueError(
                "--printer-ap-dns-upstream takes IP addresses, separated by commas"
            ) from None
        if (
            addr.is_loopback
            or addr.is_unspecified
            or addr.is_multicast
            or addr.is_link_local
        ):
            raise ValueError(
                f"--printer-ap-dns-upstream: {addr} is not a usable upstream resolver"
            )
        if str(addr) not in out:
            out.append(str(addr))
    if not 1 <= len(out) <= 4:
        raise ValueError("--printer-ap-dns-upstream takes 1 to 4 addresses")
    return tuple(out)


def validate_connection_name(value: str) -> str:
    """A NetworkManager connection name as recorded for the wlan0 handover (one state line)."""
    if not value or len(value) > 255 or not value.isprintable():
        raise ValueError("unsupported NetworkManager connection name")
    return value


def generate_psk(length: int = 20) -> str:
    """A passphrase that is easy to type on the printer's screen (no 0/O, 1/l/I)."""
    return "".join(secrets.choice(_PSK_ALPHABET) for _ in range(length))


@dataclass
class BrokerState:
    """The printer AP and broker settings, recorded root-only in BROKER_STATE_FILE."""

    interface: str = "wlan0"
    address: ipaddress.IPv4Interface = field(
        default_factory=lambda: ipaddress.IPv4Interface(DEFAULT_AP_ADDRESS)
    )
    ssid: str = DEFAULT_AP_SSID
    psk: str = ""
    channel: int = DEFAULT_AP_CHANNEL
    printer_mac: str | None = None
    printer_auth: str = (
        "password"  # or "anonymous" (AP listener only; T-08.1-03 fallback)
    )
    printer_user: str | None = None
    printer_password: str | None = None
    #: ADR 0012. The dataclass default is the isolated AP of ADR 0011 (what a state file from
    #: before T-08.2-06 describes); --local-broker resolves to internet on unless told otherwise.
    internet: bool = False
    #: --printer-ap-dns-upstream, if given (else the Pi's own resolvers at render time).
    dns_upstream: tuple[str, ...] = ()
    #: The interface the AP subnet is masqueraded out of (recorded so the undo matches).
    uplink: str | None = None
    #: The uplink's own on-link networks outside AP_BLOCKED_RANGES (a LAN with public
    #: addressing), denied too; captured when provisioning runs (recorded for the undo).
    uplink_nets: tuple[str, ...] = ()
    #: The station connection taken off wlan0 for the AP; --cloud-broker brings it back.
    handover: str | None = None

    @property
    def ap_ip(self) -> str:
        return str(self.address.ip)

    @property
    def network(self) -> ipaddress.IPv4Network:
        return self.address.network

    def dhcp_range(self) -> tuple[str, str]:
        """Ten addresses in from the start of the subnet, at most 40 leases (one printer)."""
        hosts = [h for h in self.network.hosts() if h != self.address.ip]
        first = hosts[min(9, len(hosts) - 2)]
        last = hosts[min(hosts.index(first) + 40, len(hosts) - 1)]
        return str(first), str(last)

    @property
    def printer_ip(self) -> str:
        """The address reserved for the printer (with --printer-mac): the start of the range."""
        return self.dhcp_range()[0]


def render_broker_state(st: BrokerState) -> str:
    lines = [
        "# Managed by provision_ankerctl_host.py (--local-broker). Root only: it holds the",
        "# printer AP passphrase and the printer's MQTT credentials. Never paste it anywhere.",
        f"AP_INTERFACE={st.interface}",
        f"AP_ADDRESS={st.address.with_prefixlen}",
        f"AP_SSID={st.ssid}",
        f"AP_PSK={st.psk}",
        f"AP_CHANNEL={st.channel}",
        f"PRINTER_MAC={st.printer_mac or ''}",
        f"PRINTER_AUTH={st.printer_auth}",
        f"PRINTER_MQTT_USER={st.printer_user or ''}",
        f"PRINTER_MQTT_PASSWORD={st.printer_password or ''}",
        f"AP_INTERNET={'on' if st.internet else 'off'}",
        f"AP_DNS_UPSTREAM={','.join(st.dns_upstream)}",
        f"AP_UPLINK={st.uplink or ''}",
        f"AP_UPLINK_NETS={','.join(st.uplink_nets)}",
        f"AP_HANDOVER_CONNECTION={st.handover or ''}",
    ]
    return "\n".join(lines) + "\n"


def parse_broker_state(text: str) -> dict[str, str]:
    """KEY=value pairs of the state file. The value is everything after the first '='."""
    out: dict[str, str] = {}
    for line in (text or "").splitlines():
        if line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        if re.fullmatch(r"[A-Z_]+", key):
            out[key] = value
    return out


def read_broker_state(path: Path | None = None) -> dict[str, str]:
    """The recorded state ({} when absent). Raises PermissionError for a non-root dry run."""
    try:
        return parse_broker_state((path or BROKER_STATE_FILE).read_text())
    except FileNotFoundError:
        return {}


def resolve_broker_state(
    args: argparse.Namespace, recorded: dict[str, str]
) -> BrokerState:
    """Flags first, then the recorded values, then the defaults (ValueError if invalid).

    The passphrase comes from --printer-ap-psk-file, else the recorded one, else a new random
    one; it is never taken from the command line, where ps and shell history would keep it.
    """

    def pick(flag, key, default):
        value = getattr(args, flag, None)
        if value is not None:
            return value
        return recorded.get(key) or default

    st = BrokerState(
        interface=validate_iface(pick("printer_ap_interface", "AP_INTERFACE", "wlan0")),
        address=validate_ap_address(
            pick("printer_ap_address", "AP_ADDRESS", DEFAULT_AP_ADDRESS)
        ),
        ssid=validate_ssid(pick("printer_ap_ssid", "AP_SSID", DEFAULT_AP_SSID)),
        channel=validate_channel(
            pick("printer_ap_channel", "AP_CHANNEL", DEFAULT_AP_CHANNEL)
        ),
    )
    psk_file = getattr(args, "printer_ap_psk_file", None)
    if psk_file is not None:
        st.psk = validate_psk(Path(psk_file).read_text().strip("\r\n"))
    elif recorded.get("AP_PSK"):
        st.psk = validate_psk(recorded["AP_PSK"])
    else:
        st.psk = generate_psk()
    mac = pick("printer_mac", "PRINTER_MAC", None)
    st.printer_mac = validate_mac(mac) if mac else None
    auth = pick("broker_printer_auth", "PRINTER_AUTH", "password")
    if auth not in ("password", "anonymous"):
        raise ValueError("--broker-printer-auth takes password or anonymous")
    st.printer_auth = auth
    creds_file = getattr(args, "broker_printer_credentials", None)
    if creds_file is not None:
        st.printer_user, st.printer_password = validate_mqtt_credentials(
            Path(creds_file).read_text()
        )
    elif recorded.get("PRINTER_MQTT_USER") and recorded.get("PRINTER_MQTT_PASSWORD"):
        st.printer_user, st.printer_password = validate_mqtt_credentials(
            f"{recorded['PRINTER_MQTT_USER']}:{recorded['PRINTER_MQTT_PASSWORD']}"
        )
    internet = pick("printer_ap_internet", "AP_INTERNET", "on")
    if internet not in ("on", "off"):
        raise ValueError("--printer-ap-internet takes on or off")
    st.internet = internet == "on"
    upstream = pick("printer_ap_dns_upstream", "AP_DNS_UPSTREAM", "")
    if upstream:
        st.dns_upstream = validate_dns_upstream(upstream)
    if getattr(args, "printer_ap_dns_upstream", None) and not st.internet:
        raise ValueError(
            "--printer-ap-dns-upstream needs --printer-ap-internet on (without internet "
            "the AP forwards no names)"
        )
    if recorded.get("AP_UPLINK"):
        st.uplink = validate_iface(recorded["AP_UPLINK"])
    if recorded.get("AP_UPLINK_NETS"):
        st.uplink_nets = tuple(
            validate_uplink_net(net) for net in recorded["AP_UPLINK_NETS"].split(",")
        )
    if recorded.get("AP_HANDOVER_CONNECTION"):
        st.handover = validate_connection_name(recorded["AP_HANDOVER_CONNECTION"])
    return st


def recorded_broker_state(recorded: dict[str, str]) -> BrokerState:
    """The AP as recorded, for undoing it. A state file without AP_INTERNET was written before
    T-08.2-06, for an AP without internet; its rules are rebuilt as they were rendered."""
    return resolve_broker_state(
        argparse.Namespace(), {"AP_INTERNET": "off", **recorded}
    )


def nm_ap_keyfile(st: BrokerState) -> str:
    """The NetworkManager profile of the printer-only access point.

    WPA2-PSK with CCMP only (no TKIP). Manual IPv4 (not 'shared'), so NetworkManager neither
    starts its own dnsmasq nor sets up forwarding and NAT: with --printer-ap-internet on those
    come from the printer-nat task (ADR 0012), restricted to the internet. IPv6 off. Band bg: the Pi 3B radio and the M5 are 2.4 GHz only. PMF stays off
    for compatibility with the printer's Wi-Fi stack (unverified, sprint 8.1).
    """
    profile_uuid = uuid.uuid5(uuid.NAMESPACE_URL, f"ankerctl:{NM_AP_NAME}")
    return f"""\
# Managed by provision_ankerctl_host.py (--local-broker): the printer-only access point.
[connection]
id={NM_AP_NAME}
uuid={profile_uuid}
type=wifi
interface-name={st.interface}
autoconnect=true
autoconnect-priority=100

[wifi]
mode=ap
ssid={st.ssid}
band=bg
channel={st.channel}

[wifi-security]
key-mgmt=wpa-psk
proto=rsn
pairwise=ccmp
group=ccmp
pmf=1
psk={glib_keyfile_escape(st.psk)}

[ipv4]
method=manual
address1={st.address.with_prefixlen}
never-default=true
may-fail=false

[ipv6]
method=disabled
"""


def dnsmasq_conf(st: BrokerState, upstreams=()) -> str:
    """DHCP and DNS for the AP subnet only.

    Anker's MQTT names and the printer's time-server names always resolve to the Pi's AP
    address. With internet (ADR 0012) every other name is forwarded to `upstreams` only (never
    /etc/resolv.conf, which may hold a loopback stub) and DHCP hands out the Pi as the router.
    Without it, every other name gets NXDOMAIN (nothing is forwarded) and DHCP offers no router,
    so the printer has no way off the AP subnet (ADR 0011).
    """
    if st.internet and not upstreams:
        raise ValueError("the printer AP's DNS needs an upstream resolver")
    first, last = st.dhcp_range()
    if st.internet:
        router = [
            "# The Pi is the printer's router: NAT to the internet only (printer-nat task).",
            f"dhcp-option=option:router,{st.ap_ip}",
        ]
    else:
        router = [
            "# No default route: the printer reaches the Pi and nothing else.",
            "dhcp-option=option:router",
        ]
    lines = [
        "# Managed by provision_ankerctl_host.py (--local-broker). The printer AP only.",
        f"interface={st.interface}",
        "except-interface=lo",
        "bind-dynamic",
        "no-resolv",
        "no-hosts",
        "no-poll",
        "domain-needed",
        "bogus-priv",
        "dhcp-authoritative",
        f"dhcp-range={first},{last},{st.network.netmask},12h",
        *router,
        f"dhcp-option=option:dns-server,{st.ap_ip}",
        f"dhcp-option=option:ntp-server,{st.ap_ip}",
        f"dhcp-leasefile={DNSMASQ_LEASES}",
    ]
    if st.printer_mac:
        lines.append(f"dhcp-host={st.printer_mac},{st.printer_ip}")
    lines += [
        "# Overridden names are answered here for every type: since dnsmasq 2.86 an",
        "# address= line forwards the types it does not cover (AAAA here); local= beside",
        "# it gives those an empty answer instead (dnsmasq(8), --address).",
        "# Anker's MQTT broker names: this Pi (Mosquitto on 8789).",
    ]
    for host in ANKER_MQTT_HOSTS:
        lines += [f"address=/{host}/{st.ap_ip}", f"local=/{host}/"]
    lines += ["# Time servers the printer asks for: this Pi (chrony)."]
    for host in PRINTER_NTP_HOSTS:
        lines += [f"address=/{host}/{st.ap_ip}", f"local=/{host}/"]
    if st.internet:
        lines += ["# Everything else: forwarded to these resolvers only."]
        lines += [f"server={addr}" for addr in upstreams]
        lines += [
            "# Upstream answers pointing into private ranges are dropped.",
            "stop-dns-rebind",
        ]
    else:
        lines += ["# Everything else: NXDOMAIN, nothing forwarded.", "address=/#/"]
    lines += [
        "log-dhcp",
        "log-queries",
        "log-facility=-",
    ]
    return "\n".join(lines) + "\n"


def dnsmasq_unit() -> str:
    return f"""\
# Managed by provision_ankerctl_host.py (--local-broker).
[Unit]
Description=ankerctl printer AP: DHCP and DNS (dnsmasq, AP interface only)
After=NetworkManager.service network-online.target
Wants=network-online.target

[Service]
Type=simple
ExecStartPre=/usr/sbin/dnsmasq --test --conf-file={DNSMASQ_CONF}
ExecStart=/usr/sbin/dnsmasq --keep-in-foreground --conf-file={DNSMASQ_CONF} \\
    --pid-file={DNSMASQ_PID}
Restart=on-failure
RestartSec=5
NoNewPrivileges=yes
PrivateTmp=yes
ProtectHome=yes
ProtectSystem=full

[Install]
WantedBy=multi-user.target
"""


def chrony_drop_in(st: BrokerState) -> str:
    """Serve time to the AP subnet only, from the Pi's own (eth0-synchronised) clock."""
    return f"""\
# Managed by provision_ankerctl_host.py (--local-broker): time for the printer AP only.
allow {st.network}
binddevice {st.interface}
# Keep serving the Pi's clock to the printer while the Pi's own sources are unreachable.
local stratum 10 orphan
"""


def mosquitto_conf(st: BrokerState, *, port: int = BROKER_PORT) -> str:
    """OPS-19: TLS only, no anonymous clients (unless the AP fallback is chosen), ACLs.

    Two listeners on the same port: loopback for ankerctl, the AP address for the printer,
    each also bound to its interface (bind_interface: Mosquitto refuses to start if the address
    is not on that interface), so nothing listens on eth0 or the tailnet even without ufw.
    """
    tls = [
        f"certfile {BROKER_TLS_DIR / 'server.crt'}",
        f"keyfile {BROKER_TLS_DIR / 'server.key'}",
        "tls_version tlsv1.2",
        "require_certificate false",
    ]
    auth = [
        f"password_file {BROKER_PASSWD}",
        f"acl_file {BROKER_ACL}",
    ]
    head = [
        "# Managed by provision_ankerctl_host.py (--local-broker). OPS-19: TLS only,",
        "# authenticated clients, topic ACLs. Listens on loopback and the printer AP only.",
        "# Mosquitto's default log types, spelled out: one log_type line anywhere replaces",
        "# the defaults, and the connection lines are what show the printer logging in.",
        "log_type error",
        "log_type warning",
        "log_type notice",
        "log_type information",
        "connection_messages true",
    ]
    if st.printer_auth == "anonymous":
        head.insert(0, "per_listener_settings true")
        body = (
            [f"listener {port} 127.0.0.1", "bind_interface lo", "allow_anonymous false"]
            + auth
            + tls
            + [
                "",
                "# T-08.1-03 fallback: the printer connects without a known login, on the AP",
                "# listener only (the AP is WPA2 and holds just the printer). No password file",
                "# here: allow_anonymous does not admit a client that sends a login it cannot",
                "# verify, and the printer may keep sending its built-in one. The ACL stays.",
                f"listener {port} {st.ap_ip}",
                f"bind_interface {st.interface}",
                "allow_anonymous true",
                f"acl_file {BROKER_ACL}",
            ]
            + tls
        )
    else:
        head += ["per_listener_settings false", "allow_anonymous false"] + auth
        body = (
            [f"listener {port} 127.0.0.1", "bind_interface lo"]
            + tls
            + ["", f"listener {port} {st.ap_ip}", f"bind_interface {st.interface}"]
            + tls
        )
    return "\n".join(head + [""] + body) + "\n"


#: The printer's topic trees (sprint 8.1 on the M5: it publishes /phone/maker/<sn>/notice and
#: subscribes to the command and query topics of the other three; the fork's
#: offline/mosquitto/config/acl names the same four).
PRINTER_TOPIC_TREES = ("/phone/maker", "/device/maker", "/smart/maker", "/server/maker")


def broker_acl(st: BrokerState) -> str:
    """T-08.2-09: each login may use its own printer's topic trees only.

    The printer (eufy_fdm_<serial>) gets the four trees of its serial; ankerctl those of every
    printer this broker knows. Mosquitto's %u cannot strip the eufy_fdm_ prefix, so the blocks
    are rendered per user.

    The --broker-printer-auth anonymous fallback (AP listener only) keeps the ACL it had: the
    whole printer trees for anonymous clients (topic) and for every client (pattern). The AP
    listener admits a printer that keeps sending a login the broker does not know, and
    Mosquitto checks the ACL under that user name, which no user block names.
    """
    serials = [printer_serial(st.printer_user)] if st.printer_user else []

    def trees(serial: str | None) -> list[str]:
        sub = f"/{serial}/#" if serial else "/#"
        return [f"topic readwrite {tree}{sub}" for tree in PRINTER_TOPIC_TREES]

    lines = ["# Managed by provision_ankerctl_host.py (--local-broker)."]
    if st.printer_auth == "anonymous":
        lines += [
            "# Anonymous clients (--broker-printer-auth anonymous, AP listener only):",
            *trees(None),
            "# Every client, including a login the AP listener admits without knowing it:",
            *[f"pattern readwrite {tree}/#" for tree in PRINTER_TOPIC_TREES],
        ]
    if st.printer_user:
        lines += [
            "# The printer: its own serial only.",
            f"user {st.printer_user}",
            *trees(serials[0]),
        ]
    lines += [
        "# ankerctl: every printer this broker knows.",
        f"user {ANKERCTL_BROKER_USER}",
    ]
    for serial in serials or [None]:
        lines += trees(serial)
    return "\n".join(lines) + "\n"


def mosquitto_password_line(user: str, password: str, salt: bytes | None = None) -> str:
    """`user:$7$1000$salt$hash`, Mosquitto's PBKDF2-SHA512 format, computed here so the
    password never appears on a command line (mosquitto_passwd -b would put it in argv)."""
    salt = salt if salt is not None else secrets.token_bytes(12)
    digest = hashlib.pbkdf2_hmac(
        "sha512", password.encode(), salt, MOSQUITTO_PBKDF2_ITERATIONS
    )
    b64 = base64.b64encode
    return (
        f"{user}:$7${MOSQUITTO_PBKDF2_ITERATIONS}$"
        f"{b64(salt).decode()}${b64(digest).decode()}"
    )


def mosquitto_drop_in() -> str:
    """Mosquitto binds the AP address, which exists only once the AP is up: retry until it is."""
    return """\
# Managed by provision_ankerctl_host.py (--local-broker).
[Unit]
After=NetworkManager.service network-online.target
Wants=network-online.target
StartLimitIntervalSec=0

[Service]
Restart=on-failure
RestartSec=10
"""


def broker_ca_config() -> str:
    """openssl config of the broker CA (pathlen 0). No nameConstraints: the printer's TLS
    stack may reject a critical extension it does not know (ankerctl pins this CA anyway)."""
    return """\
[req]
distinguished_name = dn
prompt = no
[dn]
CN = ankerctl Local Broker CA
O = ankerctl-offline
[v3_ca]
basicConstraints = critical, CA:TRUE, pathlen:0
keyUsage = critical, keyCertSign, cRLSign
subjectKeyIdentifier = hash
"""


def broker_leaf_names(st: BrokerState) -> list[str]:
    """The broker certificate's subjectAltName: Anker's names (the printer), loopback (ankerctl)
    and the AP address."""
    return [f"DNS:{host}" for host in ANKER_MQTT_HOSTS] + [
        "DNS:localhost",
        "IP:127.0.0.1",
        "IP:::1",
        f"IP:{st.ap_ip}",
    ]


def broker_leaf_config(st: BrokerState) -> str:
    return f"""\
[v3_leaf]
basicConstraints = critical, CA:FALSE
keyUsage = critical, digitalSignature, keyEncipherment
extendedKeyUsage = serverAuth
subjectAltName = {", ".join(broker_leaf_names(st))}
authorityKeyIdentifier = keyid
subjectKeyIdentifier = hash
"""


def broker_env_block() -> str:
    """The /etc/ankerctl.env lines of the local broker (rendered only with --local-broker)."""
    return f"""

# --- MQTT broker (local, opt-in: --local-broker; --cloud-broker switches back) ---
# ankerctl talks to the Mosquitto broker on this Pi over loopback and trusts only the
# Pi's broker CA. Without these lines ankerctl uses Anker's cloud broker (the default).
ANKERCTL_MQTT_BROKER=local
ANKERCTL_MQTT_LOCAL_HOST=127.0.0.1
ANKERCTL_MQTT_LOCAL_PORT={BROKER_PORT}
ANKERCTL_MQTT_LOCAL_CA_CERT={BROKER_CA_CERT}
ANKERCTL_MQTT_LOCAL_USERNAME={ANKERCTL_BROKER_USER}
ANKERCTL_MQTT_LOCAL_PASSWORD_FILE={ANKERCTL_BROKER_PASSWORD_FILE}"""


def printer_ap_ufw_rules(st: BrokerState, low: int, high: int) -> list[list[str]]:
    """ufw rules (arguments after `ufw`) for the AP: the services the printer needs, PPPP
    replies, and routing to the internet only (with st.internet) or none at all.
    ufw_delete_command() removes each again."""
    iface, net = st.interface, str(st.network)

    def allow(proto: str, port: str, comment: str, src: str = net) -> list[str]:
        return [
            "allow",
            "in",
            "on",
            iface,
            "proto",
            proto,
            "from",
            src,
            "to",
            "any",
            "port",
            port,
            "comment",
            f"ankerctl printer-ap {comment}",
        ]

    rules = [
        # DHCP requests come from 0.0.0.0 (no address yet), so not from the subnet.
        allow("udp", "67", "dhcp", src="any"),
        allow("udp", "53", "dns"),
        allow("tcp", "53", "dns"),
        allow("udp", "123", "ntp"),
        allow("tcp", str(BROKER_PORT), "mqtt"),
    ]
    if low <= TAILSCALED_UDP_PORT <= high:
        rules.append(
            [
                "deny",
                "in",
                "on",
                iface,
                "proto",
                "udp",
                "from",
                net,
                "to",
                "any",
                "port",
                str(TAILSCALED_UDP_PORT),
                "comment",
                "ankerctl printer-ap not tailscaled",
            ]
        )
    rules.append(allow("udp", f"{low}:{high}", "pppp"))
    # Nothing else on the AP interface: the firewall task's global SSH and HTTPS allows must not
    # reach the printer subnet. Explicit for SSH, then a catch-all (both after the allows).
    rules.append(
        [
            "deny",
            "in",
            "on",
            iface,
            "proto",
            "tcp",
            "to",
            "any",
            "port",
            "22",
            "comment",
            "ankerctl printer-ap no ssh",
        ]
    )
    rules.append(
        ["deny", "in", "on", iface, "comment", "ankerctl printer-ap deny rest"]
    )
    if st.internet:
        # ADR 0012: routed traffic to the internet only. ufw takes the first matching route
        # rule, so the private, link-local and CGNAT denials come first, then the allow out of
        # the uplink; the "no routing" denials below still catch everything else (another
        # interface, connections towards the printer; replies pass ufw's conntrack rule).
        if not st.uplink:
            raise ValueError("internet for the printer AP needs the uplink interface")
        rules += [
            [
                "route",
                "deny",
                "in",
                "on",
                iface,
                "from",
                net,
                "to",
                blocked,
                "comment",
                "ankerctl printer-ap no lan",
            ]
            for blocked in ap_blocked_ranges(st)
        ]
        rules.append(
            [
                "route",
                "allow",
                "in",
                "on",
                iface,
                "out",
                "on",
                st.uplink,
                "from",
                net,
                "comment",
                "ankerctl printer-ap internet",
            ]
        )
    rules += [
        [
            "route",
            "deny",
            "in",
            "on",
            iface,
            "comment",
            "ankerctl printer-ap no routing",
        ],
        [
            "route",
            "deny",
            "out",
            "on",
            iface,
            "comment",
            "ankerctl printer-ap no routing",
        ],
    ]
    return rules


def ufw_delete_command(rule: list[str]) -> list[str]:
    """The command that removes `ufw <rule>`. A route rule is removed with `ufw route delete`;
    ufw rejects `ufw delete route ...` as invalid syntax."""
    if rule[:1] == ["route"]:
        return ["ufw", "route", "delete", *rule[1:]]
    return ["ufw", "delete", *rule]


def ankerctl_broker_account(ctx: Context) -> tuple[str, str] | None:
    """ankerctl's own broker login (the fork's ANKERCTL_MQTT_LOCAL_USERNAME and
    ANKERCTL_MQTT_LOCAL_PASSWORD_FILE), never the Anker cloud credentials.

    The password is generated once into ANKERCTL_BROKER_PASSWORD_FILE (root, group of the
    service user, 0640, so ankerctl can read it) and read back on later runs. A dry run creates
    nothing. Never printed.
    """
    path = ANKERCTL_BROKER_PASSWORD_FILE
    try:
        existing = path.read_text().strip("\r\n")
    except FileNotFoundError:
        existing = ""
    if existing:
        return ANKERCTL_BROKER_USER, existing
    if ctx.dry_run:
        info(f"would generate ankerctl's broker password into {path} (0640)")
        return None
    password = secrets.token_urlsafe(32)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o640)
    with os.fdopen(fd, "w") as fh:
        fh.write(password + "\n")
    os.chmod(path, 0o640)
    if os.geteuid() == 0:
        os.chown(path, 0, pwd.getpwnam(ctx.service_user).pw_gid)
    ok(f"generated ankerctl's broker password in {path} (never printed)")
    ctx.note(f"ankerctl's broker account '{ANKERCTL_BROKER_USER}' ({path})")
    return ANKERCTL_BROKER_USER, password


def _parse_mosquitto_hash(hashed: str) -> tuple[int, bytes, bytes] | None:
    """(iterations, salt, digest) of a `$7$` entry, or None if it is anything else."""
    parts = hashed.split("$")
    if len(parts) != 5 or parts[0] or parts[1] != "7" or not parts[2].isdigit():
        return None
    try:
        salt = base64.b64decode(parts[3], validate=True)
        stored = base64.b64decode(parts[4], validate=True)
    except ValueError:
        return None
    rounds = int(parts[2])
    if not 1 <= rounds <= 1_000_000:
        return None
    return rounds, salt, stored


def mosquitto_hash_verifies(password: str, hashed: str) -> bool:
    """True if the `$7$` entry `hashed` is `password`, recomputed with the entry's own salt and
    iteration count (any count, so entries written with 101 by #36 still verify)."""
    parsed = _parse_mosquitto_hash(hashed)
    if parsed is None:
        return False
    rounds, salt, stored = parsed
    digest = hashlib.pbkdf2_hmac("sha512", password.encode(), salt, rounds)
    return hmac.compare_digest(digest, stored)


def passwd_is_current(text: str | None, entries: list[tuple[str, str]]) -> bool:
    """True if `text` holds exactly these users and each stored $7$ hash verifies against the
    current password and uses MOSQUITTO_PBKDF2_ITERATIONS. Any difference, a rotated password
    or an older iteration count included, means the file is rewritten; a rewritten file is
    current on the next run, so the migration happens once."""
    if text is None:
        return False
    wanted = dict(entries)
    seen: dict[str, str] = {}
    for line in text.splitlines():
        if not line.strip():
            continue
        user, sep, hashed = line.partition(":")
        if not sep or user in seen:
            return False
        seen[user] = hashed
    if set(seen) != set(wanted):
        return False
    for user, hashed in seen.items():
        parsed = _parse_mosquitto_hash(hashed)
        if parsed is None or parsed[0] != MOSQUITTO_PBKDF2_ITERATIONS:
            return False
        if not mosquitto_hash_verifies(wanted[user], hashed):
            return False
    return True


def broker_passwd(entries: list[tuple[str, str]]) -> str:
    return "".join(mosquitto_password_line(u, p) + "\n" for u, p in entries)


def _broker_state(ctx: Context) -> BrokerState:
    if ctx.broker is None:
        raise TaskError("the local broker tasks need --local-broker")
    return ctx.broker


def save_broker_state(ctx: Context, st: BrokerState) -> None:
    if not ctx.dry_run:
        BROKER_STATE_DIR.mkdir(mode=0o700, parents=True, exist_ok=True)
        os.chmod(BROKER_STATE_DIR, 0o700)
    write_file(
        ctx, BROKER_STATE_FILE, render_broker_state(st), mode=0o600, owner="root:root"
    )


def probe(cmd: list[str]) -> str:
    """Run a read-only query, also during a dry run, so the preview applies the same checks."""
    if not have_cmd(cmd[0]):
        return ""
    proc = subprocess.run(
        cmd, check=False, text=True, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL
    )
    return proc.stdout or ""


def default_routes() -> list[tuple[str, int]]:
    """(interface, metric) of each IPv4 default route, the primary (lowest metric) first."""
    out = probe(["ip", "-4", "route", "show", "default"])
    routes = []
    for line in (out or "").splitlines():
        dev = re.search(r"\bdev (\S+)", line)
        if not dev:
            continue
        metric = re.search(r"\bmetric (\d+)", line)
        routes.append((dev.group(1), int(metric.group(1)) if metric else 0))
    return sorted(routes, key=lambda r: r[1])


def default_route_interfaces() -> set[str]:
    """Interfaces carrying a default route (the AP must never take the Pi's uplink)."""
    return {iface for iface, _ in default_routes()}


def _nmcli_fields(line: str) -> list[str]:
    """Split one `nmcli -t` line on unescaped colons (nmcli escapes ':' and '\\' with '\\')."""
    fields, cur, i = [], [], 0
    while i < len(line):
        ch = line[i]
        if ch == "\\" and i + 1 < len(line):
            cur.append(line[i + 1])
            i += 2
            continue
        if ch == ":":
            fields.append("".join(cur))
            cur = []
        else:
            cur.append(ch)
        i += 1
    fields.append("".join(cur))
    return fields


def station_connection(iface: str) -> tuple[str, str] | None:
    """(name, mode) of the active Wi-Fi client connection on `iface`, or None. Read-only, so
    a dry run applies the same checks. The printer AP itself never counts."""
    out = probe(
        ["nmcli", "-t", "-f", "NAME,TYPE,DEVICE", "connection", "show", "--active"]
    )
    for line in (out or "").splitlines():
        fields = _nmcli_fields(line)
        if len(fields) != 3:
            continue
        name, kind, device = fields
        if device != iface or kind != "802-11-wireless" or name == NM_AP_NAME:
            continue
        mode = probe(
            ["nmcli", "-g", "802-11-wireless.mode", "connection", "show", "id", name]
        ).strip()
        if mode in ("", "infrastructure"):
            return name, mode or "infrastructure"
    return None


def addresses_elsewhere(iface: str) -> list[ipaddress.IPv4Interface]:
    """IPv4 addresses on every interface except `iface` (to refuse an overlapping AP subnet)."""
    out = probe(["ip", "-4", "-o", "addr", "show"])
    found = []
    for m in re.finditer(r"^\d+:\s+(\S+)\s+inet\s+(\S+)", out or "", re.MULTILINE):
        if m.group(1) != iface:
            try:
                found.append(ipaddress.IPv4Interface(m.group(2)))
            except ValueError:
                continue
    return found


BROKER_TASKS: dict[str, Task] = {}


def broker_task(name: str, summary: str):
    """Register an opt-in local-broker task: never in the default task list (TASKS)."""

    def wrapper(func: Callable[[Context], None]):
        BROKER_TASKS[name] = Task(name=name, summary=summary, func=func)
        return func

    return wrapper


def check_ap_interface(st: BrokerState) -> None:
    """Refuse an AP interface that carries the Pi's default route, or an AP subnet that
    overlaps a network the Pi is on. Runs before any AP change, the firewall rules included,
    and also in a dry run (read-only probes).

    A secondary default route on the AP interface is accepted when it belongs to a
    NetworkManager Wi-Fi client connection: the printer-ap task hands that over (T-08.2-08).
    """
    routes = default_routes()
    if st.interface in {iface for iface, _ in routes}:
        if routes[0][0] == st.interface:
            raise TaskError(
                f"{st.interface} carries this Pi's primary default route; turning it into an "
                "access point would cut the Pi off (put the Pi on Ethernet first)"
            )
        if station_connection(st.interface) is None:
            raise TaskError(
                f"{st.interface} carries a default route that is not a NetworkManager Wi-Fi "
                "connection this script can hand over; take it down first"
            )
    for other in addresses_elsewhere(st.interface):
        if other.network.overlaps(st.network):
            raise TaskError(
                f"--printer-ap-address {st.network} overlaps a network this Pi is already on; "
                "choose another private /24"
            )


def system_resolvers(paths=RESOLV_CONFS) -> list[str]:
    """The Pi's upstream DNS servers: the nameservers of the first file in `paths` that lists
    any besides loopback (systemd-resolved's stub), link-local, unspecified addresses and
    Tailscale's MagicDNS resolver (then NetworkManager's own copy has the real servers)."""
    for path in paths:
        try:
            text = path.read_text()
        except (OSError, UnicodeDecodeError):
            continue
        found = []
        for m in re.finditer(r"^\s*nameserver\s+(\S+)", text, re.MULTILINE):
            try:
                addr = ipaddress.ip_address(m.group(1))
            except ValueError:
                continue  # scoped (fe80::1%eth0) or malformed
            if (
                addr.is_loopback
                or addr.is_link_local
                or addr.is_unspecified
                or addr in TAILSCALE_RESOLVERS
            ):
                continue
            if str(addr) not in found:
                found.append(str(addr))
        if found:
            return found
    return []


def ap_uplink(st: BrokerState) -> str:
    """The interface of the Pi's primary default route, which the AP subnet is masqueraded out
    of (ADR 0012). Read-only probe, also in a dry run."""
    routes = [r for r in default_routes() if r[0] != st.interface]
    if not routes:
        raise TaskError(
            "internet for the printer AP needs another uplink (a default route on Ethernet); "
            "connect one, or pass --printer-ap-internet off"
        )
    return validate_iface(routes[0][0])


def uplink_networks(uplink: str) -> tuple[str, ...]:
    """The uplink's directly connected IPv4 networks (its addresses' networks and its
    scope-link routes) that AP_BLOCKED_RANGES do not already cover. Each candidate is parsed
    with the ipaddress module; anything else in the output is ignored."""
    blocked = [ipaddress.IPv4Network(r) for r in AP_BLOCKED_RANGES]
    candidates = []
    addrs = probe(["ip", "-4", "-o", "addr", "show", "dev", uplink])
    for m in re.finditer(r"\binet\s+(\S+)", addrs or ""):
        try:
            candidates.append(ipaddress.IPv4Interface(m.group(1)).network)
        except ValueError:
            continue
    routes = probe(["ip", "-4", "route", "show", "dev", uplink, "scope", "link"])
    for line in (routes or "").splitlines():  # the query itself selects scope link
        words = line.split()
        if not words:
            continue
        try:
            candidates.append(ipaddress.IPv4Network(words[0], strict=True))
        except ValueError:
            continue
    found: list[str] = []
    for net in candidates:
        if net.prefixlen == 0 or any(net.subnet_of(b) for b in blocked):
            continue
        if str(net) not in found:
            found.append(str(net))
    return tuple(found[:UPLINK_NETS_MAX])


def ap_blocked_ranges(st: BrokerState) -> list[str]:
    """Every destination the AP's routed traffic is denied."""
    return list(AP_BLOCKED_RANGES) + [
        n for n in st.uplink_nets if n not in AP_BLOCKED_RANGES
    ]


def resolve_uplink(ctx: Context, st: BrokerState) -> None:
    """Record the uplink and its on-link networks with internet on (the undo rebuilds the
    rules from them). Captured now: re-run provisioning after the uplink's network changes."""
    if st.internet:
        st.uplink = ap_uplink(st)
        st.uplink_nets = uplink_networks(st.uplink)


def printer_nat_ruleset(st: BrokerState) -> str:
    """The nftables table of the AP (ADR 0012), loaded atomically over any previous version.

    - prerouting (T-08.2-07): TCP 8789 from the AP subnet to any address but the Pi's is
      rewritten to the Pi's broker. The printer falls back to Anker's broker by IP when the
      name override alone fails; without internet it is harmless and kept for a later switch.
    - postrouting (internet only): the AP subnet is masqueraded out of the uplink.
    - forward: drop rules of its own, so the isolation holds whether or not ufw is active (a
      drop in any table is final): from the AP only out of the uplink and never to a blocked
      range or the uplink's own networks; towards the AP only replies. Policy accept, so other
      forwarding on the host (Tailscale, containers) is untouched; with ufw active its route
      rules apply as well.
    """
    iface, net, ap = st.interface, st.network, st.ap_ip
    pre = (
        f'\t\tiifname "{iface}" ip saddr {net} ip daddr != {ap} tcp dport {BROKER_PORT} '
        f"dnat to {ap}:{BROKER_PORT}"
    )
    post = []
    if st.internet:
        if not st.uplink:
            raise ValueError("internet for the printer AP needs the uplink interface")
        blocked = ", ".join(ap_blocked_ranges(st))
        post = [
            "",
            "\tchain postrouting {",
            "\t\ttype nat hook postrouting priority srcnat; policy accept;",
            f'\t\toifname "{st.uplink}" ip saddr {net} masquerade',
            "\t}",
        ]
        forward = [
            f'\t\tiifname "{iface}" ip saddr != {net} drop',
            f'\t\tiifname "{iface}" oifname != "{st.uplink}" drop',
            f'\t\tiifname "{iface}" ip daddr {{ {blocked} }} drop',
            # Nothing is initiated into the printer subnet through the Pi (the MQTT
            # redirect is local input, not forwarded).
            f'\t\toifname "{iface}" ct state != {{ established, related }} drop',
        ]
    else:
        forward = [f'\t\tiifname "{iface}" drop', f'\t\toifname "{iface}" drop']
    t = PRINTER_NAT_TABLE
    lines = [
        "# Managed by provision_ankerctl_host.py (--local-broker; ADR 0012).",
        "# Loaded by ankerctl-printer-nat.service; --cloud-broker removes the table.",
        f"table ip {t}",
        f"delete table ip {t}",
        "",
        f"table ip {t} {{",
        "\tchain prerouting {",
        "\t\ttype nat hook prerouting priority dstnat; policy accept;",
        pre,
        "\t}",
        *post,
        "",
        "\tchain forward {",
        "\t\ttype filter hook forward priority filter; policy accept;",
        *forward,
        "\t}",
        "}",
    ]
    return "\n".join(lines) + "\n"


def printer_nat_unit() -> str:
    """Loads the table at boot, after ufw and nftables.service (whose ruleset flush would
    otherwise remove it) and before the network comes up; stopping it removes the table."""
    return f"""\
# Managed by provision_ankerctl_host.py (--local-broker; ADR 0012).
[Unit]
Description=ankerctl printer AP: MQTT redirect, NAT and forward filter (nftables)
DefaultDependencies=no
After=local-fs.target ufw.service nftables.service
Before=network-pre.target
Wants=network-pre.target

[Service]
Type=oneshot
RemainAfterExit=yes
ExecStart=/usr/sbin/nft -f {PRINTER_NAT_RULES}
ExecStop=/usr/sbin/nft delete table ip {PRINTER_NAT_TABLE}
ProtectHome=yes
PrivateTmp=yes

[Install]
WantedBy=multi-user.target
"""


_FORWARD_ON = re.compile(
    r"^\s*net[./]ipv4[./](?:ip_forward|conf[./]all[./]forwarding)\s*=\s*1\s*$",
    re.MULTILINE,
)


def forwarding_set_elsewhere(
    *, dirs=SYSCTL_DIRS, files=SYSCTL_FILES, exclude: Path | None = None
) -> Path | None:
    """A sysctl file other than ours that turns IPv4 forwarding on (Tailscale, ufw), if any."""
    exclude = exclude or FORWARD_SYSCTL_FILE
    candidates = list(files)
    for d in dirs:
        with contextlib.suppress(OSError):
            candidates += sorted(d.glob("*.conf"))
    for path in candidates:
        if path == exclude:
            continue
        try:
            text = path.read_text()
        except (OSError, UnicodeDecodeError):
            continue
        if _FORWARD_ON.search(text):
            return path
    return None


def enable_forwarding(ctx: Context) -> None:
    content = (
        "# Managed by provision_ankerctl_host.py (--local-broker, --printer-ap-internet on).\n"
        "# Internet for the printer AP (ADR 0012); --cloud-broker removes this file.\n"
        "net.ipv4.ip_forward = 1\n"
    )
    write_file(ctx, FORWARD_SYSCTL_FILE, content, mode=0o644, owner="root:root")
    run(ctx, ["sysctl", "-p", str(FORWARD_SYSCTL_FILE)], capture=True)


def disable_forwarding(ctx: Context) -> None:
    """Remove our forwarding drop-in; switch forwarding off unless another file sets it."""
    if not (ctx.dry_run or FORWARD_SYSCTL_FILE.exists()):
        return
    if ctx.dry_run:
        info(f"would remove {FORWARD_SYSCTL_FILE}")
    else:
        FORWARD_SYSCTL_FILE.unlink(missing_ok=True)
    other = forwarding_set_elsewhere(exclude=FORWARD_SYSCTL_FILE)
    if other:
        info(f"IPv4 forwarding stays on: {other} sets it")
        return
    run(ctx, ["sysctl", "-w", "net.ipv4.ip_forward=0"], check=False, capture=True)


@broker_task(
    "printer-nat",
    "Printer AP: MQTT redirect to this broker; internet through the uplink (nftables)",
)
def t_printer_nat(ctx: Context) -> None:
    """T-08.2-06/07 (ADR 0012): the nftables table (DNAT tcp/8789 always; masquerade and the
    internet-only forward filter with --printer-ap-internet on), its boot unit, and IPv4
    forwarding (on with internet, our drop-in removed without it)."""
    st = _broker_state(ctx)
    check_ap_interface(st)
    resolve_uplink(ctx, st)
    save_broker_state(ctx, st)
    if not have_cmd("nft"):
        apt_install(
            ctx, ["nftables"]
        )  # the nft tool only; nftables.service stays disabled
    changed = write_file(
        ctx, PRINTER_NAT_RULES, printer_nat_ruleset(st), mode=0o600, owner="root:root"
    )
    changed = write_file(ctx, PRINTER_NAT_UNIT, printer_nat_unit()) or changed
    run(ctx, ["nft", "-c", "-f", str(PRINTER_NAT_RULES)], capture=True)
    if changed:
        systemd_reload(ctx)
    systemd_enable(ctx, PRINTER_NAT_UNIT.name, now=False)
    run(ctx, ["systemctl", "restart", PRINTER_NAT_UNIT.name])
    if st.internet:
        enable_forwarding(ctx)
        if not ctx.dry_run and not (have_cmd("ufw") and ufw_active(ctx)):
            warn(
                "ufw is not active: the printer AP is still limited to the internet by the "
                f"{PRINTER_NAT_TABLE} table's drop rules, but other forwarding on this Pi is "
                "unfiltered; enable ufw (--enable-firewall)"
            )
        ctx.note(
            f"printer AP {st.network}: internet through {st.uplink} (NAT), "
            f"MQTT redirected to {st.ap_ip}:{BROKER_PORT}"
        )
    else:
        disable_forwarding(ctx)
        ctx.note(
            f"printer AP {st.network}: no internet, MQTT redirected to {st.ap_ip}:{BROKER_PORT}"
        )


@broker_task(
    "printer-ap", "Printer-only Wi-Fi access point on wlan0 (NetworkManager, WPA2)"
)
def t_printer_ap(ctx: Context) -> None:
    """Create the printer-only access point. The passphrase is generated once (or read from
    --printer-ap-psk-file), stored root-only, and never printed."""
    st = _broker_state(ctx)
    check_ap_interface(st)
    if not have_cmd("nmcli") and not ctx.dry_run:
        raise TaskError(
            "NetworkManager (nmcli) is required for the printer access point"
        )
    station = station_connection(st.interface)
    if station:
        # T-08.2-08: another interface keeps the Pi online (check_ap_interface). Recorded
        # before it goes down, so --cloud-broker can always bring it back.
        st.handover = validate_connection_name(station[0])
        save_broker_state(ctx, st)
        info(
            f"handing {st.interface} over from its Wi-Fi connection '{st.handover}' to the "
            "printer AP (autoconnect off; --cloud-broker brings it back)"
        )
        nm_id = ["id", st.handover]
        run(
            ctx,
            ["nmcli", "connection", "modify", *nm_id, "connection.autoconnect", "no"],
        )
        run(ctx, ["nmcli", "connection", "down", *nm_id])
    save_broker_state(ctx, st)
    changed = write_file(
        ctx, NM_AP_KEYFILE, nm_ap_keyfile(st), mode=0o600, owner="root:root"
    )
    if changed:
        run(ctx, ["nmcli", "connection", "reload"])
    if changed or not _nm_connection_active(ctx, NM_AP_NAME):
        info(f"bringing up {NM_AP_NAME} on {st.interface}")
        run(ctx, ["nmcli", "connection", "up", NM_AP_NAME])
    ok(
        f"printer AP '{st.ssid}' on {st.interface}, {st.address.with_prefixlen}; read its "
        f"passphrase in your own terminal: sudo grep '^AP_PSK=' {BROKER_STATE_FILE}"
    )
    ctx.note(f"printer access point {NM_AP_NAME} on {st.interface} ({st.network})")


def _nm_connection_active(ctx: Context, name: str) -> bool:
    out = run(
        ctx,
        ["nmcli", "-t", "-f", "NAME", "connection", "show", "--active"],
        capture=True,
        check=False,
    )
    return name in (out or "").splitlines()


@broker_task("printer-dns", "DHCP and DNS for the printer AP only (dnsmasq)")
def t_printer_dns(ctx: Context) -> None:
    st = _broker_state(ctx)
    upstreams = []
    if st.internet:
        # ADR 0012: forward to the recorded --printer-ap-dns-upstream, else the Pi's own
        # resolvers as they are now (a re-run picks up a changed DHCP lease on the uplink).
        upstreams = list(st.dns_upstream) or system_resolvers()
        if not upstreams:
            raise TaskError(
                "no upstream DNS server for the printer AP: /etc/resolv.conf lists none "
                "besides loopback; pass --printer-ap-dns-upstream IP[,IP] (or "
                "--printer-ap-internet off)"
            )
    apt_install(ctx, ["dnsmasq-base"])
    if not ctx.dry_run:
        DNSMASQ_LEASES.parent.mkdir(mode=0o755, parents=True, exist_ok=True)
    changed = write_file(
        ctx,
        DNSMASQ_CONF,
        dnsmasq_conf(st, upstreams=upstreams),
        mode=0o644,
        owner="root:root",
    )
    changed = write_file(ctx, DNSMASQ_UNIT, dnsmasq_unit()) or changed
    run(ctx, ["dnsmasq", "--test", f"--conf-file={DNSMASQ_CONF}"], capture=True)
    if changed:
        systemd_reload(ctx)
    systemd_enable(ctx, DNSMASQ_UNIT.name, now=False)
    run(ctx, ["systemctl", "restart", DNSMASQ_UNIT.name])
    ctx.note(
        f"printer DNS/DHCP on {st.interface}: {', '.join(ANKER_MQTT_HOSTS)} -> {st.ap_ip}"
    )


@broker_task("printer-time", "Serve time to the printer AP only (chrony)")
def t_printer_time(ctx: Context) -> None:
    st = _broker_state(ctx)
    if not _dpkg_installed(ctx, "chrony"):
        warn(
            "installing chrony replaces systemd-timesyncd as this Pi's own time client"
        )
    apt_install(ctx, ["chrony"])
    if write_file(ctx, CHRONY_DROP_IN, chrony_drop_in(st)):
        run(ctx, ["systemctl", "restart", "chrony.service"])
    ctx.note(f"chrony serves time on {st.interface} to {st.network}")


def require_ap_firewall(ctx: Context, st: BrokerState) -> None:
    """--broker-printer-auth anonymous only behind an active ufw that holds the AP's MQTT rule.

    The anonymous listener is bound to the AP interface, and ufw (default deny) admits MQTT only
    from the AP subnet; a skipped or inactive firewall must not leave it reachable more widely.
    A dry run cannot query ufw without root, so it warns instead.
    """
    marker = "ankerctl printer-ap mqtt"
    if ctx.dry_run:
        warn(
            "anonymous printer auth: a live run checks that ufw is active with the AP rules"
        )
        return
    active = have_cmd("ufw") and ufw_active(ctx)
    added = (
        run(ctx, ["ufw", "show", "added"], capture=True, check=False) if active else ""
    )
    rule_in_place = any(
        marker in line
        and f"on {st.interface}" in line
        and f"port {BROKER_PORT}" in line
        for line in (added or "").splitlines()
    )
    if not (active and rule_in_place):
        raise TaskError(
            "--broker-printer-auth anonymous needs ufw active with the printer AP rules "
            "(run printer-firewall and enable ufw with --enable-firewall), or a printer login "
            "(--broker-printer-credentials)"
        )


def ensure_broker_tls(
    ctx: Context,
    st: BrokerState,
    tls_dir: Path = BROKER_TLS_DIR,
    ca_key: Path = BROKER_CA_KEY,
) -> bool:
    """Create or renew the broker CA and server certificate; True if anything changed.

    RSA as the fork's offline/setup-certs.sh (the printer's TLS stack is the unknown). The CA
    (10 years) is created once; its key stays root-only in BROKER_STATE_DIR. The server
    certificate (397 days) is reissued when missing, within 30 days of expiry, or when its
    names change (a new AP address).
    """
    names = ",".join(broker_leaf_names(st))
    if ctx.dry_run:
        info(
            f"would create or renew the broker CA and certificate in {tls_dir} ({names})"
        )
        return False
    if not have_cmd("openssl"):
        apt_install(ctx, ["openssl"])
    tls_dir.mkdir(mode=0o755, parents=True, exist_ok=True)
    ca_key.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    ca_crt = tls_dir / "ca.crt"
    leaf_key, leaf_crt = tls_dir / "server.key", tls_dir / "server.crt"
    names_file = tls_dir / "names"
    changed = False
    with tempfile.TemporaryDirectory() as tmp:
        cfg, ext, csr = (
            Path(tmp) / "ca.cnf",
            Path(tmp) / "leaf.cnf",
            Path(tmp) / "leaf.csr",
        )
        cfg.write_text(broker_ca_config())
        ext.write_text(broker_leaf_config(st))
        if not (ca_key.is_file() and ca_crt.is_file()):
            run(
                ctx,
                [
                    "openssl",
                    "genpkey",
                    "-algorithm",
                    "RSA",
                    "-pkeyopt",
                    "rsa_keygen_bits:3072",
                    "-out",
                    str(ca_key),
                ],
                capture=True,
            )
            os.chmod(ca_key, 0o600)
            run(
                ctx,
                [
                    "openssl",
                    "req",
                    "-x509",
                    "-new",
                    "-key",
                    str(ca_key),
                    "-sha256",
                    "-days",
                    str(BROKER_CA_DAYS),
                    "-config",
                    str(cfg),
                    "-extensions",
                    "v3_ca",
                    "-out",
                    str(ca_crt),
                ],
                capture=True,
            )
            leaf_crt.unlink(missing_ok=True)
            changed = True
        old_names = names_file.read_text().strip() if names_file.is_file() else None
        renew = old_names != names or not (leaf_crt.is_file() and leaf_key.is_file())
        if not renew:
            proc = subprocess.run(
                [
                    "openssl",
                    "x509",
                    "-checkend",
                    str(BROKER_RENEW_SECONDS),
                    "-noout",
                    "-in",
                    str(leaf_crt),
                ],
                capture_output=True,
                check=False,
            )
            renew = proc.returncode != 0
        if not renew:
            # A leaf the current CA did not sign (a CA restored by pi_state_transplant.py onto
            # a card that already had a broker) is reissued: the printer trusts the CA.
            proc = subprocess.run(
                ["openssl", "verify", "-CAfile", str(ca_crt), str(leaf_crt)],
                capture_output=True,
                check=False,
            )
            renew = proc.returncode != 0
        if renew:
            run(
                ctx,
                [
                    "openssl",
                    "genpkey",
                    "-algorithm",
                    "RSA",
                    "-pkeyopt",
                    "rsa_keygen_bits:2048",
                    "-out",
                    str(leaf_key),
                ],
                capture=True,
            )
            run(
                ctx,
                [
                    "openssl",
                    "req",
                    "-new",
                    "-key",
                    str(leaf_key),
                    "-subj",
                    f"/CN={ANKER_MQTT_HOSTS[0]}/O=ankerctl-offline",
                    "-out",
                    str(csr),
                ],
                capture=True,
            )
            run(
                ctx,
                [
                    "openssl",
                    "x509",
                    "-req",
                    "-in",
                    str(csr),
                    "-CA",
                    str(ca_crt),
                    "-CAkey",
                    str(ca_key),
                    "-set_serial",
                    "0x" + secrets.token_hex(16),
                    "-sha256",
                    "-days",
                    str(BROKER_LEAF_DAYS),
                    "-extfile",
                    str(ext),
                    "-extensions",
                    "v3_leaf",
                    "-out",
                    str(leaf_crt),
                ],
                capture=True,
            )
            names_file.write_text(names + "\n")
            changed = True
    os.chmod(leaf_key, 0o640)
    for path in (leaf_crt, ca_crt, names_file):
        os.chmod(path, 0o644)
    if os.geteuid() == 0:
        gid = grp.getgrnam("mosquitto").gr_gid
        os.chown(leaf_key, 0, gid)
        os.chown(ca_key, 0, 0)
    if changed:
        ctx.note(f"broker certificate issued by the local broker CA ({tls_dir})")
    return changed


@broker_task(
    "mosquitto", "Mosquitto on loopback and the printer AP: TLS only, authenticated"
)
def t_mosquitto(ctx: Context) -> None:
    """OPS-19 (T-08.2-01): the hardened local broker, its CA and certificate, and the weekly
    renewal timer. ankerctl's login comes from its own config; the printer's from
    --broker-printer-credentials (or the anonymous AP fallback). No secret is printed."""
    st = _broker_state(ctx)
    if st.printer_auth == "anonymous":
        require_ap_firewall(ctx, st)
    apt_install(ctx, ["mosquitto"])
    save_broker_state(ctx, st)
    ensure_broker_tls(ctx, st)
    entries = []
    creds = None if ctx.dry_run and os.geteuid() != 0 else ankerctl_broker_account(ctx)
    if creds:
        entries.append(creds)
    else:
        warn(
            "no ankerctl account in its config yet: ankerctl cannot log in to the broker"
        )
    if st.printer_user and st.printer_password:
        entries.append((st.printer_user, st.printer_password))
    elif st.printer_auth == "password":
        warn(
            "no printer MQTT credentials (--broker-printer-credentials FILE): the printer "
            "cannot log in until they are given (sprint 8.1 finds them)"
        )
    changed = False
    # Rewritten (new salts) whenever a user or a password differs, a rotation included, or
    # an entry uses another iteration count (one-time migration to 1000; Mosquitto restarts
    # below on every run anyway). Each stored hash is checked, nothing is printed.
    try:
        acl = broker_acl(st)
    except ValueError as exc:
        raise TaskError(str(exc)) from None
    if not st.printer_user:
        warn(
            "no printer login known: ankerctl's broker account keeps every printer's topics"
        )
    if ctx.dry_run or not passwd_is_current(_read_text(BROKER_PASSWD), entries):
        changed = (
            write_file(
                ctx,
                BROKER_PASSWD,
                broker_passwd(entries),
                mode=BROKER_AUTH_FILE_MODE,
                owner=BROKER_AUTH_FILE_OWNER,
            )
            or changed
        )
    changed = (
        write_file(
            ctx,
            BROKER_ACL,
            acl,
            mode=BROKER_AUTH_FILE_MODE,
            owner=BROKER_AUTH_FILE_OWNER,
        )
        or changed
    )
    # T-08.2-09: also when the content was current (write_file then fixes only the mode),
    # e.g. files written root-owned by an earlier version.
    for path in (BROKER_PASSWD, BROKER_ACL):
        ensure_owner(ctx, path, BROKER_AUTH_FILE_OWNER, BROKER_AUTH_FILE_MODE)
    changed = write_file(ctx, MOSQUITTO_CONF, mosquitto_conf(st), mode=0o644) or changed
    drop_in_changed = write_file(ctx, MOSQUITTO_DROP_IN, mosquitto_drop_in())
    if drop_in_changed:
        systemd_reload(ctx)
    systemd_enable(ctx, "mosquitto.service", now=False)
    run(ctx, ["systemctl", "restart", "mosquitto.service"])
    install_broker_renewal(ctx)
    ctx.note(
        f"Mosquitto on 127.0.0.1:{BROKER_PORT} and {st.ap_ip}:{BROKER_PORT} (TLS only)"
    )
    if changed:
        info("ankerctl picks the broker up after ankerctl-env and ankerctl-service")


def _read_text(path: Path) -> str | None:
    try:
        return path.read_text()
    except FileNotFoundError:
        return None


@broker_task(
    "printer-firewall",
    "ufw rules for the printer AP: its services only, routed to the internet only",
)
def t_printer_firewall(ctx: Context) -> None:
    st = _broker_state(ctx)
    check_ap_interface(st)  # never put the AP's denials on the uplink
    resolve_uplink(ctx, st)
    low, high = ephemeral_port_range()
    # A changed AP interface, subnet, internet setting or uplink: remove the rules of the
    # recorded AP first (its SSH and catch-all denials would otherwise stay on an interface that
    # may rejoin the home Wi-Fi; its "no routing" denials, first in ufw's route list, would
    # shadow a new internet allow), then record the new settings at once, so --cloud-broker
    # removes the right rules.
    try:
        recorded = read_broker_state()
    except PermissionError:
        if not ctx.dry_run:
            raise
        recorded = {}
    if recorded:
        try:
            old = recorded_broker_state(recorded)
            old_rules = printer_ap_ufw_rules(old, low, high)
        except ValueError:
            old, old_rules = None, []
        if old and old_rules != printer_ap_ufw_rules(st, low, high):
            info(f"removing the printer AP rules of {old.interface} ({old.network})")
            if ctx.dry_run or have_cmd("ufw"):
                for rule in old_rules:
                    run(ctx, ufw_delete_command(rule), check=False)
            save_broker_state(ctx, st)
    if not have_cmd("ufw") and not ctx.dry_run:
        # Stage the AP rules now, not never: the later firewall task does not add them.
        apt_install(ctx, ["ufw"], required=False)
    if not have_cmd("ufw") and not ctx.dry_run:
        if st.printer_auth == "anonymous":
            raise TaskError(
                "ufw is not installed: --broker-printer-auth anonymous needs the printer AP "
                "firewall rules in force (install ufw, or give the printer a login)"
            )
        skip("ufw unavailable; skipping the printer AP rules")
        return
    rules = printer_ap_ufw_rules(st, low, high)
    filtering = [r for r in rules if r[0] != "route"]
    added = run(ctx, ["ufw", "show", "added"], capture=True, check=False) or ""
    if any(line.startswith("ufw ") for line in added.splitlines()):
        # Ahead of every existing rule (the firewall task's global SSH/HTTPS allows), in order:
        # inserting at 1 in reverse leaves them in the order printer_ap_ufw_rules lists them.
        for rule in reversed(filtering):
            run(ctx, ["ufw", "insert", "1"] + rule, check=True)
    else:  # ufw cannot insert into an empty rule list
        for rule in filtering:
            run(ctx, ["ufw"] + rule, check=True)
    for rule in rules:
        if rule[0] == "route":
            run(ctx, ["ufw"] + rule, check=True)
    forward = Path("/proc/sys/net/ipv4/ip_forward")
    try:
        if not st.internet and forward.read_text().strip() == "1":
            warn(
                "IPv4 forwarding is on (Tailscale subnet router or exit node?): the printer "
                "still gets no route from DHCP, and the ufw route rules deny it"
            )
    except OSError:
        pass
    reach = f" and the internet through {st.uplink}" if st.internet else ""
    ctx.note(
        f"ufw: printer AP {st.network} on {st.interface} may reach DNS, DHCP, NTP, MQTT, "
        f"PPPP{reach}"
    )
    if ctx.enable_firewall:
        # No SSH rule of its own (a global allow would open SSH on the AP too). ufw is enabled
        # here only once the firewall task's SSH rule exists; on a fresh host that task runs
        # later in the same run, allows SSH and enables ufw itself, so nothing locks you out.
        if ctx.dry_run:
            info("would enable ufw if the firewall task's SSH rule exists")
        elif re.search(r"^ufw allow .*\b22(/tcp)?\b", added, re.MULTILINE):
            if confirm(
                ctx, "Enable ufw now? (SSH is allowed by the firewall task's rule)"
            ):
                run(ctx, ["ufw", "--force", "enable"], check=False)
        else:
            warn(
                "no SSH allow rule yet: ufw is left for the firewall task to enable (it allows "
                "SSH first); run it with --enable-firewall if it is not part of this run"
            )
    elif not ufw_active(ctx):
        warn(
            "printer AP rules staged but ufw not enabled -- pass --enable-firewall to activate"
        )


def install_broker_renewal(ctx: Context) -> None:
    """Weekly timer renewing the broker certificate within 30 days of expiry."""
    write_file(
        ctx, LAN_RENEW_SCRIPT, Path(__file__).read_text(), mode=0o755, owner="root:root"
    )
    service = f"""\
[Unit]
Description=Renew the ankerctl local broker certificate
After=mosquitto.service

[Service]
Type=oneshot
ExecStart=/usr/bin/python3 {LAN_RENEW_SCRIPT} --yes --renew-broker-cert
NoNewPrivileges=yes
PrivateTmp=yes
ProtectHome=yes
ProtectSystem=strict
ReadWritePaths={BROKER_TLS_DIR} {BROKER_STATE_DIR}
"""
    timer = """\
[Unit]
Description=Weekly check of the ankerctl local broker certificate

[Timer]
OnCalendar=weekly
RandomizedDelaySec=6h
Persistent=true

[Install]
WantedBy=timers.target
"""
    changed = write_file(ctx, BROKER_RENEW_SERVICE, service)
    changed = write_file(ctx, BROKER_RENEW_TIMER, timer) or changed
    if changed:
        systemd_reload(ctx)
    # Always: --cloud-broker disables the timer, and a switch back must enable it again even
    # when the unit files did not change.
    systemd_enable(ctx, BROKER_RENEW_TIMER.name)


def renew_broker_cert(ctx: Context) -> int:
    """--renew-broker-cert: reissue the broker certificate if due, then restart Mosquitto."""
    try:
        recorded = read_broker_state()
    except PermissionError:
        err("--renew-broker-cert needs root")
        return 1
    if not recorded:
        info("no local broker recorded: nothing to renew")
        return 0
    try:
        st = resolve_broker_state(argparse.Namespace(), recorded)
        changed = ensure_broker_tls(ctx, st)
    except (ValueError, TaskError) as exc:
        err(str(exc))
        return 1
    if not changed:
        info("broker certificate still valid for more than 30 days")
        return 0
    try:
        run(ctx, ["systemctl", "restart", "mosquitto.service"], check=True)
    except TaskError as exc:
        err(f"Mosquitto did not restart with the new certificate: {exc}")
        return 1
    ok("broker certificate renewed; Mosquitto restarted")
    return 0


def restore_handover(ctx: Context, st: BrokerState) -> None:
    """T-08.2-08 undo: autoconnect back on and the Wi-Fi connection up again; the record is
    cleared only once it is up (else the next --cloud-broker tries again)."""
    nm_id = ["id", st.handover]
    run(
        ctx,
        ["nmcli", "connection", "modify", *nm_id, "connection.autoconnect", "yes"],
        check=False,
    )
    try:
        run(ctx, ["nmcli", "connection", "up", *nm_id])
    except TaskError:
        warn(
            f"'{st.handover}' did not come back up; try it yourself: "
            f"nmcli connection up id {shlex.quote(st.handover)}"
        )
        return
    ok(f"{st.interface} is back on its Wi-Fi connection '{st.handover}'")
    save_broker_state(ctx, replace(st, handover=None))


def t_cloud_broker(ctx: Context) -> None:
    """--cloud-broker: stop and disable the local broker stack; keep its files and state so
    --local-broker can bring it back. ankerctl-env and ankerctl-service then run for cloud.

    ADR 0012: the NAT/redirect table goes (its unit stopped and disabled), the forwarding
    drop-in is removed, the route rules recorded for the AP are deleted, and the Wi-Fi
    connection the AP took wlan0 from is brought back."""
    for unit in (
        "mosquitto.service",
        DNSMASQ_UNIT.name,
        BROKER_RENEW_TIMER.name,
        PRINTER_NAT_UNIT.name,
    ):
        run(ctx, ["systemctl", "disable", "--now", unit], check=False)
    if ctx.dry_run or have_cmd("nft"):
        # Also when the unit was never started; an absent table is not an error here.
        run(
            ctx,
            ["nft", "delete", "table", "ip", PRINTER_NAT_TABLE],
            check=False,
            capture=True,
        )
    disable_forwarding(ctx)
    if ctx.dry_run or NM_AP_KEYFILE.exists():
        run(
            ctx,
            [
                "nmcli",
                "connection",
                "modify",
                NM_AP_NAME,
                "connection.autoconnect",
                "no",
            ],
            check=False,
        )
        run(ctx, ["nmcli", "connection", "down", NM_AP_NAME], check=False)
        info(f"{NM_AP_NAME} is down")
    if ctx.dry_run or CHRONY_DROP_IN.exists():
        if not ctx.dry_run:
            CHRONY_DROP_IN.unlink(missing_ok=True)
        run(ctx, ["systemctl", "restart", "chrony.service"], check=False)
    try:
        recorded = read_broker_state()
    except PermissionError:
        recorded = {}
    try:
        st = recorded_broker_state(recorded) if recorded else None
    except ValueError as exc:
        warn(
            f"cannot read the recorded printer AP settings ({exc}); remove its rules by hand"
        )
        st = None
    if st and (ctx.dry_run or have_cmd("ufw")):
        low, high = ephemeral_port_range()
        try:
            rules = printer_ap_ufw_rules(st, low, high)
        except (
            ValueError
        ):  # internet recorded without an uplink: the isolated AP's rules
            rules = printer_ap_ufw_rules(replace(st, internet=False), low, high)
        for rule in rules:
            run(ctx, ufw_delete_command(rule), check=False)
    if st and st.handover:
        restore_handover(ctx, st)
    warn(
        "the printer must rejoin your home Wi-Fi now (printer screen or the Anker app); "
        "until it does, neither the cloud nor ankerctl reaches it"
    )
    ctx.note("local broker stopped and disabled; ankerctl uses Anker's cloud broker")


#: Execution order: the AP rules are in place before the AP and the broker's AP listener exist.
BROKER_TASKS = {
    name: BROKER_TASKS[name]
    for name in (
        "printer-firewall",
        "printer-nat",
        "printer-ap",
        "printer-dns",
        "printer-time",
        "mosquitto",
    )
}


CLOUD_BROKER_TASK = Task(
    name="cloud-broker",
    summary="Stop the local broker stack and the printer AP (switch back to the cloud)",
    func=t_cloud_broker,
)


def parse_args(argv: list[str]) -> argparse.Namespace:
    """Build the CLI.  Defaults match a stock OctoPi-derived image."""
    p = argparse.ArgumentParser(
        prog="provision_ankerctl_host.py",
        description="Provision a Raspberry Pi as a hardened ankerctl host.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="Run with --dry-run first. Tasks execute in registration order.",
    )
    p.add_argument(
        "--dry-run",
        action="store_true",
        help="print actions without executing them (no root needed)",
    )
    p.add_argument(
        "--yes",
        "-y",
        dest="assume_yes",
        action="store_true",
        help="do not prompt before mutating tasks",
    )
    p.add_argument("--list", action="store_true", help="list task names and exit")
    p.add_argument("--only", metavar="A,B", help="run only these tasks")
    p.add_argument("--skip", metavar="A,B", help="run everything except these tasks")
    p.add_argument(
        "--ankerctl-dir",
        type=Path,
        default=Path("/home/pi/ankerctl"),
        help="ankerctl checkout containing ankerctl.py and .venv",
    )
    p.add_argument(
        "--service-user", default="pi", help="user the ankerctl service runs as"
    )
    p.add_argument(
        "--hostname",
        default=None,
        help="hostname Caddy serves the UI on (default: the site already in the Caddyfile, "
        "else printer.lan)",
    )
    p.add_argument(
        "--lan-site",
        metavar="ADDR[,ADDR...]",
        default=None,
        help="also serve the UI to LAN devices without Tailscale at these addresses or names "
        "(the Pi's LAN IP, local DNS names), with Caddy's local CA; needs --lan-cidr "
        "(default: the LAN site already in the Caddyfile, if any)",
    )
    p.add_argument(
        "--lan-cidr",
        metavar="CIDR",
        default=None,
        help="the private network allowed to use the LAN site, e.g. 192.168.1.0/24",
    )
    p.add_argument(
        "--lan-auth",
        choices=("basic", "ankerctl"),
        default=None,
        help="LAN site sign-in: Caddy's basic auth as on the Tailscale site (basic), or "
        "ankerctl's own sign-in page only (ankerctl; needs ankerctl 1.12+). Default: the "
        "recorded choice, else basic",
    )
    p.add_argument(
        "--lan-ca",
        choices=("caddy", "pi"),
        default=None,
        help="LAN site certificate: Caddy's internal CA (caddy) or this Pi's own CA, "
        "name-constrained to the LAN addresses and safe to add to an OS trust store (pi). "
        "Default: the recorded choice, else caddy",
    )
    pairing = p.add_mutually_exclusive_group()
    pairing.add_argument(
        "--octoprint-pairing",
        dest="octoprint_pairing",
        action="store_true",
        default=None,
        help="let OctoPrint's app-key pairing endpoints (/plugin/appkeys/probe and request) "
        "past Caddy's basic auth, for Home Assistant (ADR 0015; needs ankerctl 1.19+; ankerctl "
        "answers only while a signed-in user has opened its pairing window). Recorded in the "
        "Caddyfile and kept on later runs",
    )
    pairing.add_argument(
        "--no-octoprint-pairing",
        dest="octoprint_pairing",
        action="store_false",
        help="keep the pairing endpoints behind basic auth again (the default)",
    )
    p.add_argument(
        "--renew-lan-cert",
        action="store_true",
        help="only renew the LAN site's certificate if it is due (used by the weekly timer)",
    )
    p.add_argument(
        "--no-lan-site",
        action="store_true",
        help="remove the LAN site from the Caddyfile",
    )
    p.add_argument(
        "--captures-dir",
        type=Path,
        default=None,
        help="timelapse capture directory (point at a NAS mount)",
    )
    p.add_argument(
        "--backup-dir",
        type=Path,
        default=None,
        help="destination for nightly config backups; omit to skip",
    )
    p.add_argument("--log2ram-size", default="40M", help="size of the /var/log tmpfs")
    p.add_argument(
        "--enable-firewall",
        action="store_true",
        help="actually run 'ufw enable' after staging rules",
    )
    p.add_argument(
        "--install-tailscale",
        action="store_true",
        help="add the Tailscale repo and install the daemon",
    )
    p.add_argument(
        "--ssh-password-fallback",
        action=argparse.BooleanOptionalAction,
        default=None,
        help=(
            "turn SSH password logins on (overrides a key-only choice) or, with the no- form, "
            "off; without either, an earlier run's choice is kept (off on a new host)"
        ),
    )
    p.add_argument(
        "--install-ankerctl",
        action="store_true",
        help="clone or update the ankerctl checkout and build its virtualenv",
    )
    p.add_argument(
        "--ankerctl-repo",
        default=DEFAULT_ANKERCTL_REPO,
        help="git URL to clone ankerctl from",
    )
    p.add_argument(
        "--ankerctl-ref",
        default="main",
        help="tag, branch or commit to check out (default: main)",
    )
    quotas = p.add_argument_group(
        "disk limits (ankerctl 1.17+; written to /etc/ankerctl.env, kept on later runs)"
    )
    quotas.add_argument(
        "--history-archive-max-mb",
        metavar="MB",
        help="PRINT_HISTORY_MAX_ARCHIVE_MB: most MB of uploaded G-code kept for reprinting "
        "(0: no quota)",
    )
    quotas.add_argument(
        "--timelapse-max-storage-mb",
        metavar="MB",
        help="TIMELAPSE_MAX_STORAGE_MB: most MB of timelapse media per printer (0: no quota)",
    )
    quotas.add_argument(
        "--min-free-mb",
        metavar="MB",
        help="ANKERCTL_MIN_FREE_MB: free space ankerctl keeps (ankerctl's default: 64; 0: none)",
    )
    quotas.add_argument(
        "--timelapse-keep-raw-frames",
        metavar="BOOL",
        help="TIMELAPSE_KEEP_RAW_FRAMES: keep a print's frames after its video is made "
        "(true/false; ankerctl's default: true)",
    )
    quotas.add_argument(
        "--no-disk-quotas",
        action="store_true",
        help="drop the disk limits recorded in /etc/ankerctl.env (ankerctl's defaults apply)",
    )
    broker = p.add_argument_group(
        "local MQTT broker (opt-in, ADRs 0011 and 0012; settings recorded root-only in "
        f"{BROKER_STATE_FILE} and kept on later runs)"
    )
    mode = broker.add_mutually_exclusive_group()
    mode.add_argument(
        "--local-broker",
        action="store_true",
        help="add the printer-firewall, printer-nat, printer-ap, printer-dns, printer-time "
        "and mosquitto tasks (before ankerctl-env) and point ankerctl at the local broker",
    )
    mode.add_argument(
        "--cloud-broker",
        action="store_true",
        help="switch back in one step: stop and disable the local broker stack, the printer "
        "AP and its NAT/redirect, bring wlan0's Wi-Fi connection back, and re-render and "
        "restart ankerctl for Anker's cloud broker",
    )
    broker.add_argument(
        "--renew-broker-cert",
        action="store_true",
        help="only renew the local broker certificate if it is due (used by the weekly timer)",
    )
    broker.add_argument(
        "--printer-ap-interface",
        metavar="IFACE",
        help="Wi-Fi interface for the printer AP (default: wlan0); never the uplink",
    )
    broker.add_argument(
        "--printer-ap-address",
        metavar="ADDR/PREFIX",
        help=f"the Pi's address on the printer AP (default: {DEFAULT_AP_ADDRESS})",
    )
    broker.add_argument(
        "--printer-ap-ssid", metavar="SSID", help=f"default: {DEFAULT_AP_SSID}"
    )
    broker.add_argument(
        "--printer-ap-channel",
        metavar="1-11",
        help=f"2.4 GHz channel (default: {DEFAULT_AP_CHANNEL})",
    )
    broker.add_argument(
        "--printer-ap-psk-file",
        metavar="FILE",
        type=Path,
        help="read the WPA2 passphrase from FILE (default: generated once; never printed)",
    )
    broker.add_argument(
        "--printer-mac",
        metavar="MAC",
        help="reserve the first DHCP address of the AP for the printer's MAC",
    )
    broker.add_argument(
        "--broker-printer-credentials",
        metavar="FILE",
        type=Path,
        help="FILE holds the printer's MQTT login as one line username:password (found in "
        "sprint 8.1); copied into the root-only state, never printed",
    )
    broker.add_argument(
        "--broker-printer-auth",
        choices=("password", "anonymous"),
        default=None,
        help="how the printer logs in to the broker: password (default) or anonymous on the "
        "AP listener only (the T-08.1-03 fallback if its credentials cannot be found)",
    )
    broker.add_argument(
        "--printer-ap-internet",
        choices=("on", "off"),
        default=None,
        help="internet for the printer through this Pi (ADR 0012): NAT out of the uplink, "
        "DNS forwarded upstream, never to private ranges. Default: the recorded choice, else "
        "on; off isolates the AP, and the printer then cannot finish its Wi-Fi setup",
    )
    broker.add_argument(
        "--printer-ap-dns-upstream",
        metavar="IP[,IP]",
        help="DNS servers the printer AP forwards to (default: this Pi's own resolvers from "
        "/etc/resolv.conf, loopback excluded)",
    )
    return p.parse_args(argv)


BROKER_OPTIONS = (
    "printer_ap_internet",
    "printer_ap_dns_upstream",
    "printer_ap_interface",
    "printer_ap_address",
    "printer_ap_ssid",
    "printer_ap_channel",
    "printer_ap_psk_file",
    "printer_mac",
    "broker_printer_credentials",
    "broker_printer_auth",
)


#: Command-line option (argparse dest) for each disk-limit variable.
DISK_QUOTA_OPTIONS = {
    "history_archive_max_mb": "PRINT_HISTORY_MAX_ARCHIVE_MB",
    "timelapse_max_storage_mb": "TIMELAPSE_MAX_STORAGE_MB",
    "min_free_mb": "ANKERCTL_MIN_FREE_MB",
    "timelapse_keep_raw_frames": "TIMELAPSE_KEEP_RAW_FRAMES",
}


def disk_quotas_from_args(args: argparse.Namespace) -> dict[str, str]:
    """The disk limits given on the command line, validated (ValueError otherwise)."""
    given = {
        key: getattr(args, dest)
        for dest, key in DISK_QUOTA_OPTIONS.items()
        if getattr(args, dest, None) is not None
    }
    if given and args.no_disk_quotas:
        raise ValueError("--no-disk-quotas cannot be combined with a disk limit")
    return {key: disk_quota_value(key, raw) for key, raw in given.items()}


def select_tasks(args: argparse.Namespace) -> list[Task]:
    """Resolve --only/--skip into an ordered task list, validating names.

    The local broker tasks are not in the default list: --local-broker inserts them ahead of
    ankerctl-env (which then points ankerctl at the broker), and --only may name them only
    together with --local-broker.
    """
    local = getattr(args, "local_broker", False)
    registry = dict(TASKS)
    names = list(TASKS)
    if local:
        registry.update(BROKER_TASKS)
        # The firewall task moves ahead of the group: it allows SSH (and enables ufw with
        # --enable-firewall) before the AP exists and before mosquitto checks the firewall.
        names.remove("firewall")
        at = names.index("ankerctl-env")
        names[at:at] = ["firewall", *BROKER_TASKS]

    def check(requested) -> None:
        unknown = [n for n in requested if n not in registry]
        if unknown:
            hint = (
                " (the local broker tasks need --local-broker)"
                if any(n in BROKER_TASKS for n in unknown)
                else ""
            )
            err(f"unknown task(s): {', '.join(unknown)}{hint}")
            sys.exit(2)

    if args.only:
        requested = [n.strip() for n in args.only.split(",") if n.strip()]
        check(requested)
        names = [n for n in names if n in requested]
    if args.skip:
        excluded = {n.strip() for n in args.skip.split(",") if n.strip()}
        check(excluded)
        names = [n for n in names if n not in excluded]
    return [registry[n] for n in names]


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv if argv is not None else sys.argv[1:])

    if args.list:
        print(f"{C.BOLD}Available tasks (execution order):{C.OFF}")
        for name, t in TASKS.items():
            print(f"  {name:<18} {t.summary}")
        if args.local_broker:
            print(
                f"{C.BOLD}With --local-broker (before ankerctl-env, after the firewall task, "
                f"which moves ahead of them):{C.OFF}"
            )
            for name, t in BROKER_TASKS.items():
                print(f"  {name:<18} {t.summary}")
        return 0

    if args.renew_broker_cert:
        if not args.dry_run and os.geteuid() != 0:
            err("--renew-broker-cert needs root")
            return 1
        return renew_broker_cert(Context(dry_run=args.dry_run, assume_yes=True))

    given_broker_options = [o for o in BROKER_OPTIONS if getattr(args, o) is not None]
    if given_broker_options and not args.local_broker:
        err("the printer AP and broker options need --local-broker")
        return 2
    if args.cloud_broker and (args.only or args.skip):
        err("--cloud-broker runs its own fixed steps; drop --only/--skip")
        return 2
    broker_state = None
    if args.local_broker:
        try:
            recorded_broker = read_broker_state()
        except PermissionError:
            if not args.dry_run:
                raise
            warn(
                f"cannot read {BROKER_STATE_FILE} without root: previewing with defaults"
            )
            recorded_broker = {}
        try:
            broker_state = resolve_broker_state(args, recorded_broker)
        except (OSError, ValueError) as exc:
            # The message names the option or file, never a passphrase or password.
            err(str(exc))
            return 2

    if args.renew_lan_cert:
        if not args.dry_run and os.geteuid() != 0:
            err("--renew-lan-cert needs root")
            return 1
        return renew_lan_cert(Context(dry_run=args.dry_run, assume_yes=True))

    if args.no_lan_site:
        lan_addresses, lan_cidr = (), None
    elif args.lan_site is not None or args.lan_cidr is not None:
        if not (args.lan_site and args.lan_cidr):
            err("--lan-site and --lan-cidr go together")
            return 2
        try:
            lan_addresses, lan_cidr = validate_lan_site(
                args.lan_site.split(","), args.lan_cidr
            )
        except ValueError as exc:
            err(str(exc))
            return 2
    else:
        lan_addresses, lan_cidr = default_lan_site(CADDYFILE)
    recorded_auth, recorded_ca = default_lan_options(CADDYFILE)
    lan_auth = args.lan_auth or recorded_auth or "basic"
    lan_ca = args.lan_ca or recorded_ca or "caddy"
    octoprint_pairing = (
        args.octoprint_pairing
        if args.octoprint_pairing is not None
        else default_octoprint_pairing(CADDYFILE)
    )
    try:
        disk_quotas = disk_quotas_from_args(args)
    except ValueError as exc:
        err(str(exc))
        return 2

    ctx = Context(
        dry_run=args.dry_run,
        assume_yes=args.assume_yes,
        ankerctl_dir=args.ankerctl_dir,
        service_user=args.service_user,
        hostname=args.hostname or default_hostname(CADDYFILE),
        lan_addresses=lan_addresses,
        lan_cidr=lan_cidr,
        lan_auth=lan_auth,
        lan_ca=lan_ca,
        octoprint_pairing=octoprint_pairing,
        captures_dir=args.captures_dir,
        backup_dir=args.backup_dir,
        log2ram_size=args.log2ram_size,
        enable_firewall=args.enable_firewall,
        install_tailscale=args.install_tailscale,
        install_ankerctl=args.install_ankerctl,
        ssh_password_fallback=args.ssh_password_fallback,
        ankerctl_repo=args.ankerctl_repo,
        ankerctl_ref=args.ankerctl_ref,
        disk_quotas=disk_quotas,
        clear_disk_quotas=args.no_disk_quotas,
        local_broker=args.local_broker,
        cloud_broker=args.cloud_broker,
        broker=broker_state,
    )

    if args.cloud_broker:
        tasks = [CLOUD_BROKER_TASK, TASKS["ankerctl-env"], TASKS["ankerctl-service"]]
    else:
        tasks = select_tasks(args)
    needs_root = any(t.needs_root for t in tasks)
    if needs_root and not ctx.dry_run and os.geteuid() != 0:
        err("this run needs root; re-run with sudo, or use --dry-run")
        return 2

    print(
        f"{C.BOLD}ankerctl host provisioning{C.OFF} "
        f"({'dry run' if ctx.dry_run else 'live'}) -- {len(tasks)} task(s)\n"
    )

    unpreviewed: list[str] = []
    for t in tasks:
        print(f"{C.BOLD}== {t.name}{C.OFF}: {t.summary}")
        try:
            t.func(ctx)
        except TaskError as exc:
            err(f"task '{t.name}' failed: {exc}")
            return 1
        except PermissionError as exc:
            if not ctx.dry_run or os.geteuid() == 0:
                raise  # a live run, or root itself was refused: a real error
            # A dry run as a normal user cannot read root-only files such as /etc/ankerctl.env;
            # preview the rest instead of stopping with a traceback.
            what = exc.filename or exc
            skip(f"cannot preview '{t.name}' without root ({what})")
            unpreviewed.append(t.name)
        except KeyboardInterrupt:
            err("interrupted")
            return 1
        print()

    print(f"{C.BOLD}Summary{C.OFF}")
    if unpreviewed:
        warn(
            f"preview incomplete: {', '.join(unpreviewed)} need root to preview; run the dry run with sudo"
        )
    if ctx.changed:
        for line in ctx.changed:
            ok(line)
    else:
        skip("no changes were necessary")
    return 0


if __name__ == "__main__":
    sys.exit(main())
