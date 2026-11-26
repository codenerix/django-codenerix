"""daterange_filter, dt_to_tz and DateRangeFilterInterval.

The date range picker sends UTC instants ("2030-12-31T23:00:00.000Z" for
2031-01-01 00:00 in Madrid). With USE_TZ=False the database holds wall-clock
time in TIME_ZONE, so the bounds must be converted there and made naive: an
aware value made SQLite and MySQL refuse the query.
"""

import datetime
from typing import Any

import pytest
from django.contrib.admin.models import ADDITION, LogEntry
from django.contrib.auth.models import User
from django.db.models import Q
from django.test import override_settings

from codenerix.helpers import DateRangeFilterInterval, daterange_filter, dt_to_tz

UTC = datetime.timezone.utc
# 2031-01-01 00:00 - 2031-12-31 23:59:59.999 in Madrid (UTC+1 in winter)
PICKED = {"startDate": "2030-12-31T23:00:00.000Z", "endDate": "2031-12-31T22:59:59.999Z"}
NAIVE_START = datetime.datetime(2031, 1, 1, 0, 0)
NAIVE_END = datetime.datetime(2031, 12, 31, 23, 59, 59, 999000)
AWARE_START = datetime.datetime(2030, 12, 31, 23, 0, tzinfo=UTC)
AWARE_END = datetime.datetime(2031, 12, 31, 22, 59, 59, 999000, tzinfo=UTC)

NAIVE_TZ = {"USE_TZ": False, "TIME_ZONE": "Europe/Madrid"}


def test_dt_to_tz_none() -> None:
    assert dt_to_tz(None) is None


@override_settings(**NAIVE_TZ)
def test_dt_to_tz_naive_settings_converts_to_time_zone() -> None:
    assert dt_to_tz(AWARE_START) == NAIVE_START
    # Already naive: taken as wall-clock time, untouched
    assert dt_to_tz(NAIVE_START) == NAIVE_START


@override_settings(USE_TZ=True, TIME_ZONE="Europe/Madrid")
def test_dt_to_tz_aware_settings_untouched() -> None:
    # The ORM converts aware values itself when USE_TZ=True
    assert dt_to_tz(AWARE_START) is AWARE_START


@override_settings(**NAIVE_TZ)
@pytest.mark.parametrize(
    "value",
    [PICKED, {"startDate": AWARE_START, "endDate": AWARE_END}],
    ids=["strings", "datetimes"],
)
def test_daterange_filter_naive_settings(value: dict[str, Any]) -> None:
    assert daterange_filter(value, "when") == {
        "when__gte": NAIVE_START,
        "when__lte": NAIVE_END,
    }


@override_settings(USE_TZ=True, TIME_ZONE="Europe/Madrid")
def test_daterange_filter_aware_settings_and_end_field() -> None:
    assert daterange_filter(PICKED, "date_ini", "date_end") == {
        "date_ini__gte": AWARE_START,
        "date_end__lte": AWARE_END,
    }


def test_interval_factory() -> None:
    label, rule, kind = DateRangeFilterInterval.factory("date_ini", "date_end", "Dates")
    assert (label, kind) == ("Dates", "daterange")
    with override_settings(USE_TZ=True):
        assert rule(PICKED) == Q(date_ini__gte=AWARE_START, date_end__lte=AWARE_END)


def _log(when: datetime.datetime) -> None:
    user = User.objects.get_or_create(username="u")[0]
    entry = LogEntry.objects.create(
        user=user, object_id="1", object_repr=str(when), action_flag=ADDITION
    )
    # auto_now_add on create; set the instant afterwards
    LogEntry.objects.filter(pk=entry.pk).update(action_time=when)


@pytest.mark.django_db
@override_settings(**NAIVE_TZ)
def test_query_on_naive_datetime_field() -> None:
    # Wall-clock times in Madrid, as a USE_TZ=False database holds them
    _log(datetime.datetime(2030, 12, 31, 23, 30))  # Dec 31 local: out
    _log(datetime.datetime(2031, 1, 1, 0, 30))  # Jan 1 local: in
    found = LogEntry.objects.filter(Q(**daterange_filter(PICKED, "action_time")))
    assert [e.object_repr for e in found] == ["2031-01-01 00:30:00"]
