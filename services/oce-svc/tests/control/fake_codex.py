"""Stand-in for `codex app-server` in the control API's tests: the prompt says what it does, line by line.

RUN: <shell> (in the repo) · TOOL: <name> {json} (through oce-svc's /mcp, with the run's key) · APPROVE: <command> (asks
first) · SLEEP: <seconds> · FAIL · FAIL_ONCE · ANSWER: <text>. The answer holds what each step gave.
"""

import json
import os
import re
import subprocess
import sys
import threading
import tomllib
import urllib.request
from pathlib import Path

RUN, DIR = sys.argv[1], Path(sys.argv[2])
STEPS = re.compile(r"^(RUN|TOOL|APPROVE|SLEEP|FAIL_ONCE|FAIL|ANSWER)(?:: ?(.*))?$", re.M)
lock, stop = threading.Lock(), threading.Event()
steered: list[str] = []
replies: dict[int, dict] = {}
answered = threading.Condition()


def send(msg: dict) -> None:
    with lock:
        sys.stdout.write(json.dumps(msg) + "\n")
        sys.stdout.flush()


def tool(arg: str) -> str:
    name, _, args = arg.partition(" ")
    conf = tomllib.loads((DIR / ".codex/config.toml").read_text())["mcp_servers"]["doublea"]
    body = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {"name": name, "arguments": json.loads(args or "{}")},
    }
    req = urllib.request.Request(conf["url"], json.dumps(body).encode(), {
        "content-type": "application/json", "accept": "application/json, text/event-stream",
        "authorization": f"Bearer {os.environ['DOUBLEA_MCP_KEY']}"})  # fmt: skip
    with urllib.request.urlopen(req, timeout=120) as r:
        text = r.read().decode()
    found = re.search(r"^data: (.*)$", text, re.M)
    got = json.loads(found[1] if found else text)
    return got["result"]["content"][0]["text"] if "result" in got else json.dumps(got["error"])


def ask(command: str) -> str:
    rid = 9000 + len(replies)
    send({"id": rid, "method": "item/commandExecution/requestApproval",
          "params": {"itemId": "it_1", "turnId": "tu", "command": command, "cwd": "/work/repo"}})  # fmt: skip
    with answered:
        answered.wait_for(lambda: rid in replies or stop.is_set(), 120)
    return (replies.get(rid) or {}).get("decision", "none")


def turn(tid: str, text: str) -> None:
    out, status, error = [], "completed", None
    for kind, arg in STEPS.findall(text):
        if stop.is_set():
            break
        if kind == "RUN":
            p = subprocess.run(arg, shell=True, cwd=DIR / "repo", capture_output=True, text=True, check=False)
            out.append((p.stdout + p.stderr).strip())
        elif kind == "TOOL":
            out.append(tool(arg))
        elif kind == "APPROVE":
            out.append(ask(arg))
        elif kind == "SLEEP":
            stop.wait(float(arg))
        elif kind == "ANSWER":
            out.append(arg)
        elif kind == "FAIL" or not (DIR / "repo/.git/failed").exists():
            (DIR / "repo/.git/failed").touch()
            status, error = "failed", {"message": "scripted failure"}
            break
    if stop.is_set():
        status = "interrupted"
    send(
        {
            "method": "item/agentMessage/delta",
            "params": {"threadId": tid, "turnId": "tu", "delta": "\n".join(out + steered)},
        }
    )
    done = {"id": "tu", "status": status} | ({"error": error} if error else {})
    send({"method": "turn/completed", "params": {"threadId": tid, "turn": done}})


while line := sys.stdin.readline():
    msg = json.loads(line)
    method, mid, params = msg.get("method"), msg.get("id"), msg.get("params") or {}
    if method is None:  # an answer to ours
        with answered:
            replies[mid] = msg.get("result") or {}
            answered.notify_all()
        continue
    if mid is None:
        continue
    result: dict = {}
    if method == "thread/start":
        result = {"thread": {"id": f"th_{RUN}"}}
    elif method == "thread/resume":
        result = {"thread": {"id": params["threadId"]}}
    elif method == "marketplace/add":
        result = {"marketplaceName": "fake", "installedRoot": params.get("source"), "alreadyAdded": False}
    elif method == "turn/start":
        stop.clear()
        result = {"turn": {"id": "tu", "status": "inProgress"}}
    elif method == "turn/interrupt":
        stop.set()
        with answered:
            answered.notify_all()
    elif method == "turn/steer":
        steered.append(params["input"][0]["text"])
    send({"id": mid, "result": result})
    if method == "turn/start":
        threading.Thread(
            target=turn, args=(params["threadId"], params["input"][0]["text"]), daemon=True
        ).start()
