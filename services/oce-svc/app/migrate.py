"""`python -m app.migrate`: bring the database to this image's state. Runs before oce-svc starts (manifests/).

One at a time over all replicas. A database that a newer image has already moved on stays as it is, so that going back
one release starts: a migration must keep the release before it working (docs/data.md).
"""

import asyncio
import logging
from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import text

from .db import SCHEMA, engine

log = logging.getLogger("oce.migrate")
HERE = Path(__file__).resolve().parents[1]
LOCK = 0x0CE5_0C91  # an advisory lock of this database, held until the end


async def main() -> None:
    config = Config(str(HERE / "alembic.ini"))
    known = {s.revision for s in ScriptDirectory.from_config(config).walk_revisions()}
    eng = engine()
    async with eng.connect() as db:
        await db.execute(text("SELECT pg_advisory_lock(:lock)"), {"lock": LOCK})
        # IF NOT EXISTS would ask for the right to create also when it is there, and our role has none
        if await db.scalar(text("SELECT to_regnamespace(:schema)"), {"schema": SCHEMA}) is None:
            await db.execute(text(f'CREATE SCHEMA "{SCHEMA}"'))
        now: set[str] = set()
        if await db.scalar(text("SELECT to_regclass(:name)"), {"name": f"{SCHEMA}.alembic_version"}):
            now = set((await db.scalars(text(f'SELECT version_num FROM "{SCHEMA}".alembic_version'))).all())
        await db.commit()  # the lock belongs to the session
        if newer := now - known:
            log.warning("the database is newer than this image (%s): left as it is", ", ".join(sorted(newer)))
        else:
            await asyncio.to_thread(command.upgrade, config, "head")
    await eng.dispose()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    asyncio.run(main())
