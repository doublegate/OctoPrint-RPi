"""A dry run without root previews what it can instead of crashing on root-only files."""

import importlib.util
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "deploy" / "provision_ankerctl_host.py"


@pytest.fixture(scope="module")
def prov():
    spec = importlib.util.spec_from_file_location("provision_ankerctl_host_dry", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _root_only(ctx):
    raise PermissionError(13, "Permission denied", "/etc/ankerctl.env")


def test_dry_run_reports_root_only_files_and_continues(prov, monkeypatch, capsys):
    ran = []
    tasks = [
        prov.Task(
            name="needs-a-root-file", summary="reads /etc/ankerctl.env", func=_root_only
        ),
        prov.Task(
            name="after", summary="still runs", func=lambda ctx: ran.append(True)
        ),
    ]
    monkeypatch.setattr(prov, "select_tasks", lambda args: tasks)
    monkeypatch.setattr(prov.os, "geteuid", lambda: 1000)
    assert prov.main(["--dry-run", "--yes"]) == 0
    out = capsys.readouterr().out
    assert "/etc/ankerctl.env" in out and "sudo" in out and "Traceback" not in out
    assert ran == [True]


def test_live_run_still_fails_loudly_on_permission_errors(prov, monkeypatch):
    tasks = [prov.Task(name="needs-a-root-file", summary="x", func=_root_only)]
    monkeypatch.setattr(prov, "select_tasks", lambda args: tasks)
    monkeypatch.setattr(prov.os, "geteuid", lambda: 0)
    with pytest.raises(PermissionError):
        prov.main(["--yes"])
