"""Tests for the provisioning script's Raspberry Pi OS trixie support.

Raspberry Pi OS trixie (Debian 13) changes what the script relies on: the release is read from
/etc/os-release (trixie Lite has no lsb_release), the Tailscale repository path depends on the
distribution ID, /etc/sysctl.conf is no longer read, and log2ram must come from azlux with an
apt pin. These tests pin those decisions; no root, apt or network access is needed.
"""

import importlib.util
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


def _ctx(prov, **kw):
    kw.setdefault("assume_yes", True)
    return prov.Context(**kw)


def _record(prov, monkeypatch, outputs=None):
    calls = []

    def fake_run(ctx, cmd, check=True, capture=False, **kw):
        calls.append(cmd)
        if cmd[-3:-1] == ["-m", "venv"] and not ctx.dry_run:
            (Path(cmd[-1]) / "bin").mkdir(
                parents=True, exist_ok=True
            )  # as `python3 -m venv` would
        for prefix, out in (outputs or {}).items():
            if " ".join(cmd).startswith(prefix):
                return out
        return ""

    monkeypatch.setattr(prov, "run", fake_run)
    return calls


TRIXIE_32 = 'PRETTY_NAME="Raspbian GNU/Linux 13 (trixie)"\nID=raspbian\nID_LIKE=debian\nVERSION_CODENAME=trixie\n'
TRIXIE_64 = (
    'PRETTY_NAME="Debian GNU/Linux 13 (trixie)"\nID=debian\nVERSION_CODENAME=trixie\n'
)
BOOKWORM_32 = "ID=raspbian\nVERSION_CODENAME=bookworm\n"


def test_os_release_parses_quoted_and_bare_values(prov, tmp_path):
    p = tmp_path / "os-release"
    p.write_text(TRIXIE_32 + "# comment\n\nBROKEN LINE\n")
    osr = prov.os_release(p)
    assert osr["ID"] == "raspbian"
    assert osr["VERSION_CODENAME"] == "trixie"
    assert osr["PRETTY_NAME"] == "Raspbian GNU/Linux 13 (trixie)"
    assert prov.os_release(tmp_path / "missing") == {}


@pytest.mark.parametrize(
    "text, expected",
    [
        (TRIXIE_32, ("raspbian", "trixie")),
        (TRIXIE_64, ("debian", "trixie")),
        (BOOKWORM_32, ("raspbian", "bookworm")),
    ],
)
def test_tailscale_repo_follows_the_distribution(prov, tmp_path, text, expected):
    p = tmp_path / "os-release"
    p.write_text(text)
    assert prov.tailscale_repo(prov.os_release(p)) == expected


def test_tailscale_repo_refuses_an_unknown_release(prov):
    with pytest.raises(prov.TaskError):
        prov.tailscale_repo({"ID": "ubuntu", "VERSION_CODENAME": "noble"})
    with pytest.raises(prov.TaskError):
        prov.tailscale_repo({"ID": "raspbian"})


@pytest.mark.parametrize(
    "before, after",
    [
        (
            "console=tty1 root=PARTUUID=ab-02 rootfstype=ext4 rootwait\n",
            "console=tty1 root=PARTUUID=ab-02 rootfstype=ext4 rootwait cgroup_enable=memory\n",
        ),
        (
            "console=tty1 rootwait cgroup_enable=memory cgroup_memory=1\n",
            "console=tty1 rootwait cgroup_enable=memory cgroup_memory=1\n",
        ),
        ("a  b\n\n", "a b cgroup_enable=memory\n"),
    ],
)
def test_cmdline_flags_are_added_once_on_one_line(prov, before, after):
    assert prov.with_cmdline_flags(before, ("cgroup_enable=memory",)) == after


def test_cgroup_task_writes_the_flag_and_asks_for_a_reboot(prov, tmp_path, monkeypatch):
    cmdline = tmp_path / "cmdline.txt"
    cmdline.write_text("console=tty1 rootwait\n")
    monkeypatch.setattr(prov, "CMDLINE", cmdline)
    ctx = _ctx(prov)
    prov.t_cgroup(ctx)
    assert cmdline.read_text() == "console=tty1 rootwait cgroup_enable=memory\n"
    assert any("reboot" in c for c in ctx.changed)
    assert list(tmp_path.glob("cmdline.txt.bak.*")), "the original line is kept"
    ctx2 = _ctx(prov)
    prov.t_cgroup(ctx2)
    assert ctx2.changed == []


