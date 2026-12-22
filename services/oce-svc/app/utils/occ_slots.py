"""Whose turn it is when every OCE Agent slot is taken (docs/oce.md#slots). The slots are one number for all workspaces,
and an Agent is only stopped when no run is on it: without turns, a workspace whose runs overlap would keep its slots
for good.

- A run that finds no slot takes a ticket. A free slot goes to the workspace that has the fewest, then to the run that
  has waited longest.
- When that run has waited TURN_S, one Agent is `closed`: new runs do not get on it, so it gets empty and is stopped for
  the one that waits. It is an Agent of the workspace with the most slots, the one deployed longest ago; never one of a
  workspace that has no more slots than the waiting one, except its own. Each further TURN_S closes one more: a run on
  the first one may wait for a person for an hour.
- Nobody waits: no Agent is closed, and none is stopped or deployed because of this.

Tickets are kept like the leases of runs in flight (utils/occ_locks.py), so those of a process that died are gone after
LEASE_TTL_S.
"""

import json
import logging
import time
from collections import Counter
from datetime import UTC, datetime
from typing import NamedTuple

from ..config import settings
from . import occ_deploy as deploy
from . import occ_store as store
from .occ_locks import hold, unhold
from .redis import k, redis

log = logging.getLogger("oce.occ_slots")
TURN_S = 30.0  # a run that waits this long for a slot gets one made free
WAITING = "waiting"  # in place of an Agent id: oce:occ:busy:waiting


class Ticket(NamedTuple):
    since: float
    ws_key: str
    agent_key: str
    lease: str


async def queue(t: Ticket) -> None:
    await hold(WAITING, json.dumps(t))


async def leave(t: Ticket) -> None:
    try:
        await unhold(WAITING, json.dumps(t))
    except Exception as e:  # noqa: BLE001  (Redis down: it expires; the run has its Agent, or its reason)
        log.warning("a ticket was not given back: %s", type(e).__name__)


async def _tickets() -> list[Ticket]:
    return [
        Ticket(*json.loads(x))
        for x in await redis().zrangebyscore(k("occ", "busy", WAITING), time.time(), "+inf")
    ]


async def _live() -> list[dict]:
    return [r for r in await store.list_agents() if deploy.live(r)]


def _order(tickets: list[Ticket], live: list[dict]) -> list[Ticket]:
    """The runs whose Agent has no slot, the next one first."""
    have, slots = {(r["ws_key"], r["agent_key"]) for r in live}, Counter(r["ws_key"] for r in live)
    return sorted(
        (t for t in tickets if (t.ws_key, t.agent_key) not in have), key=lambda t: (slots[t.ws_key], *t)
    )


async def behind(t: Ticket) -> bool:
    """Another Agent's run gets the next slot before this one."""
    if not (others := await _tickets()):
        return False
    line = _order([*others, t], await _live())
    return t in line and line[0][1:3] != t[1:3]


async def closed(row: dict) -> bool:
    """Is this running Agent one that has to get empty for a run that waits?"""
    now = time.time()
    if not (late := [t for t in await _tickets() if now - t.since >= TURN_S]):
        return False
    live = await _live()
    line, slots = _order(late, live), Counter(r["ws_key"] for r in live)
    if not line or len(live) < settings().oce_max_running_agents:
        return False
    ws = line[0].ws_key
    able = [
        r for r in live if r["state"] == "running" and (r["ws_key"] == ws or slots[r["ws_key"]] > slots[ws])
    ]
    never = datetime.min.replace(tzinfo=UTC)
    able.sort(key=lambda r: (-slots[r["ws_key"]], r["deploy_requested_at"] or never, str(r["id"])))
    return row["id"] in [r["id"] for r in able[: int((now - line[0].since) // TURN_S)]]
