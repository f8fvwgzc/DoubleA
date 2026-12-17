# Plan U5 add-on — model router (R59, R43)

Hand-over from the U4 session (2026-12-16). The work-svc and frontend side is built there; the oce-svc side is
for the oce-svc (U5) session. Do not edit `services/work-svc/app/features/settings.py` or
`frontend/src/components/custom/org/` from the oce-svc side.

> **Superseded by R88 (2026-12-17):** the OpenClaw side below (`dw-*` providers, runtime files, key sync to OpenClaw,
> effort copies, the reconcile loop) was removed in R88 step 1. The router keeps the pick (`pick`, `route`);
> `models.sync` now bumps the Redis settings generation and returns `{"ok": true}`
> ([oce.md](../../../services/oce-svc/docs/oce.md#models), [R88 plan](r88-openclaw-enterprise.md)). The items below are history.

## What the user asked
Workspace admins configure OpenAI in **Organization settings**: base URL (default `https://api.openai.com/v1`) +
API key. Saving checks the key by listing models. The admin enables models released in the last 3 months, picks the
reasoning efforts each may use, and a default model. "All configured models only OpenClaw can use, no other model."
oce-svc is the **model router** when a user chats with an agent and when the Codex app-server gets a task.

## Contract (work-svc JSON-RPC, `POST :8100/rpc`, header `x-service-token` when `SERVICE_RPC_TOKEN` is set)
```
secrets.openai_key(workspace_id) → {
  "api_key": str | null,                 // null = this workspace has not configured OpenAI
  "base_url": "https://api.openai.com/v1",
  "models": [{"id": "<model id>", "efforts": ["low", "medium", "high"], "default_effort": "medium"}],
  "default_model": "<model id>" | null,
  "updated_at": ISO time | null
}
```
- Efforts come from the fixed set `none, minimal, low, medium, high, xhigh, max` (`max` added 2026-12-17); an empty list = no reasoning setting.
- A change writes a work-svc event: entity `workspace`, action `updated`, changes `{"settings": "openai_api_key"}`.
  Cache the answer briefly (about 60 s) or fetch it per run.
- Keys are never logged, returned to the browser or put in prompts.

## oce-svc checklist (suggested shape; the design is the oce-svc session's)
- [x] Router: every agent chat turn and every Codex app-server task gets (model, effort) from the enabled list. An
      agent profile, harness or request may ask for a model/effort; if it is not enabled, use `default_model` +
      its `default_effort` (or refuse clearly). Never send a model outside the list.
- [x] OpenClaw: provider configured with the workspace `base_url` + key, only the enabled models reachable (chat and
      the codex plugin).
- [x] Not configured (`api_key` null): dev falls back to `.env` (`OPENAI_API_KEY`, optional `OPENAI_BASE_URL`, an env
      model list); otherwise refuse agentic runs with "configure OpenAI in Organization settings".
      `NON_AGENTIC=TRUE` still refuses everything.
- [x] Record the model and effort used on each run (run record + events) so the UI can show them.
- [x] Tests: allowed model passes, disallowed model falls back or is refused, effort outside the list is dropped.

## Built (oce-svc, 2026-12-16)
- `app/utils/models.py`: `pick` (enabled model + effort, else `default_model` + its `default_effort`; efforts outside
  the list dropped; no efforts → none) and `route` (cache 60 s; no key → `.env` fallback `OPENAI_API_KEY`,
  `OPENAI_BASE_URL`, `OPENAI_MODELS`; neither → refused, JSON-RPC -32012 "configure OpenAI in Organization settings").
  `runs.start` refuses before queueing; the prompt enhancer uses the workspace default model too.
- (Superseded 2026-12-17 by "Key sync and chat effort" below: effort copies `dw-<ws>-<effort>`, 32-hex ids.)
- OpenClaw: one provider `dw-<ws>` per workspace (base URL, key by file SecretRef, enabled models only), per-model
  thinking = the admin's default effort (OpenClaw takes effort per model, not per call), `modelPolicy.allow` = enabled
  models. Files in `.data/openclaw/runtime/` (mounted read-only at `/run/doublea`, hot-applied); keys in `keys.json`
  (600). The container no longer gets `OPENAI_API_KEY`. Codex: `thread/start` model + `turn/start` effort from the
  route, key via `account/login/start`, `OPENAI_BASE_URL` for a custom base URL.
- Runs store `model` and `effort` (migration `9da941470e9c`); `run.started` carries them and `requested_model`.
- Tests: `services/oce-svc/tests/test_models.py`. Verified live: OpenClaw hot-applied `dw-env`, read the key file and
  reached OpenAI (401 with a fake key). Not verified: a real key (E2E).

## Key sync and chat effort on OpenClaw (2026-12-17, user: "Yes, fix them")
Found by the mapping review: a saved key reached OpenClaw only at the next run (60 s cache), Remove left `dw-<ws>` and
its key in OpenClaw, and OpenClaw chat runs ignored the chosen effort (the model's default was used).
- [x] `models.sync {workspace_id}` (oce-svc `app/features/model_sync.py`): re-reads the settings with no cache and
      rewrites the workspace's providers, or removes them and the key when it has no key. work-svc calls it after
      `events.commit` in `settings._audit` for `openai_api_key` (save, refresh, models, remove); best effort (15 s, a
      failure is logged by exception type only and the save stands); skipped when `NON_AGENTIC=TRUE`. User-approved
      edit of `settings.py` (outside the oce-svc side), kept to that one hook.
- [x] A run whose workspace has no key (`.env` fallback) also removes the workspace's providers; not when work-svc
      did not answer (`unknown`).
- [x] Effort: OpenResponses ignores `reasoning`, so each allowed effort gets a provider copy `dw-<ws>-<effort>`
      (same key) whose models think at that effort; runs send `x-openclaw-model: dw-<ws>-<effort>/<model>`. `none` is
      declared with `reasoningEffortMap: {off: "none"}` so it really sends `none`.
- [x] Provider id = the workspace id's 32 hex digits (was 12: a UUIDv7's creation millisecond, so two workspaces
      made in the same millisecond could share a key).
- [x] Tests: oce-svc `tests/test_models.py` (effort providers, none → off, drop only one workspace, work-svc down
      keeps the key, `models.sync` save/rotate/remove, provider ids); work-svc `tests/test_openai_push.py`.
- [x] Verified live: OpenClaw hot-applied the effort providers; a local capture server saw `reasoning.effort`
      high / none / low / default per provider; `models.sync` for the DoubleA workspace wrote its providers (no key
      in the answer). Not verified: a chat run with the real key. The running `make oce` (8102) predates the RPC:
      restart it so saves sync at once (until then the next run syncs).
- [x] Review round (wf_97f086ab-c01, 3 lenses + verifiers; 13 findings) fixed: a removed key now leaves OpenClaw
      even when the run is refused (no `.env` key) or no model is enabled (`drop_if_removed` in `route` and
      `runs.start`); oce-svc reconciles every held workspace at start and every 10 min (`model_sync.reconcile_loop`;
      legacy 12-hex ids dropped); a failed `secrets.openai_key` is not cached and refuses the run ("try again")
      instead of using the `.env` key; a read that raced a settings change is read again and a stale one never
      writes (`_gen`); runs wait until the files are SETTLE_S old even when they wrote nothing; the allow list is
      never `[]` (OpenClaw: any model) but `["dw-none/none"]` (checked live); the base provider holds only models
      without efforts; writes take a file lock across processes; docs and config comments updated.
- [ ] Open (design, pre-existing): one shared gateway and `modelPolicy` for all workspaces, so a console user (any
      workspace admin) sees and could use every workspace's providers. Options: console only for platform admins,
      a console agent with its own model policy, or a gateway per tenant. A session thinking override set in the
      console beats the effort copies (documented).
- Probe incident (2026-12-17 02:04, mine): while I checked the deny-all entry live, the admin removed and re-saved the
  key; my restore left `allow: []` for about 2 min. Repaired with `models.sync`; no live files hand-edited since.
- [x] User report 2026-12-17 ("openclaw cannot use that openai api key", chat and Improve fail): the key does reach
      OpenClaw; OpenAI refuses it with `insufficient_quota` ("You have no credits remaining"), then OpenClaw pauses the
      key ~10 min and Improve showed only "openclaw 500: internal error". Fixed the messages: `explain` adds what to
      do (credits, wrong key, the pause), Improve streams to get the reason. Verified live with a throwaway provider
      and a fake "no credits" upstream. Needs the user: add credits to the OpenAI account.
- [x] Review round 2 (wf_ed606027-f6d, 2 lenses + verifiers; 11 findings, all fixed): the settings generation is
      shared by all oce-svc processes (`gens.json`, bumped by `models.sync`; a cache or a write from older settings is
      not used, Stale → the run is routed again); the settle wait is capped at 2 s; reconcile retries every 5 s
      (doubling) while work-svc is down and keeps `dw-env` in step with `.env`; "work-svc did not answer" is `-32013`
      (work-svc 503); `models.sync` with a bad id is `-32602`; docs-site model router pages (EN, JA), config comment.
      Tests: oce-svc 89, work-svc 257.
