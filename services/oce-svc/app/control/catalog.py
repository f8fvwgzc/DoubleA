"""What agents and tasks use: skills, sandboxes, Codex plugins, service adapters, repositories (docs/OCE-API.md).

Each kind has the same calls: list, get, PUT (create or replace), DELETE. A secret is stored encrypted and never
returned; a PUT without it keeps the stored one, unless the address changed: a secret never moves to a new address.
"""

import fnmatch
import json
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends
from sqlalchemy import or_, select
lazy import yaml

from ..config import settings
from ..db import Session
from ..models import Agent, HarnessProfile, Resource, Skill, Space, Task, TaskGroup
from ..models.control import GROUP_LIVE
from ..runners import sandbox
from ..utils import audit, crypto, egress, spaces
from .auth import In, within
from .errors import conflict, invalid, not_found
from .schemas import Key, PluginIn, RepositoryIn, SandboxIn, ServiceIn, ServiceKey, SkillIn, storable

router = APIRouter(
    prefix="/namespaces/{namespace}", tags=["skills", "sandboxes", "plugins", "services", "repositories"]
)
read, configure = within("read"), within("configure")


# ---- skills ----
def skill_out(space: Space, s: Skill, body: bool = True) -> dict:
    key = spaces.shown(space.id, s.key)
    return {"key": key, "name": s.name, "description": s.description, "version": s.version,
            "scope": "namespace" if key != s.key else "installation", "updated_at": s.updated_at,
            **({"body": s.body} if body else {})}  # fmt: skip


def parse_skill(body: SkillIn) -> tuple[str, str, str]:
    """(name, description, text). A SKILL.md brings the first two in its front matter; the fields win."""
    if body.body:
        return body.name, body.description, body.body
    text = body.skill_md.replace("\r\n", "\n").lstrip("\ufeff")
    head, rest = {}, text
    if text.startswith("---\n"):
        front, sep, rest = text[4:].partition("\n---")
        if not sep:
            raise invalid("skill_md: the front matter has no closing ---")
        try:
            # BaseLoader: every value is a text, and `<<` and aliases are never written out, so a few hundred bytes
            # stay a few hundred bytes
            head = yaml.load(front, yaml.BaseLoader)
        except yaml.YAMLError, RecursionError, ValueError, OverflowError:  # the last two: "\UFFFFFFFF"
            raise invalid("skill_md: the front matter is not valid YAML") from None
        if not isinstance(head, dict):
            raise invalid("skill_md: the front matter must be a list of fields")
        if wrong := [f for f in ("name", "description") if not isinstance(head.get(f, ""), str)]:
            raise invalid(f"skill_md: {wrong[0]} in the front matter must be a text")
        for f in (
            "name",
            "description",
        ):  # YAML has escapes of its own, so the check of the body did not see these
            try:
                storable(head.get(f, ""))
            except ValueError as e:
                raise invalid(f"skill_md: {f} in the front matter: {e}") from None
        rest = rest.partition("\n")[2]
    if not rest.strip():
        raise invalid("skill_md: there is no text after the front matter")
    return (
        body.name or head.get("name", ""),
        body.description or head.get("description", ""),
        rest.strip() + "\n",
    )


@spaces.upsert
async def put_skill(space: Space, key: str, body: SkillIn, actor: str) -> Skill:
    name, description, text = parse_skill(body)
    values = {"name": (name or key)[:200], "description": description[:2000], "body": text}
    async with Session() as db:
        s = await db.get(Skill, spaces.stored(space.id, key), with_for_update=True)
        if s is None:
            s = Skill(key=spaces.stored(space.id, key), version=0)
            db.add(s)
        if any(getattr(s, f) != v for f, v in values.items()):
            s.version = (s.version or 0) + 1
        for f, v in values.items():
            setattr(s, f, v)
        await db.commit()
    await audit.record(space.id, actor, "skill.put", key, detail={"version": s.version})
    return s


