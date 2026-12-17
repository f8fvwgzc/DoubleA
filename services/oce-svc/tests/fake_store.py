"""In-memory fakes for the OCE sync tests (R90): no Postgres, no Redis, no real OCC.

- FakeStore: app/utils/occ_store.py (oce.occ_namespaces, oce.occ_agents and the registry reads and writes of the
  sync), same functions, same dict rows. It refuses what Postgres refuses (`Refused`): a NOT NULL column left
  empty, a second row with the same (ws_key, agent_key) or the same agent_id. Registry agents live in
  `store.registry`; add one with `store.add(key, ws, ...)`.
- FakeRedis: the commands the sync, the slots, the model router and the run scheduler use (SET NX EX/PX, INCR,
  zsets, TTLs, the queue's list and set, and the two slot scripts of utils/redis.py through `eval`).
- `occ_env(monkeypatch, conf)`: all of it installed with FakeOcc and fast timings. work-svc answers `conf` to
  `secrets.openai_key` and `env.homes` to `agents.home` (None: every registry agent, as it is).

    env = occ_env(monkeypatch, CONF)    # env.occ (FakeOcc), env.store, env.redis, env.answer(conf)
    planner = env.store.add("planner", WS, name="Planner")     # the dict occ_agents.acquire takes
"""

import asyncio
import time
import uuid
from datetime import UTC, datetime
from types import SimpleNamespace

from app.config import settings
from app.utils import models, occ_agents, occ_deploy, occ_locks, occ_ops, occ_store, occ_sync
from app.utils import redis as redis_keys

from .fake_occ import FakeOcc

DEFAULTS = {"agent_id": None, "deployed_revision_id": None, "deployed_fp": None, "state": "stopped",
            "error": None, "deploy_requested_at": None, "last_used_at": None}  # fmt: skip
NOT_NULL = ("ws_key", "agent_key", "model", "effort", "configuration_id", "conf_fp", "state")
FUNCTIONS = ("get_ns", "save_ns", "delete_ns", "all_ws_keys", "list_agents", "get_agent", "find_agent",
             "save_agent", "update_agent", "update_agent_if", "touch", "delete_agent", "registry_agents",
             "registry_rows", "set_registry", "agent_workspaces")  # fmt: skip


class Refused(Exception):
    """What Postgres would answer with an IntegrityError."""


