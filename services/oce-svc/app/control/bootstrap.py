"""The bootstrap file (R91, docs/OCE-API.md#bootstrap): what must exist after a deployment, so that nobody has to set
up anything by hand. OCE_BOOTSTRAP_FILE names a YAML file, in Kubernetes a ConfigMap:

    version: 1
    clients:    [{name, key: ${SHOP_API_KEY}, scopes, namespaces}]
    namespaces: [{key, name, labels, limits, openai, authz, repositories, services, plugins, skills, sandboxes, channels,
                 agents, schedules}]

The fields are those of the API. `${NAME}` is an environment variable, so secrets stay in a Secret. Each item is
applied when it is new or has changed; what people change later through the API stays until the file changes that item.
Items that are not in the file are never deleted. An item that fails is reported (`GET /v1/bootstrap`) and tried again.
"""

import asyncio
import hmac
import json
import logging
import os
import re
from hashlib import sha256
from pathlib import Path
from typing import Any

from sqlalchemy import select
lazy import yaml

from ..config import settings
from ..db import Session
from ..models import BootstrapItem, Space
from ..utils import occ, spaces
from ..utils.redact import Redactor
from ..utils.redis import k, redis
from . import agents, catalog, channels, clients, namespaces, schedules, schemas, schemas_proactive
from .errors import convert

log = logging.getLogger("oce.bootstrap")
ACTOR = "bootstrap"
ENV = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}")
RETRY_S = (5, 15, 30, 60, 120, 300)
KINDS = {  # in this order: an agent names skills, plugins and services, a schedule names agents and channels
    "repositories": (schemas.RepositoryIn, catalog.put_repository),
    "services": (schemas.ServiceIn, catalog.put_service),
    "plugins": (schemas.PluginIn, catalog.put_plugin),
    "skills": (schemas.SkillIn, catalog.put_skill),
    "sandboxes": (schemas.SandboxIn, catalog.put_sandbox),
    "channels": (schemas_proactive.ChannelIn, channels.put),
    "agents": (schemas.AgentIn, agents.put),
    "schedules": (schemas_proactive.ScheduleIn, schedules.put),
}
STATE: dict[str, Any] = {"file": None, "state": "off", "errors": {}}


class BadFile(ValueError):
    pass


def fill(value: Any) -> Any:
    """Put the environment in. A variable that is not set is an error: an empty key must never be stored."""
    if isinstance(value, str):

        def env(m: re.Match) -> str:
            if not (found := os.environ.get(m.group(1), "")):
                raise BadFile(f"the environment variable {m.group(1)} is not set")
            return found

        return ENV.sub(env, value)
    if isinstance(value, dict):
        return {key: fill(v) for key, v in value.items()}
    if isinstance(value, list):
        return [fill(v) for v in value]
    return value


def fingerprint(item: Any) -> str:
    """Keyed, so that the stored value says nothing about a secret in the item."""
    text = json.dumps(item, sort_keys=True, default=str)
    return hmac.new(settings().oce_secrets_key.encode(), text.encode(), sha256).hexdigest()


def read(path: str) -> dict:
    try:
        doc = yaml.safe_load(Path(path).read_text())
    except OSError as e:
        raise BadFile(f"cannot read {path}: {e.strerror}") from None
    except yaml.YAMLError as e:
        raise BadFile(f"{path} is not valid YAML: {str(e)[:300]}") from None
    if not isinstance(doc, dict) or doc.get("version") != 1:
        raise BadFile(f"{path} must start with version: 1")
    if extra := set(doc) - {"version", "clients", "namespaces"}:
        raise BadFile(f"{path}: unknown fields: {', '.join(sorted(map(str, extra)))}")
    return doc


