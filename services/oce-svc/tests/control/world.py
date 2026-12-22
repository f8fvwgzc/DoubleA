"""The services around oce-svc, for its control API's tests: OpenAI, a company service (billing) and an authz-svc.

`python world.py <port> <log>`: every request is one JSON line in the log.
"""

import asyncio
import json
import sys

import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

app = FastAPI()
KEY = "sk-fake-" + "0" * 30
LOG = open(sys.argv[2], "a") if len(sys.argv) > 2 else None  # noqa: SIM115


async def note(r: Request, kind: str) -> dict:
    raw = await r.body()
    try:
        body = json.loads(raw) if raw else {}
    except ValueError:
        body = {"raw": raw.decode(errors="replace")}
    LOG.write(json.dumps({"kind": kind, "method": r.method, "path": r.url.path, "query": dict(r.query_params),
                          "headers": dict(r.headers), "body": body}) + "\n")  # fmt: skip
    LOG.flush()
    return body


@app.get("/v1/models")
async def models(r: Request):
    if r.headers.get("authorization") != f"Bearer {KEY}":
        return JSONResponse({"error": {"message": "bad key"}}, 401)
    return {"object": "list", "data": [{"id": "gpt-5.6-terra"}, {"id": "gpt-5.5"}]}


@app.post("/v1/responses")
async def responses(r: Request):
    await note(r, "openai")
    return {"id": "resp_1", "object": "response", "status": "completed", "output": []}


@app.post("/authz/evaluation")
async def evaluation(r: Request):
    """`forbidden` anywhere → no; `needs-person` → a person decides; `slow` → no answer in time; `broken` → 500."""
    text = json.dumps(await note(r, "authz"))
    if "slow" in text:
        for _ in range(60):  # ends with the caller, so that this server can stop
            await asyncio.sleep(1)
            if await r.is_disconnected():
                break
    if "broken" in text:
        return JSONResponse({}, 500)
    if "forbidden" in text:
        return {"decision": False, "context": {"reason": "not for this team"}}
    if "needs-person" in text:
        return {"decision": False, "context": {"ask": True, "reason": "large amount"}}
    return {"decision": True}


@app.api_route("/billing/{path:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE"])
async def billing(path: str, r: Request):
    body = await note(r, "billing")
    if path == "fail":
        return JSONResponse({"detail": "no"}, 503)
    if path == "away":
        return JSONResponse({}, 302, {"location": "http://169.254.169.254/latest/meta-data"})
    return {"path": path, "body": body, "echo": r.headers.get("x-api-key")}


if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=int(sys.argv[1]), log_level="warning")