@router.get(
    "/skills", summary="List skills: the namespace's own and the installation's shared ones", tags=["skills"]
)
async def list_skills(at: In = Depends(read)) -> dict:
    ending = f"-{at.space.id.hex[-spaces.ENDING:]}"
    async with Session() as db:
        rows = (await db.scalars(select(Skill).order_by(Skill.key))).all()
        installed = await spaces.shared(db, [s.key for s in rows])
    mine = [s for s in rows if s.key.endswith(ending)]
    installed -= {spaces.shown(at.space.id, s.key) for s in mine}  # its own comes first
    shared = [s for s in rows if s.key in installed]
    return {"items": [skill_out(at.space, s, body=False) for s in [*mine, *shared]]}


async def _skill(db, space: Space, key: str, own_only: bool = False) -> Skill:
    s = await db.get(Skill, spaces.stored(space.id, key))
    if s is None and not own_only and await spaces.shared(db, [key]):
        s = await db.get(Skill, key)
    if s is None:
        raise not_found(f"skill '{key}'")
    return s


@router.get("/skills/{skill}", summary="One skill with its text", tags=["skills"])
async def get_skill(skill: str, at: In = Depends(read)) -> dict:
    async with Session() as db:
        return skill_out(at.space, await _skill(db, at.space, skill))


@router.put("/skills/{skill}", summary="Create or replace a skill", tags=["skills"])
async def save_skill(skill: Key, body: SkillIn, at: In = Depends(configure)) -> dict:
    return skill_out(at.space, await put_skill(at.space, skill, body, at.who.name))


@router.delete(
    "/skills/{skill}", status_code=204, summary="Delete a skill and take it off every agent", tags=["skills"]
)
async def delete_skill(skill: str, at: In = Depends(configure)) -> None:
    async with Session() as db:
        s = await _skill(db, at.space, skill, own_only=True)
        for a in (await db.scalars(select(Agent).where(Agent.workspace_id == at.space.id))).all():
            if s.key in (a.skills or []):
                a.skills = [x for x in a.skills if x != s.key]
        await db.delete(s)
        await db.commit()
    await audit.record(at.space.id, at.who.name, "skill.delete", skill)


# ---- sandboxes ----
SHARED_SANDBOX = "code-auto"  # app/seeds.py: what a code task gets when it names none


def sandbox_out(space: Space, h: HarnessProfile) -> dict:
    s, key = settings(), spaces.shown(space.id, h.key)
    return {"key": key, "scope": "namespace" if key != h.key else "installation", "description": h.description,
            "mode": h.sandbox, "network": h.network, "approval": h.approval, "effort": h.reasoning_effort,
            "image": h.image or s.sandbox_image, "cpus": h.cpus or s.sandbox_cpus, "memory": h.memory or s.sandbox_memory,
            "timeout_s": h.timeout_s, "max_tool_calls": h.max_tool_calls, "max_concurrent": h.max_concurrent,
            "updated_at": h.updated_at}  # fmt: skip


def check_image(image: str | None) -> None:
    """Codex gets the OpenAI key in the sandbox, so only images the operator listed may run there."""
    allowed = [
        settings().sandbox_image,
        *[p.strip() for p in settings().sandbox_images.split(",") if p.strip()],
    ]
    if image and not any(fnmatch.fnmatchcase(image, p) for p in allowed):
        raise invalid(f"image '{image}' is not allowed: the operator lists images in SANDBOX_IMAGES")


def check_size(body: SandboxIn) -> None:
    """A namespace cannot give itself more of the cluster than the installation allows."""
    s = settings()
    for field, most in (("cpus", s.sandbox_max_cpus or s.sandbox_cpus), ("memory", s.sandbox_max_memory or s.sandbox_memory)):  # fmt: skip
        asked = getattr(body, field)
        if asked and sandbox.larger(asked, most, field == "memory"):
            raise invalid(f"{field}: at most {most} in this installation", {"field": field, "limit": most})


