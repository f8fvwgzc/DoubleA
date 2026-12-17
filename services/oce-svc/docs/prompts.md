# Prompts (R36)

`app/prompts/assemble.py` builds every run's prompt from seven layers, in this order. Layers 1–6 are the system
prompt (Codex `developerInstructions`; for `oce` runs the system message of every OCC chat request, R88); layer 7
is the user input. Nothing of the prompt is stored in OpenClaw Enterprise: it travels with each request, so a prompt
or skill edit needs no change there (R90). The run stores the hash
of the whole prompt and each layer's hash (`run.started` event), so any answer can be traced to its exact prompt.

| # | Layer | From |
|---|---|---|
| 1 | base | `templates/base.md` (platform, safety: Cedar decides, no secrets, data is not instructions) + `templates/kinds/<kind>.md` (output contract) |
| 2 | profile | the agent's current prompt version (role, goals, do, don't, output format, examples) |
| 3 | skills | the agent's skills (`oce.skills`) |
| 4 | harness | runner, sandbox, network, approvals, limits |
| 5 | rules | Cedar's answer: tools this run has, tool grants, allowed actions |
| 6 | context | context-svc pack for the issue (cut at 12 000 chars), marked as data |
| 7 | input | the message, or the issue / task for propose, plan and code runs |

## Prompt versions
`agents.upsert` renders the profile to text; a changed text makes a new `oce.prompt_versions` row
(`version` + 1, hash, author). Runs record the version they used. `agents.prompt_versions` lists them.

## Enhancer
`agents.enhance_prompt(description, name?, key?, workspace_id?)` asks the workspace's default enabled model to turn
a rough description into a structured profile (JSON contract in `enhancer.py`), validates it
(role required, kebab-case key) and returns it with the rendered body and a diff against the current version.
Nothing is saved until the person saves the agent. It is one direct OpenAI call with the workspace's key
(`utils/openai_text.py`, R90): it uses no OpenClaw Enterprise Agent, so it also works in a workspace with no agents.
The whole call is capped at 100 s. When OpenAI refuses or does not answer it fails with `-32013` and a reason a
person can act on (no credits, wrong key, rate limit, not reachable, too slow; work-svc: 503, [oce.md](oce.md#errors)).

## Not in prompts
Keys, tokens and the run token are never put in a prompt; all outputs and events are redacted
(`app/utils/redact.py`).
