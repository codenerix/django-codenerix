"""Views of one row: which list limits them, and the REST requests they answer.

A list limits its rows with ``__limitQ__``; the detail, edit and delete views of
those rows follow the same limit. PUT and DELETE to a row and POST to a list are
answered by the views of ``/edit``, ``/delete`` and ``/add``.
"""

import functools
import json
from collections.abc import Callable, Iterator
from types import SimpleNamespace
from typing import Any
from urllib.parse import quote

import pytest
from django.apps import apps
from django.contrib.auth.models import User
from django.core.exceptions import PermissionDenied
from django.db import connection, models
from django.db.models import Q
from django.http import HttpRequest, HttpResponse
from django.test import Client, override_settings
from django.urls import re_path

from codenerix.models import CodenerixModel

VIEW_SETTINGS = {"STATIC_URL": "/static/", "MEDIA_URL": "/media/"}
with override_settings(**VIEW_SETTINGS):
    from codenerix.forms import GenModelForm
    from codenerix.views import (
        GenCreate,
        GenDelete,
        GenDetail,
        GenList,
        GenUpdate,
        status,
    )

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "OPTIONS": {
            "loaders": [
                (
                    "django.template.loaders.locmem.Loader",
                    {
                        f"codenerix/{name}.html": name
                        for name in ("form", "add", "delete", "details", "list")
                    },
                ),
            ],
        },
    },
]
MIDDLEWARE = [
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
]

Decorator = Callable[[Any], Any]


def _limit(self: Any, info: Any) -> dict[str, Q]:
    return {"owner": Q(owner=info.request.user.username)}


def _model(title: str, base: Any = CodenerixModel, **attrs: Any) -> Any:
    meta = type("Meta", (), {"app_label": "codenerix", **attrs.pop("meta", {})})
    return type(f"RowLimits{title}", (base,), {"__module__": __name__, "Meta": meta, **attrs})


def _columns() -> dict[str, Any]:
    return {
        "name": models.CharField(max_length=40),
        "owner": models.CharField(max_length=40),
        "__str__": lambda self: self.name,
        "__fields__": lambda self, info: [("name", "Name")],
    }


def _view(base: Any, model: Any, **attrs: Any) -> Any:
    """A view of its own for each address: some requests may leave marks on a class."""
    if base in (GenUpdate, GenCreate) and "form_class" not in attrs:
        meta = type("Meta", (), {"model": model, "fields": ["name"]})
        form = type("Form", (GenModelForm,), {"Meta": meta, "__groups__": lambda self: []})
        attrs["form_class"] = form
    return type(f"{base.__name__}Row", (base,), {"__module__": __name__, "model": model, **attrs})


def _forbid(view: Any) -> Any:
    @functools.wraps(view)
    def inner(request: HttpRequest, *args: Any, **kwargs: Any) -> HttpResponse:
        raise PermissionDenied

    return inner


def _tree(
    root: str,
    model: Any,
    decorator: Decorator = lambda view: view,
    slash: str = "",
    end: str = "$",
    with_list: bool = True,
) -> list[Any]:
    """The addresses of a list limited to the owner of each row."""
    pk = r"(?P<pk>\w+)"
    one = {"form_valid": _remember_kwargs}
    below = [
        re_path(rf"^{root}/add{slash}$", decorator(_view(GenCreate, model, **one).as_view())),
        re_path(rf"^{root}/{pk}{slash}$", _view(GenDetail, model).as_view()),
        re_path(rf"^{root}/{pk}/modal{slash}$", _view(GenDetail, model).as_view()),
        re_path(
            rf"^{root}/{pk}/edit{slash}{end}",
            decorator(_view(GenUpdate, model, **one).as_view()),
        ),
        re_path(rf"^{root}/{pk}/delete{slash}{end}", decorator(_view(GenDelete, model).as_view())),
    ]
    if with_list:
        below.append(
            re_path(rf"^{root}{slash}$", _view(GenList, model, __limitQ__=_limit).as_view()),
        )
    return below


KWARGS: list[dict[str, Any]] = []


def _remember_kwargs(self: Any, form: Any) -> HttpResponse:
    KWARGS.append({**self.kwargs, "GET": self.request.GET.dict()})
    self.object = form.save()
    return HttpResponse("saved")


