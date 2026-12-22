# Codex app-server

Checked 2026-12-16. Wire shapes below come from `codex app-server generate-json-schema` run on the pinned binary
(not from prose docs), so they are exact for this version.

## Version (pinned)
| What | Value |
|---|---|
| Binary | `codex-cli 0.177.4`, from npm `@openai/codex@$(CODEX_VERSION)` installed inside the sandbox image (R88), at `/usr/local/bin/codex` |
| Latest on npm | `@openai/codex@0.178.0` (2026-12-16). We pin 0.177.4 (`CODEX_VERSION`); the wire shapes below are for it. No global install on the host. |
| Transport | stdio, newline-delimited JSON (`codex app-server`, default `--listen stdio://`) |

Regenerate the schema after an upgrade:
`docker run --rm --network none -v $PWD/out:/out doublea-sandbox:<codex version> codex app-server generate-json-schema --out /out`

## How oce-svc runs it (one container per code run)
- Per run: oce-svc makes the run folder on the host (`.data/oce-runs/<run_id>`, or a task thread's folder, below),
  clones the repo into `repo/` there (on the host: the GitHub token never enters the container) and writes
  `.codex/config.toml`, then starts `docker run -i --rm --name oce-run-<run_id> … doublea-sandbox:<codex version>
  codex app-server` (`runners/sandbox.py`). The container sees four parts of that folder, like a sandbox Pod: `repo` and
  `.codex` (writable), `repo/.git` and `.marketplaces` (read-only). Secrets travel as `-e NAME` (value from oce-svc's
  env, never on the command line). `CODEX_CMD` in settings swaps the command (tests).
- Image `doublea-sandbox` (`infra/local/sandbox/Dockerfile`, `make sandbox-image`): Codex from npm
  `@openai/codex@$(CODEX_VERSION)` (R88) **plus the bubblewrap it ships** (`/usr/local/bin/codex-resources/bwrap`;
  Codex looks for it next to its own binary), Debian toolchains, user `agent` (uid 1000).
- On Linux a mounted folder keeps its owner. When oce-svc runs as another user than 1000, the container gets
  `--user <uid>:<gid>` of oce-svc, `HOME=/home/agent` and a home of that user. When oce-svc runs as root, it gives the
  mounted parts of the run's folder to uid 1000 before each start; the sandbox never runs as root. Tested by unit tests
  only, not on a Linux host.

### Two walls (R87)
| Wall | What |
|---|---|
| Container | `--cap-drop ALL`, `no-new-privileges`, `--read-only` image with tmpfs `/tmp` and `/home/agent`, 2 CPUs, 4 GB, 1024 pids, seccomp `infra/local/sandbox/seccomp.json` |
| Codex's own sandbox | bubblewrap per command: writes only in `/work/repo` (and `/tmp`), the rest read-only, network per harness (`networkAccess`) |

Docker's default seccomp blocks user namespaces, so bubblewrap could not start and **every command failed**
(checked 2026-12-17). `seccomp.json` = allow by default, then block what Docker's default blocks (bpf, keyctl,
kexec, module loading, perf, userfaultfd, io_uring, open_by_handle_at, the new mount API, …) while allowing what
bubblewrap needs (`clone`/`unshare` with namespaces, `mount`, `umount2`, `pivot_root`, `setns`); `clone3` → ENOSYS
like Docker. Checked live on Docker Desktop (linuxkit 6.12): `Seccomp: 2`, `bpf` refused, a write in the repo works,
a write in `$HOME` is refused, network is closed.

A command that a person approved runs outside Codex's own sandbox, and oce-svc runs git in the checkout afterwards.
So `.git` is a read-only mount, and for a control namespace's task (`runners/workspace.py`) oce-svc writes
`.git/config` anew from `checkout.json` (beside the checkout, not mounted) before each use: a filter or a push address
in it would be a command on the host. Checked live with 0.177.4 on 2026-12-20: Codex starts and works with these mounts,
`git log` and `git status` work, `git add` and `git commit` are refused (oce-svc commits).

### What one run may take (R91)
| Limit | Where |
|---|---|
| CPU and memory: the sandbox's, at most `SANDBOX_MAX_CPUS`, `SANDBOX_MAX_MEMORY` | `control/catalog.py` (422 above it) |
| Its folder, in a control namespace: `SANDBOX_DISK` (5g), looked at every 20 s; a run that makes it grow above ends as `failed` | `runners/disk.py` |
| Live command output: in pieces of 4,000 characters; after 2,000,000 per run no more is sent, the command goes on | `runners/codex.py` |
| The live `diff`: once per second, and the last one at the end of the turn | `runners/codex.py` |
| Tool calls: 8 at once, the next gets 429 | `features/mcp.py` |

