"""The body of a request that code in a sandbox can send (/mcp, the model proxy): never more than `most` bytes of it
are held in memory."""

from fastapi import Request


async def read(request: Request, most: int) -> bytes | None:
    """None: it is larger."""
    out = bytearray()
    async for part in request.stream():
        out += part
        if len(out) > most:
            return None
    return bytes(out)
