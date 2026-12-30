"""A deleted role takes its groups and permissions with it, however it is deleted."""

from collections.abc import Iterator
from types import SimpleNamespace
from typing import Any

import pytest
from django.apps import apps
from django.contrib.auth.models import Group, Permission, User
from django.contrib.contenttypes.models import ContentType
from django.db import connections, models

from codenerix.models_people import (
    GenPerson,
    GenRole,
    refresh_deleted_role,
    remember_person,
)

ALIASES = ("default", "other")
PERMISSION = "role_permission"
pytestmark = pytest.mark.django_db(transaction=True, databases=ALIASES)


def _role(title: str, person: Any, null: bool, on_delete: Any = models.CASCADE, **meta: Any) -> Any:
    attrs = {
        "__module__": __name__,
        "Meta": type("Meta", (GenRole.Meta,), {"app_label": "codenerix"}),
        "CodenerixMeta": type("CodenerixMeta", (GenRole.CodenerixMeta,), meta),
        "person": models.OneToOneField(
            person, on_delete=on_delete, null=null, related_name=title.lower()
        ),
    }
    return type(f"RolePermissions{title}", (GenRole,), attrs)


# Nullable or not, it changes the order in which Django deletes in a cascade
@pytest.fixture(params=[False, True], ids=["required", "nullable"])
def roles(request: pytest.FixtureRequest) -> Iterator[SimpleNamespace]:
    person: Any = type(
        "RolePermissionsPerson",
        (GenPerson,),
        {
            "__module__": __name__,
            "Meta": type("Meta", (GenPerson.Meta,), {"app_label": "codenerix"}),
        },
    )
    first = _role(
        "First", person, request.param, rol_groups={"First": []}, rol_permissions=[PERMISSION]
    )
    second = _role("Second", person, request.param, rol_groups={"Second": []})
    kept = _role("Kept", person, True, models.SET_NULL, rol_groups={"Kept": []})
    built = [person, first, second, kept]
    for alias in ALIASES:
        with connections[alias].schema_editor() as editor:
            for model in built:
                editor.create_model(model)
        Permission.objects.using(alias).create(
            codename=PERMISSION,
            name="Permission of a role",
            content_type=ContentType.objects.using(alias).get_or_create(
                app_label="codenerix", model="rolepermissions"
            )[0],
        )
    try:
        yield SimpleNamespace(person=person, first=first, second=second, kept=kept)
    finally:
        for alias in ALIASES:
            with connections[alias].schema_editor() as editor:
                for model in reversed(built):
                    editor.delete_model(model)
        # Keep them out of apps.get_models() for the rest of the suite
        for model in built:
            del apps.all_models["codenerix"][model._meta.model_name]
        apps.clear_cache()


def _person(roles: SimpleNamespace, *names: str, using: str = "default") -> Any:
    user = User(username="user")
    user.save(using=using)
    person = roles.person(user=user, name="Name", surname="Surname")
    person.save(using=using)
    for name in names:
        getattr(roles, name)(person=person).save(using=using)
    return roles.person.objects.using(using).get(pk=person.pk)


def _granted(using: str = "default") -> tuple[list[str], list[str]]:
    user = User.objects.using(using).get(username="user")
    return (
        sorted(user.groups.values_list("name", flat=True)),
        sorted(user.user_permissions.values_list("codename", flat=True)),
    )


@pytest.mark.parametrize("using", ALIASES)
@pytest.mark.parametrize("how", ["instance", "cached", "queryset"])
def test_a_deleted_role_leaves_the_others(roles: SimpleNamespace, how: str, using: str) -> None:
    person = _person(roles, "first", "second", using=using)
    assert _granted(using) == (["First", "Second"], [PERMISSION])
    if how == "instance":
        roles.first.objects.using(using).get(person=person).delete()
    elif how == "cached":
        person.first.delete()
    else:
        roles.first.objects.using(using).filter(person=person).delete()
    assert _granted(using) == (["Second"], [])


def test_the_database_of_the_deletion_is_the_one_refreshed(roles: SimpleNamespace) -> None:
    for alias in ALIASES:
        _person(roles, "first", "second", using=alias)
    role = roles.first.objects.using("default").get()
    assert roles.first.objects.using("other").get().pk == role.pk
    role.delete(using="other")
    assert _granted("other") == (["Second"], [])
    assert _granted("default") == (["First", "Second"], [PERMISSION])


