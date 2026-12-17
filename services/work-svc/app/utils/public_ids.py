"""Public ids (R79): what URLs and screens show instead of UUIDs.

Teams have `key` (ENG), issues `identifier` (ENG-12, from `teams.issue_seq`), projects `slug_id` (model default),
tasks `identifier` ENG-12.3 from the per-issue counter `issues.task_seq` handed out here.
Issues never change team and team keys never change, so stored identifiers stay right.
"""

from sqlalchemy.ext.asyncio import AsyncSession

from ..models import Issue, Task


async def number_tasks(db: AsyncSession, issue: Issue, tasks: list[Task]) -> None:
    """Give each new task the issue's next number. The issue row is locked, so concurrent creates never share one."""
    await db.refresh(issue, ["task_seq"], with_for_update=True)
    for task in tasks:
        issue.task_seq += 1
        task.number = issue.task_seq
        task.identifier = f"{issue.identifier}.{issue.task_seq}"
