"""Dev seed (`make seed`). Idempotent: does nothing if the demo workspace exists.

Users (emails from .env SEED_*, one shared SEED_PASSWORD):
  dual   platform_admin + workspace_admin of "DoubleA"  -> role picker at login
  owner  member, team_owner of Engineering
  member member, project_lead of "Web app"
  guest  guest

People, teams, projects and issues only. No agents (R89): admins and team owners create them with "+ New agent".
"""

import asyncio
import os
import random
from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from .db import SessionLocal, engine
from .middleware.providers import hasher
from .models import (
    Comment,
    Issue,
    Iteration,
    Label,
    Milestone,
    Notification,
    Project,
    ProjectMember,
    ProjectRole,
    ProjectStatus,
    Role,
    Status,
    Task,
    Team,
    TeamMember,
    TeamRole,
    User,
    Workspace,
    WorkspaceMember,
    issue_subscriptions,
)  # fmt: skip
from .utils import public_ids

ISSUES = [
    ("Login page: role picker for dual-role users", Status.in_progress, 1, 3),
    ("Persist query cache in IndexedDB", Status.ready, 2, 5),
    ("Optimistic status change on the board", Status.in_progress, 2, 3),
    ("Breadcrumbs in the browser tab title", Status.done, 3, 1),
    ("SSE stream drops behind the Vite proxy", Status.waiting, 1, 2),
    ("Keyboard shortcut C opens new issue", Status.backlog, 4, 1),
    ("Inbox: mark all as read", Status.ready, 3, 2),
    ("Cedar policy for artifacts", Status.backlog, 2, 8),
    ("Dark mode tokens for the sidebar", Status.canceled, 0, None),
    ("Team settings: estimate scale picker", Status.backlog, 3, 2),
    ("Project progress bar on the project page", Status.done, 4, 1),
    ("WebSocket transport option", Status.backlog, 3, 3),
]


async def _user(db, email: str, name: str, password_hash: str, admin: bool = False) -> User:
    u = User(email=email, name=name, password_hash=password_hash, is_platform_admin=admin)
    db.add(u)
    await db.flush()
    return u


async def seed() -> None:
    env = os.environ
    async with SessionLocal() as db:
        if await db.scalar(select(Workspace.id).where(Workspace.slug == "doublea")):
            print("seed: workspace 'doublea' exists; nothing to do")
            return
        pw = hasher().hash(env["SEED_PASSWORD"])
        dual = await _user(db, env["SEED_DUAL_EMAIL"], "Ada Admin", pw, admin=True)
        owner = await _user(db, env["SEED_OWNER_EMAIL"], "Toma Owner", pw)
        member = await _user(db, env["SEED_MEMBER_EMAIL"], "Mina Member", pw)
        guest = await _user(db, env["SEED_GUEST_EMAIL"], "Gus Guest", pw)
        ws = Workspace(name="DoubleA", slug="doublea", owner_id=dual.id)
        db.add(ws)
        await db.flush()
        for u, r in (
            (dual, Role.workspace_admin),
            (owner, Role.member),
            (member, Role.member),
            (guest, Role.guest),
        ):
            db.add(WorkspaceMember(workspace_id=ws.id, user_id=u.id, role=r))
        eng = Team(workspace_id=ws.id, name="Engineering", key="ENG", color="#6366f1")
        des = Team(workspace_id=ws.id, name="Design", key="DES", color="#ec4899")
        db.add_all([eng, des])
        await db.flush()
        db.add_all([
            TeamMember(team_id=eng.id, user_id=owner.id, role=TeamRole.owner),
            TeamMember(team_id=eng.id, user_id=member.id),
            TeamMember(team_id=des.id, user_id=dual.id, role=TeamRole.owner),
        ])  # fmt: skip
        web = Project(team_id=eng.id, name="Web app", status=ProjectStatus.in_progress, color="#22c55e")
        api = Project(team_id=eng.id, name="API", status=ProjectStatus.planned, color="#f59e0b")
        ds = Project(team_id=des.id, name="Design system", status=ProjectStatus.in_progress, color="#ec4899")
        db.add_all([web, api, ds])
        await db.flush()
        db.add_all([
            ProjectMember(project_id=web.id, user_id=member.id, role=ProjectRole.lead),
            ProjectMember(project_id=api.id, user_id=owner.id, role=ProjectRole.lead),
            Milestone(project_id=web.id, name="Alpha", target_date=(datetime.now(UTC) + timedelta(days=14)).date()),
        ])  # fmt: skip
        now = datetime.now(UTC)
        iteration = Iteration(
            team_id=eng.id,
            starts_on=now.date() - timedelta(days=3),
            ends_on=now.date() + timedelta(days=10),
            number=1,
        )
        eng.iteration_seq = 1
        db.add(iteration)
        labels = [
            Label(workspace_id=ws.id, name=n, color=c)
            for n, c in (("Bug", "#ef4444"), ("Feature", "#8b5cf6"), ("Improvement", "#3b82f6"))
        ]
        db.add_all(labels)
        await db.flush()
        rnd = random.Random(7)
        people = [dual, owner, member, None]
        for n, (title, status, prio, est) in enumerate(ISSUES, start=1):
            team, project = (des, ds) if n in (9, 10) else (eng, web if n % 3 else api)
            team.issue_seq += 1
            i = Issue(
                team_id=team.id, project_id=project.id, number=team.issue_seq, identifier=f"{team.key}-{team.issue_seq}",
                title=title, status=status, priority=prio, estimate=est, assignee_id=(a := people[n % 4]) and a.id,
                creator_id=owner.id, sort_order=n, iteration_id=iteration.id if team is eng and n % 2 else None,
                completed_at=now if status == Status.done else None,
            )  # fmt: skip
            i.labels = [rnd.choice(labels)]
            db.add(i)
            await db.flush()
            await db.execute(issue_subscriptions.insert().values(issue_id=i.id, user_id=owner.id))
            if n <= 3:
                steps = [
                    Task(issue_id=i.id, title=f"Step {k}", status=Status.done if k == 1 else Status.backlog)
                    for k in (1, 2, 3)
                ]
                await public_ids.number_tasks(db, i, steps)
                db.add_all(steps)
                db.add(
                    Comment(issue_id=i.id, author_id=member.id, body="Looks good. I'll pick up the UI part.")
                )
                db.add(Notification(
                    workspace_id=ws.id, user_id=dual.id, type="comment", actor_user_id=member.id, issue_id=i.id,
                    project_id=project.id, title=f"Mina Member commented on {i.identifier}", body="Looks good.",
                ))  # fmt: skip
        await db.commit()
        print(
            "seed: done — users from .env SEED_* (password SEED_PASSWORD); no agents: create them in the app"
        )
    await engine.dispose()


if __name__ == "__main__":
    asyncio.run(seed())
