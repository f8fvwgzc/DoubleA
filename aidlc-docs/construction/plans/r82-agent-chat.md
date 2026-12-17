# Plan R82 — Agent chat page; agent setup on /organization

Requirement: R82 in [requirements.md](../../inception/requirements.md). Backend contract: the R82 backend session
(work-svc `features/agent_chats.py`, `agent_models.py`, `voice.py`, `schemas/agent_chat.py`).

## Backend (work-svc + oce-svc) — done 2026-12-17
- [x] Tables `agent_chats`, `agent_chat_messages`, `agent_chat_attachments` (migration `c845e4efef6e`, models
      `models/agent_chats.py`); private to the creator (404 for everyone else, admins too); `number` per person
- [x] Routes `features/agent_chats.py`: list (pinned first), get by id / by number, PATCH, PUT pins, DELETE,
      `POST /chat-attachments` (20 MB, same blob store, not indexed); changes on the owner's user channel
- [x] `/chat` (`features/chat_turn.py`): `chat_id` (new chat titled from the first message), model/effort (R59),
      skills, approval, scope (team/project/**iteration**, R84), issue/task, attachments; `started` carries `chat`;
      new `approval` frame; agent reply filled when the run ends; old `conversation_id` kept
- [x] `GET /models` (`features/agent_models.py`, settings helpers imported, settings.py untouched)
- [x] Skill registry typed (`features/agent_skills.py`, `SkillIn`/`SkillOut`), `DELETE /skills/{key}`; oce
      `skills.delete`
- [x] Voice (`features/voice.py`): `transcribe` (gpt-transcribe, ≤ 25 MB, `languages`), `realtime` (ephemeral
      secret from `/v1/realtime/client_secrets`, gpt-realtime-2.1, voice marin, `ask_agent` tool, no-store); key
      never returned or logged; no key → 400
- [x] oce-svc: chat tool approvals (`runners/approval.py`: `ask` waits before `issues_comment` / `artifacts_save`,
      `auto` stays inside Cedar), chat input (scope, task, files) in the prompt, chat skills merged
- [x] Tests: work-svc 200, oce-svc 53 green; live curl on own servers for every route (privacy, validation, pins,
      files, skills, voice on a fake OpenAI, NON_AGENTIC 403)
- [ ] A real `approval` frame from a running chat (needs OpenClaw + OpenAI; unit-tested only) (superseded by R88:
      chat runs now wait for OpenClaw Enterprise, not connected yet)

## Frontend
- [x] Shared chat store (`lib/chat/types.ts`, `store.ts`, `send.ts`, `open.ts`): chats, pins, per-workspace draft
      settings, streaming `/chat` (`started`, `delta`, `approval`, `done`, `error`), Stop note
- [x] `/agent` and `/agent/:convoId` (R85; was `/agents`, which now redirects): resizable list (Pinned with drag and drop and keyboard, Recent), row subtitle
      (issue or task · project), home heading, one composer across home and chat
- [x] Composer: attach, approval mode, model + effort, mic, live voice, scope breadcrumb, skills, agent
- [x] Voice: voice note (`/agentic/voice/transcribe`), live voice (`/agentic/voice/realtime`, WebRTC, `ask_agent`
      through `/chat`), session kept per chat across hand-offs and navigation
- [x] Side panel on the shared store; open state in `lib/chat/open.ts` so the panel is lazy-loaded
- [x] `/organization`: agents (ask, proposals, new / edit / disable, recent runs) and the skill registry
- [x] Review (2 reviewers, 43 findings) and fixes, verified
- [x] After the backend and `npm run api:sync`: chats, pins and messages from `/agentic/agent-chats` (`chat_id`,
      `started.chat`, `by-number`), models from `GET /agentic/models` for everyone, realtime `agent_chat` frames,
      voice session per saved chat, transcribe with the UI language as a hint
- [x] Click-through on :5173: send (chat saved, URL → /agent/1, run linked, error shown), reload loads it back,
      pin persists, scope menu opens, /organization shows agents, skills and the OpenAI key
- [ ] A real reply, approval card, voice note and live voice: the workspace's OpenAI account has no credits (superseded by R88: chat replies also wait for OpenClaw Enterprise, not connected yet)
      ("You have no credits remaining"), so OpenAI answers nothing yet
- [x] R85 rename: `/agent`, `/agent/:convoId`, redirects from `/agents…`; side panel reads the task from
      `/issue/:id/task/:task` or `?task=`
- [ ] R85: the run drawer's `?run=` (R79) in the path — needs the user's choice (a run page or keep the drawer)
- [x] Review 2 (34 findings, 32 confirmed) and the previous verifier's 7 open items: fixed by three fixers and checked
      by a verifier (36 of 39 fixed); the rest fixed here (Retry states, Stop timeout, pin order, pill focus)
- [x] Live voice posts its SDP to the server's `calls_url` (the workspace's OpenAI base)
- [x] `lib/realtime/connection.ts`: on `ready` after a gap calls `chatsStale(ws)` (done by the frontend handler)
