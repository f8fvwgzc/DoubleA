# OCE API: use OpenClaw Enterprise and Codex from any service

One document for everything: deploy it, configure it, call it. The call reference at the end is written from the code.

**oce-svc** is the adapter in front of **OpenClaw Enterprise (OCE)** and **Codex**. Your services call one HTTP API, `/v1`.
OCE itself runs from its published images, unchanged.

| You want | Use |
|---|---|
| **Ask** an agent a question | [Mode 1: ask](#ask) → OCE answers |
| **Assign tasks** taskA … taskN that depend on each other | [Mode 2: tasks](#tasks) → Codex works in sandboxes |
| Let agents **reach people first**: Slack, Google Chat, your service | [Mode 3: proactive](#proactive) |
| One place per team or project; workspace, team, project, issue, task | [Namespaces](#namespaces), [Your structure](#your-structure) |
| Try everything on one computer | [One computer](#one-computer) |
| Set the OpenAI key | [OpenAI](#openai) |
| Create agents, skills, Codex plugins, sandboxes | [Agents](#agents), [Skills](#skills), [Plugins](#plugins), [Sandboxes](#sandboxes) |
| Let agents call your services | [Services](#services) |
| Let your authz-svc decide what agents may do | [authz-svc](#authz-svc) |
| Open the OCE Console | [Console](#console) |

```
your services ──x-api-key──▶ oce-svc /v1 ──┬─▶ OpenClaw Enterprise   (mode 1: ask, Console)
                                           ├─▶ Codex in a sandbox Pod (mode 2: tasks)
                                           ├─▶ your authz-svc         (may this agent do that?)
                                           ├─▶ your services          (tools of the agents)
                                           ├─▶ Slack, Google Chat, your webhook (mode 3: agents tell you)
                                           └─▶ OpenAI
```

## Quick start

`$URL` is `http://oce-svc.oce-svc.svc:8102/v1` in the cluster, `http://127.0.0.1:8102/v1` in development.
`$ADMIN` is `OCE_ADMIN_KEY`.

```bash
# 1. Is everything there?
curl -s $URL/status -H "x-api-key: $ADMIN"

# 2. A namespace with its OpenAI key and an agent
curl -s $URL/namespaces -H "x-api-key: $ADMIN" -H "content-type: application/json" \
  -d '{"key":"demo","name":"Demo","openai":{"api_key":"sk-your-key"}}'
curl -s -X PUT $URL/namespaces/demo/agents/coder -H "x-api-key: $ADMIN" -H "content-type: application/json" \
  -d '{"name":"Coder","instructions":"You change code as the task says and run its tests."}'

# 3. A key for your service. The answer shows it once.
curl -s $URL/clients -H "x-api-key: $ADMIN" -H "content-type: application/json" \
  -d '{"name":"shop","scopes":["run"],"namespaces":["demo"]}'

# 4. Mode 1: ask, and wait up to 60 s for the answer
curl -s $URL/namespaces/demo/agents/coder/ask -H "x-api-key: $KEY" -H "content-type: application/json" \
  -d '{"message":"What can you do?","wait_s":60}'

# 5. Mode 2: three tasks; two run at the same time, the third waits for both
curl -s $URL/namespaces/demo/task-groups -H "x-api-key: $KEY" -H "content-type: application/json" -d '{
  "name":"ISSUE-7","tasks":[
    {"key":"task-a","title":"API","instructions":"Write api.py","agent":"coder"},
    {"key":"task-b","title":"Page","instructions":"Write page.html","agent":"coder"},
    {"key":"task-c","title":"Join","instructions":"Connect both","agent":"coder","depends_on":["task-a","task-b"]}]}'

# 6. Mode 3: the agent comes to you. A Slack channel, and a question that is asked every working day
curl -s -X PUT $URL/namespaces/demo/channels/team -H "x-api-key: $ADMIN" -H "content-type: application/json" \
  -d '{"kind":"slack","secret":"xoxb-your-bot-token","to":"C0123456789","events":["task.review_needed","group.finished"]}'
curl -s -X PUT $URL/namespaces/demo/schedules/morning -H "x-api-key: $ADMIN" -H "content-type: application/json" \
  -d '{"agent":"coder","message":"What needs attention today?","cron":"0 9 * * mon-fri","channels":["team"]}'
```

`$KEY` is the `key` from step 3. Tasks without a `sandbox` have no internet; see [Sandboxes](#sandboxes) for one that may
install packages.

## Deploy

One command installs everything **already configured**: the published OCE images, its Console, Postgres, Redis, oce-svc,
all keys, and what your [bootstrap file](#bootstrap) names. Nobody has to click anything first.

**You need**

- Kubernetes 1.35 or newer with IPv4, a default StorageClass, about 8 GiB of free memory, and a network plugin that
  enforces NetworkPolicies (`up` tests this).
- Services of type LoadBalancer that get an address (a cloud, MetalLB, …), or your own ingress with `OCE_EDGE=none`.
- A domain where you can point `console.<domain>` and `*.agents.<domain>` to that address.
- On your computer: this repository, Docker, `git`, `uv`, and `make oce-tools` (kubectl and helm, into this folder only).

**1. Build and push your two images**, for the processor of your nodes (`kubectl get nodes -L kubernetes.io/arch`):

```bash
make oce-svc-image IMAGE=registry.example.com/oce-svc:1 PLATFORM=linux/amd64
```

```bash
make sandbox-image PLATFORM=linux/amd64
```

```bash
docker tag doublea-sandbox:0.177.4 registry.example.com/doublea-sandbox:0.177.4
```

```bash
docker push registry.example.com/oce-svc:1
```

```bash
docker push registry.example.com/doublea-sandbox:0.177.4
```

**2. Write `oce-k8s.env`** in the repository's root (git ignores it):

```ini
KUBE_CONTEXT=my-cluster
OCE_DOMAIN=oce.example.com
OCE_ADMIN_EMAIL=admin@example.com
OCE_SVC_IMAGE=registry.example.com/oce-svc:1
SANDBOX_IMAGE=registry.example.com/doublea-sandbox:0.177.4
OPENAI_API_KEY=sk-your-key
```

**3. Install:**

```bash
make oce-k8s CMD=up
```

**4. Point both DNS names** to the address that `up` prints. Until they do, `up` ends with `FAIL  Console`; then run:

```bash
make oce-k8s CMD=check
```

`up` ends with a check of the API, the bootstrap file, the walls of the sandboxes and a real sign-in at the Console, and
prints how to read the two passwords. Run it again after any change, or when it stopped half way: what is in place stays.

| Command | Does |
|---|---|
| `make oce-k8s CMD=up` | install, repair, or apply changed settings |
| `make oce-k8s CMD=upgrade` | the same, and OCE moves to the version that this repository was tested with now (`git pull` first), or the newest of `OCE_CHANNEL` |
| `make oce-k8s CMD=check` | API, bootstrap file, sandbox walls and Console sign-in |
| `make oce-k8s CMD=key` | renew the [service key](#service-key) when it ends within 60 days |
| `make oce-k8s CMD=ca` | write the Console's own CA certificate (only without `OCE_TLS_ISSUER`) |
| `make oce-k8s CMD=render` | print the manifests of oce-svc and its data for Git or Argo CD, without Secrets |

### Inputs

In `oce-k8s.env` or the environment, which wins. A value that contains ` #` needs quotes. The cluster notes them, so a run
from another computer needs `KUBE_CONTEXT` only, and secrets that change. `NAME=` with nothing after it: the default again.

| Name | Default | Meaning |
|---|---|---|
| `KUBE_CONTEXT` | **required** | which cluster, as `kubectl config get-contexts` names it |
| `OCE_DOMAIN` | **required** | the Console is `console.<it>`; agents get `*.agents.<it>` |
| `OCE_ADMIN_EMAIL` | **required** | the Console's first administrator. Fixed after the first start |
| `OPENAI_API_KEY` | | for the bootstrap file; or set it later through the API |
| `OCE_CHANNEL` | the version that this repository was tested with | `sha-<commit>` takes another version of OCE's images, `latest` the newest. `latest` changes every day and can need a newer oce-svc. The exact digests are pinned in the cluster |
| `OCE_SVC_IMAGE`, `SANDBOX_IMAGE` | local names | your two images, with a tag or a digest |
| `OCE_SVC_PULL_SECRET`, `SANDBOX_PULL_SECRET` | | Secret in `oce-svc` for a private registry. Make it first; `up` prints the command |
| `OCE_SVC_MEMORY` | `2Gi` | memory limit of one oce-svc instance |
| `OCE_BOOTSTRAP` | the one in the cluster; at first the example in `manifests/base` | your bootstrap file |
| `OCE_TLS_ISSUER` | own CA | a cert-manager ClusterIssuer that exists and has a DNS-01 solver, because one name is a wildcard |
| `OCE_HTTPS_PORT` | `443` | when the Console is reached on another port |
| `OCE_SVC_REPLICAS` | `1` | 2 or more need `OCE_RUNS_STORAGE_CLASS`. **Choose before the first install**: a volume cannot change its kind. `up` says how to move later |
| `OCE_RUNS_STORAGE_CLASS` | the default class | storage for checkouts; with several replicas a class with ReadWriteMany (NFS, EFS, Filestore, CephFS) |
| `OCE_RUNS_SIZE` | `20Gi` | its size; small repositories only. It can grow when the class allows it, never shrink |
| `OCE_STORAGE_CLASS` | the default class | storage for OCE's agents |
| `OCE_DATA` | `bundled` | `external`: [your own databases](#your-own-databases) |
| `OCE_PLATFORM` | `install` | `skip`: never install cert-manager and Envoy Gateway. What is there is used anyway |
| `OCE_EDGE` | `gateway` | `none`: [your own ingress](#your-own-ingress) serves the Console |
| `OCE_POD_CIDRS` | found on kubeadm, k3s, RKE2 | the range of **all** Pods, e.g. `10.244.0.0/16`. Clouds do not tell it: `up` asks for it |
| `OCE_SANDBOX_DENY_CIDRS` | | more addresses that a sandbox with `network: on` must not reach, e.g. a public range of your company. Nodes with public addresses: `up` adds those that exist; run it again after adding a node, or name their range here |
| `OCE_DNS_CIDRS` | | the address of a DNS cache on your nodes, when it is not the usual `169.254.20.10/32` |
| `OCE_AGENT_NODES`, `OCE_CONTROL_NODES` | `kubernetes.io/os=linux` | a node label `name=value` for OCE's agents and control plane |
| `OCE_PODS_PER_NAMESPACE` | `20` | Pod quota of each OCE Namespace |
| `OCE_INSTALLATION_NAME`, `OCE_CLUSTER_NAME` | `openclaw-enterprise`, `oce` | names that OCE shows |
| `OCE_CHANGE` | | `OCE_DOMAIN` or `OCE_DATA`: yes, I mean to change this one on an installation that is in use |
| `OCE_BACKUP_DONE` | | `yes`: your own databases are backed up, go on with `upgrade` |

Every setting of oce-svc in [Settings](#settings) marked ⚙ can stand in the same file.

### Your own databases

`OCE_DATA=external` takes Postgres 17 or newer and Redis. Prepare Postgres as its administrator:

```sql
CREATE ROLE oce LOGIN PASSWORD '…';
CREATE ROLE occ_app LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS PASSWORD '…';
CREATE ROLE occ_migrator LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS PASSWORD '…';
GRANT oce, occ_migrator TO CURRENT_USER;  -- managed databases: their administrator is no superuser
CREATE DATABASE oce;
CREATE DATABASE occ;
GRANT CREATE ON DATABASE occ TO occ_migrator;
-- in database oce:
CREATE SCHEMA oce AUTHORIZATION oce;
-- in database occ:
CREATE SCHEMA occ AUTHORIZATION occ_migrator;
CREATE SCHEMA drizzle AUTHORIZATION occ_migrator;
```

The role names `occ_app` and `occ_migrator` are fixed. Then add to `oce-k8s.env`:

```ini
OCE_DATA=external
OCE_DATABASE_URL=postgresql+asyncpg://oce:…@db.example.com:5432/oce
OCE_REDIS_URL=rediss://:…@redis.example.com:6379/0
OCC_APPLICATION_URL=postgresql://occ_app:…@db.example.com:5432/occ
OCC_MIGRATION_URL=postgresql://occ_migrator:…@db.example.com:5432/occ
OCC_DATABASE_CIDRS=10.0.3.7/32
```

- `OCC_DATABASE_CIDRS`: the IPv4 addresses of Postgres, each with `/32`, separated by commas.
- **A database that asks for TLS** (RDS, Cloud SQL and Azure do): OCE always checks the certificate, so give the CA
  bundle of your provider, or your own: `OCE_DATABASE_CA_FILE=./db-ca.pem`, and at the end of both OCC addresses
  `?sslmode=verify-full&sslrootcert=/etc/openclaw/database-ca/ca.pem`, of `OCE_DATABASE_URL` `?ssl=verify-full`.
- `up` tests OCE's database before the first start, from inside the cluster and as OCE connects. A changed address or password: change it here and run `up`.
- Redis must not evict (`maxmemory-policy noeviction`): the queue and the locks are in it.
- Moving from the bundled databases copies nothing: do that yourself while oce-svc and OCE are stopped.

### Your own ingress

With `OCE_EDGE=none` send `console.<domain>` and `*.agents.<domain>` over HTTPS to Service `openclaw-enterprise-api`, port
8080, in namespace `oce-system`. Keep the host name, set no request timeout, and leave `%2F` in paths as it is.

| Name | Value |
|---|---|
| `OCE_INGRESS_PODS` | **required**: the ingress controller's Pods as `<namespace>:<label>=<value>`, e.g. `ingress-nginx:app.kubernetes.io/name=ingress-nginx` |
| `OCE_INGRESS_PRESET` | `ingress-nginx` (default), or `generic`: another one that sets `X-Forwarded-For` |

A load balancer that sends straight to Pods (an AWS ALB) cannot be used alone: OCE opens its API to Pods only. Put an ingress
controller behind it, or use the bundled gateway.

### Reach it

Only namespaces with this label may call oce-svc:

```bash
kubectl label namespace my-services oce-svc/client=true
```

Then call `http://oce-svc.oce-svc.svc:8102/v1`. From outside, put your own gateway with TLS in front of it; do not publish
port 8102 as it is.

### What runs where

| Namespace | What | Rights in the cluster |
|---|---|---|
| `oce-svc` | oce-svc, and one Pod per running task | Pods named `oce-run-…` in this namespace only; a sandbox has none |
| `oce-svc` | `oce-tenants`, a small Pod | gives OCE its rights in `oce-<15 hex>` namespaces, nowhere else |
| `oce-system` | OCE's API and worker | as its chart says: it makes one namespace per team |
| `oce-<15 hex>` | OCE's agents of one team | none |
| `oce-data` | the bundled Postgres and Redis | none |
| `oce-installation-secrets-701fc2992ed5caa` | your teams' OpenAI keys, as OCE stores them | none |

### Production

- Use `OCE_DATA=external` with backups. The bundled Postgres and Redis are single Pods.
- Back up the Secret `oce-svc`: without `OCE_SECRETS_KEY` the stored keys cannot be read any more.
- **Before `upgrade`, back up OCE's database:** its migrations cannot be undone. With the bundled one `upgrade` writes a
  dump into the volume of Postgres first (`occ-of-<version>.dump`). OCE is away for a few minutes. When an upgrade fails, run it
  again: the dump from before the first try stays until an upgrade has ended well.
- `OCE_WORKERS` is how many runs go on at once per instance, ask and tasks together. Raise it with your [limits](#limits).
- A deployment of a new oce-svc ends the runs that go on. Their tasks count as failed attempts: give long tasks
  `max_attempts: 2` or more, then they go on where they stopped.
- OCE gives agents only public HTTPS on port 443. A private `base_url` for OpenAI works for tasks, not for `ask`.
- Set `podPidsLimit` (e.g. 4096) in your nodes' kubelet: it is the only limit on the processes of one sandbox.

### When it stops

Every message names the reason and the next step; run `up` again afterwards. Two cases need a decision of yours:

- **OCE's first start did not end well.** It cannot be repeated on a database that is half made, and nothing of value is in
  it yet: [remove it](#remove-it) and start again. Your own databases must be emptied too.
- **A Helm release is `pending-…`**, because a run was cut off. `up` prints the `helm rollback` command. Be sure that nobody
  else is at work on it.

### Service key

oce-svc talks to OCE with its own key, valid for one year. `CMD=up` and `CMD=key` renew it in its last 60 days; run one of
them once a month, for example from your CI. `key` needs `KUBE_CONTEXT` only and changes nothing else. When the key has
already ended, the same command signs in as the Console's administrator and makes a new one. If that password was changed,
put the new one into the Secret `oce-system/occ-bootstrap-credentials` (`admin-password`) first.

### Remove it

The data goes too, so this is never done by a command of this repository. Put your cluster's name in for `my-cluster`:

```bash
.tools/bin/helm --kube-context my-cluster uninstall oce --namespace oce-system
```

```bash
.tools/bin/kubectl --context my-cluster delete namespace --ignore-not-found oce-svc oce-system oce-data oce-installation-secrets-701fc2992ed5caa
```

```bash
.tools/bin/kubectl --context my-cluster delete namespace --selector openclaw.dev/namespace
```

The last two also hold the OpenAI keys of your teams. Wait until they have ended before a new `up`. What stays, and you delete it when you want:
the ClusterRole, ClusterRoleBinding and admission policies `oce-tenants` and `oce-sandboxes`, the ClusterIssuers
`oce-self-signed` and `oce-public`, cert-manager, Envoy Gateway with the GatewayClass `eg`, and your own databases. **Without
`OCE_TLS_ISSUER`** delete the Certificate and the Secret `oce-public-ca` in namespace `cert-manager` too, and take that CA out of
the browsers: whoever has its key can sign for any host there.

### One computer

For a first try, on macOS or Linux. You need Docker with about 8 GB of free memory, `git`, `make`, `curl` and
[`uv`](https://docs.astral.sh/uv/). Everything is installed as on a real cluster, in a small one that lives in Docker (k3d):
all three modes, sandboxes, Console.

```bash
echo 'OPENAI_API_KEY=sk-your-key' > oce-one.env
```

```bash
make oce-one CMD=up
```

```bash
make oce-try
```

`up` takes some minutes the first time and prints the address of the API, `http://127.0.0.1:8102/v1`, and where the admin key is:
`.data/oce-one/admin-key`. Run it again after `git pull` or a changed `oce-one.env`, which takes every name of [Inputs](#inputs)
that is about oce-svc.

| Command | Does |
|---|---|
| `make oce-one CMD=stop`, `CMD=start` | pause it and go on; the data stays |
| `make oce-one CMD=upgrade` | `up`, and a newer OCE when this repository names one |
| `make oce-one CMD=check` | the check at the end of `up` |
| `make oce-one CMD=ca` | write `oce-ca.crt`: trust it to open the Console. When your browser does not find it, add `127.0.0.1 console.oce.localhost` to `/etc/hosts` |
| `make oce-one CMD=key` | renew the [service key](#service-key) |
| `make oce-one CMD=delete CONFIRM=1` | delete the cluster **with all its data** |

- Other ports: `OCE_ONE_API_PORT=8202 OCE_ONE_HTTPS_PORT=8543 make oce-one CMD=up`, only when it is made. So is `OCE_ADMIN_EMAIL`,
  who signs in to the Console first: `admin@example.com` when you name nobody.
- Only this computer can call the API. To open it to your network, put a proxy with TLS in front of it.
- A container calls it at `http://host.docker.internal:8102/v1` (Docker Desktop).

#### Try it

`make oce-try URL=http://127.0.0.1:8102/v1 ADMIN=<key>` tries any installation as another service would: a namespace, an agent, a
key, three tasks with an order, a question and a schedule. Then it deletes what it made. With `TRY_SLACK` and `TRY_SLACK_TO`,
or `TRY_GOOGLE_CHAT`, the agent's message arrives there. It makes a few short calls to OpenAI.

#### Without Kubernetes

For work on oce-svc itself. Tasks run in Docker; there is **no `ask` and no schedule**, because these need OCE. It starts
Postgres and Redis in Docker, installs Python into this folder and builds the sandbox:

```bash
make oce-setup
```

```bash
make oce
```

`make env` made `.env` with `OCE_ADMIN_KEY`. On Linux run `make oce OCE_HOST=172.17.0.1` and call that address: sandboxes reach
the host over Docker's bridge. This way is not tested on a Linux computer yet; [one computer](#one-computer) needs none of it. With the whole of DoubleA, OCE can run beside it: `make oce-tools oce-src oce-up oce-key`
([oce.md](oce.md)).

## Settings

Environment variables of oce-svc. In Kubernetes `up` writes them, into ConfigMap `oce-svc-<hash>` and Secret `oce-svc`: change
those marked ⚙ in `oce-k8s.env` and run `up` again.

| Name | Default | Meaning |
|---|---|---|
| `OCE_ADMIN_KEY` | | **secret**, 32+ characters; turns `/v1` on. The admin's key |
| `OCE_SECRETS_KEY` | | **secret**, a Fernet key; encrypts every stored secret |
| `OCE_DATABASE_URL`, `OCE_REDIS_URL` | from `PG_*`, `REDIS_*` | **secret**; `postgresql+asyncpg://…`, `redis://…` or `rediss://…` |
| `OCC_URL`, `OCC_API_KEY` | | OCE's API and oce-svc's key for it (**secret**) |
| `OCE_CONSOLE_URL` | `OCC_URL` | where people open the Console |
| `OCE_BOOTSTRAP_FILE` | | the [bootstrap file](#bootstrap) |
| `OPENAI_API_KEY` | | **secret**; for namespaces without an own key |
| `OPENAI_BASE_URL`, `OPENAI_MODELS` ⚙ | OpenAI | its address and models, as `id:effort\|effort,…`. A namespace's own key without a `base_url` is for this address too |
| `AUTHZ_URL`, `AUTHZ_TOKEN`, `AUTHZ_ON_ERROR` | `deny` on error | the installation's [authz-svc](#authz-svc); ⚙ without the token |
| `OCE_MAX_TASKS_PER_GROUP` ⚙ | `20` | tasks in one task group |
| `OCE_MAX_PARALLEL_TASKS` ⚙ | `4` | tasks of one namespace that run at once |
| `OCE_MAX_ACTIVE_GROUPS` ⚙ | `20` | unfinished task groups of one namespace |
| `OCE_MAX_QUEUED_RUNS` ⚙ | `200` | runs of one namespace that wait for their start |
| `OCE_MAX_STREAMS` ⚙ | `200` | open event streams of one instance |
| `OCE_TASK_TICK_S` | `2` | how often oce-svc looks at tasks, schedules and messages |
| `SLACK_API_URL` ⚙ | `https://slack.com/api` | Slack's API; another one for GovSlack |
| `OCE_TASK_KEEP_DAYS` ⚙ | `7` | how long checkouts of finished groups stay. They go earlier when the volume gets full |
| `OCE_WORKERS` ⚙ | `4` | runs at once per instance. At least one more than `max_running_runs` by default is started, so 9 |
| `OCE_EGRESS_ALLOW_HOSTS` ⚙ | | hosts you may name although they are private or plain http, e.g. `*.shop.svc.cluster.local` |
| `OCE_MAX_RUNNING_AGENTS` ⚙ | `2` | OCE agents that run at once, of all namespaces; each needs about 2.5 GiB. Enough for the agents that are busy or held (paused, waiting for a person) at the same time |
| `OCE_AGENT_IDLE_S`, `OCE_DEPLOY_WAIT_S`, `OCE_DEPLOY_TIMEOUT_S` ⚙ | `1800`, `300`, `900` | stop an unused agent; how long a question waits for its agent; when a start counts as failed |
| `SANDBOX_DRIVER` | `docker` | `kubernetes`: one Pod per task run |
| `SANDBOX_IMAGE`, `SANDBOX_IMAGES` ⚙ | | the sandbox image; others that a namespace may choose |
| `SANDBOX_CPUS`, `SANDBOX_MEMORY` ⚙ | `2`, `4g` | size of a sandbox that names none |
| `SANDBOX_MAX_CPUS`, `SANDBOX_MAX_MEMORY` ⚙ | the same | the most that a namespace may ask for |
| `SANDBOX_DISK` ⚙ | `5g` | what one task may write; above it the run ends |
| `WORK_SVC_URL` ⚙ | DoubleA's | empty: oce-svc runs alone |
| `APPROVAL_TIMEOUT_S` ⚙ | `900` | an approval that nobody decides counts as declined |
| `NON_AGENTIC` | | `TRUE` switches all of `/v1` off |

## Bootstrap

A YAML file of what must exist after a start. The fields are those of the API, with the item's `key` inside.
`${NAME}` comes from the Secret, so no secret stands in the file.

```yaml
version: 1
clients:
  - { name: shop, key: "${SHOP_API_KEY}", scopes: [run], namespaces: [team-a] }
namespaces:
  - key: team-a
    name: Team A
    labels: { team: a, project: shop }
    limits: { max_tasks_per_group: 20, max_parallel_tasks: 4 }
    openai: { api_key: "${OPENAI_API_KEY}" }
    authz: { url: "https://authz.example.com/access/v1/evaluation", token: "${AUTHZ_TOKEN}" }
    repositories:
      - { key: shop, url: "https://github.com/acme/shop", token: "${GITHUB_TOKEN}" }
    skills:
      - { key: invoice-rules, name: Invoice rules, body: Always show the tax. }
    agents:
      - { key: coder, name: Coder, instructions: You change code as the task says., skills: [invoice-rules], tools: [notify] }
    channels:
      - { key: team, kind: slack, secret: "${SLACK_BOT_TOKEN}", to: C0123456789, events: [task.review_needed] }
    schedules:
      - { key: morning, agent: coder, message: "What needs attention today?", cron: "0 9 * * mon-fri", channels: [team] }
```

- Put `SHOP_API_KEY`, `GITHUB_TOKEN`, … into the environment of `make oce-k8s CMD=up`; it stores them in the Secret.
  A client's key is yours to choose: 32 or more characters.
- An item is applied when it is new or changed. What people change later through the API stays.
- Nothing is ever deleted because it is missing in the file.
- A namespace that was deleted through the API is made again at the next start while the file names it: take it out first.
- An item that fails does not stop the others. `GET /v1/bootstrap` says why; oce-svc tries again by itself.

## Authentication

Every call needs one header:

```
x-api-key: <key>
```

(`Authorization: Bearer <key>` works too.) Calls with a payload also need `content-type: application/json`.

| Optional header | Where | Why |
|---|---|---|
| `Idempotency-Key` | `POST …/ask`, `POST …/task-groups` | send the same call again after a timeout: you get the first one, nothing runs twice |
| `Last-Event-ID` | `…/events` | go on after this event |

### Clients

Calls: [clients](#calls-api-keys-of-services-clients).

One key per calling service. The key is shown once; only its hash is stored.

| Scope | May |
|---|---|
| `read` | read everything in its namespaces except the audit log. Every key has it |
| `run` | ask agents, assign tasks, decide approvals; pause a schedule or run it now |
| `configure` | change agents, skills, plugins, sandboxes, services, repositories, channels, the OpenAI key; read the audit log. Schedules need `run` too |
| `admin` | everything, also clients, limits and authz-svc |

`namespaces: ["team-a"]` limits a key to these; any other one answers 404. `null` means all, and only such a key (or
`admin`) creates and deletes namespaces.

### Errors

Always the same shape:

```json
{ "error": { "code": "invalid_request", "message": "tasks.0.agent: Field required", "details": [{ "field": "tasks.0.agent", "message": "Field required" }] } }
```

| Status | `code` | What to do |
|---|---|---|
| 401 | `unauthorized` | send a valid key |
| 403 | `forbidden` | the key lacks the scope, or is limited to its namespaces |
| 403 | `denied_by_authz`, `approval_required` | your authz-svc said no, or wants a person, before a start |
| 403 | `agentic_disabled` | `NON_AGENTIC=TRUE` |
| 404 | `not_found` | wrong name, or a namespace your key may not see |
| 409 | `conflict` | it exists, is in use, has ended, or was decided already: the message says which |
| 409 | `openai_not_configured` | no usable OpenAI key: `PUT …/openai` first |
| 409 | `run_not_live` | no instance works on the run now, e.g. during a restart. Read it again; repeat when it still goes on |
| 409 | `namespace_deleting` | wait until it is gone |
| 413 | `too_large` | 12 MB is the limit |
| 422 | `invalid_request` | `message` says what is wrong |
| 422 | `openai_key_refused` | OpenAI did not take the key |
| 422 | `too_many_tasks` | more than `max_tasks_per_group` |
| 422 | `too_many_schedules` | a namespace holds 200 |
| 429 | `too_many_groups`, `too_many_runs`, `too_many_streams` | a [limit](#limits): try again later |
| 502 | `channel_failed` | Slack, Google Chat or your webhook did not take the test message: the reason is in `message` |
| 502 | `oce_error` | OCE answered with an error; `details.oce_code` |
| 502 | `openai_unavailable` | the OpenAI address did not answer; `"verify": false` saves without asking |
| 503 | `oce_unavailable`, `secrets_unavailable`, `unavailable`, `control_api_off` | not connected or not configured: see `GET /v1/status` |
| 500 | `internal` | a bug: see oce-svc's log |

`details` is a list of `field` and `message` when fields are wrong, else an object with more facts, or `null`. Unknown fields
are refused with 422, so a typo never passes silently. Secrets are never returned: you see `secret_set`, `key_hint`.

## Namespaces

Calls: [namespaces](#calls-namespaces).

One per team, per project, or both: `team-a`, `team-a-shop`. Each has its own agents, skills, plugins, sandboxes,
services, repositories, OpenAI key, limits, authz-svc, runs and audit log, and is a Namespace of its own in OCE.

- **Find them:** give labels and filter: `GET /v1/namespaces?label=team=a&label=project=shop`.
- **Share:** skills and sandboxes of the installation are visible in every namespace (`"scope": "installation"`). To use
  the same agent in two namespaces, `PUT` it to both, or name it twice in the bootstrap file.
- **Scale:** raise one namespace's limits with `PATCH`; run more oce-svc instances with `OCE_SVC_REPLICAS`.
- **Delete:** 409 while something runs; `?force=true` stops it first.

### Your structure

oce-svc knows namespaces, task groups and tasks. Everything above them is yours, and goes into labels and `metadata`:

| Yours | Here | Find it again |
|---|---|---|
| workspace, team, project | one **namespace** per project, `labels: {"workspace":"acme","team":"a","project":"shop"}` | `GET /v1/namespaces?label=team=a` |
| issue | one **task group** with `metadata: {"issue":"ENG-12"}`; its text goes into `context` | `GET …/task-groups?metadata=issue=ENG-12` |
| task of the issue | one **task** of that group; each is a Codex run in a sandbox of its own | `GET …/task-groups/{id}/tasks/{key}` |
| question about the issue | an **ask** with the same `metadata` | `GET …/runs?metadata=issue=ENG-12` |

TaskA and TaskB of one issue run at the same time unless one names the other in `depends_on`. Groups never wait for each other,
and no namespace sees another one's. Choose a namespace per **team** instead when its projects share agents and keys: then put
the project into `metadata` too. A `metadata` filter compares whole values; several must all fit.

### Limits

| Limit | Default | Above it |
|---|---|---|
| `max_tasks_per_group` | 20 | 422 `too_many_tasks` |
| `max_parallel_tasks` | 4 | tasks wait (`ready`) |
| `max_active_groups` | 20 | 429 `too_many_groups` |
| `max_running_runs` | `max_parallel_tasks` + 4 | runs wait (`queued`) |

`PATCH` with `limits` replaces all of them: one that you leave out goes back to the default.

Change them for everybody with [Settings](#settings), for one namespace (admin) with:

```bash
curl -s -X PATCH $URL/namespaces/team-a -H "x-api-key: $ADMIN" -H "content-type: application/json" \
  -d '{"limits":{"max_tasks_per_group":50,"max_parallel_tasks":6}}'
```

One namespace never takes every worker: it holds one less than there are. So set `OCE_WORKERS` above the highest
`max_running_runs` that you give.

### OpenAI

`PUT …/openai` sets the key, the models the namespace may use and, if you like, another `base_url` (Azure, a gateway).
The key is checked against the endpoint first. Without an own key the installation's is used, with its models and efforts
only. An own key without a `base_url` is for the installation's `OPENAI_BASE_URL`; for OpenAI itself behind such a gateway send
`"base_url": "https://api.openai.com/v1"`. A stored key is never sent to a new `base_url`: send the key again with it.

## Agents

Calls: [agents](#calls-agents).

An agent is a name, a prompt, a model and what it may use. The same agent answers questions and does tasks.

- Prompt: `instructions` (text), or `profile` (`role`, `goals`, `do`, `dont`, `output_format`, `examples`).
- `tools`: `web_search`, `notify` ([message people](#proactive)), `billing.*`, `billing.get_invoice`. Nothing is allowed that is not listed.
- `oce.synced: true` means OCE has the agent as it is saved now. `oce.reason` says why not.
- The first question starts the agent in OCE, which takes a minute or two. A failed start is tried again after a minute.

### Skills

Calls: [skills](#calls-skill-registry).

Texts that agents follow. Send `body`, or a whole `skill_md` with its front matter. Put the key into the agent's `skills`.

### Plugins

Calls: [plugins](#calls-codex-plugins).

Codex plugins, for tasks. A git repository with Codex's marketplace file `.agents/plugins/marketplace.json`, and the
plugin in the same repository. Name a commit or tag in `ref` to pin it. `token` is for a private repository and never
enters the sandbox. Put the key into the agent's `plugins`; a plugin that cannot be installed fails the task.

An agent may have several plugins of one marketplace: write the same address and `ref` for all of them. Two different sources whose
`marketplace.json` has the same name do not go together in one agent: its tasks fail and name both plugins.

### Sandboxes

Calls: [sandboxes](#calls-sandboxes).

Where a task works: a Pod of its own that is deleted afterwards. A task names one with `sandbox`; without a name it gets
the installation's `code-auto`: `workspace-write`, `network` `off`, `approval` `never`, one hour. So Codex works in its checkout as it
likes, and cannot reach the internet. For a task that installs packages make another one and name it in the task:

```bash
curl -s -X PUT $URL/namespaces/demo/sandboxes/online -H "x-api-key: $ADMIN" -H "content-type: application/json" \
  -d '{"network":"on","approval":"never","timeout_s":3600}'
```

| Field | Effect |
|---|---|
| `network` `off` | no internet, no cluster. Only the agent's tools and the model, through oce-svc |
| `network` `on` | the internet too, for packages. Never private addresses of the cluster |
| `mode` | `read-only` or `workspace-write` |
| `approval` | `never`: nobody is asked. `every-write`: before each file change and each command that does more than read. `on-request`: when Codex asks; in Kubernetes the same as `every-write`, because Codex asks for nothing by itself there |
| `cpus`, `memory`, `timeout_s`, `max_tool_calls` | hard limits. At least 0.1 and `256m`, at most what the [settings](#settings) allow |

`PUT` replaces everything: a field that you leave out gets its default. Tasks that have not started yet use the new values.

With `on-request` or `every-write` and no authz-svc that answers for `codex.command` and `codex.file_change`, a person must decide each
one. For tasks that nobody watches take `never`.

Codex does what the repository's own `.codex` folder says without asking. So a task whose sandbox asks fails at the start when the
repository has `.codex/rules`, `config.toml`, `hooks` or `hooks.json`. Remove them, or take `never`.

A git token or a service's secret is never in the sandbox. In Kubernetes the OpenAI key is not either: the sandbox calls the
model through oce-svc. With `SANDBOX_DRIVER=docker` (development) Codex holds the key in memory: allow only images you
trust. Codex can read the history (`git log`, `git diff`) but not commit: oce-svc commits when the task is done.

### Services

Calls: [services](#calls-service-adapters).

Your own HTTP services become tools of agents. Describe each call with JSON Schema:

```json
{
  "base_url": "https://billing.example.com/api", "auth": { "type": "bearer" }, "secret": "token-of-billing",
  "tools": [{ "name": "get_invoice", "description": "Read one invoice", "method": "GET", "path": "/invoices/{id}",
              "params": { "type": "object", "properties": { "id": { "type": "string" } }, "required": ["id"] } }]
}
```

`PUT …/services/billing`, then give the agent `"tools": ["billing.*"]`. The tool is `billing.get_invoice` everywhere in this
API. Only the model knows it as `billing__get_invoice`, because OpenAI allows no dot: write that when a prompt names a tool.

**What your service gets:** path params in the path; for `GET` and `DELETE` the other arguments in the query, else as a
JSON payload; and these headers:

| Header | Value |
|---|---|
| `Authorization: Bearer <secret>`, or your own header | from `auth` and `secret` |
| `X-OCE-Namespace`, `X-OCE-Agent`, `X-OCE-Run` | who calls |
| `X-OCE-User` | the `user` you sent with `ask` or the task group, percent-encoded (`auth0\|123` is `auth0%7C123`): decode it first |

The model gets the status and the JSON (at most 30,000 characters), never the secret. Plain http or a private address
needs `OCE_EGRESS_ALLOW_HOSTS`.

### Repositories

Calls: [repositories](#calls-repositories).

Where tasks work. With a `token`, each task pushes its branch and opens a pull request (GitHub, GitHub Enterprise).
Without one it only reads, and the change is in the result as a patch. A task without a repository starts in an empty
folder.

## authz-svc

Calls: [authz-svc](#calls-authz-svc).

Your service decides what agents may do. oce-svc asks before anything happens, with an
[AuthZEN](https://openid.github.io/authzen/) access evaluation. Set it per namespace (`PUT …/authz`) or for all
(`AUTHZ_URL`).

**oce-svc sends** `POST <url>` with `Authorization: Bearer <token>` and `X-Request-ID`:

```json
{
  "subject": { "type": "agent", "id": "assistant",
               "properties": { "namespace": "team-a", "namespace_id": "…", "labels": { "team": "a" }, "name": "Assistant" } },
  "action": { "name": "tool.call" },
  "resource": { "type": "tool", "id": "billing.create_invoice" },
  "context": { "run_id": "…", "kind": "chat", "client": "shop", "user": "kim@example.com", "conversation": "ticket-981",
               "task_group": null, "task": null, "metadata": {}, "arguments": { "amount": 120 } }
}
```

**You answer** 200 with one of:

| Answer | Effect |
|---|---|
| `{"decision": true}` | go ahead |
| `{"decision": false, "context": {"reason": "over the limit"}}` | refused; the agent is told the reason |
| `{"decision": false, "context": {"ask": true, "reason": "large amount"}}` | a person decides ([approvals](#approvals)) |

| `action.name` | Subject | Resource | Asked |
|---|---|---|---|
| `run.start` | `client` | `agent` | before an `ask`, and for each task of `kind: "ask"` before it is created, added, retried or reworked |
| `task_group.create` | `client` | `namespace` | before tasks are created, added, retried or reworked: `context.operation` is `create`, `add`, `retry` or `rework` |
| `tool.call` | `agent` | `tool`, e.g. `billing.create_invoice`, `notify` | before each tool |
| `codex.command`, `codex.file_change` | `agent` | `command`, `file_change` | when the sandbox's `approval` makes Codex ask |

For the first two the caller is the **subject**; for the others the agent is, and the caller is `context.client`. The context
of `run.start` holds the question, so your authz-svc reads what people ask:

```json
{ "subject": { "type": "client", "id": "shop", "properties": { "user": "kim@example.com", "namespace": "team-a", "labels": {} } },
  "action": { "name": "run.start" }, "resource": { "type": "agent", "id": "assistant" },
  "context": { "user": "kim@example.com", "message": "Is invoice 42 paid?", "metadata": {}, "run_id": "…" } }
```

A schedule asks the same with `context.schedule`, in the name of the client that saved it. A message to a live run or task is asked
about too, with `context.operation` `message` and the text in `context.message`: as `run.start` for a question, as
`task_group.create` for a task of Codex.

For a task of `kind: "ask"` it has no `run_id`. It holds all that the caller makes the agent read: `message` (the instructions),
`title`, `context` (of the group) and `feedback`; and `task`, `task_group` and `operation` as below.

```json
{ "subject": { "type": "client", "id": "shop", "properties": { "user": "kim@example.com", "namespace": "team-a", "labels": {} } },
  "action": { "name": "task_group.create" }, "resource": { "type": "namespace", "id": "team-a" },
  "context": { "user": "kim@example.com", "operation": "create", "task_group": null, "name": "ISSUE-7", "metadata": {},
               "tasks": [{ "key": "task-a", "title": "API", "agent": "coder", "kind": "code", "repository": null, "sandbox": null }] } }
```

```json
{ "subject": { "type": "agent", "id": "coder", "properties": { "namespace": "team-a", "name": "Coder" } },
  "action": { "name": "codex.command" }, "resource": { "type": "command", "id": "npm publish" },
  "context": { "run_id": "…", "kind": "code", "client": "shop", "user": null, "task_group": "…", "task": "task-a",
               "request": { "command": "npm publish", "cwd": "/work/repo", "reason": "…" } } }
```

- Judge a command by `context.request.command`: `resource.id` holds its first 300 characters only. It is a shell line and may
  hold several commands (`npm test && npm publish`), so allow the lines you know and refuse or `ask` for the rest.
- `ask` puts `tool.call`, `codex.command` and `codex.file_change` before a person. For `run.start` and `task_group.create`
  nothing waits: the caller gets 403 `approval_required`. Get the approval on your side and answer `true` the next time.
- No answer, another status, or no decision: `on_error`, which is `deny` unless you set `ask`.
- The agent's own `tools` list comes first. Your authz-svc can only take away.
- A text above 4,000 characters is cut, and the context has `"truncated": true`.
- Every decision is in the audit log: `GET …/audit?action=authz.` (scope `configure`). `authz.configure` and `authz.remove` there
  are changes of the settings.
- Try it without running anything: `POST …/authz/check`.

## Ask

Calls: [ask](#calls-mode-1-ask-an-agent).

Mode 1. One question, one answer, through OCE.

```bash
curl -s $URL/namespaces/team-a/agents/assistant/ask -H "x-api-key: $KEY" -H "content-type: application/json" \
  -H "Idempotency-Key: ticket-981-1" \
  -d '{"message":"Is invoice 42 paid?","conversation":"ticket-981","user":"kim@example.com","wait_s":60}'
```

- **200: it has ended.** Look at `status`: `succeeded` has the answer in `output`; `failed` and `canceled` have the reason in
  `error`, and no answer. **202: it goes on.** See [Wait for the end](#wait-for-the-end).
- The same `conversation` goes on where it stopped, for the same key, agent and `user`. Another `user` starts a new one, so
  nobody reads somebody else's. For a shared one send a fixed `user` and put the person into `metadata`.
- Without `conversation` every question stands alone.
- `user` reaches your authz-svc and your services.

## Tasks

Calls: [task groups](#calls-mode-2-assign-tasks).

Mode 2. You hand over taskA … taskN that belong to one issue; Codex works on them until all are done.

**OCE has no scheduler for this.** Its automations are timers that send one prompt to one agent: no dependencies, no
prerequisites, no order, no parallel limit. So **oce-svc has its own**, for any number of services.

| You set | Effect |
|---|---|
| `depends_on: ["task-a"]` | waits until task-a has succeeded. Its answer and its changes are handed over |
| nothing | tasks without open prerequisites run at the same time |
| `max_parallel` | at most so many of this group at once; the namespace's limit holds too |
| `priority` | the higher one starts first when places are short |
| `run_if: "all_finished"` | runs also when a prerequisite failed, e.g. a clean-up |
| `on_failure` | what one failed task means for the others, see below |
| `max_attempts` | tries again by itself after a failure, with the error in the prompt |
| `review: "person"` | ends only when somebody says so: **approve**, **rework** with feedback as often as it takes, or **reject** |
| `kind: "ask"` | the agent answers through OCE instead of working in a sandbox |
| `context` | goes to every task, e.g. the text of the issue |

**How many?** 20 tasks per group by default; more is refused with 422 `too_many_tasks`. See [Limits](#limits).

| `on_failure` | Tasks that need the failed one | The others |
|---|---|---|
| `skip_dependents` (default) | skipped, but those with `run_if: "all_finished"` run | go on |
| `stop_all` | skipped, clean-ups too | running ones are canceled, waiting ones skipped |
| `continue` | run anyway | go on |

**Changes are handed over.** A task starts from the work of its prerequisites, all merged. When they collide, the files
hold git's conflict markers and the task is told to solve them first. It fails when markers are left, so nothing is built on
them. A task in a `read-only` sandbox cannot solve them: `result.git.conflicts` names the files.

**Reviewers may push too.** Commits that people add to a task's branch are kept: oce-svc never forces a push, and a rework, a retry
and the tasks that build on it start from them. When both changed the same lines, the next attempt solves it first. A push in the
last moment can fail an attempt; the next one takes it in. After a change of the repository's address, create a new group for what
must run again. Submodules are never fetched: the agent sees empty folders. Two prerequisites that set the same submodule to
different commits cannot be joined: make them agree first.

**Task states:** `pending` (waits for others) → `ready` (waits for a place) → `running` → `in_review` (waits for you) →
`succeeded`, `failed`, `canceled` or `skipped`. `waiting_for` names what is missing.
**Group states:** `running`, `paused`, `canceling`, then `succeeded`, `failed` or `canceled`. One task that failed, was canceled
or was skipped makes the group `failed`.

**Until it is okay:**

```bash
curl -s $URL/namespaces/team-a/task-groups/$ID/tasks/task-c/review -H "x-api-key: $KEY" \
  -H "content-type: application/json" -d '{"decision":"rework","feedback":"The button must say Refund."}'
```

**While it runs** you can add tasks, pause and resume, cancel one task or all, say something to a running task, and retry a
failed one. These calls answer soon, often with the old state: the change takes some seconds. To cancel a running task takes up to
10 seconds.

**Afterwards** a group that succeeded or failed opens again when you add or retry a task. A canceled one does not: create a new
one. A task cannot run again when others that build on it have started, a clean-up too. The checkouts stay for
`OCE_TASK_KEEP_DAYS`, less when the volume gets full. After that a task that builds on changes nobody pushed gets 409: give the
repository a token, or create a new group.

**A task that asks a person** stays `running` with `run_status: "waiting"`, and the group sends `task.approval_needed`. Decide
it with the run's [approvals](#approvals): `POST …/runs/{run_id}/approvals/{approval_id}`.

**A task that stays `ready` with an `error`** could not start. That is no failure: `failures` stays, the group sends
`task.retrying`, and `not_before` says when it is tried again.

- Its agent had no free slot, was still starting, or OCE was away: after 30 seconds, later every 5 minutes at most. After an hour
  of waiting in all (`result.waited_s`) it ends `failed`: `gave up after 60 minutes: …`.
- No OpenAI key, or the authz-svc does not answer: every 30 seconds, for as long as it takes.

`attempt` counts each start, also these, so it can be above `max_attempts`; `failures` is what `max_attempts` limits. When a proxy
in front of OCE answers 502 or 504, or a connection breaks in the middle of an answer, that is a failure: give `ask` tasks
`max_attempts: 2`.

**The result** of a task: `output` (its last answer), `result.git` (branch, commit, `changed`, and `stat`: the files that differ on the task's branch),
`result.pull_request`, or `result.patch` when nothing was pushed: the output of `git format-patch` with the commits of this task
only. For the whole work give the repository a token: then the branch of the last task holds everything before it. Without one,
apply the patches of all tasks in order with `git am --3way`; that works when no task had `conflicts` to solve (event
`workspace.ready`). A patch above 1 MB, with a file above 32 MB or with a secret
in it is left out, and `result.git.patch_error` says why: give the repository a token, then the branch is pushed instead.

## Proactive

Calls: [channels and messages](#calls-channels-and-messages), [schedules](#calls-schedules).

Mode 3. Agents reach people before these ask. OCE cannot do it for a service, so oce-svc does. Three things send messages, all to
[channels](#channels):

| Who starts it | How |
|---|---|
| **The clock** | a [schedule](#schedules) asks an agent, and its answer goes to the channels |
| **The agent** | it has the tool `notify` and uses it while it works, in all modes: at most 10 messages per run |
| **What happens** | a channel lists `events`, e.g. a task waits for your review |

```
clock ──▶ schedule ──▶ agent looks (tools, your services) ──▶ something to tell? ──▶ Slack, Google Chat, your service
                                                                                            │
person ──▶ your app ──▶ POST …/agents/{agent}/ask with the same conversation ◀──────────────┘
```

Give the agent [services](#services) as tools, so it has something to look at: your issues, invoices, monitoring.

### Channels

Where messages go. One per Slack channel, Google Chat space or service.

| `kind` | `secret` | Also | How to get it |
|---|---|---|---|
| `slack` | bot token `xoxb-…` | `to`: channel id `C…`, or a person's `U…` for a direct message | [api.slack.com/apps](https://api.slack.com/apps) → Create → OAuth & Permissions → scope `chat:write` → Install. Then `/invite` the app into the channel |
| `slack` | `https://hooks.slack.com/services/…` | | the same app → Incoming Webhooks → Add. It writes to one channel |
| `google_chat` | `https://chat.googleapis.com/v1/spaces/…` | | in the space: Apps & integrations → Webhooks → Add. Needs Google Workspace |
| `webhook` | your own, 32 or more random characters | `url`: your service | see [your own service](#your-own-service) |

```bash
curl -s -X PUT $URL/namespaces/team-a/channels/team -H "x-api-key: $ADMIN" -H "content-type: application/json" -d '{
  "kind":"slack","secret":"xoxb-your-bot-token","to":"C0123456789",
  "events":["task.review_needed","approval.needed"],"link":"https://app.example.com/issues/{metadata.issue}"}'
curl -s -X POST $URL/namespaces/team-a/channels/team/test -H "x-api-key: $ADMIN"
```

- `link` is put under each message. It may use `{namespace}` and what the message's `data` holds, e.g. `{run_id}`, `{task_group}`,
  `{task}`, `{metadata.issue}`. When a value is missing, the message has no link.
- **Messages go one way.** Who writes back in Slack or Google Chat is not heard: let `link` lead to your app, and
  [answer the agent](#answer-the-agent) there.
- Agents cannot mention everybody: `@channel` and `<users/all>` are written as plain text.
- The secret is stored encrypted, is never shown, and never goes to another host than the one it came with.

| `events` | When | `data` has also |
|---|---|---|
| `approval.needed` | a run waits for a person's yes | `run_id`, `approval_id`, `kind`, `summary`, `agent` |
| `task.review_needed` | a task with `review: "person"` is done | `task_group`, `name`, `task`, `run_id`, `output` |
| `task.finished` | a task has ended | `task_group`, `name`, `task`, `run_id`, `status`, `error` |
| `group.finished` | the issue is done, or failed | `task_group`, `name`, `status`, `counts` |
| `run.finished` | a question was answered; not for tasks and schedules | `run_id`, `agent`, `status`, `output`, `error` |

All have `user` and `metadata`. Two more types come without being listed: `message`, an agent's own words, and `schedule.failed`.

### Schedules

Exactly one time: `cron` with `timezone` (five fields; `0 9 * * mon-fri`), `every_s` (60 or more), or `at` (once).

```bash
curl -s -X PUT $URL/namespaces/team-a/schedules/late-invoices -H "x-api-key: $ADMIN" -H "content-type: application/json" -d '{
  "agent":"assistant","message":"Look for invoices that are more than 14 days late. List them with their customer.",
  "cron":"0 9 * * mon-fri","timezone":"Europe/Berlin","channels":["team"],"send":"when_needed"}'
curl -s -X POST $URL/namespaces/team-a/schedules/late-invoices/control -H "x-api-key: $KEY" \
  -H "content-type: application/json" -d '{"action":"run_now"}'
```

- **`send: "when_needed"`**: the agent is told to be silent when there is nothing people must know. Then nothing is sent.
- **`remember: true`**: one conversation for all times, so it can tell what is new. Else each time stands alone.
- **`user`, `metadata`** go to your authz-svc, your services and into the message, as with `ask`.
- No time runs twice, and none at the same time as the one before: that one is left out. Times missed while oce-svc was down
  become one run.
- When its agent has no free slot or OCE is away, it is asked again every minute, for an hour. That is no failure. The same
  when the authz-svc does not answer, for as long as it takes.
- When a run fails, the channels get `schedule.failed`, once until it works again. `last` and `failures` show it at any time.
- It asks in the name of the client that saved it last, also after that client was revoked: delete the schedule to stop it.
- `GET …/runs?schedule=late-invoices` lists its runs. `pause` and `resume` change nothing else. A schedule for
  one time that is over cannot be resumed (422): send a new `at`.

### Answer the agent

A message names its `conversation`, `agent` and `user`. An `ask` with the same three goes on where the agent stopped, so it knows
what it told you:

```bash
curl -s $URL/namespaces/team-a/agents/assistant/ask -H "x-api-key: $ADMIN" -H "content-type: application/json" \
  -d '{"message":"Send a reminder to the first two.","conversation":"schedule:late-invoices:20270104T080000","wait_s":60}'
```

Use the key of the client that saved the schedule, or asked first: a conversation belongs to its client. When `user` is `null`, leave it
out. A task's message has no `conversation`: use its [review](#tasks) or [message](#calls-mode-2-assign-tasks).

### Your own service

A `webhook` channel gets a `POST` with the [message](#message) as JSON and these headers:

| Header | Value |
|---|---|
| `X-OCE-Delivery` | id of the message: the same when it is sent again, so take each id once |
| `X-OCE-Event` | its `type` |
| `X-OCE-Timestamp` | seconds since 1970; refuse what is older than 5 minutes |
| `X-OCE-Signature` | `v1=` and the HMAC-SHA256 of `<timestamp>.<body>` with your secret, in hex |

```python
import hashlib, hmac, time

def genuine(secret: str, headers, body: bytes) -> bool:
    at = headers["X-OCE-Timestamp"]
    want = "v1=" + hmac.new(secret.encode(), at.encode() + b"." + body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(want, headers["X-OCE-Signature"]) and abs(time.time() - int(at)) < 300
```

Answer 2xx within 10 seconds and work afterwards. A private address needs `OCE_EGRESS_ALLOW_HOSTS`.

### When a message does not arrive

`GET …/deliveries?status=failed` lists them with the reason. No answer, 429 and 5xx are tried again for a day, with
longer and longer pauses, one hour at most, and the channel's other messages wait with it. Anything else fails at once.
After you mended the channel: `POST …/deliveries/{id}/retry`. A message can arrive twice when the connection breaks after it was taken. The list is kept for 30 days.

Slack and Google Chat take about one message a second per channel, so many at once arrive one after the other. Long texts are
cut there; a webhook gets up to 20,000 characters.

## Runs

Calls: [runs](#calls-runs).

Every question and every attempt of a task is a run: `queued` → `running` ⇄ `waiting` (a person must decide) or `paused` →
`succeeded`, `failed` or `canceled`. Stop, pause, resume it, or say something to it while it works. A pause closes the open
approvals; after `resume` your authz-svc is asked again, and there is a new approval, with a new id, when it still wants
one. Control calls answer at once: read the run again to see the
change.

### Wait for the end

Three ways, for runs and for task groups:

- **`?wait_s=60`** on `GET …/runs/{id}` or `GET …/task-groups/{id}` answers when it has ended, at the latest after `wait_s`
  (600 at most). Call it again in a loop. It answers at once while something waits for a person, a review or an approval: handle that
  first, or pause between two calls.
- **[Events](#events)**: one open connection for each run or group, with everything that happens.
- **[A webhook](#proactive)**: a channel of kind `webhook` with `events`. oce-svc calls you when a task, a group or a question has
  ended, or a person must decide.

### Approvals

`waiting` means the run needs a decision. `GET …/runs/{id}` lists it in `approvals`; answer with
`POST …/runs/{id}/approvals/{approval_id}`: `accept`, `accept_for_run` (the same command, or the same tool with the same
arguments, again without asking), `decline`, or `cancel` (ends the run). `summary` says in one line what it is about. After 15
minutes it counts as declined. A 409 means you were too late: the run was paused, stopped or timed out first.

A failed run with `result.refused: true` never reached its agent: ask again soon.

### Events

`GET …/runs/{id}/events` and `GET …/task-groups/{id}/events` are server-sent events:

```
id: 12
event: task.finished
data: {"task": "task-a", "status": "succeeded"}
```

The stream ends after the last event: close the connection then. When it breaks before, connect again with `Last-Event-ID`.
A browser's `EventSource` cannot send the key, and the key does not belong in a browser: pass the stream on from your own
backend.

**Of a task group:**

| Event | Data |
|---|---|
| `group.created`, `tasks.added` | `name`; `tasks`, their keys |
| `task.started` | `task`, `run_id`, `attempt` |
| `task.approval_needed` | a person must decide: `task`, `run_id`, `approval_id`, `kind`, `summary` |
| `task.review_needed` | it waits for your review: `task`, `run_id`, `output` (4,000 characters) |
| `task.reviewed` | `task`, `decision`, `user` |
| `task.retrying` | it failed, or its agent could not be reached (then `failures` is the same as before), and runs again by itself: `task`, `error`, `failures`, `in_s` |
| `task.retry` | you let it run again: `task`, `user` |
| `task.canceling` | `task` |
| `task.finished` | `task`, `status`, `error`, `run_id` |
| `group.paused`, `group.running`, `group.canceling` | `by` |
| `group.finished` | **the last one:** `status`, `counts` |

**Of a run:**

| Event | Data |
|---|---|
| `run.queued` | `agent`, `kind` |
| `agent.deploying` | the agent starts in OCE first: `agent`, `name`, `model`, `effort`, `reason` |
| `workspace.ready` | the checkout of a task: `branch`, `base`, `repo`, `thread`, `reused`, `conflicts` |
| `plugins.ready` | `plugins`: each with `key`, `plugin`, `commit` |
| `run.started` | `agent`, `model`, `effort`, `requested_model`, `requested_effort`, `tools` |
| `thread.started`, `turn.started`, `turn.finished` | Codex's own steps: ids, `status`, `error` |
| `delta` | the answer as it comes: `text` |
| `message` | a whole message: `text` |
| `reasoning` | `summary` |
| `tool.call` | `call_id`, `name`, `arguments` |
| `tool.result` | `call_id`, `name`, `ok` (`false` also when it was refused), `result` |
| `command` | at its start and its end: `item_id`, `command` (as `/bin/bash -lc '…'`), `cwd`, `status`, `exit_code`, `output` (the last 4,000 characters) |
| `command.output` | while it runs: `item_id`, `text`. The first 2 MB of a run; the first moment of a command can be missing, its last `command` has it |
| `file_change` | `item_id`, `status`, `changes`: each with `path`, `kind`, `diff` |
| `diff` | everything changed so far: `diff` |
| `usage` | tokens, as Codex counts them |
| `approval.needed` | `approval_id`, `kind`, `summary`, and what it is about |
| `approval.resolved` | `approval_id`, `decision`; decided by your authz-svc: `kind`, `decision`, `by` |
| `user.message` | what you said to it: `text`, `by` |
| `run.paused`, `run.resumed` | `by` |
| `artifact` | the pull request: `kind`, `url`, `branch` |
| `error` | something went wrong, and the run goes on: `message` |
| `run.finished` | **the last one:** `status`, `error`, `output`, `result` without `patch` |

Ignore events you do not know: new ones may come.

## Console

`GET /v1/console` gives the address of OCE's own Console and a link per namespace. Open exactly this address: OCE refuses
every other host name, and plain http.

- Sign in with `OCE_ADMIN_EMAIL` and the password in the Secret `oce-system/occ-bootstrap-credentials`.
- Without `OCE_TLS_ISSUER` the certificate comes from an own CA: `make oce-k8s CMD=ca`, then trust `oce-ca.crt`.
- Agents made through `/v1` show up there. Change them through `/v1`: oce-svc writes its values back.
- 403 after the sign-in means the ingress is not trusted: check `OCE_POD_CIDRS`, or `OCE_INGRESS_PODS`.

### OCE's own API

`/v1/occ/<path>` passes any call on to OCE, with oce-svc's key (admin only), for everything `/v1` has no call for:

```bash
curl -s $URL/occ/installation -H "x-api-key: $ADMIN"
```

Method, query, payload and answer are OCE's own: `{"data": …, "meta": …}`. What people do with their own session
(accounts, sign-in, audit, automations) refuses service keys: use the Console. For work at set times use [Schedules](#schedules):
OCE's automations send their results nowhere.

The tested version (commit `433db8334ceb`, 2026-12-22) has fewer calls than OCE's current documentation: `/agents/configuration-schema`
and `/access-display-names` answer 404, and `/installation/audit-retention-policy` wants a person's session. `/plugin-releases` is there.

## Answers

Lists are `{"items": [...]}`. Times are UTC, ISO 8601, with `Z` or `+00:00` at the end.

### Namespace

<!-- answer: namespace -->
```json
{
  "id": "01a2925a-859a-749c-80b4-35a0802a2014", "key": "team-a", "name": "Team A", "labels": { "team": "a" }, "status": "active",
  "limits": { "max_tasks_per_group": 20, "max_parallel_tasks": 4, "max_active_groups": 20, "max_running_runs": 8 },
  "openai": { "configured": true, "key_source": "namespace", "key_hint": "…4f2a", "base_url": "https://api.openai.com/v1",
              "models": [{ "id": "gpt-5.6-terra", "efforts": ["low", "medium"], "default_effort": "medium" }],
              "default_model": "gpt-5.6-terra" },
  "authz": { "url": null, "source": "none", "token_set": false },
  "oce": { "namespace_id": "ns_28b222ed-216c-4b1b-8326-ca38dca2f678", "console_url": "https://console.oce.example.com/console/agents?namespace=ns_28b222ed-216c-4b1b-8326-ca38dca2f678" },
  "created_at": "2026-12-20T07:28:56Z", "updated_at": "2026-12-20T07:28:56Z"
}
```

### Client

`key` only when it is created or rotated.

<!-- answer: client -->
```json
{ "id": "01a2925a-8a11-7c02-9d55-0c1f6e7a2b10", "name": "shop", "key_hint": "…9xQk", "scopes": ["run"], "namespaces": ["team-a"],
  "status": "active", "created_at": "2026-12-20T07:30:00Z", "key": "dok_shown-only-this-once" }
```

### Agent

`instructions` come back as `profile.role`.

<!-- answer: agent -->
```json
{
  "key": "assistant", "name": "Assistant", "description": "", "skills": ["invoice-rules"], "tools": ["billing.*"], "plugins": [],
  "model": null, "effort": null, "prompt_version": 1,
  "oce": { "synced": true, "state": "running", "agent_id": "agt_34c9c0ec-ccc2-4cc5-bc76-d371dc7b92a7", "reason": null,
           "console_url": "https://console.oce.example.com/console/agents/agt_34c9c0ec-ccc2-4cc5-bc76-d371dc7b92a7" },
  "profile": { "role": "You answer questions about invoices." },
  "created_at": "2026-12-20T07:28:56Z", "updated_at": "2026-12-20T07:28:56Z"
}
```

### Run

In a list: the first 2,000 characters of `output`, no `patch` and no `approvals`.

<!-- answer: run -->
```json
{
  "id": "d47b4b51-083a-56d6-a27b-84b90294259b", "number": 10, "agent": "coder", "kind": "code", "status": "succeeded",
  "model": "gpt-5.6-terra", "effort": "medium", "output": "Done.",
  "result": { "git": { "changed": true, "pushed": false, "branch": "agent/coder/792063cb-join", "base": "main", "commit": "ec956e0311c2f0d1a7b3e8f94c5d6a7b8c9d0e1f", "stat": " c.txt | 1 +" },
              "patch": "From ec956e0311c2f0d1a7b3e8f94c5d6a7b8c9d0e1f Mon Sep 17 00:00:00 2001\n…" },
  "error": null, "client": "shop", "user": null, "conversation": "task:01a29260-3a9c-7d10-9f7e-5f1c2f1f0c11", "task_group": "01a29260-3a9b-779b-88b6-6516792063cb",
  "task": "join", "schedule": null, "metadata": {}, "approvals": [],
  "created_at": "2026-12-20T07:35:28Z", "started_at": "2026-12-20T07:35:28Z", "finished_at": "2026-12-20T07:35:37Z"
}
```

### Task group

In a list: without `tasks` and `context`.

<!-- answer: task group -->
```json
{
  "id": "01a29260-3a9b-779b-88b6-6516792063cb", "namespace": "team-a", "name": "ISSUE-7", "status": "running",
  "counts": { "succeeded": 2, "running": 1 }, "max_parallel": 2, "on_failure": "skip_dependents", "metadata": {},
  "client": "shop", "user": null, "context": "The text of the issue", "created_at": "2026-12-20T07:35:20Z", "finished_at": null,
  "tasks": []
}
```

### Task

In a group: the first 2,000 characters of `output`, no `patch`. Alone: everything, with `instructions` and `feedback`.

<!-- answer: task -->
```json
{
  "key": "join", "title": "Join", "kind": "code", "agent": "coder", "status": "succeeded", "depends_on": ["task-a", "task-b"],
  "waiting_for": [], "run_if": "all_succeeded", "priority": 0, "review": "none", "sandbox": null, "repository": null,
  "max_attempts": 1, "attempt": 1, "failures": 0, "run_id": "d47b4b51-083a-56d6-a27b-84b90294259b", "run_status": null,
  "output": "Done.", "result": {}, "error": null, "not_before": null,
  "started_at": "2026-12-20T07:35:28Z", "finished_at": "2026-12-20T07:35:37Z"
}
```

### Catalog item

A skill, sandbox, plugin, service or repository: the fields you sent, plus `key`, `updated_at`, `scope` (skills,
sandboxes) or `secret_set` and `secret_hint` (the others).

### Channel

Never with its secret.

<!-- answer: channel -->
```json
{ "key": "team", "kind": "slack", "description": "", "to": "C0123456789", "url": null, "events": ["task.review_needed"],
  "link": "https://app.example.com/issues/{metadata.issue}", "secret_set": true, "secret_hint": "…9f2c",
  "created_at": "2026-12-22T09:00:00Z", "updated_at": "2026-12-22T09:00:00Z" }
```

### Schedule

`next_at` is null when it is paused or was for one time only. `running` is the id of a run that goes on. `conversation` is null
when each run has its own.

<!-- answer: schedule -->
```json
{
  "key": "late-invoices", "agent": "assistant", "message": "Look for invoices that are more than 14 days late.", "cron": "0 9 * * mon-fri",
  "timezone": "Europe/Berlin", "every_s": null, "at": null, "channels": ["team"], "send": "when_needed", "remember": false, "enabled": true,
  "user": null, "metadata": {}, "client": "admin", "conversation": null, "next_at": "2027-01-05T08:00:00Z", "running": null,
  "last": { "run_id": "0d6c5a52-1f0b-5e0a-8a3e-0d6f7a1c2b3d", "at": "2027-01-04T08:00:01Z", "status": "succeeded", "error": null },
  "failures": 0, "created_at": "2026-12-22T09:00:00Z", "updated_at": "2027-01-04T08:00:09Z"
}
```

### Message

What a `webhook` channel gets. `data` depends on `type`; this is a schedule's answer:

<!-- answer: message -->
```json
{
  "id": "01a2a0f4-6f0e-7c55-a2b1-7f1d2c3b4a59", "type": "message", "at": "2027-01-04T08:00:09Z", "namespace": "team-a", "link": null,
  "data": { "agent": "assistant", "name": "late-invoices", "text": "Two invoices are late: 42 and 57.", "run_id": "0d6c5a52-1f0b-5e0a-8a3e-0d6f7a1c2b3d",
            "user": null, "conversation": "schedule:late-invoices:20270104T080000", "schedule": "late-invoices", "task_group": null, "task": null,
            "metadata": {} }
}
```

### Delivery

One message to one channel. `status` is `pending`, `sent` or `failed`; `data` is that of the message.

<!-- answer: delivery -->
```json
{ "id": "01a2a0f4-6f0e-7c55-a2b1-7f1d2c3b4a59", "channel": "team", "type": "message", "status": "failed", "attempts": 1,
  "error": "Slack: not_in_channel", "data": {}, "created_at": "2027-01-04T08:00:09Z", "sent_at": null, "next_attempt_at": null }
```

### Approval

What a run in `waiting` has in `approvals`. `kind` is `tool`, `command` or `file_change`; `request.summary` is the line to show a
person.

<!-- answer: approval -->
```json
{ "id": "01a292b1-5c1e-7f5a-9a51-3c1f0c7d2e44", "kind": "tool",
  "request": { "tool": "billing.create_invoice", "arguments": { "amount": 5000 }, "reason": "large amount",
               "summary": "Use billing.create_invoice: large amount" } }
```

The answer to your decision:

<!-- answer: decision -->
```json
{ "approval_id": "01a292b1-5c1e-7f5a-9a51-3c1f0c7d2e44", "decision": "accept" }
```

### Authz check

`decision` is `allow`, `deny` or `ask`; `source` is who decided: `agent` (its own tool list), `namespace` or `installation` (that
authz-svc), or `none` (nobody is asked).

<!-- answer: authz check -->
```json
{ "decision": "deny", "reason": "over the limit", "source": "namespace" }
```

### Audit item

<!-- answer: audit item -->
```json
{ "at": "2026-12-20T09:19:35.326229Z", "namespace_id": "01a2925a-859a-749c-80b4-35a0802a2014", "actor": "agent:coder",
  "action": "authz.tool.call", "target": "billing.create_invoice", "outcome": "ask",
  "detail": { "reason": "large amount", "run_id": "4c09dba1-f959-5879-8640-4b9b36751fb5" } }
```

### Status

`ok` is true when every part is `ok`; else the part says why.

<!-- answer: status -->
```json
{
  "ok": true, "parts": { "postgres": "ok", "redis": "ok", "openclaw_enterprise": "ok" }, "bootstrap": { "state": "ready", "errors": 0 },
  "sandbox": { "driver": "kubernetes", "image": "registry.example.com/doublea-sandbox:0.177.4" }, "openai_configured": true,
  "authz_configured": false, "secrets_configured": true, "console_url": "https://console.oce.example.com/console/",
  "limits": { "max_tasks_per_group": 20, "max_parallel_tasks": 4, "max_active_groups": 20 }
}
```

### Console addresses

<!-- answer: console -->
```json
{ "url": "https://console.oce.example.com/console/",
  "namespaces": [{ "namespace": "team-a", "url": "https://console.oce.example.com/console/agents?namespace=ns_28b222ed-216c-4b1b-8326-ca38dca2f678" }] }
```

### Bootstrap state

`errors` has one entry for each item that failed, with the reason.

<!-- answer: bootstrap -->
```json
{ "file": "/etc/oce/bootstrap.yaml", "state": "ready", "errors": {},
  "applied": [{ "item": "namespaces/team-a", "at": "2026-12-20T08:32:01.209072Z" }] }
```

## Every call

Written from the code by `make oce-api-doc`. The same as OpenAPI: `GET /v1/openapi.json`, to click through: `/v1/docs`.
`{namespace}` is the key or the id.

<!-- every call: start (make oce-api-doc) -->

### Calls: Installation

#### `GET /v1/status`

Is everything there, and what is configured. Scope: `read`.

Headers: `x-api-key` (required).

Answer: `200`: the [status](#status).

#### `GET /v1/console`

Where the OpenClaw Enterprise Console opens. Scope: `read`.

The addresses to open in a browser. People sign in there with their own Console account.

Headers: `x-api-key` (required).

Answer: `200`: the [addresses](#console-addresses).

#### `GET /v1/bootstrap`

What the bootstrap file has applied (admin). Scope: `admin`.

Headers: `x-api-key` (required).

Answer: `200`: the [state](#bootstrap-state).

#### `POST /v1/bootstrap`

Apply the bootstrap file again, every item (admin). Scope: `admin`.

Headers: `x-api-key` (required).

Payload: none.

Answer: `200`: the [state](#bootstrap-state).

### Calls: API keys of services (clients)

#### `GET /v1/clients`

List API clients. Scope: `admin`.

Headers: `x-api-key` (required).

Answer: `200`: a list of [clients](#client), without `key`.

#### `POST /v1/clients`

Create an API client; its key is shown once. Scope: `admin`.

Headers: `x-api-key` (required), `content-type: application/json`.

| Field | Type | Required | Notes |
|---|---|---|---|
| `name` | string | **yes** | pattern `^[A-Za-z0-9][A-Za-z0-9 ._-]{1,78}$` |
| `scopes` | list of `read` `run` `configure` `admin` | **yes** |  |
| `namespaces` | list of string | no | null: every namespace; pattern `^[a-z][a-z0-9-]{0,58}[a-z0-9]$` |

```json
{"name": "shop-backend", "scopes": ["run"], "namespaces": ["team-a"]}
```

Answer: `201`: the [client](#client) with its `key`.

#### `POST /v1/clients/{client_id}/rotate`

Give a client a new key; the old one stops working at once. Scope: `admin`.

Headers: `x-api-key` (required).

Payload: none.

Answer: `200`: the [client](#client) with its new `key`; the old one stops working at once.

#### `DELETE /v1/clients/{client_id}`

Delete an API client; its key stops working at once. Scope: `admin`.

Headers: `x-api-key` (required).

Answer: `204` without a body.

### Calls: Namespaces

#### `GET /v1/namespaces`

List the namespaces this key may use. Scope: `read`.

Headers: `x-api-key` (required).

Query: `label` (list of string; key=value; more than one: all must match).

Answer: `200`: a list of [namespaces](#namespace).

#### `POST /v1/namespaces`

Create a namespace. Scope: `configure`.

Headers: `x-api-key` (required), `content-type: application/json`.

| Field | Type | Required | Notes |
|---|---|---|---|
| `key` | string | **yes** | pattern `^[a-z][a-z0-9-]{0,58}[a-z0-9]$` |
| `name` | string | no | at most 200 characters |
| `labels` | object | no | e.g. team, project; at most 30 |
| `limits` | object | no |  |
| `limits.max_tasks_per_group` | whole number | no | 1–1000 |
| `limits.max_parallel_tasks` | whole number | no | 1–200 |
| `limits.max_active_groups` | whole number | no | 1–1000 |
| `limits.max_running_runs` | whole number | no | 1–400 |
| `openai` | object | no |  |
| `openai.api_key` | string | no | not sent: the stored key is kept |
| `openai.base_url` | string | no | needs an own api_key; default: the installation's OPENAI_BASE_URL, else https://api.openai.com/v1; at most 500 characters |
| `openai.models` | list of objects | no | at most 50 |
| `openai.models[].id` | string | **yes** | pattern `^[A-Za-z0-9][A-Za-z0-9._:/-]{0,118}$` |
| `openai.models[].efforts` | list of `none` `minimal` `low` `medium` `high` `xhigh` `max` | no |  |
| `openai.models[].default_effort` | `none` `minimal` `low` `medium` `high` `xhigh` `max` | no |  |
| `openai.default_model` | string | no | pattern `^[A-Za-z0-9][A-Za-z0-9._:/-]{0,118}$` |
| `openai.verify` | boolean | no | ask the endpoint if the key works first; default `true` |
| `authz` | object | no |  |
| `authz.url` | string | **yes** | POST target, AuthZEN access evaluation; at most 500 characters |
| `authz.token` | string | no | sent as Authorization: Bearer; not sent: the stored one is kept. With another host in `url` send it again, or null for an authz-svc without one |
| `authz.timeout_s` | number | no | 0.5–30; default `5` |
| `authz.on_error` | `deny` `ask` | no | default `"deny"` |
| `authz.actions` | list of `run.start` `task_group.create` `tool.call` `codex.command` `codex.file_change` | no | which actions are asked about; default `["run.start", "task_group.create", "tool.call", "codex.command", "codex.file_change"]` |

```json
{"key": "team-a", "name": "Team A", "labels": {"team": "a", "project": "shop"}}
```

Answer: `201`: the [namespace](#namespace).

#### `GET /v1/namespaces/{namespace}`

One namespace. Scope: `read`.

Headers: `x-api-key` (required).

Answer: `200`: the [namespace](#namespace).

#### `PATCH /v1/namespaces/{namespace}`

Change name, labels or limits. Scope: `configure`.

Headers: `x-api-key` (required), `content-type: application/json`.

| Field | Type | Required | Notes |
|---|---|---|---|
| `name` | string | no | at most 200 characters |
| `labels` | object | no | e.g. team, project; at most 30 |
| `limits` | object | no | admin only. Send all limits: one that is not sent goes back to the installation's |
| `limits.max_tasks_per_group` | whole number | no | 1–1000 |
| `limits.max_parallel_tasks` | whole number | no | 1–200 |
| `limits.max_active_groups` | whole number | no | 1–1000 |
| `limits.max_running_runs` | whole number | no | 1–400 |

```json
{"limits": {"max_tasks_per_group": 50, "max_parallel_tasks": 6}}
```

Answer: `200`: the [namespace](#namespace).

#### `DELETE /v1/namespaces/{namespace}`

Delete a namespace and everything it holds. Scope: `configure`.

Headers: `x-api-key` (required).

Query: `force` (boolean; default `false`).

Answer: `204` without a body.

#### `PUT /v1/namespaces/{namespace}/openai`

Set the OpenAI key, base URL and enabled models. Scope: `configure`.

Headers: `x-api-key` (required), `content-type: application/json`.

| Field | Type | Required | Notes |
|---|---|---|---|
| `api_key` | string | no | not sent: the stored key is kept |
| `base_url` | string | no | needs an own api_key; default: the installation's OPENAI_BASE_URL, else https://api.openai.com/v1; at most 500 characters |
| `models` | list of objects | no | at most 50 |
| `models[].id` | string | **yes** | pattern `^[A-Za-z0-9][A-Za-z0-9._:/-]{0,118}$` |
| `models[].efforts` | list of `none` `minimal` `low` `medium` `high` `xhigh` `max` | no |  |
| `models[].default_effort` | `none` `minimal` `low` `medium` `high` `xhigh` `max` | no |  |
| `default_model` | string | no | pattern `^[A-Za-z0-9][A-Za-z0-9._:/-]{0,118}$` |
| `verify` | boolean | no | ask the endpoint if the key works first; default `true` |

```json
{
  "api_key": "sk-your-key",
  "models": [{"id": "gpt-5.6-terra", "efforts": ["low", "medium", "high"], "default_effort": "medium"}],
  "default_model": "gpt-5.6-terra"
}
```

Answer: `200`: the part `openai` of the [namespace](#namespace).

#### `DELETE /v1/namespaces/{namespace}/openai`

Remove the key; the installation's is used again. Scope: `configure`.

Headers: `x-api-key` (required).

Answer: `204` without a body.

### Calls: Agents

#### `GET /v1/namespaces/{namespace}/agents`

List agents; one agent's own GET has its prompt too. Scope: `read`.

Headers: `x-api-key` (required).

Answer: `200`: a list of [agents](#agent), without `profile`.

#### `GET /v1/namespaces/{namespace}/agents/{agent}`

One agent, with its prompt and its state in OpenClaw Enterprise. Scope: `read`.

Headers: `x-api-key` (required).

Answer: `200`: the [agent](#agent).

#### `PUT /v1/namespaces/{namespace}/agents/{agent}`

Create an agent, or replace it. Scope: `configure`.

Headers: `x-api-key` (required), `content-type: application/json`.

| Field | Type | Required | Notes |
|---|---|---|---|
| `name` | string | **yes** | at most 200 characters |
| `description` | string | no | at most 2,000 characters |
| `instructions` | string | no | plain text; or use profile; at most 50,000 characters |
| `profile` | object | no |  |
| `profile.role` | string | **yes** | at most 20,000 characters |
| `profile.goals` | list of string | no |  |
| `profile.do` | list of string | no |  |
| `profile.dont` | list of string | no |  |
| `profile.output_format` | string | no |  |
| `profile.examples` | list of object | no |  |
| `skills` | list of string | no | at most 30; pattern `^[a-z][a-z0-9-]{0,58}[a-z0-9]$` |
| `model` | string | no | pattern `^[A-Za-z0-9][A-Za-z0-9._:/-]{0,118}$` |
| `effort` | `none` `minimal` `low` `medium` `high` `xhigh` `max` | no |  |
| `tools` | list of string | no | web_search, billing.*, billing.get; at most 100; pattern `^(\*\|[a-z0-9_-]+\|[a-z0-9-]+\.(\*\|[a-z0-9_]+))$` |
| `plugins` | list of string | no | Codex plugins, for code tasks; at most 20; pattern `^[a-z][a-z0-9-]{0,58}[a-z0-9]$` |

```json
{
  "name": "Billing helper",
  "instructions": "You answer questions about invoices.",
  "skills": ["invoice-rules"],
  "tools": ["billing.*", "web_search"],
  "plugins": ["code-style"],
  "effort": "medium"
}
```

Answer: `200`: the [agent](#agent).

#### `DELETE /v1/namespaces/{namespace}/agents/{agent}`

Delete an agent; runs that go on finish first. Scope: `configure`.

Headers: `x-api-key` (required).

Answer: `204` without a body.

### Calls: Skill registry

#### `GET /v1/namespaces/{namespace}/skills`

List skills: the namespace's own and the installation's shared ones. Scope: `read`.

Headers: `x-api-key` (required).

Answer: `200`: a list of [items](#catalog-item).

#### `GET /v1/namespaces/{namespace}/skills/{skill}`

One skill with its text. Scope: `read`.

Headers: `x-api-key` (required).

Answer: `200`: the [skill](#catalog-item).

#### `PUT /v1/namespaces/{namespace}/skills/{skill}`

Create or replace a skill. Scope: `configure`.

Headers: `x-api-key` (required), `content-type: application/json`.

| Field | Type | Required | Notes |
|---|---|---|---|
| `name` | string | no | at most 200 characters |
| `description` | string | no | at most 2,000 characters |
| `body` | string | no | markdown; at most 100,000 characters |
| `skill_md` | string | no | a whole SKILL.md with front matter; at most 100,000 characters |

```json
{"skill_md": "---\nname: Invoice rules\ndescription: How we write invoices\n---\nAlways show the tax."}
```

Answer: `200`: the [skill](#catalog-item).

#### `DELETE /v1/namespaces/{namespace}/skills/{skill}`

Delete a skill and take it off every agent. Scope: `configure`.

Headers: `x-api-key` (required).

Answer: `204` without a body.

### Calls: Codex plugins

#### `GET /v1/namespaces/{namespace}/plugins`

List Codex plugins. Scope: `read`.

Headers: `x-api-key` (required).

Answer: `200`: a list of [items](#catalog-item).

#### `GET /v1/namespaces/{namespace}/plugins/{plugin}`

One Codex plugin. Scope: `read`.

Headers: `x-api-key` (required).

Answer: `200`: the [plugin](#catalog-item).

#### `PUT /v1/namespaces/{namespace}/plugins/{plugin}`

Add or replace a Codex plugin. Scope: `configure`.

Headers: `x-api-key` (required), `content-type: application/json`.

| Field | Type | Required | Notes |
|---|---|---|---|
| `marketplace` | string | **yes** | https git URL; at most 500 characters |
| `ref` | string | no | branch, tag or commit; name a commit to pin it; pattern `^[A-Za-z0-9][A-Za-z0-9._/-]{0,199}$` |
| `plugin` | string | **yes** | pattern `^[A-Za-z0-9][A-Za-z0-9._-]{0,99}$` |
| `token` | string | no | for a private repository; not sent: kept |

```json
{"marketplace": "https://github.com/acme/codex-plugins", "ref": "v1.4.0", "plugin": "code-style"}
```

Answer: `200`: the [plugin](#catalog-item).

#### `DELETE /v1/namespaces/{namespace}/plugins/{plugin}`

Remove a Codex plugin. Scope: `configure`.

Headers: `x-api-key` (required).

Answer: `204` without a body.

### Calls: Sandboxes

#### `GET /v1/namespaces/{namespace}/sandboxes`

List sandboxes. Scope: `read`.

Headers: `x-api-key` (required).

Answer: `200`: a list of [items](#catalog-item).

#### `GET /v1/namespaces/{namespace}/sandboxes/{sandbox}`

One sandbox. Scope: `read`.

Headers: `x-api-key` (required).

Answer: `200`: the [sandbox](#catalog-item).

#### `PUT /v1/namespaces/{namespace}/sandboxes/{sandbox}`

Create or replace a sandbox. Scope: `configure`.

Headers: `x-api-key` (required), `content-type: application/json`.

| Field | Type | Required | Notes |
|---|---|---|---|
| `description` | string | no | at most 2,000 characters |
| `mode` | `read-only` `workspace-write` | no | default `"workspace-write"` |
| `network` | `off` `on` | no | default `"off"` |
| `approval` | `never` `on-request` `every-write` | no | default `"never"` |
| `image` | string | no | pattern `^[A-Za-z0-9][A-Za-z0-9._/:@-]*$` |
| `cpus` | string | no | 0.1 or more; pattern `^[0-9]{1,2}(\.[0-9]{1,2})?$` |
| `memory` | string | no | 256m or more, e.g. 512m, 4g; pattern `^[1-9][0-9]{0,4}[mg]$` |
| `timeout_s` | whole number | no | 60–14400; default `3600` |
| `max_tool_calls` | whole number | no | 0–2000; default `200` |
| `max_concurrent` | whole number | no | runs at once per agent; 1–200; default `20` |
| `effort` | `none` `minimal` `low` `medium` `high` `xhigh` `max` | no | default `"medium"` |

```json
{"network": "off", "approval": "on-request", "cpus": "2", "memory": "4g", "timeout_s": 3600}
```

Answer: `200`: the [sandbox](#catalog-item).

#### `DELETE /v1/namespaces/{namespace}/sandboxes/{sandbox}`

Delete a sandbox. Scope: `configure`.

Headers: `x-api-key` (required).

Answer: `204` without a body.

### Calls: Service adapters

#### `GET /v1/namespaces/{namespace}/services`

List service adapters. Scope: `read`.

Headers: `x-api-key` (required).

Answer: `200`: a list of [items](#catalog-item).

#### `GET /v1/namespaces/{namespace}/services/{service}`

One service adapter. Scope: `read`.

Headers: `x-api-key` (required).

Answer: `200`: the [service](#catalog-item).

#### `PUT /v1/namespaces/{namespace}/services/{service}`

Connect a service: its calls become tools of agents. Scope: `configure`.

Headers: `x-api-key` (required), `content-type: application/json`.

| Field | Type | Required | Notes |
|---|---|---|---|
| `description` | string | no | at most 2,000 characters |
| `base_url` | string | **yes** | at most 500 characters |
| `auth` | object | no | default `{"type": "none"}` |
| `auth.type` | `none` `bearer` `header` | no | default `"none"` |
| `auth.header` | string | no |  |
| `secret` | string | no | the token or header value; not sent: kept |
| `timeout_s` | number | no | 1–300; default `30` |
| `tools` | list of objects | **yes** | at most 60 |
| `tools[].name` | string | **yes** | pattern `^[a-z][a-z0-9_]{0,35}$` |
| `tools[].description` | string | **yes** | at most 2,000 characters |
| `tools[].method` | `GET` `POST` `PUT` `PATCH` `DELETE` | no | default `"POST"` |
| `tools[].path` | string | **yes** | may hold {params}; pattern `^/[^\s?#]*$` |
| `tools[].params` | object | no | JSON Schema, an object; default `{"type": "object", "properties": {}}` |

```json
{
  "description": "Our billing system",
  "base_url": "https://billing.example.com/api",
  "auth": {"type": "bearer"},
  "secret": "token-of-billing",
  "tools": [
    {
      "name": "get_invoice",
      "description": "Read one invoice",
      "method": "GET",
      "path": "/invoices/{id}",
      "params": {"type": "object", "properties": {"id": {"type": "string"}}, "required": ["id"]}
    }
  ]
}
```

Answer: `200`: the [service](#catalog-item).

#### `DELETE /v1/namespaces/{namespace}/services/{service}`

Disconnect a service. Scope: `configure`.

Headers: `x-api-key` (required).

Answer: `204` without a body.

### Calls: Repositories

#### `GET /v1/namespaces/{namespace}/repositories`

List repositories. Scope: `read`.

Headers: `x-api-key` (required).

Answer: `200`: a list of [items](#catalog-item).

#### `GET /v1/namespaces/{namespace}/repositories/{repository}`

One repository. Scope: `read`.

Headers: `x-api-key` (required).

Answer: `200`: the [repository](#catalog-item).

#### `PUT /v1/namespaces/{namespace}/repositories/{repository}`

Add or replace a repository for code tasks. Scope: `configure`.

Headers: `x-api-key` (required), `content-type: application/json`.

| Field | Type | Required | Notes |
|---|---|---|---|
| `url` | string | **yes** | https://github.com/acme/shop(.git); at most 500 characters |
| `default_branch` | string | no | pattern `^[A-Za-z0-9][A-Za-z0-9._/-]{0,199}$`; default `"main"` |
| `token` | string | no | push and pull requests; none: read only, patches |
| `pull_requests` | boolean | no | default `true` |
| `api_url` | string | no | GitHub Enterprise: https://ghe.acme.com/api/v3; at most 500 characters |

```json
{"url": "https://github.com/acme/shop", "default_branch": "main", "token": "github-token"}
```

Answer: `200`: the [repository](#catalog-item).

#### `DELETE /v1/namespaces/{namespace}/repositories/{repository}`

Remove a repository. Scope: `configure`.

Headers: `x-api-key` (required).

Answer: `204` without a body.

### Calls: authz-svc

#### `POST /v1/namespaces/{namespace}/authz/check`

Ask the authz-svc what an agent may do. Scope: `configure`.

The agent's own tool list first, then the authz-svc: the same question as in a run, plus `check: true` in the context. A start is asked for the client that calls. Nothing is executed.

Headers: `x-api-key` (required), `content-type: application/json`.

| Field | Type | Required | Notes |
|---|---|---|---|
| `agent` | string | **yes** | pattern `^[a-z][a-z0-9-]{0,58}[a-z0-9]$` |
| `action` | `run.start` `task_group.create` `tool.call` `codex.command` `codex.file_change` | no | default `"tool.call"` |
| `resource` | string | no | tool.call: the tool, e.g. billing.create_invoice; codex.command: the command; codex.file_change: the folder. Not for the start of a run or task group; at most 300 characters |
| `context` | object | no |  |

```json
{"agent": "assistant", "action": "tool.call", "resource": "billing.get_invoice"}
```

Answer: `200`: the [decision](#authz-check).

#### `PUT /v1/namespaces/{namespace}/authz`

Set the authz-svc that decides for this namespace (admin). Scope: `admin`.

Headers: `x-api-key` (required), `content-type: application/json`.

| Field | Type | Required | Notes |
|---|---|---|---|
| `url` | string | **yes** | POST target, AuthZEN access evaluation; at most 500 characters |
| `token` | string | no | sent as Authorization: Bearer; not sent: the stored one is kept. With another host in `url` send it again, or null for an authz-svc without one |
| `timeout_s` | number | no | 0.5–30; default `5` |
| `on_error` | `deny` `ask` | no | default `"deny"` |
| `actions` | list of `run.start` `task_group.create` `tool.call` `codex.command` `codex.file_change` | no | which actions are asked about; default `["run.start", "task_group.create", "tool.call", "codex.command", "codex.file_change"]` |

```json
{
  "url": "https://authz.example.com/access/v1/evaluation",
  "token": "token-of-your-authz-svc",
  "on_error": "deny"
}
```

Answer: `200`: the settings without `token`, with `token_set` and `source`.

#### `DELETE /v1/namespaces/{namespace}/authz`

Remove it; the installation's authz-svc decides (admin). Scope: `admin`.

Headers: `x-api-key` (required).

Answer: `204` without a body.

### Calls: Mode 1: ask an agent

#### `POST /v1/namespaces/{namespace}/agents/{agent}/ask`

Ask an agent. Scope: `run`.

202 while the run goes on; 200 when it ended within `wait_s`.

Headers: `x-api-key` (required), `content-type: application/json`, `Idempotency-Key` (optional: The same key and body: the same run).

| Field | Type | Required | Notes |
|---|---|---|---|
| `message` | string | **yes** | at most 200,000 characters |
| `conversation` | string | no | pattern `^[A-Za-z0-9._:-]+$` |
| `user` | string | no | the person behind the call, for authz and audit; at most 200 characters |
| `wait_s` | number | no | 0–600; default `0` |
| `metadata` | object | no |  |

```json
{"message": "Is invoice 42 paid?", "conversation": "ticket-981", "user": "kim@example.com", "wait_s": 60}
```

Answer: `200`, `202`: the [run](#run).

### Calls: Runs

#### `GET /v1/namespaces/{namespace}/runs`

List runs, newest first. Scope: `read`.

Headers: `x-api-key` (required).

Query: `status` (string), `agent` (string), `task_group` (string), `schedule` (string), `metadata` (list of string; key=value of the metadata, e.g. issue=ENG-12; more than one: all must match), `limit` (whole number; 1–200; default `50`), `offset` (whole number; at least 0; default `0`).

Answer: `200`: a list of [runs](#run).

#### `GET /v1/namespaces/{namespace}/runs/{run_id}`

One run; wait_s waits for its end. Scope: `read`.

Headers: `x-api-key` (required).

Query: `wait_s` (number; 0–600; default `0`).

Answer: `200`: the [run](#run).

#### `POST /v1/namespaces/{namespace}/runs/{run_id}/control`

Stop, pause or resume a run. Scope: `run`.

Headers: `x-api-key` (required), `content-type: application/json`.

| Field | Type | Required | Notes |
|---|---|---|---|
| `action` | `stop` `pause` `resume` | **yes** |  |
| `user` | string | no | at most 200 characters |

```json
{"action": "stop"}
```

Answer: `200`: the [run](#run), often still as it was: the change takes some seconds.

#### `POST /v1/namespaces/{namespace}/runs/{run_id}/message`

Say something to a run that is going on. Scope: `run`.

Headers: `x-api-key` (required), `content-type: application/json`.

| Field | Type | Required | Notes |
|---|---|---|---|
| `text` | string | **yes** | at most 20,000 characters |
| `user` | string | no | at most 200 characters |

```json
{"text": "Use EUR, not USD"}
```

Answer: `200`: the [run](#run).

#### `POST /v1/namespaces/{namespace}/runs/{run_id}/approvals/{approval_id}`

Decide what a run waits for. Scope: `run`.

Headers: `x-api-key` (required), `content-type: application/json`.

| Field | Type | Required | Notes |
|---|---|---|---|
| `decision` | `accept` `accept_for_run` `decline` `cancel` | **yes** |  |
| `user` | string | no | at most 200 characters |

```json
{"decision": "accept", "user": "kim@example.com"}
```

Answer: `200`: the [decision](#approval).

#### `GET /v1/namespaces/{namespace}/runs/{run_id}/events`

A run's events, live (SSE). Scope: `read`.

Headers: `x-api-key` (required), `Last-Event-ID` (optional: go on after this event).

Query: `since` (whole number).

Answer: `200`: [events](#events).

### Calls: Mode 2: assign tasks

#### `POST /v1/namespaces/{namespace}/task-groups`

Create a task group; its tasks start at once. Scope: `run`.

201; 200 with the group of the first call when the Idempotency-Key was used before.

Headers: `x-api-key` (required), `content-type: application/json`, `Idempotency-Key` (optional: The same key and body: the same run).

| Field | Type | Required | Notes |
|---|---|---|---|
| `name` | string | **yes** | at most 200 characters |
| `context` | string | no | goes to every task, e.g. the issue; at most 100,000 characters |
| `tasks` | list of objects | **yes** | at most 1,000 |
| `tasks[].key` | string | **yes** | pattern `^[a-z][a-z0-9-]{0,58}[a-z0-9]$` |
| `tasks[].title` | string | **yes** | at most 200 characters |
| `tasks[].instructions` | string | **yes** | at most 100,000 characters |
| `tasks[].agent` | string | **yes** | pattern `^[a-z][a-z0-9-]{0,58}[a-z0-9]$` |
| `tasks[].kind` | `code` `ask` | no | default `"code"` |
| `tasks[].depends_on` | list of string | no | at most 200; pattern `^[a-z][a-z0-9-]{0,58}[a-z0-9]$` |
| `tasks[].run_if` | `all_succeeded` `all_finished` | no | default `"all_succeeded"` |
| `tasks[].priority` | whole number | no | -100–100; default `0` |
| `tasks[].max_attempts` | whole number | no | 1–10; default `1` |
| `tasks[].review` | `none` `person` | no | default `"none"` |
| `tasks[].sandbox` | string | no | pattern `^[a-z][a-z0-9-]{0,58}[a-z0-9]$` |
| `tasks[].repository` | string | no | pattern `^[a-z][a-z0-9-]{0,58}[a-z0-9]$` |
| `max_parallel` | whole number | no | 1–200 |
| `on_failure` | `skip_dependents` `stop_all` `continue` | no | default `"skip_dependents"` |
| `user` | string | no | at most 200 characters |
| `metadata` | object | no |  |

```json
{
  "name": "ISSUE-7: refunds",
  "context": "Customers must be able to ask for a refund.",
  "max_parallel": 3,
  "tasks": [
    {
      "key": "api",
      "title": "Refund API",
      "instructions": "Add POST /refunds with tests.",
      "agent": "coder",
      "repository": "shop"
    },
    {
      "key": "page",
      "title": "Refund page",
      "instructions": "Add the refund form.",
      "agent": "coder",
      "repository": "shop"
    },
    {
      "key": "check",
      "title": "Put it together",
      "instructions": "Connect page and API, run all tests.",
      "agent": "coder",
      "repository": "shop",
      "depends_on": ["api", "page"],
      "max_attempts": 3,
      "review": "person"
    }
  ]
}
```

Answer: `200`, `201`: the [task group](#task-group).

#### `GET /v1/namespaces/{namespace}/task-groups`

List task groups, newest first. Scope: `read`.

Headers: `x-api-key` (required).

Query: `status` (string), `metadata` (list of string; key=value of the metadata, e.g. issue=ENG-12; more than one: all must match), `limit` (whole number; 1–200; default `50`), `offset` (whole number; at least 0; default `0`).

Answer: `200`: a list of [task groups](#task-group).

#### `GET /v1/namespaces/{namespace}/task-groups/{group_id}`

One task group with its tasks; wait_s waits for its end, a review or an approval. Scope: `read`.

Headers: `x-api-key` (required).

Query: `wait_s` (number; 0–600; default `0`).

Answer: `200`: the [task group](#task-group).

#### `GET /v1/namespaces/{namespace}/task-groups/{group_id}/events`

A task group's events, live (SSE). Scope: `read`.

Headers: `x-api-key` (required), `Last-Event-ID` (optional: go on after this event).

Query: `since` (whole number).

Answer: `200`: [events](#events).

#### `GET /v1/namespaces/{namespace}/task-groups/{group_id}/tasks/{task}`

One task with its whole answer, patch and feedback. Scope: `read`.

Headers: `x-api-key` (required).

Answer: `200`: the [task](#task).

#### `POST /v1/namespaces/{namespace}/task-groups/{group_id}/control`

Pause, resume or cancel a task group. Scope: `run`.

pause: running tasks go on, nothing new starts. cancel: running tasks are stopped, waiting ones canceled.

Headers: `x-api-key` (required), `content-type: application/json`.

| Field | Type | Required | Notes |
|---|---|---|---|
| `action` | `pause` `resume` `cancel` | **yes** |  |

```json
{"action": "pause"}
```

Answer: `200`: the [task group](#task-group), often still as it was: the change takes some seconds.

#### `POST /v1/namespaces/{namespace}/task-groups/{group_id}/tasks`

Add tasks to a task group. Scope: `run`.

New tasks may depend on old ones. A finished group goes on.

Headers: `x-api-key` (required), `content-type: application/json`.

| Field | Type | Required | Notes |
|---|---|---|---|
| `tasks` | list of objects | **yes** | at most 1,000 |
| `tasks[].key` | string | **yes** | pattern `^[a-z][a-z0-9-]{0,58}[a-z0-9]$` |
| `tasks[].title` | string | **yes** | at most 200 characters |
| `tasks[].instructions` | string | **yes** | at most 100,000 characters |
| `tasks[].agent` | string | **yes** | pattern `^[a-z][a-z0-9-]{0,58}[a-z0-9]$` |
| `tasks[].kind` | `code` `ask` | no | default `"code"` |
| `tasks[].depends_on` | list of string | no | at most 200; pattern `^[a-z][a-z0-9-]{0,58}[a-z0-9]$` |
| `tasks[].run_if` | `all_succeeded` `all_finished` | no | default `"all_succeeded"` |
| `tasks[].priority` | whole number | no | -100–100; default `0` |
| `tasks[].max_attempts` | whole number | no | 1–10; default `1` |
| `tasks[].review` | `none` `person` | no | default `"none"` |
| `tasks[].sandbox` | string | no | pattern `^[a-z][a-z0-9-]{0,58}[a-z0-9]$` |
| `tasks[].repository` | string | no | pattern `^[a-z][a-z0-9-]{0,58}[a-z0-9]$` |

```json
{
  "tasks": [
    {
      "key": "docs",
      "title": "Document it",
      "instructions": "Describe the refund API.",
      "agent": "coder",
      "repository": "shop",
      "depends_on": ["check"]
    }
  ]
}
```

Answer: `201`: the [task group](#task-group).

#### `POST /v1/namespaces/{namespace}/task-groups/{group_id}/tasks/{task}/review`

Approve, send back or reject a task in review. Scope: `run`.

rework runs the task again in the same session with your feedback, as often as it takes.

Headers: `x-api-key` (required), `content-type: application/json`.

| Field | Type | Required | Notes |
|---|---|---|---|
| `decision` | `approve` `rework` `reject` | **yes** |  |
| `feedback` | string | no | at most 50,000 characters |
| `user` | string | no | at most 200 characters |

```json
{"decision": "rework", "feedback": "The button must say Refund.", "user": "kim@example.com"}
```

Answer: `200`: the [task](#task).

#### `POST /v1/namespaces/{namespace}/task-groups/{group_id}/tasks/{task}/retry`

Run an ended task again, with what to do better. Scope: `run`.

Skipped tasks that need it wait for it again. A task whose dependents have run cannot run again. The payload may be left out.

Headers: `x-api-key` (required), `content-type: application/json`.

| Field | Type | Required | Notes |
|---|---|---|---|
| `feedback` | string | no | what to do differently; at most 50,000 characters |
| `user` | string | no | at most 200 characters |

```json
{"feedback": "Use the existing Money type."}
```

Answer: `200`: the [task](#task).

#### `POST /v1/namespaces/{namespace}/task-groups/{group_id}/tasks/{task}/cancel`

Cancel one task; tasks that need it are skipped. Scope: `run`.

Headers: `x-api-key` (required).

Payload: none.

Answer: `200`: the [task](#task), often still as it was: the change takes some seconds.

#### `POST /v1/namespaces/{namespace}/task-groups/{group_id}/tasks/{task}/message`

Say something to a running task. Scope: `run`.

Headers: `x-api-key` (required), `content-type: application/json`.

| Field | Type | Required | Notes |
|---|---|---|---|
| `text` | string | **yes** | at most 20,000 characters |
| `user` | string | no | at most 200 characters |

```json
{"text": "The tests are in tests/refunds"}
```

Answer: `200`: the [task](#task).

### Calls: Channels and messages

#### `GET /v1/namespaces/{namespace}/channels`

List channels. Scope: `read`.

Headers: `x-api-key` (required).

Answer: `200`: a list of [channels](#channel).

#### `GET /v1/namespaces/{namespace}/channels/{channel}`

One channel. Scope: `read`.

Headers: `x-api-key` (required).

Answer: `200`: the [channel](#channel).

#### `PUT /v1/namespaces/{namespace}/channels/{channel}`

Connect Slack, Google Chat or a webhook, or replace it. Scope: `configure`.

Headers: `x-api-key` (required), `content-type: application/json`.

| Field | Type | Required | Notes |
|---|---|---|---|
| `kind` | `slack` `google_chat` `webhook` | **yes** |  |
| `description` | string | no | at most 2,000 characters |
| `secret` | string | no | slack: xoxb-… or https://hooks.slack.com/…; google_chat: the webhook URL; webhook: the signing secret. Not sent: kept |
| `to` | string | no | slack with a bot token: channel id C…, or a member id U… for a direct message; pattern `^[A-Za-z0-9_#.-]{1,100}$` |
| `url` | string | no | webhook: the POST target; at most 500 characters |
| `events` | list of `approval.needed` `task.review_needed` `task.finished` `group.finished` `run.finished` | no | what this channel is told by itself; at most 20 |
| `link` | string | no | your page about it, e.g. https://app.example.com/issues/{metadata.issue}; pattern `^https?://[^\s<>\|]+$` |

```json
{
  "kind": "slack",
  "secret": "xoxb-your-bot-token",
  "to": "C0123456789",
  "events": ["task.review_needed", "approval.needed"],
  "link": "https://app.example.com/issues/{metadata.issue}"
}
```

Answer: `200`: the [channel](#channel).

#### `DELETE /v1/namespaces/{namespace}/channels/{channel}`

Remove a channel. Scope: `configure`.

Headers: `x-api-key` (required).

Answer: `204` without a body.

#### `POST /v1/namespaces/{namespace}/channels/{channel}/test`

Send a test message now. Scope: `configure`.

200 when the channel took it; 502 `channel_failed` with the reason when it did not.

Headers: `x-api-key` (required).

Payload: none.

Answer: `200`: `{"ok": true}`; 502 `channel_failed` with the reason when it did not arrive.

#### `GET /v1/namespaces/{namespace}/deliveries`

List messages to channels, newest first. Scope: `read`.

Headers: `x-api-key` (required).

Query: `status` (`pending` `sent` `failed`), `channel` (string), `limit` (whole number; 1–200; default `50`), `offset` (whole number; at least 0; default `0`).

Answer: `200`: a list of [deliveries](#delivery).

#### `POST /v1/namespaces/{namespace}/deliveries/{delivery_id}/retry`

Send a failed message again. Scope: `run`.

Headers: `x-api-key` (required).

Payload: none.

Answer: `200`: the [delivery](#delivery).

### Calls: Schedules

#### `GET /v1/namespaces/{namespace}/schedules`

List schedules. Scope: `read`.

Headers: `x-api-key` (required).

Answer: `200`: a list of [schedules](#schedule).

#### `GET /v1/namespaces/{namespace}/schedules/{schedule}`

One schedule: when it runs next, and how it went last time. Scope: `read`.

Headers: `x-api-key` (required).

Answer: `200`: the [schedule](#schedule).

#### `PUT /v1/namespaces/{namespace}/schedules/{schedule}`

Create or replace a schedule; needs the scope run too. Scope: `configure`.

It asks the agent in the name of the client that saved it last, so that client must be allowed to ask.

Headers: `x-api-key` (required), `content-type: application/json`.

| Field | Type | Required | Notes |
|---|---|---|---|
| `agent` | string | **yes** | pattern `^[a-z][a-z0-9-]{0,58}[a-z0-9]$` |
| `message` | string | **yes** | what the agent does each time; at most 50,000 characters |
| `cron` | string | no | minute hour day month weekday: 0 9 * * mon-fri; at most 200 characters |
| `timezone` | string | no | for cron, e.g. Europe/Berlin; at most 60 characters; default `"UTC"` |
| `every_s` | whole number | no | 60–3.1536e+07 |
| `at` | string | no | once, with an offset: 2027-01-31T09:00:00+01:00 |
| `channels` | list of string | no | who gets the answer; at most 10; pattern `^[a-z][a-z0-9-]{0,58}[a-z0-9]$` |
| `send` | `always` `when_needed` | no | when_needed: nothing is sent when the agent has nothing to tell; default `"always"` |
| `remember` | boolean | no | true: one conversation, the agent knows its earlier answers; default `false` |
| `enabled` | boolean | no | default `true` |
| `user` | string | no | the person it is for; at most 200 characters |
| `metadata` | object | no |  |

```json
{
  "agent": "assistant",
  "message": "Look for invoices that are more than 14 days late. List them.",
  "cron": "0 9 * * mon-fri",
  "timezone": "Europe/Berlin",
  "channels": ["team-slack"],
  "send": "when_needed"
}
```

Answer: `200`: the [schedule](#schedule).

#### `DELETE /v1/namespaces/{namespace}/schedules/{schedule}`

Delete a schedule; a run that goes on is not sent any more. Scope: `configure`.

Headers: `x-api-key` (required).

Answer: `204` without a body.

#### `POST /v1/namespaces/{namespace}/schedules/{schedule}/control`

Pause or resume a schedule, or run it now. Scope: `run`.

run_now asks the agent at once, also while the schedule is paused, and changes none of its times.

Headers: `x-api-key` (required), `content-type: application/json`.

| Field | Type | Required | Notes |
|---|---|---|---|
| `action` | `pause` `resume` `run_now` | **yes** |  |

```json
{"action": "run_now"}
```

Answer: `200`: the [schedule](#schedule).

### Calls: Audit

#### `GET /v1/audit`

Everything that was changed or decided (admin). Scope: `admin`.

Headers: `x-api-key` (required).

Query: `action` (string), `outcome` (string), `before` (string), `limit` (whole number; 1–500; default `100`).

Answer: `200`: a list of [audit items](#audit-item).

#### `GET /v1/namespaces/{namespace}/audit`

The same for one namespace. Scope: `configure`.

`action` matches the beginning: `authz.` gives every answer of the authz-svc.

Headers: `x-api-key` (required).

Query: `action` (string), `outcome` (string), `before` (string), `limit` (whole number; 1–500; default `100`).

Answer: `200`: a list of [audit items](#audit-item).

### Calls: OpenClaw Enterprise's own API

#### `GET /v1/occ/{path}`

GET on OpenClaw Enterprise's own API, with its own answer (admin). Scope: `admin`.

Headers: `x-api-key` (required).

Payload: the same method, path, query and body as in OpenClaw Enterprise's API reference; oce-svc adds its own key.

Answer: `200`: OpenClaw Enterprise's own answer and status.

#### `POST /v1/occ/{path}`

POST on OpenClaw Enterprise's own API, with its own answer (admin). Scope: `admin`.

Headers: `x-api-key` (required), `content-type: application/json`.

Payload: the same method, path, query and body as in OpenClaw Enterprise's API reference; oce-svc adds its own key.

Answer: `200`: OpenClaw Enterprise's own answer and status.

#### `PUT /v1/occ/{path}`

PUT on OpenClaw Enterprise's own API, with its own answer (admin). Scope: `admin`.

Headers: `x-api-key` (required), `content-type: application/json`.

Payload: the same method, path, query and body as in OpenClaw Enterprise's API reference; oce-svc adds its own key.

Answer: `200`: OpenClaw Enterprise's own answer and status.

#### `PATCH /v1/occ/{path}`

PATCH on OpenClaw Enterprise's own API, with its own answer (admin). Scope: `admin`.

Headers: `x-api-key` (required), `content-type: application/json`.

Payload: the same method, path, query and body as in OpenClaw Enterprise's API reference; oce-svc adds its own key.

Answer: `200`: OpenClaw Enterprise's own answer and status.

#### `DELETE /v1/occ/{path}`

DELETE on OpenClaw Enterprise's own API, with its own answer (admin). Scope: `admin`.

Headers: `x-api-key` (required).

Payload: the same method, path, query and body as in OpenClaw Enterprise's API reference; oce-svc adds its own key.

Answer: `200`: OpenClaw Enterprise's own answer and status.

<!-- every call: end -->