def test_cgroup_task_leaves_an_oddly_spaced_line_alone_when_the_flag_is_there(
    prov, tmp_path, monkeypatch
):
    cmdline = tmp_path / "cmdline.txt"
    cmdline.write_text(
        "console=tty1  rootwait cgroup_enable=memory"
    )  # no newline, double space
    monkeypatch.setattr(prov, "CMDLINE", cmdline)
    prov.t_cgroup(_ctx(prov))
    assert cmdline.read_text() == "console=tty1  rootwait cgroup_enable=memory"
    assert not list(tmp_path.glob("cmdline.txt.bak.*"))


def test_cgroup_task_skips_without_a_boot_partition(prov, tmp_path, monkeypatch):
    monkeypatch.setattr(prov, "CMDLINE", tmp_path / "absent.txt")
    ctx = _ctx(prov)
    prov.t_cgroup(ctx)
    assert ctx.changed == []


def test_sysctl_goes_to_sysctl_d_not_sysctl_conf(prov, tmp_path, monkeypatch):
    target = tmp_path / "sysctl.d" / "90-ankerctl.conf"
    monkeypatch.setattr(prov, "SYSCTL_FILE", target)
    monkeypatch.setattr(prov, "have_cmd", lambda name: True)
    calls = _record(prov, monkeypatch)
    prov.t_sysctl(_ctx(prov))
    assert "vm.min_free_kbytes = 16384" in target.read_text()
    assert ["sysctl", "-p", str(target)] in calls


def test_sysctl_without_procps_still_writes_the_file(prov, tmp_path, monkeypatch):
    target = tmp_path / "90-ankerctl.conf"
    monkeypatch.setattr(prov, "SYSCTL_FILE", target)
    monkeypatch.setattr(prov, "have_cmd", lambda name: False)
    calls = _record(prov, monkeypatch)
    prov.t_sysctl(_ctx(prov))
    assert target.exists() and calls == []


def test_log2ram_uses_the_release_suite_and_pins_azlux(prov, tmp_path, monkeypatch):
    repos = []
    monkeypatch.setattr(
        prov,
        "add_apt_repo",
        lambda ctx, name, key_url, repo_line, **kw: repos.append(repo_line),
    )
    monkeypatch.setattr(prov, "apt_install", lambda *a, **k: None)
    monkeypatch.setattr(
        prov,
        "os_release",
        lambda path=None: {"ID": "raspbian", "VERSION_CODENAME": "trixie"},
    )
    pin = tmp_path / "log2ram-azlux"
    monkeypatch.setattr(prov, "LOG2RAM_PIN", pin)
    monkeypatch.setattr(prov, "LOG2RAM_CONF", tmp_path / "log2ram.conf")
    prov.t_log2ram(_ctx(prov))
    assert repos == [
        "deb [signed-by={keyring}] http://packages.azlux.fr/debian/ trixie main"
    ]
    text = pin.read_text()
    assert "Package: log2ram" in text
    assert "Pin: origin packages.azlux.fr" in text
    assert "Pin-Priority: 1001" in text


def test_packages_include_git_and_venv_for_the_ankerctl_install(prov, monkeypatch):
    installed = []
    _record(prov, monkeypatch)
    monkeypatch.setattr(
        prov, "apt_install", lambda ctx, pkgs, **k: installed.extend(pkgs)
    )
    prov.t_packages(_ctx(prov))
    for pkg in ("ffmpeg", "git", "python3-venv"):
        assert pkg in installed


# --- installing ankerctl itself ----------------------------------------------------------


@pytest.fixture
def user(prov, monkeypatch, tmp_path):
    monkeypatch.setattr(
        prov.pwd,
        "getpwnam",
        lambda name: types.SimpleNamespace(
            pw_dir=str(tmp_path), pw_uid=1000, pw_gid=1000
        ),
    )


def test_install_is_skipped_unless_requested(prov, monkeypatch, tmp_path, user):
    calls = _record(prov, monkeypatch)
    prov.t_ankerctl_install(_ctx(prov, ankerctl_dir=tmp_path / "ankerctl"))
    assert calls == []


def _git(target, *rest):
    return ["runuser", "-u", "pi", "--", "git", "-C", str(target), *rest]


