"""Shared model pieces: schema name, ids, FK helper, enums, timestamps."""

import enum
import secrets
import uuid
from datetime import datetime

from sqlalchemy import DateTime, Enum, ForeignKey, func
from sqlalchemy.orm import Mapped, mapped_column

SCHEMA = "work"


def new_id() -> uuid.UUID:
    return uuid.uuid7()


def new_slug_id() -> str:
    """Public id of a project (R79): 12 hex characters, like Linear's `slugId`. UUIDs never reach URLs."""
    return secrets.token_hex(6)


def fk(target: str, **kw) -> ForeignKey:
    return ForeignKey(f"{SCHEMA}.{target}", **kw)


def pg_enum(e: type[enum.Enum], name: str) -> Enum:
    return Enum(e, name=name, schema=SCHEMA, values_callable=lambda x: [m.value for m in x])


class Timestamped:
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class UserKind(enum.StrEnum):
    """Agents live in `users` too (R23): same memberships, same Cedar policies."""

    human = "human"
    agent = "agent"


class Role(enum.StrEnum):
    """Login roles (what the role picker shows). platform_admin lives on users.is_platform_admin."""

    platform_admin = "platform_admin"
    workspace_admin = "workspace_admin"
    member = "member"
    guest = "guest"


class TeamRole(enum.StrEnum):
    owner = "owner"  # the member who created the team
    member = "member"


class ProjectRole(enum.StrEnum):
    lead = "lead"  # set by the team owner
    member = "member"


class Status(enum.StrEnum):
    """Fixed workflow, same for every team."""

    backlog = "Backlog"
    ready = "Ready"
    in_progress = "InProgress"
    waiting = "Waiting"
    hold = "Hold"  # R85: open, not active work
    done = "Done"
    canceled = "Canceled"


class EstimateType(enum.StrEnum):
    not_used = "not_used"
    exponential = "exponential"
    fibonacci = "fibonacci"
    linear = "linear"
    tshirt = "tshirt"


ESTIMATE_SCALES: dict[EstimateType, list[int]] = {
    EstimateType.exponential: [1, 2, 4, 8, 16, 32, 64],
    EstimateType.fibonacci: [1, 2, 3, 5, 8, 13, 21],
    EstimateType.linear: [1, 2, 3, 4, 5, 6, 7],
    EstimateType.tshirt: [1, 2, 3, 5, 8, 13, 21],
}


class IterationRollover(enum.StrEnum):
    """What happens to an iteration's unfinished issues when it ends (R84)."""

    next = "next"  # move them to the next iteration, close it
    backlog = "backlog"  # take them out of any iteration, close it
    review = "review"  # wait under "Awaiting closure" until someone closes it and picks a destination


PRIORITIES = {0: "No priority", 1: "Urgent", 2: "High", 3: "Medium", 4: "Low"}


class ProjectStatus(enum.StrEnum):
    backlog = "backlog"
    planned = "planned"
    in_progress = "in_progress"
    paused = "paused"
    completed = "completed"
    canceled = "canceled"


class ProjectHealth(enum.StrEnum):
    on_track = "on_track"
    at_risk = "at_risk"
    off_track = "off_track"


class RelationType(enum.StrEnum):
    blocks = "blocks"
    related = "related"
    duplicate = "duplicate"


class Visibility(enum.StrEnum):
    team = "team"
    project = "project"
