"""The rules of a task group (R91): order, refused plans, skips, what may start, how it ends."""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from app.features import task_rules as rules


def t(key: str, *needs: str, status: str = "pending", **more) -> SimpleNamespace:
    base = {"run_if": "all_succeeded", "priority": 0, "position": 0, "not_before": None}
    return SimpleNamespace(key=key, depends_on=list(needs), status=status, **(base | more))


def plan(*tasks: SimpleNamespace) -> list[SimpleNamespace]:
    for i, x in enumerate(tasks):
        x.position = i
    return list(tasks)


def keys(tasks) -> list[str]:
    return [x.key for x in tasks]


# ---- order and refused plans ----
def test_order_puts_prerequisites_first():
    tasks = plan(t("ship", "test", "docs"), t("test", "build"), t("docs", "build"), t("build"), t("lint"))
    got = rules.order(tasks)
    assert sorted(got) == sorted(keys(tasks))
    for x in tasks:
        assert all(got.index(d) < got.index(x.key) for d in x.depends_on)


def test_order_keeps_the_given_order_of_independent_tasks():
    assert rules.order(plan(t("c"), t("a"), t("b"))) == ["c", "a", "b"]
    assert rules.order([]) == []


@pytest.mark.parametrize(
    ("tasks", "circle"),
    [
        (plan(t("a", "b"), t("b", "a")), {"a", "b"}),
        (plan(t("a", "c"), t("b", "a"), t("c", "b")), {"a", "b", "c"}),
        (plan(t("ok"), t("in", "ok", "x"), t("x", "y"), t("y", "x"), t("after", "in")), {"x", "y"}),
    ],
)
def test_a_circle_is_refused_and_named(tasks, circle):
    with pytest.raises(rules.BadGraph) as e:
        rules.check(tasks)
    named = str(e.value).split(": ")[1].split(" → ")
    assert set(named) == circle
    assert named[0] == named[-1] and len(named) == len(circle) + 1


def test_unknown_self_and_double_tasks_are_refused():
    with pytest.raises(rules.BadGraph, match="'a' depends on unknown tasks: x, y"):
        rules.check(plan(t("a", "b", "x", "y"), t("b")))
    with pytest.raises(rules.BadGraph, match="'a' depends on itself"):
        rules.check(plan(t("a", "a")))
    with pytest.raises(rules.BadGraph, match="two tasks with the key 'a'"):
        rules.check(plan(t("a"), t("a")))


def test_new_tasks_are_checked_together_with_the_old_ones():
    old = plan(t("a", status="succeeded"), t("b", "a", status="failed"))
    rules.check([t("c", "a", "b"), t("d", "c")], old)
    with pytest.raises(rules.BadGraph, match="two tasks with the key 'b'"):
        rules.check([t("b")], old)
    with pytest.raises(rules.BadGraph, match="unknown tasks: z"):
        rules.check([t("c", "z")], old)


# ---- skips ----
def test_a_failure_skips_the_whole_chain_below_it():
    tasks = plan(t("a", status="failed"), t("b", "a"), t("c", "b"), t("free"), t("d", "free", "c"))
    assert rules.skips(tasks, "skip_dependents") == {
        "b": "prerequisite 'a' failed",
        "c": "prerequisite 'b' was skipped",
        "d": "prerequisite 'c' was skipped",
    }


def test_the_chain_is_followed_whatever_the_order_of_the_list():
    tasks = plan(t("c", "b"), t("b", "a", status="ready"), t("a", status="canceled"))
    assert rules.skips(tasks, "skip_dependents") == {
        "b": "prerequisite 'a' was canceled",
        "c": "prerequisite 'b' was skipped",
    }


def test_run_if_all_finished_is_never_skipped_for_a_failure():
    tasks = plan(
        t("a", status="failed"), t("b", "a"), t("clean", "a", "b", run_if="all_finished"), t("last", "clean")
    )
    assert rules.skips(tasks, "skip_dependents") == {"b": "prerequisite 'a' failed"}


def test_tasks_that_started_or_ended_are_not_skipped():
    tasks = plan(
        t("a", status="failed"),
        *(t(s, "a", status=s) for s in ("running", "in_review", "succeeded", "canceled")),
    )
    assert rules.skips(tasks, "skip_dependents") == {}


