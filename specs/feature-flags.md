# Feature flags

> **Planned (U7):** one strip helper applies NON_AGENTIC to every new read model and frame; see [work-svc-data.md §8](work-svc-data.md#8-non_agentic-d10).

## NON_AGENTIC
One value shared by work-svc and oce-svc (local: root `.env`, read by both; k8s later: ConfigMap `doublea-flags`).
What each side does with it: [oce-svc.md](oce-svc.md#non_agentic-r39).

| Value | Effect |
|---|---|
| `TRUE` (default when missing) | No agent routes (403), no agent data in responses, no agent buttons, no Agents page, no chat sidebar. |
| `FALSE` | All agentic flows on. |

- Backend: `doublea_common.non_agentic()`; routers use `Depends(agentic_enabled)`. work-svc agent-tool RPCs
  (run token) and every oce-svc route (`/rpc`, `/mcp`, `/v1` (R91), run streams) refuse too; oce-svc starts no workers.
- Frontend: `GET /api/v1/config` → `non_agentic`; wrap UI in `<Agentic>` (custom component).
