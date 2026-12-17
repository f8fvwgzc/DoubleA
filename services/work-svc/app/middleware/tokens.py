import uuid
from datetime import UTC, datetime, timedelta

lazy import jwt

from ..config import settings

ALG = "HS256"


def _encode(claims: dict, minutes: int) -> tuple[str, str, datetime]:
    s = settings()
    now = datetime.now(UTC)
    exp = now + timedelta(minutes=minutes)
    jti = uuid.uuid4().hex
    token = jwt.encode(
        {**claims, "iss": s.jwt_issuer, "iat": now, "exp": exp, "jti": jti},
        s.jwt_secret,
        algorithm=ALG,
    )
    return token, jti, exp


def access_token(user_id: uuid.UUID, role: str, workspace_id: uuid.UUID | None) -> tuple[str, datetime]:
    token, _, exp = _encode(
        {
            "sub": str(user_id),
            "typ": "access",
            "role": role,
            "ws": str(workspace_id) if workspace_id else None,
        },
        settings().access_token_minutes,
    )
    return token, exp


def selection_token(user_id: uuid.UUID) -> str:
    """Short-lived token that only allows POST /auth/select-role."""
    token, _, _ = _encode({"sub": str(user_id), "typ": "role_selection"}, settings().role_selection_minutes)
    return token


def decode(token: str, typ: str) -> dict:
    claims = jwt.decode(token, settings().jwt_secret, algorithms=[ALG], issuer=settings().jwt_issuer)
    if claims.get("typ") != typ:
        raise jwt.InvalidTokenError("wrong token type")
    return claims
