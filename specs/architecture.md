# Architecture

> **Planned (U7):** a relay (outbox → sequencer → realtime / context / notify roles) runs beside work-svc; see [events-outbox.md](events-outbox.md).

```
browser (frontend :5173, IndexedDB cache)
   │  /api/*  (Vite proxy in dev; F5 / nginx ingress later)
   ▼
work-svc :8100 ── REST /api/v1 + SSE /api/v1/stream + WS /api/v1/ws
   │ JSON-RPC /rpc            │ JSON-RPC /rpc
   ▼                          ▼
context-svc :8101          oce-svc :8102 ── OpenClaw Enterprise (R88, OCC API)
   │ Neo4j, pgvector          │ Redis
```

- The browser talks **only** to work-svc. work-svc calls the other two.
- Other projects call oce-svc's `/v1` with their own key (R91, [oce-control-api.md](oce-control-api.md)); DoubleA itself does not use it.
- `/rpc` (JSON-RPC 2.0) is service-to-service only; the ingress never routes it.
- work-svc writes graph changes to context-svc in the background (fire and forget, logged on failure).
- Realtime: every write appends to `activity_log` and publishes on Redis `ws:<workspace_id>`;
  notifications publish on `user:<user_id>`. SSE and WebSocket endpoints fan these out. See [api.md](api.md).

## Ports (local)
| What | Port |
|---|---|
| frontend (Vite) | 5173 |
| work-svc | 8100 |
| context-svc | 8101 |
| oce-svc | 8102 |
| docs site (`docs-site/`, `make docs`) | 4000 |
| Ingress (nginx): `doublea.localhost`, Entra callbacks on `localhost` | 8080 |
| Postgres + pgvector | 5442 (5432 is taken on this Mac) |
| Redis | 6389 |
| Neo4j HTTP / Bolt | 7484 / 7697 |
| MinIO API / console | 9100 / 9101 |

## Shared code
`libs/common` (`doublea_common`): JSON-RPC server/client, `NON_AGENTIC` flag reader.