def test_install_clones_the_ref_and_builds_the_venv_as_the_service_user(
    prov, monkeypatch, tmp_path, user
):
    target = tmp_path / "ankerctl"
    outputs = {
        " ".join(
            _git(target, "rev-parse", "--verify", "--quiet", "v1.14.0")
        ): "abc123\n"
    }
    calls = _record(prov, monkeypatch, outputs=outputs)
    monkeypatch.setattr(prov, "have_cmd", lambda name: False)
    ctx = _ctx(
        prov,
        ankerctl_dir=target,
        install_ankerctl=True,
        ankerctl_repo="https://github.com/example/ankermake-m5-protocol.git",
        ankerctl_ref="v1.14.0",
    )
    prov.t_ankerctl_install(ctx)
    as_user = ["runuser", "-u", "pi", "--"]
    assert (
        as_user
        + ["git", "clone", "--no-checkout", "--", ctx.ankerctl_repo, str(target)]
        in calls
    )
    assert _git(target, "checkout", "--detach", "v1.14.0") in calls
    assert as_user + ["python3", "-m", "venv", str(target / ".venv")] in calls
    pip = as_user + [
        str(target / ".venv/bin/python"),
        "-m",
        "pip",
        "install",
        "-r",
        str(target / "requirements.txt"),
    ]
    assert pip in calls
    assert all(c[:4] == as_user for c in calls), "never builds as root"
    assert any("v1.14.0" in c for c in ctx.changed)


def test_the_python_floor_is_checked_before_the_checkout_changes(
    prov, monkeypatch, tmp_path, user
):
    target = tmp_path / "ankerctl"
    (target / ".git").mkdir(parents=True)
    outputs = {
        " ".join(_git(target, "status")): "",
        " ".join(_git(target, "rev-parse")): "abc123\n",
        " ".join(_git(target, "show")): "[project]\n  requires-python = '>=3.99'\n",
        "runuser -u pi -- python3 -c": "3.11\n",
    }
    calls = _record(prov, monkeypatch, outputs=outputs)
    ctx = _ctx(prov, ankerctl_dir=target, install_ankerctl=True, ankerctl_ref="v9.0.0")
    with pytest.raises(prov.TaskError, match="3.99"):
        prov.t_ankerctl_install(ctx)
    assert not [c for c in calls if "checkout" in c], (
        "the deployed checkout is untouched"
    )


def test_install_is_idempotent_when_already_at_the_ref(
    prov, monkeypatch, tmp_path, user
):
    target = tmp_path / "ankerctl"
    (target / ".git").mkdir(parents=True)
    have = f"{sys.version_info[0]}.{sys.version_info[1]}"
    (target / ".venv/bin").mkdir(parents=True)
    (target / ".venv/bin/python").write_text("")
    (target / f".venv/lib/python{have}").mkdir(parents=True)
    (target / ".venv/.provisioned-commit").write_text("abc123\n")
    calls = _record(
        prov, monkeypatch, outputs={" ".join(_git(target, "rev-parse")): "abc123\n"}
    )
    ctx = _ctx(prov, ankerctl_dir=target, install_ankerctl=True, ankerctl_ref="main")
    prov.t_ankerctl_install(ctx)
    marker = str(target / ".venv/.provisioned-commit")
    assert not [
        c for c in calls if "checkout" in c or "pip" in c or "venv" in c or marker in c
    ]
    assert ctx.changed == []


def test_a_venv_for_another_python_is_moved_out_of_the_checkout(
    prov, monkeypatch, tmp_path, user
):
    target = tmp_path / "ankerctl"
    (target / ".git").mkdir(parents=True)
    (target / ".venv/lib/python3.1").mkdir(parents=True)
    outputs = {
        " ".join(_git(target, "rev-parse")): "abc123\n",
        "runuser -u pi -- python3 -c": "3.13\n",
    }
    calls = _record(prov, monkeypatch, outputs=outputs)
    monkeypatch.setattr(prov, "have_cmd", lambda name: False)
    prov.t_ankerctl_install(
        _ctx(prov, ankerctl_dir=target, install_ankerctl=True, ankerctl_ref="main")
    )
    moves = [c for c in calls if c[4:6] == ["mv", "-T"]]
    assert moves and moves[0][:4] == ["runuser", "-u", "pi", "--"], (
        "moved by the service user"
    )
    assert moves[0][-2] == str(target / ".venv")
    assert Path(moves[0][-1]).parent == tmp_path, "kept beside the checkout, not in it"
    assert Path(moves[0][-1]).name.startswith(".ankerctl-venv.bak.")
    assert [
        "runuser",
        "-u",
        "pi",
        "--",
        "python3",
        "-m",
        "venv",
        str(target / ".venv"),
    ] in calls


