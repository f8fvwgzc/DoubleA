"""What `/v1` takes for channels and schedules (R92, docs/OCE-API.md#proactive). Closed bodies, as in schemas.py."""

from datetime import UTC, datetime
from typing import Annotated, Any, Literal

from pydantic import AwareDatetime, Field, StringConstraints, model_validator

from ..utils import cron
from .schemas import In, Key, Secret, Url

Event = Literal["approval.needed", "task.review_needed", "task.finished", "group.finished", "run.finished"]


class ChannelIn(In):
    """Where messages go. slack: a bot token with `to`, or an incoming webhook. google_chat: a space's webhook. webhook:
    your own service at `url`; each call is signed with the secret."""

    kind: Literal["slack", "google_chat", "webhook"]
    description: str = Field(default="", max_length=2000)
    secret: Secret = Field(default=None, description="slack: xoxb-… or https://hooks.slack.com/…; google_chat: the "
                           "webhook URL; webhook: the signing secret. Not sent: kept")  # fmt: skip
    to: str | None = Field(default=None, pattern=r"^[A-Za-z0-9_#.-]{1,100}$",
                           description="slack with a bot token: channel id C…, or a member id U… for a direct message")  # fmt: skip
    url: Url | None = Field(default=None, description="webhook: the POST target")
    events: list[Event] = Field(default=[], max_length=20, description="what this channel is told by itself")
    link: Annotated[str, StringConstraints(max_length=500, pattern=r"^https?://[^\s<>|]+$")] | None = Field(
        default=None, description="your page about it, e.g. https://app.example.com/issues/{metadata.issue}"
    )

    @model_validator(mode="after")
    def _fits(self):
        if (self.kind == "webhook") != (self.url is not None):
            raise ValueError("url belongs to kind 'webhook', which needs it")
        if self.to and self.kind != "slack":
            raise ValueError("to is only for kind 'slack'")
        if self.secret and self.kind != "webhook":
            self._address(self.secret.get_secret_value())
        return self

    def _address(self, secret: str) -> None:
        if self.kind == "google_chat" and not secret.startswith(("https://", "http://")):
            raise ValueError(
                "google_chat: secret is the webhook URL of the space, https://chat.googleapis.com/…"
            )
        if self.kind == "slack" and "://" not in secret and not (secret.startswith("xoxb-") and self.to):
            raise ValueError(
                "slack: secret is a bot token xoxb-… (then `to` is needed) or an incoming webhook URL"
            )


class ScheduleIn(In):
    """A question that an agent is asked by itself. Exactly one of cron, every_s and at."""

    agent: Key
    message: str = Field(min_length=1, max_length=50_000, description="what the agent does each time")
    cron: str | None = Field(
        default=None, max_length=200, description="minute hour day month weekday: 0 9 * * mon-fri"
    )
    timezone: str = Field(default="UTC", max_length=60, description="for cron, e.g. Europe/Berlin")
    every_s: int | None = Field(default=None, ge=60, le=31_536_000)
    at: AwareDatetime | None = Field(
        default=None, description="once, with an offset: 2027-01-31T09:00:00+01:00"
    )
    channels: list[Key] = Field(default=[], max_length=10, description="who gets the answer")
    send: Literal["always", "when_needed"] = Field(
        default="always", description="when_needed: nothing is sent when the agent has nothing to tell"
    )
    remember: bool = Field(
        default=False, description="true: one conversation, the agent knows its earlier answers"
    )
    enabled: bool = True
    user: str | None = Field(default=None, max_length=200, description="the person it is for")
    metadata: dict[str, Any] = {}

    @model_validator(mode="after")
    def _one_time(self):
        if sum(x is not None for x in (self.cron, self.every_s, self.at)) != 1:
            raise ValueError("send exactly one of cron, every_s and at")
        if self.cron:
            cron.after(self.cron, self.timezone, datetime.now(UTC))
        else:
            cron.zone(self.timezone)
        return self


class ScheduleControl(In):
    action: Literal["pause", "resume", "run_now"]
