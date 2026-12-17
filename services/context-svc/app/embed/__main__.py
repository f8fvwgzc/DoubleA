"""Backfill embeddings from the command line (work-svc must run: it holds the workspace keys).

    cd services/context-svc && uv run --env-file ../../.env python -m app.embed backfill [--workspace ID] [--recheck]
    ... python -m app.embed status --workspace ID

`--recheck` reads every node, not only pending ones, and re-embeds any whose text hash changed.
"""

import argparse
import asyncio
import json

from ..graph import db
from . import worker


async def _main(args: argparse.Namespace) -> dict:
    try:
        if args.cmd == "status":
            return await worker.status(args.workspace)
        return await worker.backfill(args.workspace, args.recheck)
    finally:
        await db.close()


def main() -> None:
    ap = argparse.ArgumentParser(prog="python -m app.embed")
    ap.add_argument("cmd", choices=["backfill", "status"])
    ap.add_argument("--workspace", help="one workspace id (default: every workspace)")
    ap.add_argument("--recheck", action="store_true", help="hash every node, not only pending ones")
    args = ap.parse_args()
    if args.cmd == "status" and not args.workspace:
        ap.error("status needs --workspace")
    print(json.dumps(asyncio.run(_main(args)), indent=2, default=str))


main()
