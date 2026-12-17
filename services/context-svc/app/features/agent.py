"""Knowledge for agents (R29) and for work-svc on a user's behalf. All reads are scoped to one workspace.

With `agent_id`: refused while NON_AGENTIC is on, and Cedar must allow `tool.context_read` on the
workspace (asked from work-svc, cached briefly). Without it: work-svc already checked the user.
Known limit: the check is per workspace, not per team (an agent of one team can read another team's work).
"""

import statistics
from collections import Counter, defaultdict

from doublea_common import non_agentic
from doublea_common.jsonrpc import FORBIDDEN, INVALID_PARAMS, RpcError

from ..config import ontology, section
from ..graph import db, refs
from ..utils import work
from . import search
from .rpc import rpc

NOT_FOUND = -32004
MAX_Q = 2000  # characters of an agent's search text
SEARCH_LIMIT, NEIGHBORS_LIMIT = 10, 50  # most an agent gets per call (R90)
NODE_SHAPE = "m {.id, .name, .title, .identifier, .path, .qualified_name}"
DEF_SYMBOL = "CLASS_SYMBOL|INTERFACE_SYMBOL|FUNCTION_SYMBOL|METHOD_SYMBOL"
DEF_SHAPE = ("d {.id, .name, .qualified_name, .signature, .docstring, .start_line, .end_line, .degree, .pagerank, "
             ".community, .god, .bridge, .repo}")  # fmt: skip


def rel(*names: str) -> str:
    return "|".join(ontology().edge(n).rel for n in names)


async def guard(agent_id: str | None, ws: str) -> None:
    if not agent_id:
        return
    if non_agentic():
        raise RpcError(FORBIDDEN, "agents are turned off (NON_AGENTIC)")
    action = section("agents").get("cedar_action") or "tool.context_read"
    if not await work.allowed(agent_id, action, "Workspace", ws):
        raise RpcError(FORBIDDEN, f"Cedar denies {action} on this workspace")


async def _repo(ws: str, repository_id: str | None, project_id: str | None = None) -> list[str]:
    """Repositories to read code from: one, the project's (R76; all of the workspace's if it has none), or all.
    A project outside the workspace is NOT_FOUND (a stub project, not synced yet, counts as this workspace's).
    """
    if project_id and not repository_id:
        row = (await db.read(
            f"OPTIONAL MATCH (p:Project {{id: $p}}) WHERE p.ws = $ws OR p.stub "
            f"OPTIONAL MATCH (r:Repository {{ws: $ws}})-[:{rel('RepositoryOfProject')}]->(p) "
            "RETURN count(DISTINCT p) > 0 AS found, collect(DISTINCT r.id) AS ids", ws=ws, p=project_id,
        ))[0]  # fmt: skip
        if not row["found"]:
            raise RpcError(NOT_FOUND, "project not found in this workspace")
        if row["ids"]:
            return sorted(row["ids"])
    rows = await db.read("MATCH (r:Repository {ws: $ws}) WHERE $id IS NULL OR r.id = $id RETURN r.id AS id",
                         ws=ws, id=repository_id)  # fmt: skip
    if repository_id and not rows:
        raise RpcError(NOT_FOUND, "repository not found in this workspace")
    return [r["id"] for r in rows]


def _clamp(limit: int | None, most: int) -> int:
    try:
        return max(1, min(int(limit if limit is not None else most), most))
    except TypeError, ValueError, OverflowError:
        raise RpcError(INVALID_PARAMS, "limit must be a number") from None


def _label(name: str) -> str:
    """Only ontology labels reach Cypher."""
    if name not in ontology().nodes:
        raise RpcError(INVALID_PARAMS, f"unknown label {name!r}", {"labels": sorted(ontology().nodes)})
    return name


