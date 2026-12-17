"""Organization settings (R58, R59): workspace_admin only (Cedar `settings.manage`).

OpenAI (agentic, 403 when NON_AGENTIC=TRUE): base URL + key, checked by listing models; the admin enables recent
models, their reasoning efforts and a default model. oce-svc routes agents to those models only. The GitHub App
lets context-svc snapshot repositories. Secrets are encrypted at rest and never returned: only hints.
"""

import json
import logging
import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession
lazy from cryptography.hazmat.primitives.serialization import load_pem_private_key

from .. import events
from ..config import settings as app_config
from ..db import get_db
from ..middleware import authz
from ..middleware.principal import Principal, current
from ..models import SecretKind, Workspace, WorkspaceSecret
from ..schemas import (
    GitHubAppIn,
    OpenAIKeyIn,
    OpenAIModelsIn,
    OpenAIOut,
    SecretState,
    SettingsOut,
    WorkspaceOut,
)
from ..utils import clients, secrets
from ..utils import openai_models as oai
from ..utils.flags import agentic_enabled

log = logging.getLogger("work.settings")
router = APIRouter(prefix="/api/v1/workspaces", tags=["settings"])


async def _admin(db: AsyncSession, p: Principal, ws_id: uuid.UUID) -> None:
    await authz.check(db, p, "settings.manage", authz.workspace(ws_id))


async def _rows(db: AsyncSession, ws_id: uuid.UUID) -> dict[SecretKind, WorkspaceSecret]:
    rows = await db.scalars(select(WorkspaceSecret).where(WorkspaceSecret.workspace_id == ws_id))
    return {r.kind: r for r in rows}


def _state(row: WorkspaceSecret | None) -> SecretState:
    return SecretState(
        set=row is not None, hint=row.hint if row else None, updated_at=row.updated_at if row else None
    )


async def _out(db: AsyncSession, ws_id: uuid.UUID) -> SettingsOut:
    rows = await _rows(db, ws_id)
    gh = rows.get(SecretKind.github_app)
    meta = {}
    if gh:
        d = json.loads(secrets.open_(gh.ciphertext))
        meta = {"github_app_id": d.get("app_id"), "github_installation_id": d.get("installation_id")}
    oa = rows.get(SecretKind.openai_api_key)
    return SettingsOut(openai_api_key=_state(oa), openai=_openai_out(oa), github_app=_state(gh), **meta)


def _openai_out(row: WorkspaceSecret | None) -> OpenAIOut | None:
    if row is None or app_config().non_agentic:
        return None
    d = oai.load(secrets.open_(row.ciphertext))
    return OpenAIOut(**{k: d[k] for k in ("base_url", "catalog", "models", "default_model", "fetched_at")},
                     recent_days=oai.RECENT_DAYS)  # fmt: skip


async def _openai(db: AsyncSession, ws_id: uuid.UUID) -> dict:
    row = (await _rows(db, ws_id)).get(SecretKind.openai_api_key)
    return oai.load(secrets.open_(row.ciphertext)) if row else {}


async def _fetch(d: dict) -> dict:
    """List the models with the key: proves the key works. 422 with the reason when it does not."""
    try:
        catalog = await oai.list_models(d["base_url"], d["api_key"])
    except oai.OpenAIError as e:
        raise HTTPException(422, f"OpenAI check failed: {e}") from e
    return oai.keep_valid({**d, "catalog": catalog, "fetched_at": datetime.now(UTC).isoformat()})


async def _save(
    db: AsyncSession, p: Principal, ws_id: uuid.UUID, kind: SecretKind, value, hint: str, **changes
) -> None:
    try:
        sealed = secrets.seal(value)
    except secrets.SecretsUnavailable as e:
        raise HTTPException(503, str(e)) from e
    row = (await _rows(db, ws_id)).get(kind)
    if row:
        row.ciphertext, row.hint, row.updated_by = sealed, hint, p.user_id
    else:
        db.add(
            WorkspaceSecret(workspace_id=ws_id, kind=kind, ciphertext=sealed, hint=hint, updated_by=p.user_id)
        )
    await _audit(db, p, ws_id, {"settings": kind.value, "set": True, **changes})


async def _audit(db: AsyncSession, p: Principal, ws_id: uuid.UUID, changes: dict) -> None:
    """Activity row and event without the secret: who changed which setting, when."""
    ws = await db.get(Workspace, ws_id)
    await events.commit(db, p, ws_id=ws_id, entity="workspace", entity_id=ws_id, action="updated",
                        changes=changes, data=WorkspaceOut.model_validate(ws))  # fmt: skip
    if changes.get("settings") == SecretKind.openai_api_key.value:
        await _settings_changed(ws_id)