def test_a_dry_run_records_no_changes(prov, monkeypatch, tmp_path, user):
    _record(prov, monkeypatch)
    ctx = _ctx(
        prov, dry_run=True, ankerctl_dir=tmp_path / "ankerctl", install_ankerctl=True
    )
    prov.t_ankerctl_install(ctx)
    assert ctx.changed == []


def test_an_update_restarts_a_running_service(prov, monkeypatch, tmp_path, user):
    target = tmp_path / "ankerctl"
    (target / ".git").mkdir(parents=True)
    outputs = {
        " ".join(_git(target, "rev-parse", "HEAD")): "old000\n",
        " ".join(_git(target, "rev-parse")): "abc123\n",
    }
    calls = _record(prov, monkeypatch, outputs=outputs)
    monkeypatch.setattr(prov, "have_cmd", lambda name: True)
    prov.t_ankerctl_install(
        _ctx(prov, ankerctl_dir=target, install_ankerctl=True, ankerctl_ref="main")
    )
    assert ["systemctl", "try-restart", "ankerctl.service"] in calls


def test_install_refuses_a_dirty_checkout(prov, monkeypatch, tmp_path, user):
    target = tmp_path / "ankerctl"
    (target / ".git").mkdir(parents=True)
    _record(
        prov, monkeypatch, outputs={"runuser -u pi -- git -C": " M web/__init__.py\n"}
    )
    ctx = _ctx(prov, ankerctl_dir=target, install_ankerctl=True, ankerctl_ref="main")
    with pytest.raises(prov.TaskError, match="local changes"):
        prov.t_ankerctl_install(ctx)


def test_install_refuses_a_python_older_than_the_checkout_needs(
    prov, monkeypatch, tmp_path, user
):
    target = tmp_path / "ankerctl"
    target.mkdir()
    (target / "pyproject.toml").write_text('[project]\nrequires-python = ">=3.13"\n')
    assert prov.required_python(target) == (3, 13)
    assert prov.required_python_text("  requires-python = '>= 3.12'") == (3, 12)
    with pytest.raises(prov.TaskError, match="3.13"):
        prov.check_python_for(target, (3, 11))
    prov.check_python_for(target, (3, 13))
    prov.check_python_for(tmp_path / "no-pyproject", (3, 9))


@pytest.mark.parametrize("ref", ["--upload-pack=evil", "a b", "", "x;rm"])
def test_install_rejects_unsafe_refs(prov, ref):
    with pytest.raises(prov.TaskError):
        prov.validate_git_ref(ref)


def test_preflight_tolerates_a_missing_checkout_when_install_is_requested(
    prov, monkeypatch, tmp_path, user
):
    probes = []

    def fake_run(cmd, *a, **k):
        probes.append(cmd)
        return types.SimpleNamespace(returncode=1, stdout="")

    monkeypatch.setattr(prov.subprocess, "run", fake_run)
    monkeypatch.setattr(prov, "have_cmd", lambda name: True)
    ctx = _ctx(prov, ankerctl_dir=tmp_path / "absent", install_ankerctl=True)
    prov.t_preflight(ctx)  # no TaskError: the install task creates it
    assert ["pgrep", "-fa", "ankerctl.py"] in probes, (
        "the duplicate-process check still runs"
    )
    half = tmp_path / "half"
    (half / ".venv/bin").mkdir(parents=True)
    (half / ".venv/bin/python").write_text("")
    prov.t_preflight(
        _ctx(prov, ankerctl_dir=half, install_ankerctl=True)
    )  # venv but no checkout
    with pytest.raises(prov.TaskError):
        prov.t_preflight(_ctx(prov, ankerctl_dir=tmp_path / "absent"))