@rpc.method("context.search")
async def context_search(workspace_id: str, q: str, kinds: list[str] | None = None, limit: int = 10,
                         agent_id: str | None = None) -> dict:  # fmt: skip
    """RAG for agents (R90): `search.query` (full-text, chunks, vector, graph; fused and reranked), at most
    10 hits, and only nodes of this workspace."""
    await guard(agent_id, workspace_id)
    if kinds is not None and not (isinstance(kinds, list) and all(isinstance(k, str) for k in kinds)):
        raise RpcError(INVALID_PARAMS, "kinds must be a list of labels")
    kinds = [_label(k) for k in kinds] if kinds else None
    out = await search.query(workspace_id, (q or "")[:MAX_Q], kinds, _clamp(limit, SEARCH_LIMIT))
    by: dict[str, list[str]] = defaultdict(list)
    for h in out["items"]:
        by[h["kind"]].append(h["id"])
    mine = set()
    for kind, ids in by.items():  # every hit is checked again: nothing of another workspace leaves
        if kind in ontology().nodes:
            rows = await db.read(f"MATCH (n:{kind}) WHERE n.id IN $ids AND n.ws = $ws RETURN n.id AS id",
                                 ids=ids, ws=workspace_id)  # fmt: skip
            mine |= {r["id"] for r in rows}
    out["items"] = [h for h in out["items"] if h["id"] in mine]
    return out


@rpc.method("context.neighbors")
async def context_neighbors(workspace_id: str, label: str, id: str, limit: int = 50,
                            agent_id: str | None = None) -> list[dict]:  # fmt: skip
    """The knowledge graph around one node for agents (R90), shaped like `graph.neighbors`: at most 50, this
    workspace only. Structural edges first (sorted), then per-event ones (Activity nodes, `@activity` edges: they
    grow with every event, so they are read only up to the limit). Users carry no `ws` (one person, many
    workspaces): a User start node must be a member of this workspace, and a User neighbour counts only next to a
    node of this workspace (so User -> User edges, which carry no workspace, never show). Other nodes without `ws`
    (stubs not synced yet) are left out."""
    await guard(agent_id, workspace_id)
    lbl, most = _label(label), _clamp(limit, NEIGHBORS_LIMIT)
    member = rel("MemberOfWorkspace", "AdministersWorkspace", "GuestOfWorkspace")
    found = await db.read(
        f"MATCH (n:{lbl} {{id: $id}}) WHERE n.ws = $ws OR (n:User AND n.ws IS NULL AND EXISTS {{ "
        f"(n)-[:{member}]-(:Workspace {{id: $ws}}) }}) RETURN n.id AS id LIMIT 1", id=id, ws=workspace_id,
    )  # fmt: skip
    if not found:
        raise RpcError(NOT_FOUND, f"{lbl} not found in this workspace")
    structural, events = _edge_types()
    mine = "WHERE m.ws = $ws OR (n.ws = $ws AND m:User AND m.ws IS NULL)"
    shape = f"RETURN type(r) AS rel, startNode(r) = n AS out, labels(m)[0] AS label, {NODE_SHAPE} AS node"
    rows = await db.read(
        f"MATCH (n:{lbl} {{id: $id}})-[r:{structural}]-(m) {mine} "
        f"WITH n, r, m ORDER BY type(r), labels(m)[0], m.id LIMIT $limit {shape}", id=id, ws=workspace_id, limit=most,
    )  # fmt: skip
    if len(rows) < most:
        rows += await db.read(f"MATCH (n:{lbl} {{id: $id}})-[r:{events}]-(m) {mine} {shape} LIMIT $limit",
                              id=id, ws=workspace_id, limit=most - len(rows))  # fmt: skip
    return rows


def _edge_types() -> tuple[str, str]:
    """Relationship types: structural ones, and per-event ones (to or from Activity, or `@activity`)."""
    edges = ontology().edges.values()
    event = {
        e.rel for e in edges if "Activity" in (e.src, e.dst) or any(k.startswith("activity") for k in e.ann)
    }
    return "|".join(sorted({e.rel for e in edges} - event)), "|".join(sorted(event))


