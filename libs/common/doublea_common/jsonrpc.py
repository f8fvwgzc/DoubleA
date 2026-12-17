"""Small JSON-RPC 2.0 server + client shared by all DoubleA services.

Server: register handlers with `rpc.method("name")`, mount `rpc.router` on FastAPI.
Client: `await JsonRpcClient(url).call("name", {...})`.
Every service exposes both REST (OpenAPI) and JSON-RPC at POST /rpc.
"""

from __future__ import annotations

import inspect
import itertools
import logging
from collections.abc import Awaitable, Callable
from typing import Any

import httpx
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ValidationError

log = logging.getLogger("jsonrpc")

PARSE_ERROR = -32700
INVALID_REQUEST = -32600
METHOD_NOT_FOUND = -32601
INVALID_PARAMS = -32602
INTERNAL_ERROR = -32603
APP_ERROR = -32000
FORBIDDEN = -32003


class RpcError(Exception):
    def __init__(self, code: int, message: str, data: Any = None):
        super().__init__(message)
        self.code, self.message, self.data = code, message, data

    def to_dict(self) -> dict:
        err = {"code": self.code, "message": self.message}
        if self.data is not None:
            err["data"] = self.data
        return err


Handler = Callable[..., Awaitable[Any]]


class JsonRpcServer:
    """Dispatches JSON-RPC calls. A handler gets params as keyword args;
    a single pydantic-model parameter is validated from params."""

    def __init__(self, path: str = "/rpc", guard: Callable[[Request], Awaitable[None]] | None = None):
        self.methods: dict[str, Handler] = {}
        self.guard = guard
        self.router = APIRouter(tags=["json-rpc"])
        self.router.add_api_route(path, self._endpoint, methods=["POST"], summary="JSON-RPC 2.0 endpoint")
        self.router.add_api_route(
            path + "/methods", self._list, methods=["GET"], summary="List JSON-RPC methods"
        )

    def method(self, name: str):
        def deco(fn: Handler) -> Handler:
            self.methods[name] = fn
            return fn

        return deco

    async def _list(self) -> dict:
        return {"methods": sorted(self.methods)}

    async def _call_one(self, msg: Any, request: Request) -> dict | None:
        if not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0" or not isinstance(msg.get("method"), str):
            return _err(None, RpcError(INVALID_REQUEST, "Invalid Request"))
        mid = msg.get("id")
        fn = self.methods.get(msg["method"])
        try:
            if fn is None:
                raise RpcError(METHOD_NOT_FOUND, f"Method not found: {msg['method']}")
            params = msg.get("params") or {}
            if not isinstance(params, dict):
                raise RpcError(INVALID_PARAMS, "params must be an object")
            result = await _invoke(fn, params, request)
            if "id" not in msg:
                return None  # notification
            return {"jsonrpc": "2.0", "id": mid, "result": result}
        except RpcError as e:
            return _err(mid, e)
        except ValidationError as e:
            return _err(mid, RpcError(INVALID_PARAMS, "Invalid params", e.errors(include_url=False)))
        except Exception as e:  # noqa: BLE001
            log.exception("rpc %s failed", msg.get("method"))
            return _err(mid, RpcError(INTERNAL_ERROR, str(e) or "Internal error"))

    async def _endpoint(self, request: Request):
        if self.guard is not None:
            try:
                await self.guard(request)
            except RpcError as e:
                return JSONResponse(_err(None, e))
        try:
            body = await request.json()
        except Exception:  # noqa: BLE001
            return JSONResponse(_err(None, RpcError(PARSE_ERROR, "Parse error")))
        if isinstance(body, list):
            out = [r for r in [await self._call_one(m, request) for m in body] if r is not None]
            return JSONResponse(out)
        res = await self._call_one(body, request)
        return JSONResponse(res if res is not None else {}, status_code=200)


async def _invoke(fn: Handler, params: dict, request: Request) -> Any:
    sig = inspect.signature(fn)
    kwargs: dict[str, Any] = {}
    plist = [p for p in sig.parameters.values() if p.name != "request"]
    if "request" in sig.parameters:
        kwargs["request"] = request
    if (
        len(plist) == 1
        and isinstance(plist[0].annotation, type)
        and issubclass(plist[0].annotation, BaseModel)
    ):
        kwargs[plist[0].name] = plist[0].annotation.model_validate(params)
    else:
        allowed = {p.name for p in plist}
        extra = set(params) - allowed
        if extra:
            raise RpcError(INVALID_PARAMS, f"Unknown params: {sorted(extra)}")
        kwargs.update(params)
    result = await fn(**kwargs)
    if isinstance(result, BaseModel):
        return result.model_dump(mode="json")
    if isinstance(result, list):
        return [r.model_dump(mode="json") if isinstance(r, BaseModel) else r for r in result]
    return result


def _err(mid: Any, e: RpcError) -> dict:
    return {"jsonrpc": "2.0", "id": mid, "error": e.to_dict()}


SERVICE_HEADER = "x-service-token"


def _service_token() -> str:
    import os

    return os.environ.get("SERVICE_RPC_TOKEN", "")


async def service_guard(request: Request) -> None:
    """Internal-only JSON-RPC: when SERVICE_RPC_TOKEN is set, callers must send it.
    Unset (local dev) keeps the old behaviour: the ingress never routes /rpc."""
    import hmac

    want = _service_token()
    if want and not hmac.compare_digest(request.headers.get(SERVICE_HEADER, ""), want):
        raise RpcError(FORBIDDEN, "service token required")


class JsonRpcClient:
    def __init__(self, url: str, headers: dict[str, str] | None = None, timeout: float = 30.0):
        self.url = url.rstrip("/") + "/rpc"
        token = _service_token()
        self.headers = {**({SERVICE_HEADER: token} if token else {}), **(headers or {})}
        self.timeout = timeout
        self._ids = itertools.count(1)

    async def call(
        self, method: str, params: dict | None = None, headers: dict[str, str] | None = None
    ) -> Any:
        payload = {"jsonrpc": "2.0", "id": next(self._ids), "method": method, "params": params or {}}
        async with httpx.AsyncClient(timeout=self.timeout) as c:
            r = await c.post(self.url, json=payload, headers={**self.headers, **(headers or {})})
            r.raise_for_status()
            body = r.json()
        if "error" in body:
            e = body["error"]
            raise RpcError(e.get("code", APP_ERROR), e.get("message", "error"), e.get("data"))
        return body.get("result")

    async def notify(self, method: str, params: dict | None = None) -> None:
        payload = {"jsonrpc": "2.0", "method": method, "params": params or {}}
        async with httpx.AsyncClient(timeout=self.timeout) as c:
            await c.post(self.url, json=payload, headers=self.headers)
