"""When a schedule is due next (R92, app/utils/cron.py)."""

from datetime import UTC, datetime, timedelta

import pytest
from app.utils import cron


def at(text: str) -> datetime:
    return datetime.fromisoformat(text).astimezone(UTC)


@pytest.mark.parametrize(
    ("expression", "zone", "now", "want"),
    [
        ("0 9 * * mon-fri", "UTC", "2026-12-25T09:00+00:00", "2026-12-28T09:00+00:00"),  # Friday → Monday
        ("0 9 * * *", "Asia/Ulaanbaatar", "2026-12-22T00:59+00:00", "2026-12-22T01:00+00:00"),
        ("*/15 * * * *", "UTC", "2026-12-22T10:07:30+00:00", "2026-12-22T10:15+00:00"),
        ("5/20 8-10/2 * * *", "UTC", "2026-12-22T08:45+00:00", "2026-12-22T10:05+00:00"),
        ("0 0 29 2 *", "UTC", "2026-12-22T00:00+00:00", "2028-02-29T00:00+00:00"),
        ("0 0 1 jan 7", "UTC", "2026-12-22T00:00+00:00", "2027-01-01T00:00+00:00"),  # either day field
        ("0 0 13 * 5", "UTC", "2026-12-22T00:00+00:00", "2026-12-25T00:00+00:00"),
        # clocks: 02:30 is skipped on 2027-03-28 and comes twice on 2027-10-31
        ("30 2 * * *", "Europe/Berlin", "2027-03-27T12:00+01:00", "2027-03-28T01:30+00:00"),
        ("30 2 * * *", "Europe/Berlin", "2027-10-30T12:00+02:00", "2027-10-31T00:30+00:00"),
        ("30 2 * * *", "Europe/Berlin", "2027-10-31T00:30+00:00", "2027-11-01T01:30+00:00"),
    ],
)
def test_the_next_time(expression, zone, now, want):
    assert cron.after(expression, zone, at(now)) == at(want)


@pytest.mark.parametrize(
    ("expression", "zone", "says"),
    [
        ("0 9 * *", "UTC", "five fields"),
        ("60 9 * * *", "UTC", "'60' is not a minute"),
        ("0 9 * * mon-", "UTC", "'' is not a weekday"),
        ("0 9 * * fri-mon", "UTC", "ends before it starts"),
        ("*/0 * * * *", "UTC", "'0' is not a step"),
        ("0 9 ٣ * *", "UTC", "is not a day"),
        ("0 0 30 2 *", "UTC", "never happens"),
        ("0 9 * * *", "Berlin", "timezone: 'Berlin' is unknown"),
        ("0 9 * * *", "../../etc/passwd", "is unknown"),
    ],
)
def test_what_is_refused(expression, zone, says):
    with pytest.raises(cron.BadSchedule, match=says.replace("(", r"\(")):
        cron.after(expression, zone, at("2026-12-22T00:00+00:00"))


def test_an_interval_keeps_its_rhythm_and_leaves_out_what_was_missed():
    now = at("2026-12-22T10:00+00:00")
    more = {"cron": None, "timezone": "UTC", "at": None, "every_s": 600}
    assert cron.following(**more, now=now) == now + timedelta(minutes=10)
    due = now - timedelta(minutes=35)
    assert cron.following(**more, now=now, last=due) == now + timedelta(minutes=5)
    assert cron.following(**more, now=now, last=now) == now + timedelta(minutes=10)


def test_once_means_once():
    now, due = at("2026-12-22T10:00+00:00"), at("2026-12-22T11:00+00:00")
    more = {"cron": None, "timezone": "UTC", "every_s": None, "at": due}
    assert cron.following(**more, now=now) == due
    assert cron.following(**more, now=due, last=due) is None


@pytest.mark.parametrize("expression, runs", [("*/30 * * * *", 6), ("0 * * * *", 3), ("30 2 * * *", 1)])
def test_an_hour_that_comes_twice(expression, runs):
    """31 October 2027 in Berlin: 02:00 to 03:00 is there twice, from 00:00 to 02:00 UTC."""
    now, end = datetime(2027, 10, 30, 23, 59, tzinfo=UTC), datetime(2027, 10, 31, 2, 59, tzinfo=UTC)
    got = []
    while (now := cron.after(expression, "Europe/Berlin", now)) < end:
        got.append(now)
    assert len(got) == runs and got == sorted(set(got))
