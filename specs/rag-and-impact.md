# RAG, similar work, context-impact and plan reviews (R68–R75)

Design. Build checklist: [plans/u6-rag-impact.md](../aidlc-docs/construction/plans/u6-rag-impact.md).
Source of truth stays Postgres (work-svc). context-svc holds the graph, the vectors and the assessments;
oce-svc's living agents turn them into proposals. Everything agentic is off with `NON_AGENTIC=TRUE` (R75).

## 1. RAG pipeline (R68)
| Step | How | Cost bound |
|---|---|---|
| Text | Issue: title + description · Task: title + description · Comment: body · Code: 60-line chunks (overlap 10) | per changed node |
| Embed | OpenAI `text-embedding-3-small`, **1536-d**, batches of 64, workspace key from `secrets.openai_key` | only nodes whose `emb_hash` (sha256 of the text) or model changed |
| Index | Neo4j vector indexes (**HNSW** m=16, ef_construction=100, binary quantization with 3× full-vector re-scoring, cosine, `ws` stored in the index as a filter). No pgvector, no exact scans | O(log n) per insert |
| Retrieve | in parallel: HNSW kNN (k·4 candidates, `WHERE n.ws = $ws` inside the index) · full-text (Lucene BM25) · graph neighbours | k candidates each |
| Fuse | reciprocal rank fusion (k=60), group-normalised so issues are not buried by code | O(candidates) |
| Rerank | on ≤ 100 candidates (`features/rerank.py`): weighted mean of fused score (0.6) and cosine to the query (0.4, computed in Neo4j from stored vectors, min-max scaled; no vector → the mean), −0.1 for Done/Canceled issues and tasks, then MMR (λ=0.75, same file = near-duplicate) | ≤ 1 Neo4j query per label, O(k·c) |
| Pack | top n with ids, snippets and why (legs, scores) → agents (`context.*`) and the search page | — |

- **Changing model or size**: edit `embeddings.model` / `dimensions` in `graph/context-graph.yaml`, the vector
  index sizes next to it and `Vector(n)` of `Embedded` in `graph/ontology/work.pg`. On start `graph.apply` sees the
  drift and rebuilds the `dx_vec_*` indexes (drop + create); every vector's tag (model + dimensions) is now stale,
  so the embedder re-embeds in the background while search runs without the vector leg.
  `text-embedding-3-large` with `dimensions: 1536` keeps the index size; 3072 doubles memory.
- **HNSW tuning**: `indexes.hnsw` in the yaml (`m`, `ef_construction`, `expansion`); a change rebuilds the indexes.
  Query `k` = 2 × limit per label. Recall@10 against exact cosine is measured in `make test-graph`
  (`tests/test_live_rag.py`, 1,000 clustered 1536-d vectors): 1.000 on 2026-12-17.
- **No slow paths**: no all-pairs similarity, no full scans, no per-request re-embedding of stored text, LLM rerank only
  as an opt-in for agent context packs (off by default).

## 1b. Uploads (R77, R78)
Hybrid search = the full-text (BM25), vector (HNSW) and graph legs above, fused and reranked; uploads join all three.

| Step | Where | What |
|---|---|---|
| Upload | work-svc `POST /issues/{id}/attachments`, `POST /tasks/{id}/attachments` (form: `file`, optional `path` for a folder upload) | sha256 of the bytes; same issue/task + same name/path + same sha256 → the existing attachment is returned (`deduplicated: true`), nothing is written. Bytes are content-addressed in MinIO (`{ws}/blobs/{sha256}`, stored once). Then an `attachment created` sync event. |
| Fetch | context-svc → work-svc RPC `files.url(attachment_id)` | a 5-minute presigned MinIO URL; context-svc never holds work-svc's bucket keys. Bytes are checked against the sha256. |
| Document | context-svc graph | one `Document` per (workspace, sha256): `(Attachment)-[:HAS_CONTENT]->(Document)`. If it exists, the new attachment is only linked: no download, no extraction, no embedding. |
| Extract | `app/docs/extract.py` | by type/extension: text, Markdown, code, JSON/YAML/CSV/XML, HTML (tags stripped), PDF (`pypdf`), DOCX/PPTX/XLSX (their XML). Size and zip-member limits; binary or unknown → `unsupported` (name still searchable). |
| Chunk | same as code | 60 lines, overlap 10 → `(Chunk)-[:CHUNK_OF_DOCUMENT]->(Document)`; the `chunk_text` full-text index and the embedder (`Chunk` target) pick them up. |
| Delete | work-svc `DELETE /attachments/{id}` → `attachment deleted` | the MinIO object goes with the last upload of that content; context-svc removes a `Document` (and its chunks) that no upload points at. |
| Find | search legs | each item counts once per leg (several matching chunks do not add up); a chunk hit resolves to its `Document`; the `Document` carries the names it was uploaded under (`title`) and the attachments (`attachments`), so identical content is one result. work-svc keeps only the attachments the caller may read (Cedar `issue.read`). |