class FakeStore:
    def __init__(self):
        self.ns: dict[str, dict] = {}
        self.agents: dict[uuid.UUID, dict] = {}
        self.registry: dict[str, dict] = {}  # oce.agents by key
        self.down = False

    def install(self, monkeypatch) -> FakeStore:
        for name in FUNCTIONS:
            monkeypatch.setattr(occ_store, name, getattr(self, name))
        return self

    def _up(self) -> None:
        if self.down:
            raise ConnectionError("postgres down")

    # ---- test helpers ----
    def row(self, agent_key: str, ws_key: str | None = None) -> dict | None:
        """The agent's occ_agents row (any workspace unless given)."""
        return next((dict(r) for r in self.agents.values()
                     if r["agent_key"] == agent_key and ws_key in (None, r["ws_key"])), None)  # fmt: skip

    def add(self, key: str, workspace_id: str | None, **fields) -> dict:
        """Save an active registry agent (as agents.upsert does) → its row as a dict."""
        row = {"key": key, "workspace_id": workspace_id, "name": key.title(), "description": "", "model": None,
               "effort": None, "status": "active", "updated_at": datetime.now(UTC), **fields}  # fmt: skip
        self.registry[key] = row
        return dict(row)

    # ---- oce.occ_namespaces ----
    async def get_ns(self, ws_key: str) -> dict | None:
        self._up()
        row = self.ns.get(ws_key)
        return dict(row) if row else None

    async def save_ns(self, ws_key: str, **fields) -> dict:
        self._up()
        row = self.ns.get(ws_key)
        if "namespace_id" in fields and not fields["namespace_id"]:
            raise Refused("occ_namespaces.namespace_id is NOT NULL")
        if row is None:
            if "namespace_id" not in fields:
                raise ValueError("a new occ_namespaces row needs namespace_id")
            row = self.ns[ws_key] = {"ws_key": ws_key, "namespace_id": None, "credential_source_id": None,
                                     "key_fp": None}  # fmt: skip
        row.update(fields, updated_at=datetime.now(UTC))
        return dict(row)

    async def delete_ns(self, ws_key: str) -> None:
        self._up()
        self.ns.pop(ws_key, None)

    async def all_ws_keys(self) -> list[str]:
        self._up()
        return list(self.ns)

    # ---- oce.occ_agents ----
    async def list_agents(self, ws_key: str | None = None) -> list[dict]:
        self._up()
        rows = [dict(r) for r in self.agents.values() if ws_key is None or r["ws_key"] == ws_key]
        return sorted(rows, key=lambda r: (r["ws_key"], r["agent_key"]))

    async def get_agent(self, ws_key: str, agent_key: str) -> dict | None:
        self._up()
        return self.row(agent_key, ws_key)

    async def find_agent(self, agent_id: str) -> dict | None:
        self._up()
        return next((dict(r) for r in self.agents.values() if r["agent_id"] == agent_id), None)

    def _write(self, row: dict, fields: dict) -> dict:
        """The checks Postgres makes on a write, then the write."""
        unknown = set(fields) - set(occ_store.AGENT_FIELDS)
        if unknown:
            raise Refused(f"occ_agents has no column {sorted(unknown)}")
        for name in NOT_NULL:
            if name in fields and fields[name] is None:
                raise Refused(f"occ_agents.{name} is NOT NULL")
        if fields.get("agent_id") and any(r["agent_id"] == fields["agent_id"] and r is not row
                                          for r in self.agents.values()):  # fmt: skip
            raise Refused("occ_agents.agent_id is unique")
        row.update(fields)
        return dict(row)

    async def save_agent(self, ws_key: str, agent_key: str, **fields) -> dict:
        self._up()
        row = next((r for r in self.agents.values()
                    if (r["ws_key"], r["agent_key"]) == (ws_key, agent_key)), None)  # fmt: skip
        if not fields:
            if row is None:
                raise LookupError("no such agent row")
            return dict(row)
        if row is not None:
            return self._write(row, fields)
        missing = [f for f in occ_store.NEW_AGENT if fields.get(f) is None]
        if missing:
            raise ValueError(f"a new occ_agents row needs {', '.join(missing)}")
        row = {"id": uuid.uuid4(), "ws_key": ws_key, "agent_key": agent_key, **DEFAULTS}
        out = self._write(row, fields)  # refused: no row is made
        self.agents[row["id"]] = row
        return out

    async def update_agent(self, row_id, **fields) -> dict | None:
        self._up()
        row = self.agents.get(row_id)
        return self._write(row, fields) if row is not None else None

    async def update_agent_if(self, row_id, seen: dict, **fields) -> dict | None:
        self._up()
        row = self.agents.get(row_id)
        if row is None or any(row[name] != value for name, value in seen.items()):
            return None
        return self._write(row, fields)

    async def touch(self, agent_id: str) -> None:
        self._up()
        for r in self.agents.values():
            if r["agent_id"] == agent_id:
                r["last_used_at"] = datetime.now(UTC)

    async def delete_agent(self, row_id) -> None:
        self._up()
        self.agents.pop(row_id, None)

    # ---- the registry ----
    async def registry_agents(self, ws_key: str) -> list[dict]:
        self._up()
        fields = ("key", "name", "description", "model", "effort")
        return [{f: a[f] for f in fields} for a in sorted(self.registry.values(), key=lambda a: a["key"])
                if a["status"] == "active" and a["workspace_id"] == ws_key]  # fmt: skip

    async def registry_rows(self) -> list[dict]:
        """`age_s` by the database's own clock (here: the real one), whatever `occ_deploy.now` is patched to."""
        self._up()
        fields, now = ("key", "workspace_id", "status", "updated_at"), datetime.now(UTC)
        return [{f: a[f] for f in fields} | {"age_s": (now - a["updated_at"]).total_seconds()}
                for a in sorted(self.registry.values(), key=lambda a: a["key"])]  # fmt: skip

    async def set_registry(
        self, key: str, *, status: str | None = None, workspace_id: str | None = None
    ) -> None:
        self._up()
        row = self.registry.get(key)
        fields = {n: v for n, v in (("status", status), ("workspace_id", workspace_id)) if v is not None}
        if row is not None and fields:
            row.update(fields, updated_at=datetime.now(UTC))

    async def agent_workspaces(self) -> list[str]:
        self._up()
        return sorted({a["workspace_id"] for a in self.registry.values()
                       if a["status"] == "active" and a["workspace_id"]})  # fmt: skip


