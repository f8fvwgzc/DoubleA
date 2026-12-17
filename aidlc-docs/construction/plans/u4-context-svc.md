# Plan U4 — context-svc (R25–R30, R56–R58)

## Ontology and config (declared as code, `services/context-svc/graph/`)
- [x] `.pg` ontology (omnigraph syntax + DoubleA mapping annotations): work, code, knowledge graphs
- [x] ≥ 150 edge types; Workspace, Team, Project, Issue, Task, Artifact, User, Comment, Activity ≥ 15 each (test)
- [x] `context-graph.yaml`: graphs, indexes, sync, sources, code indexing, search, stored queries
- [x] Parser + validator: typed props, enums, `@key`, `@unique`, `@index`, `@range`, `@card`

## Neo4j
- [x] Schema plan/apply from ontology + config: uniqueness, range, text, full-text, vector, relationship indexes
- [x] Typed batch writer (UNWIND per label / rel type); `@card(..1)` edges replace, activity edges append

## Sync (work-svc → context-svc, JSON-RPC, async)
- [x] work-svc: event envelope + async queue after commit; remove old ad-hoc `graph.apply` pushes
- [x] work-svc: events for writes that had none (views, files, admin)
- [x] work-svc RPC `sync.events` (catch-up by sync_id) and `sync.export` (backfill)
- [x] context-svc: `graph.ingest` maps events → typed ops (+ Activity nodes, text references); catch-up; rebuild

## Repository knowledge
- [x] `repositories` table (#23), REST + Cedar `repository.read/manage`, status RPC
- [x] Sources: GitHub App installation token → tarball; local path (dev)
- [x] Tree-sitter AST (Python, JS, TS/TSX, Go, Rust, Java): files, classes, functions, calls, imports, endpoints
- [x] Config + dependencies (pyproject, requirements, package.json, Cargo, go.mod, Dockerfile, compose, workflows, Makefile)
- [x] File data: content in MinIO (content-addressed), metadata + chunks in Neo4j; incremental by sha

## Search and agent context
- [x] context-svc `search.query` (full-text + graph, RRF); work-svc search proxy filtered by Cedar
- [x] Agent methods (`context.issue`, `code.*`, `repo.*`), Cedar-checked via work-svc `authz.check`
- [ ] oce-svc asks context-svc for the context pack (moved to U5)

## Code analysis and settings (third ask)
- [x] Graphify-style analysis (NetworkX): communities, core abstractions, bridges, PageRank, iterations, surprises, questions, possibly unused (R56)
- [x] Edge confidence EXTRACTED / INFERRED / AMBIGUOUS; call kind direct / self / member; language-family resolution
- [x] `context.propose` + `code.affected` for agents proposing issues and files to change (R57)
- [x] `workspace_secrets` table (#24), Fernet; Organization page (admins): GitHub App, OpenAI key (agentic), repositories + graph report (R58)
- [x] GitHub App key stays in work-svc: `secrets.github_token` mints repo-scoped read tokens (R34)
- [x] Search page (`/search`, `/` hotkey) over the Cedar-filtered search proxy
- [x] R59 settings side: OpenAI base URL + key checked by listing models, recent-model picker (efforts, default), `secrets.openai_key` contract; oce-svc router handed over in [u5-model-router.md](u5-model-router.md)
- [x] Embeddings / vector leg: Neo4j vector indexes (filtered by ws), workspace key from `secrets.openai_key`,
      incremental by content hash, chunk carry-over, backfill RPC + CLI; tested with a fake provider
- [ ] Real embeddings run (needs a workspace OpenAI key and NON_AGENTIC=FALSE)
- [ ] Real GitHub App run (needs the user's App ID, key and installation). Connecting repositories per project
      (R76) is planned in [u4-github-repos.md](u4-github-repos.md).

## Fixes (dedicated context-svc session)
- [x] team_member removal unlinks only that member (link ids per link, `a|b` paths, delete → exact edge)
- [x] `graph.ingest` idempotent per event id; a gapped push defers to in-order catch-up (ready for R50 outbox)
- [x] Member calls on common names: assessed, left unresolved and documented (needs type inference)

## Verify
- [x] Unit tests (ontology, parser, extractor, mapping, ingest, embeddings, GitHub tar safety/JWT) + Neo4j integration
- [x] End to end: backfill, live issue update, index this repo, search through work-svc
