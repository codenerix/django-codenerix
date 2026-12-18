"""The viewer's labels: every key the static code reads, each text pinned.

The partial and the directive read the labels the server sends (vm.l.<key>,
and vm.l[view] for the view buttons). A label renamed or dropped on the
server leaves an empty button or heading in the browser, and no other test
looks at the texts.
"""

import re
from pathlib import Path

from django.utils import translation

import codenerix
from codenerix.helpers import OBJ_TO_HTML_VIEWS, _obj_viewer_labels

STATIC = Path(codenerix.__file__).parent / "static" / "codenerix"

ENGLISH = {
    "tree": "Tree",
    "table": "Table",
    "query": "Query",
    "flat": "Flat",
    "schema": "Schema",
    "columns": "Columns",
    "source": "Source",
    "simple": "Simple",
    "search": "Search in keys and values",
    "level": "Level",
    "visible_keys": "Visible keys",
    "expand": "Expand",
    "collapse": "Collapse",
    "rows_of": "rows of",
    "filter": "filter",
    "results": "results",
    "bad_filter": "Invalid filter",
    "filter_flat": "Filter by path or value",
    "leaves": "leaves",
    "path": "Path",
    "type": "Type",
    "value": "Value",
    "types": "Types",
    "count": "Occurrences",
    "examples": "Examples",
    "copy": "Copy",
    "copied": "Copied",
    "show_raw": "Show original XML",
    "show_json": "Show JSON",
}


def _keys_read_by_static_code():
    texts = [
        (STATIC / "partials" / "obj_viewer.html").read_text(encoding="utf-8"),
        (STATIC / "js" / "codenerix.js").read_text(encoding="utf-8"),
    ]
    return {key for text in texts for key in re.findall(r"vm\.l\.([A-Za-z_]+)", text)}


def test_every_key_the_static_code_reads_is_sent():
    keys = _keys_read_by_static_code()
    # Guards the regular expression itself: the viewer reads 22 labels today
    assert len(keys) >= 20
    assert keys <= set(_obj_viewer_labels())


def test_every_view_has_a_label():
    assert set(OBJ_TO_HTML_VIEWS) <= set(_obj_viewer_labels())


def test_english_texts():
    with translation.override("en"):
        assert _obj_viewer_labels() == ENGLISH


def test_spanish_texts_are_translated():
    with translation.override("es"):
        labels = _obj_viewer_labels()
    assert set(labels) == set(ENGLISH)
    # "Simple" is the same word in Spanish
    same = {key for key, text in labels.items() if text == ENGLISH[key]}
    assert same == {"simple"}
