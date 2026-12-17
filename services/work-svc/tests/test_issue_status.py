"""R85: every issue starts in Backlog, and Hold is an open status between Waiting and Done."""

import uuid

from app.models import Status
from app.schemas import IssueCreate


def test_issue_create_takes_no_status():
    body = IssueCreate.model_validate({"project_id": str(uuid.uuid4()), "title": "x", "status": "Done"})
    assert "status" not in IssueCreate.model_fields
    assert "status" not in body.model_dump()


def test_hold_sits_between_waiting_and_done():
    order = list(Status)
    assert order.index(Status.hold) == order.index(Status.waiting) + 1 == order.index(Status.done) - 1
