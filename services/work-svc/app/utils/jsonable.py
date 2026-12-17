"""Turn models / dicts into JSON-safe dicts (activity_log changes, realtime payloads)."""

from typing import Any

from fastapi.encoders import jsonable_encoder
from pydantic import BaseModel


def to_json(v: Any) -> Any:
    if isinstance(v, BaseModel):
        return v.model_dump(mode="json")
    return jsonable_encoder(v)
