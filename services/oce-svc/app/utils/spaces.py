"""Control namespaces (R91): where `/v1` keeps what a team or project configures. docs/OCE-API.md#namespaces.

A namespace's id takes the place of a workspace id everywhere else in oce-svc, so `get(workspace_id)` tells whether a
workspace is one of ours (None: it is work-svc's). Agents, skills and sandboxes live in tables with one global key;
a namespace's own are stored as `<key>-<12 hex of its id>` and shown without the ending.
"""

import fnmatch
import functools
import uuid
from collections.abc import Awaitable, Callable, Iterable
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from ..config import settings
from ..db import Session
from ..models import Resource, Space
from . import crypto

# the last 12 hex digits: a uuid7 starts with the time, so two namespaces made together share their first digits
ENDING = 12
LIMITS = {
    "max_tasks_per_group": (1, 1000),
    "max_parallel_tasks": (1, 200),
    "max_active_groups": (1, 1000),
    "max_running_runs": (1, 400),
}


def stored(space_id: uuid.UUID | str, key: str) -> str:
    return f"{key}-{uuid.UUID(str(space_id)).hex[-ENDING:]}"


def shown(space_id: uuid.UUID | str, key: str) -> str:
    return key.removesuffix(f"-{uuid.UUID(str(space_id)).hex[-ENDING:]}")


async def shared(db, keys: Iterable[str]) -> set[str]:
    """Those of these stored keys that are the installation's. The others end like the keys of a namespace, so they
    are that namespace's own: nobody else may see, use or change them."""
    endings = {i.hex[-ENDING:] for i in (await db.scalars(select(Space.id))).all()}
    return {key for key in keys if key.rpartition("-")[2] not in endings}


def upsert[**P, T](put: Callable[P, Awaitable[T]]) -> Callable[P, Awaitable[T]]:
    """For a create-or-replace. FOR UPDATE locks nothing while the row does not exist, so of two calls that make the
    same new item at once one fails at its INSERT. Then the item is there, and the same call replaces it."""

    @functools.wraps(put)
    async def call(*args: P.args, **kwargs: P.kwargs) -> T:
        try:
            return await put(*args, **kwargs)
        except IntegrityError:
            return await put(*args, **kwargs)

    return call


async def get(workspace_id: Any) -> Space | None:
    """The namespace with this id; None when the workspace belongs to work-svc."""
    try:
        sid = uuid.UUID(str(workspace_id))
    except ValueError:
        return None
    async with Session() as db:
        return await db.get(Space, sid)


async def find(ref: str) -> Space | None:
    """By id, or by key: a key may look like an id."""
    if (space := await get(ref)) is not None:
        return space
    async with Session() as db:
        return await db.scalar(select(Space).where(Space.key == ref))


async def resource(space_id: uuid.UUID, kind: str, key: str) -> Resource | None:
    async with Session() as db:
        return await db.get(Resource, (space_id, kind, key))


async def resources(space_id: uuid.UUID, kind: str) -> list[Resource]:
    q = select(Resource).where(Resource.space_id == space_id, Resource.kind == kind).order_by(Resource.key)
    async with Session() as db:
        return list((await db.scalars(q)).all())


def limits(space: Space) -> dict[str, int]:
    """The installation's limits, with what the namespace's admin set for it on top."""
    s = settings()
    out = {
        "max_tasks_per_group": s.oce_max_tasks_per_group,
        "max_parallel_tasks": s.oce_max_parallel_tasks,
        "max_active_groups": s.oce_max_active_groups,
    }
    own = {k: v for k, v in (space.limits or {}).items() if k in LIMITS}
    out |= own
    # chats need room beside the tasks, so the limit on runs is above the one on tasks unless it is set
    out["max_running_runs"] = own.get("max_running_runs") or max(
        out["max_parallel_tasks"] + 4, s.max_runs_per_workspace
    )
    return out


def _within(m: dict, installed: dict) -> dict:
    """The model `m` of a namespace on the installation's key: at most the efforts that the installation has for it."""
    efforts = [e for e in m.get("efforts") or [] if e in (installed.get("efforts") or [])]
    if not efforts:  # none named: a run without one would get OpenAI's default, which may be above them
        return installed
    default = m.get("default_effort")
    return {**installed, "efforts": efforts, "default_effort": default if default in efforts else None}


def openai_models(space: Space, fallback: dict) -> dict:
    """The enabled models and the default one. With the installation's key (`fallback`) only its own models and
    efforts."""
    own = space.openai or {}
    models, installed = own.get("models") or [], fallback.get("models") or []
    if not space.openai_secret:
        by_id = {m["id"]: m for m in installed}
        models = [_within(m, by_id[m["id"]]) for m in models if m["id"] in by_id]
    models = models or installed
    ids = [m["id"] for m in models]
    default = own.get("default_model") or fallback.get("default_model")
    return {"models": models, "default_model": default if default in ids else (ids[0] if ids else None)}


def openai_conf(space: Space, fallback: dict) -> dict:
    """The namespace's OpenAI settings in the shape of `secrets.openai_key` (utils/models.py), and its key as
    `namespace`. Without its own key it uses the installation's (`fallback`), and then also its base URL: a namespace
    can never have the installation's key sent to an address of its own."""
    own, conf = space.openai or {}, {"namespace": space.key, **openai_models(space, fallback)}
    if space.openai_secret:
        return {"api_key": crypto.reveal(space.openai_secret), "base_url": own.get("base_url"), **conf}
    return {"api_key": fallback.get("api_key"), "base_url": fallback.get("base_url"), **conf}


def tool_allowed(patterns: list[str] | None, name: str) -> bool:
    """Is the tool in the agent's list? `billing.*`, `billing.create_invoice`, `web_search`, `*`."""
    return any(fnmatch.fnmatchcase(name, p) for p in patterns or [])
