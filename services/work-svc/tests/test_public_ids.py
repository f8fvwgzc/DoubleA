"""Public ids (R79): task numbers per issue, project slug ids. Concurrency is checked live (row lock)."""

import asyncio
import re

from app.models import Issue, Project, Task
from app.models.base import new_slug_id
from app.schemas.org import ProjectOut
from app.schemas.work import TaskOut
from app.utils import public_ids


class FakeDb:
    def __init__(self):
        self.locked = []

    async def refresh(self, obj, attrs=None, with_for_update=None):
        self.locked.append((attrs, with_for_update))


def test_new_tasks_continue_the_issue_counter_under_a_lock():
    issue = Issue(identifier="ENG-12", task_seq=2)
    tasks = [Task(title="a"), Task(title="b")]
    db = FakeDb()
    asyncio.run(public_ids.number_tasks(db, issue, tasks))
    assert [(t.number, t.identifier) for t in tasks] == [(3, "ENG-12.3"), (4, "ENG-12.4")]
    assert issue.task_seq == 4
    assert db.locked == [(["task_seq"], True)]  # the issue row is locked before the counter is read


def test_project_slug_ids_are_12_hex_and_distinct():
    ids = {new_slug_id() for _ in range(1000)}
    assert len(ids) == 1000
    assert all(re.fullmatch(r"[0-9a-f]{12}", x) for x in ids)


def test_public_ids_are_in_the_api():
    assert {"number", "identifier"} <= TaskOut.model_fields.keys()
    assert "slug_id" in ProjectOut.model_fields
    assert Project.__table__.c.slug_id.unique