@rpc.method("context.issue")
async def context_issue(workspace_id: str, issue_id: str, agent_id: str | None = None) -> dict:
    await guard(agent_id, workspace_id)
    q = {"id": issue_id, "ws": workspace_id}
    head = await db.read(
        f"MATCH (i:Issue {{id: $id, ws: $ws}}) "
        f"OPTIONAL MATCH (i)-[:{rel('IssueOf')}]->(t:Team) OPTIONAL MATCH (i)-[:{rel('IssueInProject')}]->(p:Project) "
        f"OPTIONAL MATCH (i)-[:{rel('AssignedTo')}]->(a:User) OPTIONAL MATCH (i)-[:{rel('ReportedBy')}]->(r:User) "
        f"OPTIONAL MATCH (i)-[:{rel('HasLabel')}]->(l:Label) "
        "RETURN i {.*} AS issue, t {.id, .name, .key} AS team, p {.id, .name, .status, .description} AS project, "
        "a {.id, .name, .kind} AS assignee, r {.id, .name} AS reporter, collect(l.name) AS labels", **q,
    )  # fmt: skip
    if not head:
        raise RpcError(NOT_FOUND, "issue not found in this workspace")
    out = head[0]
    out["comments"] = await db.read(
        f"MATCH (c:Comment)-[:{rel('CommentOn')}]->(:Issue {{id: $id}}) OPTIONAL MATCH (c)-[:{rel('AuthoredBy')}]->(u) "
        "RETURN c.id AS id, c.body AS body, toString(c.created_at) AS at, u.name AS author ORDER BY at DESC LIMIT 30",
        **q,
    )  # fmt: skip
    out["tasks"] = await db.read(
        f"MATCH (t:Task)-[:{rel('TaskOf')}]->(:Issue {{id: $id}}) RETURN t {{.id, .title, .status, .source}} AS task",
        **q,
    )
    out["related"] = await db.read(
        f"MATCH (i:Issue {{id: $id}})-[r:{rel('Blocks', 'RelatesTo', 'DuplicateOf', 'IssueMentionsIssue')}]-(o:Issue) "
        "RETURN type(r) AS rel, startNode(r) = i AS outgoing, o {.id, .identifier, .title, .status, .priority} AS issue",
        **q,
    )  # fmt: skip
    out["code"] = await db.read(
        f"MATCH (i:Issue {{id: $id}}) CALL (i) {{ "
        f"MATCH (i)-[:{rel('IssueReferencesFile', 'IssueReferencesSymbol')}]->(x) RETURN x "
        f"UNION MATCH (i)<-[:{rel('CommentOn')}]-(:Comment)-[:{rel('CommentReferencesFile', 'CommentReferencesSymbol')}]->(x) "
        "RETURN x } RETURN DISTINCT labels(x)[0] AS kind, x.id AS id, coalesce(x.path, x.name) AS name LIMIT 50",
        **q,
    )  # fmt: skip
    out["repositories"] = await db.read(
        f"MATCH (:Issue {{id: $id}})-[:{rel('IssueInProject')}]->(:Project)<-[:{rel('RepositoryOfProject')}]-(r:Repository {{ws: $ws}}) "
        "RETURN r {.id, .full_name, .provider, .default_branch, .status, .head_sha} AS repository ORDER BY r.full_name",
        **q,
    )  # fmt: skip  (R76: where the code for this issue lives)
    out["activity"] = await db.read(
        f"MATCH (a:Activity)-[:{rel('ActivityOnIssue')}]->(:Issue {{id: $id}}) "
        f"OPTIONAL MATCH (a)-[:{rel('PerformedBy')}]->(u) "
        "RETURN a.action AS action, a.changes AS changes, toString(a.at) AS at, u.name AS by "
        "ORDER BY a.sync_id DESC LIMIT 20", **q,
    )  # fmt: skip
    return out


