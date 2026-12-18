"""The committed catalogs hold the strings the package marks, no more, no less.

The package is copied and its strings extracted again with cdnx_makemessages,
as `make locales` does; the msgids of each committed django.po (obsolete
entries aside) must equal the fresh ones. A string marked in the code but
missing from the catalogs, or one left in them after it left the code, fails.
"""

import shutil
from pathlib import Path

import pytest
from django.core.management import call_command

import codenerix
from codenerix.tests.test_cdnx_makemessages import needs_gettext

PACKAGE = Path(codenerix.__file__).parent


def _msgids(po: Path) -> set[str]:
    ids: set[str] = set()
    current: list[str] | None = None
    for line in [*po.read_text(encoding="utf-8").splitlines(), ""]:
        if line.startswith("msgid "):
            current = [line[6:]]
        elif current is not None and line.startswith('"'):
            current.append(line)
        else:
            if current is not None:
                text = "".join(part.strip()[1:-1] for part in current)
                if text:
                    ids.add(text)
            current = None
    return ids


@needs_gettext
@pytest.mark.parametrize("language", ["en", "es"])
def test_catalog_matches_the_sources(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, language: str
) -> None:
    copy = tmp_path / "codenerix"
    shutil.copytree(PACKAGE, copy, ignore=shutil.ignore_patterns("__pycache__", "tests"))
    committed = _msgids(copy / "locale" / language / "LC_MESSAGES" / "django.po")
    monkeypatch.chdir(copy)
    call_command("cdnx_makemessages", locale=[language], verbosity=0)
    fresh = _msgids(copy / "locale" / language / "LC_MESSAGES" / "django.po")
    assert fresh - committed == set(), "marked in the code, missing from the catalog"
    assert committed - fresh == set(), "in the catalog, no longer marked in the code"