@pytest.fixture
def site() -> Iterator[SimpleNamespace]:
    row = _model("Row", **_columns())
    soft = _model("Soft", **_columns(), __limitQ__=_limit)
    proxy = _model("Proxy", base=row, meta={"proxy": True})
    child = _model("Child", base=row, extra=models.CharField(max_length=9, default=""))
    built = [row, soft, child]
    KWARGS.clear()
    with connection.schema_editor() as editor:
        for model in built:
            editor.create_model(model)
    me = User.objects.create(username="me", is_superuser=True)
    try:
        yield SimpleNamespace(row=row, soft=soft, proxy=proxy, child=child, me=me)
    finally:
        with connection.schema_editor() as editor:
            for model in reversed(built):
                editor.delete_model(model)
        # Keep them out of apps.get_models() for the rest of the suite
        for model in (*built, proxy):
            del apps.all_models["codenerix"][model._meta.model_name]
        apps.clear_cache()


def _ask(
    site: SimpleNamespace,
    urls: list[Any],
    method: str,
    url: str,
    model: Any = None,
    owner: str = "her",
    prefix: str = "",
    body: str = '{"name": "changed"}',
) -> SimpleNamespace:
    """Send the request, with PK as a new row of ``owner``; tell what became of the row."""
    model = model or site.row
    row = model.objects.create(name="original", owner=owner)
    # A class is a valid ROOT_URLCONF
    urls = [
        *urls,
        re_path(r"^status/(?P<status>\w+)/(?P<answer>.*)$", status, name="CDNX_status"),
    ]
    urlconf = type("Urls", (), {"urlpatterns": urls})
    extra: dict[str, Any] = {}
    if prefix:
        extra = {"SCRIPT_NAME": prefix, "PATH_INFO": url.replace("PK", str(row.pk))}
    if method == "POST":
        extra["HTTP_X_REQUESTED_WITH"] = "XMLHttpRequest"
    client = Client(raise_request_exception=False)
    client.force_login(site.me)
    with override_settings(
        ROOT_URLCONF=urlconf,
        TEMPLATES=TEMPLATES,
        MIDDLEWARE=MIDDLEWARE,
        **VIEW_SETTINGS,
    ):
        response = client.generic(
            method,
            quote(url.replace("PK", str(row.pk)), safe="/?=&%"),
            body if method in ("PUT", "POST") else "",
            content_type="application/json",
            **extra,
        )
    name = model.objects.filter(pk=row.pk).values_list("name", flat=True).first()
    fate = {None: "deleted", "original": "untouched"}.get(name, name)
    return SimpleNamespace(
        code=response.status_code,
        fate=fate,
        type=response.headers.get("Content-Type", ""),
        text=response.content.decode(),
    )


# REST requests: the view of the address one level below answers


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize(("method", "fate"), [("PUT", "changed"), ("DELETE", "deleted")])
def test_rest_request_to_a_row_follows_the_limit_of_its_list(
    site: SimpleNamespace, method: str, fate: str
) -> None:
    urls = _tree("rows", site.row)
    mine = _ask(site, urls, method, "/rows/PK", owner="me")
    assert (mine.fate, mine.code < 400) == (fate, True)
    hers = _ask(site, urls, method, "/rows/PK")
    assert (hers.fate, hers.code) == ("untouched", 404)


@pytest.mark.django_db(transaction=True)
def test_patch_is_not_a_rest_request_to_a_row(site: SimpleNamespace) -> None:
    answer = _ask(site, _tree("rows", site.row), "PATCH", "/rows/PK", owner="me")
    assert (answer.fate, answer.code) == ("untouched", 405)


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("url", ["/rows/PK?a=1", "/caf\u00e9/PK"])
def test_rest_request_with_a_query_or_an_encoded_address(site: SimpleNamespace, url: str) -> None:
    urls = [*_tree("rows", site.row), *_tree("caf\u00e9", site.row)]
    assert _ask(site, urls, "PUT", url, owner="me").fate == "changed"
    assert KWARGS[-1]["GET"] == ({"a": "1"} if "?" in url else {})


