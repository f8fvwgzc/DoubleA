# context-svc (U4, R25–R30, R56–R59, R76, R90)

Knowledge graph on Neo4j: the work graph (synced from work-svc) and the code graph (indexed repositories).
Postgres (work-svc) stays the canonical store; context-svc is the source for search, related items and agent context.

## Ontology (declared as code: `services/context-svc/graph/`)
- `ontology/*.pg` (omnigraph syntax + mapping annotations): 46 node types, 228 edge types; each core type has ≥ 15.
- `context-graph.yaml`: graphs, indexes, sync, sources, code indexing, search legs, stored queries.
- `graph.plan` / `graph.apply` create constraints and range, text, full-text, vector and relationship indexes (`dx_*`).

## Sync (R27)
work-svc commits → `activity_log` row (sync_id) → async push `graph.ingest` (batches, retries). The ontology maps
each event to typed ops: nodes, `@card(..1)` edges replaced, Activity nodes + edges, text references
(`ENG-12`, `@agent`, file paths, symbols, commit shas). Gaps are caught up with `sync.events`; `graph.rebuild`
backfills with `sync.export`. Watermark: `(:DxSync {id: 'work-svc'})`.
- **Idempotent per event id** (ready for the outbox, R50): the watermark only moves over contiguous events, so an
  event with `sync_id <= last` was applied and a replay is skipped (`skipped` in the result). A push that leaves
  a gap is not applied: it is deferred to catch-up, which pulls from `last` in order. Backfill rows (`upsert`,
  sync_id 0) are snapshots and always apply. Switching to outbox consumption only changes who calls `apply`.
- Link edges (`@link`) get one `link_id` per link (`team_member:<user>-><team>` when the event id is an endpoint).
  A delete removes exactly the edge its event names (`a|b` path alternatives: a delete carries less than an
  update), e.g. `team_member` deleted with `changes.user_id` unlinks only that user from that team.

## Repositories (R28, R56, R76)
- Sources: GitHub App (token from work-svc `secrets.github_token`, repo-scoped, read) or a local folder under
  `REPO_LOCAL_ROOTS` (dev). Snapshots cached per sha; tar extraction refuses links and escaping paths.
- **Projects (R76)**: a repository is connected from a project's settings and may serve several projects.
  The repository event carries `project_ids`; `RepositoryOfProject` edges are replaced from it (`[]` clears them,
  a payload without the key leaves them). Indexing starts only on `created` or `changes.sync_requested`: a link
  change (`project_linked` / `project_unlinked`), a status echo or a backfill row only updates the graph, and an
  event the ontology refuses starts nothing. `context.propose` and `code.symbol|callers|callees|affected` take
  an optional `project_id`: its repositories, the whole workspace when it has none, NOT_FOUND for a project
  outside the workspace. `context.issue` lists the repositories of the issue's project.
- **Jobs and restarts**: one worker, queue in memory. A queued job is reported `pending` to work-svc (a Sync on a
  `ready` or `error` row too), before the job reports `indexing`. At startup context-svc pages `sync.export`
  (kind `repository`) and queues again the rows still `pending` or `indexing` (incremental, so a repeat is
  cheap); a run that never finishes (the process dies) is resumed `sources.max_resumes` times (3), then `error`.
  Rows in `error` or `ready` wait for a user's Sync. A deleted repository is never indexed again: a queued job is
  skipped and a running one drops what it wrote.
- tree-sitter (Python, JS, TS/TSX, Go, Rust, Java): files, classes, interfaces, functions, methods, calls,
  imports, endpoints (HTTP, JSON-RPC, websocket). Configs: pyproject, requirements, package.json, Cargo, go.mod,
  Dockerfile, compose, workflows, Makefile, `.env.example` (names only; `.env` is never read).
- File content in MinIO (`blobs/<sha256>`), metadata and 60-line chunks in Neo4j. Incremental by sha256.
- Analysis (NetworkX): communities, core abstractions, bridges, PageRank, import cycles, surprises, questions,
  possibly-unused functions → `Community`, `ImportCycle`, `Insight` nodes.

## Embeddings: the vector leg of search (R30)
- **Store: Neo4j vector indexes, not pgvector.** context-svc owns no Postgres (work-svc's is canonical and
  services do not share schemas), the vector sits on the node it describes (one store, one rebuild, no id
  mapping), and Neo4j 2026 filters by workspace inside the index (`WITH [n.ws]`, `SEARCH … WHERE n.ws = $ws`).
  Indexes `dx_vec_issue`, `dx_vec_comment`, `dx_vec_chunk` (cosine, 1536). Ontology interface `Embedded`:
  `embedding`, `emb_hash`, `emb_model`, `emb_dirty`.
- **What**: issues and tasks (title + description), comments (body), code chunks (path + text), `embeddings.targets`.
- **Who pays**: the workspace's OpenAI key and base URL from work-svc `secrets.openai_key` (Organization settings,
  R58/R59), cached 60 s, never logged. Model `text-embedding-3-small` (config; embeddings are not routed by the
  R59 chat-model list). **Off** when there is no key, when NON_AGENTIC is on (the key is an agentic setting; no
  workspace text goes to an AI provider), or `EMBEDDINGS_PROVIDER=none`: search then runs without the vector leg.
