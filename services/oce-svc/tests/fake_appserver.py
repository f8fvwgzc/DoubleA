"""A tiny stand-in for `codex app-server` (stdio JSONL, no "jsonrpc" field) used by test_appserver.py."""

import json
import sys


def send(msg: dict) -> None:
    sys.stdout.write(json.dumps(msg) + "\n")
    sys.stdout.flush()


def read() -> dict | None:
    line = sys.stdin.readline()
    return json.loads(line) if line else None


turn: dict | None = None
while (msg := read()) is not None:
    method, mid = msg.get("method"), msg.get("id")
    if method == "initialize":
        send({"id": mid, "result": {"userAgent": "fake/0.0"}})
    elif method == "initialized":
        continue
    elif method == "thread/start":
        send({"id": mid, "result": {"thread": {"id": "th_1"}}})
    elif method == "turn/start":
        send({"id": mid, "result": {"turn": {"id": "tu_1", "status": "inProgress"}}})
        send({"method": "turn/started", "params": {"threadId": "th_1", "turn": {"id": "tu_1"}}})
        send(
            {
                "method": "item/agentMessage/delta",
                "params": {"threadId": "th_1", "turnId": "tu_1", "delta": "hi"},
            }
        )
        send({"id": 900, "method": "item/commandExecution/requestApproval",
              "params": {"threadId": "th_1", "turnId": "tu_1", "itemId": "c1", "command": "touch x"}})  # fmt: skip
        turn = {"id": "tu_1"}
    elif mid == 900 and "result" in msg:  # our client answered the approval
        done = {
            "threadId": "th_1",
            "turn": {"id": "tu_1", "status": "completed"},
            "approval": msg["result"]["decision"],
        }
        send({"method": "turn/completed", "params": done})
    elif mid is not None:
        send({"id": mid, "error": {"code": -32601, "message": f"unknown method {method}"}})