@rpc.method("context.propose")
async def context_propose(workspace_id: str, text: str, agent_id: str | None = None,
                          repository_id: str | None = None, limit: int = 8,
                          project_id: str | None = None) -> dict:  # fmt: skip
    """What an agent needs to propose an issue from a chat message: similar issues, files and symbols
    likely to change (with why), what they affect, people who know the area, and a priority hint.
    `project_id` narrows code to the project's repositories (R76)."""
    await guard(agent_id, workspace_id)
    repos = await _repo(workspace_id, repository_id, project_id)
    hits = (await search.query(workspace_id, text, limit=40))["items"]
    issues = (await search.query(workspace_id, text, kinds=["Issue"], limit=6))["items"]
    files: dict[str, dict] = {}

    def vote(fid: str, path: str, why: str, w: float) -> None:
        f = files.setdefault(fid, {"id": fid, "path": path, "score": 0.0, "why": []})
        f["score"] += w
        if why not in f["why"]:
            f["why"].append(why)

    for h in hits:
        if h["kind"] == "File" and h.get("repo") in repos:
            vote(
                h["id"],
                h.get("path", ""),
                "matches the text" + (f" (line {h['line']})" if h.get("line") else ""),
                h["score"] * 40,
            )
    sym_hits = [
        h
        for h in hits
        if h["kind"] in ("Function", "Method", "Class", "Interface") and h.get("repo") in repos
    ]
    for r in await db.read("UNWIND $ids AS id MATCH (f:File {id: id}) RETURN f.id AS id, f.path AS path",
                           ids=[h["file_id"] for h in sym_hits if h.get("file_id")]):  # fmt: skip
        vote(r["id"], r["path"], "defines a matching symbol", 1.0)
    found = refs.extract(text)
    for r in await db.read(
        "UNWIND $xs AS x MATCH (f:File) WHERE f.repo IN $repos AND (f.path = x OR f.path ENDS WITH '/' + x) "
        "RETURN f.id AS id, f.path AS path", xs=found["File"], repos=repos,
    ):  # fmt: skip
        vote(r["id"], r["path"], "named in the text", 3.0)
    for r in await db.read(
        f"UNWIND $names AS n MATCH (s:Symbol {{name: n}})<-[:{DEF_SYMBOL}]-(d) WHERE s.repo IN $repos "
        "MATCH (f:File {id: d.file_id}) RETURN f.id AS id, f.path AS path, n LIMIT 30", names=found["Symbol"], repos=repos,
    ):  # fmt: skip
        vote(r["id"], r["path"], f"defines `{r['n']}` named in the text", 2.5)
    for r in await db.read(
        f"UNWIND $ids AS id MATCH (:Issue {{id: id}})-[:{rel('IssueReferencesFile')}]->(f:File) WHERE f.repo IN $repos "
        "RETURN f.id AS id, f.path AS path", ids=[i["id"] for i in issues], repos=repos,
    ):  # fmt: skip
        vote(r["id"], r["path"], "referenced by a similar issue", 1.5)
    ranked = sorted(files.values(), key=lambda f: -f["score"])[:limit]
    areas = await db.read(
        f"UNWIND $ids AS id MATCH (:File {{id: id}})-[:{rel('FileInCommunity')}]->(c:Community) "
        "RETURN c.name AS area, count(*) AS files ORDER BY files DESC LIMIT 5", ids=[f["id"] for f in ranked],
    )  # fmt: skip
    people = await _people([i["id"] for i in issues], [f["id"] for f in ranked])
    prios = [i["priority"] for i in await db.read(
        "UNWIND $ids AS id MATCH (i:Issue {id: id}) WHERE i.priority > 0 RETURN i.priority AS priority",
        ids=[i["id"] for i in issues])]  # fmt: skip
    labels = await db.read(
        f"UNWIND $ids AS id MATCH (:Issue {{id: id}})-[:{rel('HasLabel')}]->(l) RETURN l.name AS name, count(*) AS n "
        "ORDER BY n DESC LIMIT 3", ids=[i["id"] for i in issues],
    )  # fmt: skip
    symbols = [
        {"name": h.get("qualified_name") or h.get("name"), "file_id": h.get("file_id")} for h in sym_hits[:6]
    ]
    impact = []
    for s in sym_hits[:3]:
        callers = await _callers([s.get("name", "")], repos, 15)
        impact.append({"symbol": s.get("qualified_name") or s.get("name"), "callers": len(callers),
                       "caller_files": sorted({c["path"] for c in callers if c.get("path")})[:8]})  # fmt: skip
    return {
        "similar_issues": issues,
        "files": [{**f, "score": round(f["score"], 3)} for f in ranked],
        "symbols": symbols,
        "impact": impact,
        "areas": areas,
        "people": people,
        "priority_hint": int(statistics.median(prios)) if prios else None,
        "labels_hint": [r["name"] for r in labels],
    }