On Kubernetes all checkouts share one volume. When less than 15 % of it is free (bytes or
inodes) and the checkouts are a part of that worth deleting, finished work is deleted before its `OCE_TASK_KEEP_DAYS`, failed groups last; below 3 % nothing new
starts. All sandboxes of a node together may have 16,384 processes.

### The model proxy (sandbox Pods)
A Pod calls `/sandbox/openai/v1` with its run's key (`features/model_proxy.py`). oce-svc lets through the run's own model
only, tools of the types `function`, `custom`, `local_shell`, `namespace` (of these) and `tool_search` with
`execution: client`, and images and files as `data:` URLs only; anything else is 400. The hosted `web_search` is refused
for every agent: an agent's own `web_search` goes through `/mcp`, where the authz-svc is asked and the call is counted.
Codex 0.177.4 puts tools in `tools`, or for `gpt-5.6-terra` in an `additional_tools` item of `input`: both are checked
(recorded from the image, 2026-12-20).

`approval: on-request` is sent as `untrusted` from a Pod. Checked with the app-server of 0.160.0 and a fake model on
2026-12-22, with `danger-full-access` and `externalSandbox`: with `on-request` a `touch` and a patch ran unasked, with
`untrusted` both asked first.

`thread/start` and `thread/resume` also carry `config: {"web_search": "disabled"}`: Codex trusts the repository's own
`.codex/config.toml` and would else let it turn the hosted search on, and the proxy then refuses every model call.
Rules (`.codex/rules/*.rules`) can let a command run unasked. oce-svc deletes those of `CODEX_HOME` before each start.
Codex also follows what stands in the repository's own `.codex`, with every `approval` (both checked with 0.160.0,
2026-12-22), and has no switch for that alone. So a control namespace's task whose sandbox asks (`on-request`,
`every-write`) ends before Codex starts when the checkout has `.codex/rules`, `config.toml`, `hooks` or `hooks.json`
(`codex.own_rules`). With `never` nobody would be asked anyway.

### Per-run `config.toml`
```toml
cli_auth_credentials_store = "ephemeral"   # the OpenAI key stays in memory: no auth.json in the folder
web_search = "disabled"                    # search goes through the DoubleA web_search tool (Cedar + run events)
openai_base_url = "https://…/v1"           # only for a non-default base URL: Codex 0.177 ignores OPENAI_BASE_URL
[mcp_servers.doublea]
url = "http://host.docker.internal:8102/mcp"
bearer_token_env_var = "DOUBLEA_MCP_KEY"
```

### Plugins (R91)
oce-svc clones a marketplace once per run for each address and ref, and calls `marketplace/add` once for it, then
`plugin/install` for each plugin. Codex refuses a second folder with the same marketplace name (checked with the
app-server of 0.160.0, 2026-12-22), so two sources with one name fail the run with both plugin keys in the error.

### Task threads (R87)
A run with `trigger.thread` (a task id, or an issue id) works in `.data/oce-runs/threads/<ws>/<thread>/`, which
outlives the run: the clone with its `agent/<key>/<ENG-12.3>` branch (base in `git config doublea.base`) and Codex's
session files (`thread/start` with `ephemeral: false`). The next run on that thread finds the last run's
`thread_id`, calls `thread/resume` and sends **only the person's message**; if the session files are gone it starts
a new thread on the same branch with the whole task. A later push reuses the branch's open PR. oce-svc refuses a
second live code run on one thread (`-32009`, `data.run_id`), so work-svc steers that run instead. Checked live with
the real image and a local fake model: two turns in two containers, the second request carried the first turn.
One-off runs (no thread) stay `ephemeral: true` in `.data/oce-runs/<run_id>`.

