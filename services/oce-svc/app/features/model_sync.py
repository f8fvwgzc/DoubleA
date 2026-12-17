"""`models.sync` (R43, R59, R88, R90): work-svc calls it when an admin saves, refreshes or removes the workspace's
OpenAI settings. Every oce-svc process reads them again at its next run (the shared generation, utils/models.py),
and OpenClaw Enterprise gets them: the Namespace, the key, and every active agent's own Agent with the new base URL
or default model (utils/occ_sync.py). The answer is that sync's result: {namespace, changed, agents, deploying}.

work-svc waits 15 s at most and never fails the save on our answer, so this never waits for a deploy (an Agent is
deployed when a run needs it) and answers `ok` even when OCE is not reachable; the reconcile loop retries later.
"""

import asyncio
import logging
import uuid

from doublea_common.jsonrpc import INVALID_PARAMS, RpcError

from ..utils import models, occ_sync
from .rpc import rpc

log = logging.getLogger("oce.model_sync")
SYNC_WAIT_S = 10.0  # then the sync goes on in the background and work-svc gets its answer
_running: set[asyncio.Task] = set()


@rpc.method("models.sync")
async def models_sync(workspace_id: str) -> dict:
    try:
        ws = str(uuid.UUID(str(workspace_id)))
    except ValueError as e:
        raise RpcError(INVALID_PARAMS, "workspace_id must be a workspace id (uuid)") from e
    try:
        await models.forget(ws)
    except Exception as e:  # noqa: BLE001  (Redis down: nothing changed, work-svc may retry)
        raise models.ModelUnavailable("could not record the settings change: try again") from e
    task = asyncio.create_task(occ_sync.sync_workspace(ws))
    _running.add(task)
    task.add_done_callback(_running.discard)
    try:
        res = await asyncio.wait_for(asyncio.shield(task), SYNC_WAIT_S)
    except TimeoutError:
        return {"ok": True, "oce": "still syncing in the background"}
    except Exception as e:  # noqa: BLE001  (Postgres or Redis failed mid-sync: the reconcile loop retries)
        log.warning("models.sync %s: %s", ws, type(e).__name__)
        return {"ok": True, "oce": "not synced: it is retried later"}
    if res.get("error"):
        return {"ok": True, "oce": res["error"]}
    return {"ok": True, **res}
