"""A task whose run never reached its agent waits (C1), and a namespace that is busy does not hold up the scheduler (C5):
features/task_engine.py without Postgres."""

import asyncio
import uuid
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace as NS

import pytest
from app.features import runs, task_engine
from app.features.task_engine import GIVE_UP_S, LATER_S, Step
from app.models import Run, Task, TaskGroup
from app.utils.occ_agents import SLOTS_BUSY

START = datetime(2026, 12, 22, 9, 0, tzinfo=UTC)


def a_task(key: str, *needs: str, **more) -> Task:
    base = {"status": "running", "kind": "ask", "agent": "a", "attempt": 1, "failures": 0, "max_attempts": 1,
            "review": "none", "run_if": "all_succeeded", "priority": 0, "position": 0, "output": "", "result": {},
            "title": key, "instructions": "x"}  # fmt: skip
    return Task(id=uuid.uuid4(), key=key, depends_on=list(needs), **(base | more))


def a_step(*tasks: Task, status: str = "running") -> Step:
    group = TaskGroup(id=uuid.uuid4(), status=status, on_failure="skip_dependents", max_parallel=4)
    return Step(None, NS(id=uuid.uuid4()), group, list(tasks))


def a_run(took_s: int = 300, **more) -> Run:
    base = {"status": "failed", "error": SLOTS_BUSY, "output": "", "result": {"refused": True}}
    return Run(id=uuid.uuid4(), created_at=START, started_at=START, finished_at=START + timedelta(seconds=took_s),
               **(base | more))  # fmt: skip


def test_a_task_that_only_waited_for_its_agent_did_not_fail():
    c, d = a_task("c", feedback="Use EUR", result={"git": {"branch": "x"}}, output="before"), a_task(
        "d", "c", status="pending", attempt=0
    )
    step = a_step(c, d)
    step.settle(c, a_run())
    step.skip()
    step.finish()
    assert (c.status, c.failures, c.error, d.status, step.group.status) == ("ready", 0, SLOTS_BUSY, "pending", "running")  # fmt: skip
    assert (c.feedback, c.output, c.result["git"]) == ("Use EUR", "before", {"branch": "x"})
    assert c.not_before - step.now == timedelta(seconds=75)
    assert step.events == [("task.retrying", {"task": "c", "error": SLOTS_BUSY, "failures": 0, "in_s": 75})]


def test_a_task_gives_up_after_an_hour_of_waiting():
    c, tries, waits = a_task("c"), 0, []
    while c.status != "failed":
        step, tries = a_step(c), tries + 1
        step.settle(c, a_run(took_s=0))  # OpenClaw Enterprise is away: refused at once
        if c.status == "ready":
            waits.append((c.not_before - step.now).total_seconds())
            c.status = "running"
    assert waits[0] == LATER_S and max(waits) == 300 and waits == sorted(waits)
    assert GIVE_UP_S <= sum(waits) < GIVE_UP_S + 300 and tries < 40
    assert c.failures == 0 and c.error.startswith("gave up after 6") and c.error.endswith(SLOTS_BUSY)
    assert [e[0] for e in step.events] == ["task.finished"]


def test_a_real_failure_still_counts_and_a_canceled_group_ends():
    failed, canceled = a_task("a"), a_task("b")
    a_step(failed).settle(failed, a_run(result={}, error="no credits left"))
    assert (failed.status, failed.failures) == ("failed", 1)
    a_step(canceled, status="canceling").settle(canceled, a_run())
    assert canceled.status == "canceled"


@pytest.mark.parametrize(("not_before", "kept"), [(None, {"x": 1}), (START, {"x": 1, "waited_s": 900})])
def test_a_task_that_a_person_starts_again_has_not_waited_yet(monkeypatch, not_before, kept):
    t = a_task("a", status="ready", result={"x": 1, "waited_s": 900}, not_before=not_before)

    async def ok(_):
        return {}

    monkeypatch.setattr(runs, "runs_start", ok)
    monkeypatch.setattr(Step, "request", ok_request)
    assert asyncio.run(a_step(t).start(t)) and t.result == kept and t.status == "running"


async def ok_request(*_):
    return None


# ---- C5 ----
def test_the_loop_leaves_out_a_namespace_that_a_call_is_at_and_looks_again_after_it(monkeypatch):
    space = uuid.uuid4()

    class Db:
        info: dict = {}

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_):
            return False

        async def execute(self, _): ...

    monkeypatch.setattr(task_engine, "Session", Db)

    async def go():
        async with task_engine.alone(space):
            task_engine._wake.clear()
            await asyncio.wait_for(task_engine.advance(uuid.uuid4(), space), 1)
            assert not task_engine._wake.is_set()
        assert task_engine._wake.is_set()
        with pytest.raises(RuntimeError):  # a call that is refused wakes it too
            async with task_engine.alone(space):
                task_engine._wake.clear()
                raise RuntimeError
        assert task_engine._wake.is_set()

    asyncio.run(go())
