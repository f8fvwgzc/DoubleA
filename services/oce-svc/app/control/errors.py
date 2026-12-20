"""One error shape for `/v1`: `{"error": {"code", "message", "details"}}` (docs/OCE-API.md#errors)."""

import logging
import traceback
from typing import Any

from doublea_common.jsonrpc import RpcError
from fastapi import Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy.exc import IntegrityError, StatementError
from starlette.exceptions import HTTPException

from ..utils.crypto import SecretsUnavailable
from ..utils.egress import EgressError
from ..utils.occ import NotConnected, OccError
from ..utils.redact import Redactor

log = logging.getLogger("oce.control")
# JSON-RPC codes of the features below → (HTTP status, code)
RPC = {
    -32602: (422, "invalid_request"),
    -32003: (403, "forbidden"),
    -32004: (404, "not_found"),
    -32009: (409, "conflict"),
    -32010: (409, "run_not_live"),
    -32012: (409, "openai_not_configured"),
    -32013: (503, "unavailable"),
}
HTTP = {400: "invalid_request", 401: "unauthorized", 403: "forbidden", 404: "not_found",
        405: "method_not_allowed", 413: "too_large", 415: "unsupported_media_type"}  # fmt: skip
TAKEN = ("23503", "23505")  # Postgres: a foreign key or a unique key that another call was faster with


class ErrorBody(BaseModel):
    code: str = Field(description="for programs, e.g. invalid_request, not_found, conflict")
    message: str = Field(description="for people; it may change")
    details: Any = Field(default=None, description="invalid_request: a list of {field, message}")


class ErrorOut(BaseModel):
    """Every answer of /v1 that is not a 2xx."""

    error: ErrorBody


DOCUMENTED: dict[int | str, dict[str, Any]] = {
    "4XX": {"model": ErrorOut, "description": "Refused: `error.code` says why"},
    "5XX": {"model": ErrorOut, "description": "oce-svc, or a service behind it, failed: try again later"},
}


class ApiError(Exception):
    def __init__(self, status: int, code: str, message: str, details: Any = None):
        super().__init__(message)
        self.status, self.code, self.message, self.details = status, code, message, details


def not_found(what: str) -> ApiError:
    return ApiError(404, "not_found", f"{what} not found")


def invalid(message: str, details: Any = None) -> ApiError:
    return ApiError(422, "invalid_request", message, details)


def conflict(message: str, details: Any = None) -> ApiError:
    return ApiError(409, "conflict", message, details)


def fields(errors: list[dict], skip: int = 0) -> list[dict]:
    """Pydantic's errors without the input they complain about: it can hold a secret. `skip`: how many parts of the
    location are not the caller's own names."""
    return [
        {"field": ".".join(map(str, e.get("loc", ())[skip:])), "message": e.get("msg", "invalid")}
        for e in errors
    ]


def convert(e: Exception) -> ApiError:
    """Any error of the layers below as an ApiError. Unknown ones become a 500 without their text."""
    match e:
        case ApiError():
            return e
        case ValidationError() | RequestValidationError():
            found = fields(e.errors(), 1 if isinstance(e, RequestValidationError) else 0)  # body, query, path
            first = found[0] if found else {"field": "", "message": "invalid"}
            return invalid(f"{first['field'] or 'body'}: {first['message']}", found)
        case RpcError():
            status, code = RPC.get(e.code, (400, "refused"))
            return ApiError(status, code, e.message, e.data)
        case NotConnected():
            return ApiError(503, "oce_unavailable", str(e))
        case OccError():
            status = e.status if e.status in (400, 403, 404, 409, 429) else 502
            return ApiError(status, "oce_error", str(e), {"oce_code": e.code, "request_id": e.request_id})
        case EgressError():
            return invalid(str(e))
        case SecretsUnavailable():
            return ApiError(503, "secrets_unavailable", str(e))
        case HTTPException():
            return ApiError(e.status_code, HTTP.get(e.status_code, "refused"), str(e.detail))
        case IntegrityError() if getattr(e.orig, "sqlstate", None) in TAKEN:
            return conflict(
                "it exists already, or another call changed it at the same moment: read it and try again"
            )
    # where it happened, never the raw exception: it may hold a secret. SQLAlchemy's text has the statement's values, and
    # the driver's quotes the one that it could not send
    said = (
        f"{type(e.orig).__name__}, sqlstate {getattr(e.orig, 'sqlstate', None)}"
        if isinstance(e, StatementError)
        else Redactor().text(str(e))[:500]
    )
    log.error("unexpected %s: %s\n%s", type(e).__name__, said, "".join(traceback.format_tb(e.__traceback__)))
    return ApiError(500, "internal", "unexpected error: see the oce-svc log")


def answer(e: ApiError) -> JSONResponse:
    body = {"error": {"code": e.code, "message": Redactor().text(e.message), "details": e.details}}
    headers = {"WWW-Authenticate": "ApiKey"} if e.status == 401 else None
    return JSONResponse(body, status_code=e.status, headers=headers)


async def handle(_: Request, e: Exception) -> JSONResponse:
    return answer(convert(e))


def install(app) -> None:
    """The control API is its own FastAPI app (control/router.py), so these handlers never touch /rpc or /mcp."""
    for kind in (ApiError, RequestValidationError, ValidationError, RpcError, OccError, EgressError,
                 SecretsUnavailable, HTTPException, Exception):  # fmt: skip
        app.add_exception_handler(kind, handle)
