"""obj_to_html() parses a JSON or XML string once on the viewer path.

The payload and the "simple" fallback inside the viewer both start from the
same parsed object, so the string is read by json.loads() or
minidom.parseString() a single time.
"""

import json
from xml.dom import minidom

import pytest

from codenerix import helpers
from codenerix.helpers import obj_to_html


@pytest.fixture
def calls(monkeypatch):
    seen = {"json": 0, "xml": 0}
    real_loads, real_parse = json.loads, minidom.parseString

    def loads(*args, **kwargs):
        seen["json"] += 1
        return real_loads(*args, **kwargs)

    def parse(*args, **kwargs):
        seen["xml"] += 1
        return real_parse(*args, **kwargs)

    monkeypatch.setattr(helpers.json, "loads", loads)
    monkeypatch.setattr(helpers.minidom, "parseString", parse)
    return seen


def test_json_string_is_parsed_once(calls):
    kind, html = obj_to_html('{"a": [1, 2]}')
    assert kind == "JSON"
    assert calls == {"json": 1, "xml": 0}
    assert "<strong>a: </strong>" in html


def test_xml_string_is_parsed_once(calls):
    kind, html = obj_to_html("<r><b>x</b></r>")
    assert kind == "XML"
    # json.loads() is tried first and fails, then minidom reads it
    assert calls == {"json": 1, "xml": 1}
    assert "&lt;b&gt;x&lt;/b&gt;" in html


def test_fallback_equals_the_simple_rendering():
    value = '{"a": {"b": "<r/>"}, "c": [1, "2"]}'
    _, simple = obj_to_html(value, views=("simple",), depth=2, wrap=False)
    _, viewer = obj_to_html(value, depth=2, wrap=False)
    inner = simple.removeprefix("<html><body>").removesuffix("</body></html>")
    assert inner in viewer
