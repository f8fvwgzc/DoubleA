"""The rules of a task group (R91, docs/OCE-API.md#tasks): which task may start, which is skipped, how it ends.

Pure functions over objects with `key, depends_on, run_if, status, priority, position, not_before`; nothing here
reads a database or a clock. features/task_engine.py applies them.

pending → ready (its prerequisites ended, it waits for a free place) → running → [in_review →] succeeded
                                                                     ↘ failed | canceled        skipped
"""

from collections.abc import Iterable, Sequence
from datetime import datetime
from typing import Any

from ..models.control import TASK_DONE, TASK_WAITING

BACKOFF_S, BACKOFF_MAX_S = 10, 300


class BadGraph(ValueError):
    """The tasks do not form a plan. The text names the tasks."""


def order(tasks: Sequence[Any]) -> list[str]:
    """The keys, every task after its prerequisites; else in their own order. BadGraph for a circle."""
    left = {t.key: set(t.depends_on) for t in tasks}
    out: list[str] = []
    while left:
        free = [k for k in left if not left[k] & left.keys()]
        if not free:
            raise BadGraph("these tasks wait for each other: " + " → ".join(circle(left)))
        out += free
        for k in free:
            del left[k]
    return out


def circle(left: dict[str, set[str]]) -> list[str]:
    path, at = [], next(iter(left))
    while at not in path:
        path.append(at)
        at = next(d for d in sorted(left[at]) if d in left)
    return [*path[path.index(at) :], at]


def check(new: Sequence[Any], old: Sequence[Any] = ()) -> None:
    """Refuse a plan that could never finish: double keys, unknown prerequisites, circles."""
    keys: set[str] = {t.key for t in old}
    for t in new:
        if t.key in keys:
            raise BadGraph(f"there are two tasks with the key '{t.key}'")
        keys.add(t.key)
    for t in new:
        if t.key in t.depends_on:
            raise BadGraph(f"task '{t.key}' depends on itself")
        if missing := [d for d in t.depends_on if d not in keys]:
            raise BadGraph(f"task '{t.key}' depends on unknown tasks: {', '.join(missing)}")
    order([*old, *new])


def waiting_for(task: Any, by_key: dict[str, Any]) -> list[str]:
    return [d for d in task.depends_on if by_key[d].status not in TASK_DONE]


def skips(tasks: Sequence[Any], on_failure: str) -> dict[str, str]:
    """Waiting tasks that can never run, with the reason. Follows the chain: a skipped task skips its own."""
    status, out = {t.key: t.status for t in tasks}, {}
    if on_failure == "stop_all" and (bad := [t.key for t in tasks if t.status == "failed"]):
        return {
            t.key: f"task '{bad[0]}' failed (on_failure: stop_all)" for t in tasks if t.status in TASK_WAITING
        }
    if on_failure == "continue":
        return {}
    by_key = {t.key: t for t in tasks}
    for k in order(tasks):
        t = by_key[k]
        if t.status not in TASK_WAITING or t.run_if == "all_finished":
            continue
        if bad := [d for d in t.depends_on if status[d] in ("failed", "skipped", "canceled")]:
            status[k], out[k] = "skipped", f"prerequisite '{bad[0]}' {_word(status[bad[0]])}"
    return out


def _word(status: str) -> str:
    return {"failed": "failed", "skipped": "was skipped", "canceled": "was canceled"}[status]


def ready(tasks: Sequence[Any]) -> list[Any]:
    """Waiting tasks whose prerequisites ended: higher priority first, then in the order they were given."""
    by_key = {t.key: t for t in tasks}
    free = [t for t in tasks if t.status in TASK_WAITING and not waiting_for(t, by_key)]
    return sorted(free, key=lambda t: (-t.priority, t.position))


def due(tasks: Iterable[Any], now: datetime) -> list[Any]:
    """Those that do not wait for a time (a retry after a failure)."""
    return [t for t in tasks if t.not_before is None or t.not_before <= now]


def outcome(tasks: Sequence[Any], canceling: bool) -> str | None:
    """How the group ended; None while a task is not done."""
    if any(t.status not in TASK_DONE for t in tasks):
        return None
    if canceling:
        return "canceled"
    return "succeeded" if all(t.status == "succeeded" for t in tasks) else "failed"


def dependents(tasks: Sequence[Any], key: str) -> list[Any]:
    """Every task that needs `key`, directly or not, in plan order."""
    found, by_key = {key}, {t.key: t for t in tasks}
    for k in order(tasks):
        if found & set(by_key[k].depends_on):
            found.add(k)
    return [by_key[k] for k in order(tasks) if k in found and k != key]


def backoff_s(failures: int) -> int:
    return min(BACKOFF_S * 2 ** max(failures - 1, 0), BACKOFF_MAX_S)
