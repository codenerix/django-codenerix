"""Translatable literals sit outside f-strings.

xgettext reads the replacement fields of an f-string only from gettext 0.23,
so a literal marked there is extracted or not depending on who rebuilds the
catalogs, and an older gettext drops its translation from the compiled .mo.
"""

import ast
from pathlib import Path

import codenerix

GETTEXT = {
    "_",
    "__",
    "gettext",
    "gettext_lazy",
    "pgettext",
    "pgettext_lazy",
    "ngettext",
    "ngettext_lazy",
}
PACKAGE = Path(codenerix.__file__).parent


def _gettext_names(tree: ast.AST) -> set[str]:
    # The usual names plus the local names of an aliased import
    # ("from django.utils.translation import gettext as g")
    names = set(GETTEXT)
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module == "django.utils.translation":
            names |= {
                alias.asname for alias in node.names if alias.asname and alias.name in GETTEXT
            }
    return names


def _name(func: ast.expr) -> str | None:
    if isinstance(func, ast.Name):
        return func.id
    if isinstance(func, ast.Attribute):
        return func.attr
    return None


def _marked_in_fstrings(tree: ast.AST) -> list[int]:
    gettext = _gettext_names(tree)
    lines = []
    for node in ast.walk(tree):
        # _(f"...") is never translated: the msgid changes with every value
        if (
            isinstance(node, ast.Call)
            and _name(node.func) in gettext
            and node.args
            and isinstance(node.args[0], ast.JoinedStr)
        ):
            lines.append(node.lineno)
    for fstring in ast.walk(tree):
        if not isinstance(fstring, ast.JoinedStr):
            continue
        for node in ast.walk(fstring):
            if (
                isinstance(node, ast.Call)
                and _name(node.func) in gettext
                and node.args
                and isinstance(node.args[0], ast.Constant)
                and isinstance(node.args[0].value, str)
            ):
                lines.append(node.lineno)
    return lines


def test_scan_finds_a_marked_literal_inside_an_fstring() -> None:
    assert _marked_in_fstrings(ast.parse("x = f\"<p>{_('Text')}</p>\"")) == [1]
    assert _marked_in_fstrings(ast.parse('x = f"<p>{_(name)}</p>"')) == []
    aliased = "from django.utils.translation import gettext as g\nx = f\"{g('Text')}\"\n"
    assert _marked_in_fstrings(ast.parse(aliased)) == [2]
    assert _marked_in_fstrings(ast.parse('x = _(f"Total {n}")')) == [1]
    assert _marked_in_fstrings(ast.parse('x = _("Total %(n)s") % {"n": n}')) == []


def test_no_marked_literal_inside_an_fstring() -> None:
    found = []
    for path in sorted(PACKAGE.rglob("*.py")):
        if "tests" in path.relative_to(PACKAGE).parts:
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        found += [f"{path.relative_to(PACKAGE)}:{line}" for line in _marked_in_fstrings(tree)]
    assert found == []