@pytest.mark.django_db(transaction=True)
def test_rest_request_under_a_prefix(site: SimpleNamespace) -> None:
    urls = _tree("rows", site.row)
    assert _ask(site, urls, "PUT", "/rows/PK", owner="me", prefix="/erp").fate == "changed"


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("method", ["PUT", "DELETE"])
def test_rest_request_to_a_row_runs_the_decorators_of_the_url(
    site: SimpleNamespace, method: str
) -> None:
    urls = _tree("rows", site.row, decorator=_forbid)
    answer = _ask(site, urls, method, "/rows/PK", owner="me")
    assert (answer.fate, answer.code) == ("untouched", 403)


@pytest.mark.django_db(transaction=True)
def test_post_to_a_list_adds_through_the_url(site: SimpleNamespace) -> None:
    before = site.row.objects.count()
    assert _ask(site, _tree("rows", site.row), "POST", "/rows").code == 200
    # one row of _ask() and the new one
    assert site.row.objects.count() == before + 2
    answer = _ask(site, _tree("rows", site.row, decorator=_forbid), "POST", "/rows")
    assert answer.code == 403
    assert site.row.objects.count() == before + 3


@pytest.mark.django_db(transaction=True)
def test_the_view_gets_the_arguments_of_its_own_address(site: SimpleNamespace) -> None:
    urls = _tree(r"owners/(?P<cpk>\w+)/rows", site.row)
    assert _ask(site, urls, "PUT", "/owners/9/rows/PK", owner="me").fate == "changed"
    assert set(KWARGS[-1]) == {"cpk", "pk", "GET"}
    assert _ask(site, urls, "POST", "/owners/9/rows").code == 200
    assert KWARGS[-1] == {"cpk": "9", "GET": {}}


@pytest.mark.django_db(transaction=True)
def test_the_view_sees_its_own_address(site: SimpleNamespace) -> None:
    seen: list[HttpRequest] = []

    def spy(view: Any) -> Any:
        @functools.wraps(view)
        def inner(request: HttpRequest, *args: Any, **kwargs: Any) -> HttpResponse:
            seen.append(request)
            return view(request, *args, **kwargs)

        return inner

    urls = _tree("rows", site.row, decorator=spy)
    _ask(site, urls, "PUT", "/rows/PK", owner="me", prefix="/erp")
    (request,) = seen
    pk = site.row.objects.get().pk
    assert (request.path, request.path_info) == (f"/erp/rows/{pk}/edit", f"/rows/{pk}/edit")
    assert request.resolver_match is not None
    assert request.resolver_match.route.endswith("/edit$")
    assert request.method == "POST"


@pytest.mark.django_db(transaction=True)
def test_the_api_answer_lasts_one_request(site: SimpleNamespace) -> None:
    urls = _tree("rows", site.row)
    answer = _ask(site, urls, "PUT", "/rows/PK", owner="me", body="{}")
    # An invalid form tells how the view answers a REST request
    assert (answer.fate, answer.type) == ("untouched", "application/json")
    assert "head" in json.loads(answer.text)
    after = _ask(site, urls, "GET", "/rows/PK/edit", owner="me")
    assert (after.code, after.text) == (200, "form")


@pytest.mark.django_db(transaction=True)
def test_a_missing_address_is_404_and_a_list_that_takes_every_address_ends(
    site: SimpleNamespace,
) -> None:
    only_row = [re_path(r"^rows/(?P<pk>\w+)$", _view(GenDetail, site.row).as_view())]
    assert _ask(site, only_row, "PUT", "/rows/PK", owner="me").code == 404
    every = [re_path(r"^rows", _view(GenList, site.row).as_view())]
    assert _ask(site, every, "POST", "/rows").code == 405


# Which list limits a row


