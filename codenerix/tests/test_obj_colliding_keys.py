"""Dict keys whose text collides are all kept in the viewer's payload."""

import base64
import json
import re

from codenerix.helpers import obj_to_html


def _data(value):
    html = obj_to_html(value)[1]
    encoded = re.search(r'data-payload="([^"]+)"', html).group(1)
    return json.loads(base64.b64decode(encoded))["data"]


def test_int_and_str_keys_are_both_kept():
    assert _data({1: "a", "1": "b"}) == {"1": "a", "'1'": "b"}


def test_first_key_keeps_its_plain_text():
    # repr(1) is "1" too, so the later int key is quoted once more
    assert _data({"1": "b", 1: "a"}) == {"1": "b", "'1'": "a"}


def test_every_colliding_key_gets_a_free_name():
    value = {1: "a", "1": "b", "'1'": "c", "None": "d", None: "e"}
    data = _data(value)
    assert len(data) == len(value)
    assert sorted(data.values()) == ["a", "b", "c", "d", "e"]


def test_keys_that_do_not_collide_are_unchanged():
    assert _data({1: "a", "x": "b", None: "c"}) == {"1": "a", "x": "b", "None": "c"}