## 2. Redis cache (R69)
| Key | Value | TTL / invalidation |
|---|---|---|
| `ctx:emb:{model@dims}:{provider}:{sha256}` | float32 bytes (6 KB for 1536-d) | 30 days; same text → no API call, shared by context-svc replicas, re-indexes and workspaces |
| `ctx:qemb:{model@dims}:{provider}:{sha256(query)}` | query vector (after an in-process LRU) | 1 day |
| `ctx:sim:{ws}:{label}:{id}` | `[{id, score}]` top 10 (step 2) | replaced when the list is recomputed; deleted on node delete |
`provider` = hash of the base URL, so two endpoints serving a model of the same name never share vectors. The
vector of record stays on the Neo4j node; Redis is a cache (losing it costs API calls, not data). Fail-open: Redis
down → misses, retried after 30 s (`cache` in the yaml, `app/utils/rcache.py`).

## 3. Similar issues and tasks (R70)
Not a search per page view. Event-driven:
1. An issue or task is **created**, or its title/description changes **and** the impact engine (§4) does not call it
   cosmetic (typo, whitespace, reorder) → the embedder writes the new vector.
2. Right after, `similar.update(node)`: one HNSW kNN (top 10, same workspace, same label, not itself) → stored as
   `SIMILAR_TO {score, at}` edges (replacing the old ones) + `sim:` cache.
3. Neighbours are updated incrementally: for each new neighbour whose 10th score is lower, insert into its list
   (≤ 10 writes). No global recomputation.
4. The issue page (Properties panel) and the task dialog read `context.similar(label, id)` → Redis, else the edges.
   work-svc proxies it with Cedar (only items the viewer may read).
With `NON_AGENTIC=TRUE` the list comes from full-text similarity (title terms, BM25) at the same moments.

## 4. Context-impact engine (R71) — `services/context-svc/app/impact/`
A Python port of the assessment-engine model (`docs/SCORING.md` there), deterministic, no AI by default.
- **Input**: the work-svc event (old values are read from the graph before ingest writes, as today) + the item's
  neighbourhood from the graph: parent issue, sibling tasks, blocking/blocked, assignees, estimates, due dates.
- **Field magnitude** `m ∈ [0,1]`: number (log ratio), status (transition-risk matrix), priority (rank delta), dates
  (compression), references (assignee/project), labels (Jaccard + significant labels), **text** (below).
- **Text**: Markdown structure (list items, checkboxes), sentences, tokens, stop words, light stemming, negation and
  modal verbs; **typo alignment** (`teh`→`the` is a typo; `login`→`logout`, `http`→`https`, `200ms`→`500ms` are not);
  similarity = char (short texts) + TF-IDF + word-bigram shingles, plus embedding cosine when vectors exist;
  reorder-only edits capped at 0.05.
- **Accidental-edit signals**: stray tokens (keyboard runs, repeated words, pasted fragments, unmatched brackets,
  text from another issue), whole-paragraph deletes in an InProgress issue, edits undone within minutes. They make
  the change *cosmetic* or *suspect*; a suspect change offers **Undo** (work-svc restores from `activity_log`).
- **Scores**: field risk = severity × m; noisy-OR across fields; amplified by phase (InProgress = 1.0), deadline and
  churn; **version bump** MAJOR / MINOR / PATCH per issue and task (stored as `version` on the node).
- **Propagation**: to tasks by changed-passage relevance (best single passage), to blocked/blocking items, with
  decay per hop (max 4). Each affected item gets a level and an action: update scope, obsolete candidate,
  re-estimate, reschedule, cancel or rehome, re-verify, notify.
