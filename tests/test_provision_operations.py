"""Tests for the v1.17.0 operations changes folded into the provisioning script (T-07.4-01).

From ankerctl 1.17 the unit runs gunicorn and stops with SIGTERM, the install task checks the
lock's hashes, and /etc/ankerctl.env can carry opt-in disk limits. Older releases keep the
development server and SIGINT, and a lock without hashes installs as before. No root, apt,
systemd or network access is needed.
"""

import importlib.util
import sys
import types
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "deploy" / "provision_ankerctl_host.py"
HASH = "--hash=sha256:" + "0123456789abcdef" * 4


@pytest.fixture(scope="module")
def prov():
    spec = importlib.util.spec_from_file_location("provision_ankerctl_host", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def user(prov, monkeypatch, tmp_path):
    monkeypatch.setattr(
        prov.pwd,
        "getpwnam",
        lambda name: types.SimpleNamespace(
            pw_dir=str(tmp_path), pw_uid=1000, pw_gid=1000
        ),
    )


def _ctx(prov, **kw):
    kw.setdefault("assume_yes", True)
    return prov.Context(**kw)


def _record(prov, monkeypatch, outputs=None):
    calls = []

    def fake_run(ctx, cmd, check=True, capture=False, **kw):
        calls.append(cmd)
        for prefix, out in (outputs or {}).items():
            if " ".join(cmd).startswith(prefix):
                return out
        return ""

    monkeypatch.setattr(prov, "run", fake_run)
    return calls


def _checkout(path: Path, version: str | None) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    if version is not None:
        (path / "pyproject.toml").write_text(
            f'[project]\nname = "ankerctl"\nversion = "{version}"\n'
        )
    return path


def _directives(unit: str) -> dict[str, str]:
    out = {}
    for line in unit.splitlines():
        if line and not line.startswith(("#", "[")):
            key, _, value = line.partition("=")
            assert key not in out, f"{key} set twice"
            out[key] = value
    return out


# --- The unit -------------------------------------------------------------------------------


@pytest.mark.parametrize("version", [(1, 17), (1, 18), (2, 0)])
def test_ankerctl_1_17_runs_gunicorn_and_stops_with_sigterm(prov, tmp_path, version):
    ctx = _ctx(prov, ankerctl_dir=Path("/home/pi/ankerctl"))
    unit = _directives(prov.ankerctl_unit(ctx, version, Path("/home/pi")))
    assert unit["ExecStart"] == (
        "/home/pi/ankerctl/.venv/bin/python /home/pi/ankerctl/ankerctl.py "
        "-q webserver run --server gunicorn"
    )
    assert unit["KillSignal"] == "SIGTERM"
    assert unit["KillMode"] == "mixed"
    assert unit["TimeoutStopSec"] == "30"


@pytest.mark.parametrize("version", [(1, 16), (1, 12), None])
def test_older_or_unknown_ankerctl_keeps_the_development_server_and_sigint(
    prov, version
):
    """Before 1.17 there is no --server option and no SIGTERM handler."""
    ctx = _ctx(prov, ankerctl_dir=Path("/home/pi/ankerctl"))
    unit = _directives(prov.ankerctl_unit(ctx, version, Path("/home/pi")))
    assert unit["ExecStart"].endswith("ankerctl.py -q webserver run")
    assert "--server" not in unit["ExecStart"]
    assert unit["KillSignal"] == "SIGINT"
    assert "KillMode" not in unit
    assert unit["TimeoutStopSec"] == "20"


@pytest.mark.parametrize("version", [(1, 17), (1, 16)])
def test_limits_and_sandboxing_apply_to_every_release(prov, version):
    ctx = _ctx(prov, ankerctl_dir=Path("/home/pi/ankerctl"))
    unit = _directives(prov.ankerctl_unit(ctx, version, Path("/home/pi")))
    expected = {
        "Documentation": "https://github.com/doublegate/ankermake-m5-protocol",
        "MemoryHigh": "448M",
        "MemoryMax": "640M",
        "CPUQuota": "300%",
        "TasksMax": "256",
        "UMask": "0077",
        "ProtectKernelModules": "true",
        "LockPersonality": "true",
        "NoNewPrivileges": "true",
        "ProtectSystem": "full",
        "ReadWritePaths": "/home/pi/.config/ankerctl",
        "User": "pi",
        "EnvironmentFile": "/etc/ankerctl.env",
    }
    assert {k: unit.get(k) for k in expected} == expected
    # Logs stay in the journal on the Pi: no log directory, no log files on the SD card.
    assert "LogsDirectory" not in unit


def _service_env(prov, monkeypatch, tmp_path, version):
    checkout = _checkout(tmp_path / "ankerctl", version)
    unit_path = tmp_path / "ankerctl.service"
    monkeypatch.setattr(prov, "ANKERCTL_UNIT", unit_path)
    calls = _record(prov, monkeypatch)
    return _ctx(prov, ankerctl_dir=checkout), unit_path, calls


def test_the_service_task_reads_the_checkout_version(prov, monkeypatch, tmp_path, user):
    ctx, unit_path, calls = _service_env(prov, monkeypatch, tmp_path, "1.17.0")
    prov.t_ankerctl_service(ctx)
    assert "--server gunicorn" in unit_path.read_text()
    assert ["systemctl", "daemon-reload"] in calls
    assert ["systemctl", "enable", "ankerctl.service"] in calls
    # A running service must pick up the new unit: restart, not enable --now.
    assert calls[-1] == ["systemctl", "restart", "ankerctl.service"]


def test_a_new_unit_that_fails_to_start_fails_the_task(
    prov, monkeypatch, tmp_path, user
):
    """Writing a unit that cannot start (say, no env file yet) must not report success."""
    checkout = _checkout(tmp_path / "ankerctl", "1.17.0")
    monkeypatch.setattr(prov, "ANKERCTL_UNIT", tmp_path / "ankerctl.service")

    def fake_run(ctx, cmd, check=True, capture=False, **kw):
        if cmd[:2] == ["systemctl", "restart"] and check:
            raise prov.TaskError(
                "command failed (1): systemctl restart ankerctl.service"
            )
        return ""

    monkeypatch.setattr(prov, "run", fake_run)
    with pytest.raises(prov.TaskError):
        prov.t_ankerctl_service(_ctx(prov, ankerctl_dir=checkout))


def test_the_service_task_keeps_sigint_for_an_older_checkout(
    prov, monkeypatch, tmp_path, user
):
    ctx, unit_path, _ = _service_env(prov, monkeypatch, tmp_path, "1.16.0")
    prov.t_ankerctl_service(ctx)
    text = unit_path.read_text()
    assert "KillSignal=SIGINT" in text and "--server" not in text


def test_an_unchanged_unit_is_not_rewritten_but_the_service_restarts(
    prov, monkeypatch, tmp_path, user
):
    ctx, _, calls = _service_env(prov, monkeypatch, tmp_path, "1.17.0")
    prov.t_ankerctl_service(ctx)
    calls.clear()
    prov.t_ankerctl_service(ctx)
    assert calls == [["systemctl", "restart", "ankerctl.service"]]


# --- The install command --------------------------------------------------------------------


def test_a_lock_with_hashes_installs_in_hash_checking_mode(prov, tmp_path):
    lock = tmp_path / "requirements.lock"
    lock.write_text(f"flask==3.1.3 \\\n    {HASH}\n")
    venv_python = tmp_path / ".venv/bin/python"
    assert prov.pip_install_cmd(venv_python, lock) == [
        str(venv_python),
        "-m",
        "pip",
        "install",
        "--only-binary=:all:",
        "--require-hashes",
        "--index-url",
        "https://www.piwheels.org/simple",
        "--extra-index-url",
        "https://pypi.org/simple",
        "-r",
        str(lock),
    ]


@pytest.mark.parametrize(
    ("name", "text"),
    [
        ("requirements.lock", "flask==3.1.3\n"),  # fork 1.14 to 1.16: pinned, no hashes
        ("requirements.lock", "# --hash=sha256:short\nflask==3.1.3\n"),
        (
            "requirements.txt",
            f"flask>=3\n    {HASH}\n",
        ),  # only the lock is trusted for it
    ],
)
def test_other_requirement_files_install_as_before(prov, tmp_path, name, text):
    reqs = tmp_path / name
    reqs.write_text(text)
    venv_python = tmp_path / ".venv/bin/python"
    assert prov.pip_install_cmd(venv_python, reqs) == [
        str(venv_python),
        "-m",
        "pip",
        "install",
        "-r",
        str(reqs),
    ]


def test_a_missing_requirements_file_installs_as_before(prov, tmp_path):
    reqs = tmp_path / "requirements.lock"
    assert "--require-hashes" not in prov.pip_install_cmd(tmp_path / "python", reqs)


def _git(target, *rest):
    return ["runuser", "-u", "pi", "--", "git", "-C", str(target), *rest]


def test_the_install_task_uses_the_hashes_of_a_1_17_lock(
    prov, monkeypatch, tmp_path, user
):
    target = tmp_path / "ankerctl"
    (target / ".git").mkdir(parents=True)
    (target / "requirements.lock").write_text(f"gunicorn==27.0.1 \\\n    {HASH}\n")
    outputs = {
        " ".join(_git(target, "rev-parse", "HEAD")): "old000\n",
        " ".join(_git(target, "rev-parse")): "abc123\n",
    }
    calls = _record(prov, monkeypatch, outputs=outputs)
    monkeypatch.setattr(prov, "have_cmd", lambda name: False)
    prov.t_ankerctl_install(
        _ctx(prov, ankerctl_dir=target, install_ankerctl=True, ankerctl_ref="v1.17.0")
    )
    pip = [c for c in calls if "pip" in c and "install" in c]
    assert len(pip) == 1
    assert pip[0][:4] == ["runuser", "-u", "pi", "--"], "pip never runs as root"
    assert "--require-hashes" in pip[0] and "--only-binary=:all:" in pip[0]
    assert pip[0][-2:] == ["-r", str(target / "requirements.lock")]


# --- Disk limits in /etc/ankerctl.env -------------------------------------------------------


@pytest.fixture
def env(prov, monkeypatch, tmp_path, user):
    """t_ankerctl_env writing to a temporary file, without chown or directory creation."""
    path = tmp_path / "ankerctl.env"
    monkeypatch.setattr(prov, "ENV_FILE", path)

    def fake_write(ctx, target, content, **kw):
        if target.exists() and target.read_text() == content:
            return False
        target.write_text(content)
        return True

    monkeypatch.setattr(prov, "write_file", fake_write)
    monkeypatch.setattr(prov, "ensure_service_dir", lambda ctx, p: None)

    def run_task(**kw):
        prov.t_ankerctl_env(_ctx(prov, captures_dir=tmp_path / "captures", **kw))
        return path.read_text()

    return run_task


def _set_lines(text: str) -> dict[str, str]:
    return dict(
        line.split("=", 1)
        for line in text.splitlines()
        if line and not line.startswith("#") and "=" in line
    )


def test_no_disk_limits_are_written_unless_chosen(prov, env):
    values = _set_lines(env())
    assert not set(prov.DISK_QUOTA_VARS) & set(values)
    assert "ANKERCTL_LOG_DIR" not in values, "logs stay in the journal"


def test_chosen_disk_limits_are_written_and_kept_on_a_rerun(prov, env):
    first = _set_lines(
        env(
            disk_quotas={
                "PRINT_HISTORY_MAX_ARCHIVE_MB": "2048",
                "TIMELAPSE_MAX_STORAGE_MB": "4096",
                "TIMELAPSE_KEEP_RAW_FRAMES": "off",
            }
        )
    )
    assert first["PRINT_HISTORY_MAX_ARCHIVE_MB"] == "2048"
    assert first["TIMELAPSE_MAX_STORAGE_MB"] == "4096"
    assert first["TIMELAPSE_KEEP_RAW_FRAMES"] == "false"
    assert "ANKERCTL_MIN_FREE_MB" not in first

    # A later run without the flags (say --only ankerctl-env for something else) keeps them,
    # and the generated secrets stay the same.
    again = _set_lines(env())
    assert again == first

    # One limit changed, the others kept.
    changed = _set_lines(env(disk_quotas={"ANKERCTL_MIN_FREE_MB": "256"}))
    assert changed["ANKERCTL_MIN_FREE_MB"] == "256"
    assert changed["PRINT_HISTORY_MAX_ARCHIVE_MB"] == "2048"


def test_no_disk_quotas_drops_the_recorded_limits(prov, env):
    env(disk_quotas={"TIMELAPSE_MAX_STORAGE_MB": "4096"})
    values = _set_lines(env(clear_disk_quotas=True))
    assert "TIMELAPSE_MAX_STORAGE_MB" not in values
    assert values["ANKERCTL_API_KEY"], "the secrets survive"


def test_an_unreadable_recorded_limit_is_dropped_without_echoing_it(
    prov, env, tmp_path, capsys
):
    env()
    path = tmp_path / "ankerctl.env"
    path.write_text(path.read_text() + "TIMELAPSE_MAX_STORAGE_MB=lots-of-SECRETISH\n")
    values = _set_lines(env())
    assert "TIMELAPSE_MAX_STORAGE_MB" not in values
    out = capsys.readouterr()
    assert "TIMELAPSE_MAX_STORAGE_MB" in out.out
    assert "SECRETISH" not in out.out + out.err


def test_the_env_task_never_prints_a_value(prov, env, capsys):
    text = env(disk_quotas={"PRINT_HISTORY_MAX_ARCHIVE_MB": "2048"})
    out = capsys.readouterr()
    values = _set_lines(text)
    for key in ("ANKERCTL_API_KEY", "FLASK_SECRET_KEY"):
        assert values[key] and values[key] not in out.out + out.err


@pytest.mark.parametrize(
    ("key", "raw", "value"),
    [
        ("PRINT_HISTORY_MAX_ARCHIVE_MB", "0", "0"),
        ("PRINT_HISTORY_MAX_ARCHIVE_MB", '"2048"', "2048"),
        ("ANKERCTL_MIN_FREE_MB", "064", "64"),
        ("TIMELAPSE_KEEP_RAW_FRAMES", " Yes ", "true"),
        ("TIMELAPSE_KEEP_RAW_FRAMES", "0", "false"),
    ],
)
def test_disk_limit_values_are_canonical(prov, key, raw, value):
    assert prov.disk_quota_value(key, raw) == value


@pytest.mark.parametrize(
    ("key", "raw"),
    [
        ("PRINT_HISTORY_MAX_ARCHIVE_MB", "-1"),
        ("PRINT_HISTORY_MAX_ARCHIVE_MB", "2G"),
        ("PRINT_HISTORY_MAX_ARCHIVE_MB", ""),
        ("TIMELAPSE_MAX_STORAGE_MB", "1e3"),
        ("TIMELAPSE_MAX_STORAGE_MB", "99999999999"),
        ("TIMELAPSE_KEEP_RAW_FRAMES", "maybe"),
        ("ANKERCTL_MIN_FREE_MB", "64\nANKERCTL_DEV_MODE=true"),
    ],
)
def test_disk_limit_values_are_validated(prov, key, raw):
    with pytest.raises(ValueError):
        prov.disk_quota_value(key, raw)


def test_the_command_line_maps_flags_to_variables(prov):
    args = prov.parse_args(
        [
            "--history-archive-max-mb",
            "2048",
            "--timelapse-max-storage-mb",
            "4096",
            "--min-free-mb",
            "128",
            "--timelapse-keep-raw-frames",
            "false",
        ]
    )
    assert prov.disk_quotas_from_args(args) == {
        "PRINT_HISTORY_MAX_ARCHIVE_MB": "2048",
        "TIMELAPSE_MAX_STORAGE_MB": "4096",
        "ANKERCTL_MIN_FREE_MB": "128",
        "TIMELAPSE_KEEP_RAW_FRAMES": "false",
    }
    assert prov.disk_quotas_from_args(prov.parse_args([])) == {}


@pytest.mark.parametrize(
    "argv",
    [
        ["--min-free-mb", "lots"],
        ["--no-disk-quotas", "--min-free-mb", "64"],
    ],
)
def test_a_bad_disk_limit_stops_before_any_task(prov, monkeypatch, argv):
    ran = []
    monkeypatch.setattr(prov, "select_tasks", lambda args: ran.append(args) or [])
    assert prov.main(["--dry-run", *argv]) == 2
    assert ran == []
