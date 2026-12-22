"""Secret redaction (R34). Every event, log line and stored output passes through here.

Two layers: exact values we know (run token, GitHub token, OpenAI key, MCP key) and patterns for secrets we do
not know (GitHub tokens, OpenAI keys, JWTs, bearer headers, credentials in URLs).
"""

import re
from typing import Any

MASK = "[redacted]"
MIN_SECRET = 8  # a shorter value is not cut out: it would also hide ordinary words
PATTERNS = [
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}\b"),  # GitHub classic + installation tokens
    re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}\b"),
    re.compile(r"\bx(?:ox[a-z]|app)-[A-Za-z0-9-]{10,}"),  # Slack tokens, and its webhooks
    re.compile(r"https://hooks\.slack(?:-gov)?\.com/\S+"),
    re.compile(r"https://chat\.googleapis\.com/v1/spaces/\S+[?&]key=\S+"),
    re.compile(r"\bsk-(?:proj-|svcacct-)?[A-Za-z0-9_-]{16,}\b"),  # OpenAI keys
    re.compile(r"\bsk-[A-Za-z0-9_-]*\*{3,}[A-Za-z0-9_-]*"),  # OpenAI's own masked echo: "sk-proj-****abcd"
    re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\b"),  # JWTs (run tokens)
    re.compile(r"(?i)\b(bearer|token|basic)\s+[A-Za-z0-9._~+/=-]{16,}"),
    re.compile(r"(?i)(x-access-token|oauth2):[^@\s]+@"),  # https://x-access-token:<token>@github.com
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z ]*PRIVATE KEY-----"),
]


class Redactor:
    def __init__(self, secrets: list[str | None] | None = None):
        self.secrets = sorted(
            {s for s in (secrets or []) if s and len(s) >= MIN_SECRET}, key=len, reverse=True
        )

    def add(self, *values: str | None) -> None:
        self.secrets = sorted(
            {*self.secrets, *(v for v in values if v and len(v) >= MIN_SECRET)}, key=len, reverse=True
        )

    def text(self, s: str) -> str:
        for v in self.secrets:
            s = s.replace(v, MASK)
        for p in PATTERNS:
            s = p.sub(lambda m: _keep_prefix(m), s)
        return s

    def value(self, v: Any) -> Any:
        """Redact strings anywhere inside dicts / lists (keys too)."""
        if isinstance(v, str):
            return self.text(v)
        if isinstance(v, dict):
            return {self.text(str(k)): self.value(x) for k, x in v.items()}
        if isinstance(v, (list, tuple)):
            return [self.value(x) for x in v]
        return v


def _keep_prefix(m: re.Match) -> str:
    g = m.group(0)
    low = g.lower()
    for word in ("bearer ", "token ", "basic "):
        if low.startswith(word):
            return g[: len(word)] + MASK
    if "@" in g and ":" in g:
        return g.split(":", 1)[0] + ":" + MASK + "@"
    return MASK


def text(s: str) -> str:
    """Pattern-only redaction (no known values)."""
    return Redactor().text(s)
