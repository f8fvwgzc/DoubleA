# U6 — RAG, similar work, context-impact, plan reviews (R68–R75)

Design: [specs/rag-and-impact.md](../../../specs/rag-and-impact.md). Step 1 done (2026-12-17). Build in this order; each step is
usable on its own. Everything agentic stays off with `NON_AGENTIC=TRUE` (R75).

## 1. context-svc — RAG (R68, R69)
- [x] Embed tasks too: `Task: [title, description]` in `embeddings.targets` + a `dx_vec_task` vector index.
- [x] HNSW options from `indexes.hnsw` (m 16, ef_construction 100, expansion 3); a drifted index is rebuilt.
- [x] Redis embedding cache `ctx:emb:` (float32, keyed by model, provider and text hash) in the embedder; query
      cache `ctx:qemb:` behind the in-process LRU; fail-open (`app/utils/rcache.py`).
- [x] Rerank after RRF on ≤ 100 candidates: fused + cosine (in Neo4j), closed-work penalty, same-file MMR
      (`features/rerank.py`, `search.rerank`). Not built: recency and team/project features (no caller context yet).
- [x] Recall test: HNSW top-10 vs exact cosine (`tests/test_live_rag.py`, `make test-graph`): 1.000.

## 1b. Uploads (R77, R78) — done 2026-12-17
- [x] work-svc: sha256 + path + task on attachments (migration `3f1c2a9b7d10`), same file again → 200
      `deduplicated`, content-addressed MinIO keys, `attachment created/deleted` events, task uploads, DELETE,
      RPC `files.url`.
- [x] context-svc: Document per content hash, extraction (text/code/HTML/PDF/Office, secrets never read), chunks,
      full-text + embeddings, orphan removal; search counts an item once per leg and shows a content once.
- [x] work-svc search: Document hits keep only readable uploads; title rebuilt from their names.
- [x] Frontend: `IssueFiles` on the issue page: file and folder upload (pick or drop), attach to the issue or a
      task, "already here" toast, same-content badge, download, remove (2026-12-17).
- [ ] Uploads from before R78 have no sha256: re-upload them to index them.

## 2. context-svc + work-svc + frontend — similar issues and tasks (R70)
- [ ] `similar.update(label, id)` after (re-)embedding a created / really changed issue or task: kNN top 10 →
      `SIMILAR_TO {score, at}` edges + `sim:` Redis key; incremental neighbour updates.
- [ ] RPC `context.similar(label, id, limit)`; work-svc proxy `GET …/issues/{id}/similar`, `…/tasks/{id}/similar`
      with Cedar filtering; NON_AGENTIC → full-text similarity.
- [ ] Frontend: "Similar issues" in the issue page Properties panel; "Similar tasks" in the task dialog
      (TanStack Query, invalidated by the realtime `similar.updated` event, not polled).

## 3. context-svc — impact engine (R71), `app/impact/`
- [ ] `text.py`: Markdown structure, sentences, tokens, stemming, negation/modal, typo alignment, char/TF-IDF/shingle
      similarity, reorder cap. Port the test cases from assessment-engine (`teh`→`the` typo; `login`→`logout`,
      `http`→`https`, `200ms`→`500ms` real).
- [ ] `fields.py`: number, status matrix, priority, dates, references, labels.
- [ ] `score.py`: noisy-OR, amplify, saturate, escalate; phase/deadline/churn; version bump; propagation to tasks
      (best passage) and blocking links, max 4 hops; conflicts; level + recommendation + actions.
- [ ] Accidental-edit detector (stray tokens, repeated words, pasted fragment, big delete while InProgress,
      quick revert) → `cosmetic` / `suspect`.
- [ ] Hook into `graph.ingest` for issue/task updates; store `Assessment` + `ASSESSES` / `AFFECTS` in the ontology
      (new `.pg` types, edge count rules still hold); `version` on Issue/Task.
- [ ] RPC `impact.get(issue_id)`, `impact.history(issue_id)`; work-svc proxy + **Undo** for `suspect` changes
      (restore from `activity_log`, Cedar `issue.update`).
- [ ] Benchmarks in tests: one assessment of an issue with 50 tasks < 20 ms.

## 4. oce-svc + work-svc + frontend — Review plan (R72)
- [ ] context-svc → work-svc `impact.flag(issue_id, assessment_id)` when InProgress + level ≥ medium (or MAJOR) +
      running work; realtime event; flag cleared on accept/reject.
- [ ] oce-svc `plans.review(issue_id, assessment_id)`: agent prompt from assessment + `context.issue` + running
      Codex progress + issue memory → proposal (actions + evidence).
- [ ] Accept → actions through work-svc tools (Cedar per action; steer or stop a Codex thread). Reject →
      acknowledge (pinned version moves on), tasks continue.
- [ ] Frontend: "Review plan" button + proposal sheet (accept all / per action / reject).

## 5. oce-svc + frontend — Extended Plan (R73)
- [ ] work-svc event "all tasks of issue Done" → oce-svc `plans.extend(issue_id)` (queued, deduplicated).
- [ ] Agent review: acceptance criteria vs. delivered, comments, assessment history, code changes
      (`code.affected`, tests touched) → proposal card.
- [ ] Accept creates tasks/issues through work-svc; dismiss closes the card.

## 6. Agent memory (R74)
- [ ] context-svc `memory.render(scope, id)` → markdown from Decision/Learning/Problem nodes + current state, for
      workspace / team / project / issue; re-rendered on MINOR/MAJOR assessments and run end.
- [ ] oce-svc writes it into the OpenClaw agent workspace before a run; agents write learnings back via
      `knowledge.add`. Proposals cite evidence ids. (superseded by R88: OpenClaw is removed; how memory reaches an
      OpenClaw Enterprise agent is open)

## 7. Checks
- [ ] NON_AGENTIC=TRUE: no embeddings/assessments/proposals, buttons and panels hidden (API 403, UI absent).
- [ ] E2E (mocked OpenAI): edit an InProgress issue → assessment → Review plan → reject → task still running.
- [ ] Specs, `aidlc-state.md`, `audit.md` updated.
