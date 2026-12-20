"""API clients: which services may call `/v1` (docs/OCE-API.md#clients). Admin only."""

import uuid

from fastapi import APIRouter, Depends
from sqlalchemy import select

from ..db import Session
from ..models import ApiClient
from ..utils import audit
from ..utils.crypto import digest
from .auth import MIN_KEY, Caller, need, new_key
from .errors import conflict, invalid, not_found
from .schemas import ClientIn

router = APIRouter(prefix="/clients", tags=["clients"])
admin = need("admin")


def out(c: ApiClient) -> dict:
    return {"id": str(c.id), "name": c.name, "key_hint": c.key_hint, "scopes": c.scopes,
            "namespaces": c.namespaces, "status": c.status, "created_at": c.created_at}  # fmt: skip


async def put(body: ClientIn, key: str, actor: str, new: bool = False) -> dict:
    """Create the client, or give the one with this name these rights and this key (the bootstrap file). `new`: never
    the second, it would end the key that somebody else has just got."""
    if len(key) < MIN_KEY:
        raise invalid(f"the key of client '{body.name}' is shorter than {MIN_KEY} characters")
    async with Session() as db:
        c = await db.scalar(select(ApiClient).where(ApiClient.name == body.name).with_for_update())
        if c is not None and new:
            raise conflict(f"client '{body.name}' exists: rotate its key, or choose another name")
        if await db.scalar(
            select(ApiClient).where(ApiClient.key_hash == digest(key), ApiClient.name != body.name)
        ):
            raise conflict(f"client '{body.name}': another client already has this key")
        if c is None:
            c = ApiClient(name=body.name)
            db.add(c)
        c.key_hash, c.key_hint, c.status = digest(key), f"…{key[-4:]}", "active"
        c.scopes, c.namespaces = sorted(set(body.scopes)), body.namespaces
        await db.commit()
    await audit.record(
        None, actor, "client.put", body.name, detail={"scopes": c.scopes, "namespaces": c.namespaces}
    )
    return out(c)


@router.get("", summary="List API clients")
async def list_clients(_: Caller = Depends(admin)) -> dict:
    async with Session() as db:
        rows = (await db.scalars(select(ApiClient).order_by(ApiClient.name))).all()
    return {"items": [out(c) for c in rows]}


@router.post("", status_code=201, summary="Create an API client; its key is shown once")
async def create_client(body: ClientIn, who: Caller = Depends(admin)) -> dict:
    key = new_key()
    return {**await put(body, key, who.name, new=True), "key": key}


async def _get(db, client_id: uuid.UUID) -> ApiClient:
    c = await db.get(ApiClient, client_id, with_for_update=True)
    if c is None:
        raise not_found("client")
    return c


@router.post("/{client_id}/rotate", summary="Give a client a new key; the old one stops working at once")
async def rotate_client(client_id: uuid.UUID, who: Caller = Depends(admin)) -> dict:
    key = new_key()
    async with Session() as db:
        c = await _get(db, client_id)
        c.key_hash, c.key_hint, c.status = digest(key), f"…{key[-4:]}", "active"
        await db.commit()
    await audit.record(None, who.name, "client.rotate", c.name)
    return {**out(c), "key": key}


@router.delete("/{client_id}", status_code=204, summary="Delete an API client; its key stops working at once")
async def delete_client(client_id: uuid.UUID, who: Caller = Depends(admin)) -> None:
    async with Session() as db:
        c = await _get(db, client_id)
        await db.delete(c)
        await db.commit()
    await audit.record(None, who.name, "client.delete", c.name)
