# work-svc

> **Planned (U7):** data layer, layout and the `events.emit` / `events.commit` rule: [work-svc-data.md](work-svc-data.md), [events-outbox.md](events-outbox.md), [work-svc-api.md](work-svc-api.md).

Main API, modular monolith. Python 3.15, FastAPI, SQLAlchemy 2 (async, asyncpg), Alembic, Redis.

## Layout (every .py ≤ 500 lines, lazy imports)
```
app/main.py          app factory, lifespan, routers, middleware
app/config.py        settings (.env)
app/db.py            engine, session
app/models/          22 tables split by area (org, planning, work, people, platform)
app/schemas/         Pydantic in/out models by area (drive OpenAPI)
app/middleware/      token.py (every request), principal.py, cedar.py (engine), authz.py (PARC entities, no rules)
app/utils/           shared helpers: errors, redis, storage, graph, access (row loaders, no rules)
app/features/        one module per feature: session, admin, workspaces, teams, projects, issues,
                     tasks, inbox, views, files, realtime, agents, agentic, rpc
app/events.py        activity_log + Redis publish (commit() helper)
app/seed.py          dev users + demo data (`make seed`)
policies/            Cedar schema + one .cedar file per role (all allow/deny rules)
tests/               Cedar policy tests (`make test`)
migrations/          Alembic
```

## Rules
- Writes call `await events.commit(db)` instead of `db.commit()` so the activity row and the publish happen together.
- Every route authorizes with Cedar (`authz.check` / `authz.keep`) after loading through `utils/access.py`.
  No role or tenant checks in Python: they belong in `policies/*.cedar` (R22).
- Shared code goes in `utils/`; features import each other's modules directly (`from app.features import issues`).
- Agentic routes depend on `agentic_enabled`.