## Protocol (JSON-RPC 2.0 without the `"jsonrpc"` field)
```
→ {"id":0,"method":"initialize","params":{"clientInfo":{"name":"doublea_oce","title":"DoubleA oce-svc","version":"0.2.0"}}}
→ {"method":"initialized","params":{}}
→ {"id":1,"method":"account/login/start","params":{"type":"apiKey","apiKey":"sk-..."}}
→ {"id":2,"method":"thread/start","params":{"cwd":"/work/<run>/repo","model":"gpt-5.4","approvalPolicy":"untrusted",
    "sandbox":"workspace-write","baseInstructions":null,"developerInstructions":"<assembled prompt>","ephemeral":true}}
← {"id":2,"result":{"thread":{"id":"thr_..."}, ...}}
→ {"id":3,"method":"turn/start","params":{"threadId":"thr_...","input":[{"type":"text","text":"<task>"}],
    "sandboxPolicy":{"type":"workspaceWrite","writableRoots":["/work/<run>/repo"],"networkAccess":false},"effort":"medium"}}
← notifications ... then {"method":"turn/completed","params":{"threadId":"...","turn":{"id":"...","status":"completed"}}}
→ {"id":9,"method":"turn/interrupt","params":{"threadId":"...","turnId":"..."}}     (cancel)
```

| Item | Exact values (0.177.4) |
|---|---|
| `approvalPolicy` (`AskForApproval`) | `"untrusted"`, `"on-request"`, `"never"`, or `{"granular":{...}}` (there is no `on-failure`) |
| `sandbox` (`SandboxMode`) | `"read-only"`, `"workspace-write"`, `"danger-full-access"` |
| `sandboxPolicy.type` (turn) | `readOnly`, `workspaceWrite` (`writableRoots`, `networkAccess`), `dangerFullAccess`, `externalSandbox` |
| `ThreadStartParams` | `approvalPolicy, approvalsReviewer, baseInstructions, config (object), cwd, developerInstructions, ephemeral, model, modelProvider, sandbox, serviceName, serviceTier, ...` |
| `TurnStartParams` | required `threadId`, `input`; optional `approvalPolicy, cwd, effort, model, outputSchema, sandboxPolicy, summary, ...` |
| login | `account/login/start` `{"type":"apiKey","apiKey":"..."}` |

Notifications we read:
| Method | Params |
|---|---|
| `item/agentMessage/delta` | `{threadId, turnId, itemId, delta}` → event `delta` |
| `item/started`, `item/completed` | `{threadId, turnId, item}`; `item.type` in `agentMessage`, `commandExecution`, `fileChange`, `mcpToolCall`, `reasoning`, ... (`item/completed` is authoritative) |
| `turn/completed` | `{threadId, turn}`; `turn.status` = `completed` / `interrupted` / `failed` (+ `turn.error`) |
| `error` | `{error, threadId, turnId, willRetry}` |

Server → client requests (we must answer each one, by `id`):
| Method | Answer |
|---|---|
| `item/commandExecution/requestApproval` | `{"decision": "accept" \| "acceptForSession" \| "decline" \| "cancel"}` |
| `item/fileChange/requestApproval` | `{"decision": "accept" \| "acceptForSession" \| "decline" \| "cancel"}` |
| anything else (`item/tool/requestUserInput`, `mcpServer/elicitation/request`, `item/permissions/requestApproval`, ...) | JSON-RPC error `-32601` (we do not support it) |

## Tools for Codex: MCP
The `[mcp_servers.doublea]` entry of the per-run `config.toml` (above). `DOUBLEA_MCP_KEY` is a random per-run bridge key minted by oce-svc; `/mcp` maps it to the run, so the tools and the
agent identity come from the run, not from the caller ([runs.md](runs.md#tools)).

## Harness → Codex
| Harness field | Codex |
|---|---|
| `sandbox` `read-only` / `workspace-write` | `sandbox` + turn `sandboxPolicy` (`readOnly` / `workspaceWrite`, writable root = the run's repo dir) |
| `network` `off` / `on` | `sandboxPolicy.networkAccess` |
| `approval` `every-write` / `on-request` / `never` | `approvalPolicy` `untrusted` / `on-request` / `never`; in a sandbox Pod `on-request` is `untrusted` too (above) |
| `model`, `reasoning_effort` | `thread/start.model` (provider prefix `openai/` stripped), `turn/start.effort` |
| `timeout_s` | oce-svc interrupts the turn, then kills the process |

## Sources
`learn.chatgpt.com/docs/app-server.md` (redirect from developers.openai.com/codex/app-server),
`learn.chatgpt.com/docs/extend/mcp`, `raw.githubusercontent.com/openai/codex/main/codex-rs/app-server/README.md`,
`registry.npmjs.org/@openai/codex/latest`, and the generated JSON schema of codex 0.177.4.