ADDRESSES = [
    ("GET", "/rows/PK"),
    ("GET", "/rows/PK/modal"),
    ("POST", "/rows/PK/edit"),
    ("POST", "/rows/PK/delete"),
]


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("prefix", ["", "/erp"])
@pytest.mark.parametrize(("method", "url"), ADDRESSES)
def test_every_address_of_a_row_follows_its_list(
    site: SimpleNamespace, method: str, url: str, prefix: str
) -> None:
    urls = _tree("rows", site.row)
    assert _ask(site, urls, method, url, owner="me", prefix=prefix).code < 400
    hers = _ask(site, urls, method, url, prefix=prefix)
    assert (hers.fate, hers.code) == ("untouched", 404)


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize(("method", "url"), ADDRESSES)
@pytest.mark.parametrize(
    ("root", "slash"), [("caf\u00e9", ""), ("rows", "/")], ids=["encoded", "slash"]
)
def test_encoded_addresses_and_addresses_that_end_in_a_slash(
    site: SimpleNamespace, root: str, slash: str, method: str, url: str
) -> None:
    urls = _tree(root, site.row, slash=slash)
    url = url.replace("rows", root) + slash
    assert _ask(site, urls, method, url, owner="me").code < 400
    hers = _ask(site, urls, method, url)
    assert (hers.fate, hers.code) == ("untouched", 404)


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("action", ["edit", "delete"])
def test_a_pattern_that_takes_a_longer_address(site: SimpleNamespace, action: str) -> None:
    urls = _tree("rows", site.row, end="")
    url = f"/rows/PK/{action}/x/y"
    assert _ask(site, urls, "POST", url, owner="me").code < 400
    hers = _ask(site, urls, "POST", url)
    assert (hers.fate, hers.code) == ("untouched", 404)


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("inherited", [False, True])
def test_the_limit_of_the_model_applies_when_the_list_inherits_it(
    site: SimpleNamespace, inherited: bool
) -> None:
    base = _view(GenList, site.soft)
    clss = type("Inherited", (base,), {"__module__": __name__}) if inherited else base
    urls = [*_tree("rows", site.soft, with_list=False), re_path("^rows$", clss.as_view())]
    assert _ask(site, urls, "POST", "/rows/PK/edit", site.soft, owner="me").fate == "changed"
    assert _ask(site, urls, "POST", "/rows/PK/edit", site.soft).code == 404


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("decorator", [lambda view: view, functools.wraps])
def test_the_list_has_the_arguments_of_its_url(site: SimpleNamespace, decorator: Any) -> None:
    def limit(self: Any, info: Any) -> dict[str, Q]:
        return {} if self.everything else _limit(self, info)

    view = _view(GenList, site.row, everything=True, __limitQ__=limit)
    function = view.as_view(everything=False)
    if decorator is functools.wraps:
        inner = function
        function = functools.wraps(inner)(lambda *args, **kwargs: inner(*args, **kwargs))
    urls = [*_tree("rows", site.row, with_list=False), re_path("^rows$", function)]
    assert _ask(site, urls, "POST", "/rows/PK/edit", owner="me").fate == "changed"
    assert _ask(site, urls, "POST", "/rows/PK/edit").code == 404


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize(("method", "url"), ADDRESSES)
def test_the_limit_of_a_sublist_has_the_arguments_of_its_address(
    site: SimpleNamespace, method: str, url: str
) -> None:
    def limit(self: Any, info: Any) -> dict[str, Q]:
        return {"parent": Q(owner=info.kwargs["cpk"])}

    root = r"owners/(?P<cpk>\w+)/rows"
    view = _view(GenList, site.row, __limitQ__=limit)
    urls = [*_tree(root, site.row, with_list=False), re_path(f"^{root}$", view.as_view())]
    assert _ask(site, urls, method, f"/owners/her{url}").code < 400
    other = _ask(site, urls, method, f"/owners/me{url}")
    assert (other.fate, other.code) == ("untouched", 404)


@pytest.mark.django_db(transaction=True)
def test_the_model_may_come_from_the_url_of_the_list(site: SimpleNamespace) -> None:
    function = _view(GenList, site.row).as_view(model=site.soft)
    urls = [*_tree("rows", site.soft, with_list=False), re_path("^rows$", function)]
    for method, url in ADDRESSES:
        assert _ask(site, urls, method, url, site.soft, owner="me").code < 400
        assert _ask(site, urls, method, url, site.soft).code == 404


