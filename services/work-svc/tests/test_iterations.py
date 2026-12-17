"""Iteration cadence planner and schemas (R84, specs/iterations.md). Pure: no database."""

import uuid
from datetime import UTC, date, datetime, timedelta

import pytest
from app.schemas import IterationSettings
from app.utils.iteration_ops import state_of
from app.utils.iteration_plan import Known, plan
from pydantic import ValidationError

TODAY = date(2026, 12, 17)


def k(n: int, start: str, end: str, **kw) -> Known:
    return Known(uuid.uuid4(), n, date.fromisoformat(start), date.fromisoformat(end), **kw)


def spans(p) -> list[tuple[int, str, str]]:
    return [(x.number, x.starts_on.isoformat(), x.ends_on.isoformat()) for x in p.periods]


def test_not_configured_plans_nothing():
    assert plan(2, None, 3, [], TODAY, 0).periods == []


def test_screenshot_example_continues_after_the_current_iteration():
    cur = k(21, "2026-12-04", "2026-12-18")
    p = plan(2, date(2026, 12, 17), 3, [cur], TODAY, 21)
    assert spans(p) == [(22, "2026-12-19", "2027-01-01"), (23, "2027-01-02", "2027-01-15"),
                        (24, "2027-01-16", "2027-01-29")]  # fmt: skip
    assert p.seq == 24 and not any(x.current for x in p.periods)


def test_anchor_today_creates_the_current_iteration():
    p = plan(2, TODAY, 2, [], TODAY, 0)
    assert spans(p) == [
        (1, "2026-12-17", "2026-12-30"),
        (2, "2026-12-31", "2027-01-13"),
        (3, "2027-01-14", "2027-01-27"),
    ]
    assert [x.current for x in p.periods] == [True, False, False]


def test_anchor_in_the_past_skips_whole_periods():
    p = plan(1, date(2026, 11, 30), 1, [], TODAY, 0)  # Mondays: 11-30, 12-07, 12-14 contains the 17th
    assert spans(p)[0] == (1, "2026-12-14", "2026-12-20") and p.periods[0].current


def test_planned_iterations_are_redated_and_keep_number_and_id():
    cur = k(1, "2026-12-10", "2026-12-23")
    a, b = k(2, "2026-12-24", "2027-01-06"), k(3, "2027-01-07", "2027-01-20")
    p = plan(1, date(2026, 12, 10), 2, [cur, a, b], TODAY, 3)
    assert spans(p) == [(2, "2026-12-24", "2026-12-30"), (3, "2026-12-31", "2027-01-06")]
    assert [x.iteration_id for x in p.periods] == [a.id, b.id] and p.delete == [] and p.seq == 3


def test_extra_planned_iterations_go_unless_they_have_issues():
    a, b, c = (
        k(1, "2027-01-01", "2027-01-14"),
        k(2, "2027-01-15", "2027-01-28", issues=4),
        k(3, "2027-01-29", "2027-02-11"),
    )
    p = plan(2, date(2027, 1, 1), 1, [a, b, c], TODAY, 3)
    assert [x.iteration_id for x in p.periods] == [a.id, b.id]  # b keeps its issues and gets the next slot
    assert p.delete == [c.id]


def test_started_closed_and_hand_made_iterations_never_move():
    done = k(1, "2026-11-01", "2026-11-14", closed=True)
    late = k(2, "2026-11-15", "2026-11-28")  # ended, awaiting closure
    hand = k(3, "2027-01-04", "2027-01-10", auto=False)
    p = plan(2, date(2026, 11, 1), 2, [done, late, hand], TODAY, 3)
    assert spans(p) == [(4, "2027-01-11", "2027-01-24")]  # after the hand-made one; it counts toward `ahead`
    assert hand.id not in p.delete


def test_state_follows_the_teams_today():
    class R:
        closed_at = None
        starts_on, ends_on = date(2026, 12, 17), date(2026, 12, 30)

    assert state_of(R, date(2026, 12, 16)) == "planned"
    assert state_of(R, date(2026, 12, 17)) == "current"
    assert state_of(R, date(2026, 12, 31)) == "awaiting_closure"
    R.closed_at = datetime.now(UTC)
    assert state_of(R, date(2026, 12, 31)) == "closed"


def test_settings_check_zone_and_ranges():
    assert IterationSettings(timezone="Asia/Tokyo").timezone == "Asia/Tokyo"
    for bad in ({"timezone": "Mars/Base"}, {"weeks": 9}, {"ahead": 0}, {"rollover": "later"}):
        with pytest.raises(ValidationError):
            IterationSettings(**bad)
    assert timedelta(weeks=IterationSettings().weeks).days == 14