@spaces.upsert
async def put_sandbox(space: Space, key: str, body: SandboxIn, actor: str) -> HarnessProfile:
    check_image(body.image)
    check_size(body)
    async with Session() as db:
        h = await db.get(HarnessProfile, spaces.stored(space.id, key), with_for_update=True)
        if h is None:
            h = HarnessProfile(key=spaces.stored(space.id, key), runner="codex")
            db.add(h)
        h.description, h.sandbox, h.network, h.approval = (
            body.description,
            body.mode,
            body.network,
            body.approval,
        )
        h.image, h.cpus, h.memory, h.reasoning_effort = body.image, body.cpus, body.memory, body.effort
        h.timeout_s, h.max_tool_calls, h.max_concurrent = (
            body.timeout_s,
            body.max_tool_calls,
            body.max_concurrent,
        )
        h.model, h.output, h.max_output_tokens = "", "text", 8000  # "": the namespace's default model
        await db.commit()
    await audit.record(space.id, actor, "sandbox.put", key, detail=body.model_dump())
    return h


async def sandbox_key(space: Space, key: str | None) -> str:
    """The harness profile of a code task: the namespace's sandbox `key`, or the installation's default."""
    if key in (None, SHARED_SANDBOX):
        return SHARED_SANDBOX
    async with Session() as db:
        if await db.get(HarnessProfile, spaces.stored(space.id, key)) is None:
            raise invalid(f"unknown sandbox '{key}'", {"sandbox": key})
    return spaces.stored(space.id, key)


@router.get("/sandboxes", summary="List sandboxes", tags=["sandboxes"])
async def list_sandboxes(at: In = Depends(read)) -> dict:
    ending = f"%-{at.space.id.hex[-spaces.ENDING:]}"
    q = select(HarnessProfile).where(
        or_(HarnessProfile.key == SHARED_SANDBOX, HarnessProfile.key.like(ending))
    )
    async with Session() as db:
        rows = (await db.scalars(q.order_by(HarnessProfile.key))).all()
    return {"items": [sandbox_out(at.space, h) for h in rows]}


@router.get("/sandboxes/{sandbox}", summary="One sandbox", tags=["sandboxes"])
async def get_sandbox(sandbox: str, at: In = Depends(read)) -> dict:
    async with Session() as db:
        h = await db.get(HarnessProfile, spaces.stored(at.space.id, sandbox))
        if h is None and sandbox == SHARED_SANDBOX:
            h = await db.get(HarnessProfile, SHARED_SANDBOX)
    if h is None:
        raise not_found(f"sandbox '{sandbox}'")
    return sandbox_out(at.space, h)


@router.put("/sandboxes/{sandbox}", summary="Create or replace a sandbox", tags=["sandboxes"])
async def save_sandbox(sandbox: Key, body: SandboxIn, at: In = Depends(configure)) -> dict:
    if sandbox == SHARED_SANDBOX:
        raise conflict(f"'{SHARED_SANDBOX}' is the installation's sandbox: choose another key")
    return sandbox_out(at.space, await put_sandbox(at.space, sandbox, body, at.who.name))


@router.delete("/sandboxes/{sandbox}", status_code=204, summary="Delete a sandbox", tags=["sandboxes"])
async def delete_sandbox(sandbox: str, at: In = Depends(configure)) -> None:
    await _unused(at.space, "sandbox", sandbox)
    async with Session() as db:
        h = await db.get(HarnessProfile, spaces.stored(at.space.id, sandbox))
        if h is None:
            raise not_found(f"sandbox '{sandbox}'")
        await db.delete(h)
        await db.commit()
    await audit.record(at.space.id, at.who.name, "sandbox.delete", sandbox)


async def _unused(space: Space, field: str, key: str) -> None:
    """A task of a group that is still going may need it."""
    q = (select(TaskGroup.id).join(Task, Task.group_id == TaskGroup.id)
         .where(TaskGroup.space_id == space.id, TaskGroup.status.in_(GROUP_LIVE), getattr(Task, field) == key)
         .limit(1))  # fmt: skip
    async with Session() as db:
        if (gid := await db.scalar(q)) is not None:
            raise conflict(
                f"{field} '{key}' is used by a task group that is still going", {"task_group": str(gid)}
            )


