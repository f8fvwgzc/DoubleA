# GitHub App (R34)

One GitHub App installation per workspace. Used by context-svc (read: snapshots, R28) and oce-svc (Codex: branch + PR).

## Set it (UI → F5 → work-svc)
1. Organization (sidebar, workspace admins only, R58) → GitHub App: App ID, optional Installation ID, private key.
2. Browser → F5 ingress → work-svc `PUT /api/v1/workspaces/{ws}/settings/github-app` (Cedar `settings.manage`);
   `DELETE /settings/github_app` removes it. The PEM is validated before saving.
3. work-svc stores it Fernet-encrypted (`SECRETS_KEY` from env; Key Vault on Azure later). `GET /settings` returns
   only `set`, a hint, `app_id`, `installation_id`, `updated_at` — never the key.

## Use it (tokens, never the key)
- work-svc mints a short-lived **installation token** (app JWT → `POST /app/installations/{id}/access_tokens`)
  scoped to the repos and permissions a job needs:
  - context-svc: `contents: read` — RPC `secrets.github_token(workspace_id, full_name, access="read")` →
    `{token, expires_at}`, scoped to that one repository, cached until 5 min before expiry (`app/utils/github.py`).
  - oce-svc code run: `contents: write`, `pull_requests: write` for that one repository. oce-svc asks at run time
    with `secrets.run_credentials(run_token, repository_id)`; work-svc checks Cedar `tool.fs_write` on the run's
    project and that the repository belongs to the project's team.
- The token **never enters the Codex sandbox**: oce-svc clones, commits, pushes and opens the PR on the host (git
  auth by `GIT_CONFIG_*` env, never in a URL or on disk), keeps it in memory only, redacts it from every event and
  log. Codex only edits files. Branch `agent/<agent-key>/<issue-identifier>`; pushing the default branch is refused
  by oce-svc (and by branch protection). Without a repository the run delivers a patch artifact.
- Which repo belongs to which project: the `repositories` table (U4). Repo writes need Cedar `tools.write` on that project.

## Local dev and later
- Dev fallback in root `.env`: `GITHUB_APP_ID`, `GITHUB_APP_INSTALLATION_ID`, `GITHUB_APP_PRIVATE_KEY_PATH`
  (a file outside git). Used when the workspace has no saved settings.
- k8s later: Secret `doublea-github-app` (or Key Vault CSI) with the same names.
- Built (U4): context-svc only ever sees tokens; `secrets.github_app` (which returned the key) was removed.