def test_stop_all_skips_everything_that_waits():
    tasks = plan(t("a", status="failed"), t("b"), t("c", "b", status="ready", run_if="all_finished"),
                 t("go", status="running"), t("ok", status="succeeded"))  # fmt: skip
    why = "task 'a' failed (on_failure: stop_all)"
    assert rules.skips(tasks, "stop_all") == {"b": why, "c": why}


def test_stop_all_without_a_failure_still_skips_after_a_canceled_task():
    tasks = plan(t("a", status="canceled"), t("b", "a"), t("free"))
    assert rules.skips(tasks, "stop_all") == {"b": "prerequisite 'a' was canceled"}


def test_continue_skips_nothing():
    tasks = plan(t("a", status="failed"), t("b", "a"), t("x", status="canceled"), t("y", "x"))
    assert rules.skips(tasks, "continue") == {}


@pytest.mark.parametrize("on_failure", ["skip_dependents", "stop_all", "continue"])
def test_nothing_is_skipped_while_all_goes_well(on_failure):
    tasks = plan(
        t("a", status="succeeded"), t("b", "a", status="running"), t("c", "b"), t("d", status="in_review")
    )
    assert rules.skips(tasks, on_failure) == {}


# ---- what may start ----
def test_waiting_for_names_the_open_prerequisites():
    tasks = plan(
        *(
            t(s, status=s)
            for s in (
                "succeeded",
                "failed",
                "skipped",
                "canceled",
                "running",
                "in_review",
                "ready",
                "pending",
            )
        )
    )
    last = t("last", *keys(tasks))
    assert rules.waiting_for(last, {x.key: x for x in tasks}) == ["running", "in_review", "ready", "pending"]


def test_ready_wants_every_prerequisite_ended():
    tasks = plan(t("a", status="succeeded"), t("b", status="running"), t("c", "a"), t("d", "a", "b"),
                 t("e", "c"), t("f", status="ready"), t("g", status="skipped"))  # fmt: skip
    assert keys(rules.ready(tasks)) == ["c", "f"]


def test_ready_takes_the_higher_priority_first_then_the_given_order():
    tasks = plan(
        t("a"),
        t("low", priority=-5),
        t("b"),
        t("high", priority=9),
        t("also-high", priority=9, status="ready"),
    )
    assert keys(rules.ready(tasks)) == ["high", "also-high", "a", "b", "low"]


def test_due_leaves_out_tasks_that_wait_for_a_time():
    now = datetime(2026, 1, 1, tzinfo=UTC)
    tasks = [t("free"), t("past", not_before=now - timedelta(seconds=1)), t("now", not_before=now),
             t("later", not_before=now + timedelta(seconds=1))]  # fmt: skip
    assert keys(rules.due(tasks, now)) == ["free", "past", "now"]


# ---- the end ----
@pytest.mark.parametrize("open_", ["pending", "ready", "running", "in_review"])
def test_a_group_goes_on_while_a_task_is_open(open_):
    tasks = plan(t("a", status="failed"), t("b", status=open_))
    assert rules.outcome(tasks, canceling=False) is None
    assert rules.outcome(tasks, canceling=True) is None


@pytest.mark.parametrize("bad", ["failed", "skipped", "canceled"])
def test_a_group_succeeds_only_when_all_its_tasks_did(bad):
    good = [t("a", status="succeeded"), t("b", status="succeeded")]
    assert rules.outcome(good, canceling=False) == "succeeded"
    assert rules.outcome([*good, t("c", status=bad)], canceling=False) == "failed"
    assert rules.outcome([*good, t("c", status=bad)], canceling=True) == "canceled"


def test_dependents_are_direct_and_indirect_in_plan_order():
    tasks = plan(t("d", "c"), t("c", "b"), t("b", "a"), t("a"), t("other"), t("e", "other", "a"))
    got = keys(rules.dependents(tasks, "a"))
    assert sorted(got) == ["b", "c", "d", "e"]
    assert got.index("b") < got.index("c") < got.index("d")
    assert rules.dependents(tasks, "d") == []


def test_the_wait_before_a_retry_doubles_up_to_a_limit():
    assert [rules.backoff_s(n) for n in range(1, 8)] == [10, 20, 40, 80, 160, 300, 300]
    assert rules.backoff_s(1000) == 300
