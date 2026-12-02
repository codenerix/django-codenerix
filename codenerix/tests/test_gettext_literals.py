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


def _name(func: ast.expr) -> str | None:
    if isinstance(func, ast.Name):
        return func.id
    if isinstance(func, ast.Attribute):
        return func.attr
    return None


def _marked_in_fstrings(tree: ast.AST) -> list[int]:
    lines = []
    for fstring in ast.walk(tree):
        if not isinstance(fstring, ast.JoinedStr):
            continue
        for node in ast.walk(fstring):
            if (
                isinstance(node, ast.Call)
                and _name(node.func) in GETTEXT
                and node.args
                and isinstance(node.args[0], ast.Constant)
                and isinstance(node.args[0].value, str)
            ):
                lines.append(node.lineno)
    return lines


def test_scan_finds_a_marked_literal_inside_an_fstring() -> None:
    assert _marked_in_fstrings(ast.parse("x = f\"<p>{_('Text')}</p>\"")) == [1]
    assert _marked_in_fstrings(ast.parse('x = f"<p>{_(name)}</p>"')) == []


def test_no_marked_literal_inside_an_fstring() -> None:
    found = []
    for path in sorted(PACKAGE.rglob("*.py")):
        if "tests" in path.relative_to(PACKAGE).parts:
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        found += [f"{path.relative_to(PACKAGE)}:{line}" for line in _marked_in_fstrings(tree)]
    assert found == []
