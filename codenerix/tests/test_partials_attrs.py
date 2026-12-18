"""Attributes of the list partials that the backend's behaviour relies on.

The list header links a column only when the view did not mark it
`sortable: false`, and both daterange pickers open to the left.
"""

from pathlib import Path

import codenerix

PARTIALS = Path(codenerix.__file__).parent / "static" / "codenerix" / "partials"


def test_table_header_links_only_sortable_columns() -> None:
    html = (PARTIALS / "table.html").read_text(encoding="utf-8")
    assert '<a ng-if="column.sortable!==false" ng-click="switch_order(column.id)"' in html


def test_daterange_pickers_open_to_the_left() -> None:
    for name in ("list.html", "table.html"):
        html = (PARTIALS / name).read_text(encoding="utf-8")
        pickers = [line for line in html.splitlines() if "date-range-picker" in line]
        assert pickers, name
        assert all("options=\"{opens: 'left'}\"" in line for line in pickers), name
