"""What oce-svc made in OpenClaw Enterprise (R90, docs/oce.md): one Namespace per workspace and one Agent per
active DoubleA agent of that workspace. Keys are never stored: `key_fp` only tells that the key changed.

`ws_key` is the workspace uuid (utils/occ_resources.py). `agent_key` is the DoubleA agent key, which is also the
Agent's name in OCE.
"""

import uuid
from datetime import datetime

from sqlalchemy import DateTime, Text, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from ..db import Base

STATES = ("stopped", "deploying", "running", "failed")


class OccNamespace(Base):
    """The workspace's Namespace `dw-<ws hex>` and its Credential Source (the OpenAI key, held by OCC)."""

    __tablename__ = "occ_namespaces"
    ws_key: Mapped[str] = mapped_column(Text, primary_key=True)
    namespace_id: Mapped[str] = mapped_column(Text)
    credential_source_id: Mapped[str | None] = mapped_column(Text)
    key_fp: Mapped[str | None] = mapped_column(Text)  # sha256(key|base_url)[:16] of the key in the Source
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class OccAgent(Base):
    """One DoubleA agent in OCE: its Configuration, its Agent and what runs there now (state, revision, last
    error). `model` and `effort` are what the Configuration holds."""

    __tablename__ = "occ_agents"
    __table_args__ = (UniqueConstraint("ws_key", "agent_key"),)
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid7)
    ws_key: Mapped[str] = mapped_column(Text, index=True)
    agent_key: Mapped[str] = mapped_column(Text)  # = oce.agents.key = the Agent's name in OCE
    model: Mapped[str] = mapped_column(Text)
    effort: Mapped[str] = mapped_column(Text, default="")  # '' = the model has no reasoning setting
    configuration_id: Mapped[str] = mapped_column(Text)
    conf_fp: Mapped[str] = mapped_column(Text)  # sha256 of the Configuration values
    agent_id: Mapped[str | None] = mapped_column(Text, unique=True)
    deployed_revision_id: Mapped[str | None] = mapped_column(Text)
    deployed_fp: Mapped[str | None] = mapped_column(Text)  # conf_fp + key_fp of the last deploy
    state: Mapped[str] = mapped_column(Text, default="stopped")  # STATES
    error: Mapped[dict | None] = mapped_column(JSONB)  # {code, message, detail} of the last failed deploy
    # when the last deploy was asked for, or when it failed
    deploy_requested_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