async def _people(issue_ids: list[str], file_ids: list[str]) -> list[dict]:
    score: Counter = Counter()
    names: dict[str, str] = {}
    rows = await db.read(
        f"UNWIND $ids AS id MATCH (i:Issue {{id: id}}) CALL (i) {{ "
        f"MATCH (i)-[:{rel('AssignedTo')}]->(u) RETURN u, 3 AS w "
        f"UNION ALL MATCH (i)<-[:{rel('CommentOn')}]-(:Comment)-[:{rel('AuthoredBy')}]->(u) RETURN u, 1 AS w }} "
        "RETURN u.id AS id, u.name AS name, sum(w) AS w", ids=issue_ids,
    )  # fmt: skip
    rows += await db.read(
        f"UNWIND $ids AS fid MATCH (:File {{id: fid}})<-[:{rel('IssueReferencesFile')}]-(:Issue)-[:{rel('AssignedTo')}]->(u) "
        "RETURN u.id AS id, u.name AS name, 2 * count(*) AS w", ids=file_ids,
    )  # fmt: skip
    for r in rows:
        score[r["id"]] += r["w"]
        names[r["id"]] = r["name"]
    return [{"id": u, "name": names[u], "score": w} for u, w in score.most_common(5)]


async def _callers(
    names: list[str], repos: list[str], limit: int = 50, files: list[str] | None = None
) -> list[dict]:
    """Resolved callers. With `files` (where the targets are defined) a caller counts only if it is in one
    of those files, imports one, or the target is the only definition of that name in the repository."""
    return await db.read(
        f"UNWIND $names AS n MATCH (s:Symbol {{name: n}})<-[c:{rel('Calls', 'MethodCalls')}]-(d) "
        "WHERE s.repo IN $repos AND c.confidence IS NOT NULL MATCH (f:File {id: d.file_id}) "
        f"OPTIONAL MATCH (s)<-[:{DEF_SYMBOL}]-(t) WITH n, c, d, f, collect(DISTINCT t.file_id) AS defs "
        "WHERE size($files) = 0 OR (any(x IN defs WHERE x IN $files) AND (f.id IN $files OR "
        f"EXISTS {{ (f)-[:{rel('ImportsFile')}]->(g:File) WHERE g.id IN $files }} OR "
        "(size(defs) = 1 AND c.confidence = 'INFERRED'))) "
        "RETURN n AS target, d.id AS id, d.name AS name, d.qualified_name AS qualified_name, labels(d)[0] AS kind, "
        "f.path AS path, f.id AS file_id, d.start_line AS line, c.confidence AS confidence LIMIT $limit",
        names=names, repos=repos, limit=limit, files=files or [],
    )  # fmt: skip


@rpc.method("code.symbol")
async def code_symbol(workspace_id: str, name: str, agent_id: str | None = None, repository_id: str | None = None,
                      project_id: str | None = None) -> list:  # fmt: skip
    await guard(agent_id, workspace_id)
    repos = await _repo(workspace_id, repository_id, project_id)
    return await db.read(
        f"MATCH (s:Symbol {{name: $name}})<-[:{DEF_SYMBOL}]-(d) WHERE s.repo IN $repos MATCH (f:File {{id: d.file_id}}) "
        f"RETURN labels(d)[0] AS kind, {DEF_SHAPE} AS def, f.path AS path LIMIT 50", name=name, repos=repos,
    )  # fmt: skip


@rpc.method("code.callers")
async def code_callers(workspace_id: str, name: str, agent_id: str | None = None, repository_id: str | None = None,
                       project_id: str | None = None) -> list:  # fmt: skip
    await guard(agent_id, workspace_id)
    return await _callers([name], await _repo(workspace_id, repository_id, project_id), 200)


