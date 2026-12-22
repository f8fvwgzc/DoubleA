"""Redis: live run streams, the run queue, concurrency slots, control channel, per-run secrets (docs/runs.md).

Keys (all under `oce:`):
  oce:queue                      list of queued run ids (FIFO)
  oce:parked:<ws>                zset run id → created_at: queued runs that found their workspace at its limit
  oce:parked:<ws>:<agent>        the same for queued runs that found their agent at its limit
  oce:parked-limits              hash run id → that limit: it is the run's own (its harness), not the agent's
  oce:run:<id>:events            stream of run events (live copy; Postgres keeps the durable one)
  oce:run:<id>:seq               event counter, raised in one step with the stream (APPEND)
  oce:run:<id>:control           pub/sub: stop | pause | resume | message | approval  (to the owning instance)
  oce:run:<id>:stop              a stop, kept for a run whose listener lost its connection (runners/base.py)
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
  oce:occ:busy:waiting           the same for the runs that wait for an Agent slot (utils/occ_slots.py)
  oce:occ:seen:<agent_id>:<label>  when the last run this Agent's session holds was made (runners/oce.py)
  oce:occ:seenlock:<agent_id>:<label>  one first request at a time to a session without that mark (runners/oce.py)

`<ws>` is always a workspace uuid (R90: the shared `env` workspace key is gone).
"""

from functools import lru_cache

lazy from redis.asyncio import Redis

from ..config import settings

STREAM_MAXLEN = 20_000
STREAM_TTL_S = 7 * 24 * 3600
STREAM_DONE_S = (
    3600  # after the end: then Postgres has all that is kept (no text deltas, no live command output)
)


@lru_cache
def redis() -> Redis:
    # Reads must outlive the longest blocking call (BLPOP 5 s). Every worker holds a connection: redis-py's own limit
    # of 100 is too low for many workers, and at the limit heartbeats fail and live runs look lost.
    return Redis.from_url(settings().redis_url, decode_responses=True, socket_timeout=60, max_connections=1000,
                          socket_connect_timeout=5, health_check_interval=30)  # fmt: skip


@lru_cache
def streams() -> Redis:
    """Only for XREAD BLOCK (15 s): every open event stream holds a connection, and must not take one that the
    scheduler needs. Above OCE_MAX_STREAMS a stream is refused (utils/events.py); the rest is for `runs.wait`.
    """
    s = settings()
    return Redis.from_url(s.redis_url, decode_responses=True, socket_timeout=60, socket_connect_timeout=5,
                          max_connections=s.oce_max_streams + 100, health_check_interval=30)  # fmt: skip


def k(*parts: object) -> str:
    return "oce:" + ":".join(str(p) for p in parts)


# The queue and the slots (app/scheduler.py). A queued run is in one place: `queue`, or `parked` while its workspace or
# its agent is at its limit. Each step is one script, so a process that dies leaves nothing half done.
# KEYS of every script: the queue, parked of the workspace, parked of the agent, the limits of the parked; then, for
# the slots: the counters of the workspace and of the agent, the run's slot mark, its lease. ARGV[1]: the run.
ENQUEUE = """
if redis.call('LPOS', KEYS[1], ARGV[1]) then return 0 end
for i = 2, 3 do
  if redis.call('ZSCORE', KEYS[i], ARGV[1]) then return 0 end
end
redis.call('RPUSH', KEYS[1], ARGV[1])
return 1
"""

# A free place goes to the runs that have waited longest, to the front of the queue: one that waits for the workspace,
# and one of the agent that its own limit lets start now (an older one with a lower limit waits on).
WOKEN = """
local function wake()
  local oldest = redis.call('ZPOPMIN', KEYS[2])
  if oldest[1] then redis.call('LPUSH', KEYS[1], oldest[1]) end
  local running = tonumber(redis.call('GET', KEYS[6]) or '0')
  for _, run in ipairs(redis.call('ZRANGE', KEYS[3], 0, -1)) do
    if running < tonumber(redis.call('HGET', KEYS[4], run) or '1') then
      redis.call('ZREM', KEYS[3], run)
      redis.call('HDEL', KEYS[4], run)
      redis.call('LPUSH', KEYS[1], run)
      return
    end
  end
end
"""
WAKE = f"{WOKEN} wake() return 1"