@pytest.mark.django_db(transaction=True)
def test_the_list_in_its_place_goes_before_a_nearer_one(site: SimpleNamespace) -> None:
    # /rows/<pk> is a list too, with no limit: an edit address looks two pieces up
    urls = [
        re_path(r"^rows/(?P<pk>\w+)$", _view(GenList, site.row).as_view()),
        *_tree("rows", site.row),
    ]
    assert _ask(site, urls, "POST", "/rows/PK/edit").code == 404


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("slash", ["", "/"])
def test_the_list_in_its_place_counts_whatever_its_model_is(
    site: SimpleNamespace, slash: str
) -> None:
    urls = [
        re_path(rf"^rows{slash}$", _view(GenList, site.soft, __limitQ__=_limit).as_view()),
        *_tree("rows", site.row, slash=slash, with_list=False),
    ]
    url = f"/rows/PK/edit{slash}"
    assert _ask(site, urls, "POST", url, owner="me").fate == "changed"
    assert _ask(site, urls, "POST", url).code == 404


@pytest.mark.django_db(transaction=True)
def test_the_nearest_list_above_goes_first(site: SimpleNamespace) -> None:
    urls = [
        re_path(r"^top$", _view(GenList, site.row).as_view()),
        *_tree("top/rows", site.row),
    ]
    assert _ask(site, urls, "GET", "/top/rows/PK/modal", owner="me").code == 200
    assert _ask(site, urls, "GET", "/top/rows/PK/modal").code == 404


# No list above


LOOSE = [
    ("GET", "/loose/PK", GenDetail),
    ("POST", "/loose/PK/edit", GenUpdate),
    ("POST", "/loose/PK/delete", GenDelete),
]


def _loose(base: Any, model: Any, url: str, **attrs: Any) -> list[Any]:
    regex = "^" + url[1:].replace("PK", r"(?P<pk>\w+)") + "$"
    return [re_path(regex, _view(base, model, **attrs).as_view())]


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("what", ["nothing", "function", "view"])
@pytest.mark.parametrize(("method", "url", "base"), LOOSE)
def test_no_list_above_is_404_and_a_warning(
    site: SimpleNamespace,
    caplog: pytest.LogCaptureFixture,
    method: str,
    url: str,
    base: Any,
    what: str,
) -> None:
    urls = _loose(base, site.row, url)
    if what == "function":
        urls.append(re_path("^loose$", lambda request: HttpResponse("ok")))
    elif what == "view":
        urls.append(re_path("^loose$", _view(GenCreate, site.row).as_view()))
    answer = _ask(site, urls, method, url, owner="me")
    assert (answer.fate, answer.code) == ("untouched", 404)
    logged = [record for record in caplog.records if record.name == "codenerix.views"]
    assert [record.levelname for record in logged] == ["WARNING"]
    assert f"{base.__name__}Row" in logged[0].getMessage()
    assert "'/loose/" in logged[0].getMessage()


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize(("method", "url", "base"), LOOSE)
def test_the_limit_of_the_view_replaces_the_list(
    site: SimpleNamespace, method: str, url: str, base: Any
) -> None:
    for_all = _loose(base, site.row, url, __limitQ__=lambda self, info: {})
    assert _ask(site, for_all, method, url).code < 400
    limited = _loose(base, site.row, url, __limitQ__=_limit)
    assert _ask(site, limited, method, url, owner="me").code < 400
    assert _ask(site, limited, method, url).code == 404


@pytest.mark.django_db(transaction=True)
def test_the_limit_of_the_view_replaces_that_of_the_model_too(site: SimpleNamespace) -> None:
    urls = _loose(GenUpdate, site.soft, "/loose/PK/edit", __limitQ__=lambda self, info: {})
    assert _ask(site, urls, "POST", "/loose/PK/edit", site.soft).fate == "changed"


@pytest.mark.django_db(transaction=True)
def test_the_limit_of_a_view_may_ask_for_distinct_as_that_of_a_list(site: SimpleNamespace) -> None:
    def limit(self: Any, info: Any) -> dict[str, Any]:
        return {**_limit(self, info), "distinct": True}

    urls = _loose(GenUpdate, site.row, "/loose/PK/edit", __limitQ__=limit)
    assert _ask(site, urls, "POST", "/loose/PK/edit", owner="me").fate == "changed"
    assert _ask(site, urls, "POST", "/loose/PK/edit").code == 404