def test_update_checks_out_the_fetched_branch_not_the_stale_local_one(
    prov, monkeypatch, tmp_path, user
):
    target = tmp_path / "ankerctl"
    (target / ".git").mkdir(parents=True)
    outputs = {
        " ".join(_git(target, "rev-parse", "HEAD")): "old000\n",
        " ".join(_git(target, "rev-parse")): "abc123\n",
    }
    calls = _record(prov, monkeypatch, outputs=outputs)
    monkeypatch.setattr(prov, "have_cmd", lambda name: False)
    prov.t_ankerctl_install(
        _ctx(prov, ankerctl_dir=target, install_ankerctl=True, ankerctl_ref="main")
    )
    assert _git(target, "fetch", "--tags", "origin") in calls
    assert _git(target, "checkout", "--detach", "origin/main") in calls


def test_tailscale_dry_run_previews_on_an_unknown_release(prov, monkeypatch):
    repos = []
    monkeypatch.setattr(
        prov,
        "os_release",
        lambda path=None: {"ID": "ubuntu", "VERSION_CODENAME": "noble"},
    )
    monkeypatch.setattr(
        prov,
        "add_apt_repo",
        lambda ctx, name, key_url, repo_line, **kw: repos.append(key_url),
    )
    monkeypatch.setattr(prov, "apt_install", lambda *a, **k: None)
    monkeypatch.setattr(prov, "systemd_enable", lambda *a, **k: None)
    prov.t_tailscale(_ctx(prov, dry_run=True, install_tailscale=True))
    assert repos and "<release>" in repos[0]
    with pytest.raises(prov.TaskError):
        prov.t_tailscale(_ctx(prov, install_tailscale=True))


def test_indented_comments_in_os_release_are_ignored(prov, tmp_path):
    p = tmp_path / "os-release"
    p.write_text("  # ID=evil\nID=raspbian\n")
    assert prov.os_release(p)["ID"] == "raspbian"


def test_probes_skip_cleanly_where_systemd_and_procps_are_absent(
    prov, monkeypatch, tmp_path, user
):
    """A dry run in a container or on a desktop must preview, not crash on a missing tool."""

    def no_such_tool(cmd, *a, **k):
        raise FileNotFoundError(cmd[0])

    monkeypatch.setattr(prov.subprocess, "run", no_such_tool)
    monkeypatch.setattr(prov, "have_cmd", lambda name: False)
    ctx = _ctx(prov, dry_run=True, ankerctl_dir=tmp_path)
    (tmp_path / "ankerctl.py").write_text("")
    (tmp_path / ".venv/bin").mkdir(parents=True)
    (tmp_path / ".venv/bin/python").write_text("")
    prov.t_preflight(ctx)
    prov.t_prune_octoprint(ctx)
    prov.t_verify(ctx)


def test_an_interrupted_pip_install_is_redone(prov, monkeypatch, tmp_path, user):
    target = tmp_path / "ankerctl"
    (target / ".git").mkdir(parents=True)
    have = f"{sys.version_info[0]}.{sys.version_info[1]}"
    (target / ".venv/bin").mkdir(parents=True)
    (target / ".venv/bin/python").write_text("")
    (target / f".venv/lib/python{have}").mkdir(
        parents=True
    )  # no marker: pip never finished
    calls = _record(
        prov, monkeypatch, outputs={" ".join(_git(target, "rev-parse")): "abc123\n"}
    )
    monkeypatch.setattr(prov, "have_cmd", lambda name: False)
    prov.t_ankerctl_install(
        _ctx(prov, ankerctl_dir=target, install_ankerctl=True, ankerctl_ref="main")
    )
    assert [c for c in calls if "pip" in c]
    marker = str(target / ".venv/.provisioned-commit")
    write = [c for c in calls if marker in c]
    assert write and write[0][:4] == ["runuser", "-u", "pi", "--"], (
        "written as the service user"
    )
    assert write[0][-2:] == [marker, "abc123"]


def test_a_failed_fresh_install_removes_its_incomplete_clone(
    prov, monkeypatch, tmp_path, user
):
    target = tmp_path / "ankerctl"
    calls = []

    def fake_run(ctx, cmd, check=True, capture=False, **kw):
        calls.append(cmd)
        if "clone" in cmd:
            (target / ".git").mkdir(parents=True)  # what git clone --no-checkout leaves
        return ""  # every rev-parse fails: the ref does not exist

    monkeypatch.setattr(prov, "run", fake_run)
    ctx = _ctx(
        prov, ankerctl_dir=target, install_ankerctl=True, ankerctl_ref="no-such-ref"
    )
    with pytest.raises(prov.TaskError):
        prov.t_ankerctl_install(ctx)
    assert ["runuser", "-u", "pi", "--", "rm", "-rf", "--", str(target)] in calls, (
        "the clone is removed, by its owner, so a retry starts from a clean slate"
    )