async def _settings_changed(ws_id: uuid.UUID) -> None:
    """Tell oce-svc the OpenAI settings changed (`models.sync`): every oce-svc process reads them again, and it
    pushes the key and the enabled models to OpenClaw Enterprise (R88; deploys go on in the background).
    Best effort after the commit: if this call fails, oce-svc's 60 s settings cache and its reconcile loop pick the
    change up."""
    if app_config().non_agentic:
        return
    try:
        await clients.oce(timeout=15).call("models.sync", {"workspace_id": str(ws_id)})
    except Exception as e:  # noqa: BLE001  (never fails the save; no details, they could hold the URL)
        log.warning("models.sync for %s failed: %s", ws_id, type(e).__name__)


@router.get("/{ws_id}/settings")
async def get_settings(
    ws_id: uuid.UUID, p: Principal = Depends(current), db: AsyncSession = Depends(get_db)
) -> SettingsOut:
    await _admin(db, p, ws_id)
    return await _out(db, ws_id)


@router.put("/{ws_id}/settings/openai", dependencies=[Depends(agentic_enabled)])
async def set_openai(
    ws_id: uuid.UUID, body: OpenAIKeyIn, p: Principal = Depends(current), db: AsyncSession = Depends(get_db)
) -> SettingsOut:
    """Base URL + key (key optional when only the URL changes). Saved only if listing models works."""
    await _admin(db, p, ws_id)
    d = await _openai(db, ws_id)
    key = (body.api_key or "").strip() or d.get("api_key")
    if not key:
        raise HTTPException(422, "an API key is required")
    try:
        base = oai.check_base_url(body.base_url)
    except oai.OpenAIError as e:
        raise HTTPException(422, str(e)) from e
    # another key or server may take other efforts: what was checked before is forgotten
    d = await _fetch(oai.normal({**d, "api_key": key, "base_url": base, "efforts_ok": {}}))
    await _save(db, p, ws_id, SecretKind.openai_api_key, d, secrets.hint(key), base_url=base)
    return await _out(db, ws_id)


@router.post("/{ws_id}/settings/openai/refresh", dependencies=[Depends(agentic_enabled)])
async def refresh_openai_models(
    ws_id: uuid.UUID, p: Principal = Depends(current), db: AsyncSession = Depends(get_db)
) -> SettingsOut:
    """List the models again (new releases); enabled models that disappeared are dropped."""
    await _admin(db, p, ws_id)
    d = await _openai(db, ws_id)
    if not d:
        raise HTTPException(404, "OpenAI is not configured")
    d = await _fetch(d)
    await _save(db, p, ws_id, SecretKind.openai_api_key, d, secrets.hint(d["api_key"]), refreshed=True)
    return await _out(db, ws_id)


@router.put("/{ws_id}/settings/openai/models", dependencies=[Depends(agentic_enabled)])
async def set_openai_models(
    ws_id: uuid.UUID,
    body: OpenAIModelsIn,
    p: Principal = Depends(current),
    db: AsyncSession = Depends(get_db),
) -> SettingsOut:
    """Enabled models, their reasoning efforts and the default model: the only ones agents may use (R59)."""
    await _admin(db, p, ws_id)
    d = await _openai(db, ws_id)
    if not d:
        raise HTTPException(404, "OpenAI is not configured")
    try:
        d = oai.choose(d, [m.model_dump() for m in body.models], body.default_model)
        d = await oai.check_efforts(
            d
        )  # an effort the model does not take is refused here, not at the first run
    except oai.OpenAIError as e:
        raise HTTPException(422, str(e)) from e
    await _save(db, p, ws_id, SecretKind.openai_api_key, d, secrets.hint(d["api_key"]),
                models=[m["id"] for m in d["models"]], default_model=d["default_model"])  # fmt: skip
    return await _out(db, ws_id)


@router.put("/{ws_id}/settings/github-app")
async def set_github_app(
    ws_id: uuid.UUID, body: GitHubAppIn, p: Principal = Depends(current), db: AsyncSession = Depends(get_db)
) -> SettingsOut:
    await _admin(db, p, ws_id)
    pem = body.private_key.strip() + "\n"
    try:
        load_pem_private_key(pem.encode(), password=None)
    except (ValueError, TypeError) as e:
        raise HTTPException(422, "private_key is not a PEM private key") from e
    value = {"app_id": body.app_id, "private_key": pem, "installation_id": body.installation_id}
    await _save(db, p, ws_id, SecretKind.github_app, value, f"app {body.app_id}")
    return await _out(db, ws_id)


@router.delete("/{ws_id}/settings/{kind}", status_code=204)
async def clear_setting(
    ws_id: uuid.UUID, kind: SecretKind, p: Principal = Depends(current), db: AsyncSession = Depends(get_db)
) -> None:
    await _admin(db, p, ws_id)
    await db.execute(
        delete(WorkspaceSecret).where(WorkspaceSecret.workspace_id == ws_id, WorkspaceSecret.kind == kind)
    )
    await _audit(db, p, ws_id, {"settings": kind.value, "set": False})
