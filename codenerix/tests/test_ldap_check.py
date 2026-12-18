"""System check E009: the AD backend listed in AUTHENTICATION_BACKENDS while
ldap3, only in the "ldap" extra since 6.5.0, is not installed."""

import os
import subprocess
import sys
import textwrap
from importlib.util import find_spec
from pathlib import Path

import pytest
from django.core.checks import ERROR, run_checks
from django.core.management import call_command
from django.core.management.base import SystemCheckError
from django.test import override_settings

from codenerix import checks
from codenerix.authbackend import ActiveDirectoryGroupMembershipSSLBackend
from codenerix.checks import LDAP_BACKEND, check_ldap_backend

E009 = "codenerix.E009"
MODEL_BACKEND = "django.contrib.auth.backends.ModelBackend"
ROOT = Path(__file__).resolve().parents[2]


class ADSubclass(ActiveDirectoryGroupMembershipSSLBackend):
    pass


SUBCLASS = f"{__name__}.ADSubclass"


@pytest.fixture
def no_ldap3(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(checks, "_ldap3_installed", lambda: False)


@pytest.mark.usefixtures("no_ldap3")
def test_listed_without_ldap3_is_an_error() -> None:
    with override_settings(AUTHENTICATION_BACKENDS=[MODEL_BACKEND, LDAP_BACKEND]):
        errors = check_ldap_backend(None)
    assert [e.id for e in errors] == [E009]
    assert LDAP_BACKEND in errors[0].msg
    assert errors[0].hint == "Install django-codenerix[ldap]."


def test_listed_with_ldap3_passes(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(checks, "_ldap3_installed", lambda: True)
    with override_settings(AUTHENTICATION_BACKENDS=[LDAP_BACKEND]):
        assert check_ldap_backend(None) == []


@pytest.mark.usefixtures("no_ldap3")
def test_not_listed_without_ldap3_passes() -> None:
    with override_settings(AUTHENTICATION_BACKENDS=[MODEL_BACKEND]):
        assert check_ldap_backend(None) == []


@pytest.mark.usefixtures("no_ldap3")
def test_subclass_under_its_own_path_is_not_detected() -> None:
    # No project module is imported at check time
    with override_settings(AUTHENTICATION_BACKENDS=[SUBCLASS]):
        assert check_ldap_backend(None) == []


@pytest.mark.usefixtures("no_ldap3")
def test_is_an_error_that_stops_manage_check() -> None:
    # A Warning with the same id would let check and runserver go on
    with override_settings(AUTHENTICATION_BACKENDS=[LDAP_BACKEND]):
        assert [e.level for e in check_ldap_backend(None)] == [ERROR]
        with pytest.raises(SystemCheckError, match=E009):
            call_command("check")


@pytest.mark.usefixtures("no_ldap3")
def test_other_path_ending_with_the_class_name_is_not_detected() -> None:
    # The backend is matched by its exact dotted path, not by its class name
    path = "myproject.auth.ActiveDirectoryGroupMembershipSSLBackend"
    with override_settings(AUTHENTICATION_BACKENDS=[path]):
        assert check_ldap_backend(None) == []


@pytest.mark.usefixtures("no_ldap3")
def test_registered_with_django() -> None:
    with override_settings(AUTHENTICATION_BACKENDS=[LDAP_BACKEND]):
        assert E009 in [m.id for m in run_checks()]


def _checks_in_fresh_interpreter(tmp_path: Path, hide_ldap3: bool) -> str:
    # A fresh interpreter: in this one another test may have loaded ldap3
    (tmp_path / "e009_settings.py").write_text(
        "from codenerix.tests.settings import *  # noqa: F403\n"
        f"AUTHENTICATION_BACKENDS = [{LDAP_BACKEND!r}]\n",
    )
    code = f"""
        import sys

        # A None entry makes find_spec() answer None, as if ldap3 were absent
        if {hide_ldap3}:
            sys.modules["ldap3"] = None

        import django
        from django.core.checks import run_checks

        django.setup()
        ids = [m.id for m in run_checks()]
        print("codenerix.E009" in ids, sys.modules.get("ldap3") is not None)
    """
    env = dict(os.environ, DJANGO_SETTINGS_MODULE="e009_settings", PYTHONPATH=str(tmp_path))
    result = subprocess.run(
        [sys.executable, "-c", textwrap.dedent(code)],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )
    return result.stdout.strip()


def test_running_the_checks_does_not_load_ldap3(tmp_path: Path) -> None:
    # The real lookup: E009 only where ldap3 is missing, and ldap3 never loaded
    assert _checks_in_fresh_interpreter(tmp_path, False) == f"{find_spec('ldap3') is None} False"


def test_real_lookup_reports_a_missing_ldap3(tmp_path: Path) -> None:
    # The real find_spec branch, also where ldap3 is installed (CI, tox)
    assert _checks_in_fresh_interpreter(tmp_path, True) == "True False"
