"""Redis: live run streams, the run queue, concurrency slots, control channel, per-run secrets (docs/runs.md).

Keys (all under `oce:`):
  oce:queue                      list of queued run ids (FIFO)
  oce:queued                     set, de-duplicates the queue
  oce:run:<id>:events            stream of run events (live copy; Postgres keeps the durable one)
  oce:run:<id>:seq               event counter
  oce:run:<id>:control           pub/sub: stop | pause | resume | message | approval  (to the owning instance)
  oce:run:<id>:secrets           hash: run_token (≤ 30 min, TTL), never logged
  oce:mcp:<key>                  per-run MCP bridge key → run id (TTL)
  oce:lease:<id>                 instance that runs it (TTL, heartbeat)
  oce:slots:ws:<ws>              running runs in a workspace
  oce:slots:agent:<ws>:<key>     running runs of one agent in a workspace
  oce:slot:<id>                  the run holds a slot: whoever deletes it gives the slot back, once (scheduler.py)
  oce:settings-gen:<ws>          workspace OpenAI settings generation (INCR by models.sync; no TTL; utils/models.py)
  oce:occ:lock:<ws>              one OCE sync per workspace at a time (SET NX PX 120 s, renewed while held, released
                                 only by the holder's token; utils/occ_locks.py, utils/occ_sync.py)
  oce:occ:dirty:<ws>             a sync found that lock taken: the holder runs once more
  oce:occ:lock:slots             OCE Agent slots: deploy, LRU stop, idle stop (30 s, renewed; utils/occ_agents.py)
  oce:occ:busy:<agent_id>        zset run lease → expiry: runs in flight on an OCE Agent (no stop or redeploy under
                                 them). A lease lives 90 s and its process renews it every 30 s (utils/occ_locks.py)
  oce:occ:seen:<agent_id>:<label>  when the last run this Agent's session holds was made (runners/oce.py)
  oce:occ:seenlock:<agent_id>:<label>  one first request at a time to a session without that mark (runners/oce.py)

`<ws>` is always a workspace uuid (R90: the shared `env` workspace key is gone).
"""

from functools import lru_cache

lazy from redis.asyncio import Redis

from ..config import settings

STREAM_MAXLEN = 20_000
STREAM_TTL_S = 7 * 24 * 3600


@lru_cache
def redis() -> Redis:
    # Reads must outlive the longest blocking call (BLPOP 5 s, XREAD BLOCK 15 s).
    return Redis.from_url(settings().redis_url, decode_responses=True, socket_timeout=60,
                          socket_connect_timeout=5, health_check_interval=30)  # fmt: skip


def k(*parts: object) -> str:
    return "oce:" + ":".join(str(p) for p in parts)


# Atomic "take a slot if both counters are under their limits". Returns 1 when taken.
TAKE_SLOT = """
local ws = tonumber(redis.call('GET', KEYS[1]) or '0')
local ag = tonumber(redis.call('GET', KEYS[2]) or '0')
if ws >= tonumber(ARGV[1]) or ag >= tonumber(ARGV[2]) then return 0 end
redis.call('INCR', KEYS[1]); redis.call('EXPIRE', KEYS[1], ARGV[3])
redis.call('INCR', KEYS[2]); redis.call('EXPIRE', KEYS[2], ARGV[3])
return 1
"""

GIVE_SLOT = """
for i = 1, 2 do
  local v = redis.call('DECR', KEYS[i])
  if v <= 0 then redis.call('DEL', KEYS[i]) end
end
return 1
"""


def slot_keys(ws: str, agent_key: str) -> list[str]:
    return [k("slots", "ws", ws), k("slots", "agent", ws, agent_key)]


async def take_slot(ws: str, agent_key: str, ws_limit: int, agent_limit: int, ttl_s: int) -> bool:
    return bool(await redis().eval(TAKE_SLOT, 2, *slot_keys(ws, agent_key), ws_limit, agent_limit, ttl_s))


async def give_slot(ws: str, agent_key: str) -> None:
    await redis().eval(GIVE_SLOT, 2, *slot_keys(ws, agent_key))
