"""Tries an installation of oce-svc through its API, as another service would: `make oce-try` (docs/OCE-API.md#try-it).

In a namespace of its own, deleted at the end: a task group with an order, a question, a schedule and its message.
It uses the installation's OpenAI key, or OPENAI_API_KEY, for a few short calls. Python's standard library only.

URL (http://127.0.0.1:8102/v1) and ADMIN (OCE_ADMIN_KEY) say where. Optional, to see a message arrive:
TRY_SLACK (xoxb-… or an incoming webhook), TRY_SLACK_TO (C… or U…), TRY_GOOGLE_CHAT (the webhook of a space).
"""

from __future__ import annotations  # macOS's own python3 is 3.9

import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid

URL = os.environ.get("URL", "http://127.0.0.1:8102/v1").rstrip("/")
ADMIN = os.environ.get("ADMIN", "").strip()
NS = f"try-{uuid.uuid4().hex[:8]}"
# never through a proxy to this computer itself: it cannot reach it, and would see the key
HERE = urllib.parse.urlsplit(URL).hostname in ("127.0.0.1", "localhost", "::1")
WEB = urllib.request.build_opener(*([urllib.request.ProxyHandler({})] if HERE else []))
bad: list[str] = []


def call(method: str, path: str, body: dict | None = None, key: str = ADMIN) -> tuple[int, dict]:
    data = json.dumps(body).encode() if body is not None else None
    head = {"x-api-key": key, "content-type": "application/json"}
    try:
        with WEB.open(urllib.request.Request(URL + path, data, head, method=method), timeout=120) as r:
            return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        text = e.read()
        try:
            return e.code, json.loads(text)
        except ValueError:
            return e.code, {"error": {"code": "?", "message": text[:200].decode(errors="replace")}}


def tell(ok: bool, what: str, more: object = "") -> bool:
    print(f"{'ok  ' if ok else 'FAIL'}  {what}" + (f": {str(more)[:300]}" if more else ""), flush=True)
    if not ok:
        bad.append(what)
    return ok


def need(what: str, method: str, path: str, body: dict | None = None, key: str = ADMIN) -> dict:
    status, got = call(method, path, body, key)
    if not tell(status < 300, what, "" if status < 300 else (got.get("error") or {}).get("message", status)):
        raise SystemExit
    return got


def until(path: str, key: str, done, wait_s: int) -> dict:
    end = time.monotonic() + wait_s
    while True:
        got = call("GET", path, key=key)[1]
        if done(got) or time.monotonic() > end:
            return got
        time.sleep(2)


def tasks(key: str) -> None:
    def one(k: str, does: str, **more) -> dict:
        return {"key": k, "title": k, "agent": "worker", "instructions": does, **more}

    group = {"name": "ENG-1", "metadata": {"issue": "ENG-1"}, "tasks": [
        one("task-a", "Write the word red into a.txt."), one("task-b", "Write the word blue into b.txt."),
        one("task-c", "Write the words of a.txt and b.txt into c.txt.", depends_on=["task-a", "task-b"])]}  # fmt: skip
    g = need("tasks are assigned (Codex)", "POST", f"/namespaces/{NS}/task-groups", group, key)
    g = until(f"/namespaces/{NS}/task-groups/{g['id']}?wait_s=20", key, lambda g: g.get("finished_at"), 900)
    states = {t["key"]: t["status"] + (f" ({t['error']})" if t["error"] else "") for t in g["tasks"]}
    tell(g["status"] == "succeeded", "task-a and task-b, then task-c", states)


def ask(key: str) -> None:
    r = need("an agent is asked (OpenClaw Enterprise)", "POST", f"/namespaces/{NS}/agents/worker/ask",
             {"message": "Answer with the word ready.", "wait_s": 60}, key)  # fmt: skip
    r = until(
        f"/namespaces/{NS}/runs/{r['id']}?wait_s=20", key, lambda r: r.get("finished_at"), 600
    )  # it starts first
    tell(r["status"] == "succeeded", "its answer", r["error"] or r["output"])


def channels() -> list[str]:
    e, made = os.environ, []
    for name, body in (("slack", {"kind": "slack", "secret": e.get("TRY_SLACK"), "to": e.get("TRY_SLACK_TO") or None}),
                       ("google-chat", {"kind": "google_chat", "secret": e.get("TRY_GOOGLE_CHAT")})):  # fmt: skip
        if body["secret"]:
            need(f"channel {name}", "PUT", f"/namespaces/{NS}/channels/{name}", body)
            need(f"a test message to {name}", "POST", f"/namespaces/{NS}/channels/{name}/test")
            made.append(name)
    return made


def schedule(key: str, to: list[str]) -> None:
    body = {
        "agent": "worker",
        "message": "Say good morning in one sentence.",
        "cron": "0 9 * * *",
        "channels": to,
    }
    need("a schedule: the agent works by itself", "PUT", f"/namespaces/{NS}/schedules/morning", body)
    path = f"/namespaces/{NS}/schedules/morning"
    need("it runs now", "POST", f"{path}/control", {"action": "run_now"}, key)
    s = until(path, key, lambda s: not s.get("running"), 600)
    tell(s["last"]["status"] == "succeeded", "the schedule's run", s["last"]["error"] or "")
    if to:
        got = until(f"/namespaces/{NS}/deliveries", key,
                    lambda d: len(d["items"]) == len(to) and all(x["status"] != "pending" for x in d["items"]), 60)  # fmt: skip
        for d in got["items"]:
            tell(d["status"] == "sent", f"the agent's message in {d['channel']}", d["error"] or "")
    else:
        print("      (TRY_SLACK or TRY_GOOGLE_CHAT set: its message arrives there)")


def main() -> None:
    if not ADMIN:
        sys.exit("set ADMIN to the admin key (OCE_ADMIN_KEY)")
    status = need(f"the API at {URL}", "GET", "/status")
    oce = status["parts"].get("openclaw_enterprise")
    client = None
    openai = {"openai": {"api_key": k}} if (k := os.environ.get("OPENAI_API_KEY")) else {}
    need(f"namespace {NS}", "POST", "/namespaces", {"key": NS, "name": "Try", **openai})
    try:
        need("agent", "PUT", f"/namespaces/{NS}/agents/worker", {"name": "Worker", "instructions": "You do what is asked, briefly."})  # fmt: skip
        client = need(
            "an API key of a service", "POST", "/clients", {"name": NS, "scopes": ["run"], "namespaces": [NS]}
        )
        key = client["key"]
        tell(call("GET", "/audit", key=key)[0] == 403, "that key may not do more than it should")
        to = channels()
        tasks(key)
        if tell(oce == "ok", "OpenClaw Enterprise is connected", "" if oce == "ok" else f"{oce}: no `ask` and no schedules"):  # fmt: skip
            ask(key)
            schedule(key, to)
    finally:
        if client:
            call("DELETE", f"/clients/{client['id']}")
        gone = call("DELETE", f"/namespaces/{NS}?force=true")[0]
        tell(gone in (202, 204), f"namespace {NS} is deleted")


if __name__ == "__main__":
    try:
        main()
    except SystemExit as e:
        if e.code:
            raise
    except OSError as e:
        tell(False, URL, e)
    print(f"\n{len(bad)} failed" if bad else "\nEverything works.")
    sys.exit(bool(bad))
