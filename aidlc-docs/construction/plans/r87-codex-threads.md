# Plan R87 — Codex as a member, task threads, a real sandbox, web search

Requirement: R87 in [requirements.md](../../inception/requirements.md). Builds on R54 (code runs), R82 (chat), R86
(agent AND person). Docs: [codex.md](../../../services/oce-svc/docs/codex.md), [runs.md](../../../services/oce-svc/docs/runs.md),
[specs/api.md](../../../specs/api.md) "Codex task threads".

## Sandbox (found broken 2026-12-17: every command in a code run failed)
- [x] Image ships Codex's bundled bubblewrap (`codex-resources/bwrap` next to `codex`); `make sandbox-image`
- [x] `infra/local/sandbox/seccomp.json`: Docker's blocked list kept, user namespaces allowed for bubblewrap
- [x] Container: `--cap-drop ALL`, `--read-only` + tmpfs `/tmp`, `/home/agent`, `no-new-privileges`
- [x] Checked on the real image: Seccomp 2, bpf refused, repo write ok, `$HOME` write refused, network closed
- [x] Per-run config: key in memory only (`cli_auth_credentials_store = "ephemeral"`), `web_search = "disabled"`,
      `openai_base_url` for custom base URLs (Codex 0.177 ignores the `OPENAI_BASE_URL` env)

## Task threads
- [x] oce-svc: `trigger.thread` → folder `.data/oce-runs/threads/<ws>/<thread>` kept; `thread/resume` with only the
      new message; new thread on the same branch if the session is gone; PR reused; one live run per thread
- [x] oce-svc `runs.list thread=`; `runs.start` refuses a busy thread (`-32009`, `data.run_id`)
- [x] work-svc `features/codex_threads.py`: `GET/POST …/tasks|issues/{id}/codex-thread[/messages]` (steer or resume)
- [x] Assigning an issue or task to a code agent starts its run (people only; best effort); `execute` uses the thread
- [x] Checked live with the real image + a local fake model: two turns in two containers, turn 2 carried turn 1

## Web search
- [x] `web_search` tool (oce-svc `features/web_tools.py`): OpenAI hosted search with the workspace key, Cedar
      `tool.web_search`, `{answer, sources, searches}`, short errors without the key; OpenClaw and Codex both get it
      (superseded by R88: OpenClaw is removed; Codex gets it, `oce` runs once OpenClaw Enterprise is connected)

## Checks
- [x] Tests: work-svc 272, oce-svc 104 green (new: test_codex_threads x2, test_web_tools, sandbox command)
- [x] Live on :8100: thread routes listed, GET thread for ENG-1 / ENG-1.1 → 200 empty, unknown task → 404
- [ ] A real code run end to end (the workspace OpenAI account has no credits; a run on the GitHub repo would push)
- [ ] Frontend: the task's Codex thread panel (conversation, send box, live stream) after `npm run api:sync`
- [ ] Clean up thread folders when a task is done or deleted