class Pass:
    """One run over the file."""

    def __init__(self, force: bool):
        self.force = force
        self.done: dict[str, str] = {}
        self.errors: dict[str, str] = {}
        self.applied = 0
        self.touched: dict[str, Space] = {}

    async def item(self, path: str, raw: Any, put) -> Any:
        """Apply one item if it changed. Its error is kept, the others go on."""
        try:
            value = fill(raw)
            mark = fingerprint(value)
            if not self.force and self.done.get(path) == mark:
                return None
            out = await put(value)
            async with Session() as db:
                await db.merge(BootstrapItem(path=path, hash=mark))
                await db.commit()
            self.applied += 1
            log.info("bootstrap: %s applied", path)
            return out
        except BadFile as e:
            self.errors[path] = str(e)
        except Exception as e:  # noqa: BLE001
            self.errors[path] = Redactor().text(convert(e).message)[:500]
        log.warning("bootstrap: %s: %s", path, self.errors[path])
        return None

    async def run(self, doc: dict) -> None:
        async with Session() as db:
            self.done = {b.path: b.hash for b in (await db.scalars(select(BootstrapItem))).all()}
        for c in _items(doc, "clients", self.errors, "name"):
            await self.item(f"clients/{c['name']}", c, _client)
        for n in _items(doc, "namespaces", self.errors, "key"):
            await self.namespace(n)

    async def namespace(self, n: dict) -> None:
        key = str(n["key"])
        path = f"namespaces/{key}"
        head = {f: n[f] for f in ("key", "name", "labels", "limits") if f in n}
        if extra := set(n) - {"key", "name", "labels", "limits", "openai", "authz", *KINDS}:
            self.errors[path] = f"unknown fields: {', '.join(sorted(map(str, extra)))}"
            return
        missing = await spaces.find(key) is None
        if missing:
            self.done.pop(path, None)  # it was deleted through the API: the file wants it
            self.done = {p: h for p, h in self.done.items() if not p.startswith(path + "/")}
        await self.item(path, head, _namespace)
        space = await spaces.find(key)
        if space is None or space.status != "active":
            self.errors.setdefault(path, "the namespace is being deleted")
            return
        before = self.applied
        for part, put in (("openai", _openai), ("authz", _authz)):
            if n.get(part) is not None:
                await self.item(f"{path}/{part}", n[part], lambda v, put=put, s=space: put(s, v))
        for kind, (model, put) in KINDS.items():
            for x in _items(n, kind, self.errors, "key", path + "/"):
                await self.item(
                    f"{path}/{kind}/{x['key']}", x, lambda v, m=model, put=put, s=space: _part(s, v, m, put)
                )
        if missing or self.applied != before:
            self.touched[key] = space


def _items(doc: dict, name: str, errors: dict, must: str, at: str = "") -> list[dict]:
    found = doc.get(name) or []
    if not isinstance(found, list) or not all(isinstance(x, dict) and x.get(must) for x in found):
        errors[at + name] = f"must be a list of items that each have '{must}'"
        return []
    return found


async def _client(v: dict) -> None:
    key = str(v.pop("key", "")).strip()
    await clients.put(schemas.ClientIn.model_validate(v), key, ACTOR)


async def _namespace(v: dict) -> None:
    body = schemas.NamespaceIn.model_validate(v)
    space = await spaces.find(body.key)
    if space is None:
        await namespaces.create(body, ACTOR)
        return
    await namespaces.save(space.id, name=body.name or body.key, labels=body.labels,
                          limits=namespaces.limit_values(body.limits) if body.limits else {})  # fmt: skip


async def _openai(space: Space, v: dict) -> None:
    await namespaces.set_openai(await spaces.get(space.id), schemas.OpenAIIn.model_validate(v), ACTOR)


async def _authz(space: Space, v: dict) -> None:
    # the file says all there is: at another host a stored token that it does not name is not needed any more
    body = schemas.AuthzIn.model_validate({"token": None} | v)
    await namespaces.set_authz(await spaces.get(space.id), body, ACTOR)


async def _part(space: Space, v: dict, model, put) -> None:
    key = schemas.KEY.validate_python(v.pop("key"))
    if model is schemas.ServiceIn:
        schemas.SERVICE_KEY.validate_python(key)
    # the row as it is now: the OpenAI settings may have changed a moment ago
    await put(await spaces.get(space.id), key, model.model_validate(v), ACTOR)


async def apply(force: bool = False) -> bool:
    """Go over the file once. True: nothing is left to do."""
    path = settings().oce_bootstrap_file
    if not path:
        STATE.update(file=None, state="off", errors={})
        return True
    STATE.update(file=path, state="running")
    p = Pass(force)
    lock = redis().lock(k("bootstrap"), timeout=600, blocking_timeout=600)  # one instance at a time
    try:
        async with lock:
            await p.run(read(path))
    except BadFile as e:
        p.errors["file"] = str(e)
    except Exception as e:  # noqa: BLE001  (Redis or Postgres is not there yet)
        p.errors["file"] = f"{type(e).__name__}: {Redactor().text(str(e))[:300]}"
    # one sync for all agents of a namespace; the reconcile loop does it when this fails
    for space in p.touched.values():
        if occ.client().configured:
            await namespaces.sync(space.id)
    STATE.update(state="failed" if p.errors else "ready", errors=p.errors)
    log.info("bootstrap: %d items applied, %d errors", p.applied, len(p.errors))
    return not p.errors


async def loop() -> None:
    """At start, and again while something is missing (a service that is not up yet)."""
    for pause in (*RETRY_S, *([RETRY_S[-1]] * 1_000_000)):
        if await apply():
            return
        await asyncio.sleep(pause)


async def summary(full: bool = False) -> dict:
    out = {"state": STATE["state"], "errors": len(STATE["errors"])}
    if not full:
        return out
    async with Session() as db:
        rows = (await db.scalars(select(BootstrapItem).order_by(BootstrapItem.path))).all()
    return {"file": STATE["file"], "state": STATE["state"], "errors": STATE["errors"],
            "applied": [{"item": r.path, "at": r.applied_at} for r in rows]}  # fmt: skip
