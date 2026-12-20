"""The audit log of the control API (R91): `oce.audit_events`. Writing it never stops what is being recorded."""

import logging
import uuid

from ..db import Session
from ..models import AuditEvent
from .redact import Redactor

log = logging.getLogger("oce.audit")


async def record(space_id: uuid.UUID | str | None, actor: str, action: str, target: str, outcome: str = "ok",
                 detail: dict | None = None) -> None:  # fmt: skip
    clean = Redactor()
    try:
        async with Session() as db:
            db.add(AuditEvent(space_id=uuid.UUID(str(space_id)) if space_id else None, actor=actor[:200],
                              action=action[:80], target=clean.text(target)[:300], outcome=outcome,
                              detail=clean.value(detail or {})))  # fmt: skip
            await db.commit()
    except Exception as e:  # noqa: BLE001
        log.error("audit event %s %s was not stored: %s", action, outcome, type(e).__name__)