- **Incremental**: `emb_hash` = sha256 of the embedded text. Ingest marks written target nodes `emb_dirty`; the
  embedder re-hashes them and calls the API only for changed text. Re-indexed files give unchanged chunks their
  old vector back. A vector is written only if the node still holds the text it came from. Batches of 64,
  retries on 429/5xx with `Retry-After`; a refused key stops that workspace until the key changes.
- **When**: ingest and repository indexing kick the embedder; a sweep every 120 s is the safety net (e.g. a key was
  just saved). Backfill: `embeddings.backfill(workspace_id?, recheck?)` or
  `cd services/context-svc && uv run --env-file ../../.env python -m app.embed backfill [--workspace ID] [--recheck]`.
- **Search**: the query is embedded once (LRU, 4 s timeout; failure = no vector leg) while the full-text legs run;
  nearest issues, tasks, comments and chunks (→ their file) join RRF as leg `vector`. `context.propose` gets it too.
- **HNSW, Redis cache, rerank (R68/R69)**: index settings from `indexes.hnsw` (drift → rebuild); vectors and
  query vectors cached in Redis by model, provider and text hash; a rerank of the top 100 after RRF. Details:
  [rag-and-impact.md](rag-and-impact.md) §1–2.

## Uploads (R77, R78)
- An `attachment` event kicks the document worker (`app/docs/`): one `Document` per (workspace, sha256), linked
  `(Attachment)-[:HAS_CONTENT]->(Document)`; known content is only linked (no download, extraction or embedding).
- New content: bytes via work-svc `files.url` (presigned, checked against the sha256) → `extract.py` (text, code,
  Markdown, HTML, PDF via pypdf, DOCX/PPTX/XLSX; secrets-like files such as `.env` and keys are never read) →
  chunks (`CHUNK_OF_DOCUMENT`, 60 lines / overlap 10, ≤ 3,000 chars) → full-text + embeddings like code chunks.
- Search resolves chunk hits to their Document and lists its uploads, so the same content is one result. A
  Document no upload points at any more is removed with its chunks. Details: [rag-and-impact.md](rag-and-impact.md) §1b.

## JSON-RPC (`POST /rpc`, header `x-service-token` when `SERVICE_RPC_TOKEN` is set)
| Area | Methods |
|---|---|
| Graph | `graph.ingest`, `graph.rebuild`, `graph.status`, `graph.plan`, `graph.apply`, `graph.stats`, `graph.neighbors`, `graph.query` |
| Ontology | `ontology.describe`, `ontology.render` |
| Search | `search.query(workspace_id, q, kinds?, limit)` — full-text (work, code, knowledge), chunks, vector, graph neighbours; group-normalised RRF |
| Embeddings | `embeddings.status(workspace_id)` (on/off + why, counts), `embeddings.backfill(workspace_id?, recheck?)` |
| Repos | `repos.index`, `repos.status`, `repos.remove`, `repo.overview`, `code.file`, `code.deps` |
| Agents | `context.issue`, `context.propose` (optional `project_id`), `context.search` (RAG, ≤ 10 hits), `context.neighbors` (graph, ≤ 50 rows; R90), `code.symbol`, `code.callers`, `code.callees`, `code.affected` — with `agent_id`: refused when NON_AGENTIC, else Cedar `tool.context_read` via work-svc `authz.check` |

## Limits
- Agent reads (`context.*`, `code.*`) are checked by Cedar per workspace, not per team: an agent of one team
  can read other teams' work in the same workspace. `context.search` / `context.neighbors` re-check that every
  returned node is the workspace's (Users carry no `ws` and count when linked into it).
- Issue identifiers (`ENG-12`) are unique per workspace (`@unique(ws, identifier)`), not globally. The old global
  constraint is in `neo4j.retired` and dropped at startup even without prune.
- Full-text legs ask the (global) Lucene indexes for `3 × limit` hits, then keep this workspace's: another
  workspace with many stronger matches can push this one's hits out of those legs (the vector leg filters
  inside the index). Fix later: a workspace term in the index or a larger, paged limit.
- `AND`, `OR`, `NOT` in search text are plain words (lowered), not Lucene operators.
- Member calls on common names (`x.get()`, `db.add()`) stay unresolved on purpose: the receiver's type is unknown
  without type inference, these names hit builtins (dict.get, list.append) far more than repo methods, and a
  false edge skews communities, PageRank and `code.affected`. Checked 2026-12-16: resolving `ClassName.get()`
  through repo classes would match nothing here (receivers are `JSON`, `Object`, constant dicts), so it was not
  added. Calls through an imported module, `self.`/`this.` calls and direct calls are resolved.
- Embeddings have only run against a fake provider in tests; a real run needs a workspace OpenAI key with
  NON_AGENTIC off. The GitHub App source is tested against a fake GitHub and a fake work-svc (`tests/test_repos.py`:
  token → head commit → tarball → index → status, errors without the token); a real run needs the user's App
  (ID, installation, key) saved in Organization settings, from a machine that reaches GitHub.
