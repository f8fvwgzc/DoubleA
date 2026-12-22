"""When a schedule is due next (R92). Pure functions; the clock is the caller's.

A cron expression has five fields: minute, hour, day of the month, month, day of the week (0 and 7 are Sunday), in the
schedule's own time zone. As in cron, a day matches when one of the two day fields does, if both are set. A time that
the clock skips in spring runs an hour later; one that it has twice in autumn runs once.
"""

import functools
import zoneinfo
from datetime import UTC, datetime, time, timedelta

FIELDS = (("minute", 0, 59), ("hour", 0, 23), ("day", 1, 31), ("month", 1, 12), ("weekday", 0, 7))
NAMES = {
    "month": ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"],
    "weekday": ["sun", "mon", "tue", "wed", "thu", "fri", "sat"],
}
FAR = 366 * 8 + 1  # days to look ahead: 29 February can be 8 years away


class BadSchedule(ValueError):
    """The text says what is wrong."""


def _number(text: str, name: str, low: int, high: int) -> int:
    if text in (names := NAMES.get(name, [])):
        return names.index(text) + low
    if not (text.isascii() and text.isdigit()) or not low <= int(text) <= high:
        raise BadSchedule(f"cron: '{text}' is not a {name} ({low}–{high})")
    return int(text)


def _field(text: str, name: str, low: int, high: int) -> set[int]:
    out: set[int] = set()
    for part in text.split(","):
        span, slash, step = part.partition("/")
        every = _number(step, "step", 1, high) if slash else 1
        if span == "*":
            first, last = low, high
        else:
            a, dash, b = span.partition("-")
            first = _number(a, name, low, high)
            last = _number(b, name, low, high) if dash else (high if slash else first)
            if last < first:
                raise BadSchedule(f"cron: '{span}' ends before it starts")
        out |= set(range(first, last + 1, every))
    return out


@functools.lru_cache(512)
def parse(expression: str) -> tuple[frozenset[int], ...]:
    """(minutes, hours, days, months, weekdays with 0 for Sunday); a day field that is `*` is empty."""
    parts = expression.lower().split()
    if len(parts) != 5:
        raise BadSchedule("cron needs five fields: minute hour day month weekday, e.g. 0 9 * * mon-fri")
    minutes, hours, days, months, weekdays = (_field(p, *f) for p, f in zip(parts, FIELDS, strict=True))
    return (frozenset(minutes), frozenset(hours), frozenset() if parts[2].startswith("*") and days == set(range(1, 32)) else frozenset(days),
            frozenset(months), frozenset() if parts[4].startswith("*") and weekdays == set(range(8)) else frozenset(d % 7 for d in weekdays))  # fmt: skip


@functools.lru_cache(1)
def _zones() -> set[str]:
    return zoneinfo.available_timezones()


def zone(name: str) -> zoneinfo.ZoneInfo:
    if name not in _zones():
        raise BadSchedule(f"timezone: '{name}' is unknown; use a name like Europe/Berlin or UTC")
    return zoneinfo.ZoneInfo(name)


def _day(day: datetime, days: frozenset[int], weekdays: frozenset[int]) -> bool:
    by_day, by_week = day.day in days, day.isoweekday() % 7 in weekdays
    if days and weekdays:
        return by_day or by_week
    return by_day if days else by_week if weekdays else True


def after(expression: str, timezone: str, now: datetime) -> datetime:
    """The first time after `now`, in UTC."""
    minutes, hours, days, months, weekdays = parse(expression)
    tz = zone(timezone)
    first = now.astimezone(tz).date()
    twice = (
        (0, 1) if len(hours) == 24 else (0,)
    )  # the clock goes back: `*/5 * * * *` goes on, `30 2 * * *` runs once
    for n in range(-1, FAR):  # from the day before: a time that the clock skipped can lie behind midnight
        day = datetime.combine(first + timedelta(days=n), time())
        if day.month not in months or not _day(day, days, weekdays):
            continue
        times = (day.replace(hour=h, minute=m, tzinfo=tz, fold=f).astimezone(UTC)
                 for h in hours for m in minutes for f in twice)  # fmt: skip
        if later := [t for t in times if t > now]:
            return min(later)
    raise BadSchedule(f"cron: '{expression}' never happens")


def following(*, cron: str | None, timezone: str, every_s: int | None, at: datetime | None, now: datetime,
              last: datetime | None = None) -> datetime | None:  # fmt: skip
    """The next time of a schedule; None: never again. `last`: the time that has just been due. An interval keeps its
    rhythm, and leaves out what was missed."""
    if cron:
        return after(cron, timezone, now)
    if every_s:
        start = last or now
        missed = max((now - start) // timedelta(seconds=every_s), 0)
        return start + timedelta(seconds=every_s * (missed + 1))
    return at if at and last is None else None