def test_the_person_may_be_only_in_the_database_of_the_deletion(roles: SimpleNamespace) -> None:
    person = _person(roles, "first", "second", using="other")
    role = roles.first.objects.using("other").get()
    # Not read from there: its relation would look for the person in "default"
    elsewhere = roles.first(pk=role.pk, person_id=person.pk)
    elsewhere.delete(using="other")
    assert not roles.first.objects.using("other").exists()
    assert _granted("other") == (["Second"], [])


def test_a_cascade_from_the_person_leaves_the_user_with_nothing(roles: SimpleNamespace) -> None:
    person = _person(roles, "first", "second", "kept")
    assert _granted() == (["First", "Kept", "Second"], [PERMISSION])
    roles.person.objects.filter(pk=person.pk).delete()
    assert not roles.person.objects.exists()
    assert _granted() == ([], [])
    assert roles.kept.objects.get().person is None


@pytest.mark.parametrize("how", ["person", "user", "users"])
def test_the_user_can_still_be_deleted(roles: SimpleNamespace, how: str) -> None:
    person = _person(roles, "first", "second", "kept")
    if how == "person":
        person.delete()
    elif how == "user":
        person.user.delete()
    else:
        User.objects.filter(pk=person.user.pk).delete()
    assert not User.objects.exists()
    assert not User.groups.through.objects.exists()
    assert not User.user_permissions.through.objects.exists()


def test_the_user_may_go_before_the_role(roles: SimpleNamespace) -> None:
    # The order of a cascade depends on the relations of each project. Said by
    # hand: with foreign keys no database lets go of the user alone
    role = roles.first.objects.get(person=_person(roles, "first"))
    remember_person(roles.first, instance=role, using="default")
    role._codenerix_person.user_id = 0
    refresh_deleted_role(roles.first, instance=role, using="default")
    assert _granted() == (["First"], [PERMISSION])


def test_a_role_without_a_person_or_a_user(roles: SimpleNamespace) -> None:
    roles.kept.objects.create(person=None).delete()
    person = roles.person(name="Name", surname="Surname")
    person.save()
    roles.first.objects.create(person=person)
    roles.first.objects.all().delete()
    assert not roles.first.objects.exists()


def test_a_model_that_is_not_a_role_is_left_alone() -> None:
    group = Group.objects.create(name="any")
    user = User.objects.create(username="user")
    user.groups.add(group)
    user.delete()
    assert not hasattr(user, "_codenerix_person")
    assert Group.objects.get() == group


def test_a_refresh_that_fails_keeps_the_role(roles: SimpleNamespace) -> None:
    person = _person(roles, "first", "second")
    roles.second.CodenerixMeta.rol_permissions = ["missing_permission"]
    with pytest.raises(OSError, match="missing_permission"):
        roles.first.objects.get(person=person).delete()
    assert roles.first.objects.filter(person=person).exists()
    assert _granted() == (["First", "Second"], [PERMISSION])


@pytest.mark.parametrize("on_delete", [models.SET_NULL, models.CASCADE])
def test_the_relation_may_be_in_the_person(on_delete: Any) -> None:
    app = {"app_label": "codenerix"}
    role: Any = type(
        "RolePermissionsHeld",
        (GenRole,),
        {
            "__module__": __name__,
            "Meta": type("Meta", (GenRole.Meta,), app),
            "CodenerixMeta": type("Meta", (GenRole.CodenerixMeta,), {"rol_groups": {"Held": []}}),
        },
    )
    person: Any = type(
        "RolePermissionsHolder",
        (GenPerson,),
        {
            "__module__": __name__,
            "Meta": type("Meta", (GenPerson.Meta,), app),
            "held": models.OneToOneField(role, on_delete=on_delete, null=True),
        },
    )
    built = [role, person]
    with connections["default"].schema_editor() as editor:
        for model in built:
            editor.create_model(model)
    try:
        user = User.objects.create(username="user")
        person.objects.create(user=user, name="Name", surname="Surname", held=role.objects.create())
        assert _granted() == (["Held"], [])
        role.objects.get().delete()
        assert _granted() == ([], [])
        assert person.objects.count() == (1 if on_delete is models.SET_NULL else 0)
    finally:
        with connections["default"].schema_editor() as editor:
            for model in reversed(built):
                editor.delete_model(model)
        for model in built:
            del apps.all_models["codenerix"][model._meta.model_name]
        apps.clear_cache()
