"""codenerix's makemessages: strings marked with "__" (gettext_lazy) are extracted."""

import shutil
from pathlib import Path

import pytest
from django.core.management import call_command, get_commands
from django.core.management.commands.makemessages import Command as DjangoCommand

from codenerix.management.commands.makemessages import Command


def test_overrides_django_command() -> None:
    assert get_commands()["makemessages"] == "codenerix"


def test_adds_double_underscore_keyword_only() -> None:
    assert Command.xgettext_options == [*DjangoCommand.xgettext_options, "--keyword=__"]


@pytest.mark.skipif(shutil.which("xgettext") is None, reason="gettext tools not installed")
def test_extracts_double_underscore(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / "locale").mkdir()
    (tmp_path / "sample.py").write_text(
        "from django.utils.translation import gettext_lazy as __\n"
        "from django.utils.translation import gettext as _\n"
        'A = __("Marked with double underscore")\n'
        'B = _("Marked with underscore")\n'
    )
    monkeypatch.chdir(tmp_path)
    call_command("makemessages", locale=["es"], verbosity=0)
    po = (tmp_path / "locale/es/LC_MESSAGES/django.po").read_text()
    assert 'msgid "Marked with double underscore"' in po
    assert 'msgid "Marked with underscore"' in po