@rpc.method("code.callees")
async def code_callees(workspace_id: str, qualified_name: str, agent_id: str | None = None,
                       repository_id: str | None = None, project_id: str | None = None) -> list:  # fmt: skip
    await guard(agent_id, workspace_id)
    repos = await _repo(workspace_id, repository_id, project_id)
    return await db.read(
        f"MATCH (d:Function|Method {{qualified_name: $qn}})-[c:{rel('Calls', 'MethodCalls')}]->(s:Symbol) "
        f"WHERE d.repo IN $repos OPTIONAL MATCH (s)<-[:{DEF_SYMBOL}]-(t) WHERE t.repo = d.repo "
        "OPTIONAL MATCH (f:File {id: t.file_id}) RETURN s.name AS name, c.count AS count, c.confidence AS confidence, "
        "c.kind AS kind, collect(DISTINCT f.path)[..3] AS defined_in ORDER BY count DESC LIMIT 200", qn=qualified_name, repos=repos,
    )  # fmt: skip


@rpc.method("code.affected")
async def code_affected(workspace_id: str, target: str, agent_id: str | None = None,
                        repository_id: str | None = None, depth: int = 2,
                        project_id: str | None = None) -> dict:  # fmt: skip
    """Blast radius (graphify `affected`): who calls / imports / inherits `target` (a path or a symbol name)."""
    await guard(agent_id, workspace_id)
    repos = await _repo(workspace_id, repository_id, project_id)
    names, paths = [target], []
    files = await db.read("MATCH (f:File) WHERE f.repo IN $repos AND (f.path = $t OR f.path ENDS WITH '/' + $t) "
                          "RETURN f.id AS id, f.path AS path LIMIT 3", t=target, repos=repos)  # fmt: skip
    if files:
        paths = [f["path"] for f in files]
        names = [r["name"] for r in await db.read(
            f"UNWIND $ids AS fid MATCH (f:File {{id: fid}})-[:{rel('DefinesClass', 'DefinesInterface', 'DefinesFunction', 'DefinesMethod')}]->(d) "
            "RETURN DISTINCT d.name AS name", ids=[f["id"] for f in files])]  # fmt: skip
    seen, levels = set(names), []
    frontier, where = names, [f["id"] for f in files]
    if not files:  # a symbol: the files that define it
        where = [r["f"] for r in await db.read(
            f"UNWIND $names AS n MATCH (s:Symbol {{name: n}})<-[:{DEF_SYMBOL}]-(d) WHERE s.repo IN $repos "
            "RETURN DISTINCT d.file_id AS f", names=names, repos=repos)]  # fmt: skip
    for level in range(1, min(depth, 3) + 1):
        hits = await _callers(frontier, repos, 300, where)
        hits += await db.read(
            f"UNWIND $names AS n MATCH (s:Symbol {{name: n}})<-[:{rel('InheritsFrom', 'ImplementsInterface')}]-(d) "
            "WHERE s.repo IN $repos MATCH (f:File {id: d.file_id}) RETURN n AS target, d.id AS id, d.name AS name, "
            "d.qualified_name AS qualified_name, 'Class' AS kind, f.path AS path, f.id AS file_id, d.start_line AS line, "
            "'INFERRED' AS confidence", names=frontier, repos=repos,
        )  # fmt: skip
        new = [h for h in hits if h["name"] not in seen]
        seen |= {h["name"] for h in new}
        if not new:
            break
        levels.append({"depth": level, "hits": new})
        frontier = sorted({h["name"] for h in new})
        where = sorted({h["file_id"] for h in new if h.get("file_id")})
    importers = await db.read(
        f"UNWIND $ids AS fid MATCH (:File {{id: fid}})<-[r:{rel('ImportsFile')}]-(g:File) "
        "RETURN g.path AS path, r.confidence AS confidence", ids=[f["id"] for f in files],
    ) if files else []  # fmt: skip
    by_file = defaultdict(int)
    for lv in levels:
        for h in lv["hits"]:
            by_file[h["path"]] += 1
    return {"target": target, "files": paths, "importers": importers, "levels": levels,
            "files_affected": sorted(by_file, key=lambda p: -by_file[p])}  # fmt: skip
