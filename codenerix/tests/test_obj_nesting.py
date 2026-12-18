"""obj_to_html() renders deeply nested data instead of raising RecursionError.

Containers nested deeper than OBJ_TO_HTML_MAX_NESTING are shown as
OBJ_TO_HTML_CUT, in the viewer's payload and in the "simple" rendering alike.
"""

import base64
import json
import re

import pytest

from codenerix import helpers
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


DEEP_JSON = "[" * 100000 + "]" * 100000


def _render_with_loads(monkeypatch, value, fake, views=None):
    # The patch covers only obj_to_html(), so the test's own json.loads is real
    real_loads = helpers.json.loads

    def loads(text, *args, **kwargs):
        if text == value:
            return fake(text)
        return real_loads(text, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(helpers.json, "loads", loads)
        if views is None:
            return obj_to_html(value)
        return obj_to_html(value, views=views)


def test_parser_recursion_error_shows_the_text(monkeypatch):
    def fake(text):
        raise RecursionError("too deep")

    kind, html = _render_with_loads(monkeypatch, DEEP_JSON, fake)
    assert kind == "OBJ"
    assert OBJ_TO_HTML_CUT not in json.dumps(_payload_data(html))
    kind, simple = _render_with_loads(monkeypatch, DEEP_JSON, fake, ("simple",))
    assert kind == "OBJ"
    assert "[[[[" in simple
    assert OBJ_TO_HTML_CUT not in simple


def test_deep_json_string_that_parses_is_cut_once(monkeypatch):
    def fake(text):
        return _nest(20000, LIST)

    kind, html = _render_with_loads(monkeypatch, DEEP_JSON, fake)
    assert kind == "JSON"
    data = json.dumps(_payload_data(html))
    assert data.count(json.dumps(OBJ_TO_HTML_CUT)) == 1
    kind, simple = _render_with_loads(monkeypatch, DEEP_JSON, fake, ("simple",))
    assert kind == "JSON"
    assert simple.count(OBJ_TO_HTML_CUT) == 1


def test_very_deep_json_string_renders_on_any_interpreter():
    # Whether json.loads() parses this depends on the interpreter: up to 3.13
    # the recursion limit stops it, from 3.14 the size of the C stack does
    kind, simple = obj_to_html(DEEP_JSON, views=("simple",))
    assert obj_to_html(DEEP_JSON)[0] == kind
    if kind == "OBJ":
        assert "[[[[" in simple
        assert OBJ_TO_HTML_CUT not in simple
    else:
        assert kind == "JSON"
        assert simple.count(OBJ_TO_HTML_CUT) == 1


def test_deep_xml_is_cut_in_the_viewer_tree():
    levels = OBJ_TO_HTML_MAX_NESTING + 50
    value = "<a>" * levels + "x" + "</a>" * levels
    kind, html = obj_to_html(value)
    assert kind == "XML"
    assert json.dumps(_payload_data(html)).count(json.dumps(OBJ_TO_HTML_CUT)) == 1
    # The "simple" rendering prints the XML text itself, nothing is cut there
    _, simple = obj_to_html(value, views=("simple",))
    assert OBJ_TO_HTML_CUT not in simple