@pytest.mark.django_db(transaction=True)
def test_a_queryset_is_respected_and_does_not_replace_the_list(site: SimpleNamespace) -> None:
    base = _view(GenUpdate, site.row)

    def get_object(self: Any, queryset: Any = None) -> Any:
        return base.get_object(self, site.row.objects.exclude(name="original"))

    urls = _tree("rows", site.row)
    under = _loose(GenUpdate, site.row, "/rows/PK/edit", get_object=get_object)
    assert _ask(site, [*under, *urls], "POST", "/rows/PK/edit", owner="me").code == 404

    def everything(self: Any, queryset: Any = None) -> Any:
        return base.get_object(self, site.row.objects.all())

    own = _loose(GenUpdate, site.row, "/loose/PK/edit", get_object=everything)
    under = _loose(GenUpdate, site.row, "/rows/PK/edit", get_object=everything)
    assert _ask(site, [*under, *urls], "POST", "/rows/PK/edit", owner="me").fate == "changed"
    assert _ask(site, [*under, *urls], "POST", "/rows/PK/edit").code == 404
    assert _ask(site, own, "POST", "/loose/PK/edit", owner="me").code == 404


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("other", ["proxy", "child", "soft"])
def test_farther_up_only_a_list_of_the_very_model_counts(site: SimpleNamespace, other: str) -> None:
    model = getattr(site, other)
    for of_list, of_view in ((site.row, model), (model, site.row)):
        limited = re_path("^rows$", _view(GenList, of_list, __limitQ__=_limit).as_view())
        urls = [*_tree("rows", of_view, with_list=False), limited]
        assert _ask(site, urls, "GET", "/rows/PK/modal", of_view, owner="me").code == 404
        # In its place the list counts whatever its model is, as always
        assert _ask(site, urls, "GET", "/rows/PK", of_view, owner="me").code == 200
        assert _ask(site, urls, "GET", "/rows/PK", of_view).code == 404


# Lists whose pattern takes more than their own address


def _by_who(self: Any, info: Any) -> dict[str, Q]:
    return _limit(self, info) if info.kwargs.get("who") else {}


def _check_closed(site: SimpleNamespace, urls: list[Any], root: str, slash: str) -> None:
    for method, url in ADDRESSES:
        address = url.replace("/rows", f"/{root}", 1) + slash
        mine = _ask(site, urls, method, address, owner="me")
        assert mine.code < 400, f"{method} {address}"
        hers = _ask(site, urls, method, address)
        assert (hers.fate, hers.code) == ("untouched", 404), f"{method} {address}"


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("slash", ["", "/"])
@pytest.mark.parametrize("wide_model", ["row", "proxy"])
@pytest.mark.parametrize("wide", ["^top", r"^top/(?P<rest>\w+)", r"^top/(?P<rest>.*)$"])
def test_a_wide_list_does_not_replace_a_nearer_one(
    site: SimpleNamespace, wide: str, wide_model: str, slash: str
) -> None:
    every = _view(GenList, getattr(site, wide_model)).as_view()
    urls = [*_tree("top/rows", site.row, slash=slash), re_path(wide, every)]
    _check_closed(site, urls, "top/rows", slash)


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("wide", ["^top", "^top/"])
@pytest.mark.parametrize(("slash", "pattern"), [("", ""), ("/", "/"), ("", "/?")])
def test_a_wide_list_does_not_count_far_below_itself(
    site: SimpleNamespace, slash: str, pattern: str, wide: str
) -> None:
    urls = [
        re_path(rf"^top/rows/(?P<pk>\w+)/a/b{pattern}$", _view(GenDetail, site.row).as_view()),
        *_tree("top/rows", site.row, slash=pattern),
        re_path(wide, _view(GenList, site.proxy).as_view()),
    ]
    assert _ask(site, urls, "GET", f"/top/rows/PK/a/b{slash}", owner="me").code == 200
    assert _ask(site, urls, "GET", f"/top/rows/PK/a/b{slash}").code == 404


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("action", ["edit", "delete"])
def test_a_view_below_the_edit_or_delete_address(site: SimpleNamespace, action: str) -> None:
    urls = [
        re_path(rf"^top/rows/(?P<pk>\w+)/{action}/more$", _view(GenDetail, site.row).as_view()),
        *_tree("top/rows", site.row),
        re_path(r"^top/(?P<rest>.*)$", _view(GenList, site.row).as_view()),
    ]
    assert _ask(site, urls, "GET", f"/top/rows/PK/{action}/more", owner="me").code == 200
    assert _ask(site, urls, "GET", f"/top/rows/PK/{action}/more").code == 404