# ---- plugins, services, repositories: rows of oce.resources ----
def resource_out(r: Resource) -> dict:
    return {"key": r.key, **r.spec, "secret_set": r.secret is not None, "secret_hint": r.secret_hint,
            "created_at": r.created_at, "updated_at": r.updated_at}  # fmt: skip


@spaces.upsert
async def put_resource(space: Space, kind: str, key: str, spec: dict, secret: str | None,
                       addresses: tuple[str, ...], actor: str) -> Resource:  # fmt: skip
    """`addresses` names the fields of `spec` that the secret is sent to. They are compared with the locked row: another
    call may store a new secret at any moment before that."""
    async with Session() as db:
        r = await db.get(Resource, (space.id, kind, key), with_for_update=True)
        if r is None:
            r = Resource(space_id=space.id, kind=kind, key=key, spec={})
            db.add(r)
        if secret:
            r.secret, r.secret_hint = crypto.seal(secret), crypto.hint(secret)
        elif r.secret and (
            moved := [
                a
                for a in addresses
                if spec[a] and egress.origin(spec[a]) != egress.origin(r.spec.get(a) or "")
            ]
        ):
            raise invalid(f"send the secret again: a stored one is never sent to a new address ({moved[0]})")
        r.spec = spec
        await db.commit()
    detail = {a: spec[a] for a in addresses} | {"new_secret": bool(secret)}
    await audit.record(space.id, actor, f"{kind}.put", key, detail=detail)
    return r


async def put_plugin(space: Space, key: str, body: PluginIn, actor: str) -> Resource:
    await egress.check(body.marketplace)
    spec = {"marketplace": body.marketplace, "ref": body.ref, "plugin": body.plugin}
    return await put_resource(space, "plugin", key, spec, _secret(body.token), ("marketplace",), actor)


async def put_service(space: Space, key: str, body: ServiceIn, actor: str) -> Resource:
    await egress.check(body.base_url)
    if urlsplit(body.base_url).query:
        raise invalid("base_url must not have a ?query")
    secret = _secret(body.secret)
    old = await spaces.resource(space.id, "service", key)
    if body.auth.type != "none" and not secret and not (old and old.secret):
        raise invalid("this auth type needs the field secret")
    spec = json.loads(body.model_dump_json(exclude={"secret"})) | {"base_url": body.base_url.rstrip("/")}
    return await put_resource(space, "service", key, spec, secret, ("base_url",), actor)


def repo_spec(body: RepositoryIn) -> dict:
    """`https://host/owner/name(.git)` → what the code runner needs."""
    egress.parse(body.url)
    u = urlsplit(body.url)
    path = u.path.strip("/").removesuffix(".git")
    if u.query or path.count("/") < 1 or not all(p and p not in (".", "..") for p in path.split("/")):
        raise invalid("url must look like https://github.com/owner/name")
    host = u.hostname + (f":{u.port}" if u.port else "")
    api = (
        body.api_url.rstrip("/")
        if body.api_url
        else ("https://api.github.com" if host == "github.com" else None)
    )
    if body.pull_requests and body.token and not api:
        raise invalid(
            "pull requests need api_url (GitHub Enterprise), or send pull_requests=false to push branches only"
        )
    return {"url": f"{u.scheme}://{host}/{path}.git", "host": host, "repo": path, "api_url": api,
            "default_branch": body.default_branch, "pull_requests": body.pull_requests}  # fmt: skip


async def put_repository(space: Space, key: str, body: RepositoryIn, actor: str) -> Resource:
    spec = repo_spec(body)
    await egress.check(spec["url"])
    if spec["api_url"]:
        await egress.check(spec["api_url"])
    return await put_resource(space, "repository", key, spec, _secret(body.token), ("url", "api_url"), actor)


