"""obj_to_html() renders deeply nested data instead of raising RecursionError.

Containers nested deeper than OBJ_TO_HTML_MAX_NESTING are shown as
OBJ_TO_HTML_CUT, in the viewer's payload and in the "simple" rendering alike.
"""

import base64
import json
import re

import pytest

from codenerix.helpers import (
    OBJ_TO_HTML_CUT,
    OBJ_TO_HTML_MAX_NESTING,
    obj_to_html,
)


def _nest(levels, wrap):
    value = 1
    for _ in range(levels):
        value = wrap(value)
    return value


def _payload_data(html):
    encoded = re.search(r'data-payload="([^"]+)"', html).group(1)
    return json.loads(base64.b64decode(encoded))["data"]


def LIST(value):
    return [value]


def DICT(value):
    return {"k": value}


@pytest.mark.parametrize("wrap", [LIST, DICT], ids=["list", "dict"])
def test_limit_itself_is_rendered_whole(wrap):
    value = _nest(OBJ_TO_HTML_MAX_NESTING, wrap)
    _, simple = obj_to_html(value, views=("simple",))
    assert simple.count("<ul>") == OBJ_TO_HTML_MAX_NESTING
    assert OBJ_TO_HTML_CUT not in simple
    assert OBJ_TO_HTML_CUT not in json.dumps(_payload_data(obj_to_html(value)[1]))


@pytest.mark.parametrize("wrap", [LIST, DICT], ids=["list", "dict"])
@pytest.mark.parametrize("levels", [OBJ_TO_HTML_MAX_NESTING + 1, 3000, 20000])
def test_deeper_containers_are_cut(wrap, levels):
    value = _nest(levels, wrap)
    _, simple = obj_to_html(value, views=("simple",))
    assert simple.count("<ul>") == OBJ_TO_HTML_MAX_NESTING
    assert simple.count(OBJ_TO_HTML_CUT) == 1
    data = json.dumps(_payload_data(obj_to_html(value)[1]))
    assert data.count(json.dumps(OBJ_TO_HTML_CUT)) == 1


def test_json_string_too_deep_for_the_parser_is_shown_as_text():
    value = "[" * 100000 + "]" * 100000
    kind, html = obj_to_html(value, views=("simple",))
    assert kind == "OBJ"
    assert "[[[[" in html


def test_deep_xml_is_cut_in_the_viewer_tree():
    levels = OBJ_TO_HTML_MAX_NESTING + 50
    value = "<a>" * levels + "x" + "</a>" * levels
    kind, html = obj_to_html(value)
    assert kind == "XML"
    assert json.dumps(_payload_data(html)).count(json.dumps(OBJ_TO_HTML_CUT)) == 1
    # The "simple" rendering prints the XML text itself, nothing is cut there
    _, simple = obj_to_html(value, views=("simple",))
    assert OBJ_TO_HTML_CUT not in simple
