"""Stand-in for `codex app-server` for task threads (R87): logs every request to $FAKE_LOG, resumes a thread it
started earlier (it keeps them in $FAKE_LOG's folder), and finishes each turn at once with one message."""

import json
import os
import sys
from pathlib import Path

LOG = Path(os.environ["FAKE_LOG"])
THREADS = LOG.with_suffix(".threads")


def send(msg: dict) -> None:
    sys.stdout.write(json.dumps(msg) + "\n")
    sys.stdout.flush()


known = set(THREADS.read_text().split()) if THREADS.exists() else set()
while line := sys.stdin.readline():
    msg = json.loads(line)
    method, mid, params = msg.get("method"), msg.get("id"), msg.get("params") or {}
    with LOG.open("a") as f:
        f.write(json.dumps({"method": method, "params": params}) + "\n")
    if mid is None:
        continue
    if method == "initialize":
        send({"id": mid, "result": {"userAgent": "fake/0.0"}})
    elif method == "account/login/start":
        send({"id": mid, "result": {"type": "apiKey"}})
    elif method == "thread/start":
        tid = f"th_{len(known) + 1}"
        known.add(tid)
        THREADS.write_text(" ".join(sorted(known)))
        send({"id": mid, "result": {"thread": {"id": tid}}})
    elif method == "thread/resume":
        if params.get("threadId") in known:
            send({"id": mid, "result": {"thread": {"id": params["threadId"]}}})
        else:
            send({"id": mid, "error": {"code": -32600, "message": "no rollout found"}})
    elif method == "turn/start":
        tid = params["threadId"]
        send({"id": mid, "result": {"turn": {"id": "tu_1", "status": "inProgress"}}})
        send(
            {
                "method": "item/agentMessage/delta",
                "params": {"threadId": tid, "turnId": "tu_1", "delta": "done"},
            }
        )
        send(
            {
                "method": "turn/completed",
                "params": {"threadId": tid, "turn": {"id": "tu_1", "status": "completed"}},
            }
        )
    else:
        send({"id": mid, "error": {"code": -32601, "message": f"unknown method {method}"}})