class FakeRedis:
    """Strings with TTLs and sorted sets; `down` fails every command."""

    def __init__(self):
        self.data: dict[str, object] = {}
        self.ttl: dict[str, float] = {}
        self.down = False

    def _live(self, key: str):
        if self.down:
            raise ConnectionError("redis down")
        if key in self.ttl and self.ttl[key] <= time.monotonic():
            self.data.pop(key, None)
            self.ttl.pop(key, None)
        return self.data.get(key)

    async def get(self, key):
        v = self._live(key)
        return None if v is None else str(v)

    async def set(self, key, value, nx=False, ex=None, px=None):
        if nx and self._live(key) is not None:
            return None
        self._live(key)
        self.data[key] = value
        self.ttl.pop(key, None)
        if ex or px:
            self.ttl[key] = time.monotonic() + (ex or px / 1000)
        return True

    async def incr(self, key):
        self.data[key] = int(self._live(key) or 0) + 1
        return self.data[key]

    async def delete(self, *keys):
        n = 0
        for key in keys:
            n += self._live(key) is not None
            self.data.pop(key, None)
            self.ttl.pop(key, None)
        return n

    async def expire(self, key, seconds):
        if self._live(key) is not None:
            self.ttl[key] = time.monotonic() + seconds

    async def pexpire(self, key, ms):
        await self.expire(key, ms / 1000)

    async def exists(self, key):
        return int(self._live(key) is not None)

    async def sadd(self, key, member):
        members = self.data.setdefault(key, set())
        new = member not in members
        members.add(member)
        return int(new)

    async def srem(self, key, member):
        self.data.get(key, set()).discard(member)

    async def rpush(self, key, value):
        self.data.setdefault(key, []).append(value)

    async def blpop(self, keys, **_wait):
        """The next queued item, or None after one turn of the event loop (never blocks a test)."""
        await asyncio.sleep(0)
        for key in keys:
            if self.data.get(key):
                return key, self.data[key].pop(0)
        return None

    async def eval(self, script, numkeys, *args):
        """The run-slot scripts of utils/redis.py, by what they do."""
        keys, argv = args[:numkeys], [float(a) for a in args[numkeys:]]
        counts = [int(self._live(key) or 0) for key in keys]
        if script == redis_keys.TAKE_SLOT:
            if counts[0] >= argv[0] or counts[1] >= argv[1]:
                return 0
            for key in keys:
                await self.incr(key)
                await self.expire(key, argv[2])
        elif script == redis_keys.GIVE_SLOT:
            for key, n in zip(keys, counts, strict=True):
                if n <= 1:
                    await self.delete(key)
                else:
                    self.data[key] = n - 1
        else:
            raise NotImplementedError("an unknown script")
        return 1

    def _z(self, key) -> dict:
        z = self._live(key)
        if z is None:
            z = self.data[key] = {}
        return z

    async def zadd(self, key, mapping, xx=False):
        z = self._z(key)
        mapping = {m: s for m, s in mapping.items() if not xx or m in z}
        z.update(mapping)
        return len(mapping)

    async def zrem(self, key, *members):
        z = self._z(key)
        return sum(z.pop(m, None) is not None for m in members)

    async def zcard(self, key):
        return len(self._z(key))

    async def zrangebyscore(self, key, lo, hi):
        lo, hi = float(lo), float(hi)
        return [m for m, s in sorted(self._z(key).items(), key=lambda x: x[1]) if lo <= s <= hi]

    async def zremrangebyscore(self, key, lo, hi):
        z = self._z(key)
        gone = [m for m in await self.zrangebyscore(key, lo, hi)]
        for m in gone:
            del z[m]
        return len(gone)


def occ_env(monkeypatch, conf: dict | None) -> SimpleNamespace:
    """FakeOcc + FakeStore + FakeRedis everywhere the OCE sync looks, timings near zero, settings for 2 slots, and
    work-svc answering: `secrets.openai_key` → `conf` (change it with env.answer(other); a callable is called),
    `agents.home` → env.homes (a list, an Exception to raise, or None: every registry agent as the store has it).
    """
    fake, store, r = FakeOcc().install(), FakeStore().install(monkeypatch), FakeRedis()
    for mod in (models, occ_sync, occ_locks):
        monkeypatch.setattr(mod, "redis", lambda: r)
    for name, value in (
        ("DEBOUNCE_S", 0),
        ("WAIT_POLL_S", 0.001),
        ("SLOT_POLL_S", 0.005),
        ("BUSY_WAIT_S", 5),
    ):
        monkeypatch.setattr(occ_agents, name, value)
    monkeypatch.setattr(occ_deploy, "POLL_S", 0)
    monkeypatch.setattr(occ_ops, "POLL_S", 0)
    s = settings()
    for name, value in (("oce_max_running_agents", 2), ("oce_deploy_wait_s", 5), ("oce_deploy_timeout_s", 30),
                        ("oce_agent_idle_s", 1800), ("oce_reconcile_s", 600)):  # fmt: skip
        monkeypatch.setattr(s, name, value)
    for d in (occ_deploy._deploys, occ_agents._queue, occ_agents._waits, occ_agents._drains, models._cache,
              occ_locks._leases):  # fmt: skip
        d.clear()
    env = SimpleNamespace(occ=fake, store=store, redis=r, conf=conf, homes=None, work_calls=[], params={})

    async def call(method, params):
        env.work_calls.append(
            method
        )  # env.params: what the call in progress was asked (for a callable answer)
        env.params = params
        a = env.conf if method == "secrets.openai_key" else env.homes
        if method == "agents.home" and a is None:
            a = [{"key": x["key"], "workspace_id": x["workspace_id"], "user_id": None,
                  "is_active": x["status"] == "active"} for x in store.registry.values()]  # fmt: skip
        a = a() if callable(a) else a
        if isinstance(a, Exception):
            raise a
        return a

    def answer(conf: dict | None) -> None:
        env.conf = conf
        models._cache.clear()

    monkeypatch.setattr(models.clients, "work", lambda: SimpleNamespace(call=call))
    env.answer = answer
    return env


async def settle() -> None:
    """Wait for every background deploy and queued sync of this event loop."""
    while occ_agents._drains or occ_deploy._deploys:
        await asyncio.gather(
            *occ_agents._drains.values(), *occ_deploy._deploys.values(), return_exceptions=True
        )


async def until(seen, turns: int = 10_000) -> None:
    """Give the event loop turns until `seen()` is true."""
    for _ in range(turns):
        if seen():
            return
        await asyncio.sleep(0)
    raise AssertionError("never happened")