def test_a_failed_install_never_removes_a_directory_it_did_not_create(
    prov, monkeypatch, tmp_path, user
):
    target = tmp_path / "ankerctl"
    target.mkdir()
    (target / "keep.txt").write_text("mine")
    monkeypatch.setattr(prov, "run", lambda ctx, cmd, **kw: "")
    with pytest.raises(prov.TaskError):
        prov.t_ankerctl_install(
            _ctx(prov, ankerctl_dir=target, install_ankerctl=True, ankerctl_ref="x")
        )
    assert (target / "keep.txt").read_text() == "mine"


def test_log2ram_dry_run_records_no_change(prov, tmp_path, monkeypatch):
    monkeypatch.setattr(prov, "add_apt_repo", lambda *a, **k: None)
    monkeypatch.setattr(prov, "apt_install", lambda *a, **k: None)
    monkeypatch.setattr(prov, "LOG2RAM_PIN", tmp_path / "pin")
    monkeypatch.setattr(prov, "LOG2RAM_CONF", tmp_path / "log2ram.conf")
    ctx = _ctx(prov, dry_run=True)
    prov.t_log2ram(ctx)
    assert ctx.changed == [] and not (tmp_path / "pin").exists()


def test_apt_keeps_config_files_placed_before_the_package(prov, monkeypatch):
    """The state transplant puts /etc/caddy/Caddyfile in place before Caddy is installed.

    Without these options dpkg stops at its conffile prompt (no terminal: apt exits 100) and the
    package is left unconfigured; with them the existing file is kept and the package's own
    version is saved as Caddyfile.dpkg-dist.
    """
    calls = []
    monkeypatch.setattr(prov, "run", lambda ctx, cmd, **kw: calls.append(cmd) or "")
    monkeypatch.setattr(prov, "_dpkg_installed", lambda ctx, pkg: False)
    prov.apt_install(_ctx(prov), ["caddy"])
    cmd = calls[0]
    assert (
        "-o" in cmd
        and "Dpkg::Options::=--force-confdef" in cmd
        and "Dpkg::Options::=--force-confold" in cmd
    )
    assert cmd[-1] == "caddy"


def test_install_uses_the_lock_file_when_the_ref_has_one(
    prov, monkeypatch, tmp_path, user
):
    """T-04.1-05: the Pi installs the same versions as CI and Docker when the release has a lock."""
    target = tmp_path / "ankerctl"
    (target / ".git").mkdir(parents=True)
    (target / "requirements.lock").write_text("flask==3.1.3\n")
    outputs = {
        " ".join(_git(target, "rev-parse", "HEAD")): "old000\n",
        " ".join(_git(target, "rev-parse")): "abc123\n",
    }
    calls = _record(prov, monkeypatch, outputs=outputs)
    monkeypatch.setattr(prov, "have_cmd", lambda name: False)
    prov.t_ankerctl_install(
        _ctx(prov, ankerctl_dir=target, install_ankerctl=True, ankerctl_ref="main")
    )
    pip = [c for c in calls if "pip" in c and "install" in c]
    assert pip and pip[0][-1] == str(target / "requirements.lock")


def test_install_falls_back_to_requirements_txt_without_a_lock(
    prov, monkeypatch, tmp_path, user
):
    target = tmp_path / "ankerctl"
    (target / ".git").mkdir(parents=True)
    outputs = {
        " ".join(_git(target, "rev-parse", "HEAD")): "old000\n",
        " ".join(_git(target, "rev-parse")): "abc123\n",
    }
    calls = _record(prov, monkeypatch, outputs=outputs)
    monkeypatch.setattr(prov, "have_cmd", lambda name: False)
    prov.t_ankerctl_install(
        _ctx(prov, ankerctl_dir=target, install_ankerctl=True, ankerctl_ref="main")
    )
    pip = [c for c in calls if "pip" in c and "install" in c]
    assert pip and pip[0][-1] == str(target / "requirements.txt")
