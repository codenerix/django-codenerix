"""GenList.no_ordering: columns the user cannot sort by.

The header marks them as not sortable and the backend drops them from the
requested ordering, since the request is user input; default_ordering, set by
the developer, may still use them.
"""

import json
from typing import Any

import pytest
from django.contrib.admin.models import ADDITION, LogEntry
from django.contrib.auth.models import User
from django.core.exceptions import FieldError, ImproperlyConfigured
from django.test import RequestFactory, override_settings

# Same settings as test_list_queries.py: read while codenerix.views loads and per request
LIST_SETTINGS = {"STATIC_URL": "/static/", "ALL_PAGESALLOWED": True, "MEDIA_URL": "/media/"}
with override_settings(**LIST_SETTINGS):
    from codenerix.views import GenList


class LogList(GenList):
    model = LogEntry
    no_ordering = ["user__username", "who"]

    def __fields__(self, info: Any) -> list[tuple[str, str]]:
        return [
            ("object_repr", "Object"),
            ("user__username", "User name"),
            ("who:user__email", "Email"),
        ]


class LogListSelector(LogList):
    def __fields__(self, info: Any) -> list[tuple[str | None, str]]:
        # (None, label): a column without a field, its header id is null
        return [("object_repr", "Object"), (None, "Selector")]


class LogListDefault(LogList):
    default_ordering = "user__username"


def _entries() -> None:
    # object_repr and username sort in opposite directions
    for i in range(3):
        user = User.objects.create(
            username=f"u{2 - i}",
            email=f"e{2 - i}@x.org",
            is_superuser=True,
            is_staff=True,
        )
        LogEntry.objects.create(
            user=user,
            object_id=str(i),
            object_repr=f"o{i}",
            action_flag=ADDITION,
            change_message="m",
        )


def _get(view: type, ordering: dict[str, int]) -> dict[str, Any]:
    # Wire format of table.html: column -> position, negative for descending
    query = {"rowsperpage": "All", "ordering": ordering}
    request = RequestFactory().get("/", {"json": json.dumps(query)}, HTTP_X_REST="1")
    request.user = User.objects.first()
    with override_settings(**LIST_SETTINGS):
        response = view.as_view()(request)
    assert response.status_code == 200
    return json.loads(response.content)


def _reprs(answer: dict[str, Any]) -> list[str]:
    return [row["object_repr"] for row in answer["table"]["body"]]


@pytest.mark.django_db
def test_header_marks_sortable_columns() -> None:
    _entries()
    columns = _get(LogList, {})["table"]["head"]["columns"]
    assert {c["id"]: c["sortable"] for c in columns} == {
        "object_repr": True,
        "user__username": False,
        "who": False,
    }


@pytest.mark.django_db
def test_column_without_field_is_not_sortable() -> None:
    # table.html's switch_order ignores a null id, so its link never sorted anything
    _entries()
    columns = _get(LogListSelector, {})["table"]["head"]["columns"]
    assert [(c["id"], c["sortable"]) for c in columns] == [
        ("object_repr", True),
        (None, False),
    ]


@pytest.mark.django_db
def test_sortable_column_still_orders() -> None:
    _entries()
    answer = _get(LogList, {"object_repr": -1})
    assert _reprs(answer) == ["o2", "o1", "o0"]
    assert answer["table"]["head"]["ordering"] == {"object_repr": -1}


@pytest.mark.django_db
@pytest.mark.parametrize("key", ["user__username", "who"])
def test_requested_ordering_on_blocked_column_is_ignored(key: str) -> None:
    _entries()
    answer = _get(LogList, {key: 1, "object_repr": -2})
    # Only the allowed key survives, and it takes the first position
    assert _reprs(answer) == ["o2", "o1", "o0"]
    assert answer["table"]["head"]["ordering"] == {"object_repr": -1}


@pytest.mark.django_db
def test_blocked_column_alone_falls_back_to_default() -> None:
    _entries()
    # Without default_ordering the list falls back to pk
    assert _reprs(_get(LogList, {"user__username": 1})) == ["o0", "o1", "o2"]


@pytest.mark.django_db
def test_default_ordering_may_use_blocked_column() -> None:
    _entries()
    # user__username: u0, u1, u2 -> o2, o1, o0 (pk order would be o0, o1, o2)
    assert _reprs(_get(LogListDefault, {})) == ["o2", "o1", "o0"]
    # A blocked key in the request does not override it
    assert _reprs(_get(LogListDefault, {"user__username": -1})) == ["o2", "o1", "o0"]


class LogListByField(LogList):
    # The aliased column listed by its field, not by its alias
    no_ordering = ["user__email"]


class LogListStr(LogList):
    no_ordering = "who"


@pytest.mark.django_db
def test_field_behind_a_blocked_alias_is_ignored() -> None:
    _entries()
    # "who" is blocked; its field user__email must not order the list either
    # (user__email descending would give o0, o1, o2)
    answer = _get(LogList, {"user__email": -1, "object_repr": -2})
    assert _reprs(answer) == ["o2", "o1", "o0"]
    assert answer["table"]["head"]["ordering"] == {"object_repr": -1}


@pytest.mark.django_db
def test_alias_of_a_blocked_field_is_ignored() -> None:
    _entries()
    # who descending would give o0, o1, o2; object_repr descending o2, o1, o0
    answer = _get(LogListByField, {"who": -1, "object_repr": -2})
    assert _reprs(answer) == ["o2", "o1", "o0"]
    assert answer["table"]["head"]["ordering"] == {"object_repr": -1}
    columns = answer["table"]["head"]["columns"]
    assert {c["id"]: c["sortable"] for c in columns}["who"] is False


@pytest.mark.django_db
def test_no_ordering_as_a_str_is_refused() -> None:
    _entries()
    with pytest.raises(ImproperlyConfigured, match="LogListStr.no_ordering"):
        _get(LogListStr, {})


@pytest.mark.django_db
def test_alias_is_matched_whole() -> None:
    _entries()
    # "o" only ends like the alias "who": it is not that column, so the list
    # does not order by user__email under it (an unknown key is an error)
    with pytest.raises(FieldError):
        _get(LogListDefault, {"o": 1})