- **Conflicts**: orphaned work, task due after issue, blocker due too late, estimate overflow, blocking cycles.
- **Decision**: score → level (none < 0.05 ≤ low < 0.25 ≤ medium < 0.5 ≤ high < 0.75 ≤ critical) → no action ·
  notify · review · partial re-plan · full re-plan, with the reasons.
- **Stored** as an `Assessment` node (`ASSESSES` the changed item, `AFFECTS {score, level, action}` the others),
  so agents and the UI read the same facts. Performance: microseconds per item; texts analysed once per event.

**Why events, not database triggers**: the work-svc event stream is already ordered (`sync_id`), carries old → new
values, is caught up after outages, and keeps logic out of Postgres. context-svc assesses inside `graph.ingest`.

## 5. Review plan (R72)
1. An InProgress issue (or one of its tasks) changes → assessment level ≥ medium (or a MAJOR bump) and the issue has
   running work → context-svc calls work-svc `impact.flag(issue_id, assessment_id)` → realtime event → the issue
   page shows **Review plan** (with the level and the top reasons).
2. Click → work-svc (Cedar `agent.run`-style check) → oce-svc `plans.review(issue_id, assessment_id)` → the issue's
   agent (else the workspace's first agent that fits, R89; none → 409) builds a proposal from: the assessment, `context.issue`, the running Codex
   thread's progress (run events, diff so far), the issue memory (§7).
3. Proposal = actions with evidence: keep going / update task scope / re-estimate / pause or cancel a run / new
   task / split. **Accept** → applied through work-svc tools (Cedar per action; a running Codex thread gets a
   steering turn or is stopped). **Reject** → the assessment is acknowledged (the tasks' pinned version moves to the
   new one) and the in-progress tasks continue untouched.
4. Runs are never paused just because a review is open; only an accepted proposal changes them.

## 6. Extended Plan (R73)
1. The last open task of an issue becomes Done (people's and agents') → work-svc event → oce-svc
   `plans.extend(issue_id)` (queued, one per issue).
2. The agent reviews the whole issue: description and acceptance criteria vs. delivered tasks, comments, the
   assessment history (what changed during the work), code changes (context-svc: files touched, blast radius
   `code.affected`, tests touched).
3. Proposal card on the issue: gaps against acceptance criteria, follow-up tasks or issues, missing tests/docs,
   risks. Accept creates them through work-svc; dismiss closes the card. The issue status is not changed by it.

## 7. How agents know things (R74)
| Layer | What | Fresh when |
|---|---|---|
| Graph (context-svc) | issues, tasks, comments, people, code, assessments | every event (async, seconds) |
| Context pack | `context.issue` / `context.propose` / `code.*` + latest assessment, per request | every run |
| Knowledge tools (R90) | `knowledge_search {query, kinds?, limit ≤ 10}` → `context.search` (RAG) and `graph_neighbors {label, id, limit ≤ 50}` → `context.neighbors` (the graph), called by the agent during a run | when the agent asks |
| Memory | `memory.md` per workspace / team / project / issue, rendered from Decision / Learning / Problem nodes and the scope's current state | re-rendered on MINOR/MAJOR assessments and when a run ends (the agent writes learnings back via `knowledge.add`) |
- Agents never read Postgres. How oce-svc hands the rendered memory to an agent before a run is open: it was
  planned for the OpenClaw workspace, which R88 removed; the OCE runner sends no memory yet.
- OpenClaw Enterprise has no knowledge or retrieval service of its own, and its pods cannot reach DoubleA's
  services, so RAG and the graph stay in context-svc. An agent on OCE reaches them through the two knowledge tools:
  client tools that oce-svc runs (`features/context_tools.py`). Both need Cedar `tool.context_read`; context-svc
  asks Cedar again with the agent as principal (the same guard as `context.issue`). The workspace and the agent id
  come from the run, never from the model. A result is cut at 12,000 characters and says so. Known limit: the check
  is per workspace, not per team. Later: code-graph tools and agent memory as tools.
- Every proposal lists its evidence (assessment ids, entity ids, memory entries) so a person can see why.

## 8. NON_AGENTIC (R75)
`TRUE`: no embeddings, no impact engine, no Review plan, no Extended Plan, no memory; buttons and panels hidden;
similar work from full-text only. `FALSE`: all on, per workspace once OpenAI is configured (R59).
