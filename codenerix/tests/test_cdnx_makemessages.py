"""cdnx_makemessages: strings marked with "__" (gettext_lazy) are extracted.

Django's makemessages is left alone: codenerix does not override it.
"""

import os
import shutil
from pathlib import Path

import pytest
from django.core.management import call_command, get_commands
from django.core.management.commands.makemessages import Command as DjangoCommand

from codenerix.management.commands.cdnx_makemessages import Command

SAMPLE = (
    "from django.utils.translation import gettext_lazy as __\n"
    "from django.utils.translation import gettext as _\n"
    'A = __("Marked with double underscore")\n'
    'B = _("Marked with underscore")\n'
)

# Skipped only off CI: the CI test job installs gettext, so there it must run
needs_gettext = pytest.mark.skipif(
    shutil.which("xgettext") is None and not os.environ.get("CI"),
    reason="gettext tools not installed",
)


def _extract(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, command: str) -> str:
    (tmp_path / "locale").mkdir()
    (tmp_path / "sample.py").write_text(SAMPLE)
    monkeypatch.chdir(tmp_path)
    call_command(command, locale=["es"], verbosity=0)
    return (tmp_path / "locale/es/LC_MESSAGES/django.po").read_text()


def test_django_makemessages_not_overridden() -> None:
    commands = get_commands()
    assert commands["makemessages"] == "django.core"
    assert commands["cdnx_makemessages"] == "codenerix"


def test_adds_double_underscore_keyword_only() -> None:
    assert Command.xgettext_options == [*DjangoCommand.xgettext_options, "--keyword=__"]


@needs_gettext
def test_extracts_double_underscore(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    po = _extract(tmp_path, monkeypatch, "cdnx_makemessages")
    assert 'msgid "Marked with double underscore"' in po
    assert 'msgid "Marked with underscore"' in po


@needs_gettext
def test_django_makemessages_skips_double_underscore(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The reason cdnx_makemessages exists
    po = _extract(tmp_path, monkeypatch, "makemessages")
    assert 'msgid "Marked with double underscore"' not in po
    assert 'msgid "Marked with underscore"' in po
