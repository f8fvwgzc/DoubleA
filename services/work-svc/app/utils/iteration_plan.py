"""Iteration cadence planner (R84, specs/iterations.md). Pure: no database, so preview, save and the sweep agree.

Fixed: started, awaiting and closed iterations, and planned ones made by hand. They never move.
Automatic periods are contiguous and `weeks` long. The first starts the day after the latest fixed iteration ends,
or at the anchor if that is later; an anchor in the past advances whole periods until one is not over yet (it may
contain today: it becomes the current iteration). `ahead` counts hand-made planned ones too. Planned automatic
iterations are re-dated in order and keep their number and issues; missing ones are new; empty extras are deleted;
extras with issues get the periods after.
"""

import uuid
from dataclasses import dataclass, field
from datetime import date, timedelta


@dataclass(frozen=True)
class Known:
    """What the planner needs of an existing iteration."""

    id: uuid.UUID
    number: int
    starts_on: date
    ends_on: date
    closed: bool = False
    issues: int = 0
    auto: bool = True


@dataclass(frozen=True)
class Period:
    number: int
    starts_on: date
    ends_on: date
    iteration_id: uuid.UUID | None = None  # an existing planned iteration that gets these dates
    current: bool = False  # contains today


@dataclass
class Plan:
    periods: list[Period] = field(default_factory=list)
    delete: list[uuid.UUID] = field(default_factory=list)  # empty planned iterations no longer needed
    seq: int = 0  # the team's iteration_seq after the new numbers


def plan(weeks: int, anchor: date | None, ahead: int, existing: list[Known], today: date, seq: int) -> Plan:
    if anchor is None:
        return Plan(seq=seq)  # not configured
    length = timedelta(weeks=weeks)

    def movable(k: Known) -> bool:
        return k.auto and not k.closed and k.starts_on > today

    fixed = [k for k in existing if not movable(k)]
    planned = sorted((k for k in existing if movable(k)), key=lambda k: k.starts_on)
    start = anchor
    if fixed:
        start = max(start, max(k.ends_on for k in fixed) + timedelta(days=1))
    while start + length <= today:  # the whole period is over: nothing is created in the past
        start += length
    by_hand = sum(1 for k in fixed if not k.closed and k.starts_on > today)
    want = max(ahead - by_hand, 0) + (1 if start <= today else 0)
    keep = [k for k in planned if k.issues]
    extra = [k for k in planned[want:] if not k.issues]
    slots = planned[:want] + [k for k in keep if k not in planned[:want]]
    count = max(want, len(slots))
    out: list[Period] = []
    for n in range(count):
        s = start + n * length
        mine = slots[n] if n < len(slots) else None
        if mine is None:
            seq += 1
        out.append(
            Period(
                mine.number if mine else seq, s, s + length - timedelta(days=1), mine and mine.id, s <= today
            )
        )
    return Plan(periods=out, delete=[k.id for k in extra], seq=seq)
