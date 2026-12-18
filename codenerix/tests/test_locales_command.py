"""manage.py locales: how it runs cdnx_makemessages, and its --ignore patterns."""

import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from django.core.management import call_command
from django.test import override_settings

from codenerix.management.commands import locales


def _calls(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *args: str, whoami: str = ""
) -> list[list[str]]:
    (tmp_path / "proj").mkdir()
    calls: list[list[str]] = []

    def fake_run(cmd: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        calls.append(cmd)
        # "sudo whoami" answers root, so the apache and wwwdata modes go on
        out = "root" if cmd == ["sudo", "whoami"] else whoami
        return subprocess.CompletedProcess(cmd, 0, stdout=out)

    monkeypatch.setattr(locales.subprocess, "run", fake_run)
    with override_settings(
        ROOT_URLCONF="proj.urls", BASE_DIR=str(tmp_path), LANGUAGES=[("es", "Spanish")]
    ):
        call_command("locales", "--noguess", *args)
    return calls


def _run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *args: str) -> list[list[str]]:
    return [c for c in _calls(tmp_path, monkeypatch, *args) if "cdnx_makemessages" in c]


def _ignored(cmd: list[str]) -> list[str]:
    return [cmd[i + 1] for i, arg in enumerate(cmd) if arg == "--ignore"]


def test_env_ignored_by_default(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    runs = _run(tmp_path, monkeypatch)
    assert len(runs) == 2  # django and djangojs domains
    assert all(_ignored(cmd) == ["env"] for cmd in runs)


def test_extra_ignores_passed_to_both_domains(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    runs = _run(tmp_path, monkeypatch, "--ignore", "codenerix", "--ignore", "codenerix_*")
    assert len(runs) == 2
    assert all(_ignored(cmd) == ["env", "codenerix", "codenerix_*"] for cmd in runs)
    assert all("--symlinks" in cmd for cmd in runs)


def test_runs_cdnx_makemessages_with_running_interpreter(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    runs = _run(tmp_path, monkeypatch)
    assert len(runs) == 2
    for cmd in runs:
        assert cmd[:3] == [sys.executable, f"{tmp_path}/manage.py", "cdnx_makemessages"]


def test_flags_of_each_domain(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    django_run, js_run = _run(tmp_path, monkeypatch)
    for cmd in (django_run, js_run):
        assert cmd[cmd.index("-l") + 1] == "es"
        assert "-v0" in cmd
    assert "-d" not in django_run
    assert js_run[js_run.index("-d") + 1] == "djangojs"


def test_apache_mode_runs_through_sudo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    calls = _calls(tmp_path, monkeypatch, "--mode", "apache")
    runs = [c for c in calls if "cdnx_makemessages" in c]
    assert len(runs) == 2
    assert all(cmd[0] == "sudo" and cmd[1] == sys.executable for cmd in runs)
    assert ["sudo", "chown", "apache.apache", "-R", f"{tmp_path}/proj/locale/"] in calls


def test_compile_runs_compilemessages_only(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    calls = _calls(tmp_path, monkeypatch, "--compile", "--ignore", "codenerix")
    assert not [c for c in calls if "cdnx_makemessages" in c]
    compiles = [c for c in calls if "compilemessages" in c]
    assert compiles == [
        [
            sys.executable,
            f"{tmp_path}/manage.py",
            "compilemessages",
            "-v0",
            "--ignore",
            "env",
            "--ignore",
            "codenerix",
        ],
    ]
