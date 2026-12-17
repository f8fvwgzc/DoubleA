"""NON_AGENTIC guard (specs/feature-flags.md)."""

from ..config import settings
from .errors import forbidden


async def agentic_enabled() -> None:
    """Router dependency: 403 on every agentic route when NON_AGENTIC=TRUE."""
    if settings().non_agentic:
        raise forbidden("agentic features are disabled (NON_AGENTIC=TRUE)")
