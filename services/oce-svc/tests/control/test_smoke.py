"""One task group through the whole service: order, work passed on, a service tool, the authz-svc."""

from .conftest import task


def test_a_group_runs_in_order_and_passes_the_work_on(service):
    ns = service.space()
    service.billing(ns)
    service.agent(ns, tools=["billing.*"])
    g = service.group(ns, [task("base", "RUN: echo A > a.txt"), task("left", "RUN: echo B > b.txt", depends_on=["base"]),
                           task("right", 'TOOL: billing__create_invoice {"customer": "acme", "amount": 5}', depends_on=["base"]),
                           task("join", "RUN: cat a.txt b.txt", depends_on=["left", "right"])])  # fmt: skip
    done = service.ended(ns, g)
    assert done["status"] == "succeeded", done
    out = {t["key"]: t["output"] for t in done["tasks"]}
    assert out["join"].split() == ["A", "B"]
    assert '"path": "invoices/acme"' in out["right"] and "svc-secret" not in out["right"]
    assert service.seen("billing")[-1]["headers"]["x-api-key"] == "svc-secret-1234567890"