# 1: the slot is taken, and the run has its lease. 0: the run is parked. -1: it holds a slot already.
TAKE_SLOT = f"""{WOKEN}
local run, age, ws_limit, agent_limit, ttl, holder, lease_s = unpack(ARGV)
if redis.call('EXISTS', KEYS[7]) == 1 then return -1 end
local room = tonumber(redis.call('GET', KEYS[5]) or '0') < tonumber(ws_limit)
if tonumber(redis.call('GET', KEYS[6]) or '0') >= tonumber(agent_limit) then
  redis.call('ZADD', KEYS[3], age, run)
  redis.call('HSET', KEYS[4], run, agent_limit)
  if room then wake() end  -- the place is free for another run; never for this one, so no two wake each other for ever
  return 0
end
if not room then
  redis.call('ZADD', KEYS[2], age, run)
  return 0
end
for i = 5, 6 do
  redis.call('INCR', KEYS[i])
  redis.call('EXPIRE', KEYS[i], ttl)
end
redis.call('SET', KEYS[7], '1', 'EX', ttl)
redis.call('SET', KEYS[8], holder, 'EX', lease_s)
return 1
"""

GIVE_SLOT = f"""{WOKEN}
if redis.call('DEL', KEYS[7]) == 0 then return 0 end
for i = 5, 6 do
  if redis.call('DECR', KEYS[i]) <= 0 then redis.call('DEL', KEYS[i]) end
end
wake()
return 1
"""

# KEYS: the queue, one parked zset, the limits. All of them try again, oldest first.
UNPARK = """
local runs = redis.call('ZRANGE', KEYS[2], 0, -1)
for _, run in ipairs(runs) do
  redis.call('RPUSH', KEYS[1], run)
  redis.call('HDEL', KEYS[3], run)
end
redis.call('DEL', KEYS[2])
return #runs
"""


# KEYS: a run's or a task group's `seq` and `events`. ARGV: the lowest number is above this one, the stream's length,
# the event's type, its data. One step, so the stream is always in the order of the numbers.
APPEND = """
local seq = redis.call('INCR', KEYS[1])
if seq <= tonumber(ARGV[1]) then seq = redis.call('INCRBY', KEYS[1], ARGV[1]) end
redis.call('XADD', KEYS[2], 'MAXLEN', '~', ARGV[2], '*', 'seq', seq, 'type', ARGV[3], 'data', ARGV[4])
return seq
"""


def slot_keys(ws: object, agent_key: str) -> list[str]:
    return [k("slots", "ws", ws), k("slots", "agent", ws, agent_key)]


def queue_keys(ws: object, agent_key: str) -> list[str]:
    """Where a queued run can be, and the limits of the parked ones."""
    return [k("queue"), k("parked", ws), k("parked", ws, agent_key), k("parked-limits")]


async def _eval(script: str, ws: object, agent_key: str, *args: object, run_id: object = None) -> int:
    keys = [*queue_keys(ws, agent_key), *slot_keys(ws, agent_key)]
    if run_id is not None:
        keys += [k("slot", run_id), k("lease", run_id)]
    return int(await redis().eval(script, len(keys), *keys, *args))


async def enqueue(run_id: object, ws: object, agent_key: str) -> bool:
    """Put the run at the end of the queue, unless it waits already."""
    return bool(await _eval(ENQUEUE, ws, agent_key, str(run_id)))


async def is_queued(run_id: object, ws: object, agent_key: str) -> bool:
    r, (line, *parked, _) = redis(), queue_keys(ws, agent_key)
    for key in parked:  # a run goes from here to the queue, so look there last
        if await r.zscore(key, str(run_id)) is not None:
            return True
    return await r.lpos(line, str(run_id)) is not None


async def wake(ws: object, agent_key: str) -> None:
    """The run that was woken for a free place does not need it: the next one gets it."""
    await _eval(WAKE, ws, agent_key)


async def unpark() -> None:
    async for key in redis().scan_iter(match=k("parked", "*"), count=1000):
        await redis().eval(UNPARK, 3, k("queue"), key, k("parked-limits"))


async def take_slot(run_id: object, ws: object, agent_key: str, *, age: float, ws_limit: int, agent_limit: int,
                    ttl_s: int, holder: str, lease_s: float) -> int:  # fmt: skip
    """1: taken. 0: the run is parked, and the older ones (`age`: when it was made) go first. -1: it has one."""
    args = [str(run_id), age, ws_limit, agent_limit, ttl_s, holder, lease_s]
    return await _eval(TAKE_SLOT, ws, agent_key, *args, run_id=run_id)


async def give_slot(run_id: object, ws: object, agent_key: str) -> bool:
    """Give the run's slot back, once: False when it holds none (any more)."""
    return bool(await _eval(GIVE_SLOT, ws, agent_key, run_id=run_id))