@pytest.mark.django_db(transaction=True)
def test_the_same_list_in_two_patterns_counts_in_both(site: SimpleNamespace) -> None:
    # Of another model, so it counts only in its place: the shorter one is not
    function = _view(GenList, site.proxy, __limitQ__=_limit).as_view()
    urls = [
        *_tree("rows/old", site.row, with_list=False),
        re_path("^rows$", function),
        re_path("^rows/old$", function),
    ]
    assert _ask(site, urls, "POST", "/rows/old/PK/edit", owner="me").fate == "changed"
    assert _ask(site, urls, "POST", "/rows/old/PK/edit").code == 404


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("slash", ["", "/"])
def test_a_sublist_under_a_wide_parent(site: SimpleNamespace, slash: str) -> None:
    parent = re_path(r"^own/(?P<cpk>\w+)", _view(GenList, site.row).as_view())
    urls = [*_tree(r"own/(?P<cpk>\w+)/sub", site.row, slash=slash), parent]
    _check_closed(site, urls, "own/9/sub", slash)


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("slash", ["", "/"])
def test_the_own_list_may_have_an_open_pattern(site: SimpleNamespace, slash: str) -> None:
    own = re_path("^rows", _view(GenList, site.row, __limitQ__=_limit).as_view())
    urls = [*_tree("rows", site.row, slash=slash, with_list=False), own]
    _check_closed(site, urls, "rows", slash)


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("slash", ["", "/"])
@pytest.mark.parametrize(
    "patterns",
    [
        [r"^rows(?:/(?P<who>\w+))?/?$"],
        [r"^rows(?:/(?P<who>\w+))?"],
        [r"^rows/?$", r"^rows/(?P<who>\w+)/?$"],
    ],
    ids=["one", "open", "two"],
)
def test_a_list_with_an_optional_argument_keeps_it(
    site: SimpleNamespace, patterns: list[str], slash: str
) -> None:
    # The same function in all: only its argument tells one list from the other
    function = _view(GenList, site.row, __limitQ__=_by_who).as_view()
    urls = [
        *_tree("rows/mine", site.row, slash=slash, with_list=False),
        *(re_path(pattern, function) for pattern in patterns),
    ]
    _check_closed(site, urls, "rows/mine", slash)


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize(("slash", "of_list"), [("", "/"), ("/", "")])
@pytest.mark.parametrize("wide", [[], ["^top"]], ids=["alone", "under a wide list"])
def test_a_list_and_its_rows_may_differ_in_the_final_slash(
    site: SimpleNamespace, wide: list[str], slash: str, of_list: str
) -> None:
    own = _view(GenList, site.row, __limitQ__=_limit).as_view()
    urls = [
        *_tree("top/rows", site.row, slash=slash, with_list=False),
        re_path(f"^top/rows{of_list}$", own),
        *(re_path(pattern, _view(GenList, site.row).as_view()) for pattern in wide),
    ]
    _check_closed(site, urls, "top/rows", slash)


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("slash", ["", "/"])
@pytest.mark.parametrize("wide", ["^top", r"^top/(?P<rest>\w+)"])
def test_a_wide_list_first_in_the_file_answers_instead_of_the_row(
    site: SimpleNamespace, wide: str, slash: str
) -> None:
    urls = [
        re_path(wide, _view(GenList, site.row).as_view()),
        *_tree("top/rows", site.row, slash=slash),
    ]
    for method, url in ADDRESSES:
        answer = _ask(site, urls, method, f"/top{url}{slash}")
        assert answer.fate == "untouched"
        assert "details" not in answer.text
