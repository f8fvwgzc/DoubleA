"""What a task is told, and whose work it builds on (R91, docs/OCE-API.md#tasks)."""

import uuid
from collections.abc import Sequence
from pathlib import Path

from ..config import settings
from ..models import Task, TaskGroup
from ..runners.workspace import KEPT

RESULT_CHARS = 8000  # of each prerequisite's answer
FAILED = "Your last attempt ended with an error: "


def folder(space_id: object, task_id: object) -> Path:
    """A code task's own folder: its checkout and its Codex session, kept between attempts (runners/codex.py)."""
    return settings().runs_dir / "threads" / str(uuid.UUID(str(space_id))) / str(uuid.UUID(str(task_id)))


def brief(group: TaskGroup, task: Task, tasks: Sequence[Task]) -> str:
    """Everything a fresh session needs: the whole work, this task, what the tasks before it found."""
    parts = []
    if group.context.strip():
        parts.append(f"## About the whole work: {group.name}\n{group.context.strip()}")
    parts.append(f"## Your task: {task.title}\n{task.instructions.strip()}")
    by_key = {t.key: t for t in tasks}
    for d in (by_key[k] for k in task.depends_on):
        said = (d.output or "").strip()
        if len(said) > RESULT_CHARS:
            said = said[:RESULT_CHARS] + "\n… (cut)"
        lines = [f"### {d.key}: {d.title} ({d.status})", said or (d.error or "(no answer)")]
        if pr := (d.result or {}).get("pull_request"):
            lines.append(f"Pull request: {pr}")
        parts.append(
            ("## Results of the tasks before this one\n" if d.key == task.depends_on[0] else "")
            + "\n".join(lines)
        )
    if task.kind == "code" and base_tasks(task, tasks):
        parts.append("The changes of the tasks before this one are already in your checkout.")
    return "\n\n".join(parts)


def run_input(group: TaskGroup, task: Task, tasks: Sequence[Task]) -> dict:
    """`input` of the task's next run. A Codex session that goes on reads only `message` (runners/codex.py); the
    whole brief is there for a session that had to start anew."""
    text, again = brief(group, task, tasks), (task.feedback or "").strip()
    if task.kind == "code":
        out = {"title": task.title, "description": text}
        return out | ({"message": again} if again else {})
    return {"message": text + (f"\n\n## Your last answer was not accepted\n{again}" if again else "")}


def again(feedback: str | None, error: str | None) -> str:
    """What the next attempt is told after a failure: what a person asked for stays, because the failed one may never
    have read it; the error takes the place of an earlier one."""
    asked = (feedback or "").partition(FAILED)[0].strip()
    return "\n\n".join([*([asked] if asked else []), f"{FAILED}{error}\nContinue, and finish the task."])


def base_tasks(task: Task, tasks: Sequence[Task]) -> list[Task]:
    """The tasks whose changes this one starts from: its prerequisites that changed something in the same
    repository. One that changed nothing (or only answered) passes on what it was built on itself."""
    by_key = {t.key: t for t in tasks}
    out: dict[str, Task] = {}
    seen: set[str] = set()

    def walk(keys: Sequence[str]) -> None:
        for k in keys:
            if k in seen:
                continue
            seen.add(k)
            t = by_key[k]
            changed = ((t.result or {}).get("git") or {}).get("changed")
            if t.kind == "code" and t.status == "succeeded" and changed and t.repository == task.repository:
                out[k] = t
            else:
                walk(t.depends_on)

    walk(task.depends_on)
    return list(out.values())


def before(group: TaskGroup, task: Task, tasks: Sequence[Task]) -> list[dict]:
    """`trigger.before`: where the runner finds the work to start from (runners/workspace.py)."""
    return [{"key": t.key, "task_id": str(t.id), "branch": ((t.result or {}).get("git") or {}).get("branch"),
             "pushed": bool(((t.result or {}).get("git") or {}).get("pushed"))}
            for t in base_tasks(task, tasks)]  # fmt: skip


def lost(group: TaskGroup, task: Task, tasks: Sequence[Task]) -> list[str]:
    """The tasks whose changes this one starts from, and nobody has them any more: the checkout was cleaned up
    (OCE_TASK_KEEP_DAYS), and it was never pushed."""
    if task.kind != "code":
        return []
    return [b["key"] for b in before(group, task, tasks)
            if not b["pushed"] and not (folder(group.space_id, b["task_id"]) / KEPT).is_file()]  # fmt: skip
