"""The models people may pick in an agent chat (R82, R59), and the workspace's OpenAI connection for voice.

The admin enables models and their reasoning efforts in Organization settings (settings.py, `settings.manage`).
Everyone who chats (`agent.use`) reads that choice here, without anything secret. A workspace without OpenAI settings
falls back to the `.env` values (OPENAI_API_KEY, OPENAI_BASE_URL, OPENAI_MODELS), the same rule as oce-svc's model
router. The key never leaves the server.
"""

import uuid

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from ..config import settings
from ..db import get_db
from ..middleware.principal import Principal, current
from ..schemas import AgentModelsOut, ModelChoice
from ..utils import openai_models as oai
from ..utils.errors import invalid
from ..utils.flags import agentic_enabled
from ..utils.secrets import SecretsUnavailable
from . import agents
lazy from .settings import _openai

router = APIRouter(prefix="/api/v1/agentic", tags=["agent-chats"], dependencies=[Depends(agentic_enabled)])
NOT_CONFIGURED = "OpenAI is not configured: configure OpenAI in Organization settings"


def env_conf() -> dict:
    """The `.env` fallback in the stored shape. OPENAI_MODELS: `id[:effort|effort…],…` (as oce-svc reads it)."""
    s = settings()
    models = []
    for item in [x.strip() for x in s.openai_models.split(",") if x.strip()]:
        mid, _, eff = item.partition(":")
        efforts = [e for e in eff.split("|") if e in oai.EFFORTS] if eff else ["low", "medium", "high"]
        models.append(
            {"id": mid, "efforts": efforts, "default_effort": "medium" if "medium" in efforts else None}
        )
    return {"api_key": s.openai_api_key.get_secret_value() or None,
            "base_url": (s.openai_base_url or oai.DEFAULT_BASE_URL).rstrip("/"), "models": models,
            "default_model": models[0]["id"] if models else None, "source": "env"}  # fmt: skip


async def openai_conf(db: AsyncSession, ws_id: uuid.UUID) -> dict:
    """{api_key, base_url, models, default_model, source}. `api_key` None: OpenAI is not set up anywhere."""
    try:
        d = await _openai(db, ws_id)
    except SecretsUnavailable as e:
        raise HTTPException(503, str(e)) from e
    if d.get("api_key"):
        return {**d, "base_url": d["base_url"].rstrip("/"), "source": "workspace"}
    return env_conf()


def require_key(conf: dict) -> str:
    if not conf.get("api_key"):
        raise HTTPException(400, NOT_CONFIGURED)
    return conf["api_key"]


def check_model(conf: dict, model: str | None, effort: str | None) -> None:
    """422 unless the model (and effort) are among the ones the admin enabled. Nothing asked: nothing to check
    (oce-svc then uses the default model)."""
    if model is None and effort is None:
        return
    enabled = {m["id"]: m for m in conf.get("models") or []}
    if not enabled:
        raise invalid(
            "no model is enabled: a workspace admin enables models in Organization settings → OpenAI"
        )
    mid = model or conf.get("default_model") or next(iter(enabled))
    if mid not in enabled:
        raise invalid(f"model '{mid}' is not enabled in this workspace")
    if effort is not None and effort not in (enabled[mid].get("efforts") or []):
        raise invalid(f"model '{mid}' does not offer the reasoning effort '{effort}'")


@router.get("/models")
async def list_chat_models(
    p: Principal = Depends(current), db: AsyncSession = Depends(get_db)
) -> AgentModelsOut:
    """The enabled models with their reasoning efforts and the default model: the composer's model picker."""
    ws = await agents.in_workspace(db, p, "agent.use")
    conf = await openai_conf(db, ws)
    if not conf.get("api_key"):
        return AgentModelsOut(models=[], default_model=None)
    return AgentModelsOut(models=[ModelChoice.model_validate(m) for m in conf.get("models") or []],
                          default_model=conf.get("default_model"))  # fmt: skip