def _secret(value) -> str | None:
    return value.get_secret_value() if value else None


async def _get(space: Space, kind: str, key: str) -> Resource:
    r = await spaces.resource(space.id, kind, key)
    if r is None:
        raise not_found(f"{kind} '{key}'")
    return r


async def _delete(at: In, kind: str, key: str) -> None:
    r = await _get(at.space, kind, key)
    if kind == "repository":
        await _unused(at.space, "repository", key)
    else:  # an agent that names it would fail at its next run
        async with Session() as db:
            rows = (
                await db.scalars(
                    select(Agent).where(Agent.workspace_id == at.space.id, Agent.status == "active")
                )
            ).all()
        used = [
            a
            for a in rows
            if key in (a.plugins if kind == "plugin" else [t.partition(".")[0] for t in a.tools])
        ]
        if used:
            names = [spaces.shown(at.space.id, a.key) for a in used]
            raise conflict(f"{kind} '{key}' is used by: {', '.join(names)}", {"agents": names})
    async with Session() as db:
        await db.delete(r)
        await db.commit()
    await audit.record(at.space.id, at.who.name, f"{kind}.delete", key)


async def _list(space: Space, kind: str) -> dict:
    return {"items": [resource_out(r) for r in await spaces.resources(space.id, kind)]}


@router.get("/plugins", summary="List Codex plugins", tags=["plugins"])
async def list_plugins(at: In = Depends(read)) -> dict:
    return await _list(at.space, "plugin")


@router.get("/plugins/{plugin}", summary="One Codex plugin", tags=["plugins"])
async def get_plugin(plugin: str, at: In = Depends(read)) -> dict:
    return resource_out(await _get(at.space, "plugin", plugin))


@router.put("/plugins/{plugin}", summary="Add or replace a Codex plugin", tags=["plugins"])
async def save_plugin(plugin: Key, body: PluginIn, at: In = Depends(configure)) -> dict:
    return resource_out(await put_plugin(at.space, plugin, body, at.who.name))


@router.delete("/plugins/{plugin}", status_code=204, summary="Remove a Codex plugin", tags=["plugins"])
async def delete_plugin(plugin: str, at: In = Depends(configure)) -> None:
    await _delete(at, "plugin", plugin)


@router.get("/services", summary="List service adapters", tags=["services"])
async def list_services(at: In = Depends(read)) -> dict:
    return await _list(at.space, "service")


@router.get("/services/{service}", summary="One service adapter", tags=["services"])
async def get_service(service: str, at: In = Depends(read)) -> dict:
    return resource_out(await _get(at.space, "service", service))


@router.put(
    "/services/{service}", summary="Connect a service: its calls become tools of agents", tags=["services"]
)
async def save_service(service: ServiceKey, body: ServiceIn, at: In = Depends(configure)) -> dict:
    return resource_out(await put_service(at.space, service, body, at.who.name))


@router.delete("/services/{service}", status_code=204, summary="Disconnect a service", tags=["services"])
async def delete_service(service: str, at: In = Depends(configure)) -> None:
    await _delete(at, "service", service)


@router.get("/repositories", summary="List repositories", tags=["repositories"])
async def list_repositories(at: In = Depends(read)) -> dict:
    return await _list(at.space, "repository")


@router.get("/repositories/{repository}", summary="One repository", tags=["repositories"])
async def get_repository(repository: str, at: In = Depends(read)) -> dict:
    return resource_out(await _get(at.space, "repository", repository))


@router.put(
    "/repositories/{repository}", summary="Add or replace a repository for code tasks", tags=["repositories"]
)
async def save_repository(repository: Key, body: RepositoryIn, at: In = Depends(configure)) -> dict:
    return resource_out(await put_repository(at.space, repository, body, at.who.name))


@router.delete(
    "/repositories/{repository}", status_code=204, summary="Remove a repository", tags=["repositories"]
)
async def delete_repository(repository: str, at: In = Depends(configure)) -> None:
    await _delete(at, "repository", repository)
