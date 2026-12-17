"""Repository knowledge RPC (R28): indexing jobs, file content, dependencies, graph report."""

from doublea_common.jsonrpc import RpcError

from ..code import indexer
from ..graph import db
from ..repos import jobs, snapshot
from ..repos.blobs import blobs
from .agent import NOT_FOUND, _repo, guard, rel
from .rpc import rpc


@rpc.method("repos.index")
async def repos_index(repository: dict, wait: bool = False) -> dict:
    """work-svc: a repository was connected or a sync was asked for. `repository` is its row."""
    need = {"id", "workspace_id", "provider", "full_name"}
    if not need <= set(repository):
        raise RpcError(-32602, f"repository needs {sorted(need)}")
    if wait:
        return await jobs.run(repository)
    return jobs.enqueue(repository)


@rpc.method("repos.status")
async def repos_status(repository_id: str) -> dict:
    return jobs.state.get(repository_id) or {"status": "unknown"}


@rpc.method("repos.remove")
async def repos_remove(repository_id: str) -> dict:
    jobs.forget(repository_id)
    await indexer.remove(repository_id)
    snapshot.drop(repository_id)
    return {"removed": repository_id}


@rpc.method("code.file")
async def code_file(workspace_id: str, repository_id: str, path: str, agent_id: str | None = None,
                    start: int | None = None, end: int | None = None) -> dict:  # fmt: skip
    await guard(agent_id, workspace_id)
    await _repo(workspace_id, repository_id)
    rows = await db.read("MATCH (f:File {repo: $repo, path: $path}) RETURN f.id AS id, f.blob_key AS key, "
                         "f.lines AS lines, f.language AS language", repo=repository_id, path=path)  # fmt: skip
    if not rows:
        raise RpcError(NOT_FOUND, "file not found in this repository")
    f = rows[0]
    store = blobs() if f["key"] else None
    if store:
        lines = (await store.get(f["key"])).decode("utf-8", "replace").splitlines()
    else:  # no blob store: stitch the chunks back together
        lines = []
        for c in await db.read("MATCH (c:Chunk {file_id: $id}) RETURN c.text AS text, c.start_line AS s "
                               "ORDER BY c.start_line", id=f["id"]):  # fmt: skip
            part = c["text"].splitlines()
            lines += part[len(lines) - c["s"] + 1 :] if len(lines) >= c["s"] else part
    s, e = max(1, start or 1), min(len(lines), end or len(lines))
    return {"path": path, "language": f["language"], "lines": len(lines), "start": s, "end": e,
            "text": "\n".join(lines[s - 1 : e])}  # fmt: skip


@rpc.method("code.deps")
async def code_deps(workspace_id: str, repository_id: str, agent_id: str | None = None) -> dict:
    await guard(agent_id, workspace_id)
    await _repo(workspace_id, repository_id)
    q = {"repo": repository_id}
    return {
        "packages": await db.read(
            f"MATCH (:Repository {{id: $repo}})-[d:{rel('DependsOn')}]->(p:Package) RETURN p.ecosystem AS ecosystem, "
            "p.name AS name, d.version AS version, d.scope AS scope ORDER BY ecosystem, name", **q),  # fmt: skip
        "services": await db.read(
            f"MATCH (s:Service {{repo: $repo}}) OPTIONAL MATCH (s)-[:{rel('ServiceDependsOn')}]->(o) "
            "RETURN s.name AS name, s.image AS image, s.ports AS ports, collect(o.name) AS depends_on", **q),  # fmt: skip
        "workflows": await db.read(
            f"MATCH (w:Workflow {{repo: $repo}}) OPTIONAL MATCH (w)-[:{rel('HasJob')}]->(j) "
            "RETURN w.name AS name, w.triggers AS triggers, collect(j.name) AS jobs", **q),  # fmt: skip
        "scripts": await db.read("MATCH (s:Script {repo: $repo}) RETURN s.kind AS kind, s.name AS name, "
                                 "s.command AS command ORDER BY kind, name", **q),  # fmt: skip
        "env": [r["name"] for r in await db.read("MATCH (e:EnvVar {repo: $repo}) RETURN e.name AS name ORDER BY name", **q)],
        "endpoints": await db.read("MATCH (e:Endpoint {repo: $repo}) RETURN e.kind AS kind, e.method AS method, "
                                   "e.path AS path ORDER BY kind, path LIMIT 300", **q),  # fmt: skip
    }


@rpc.method("repo.overview")
async def repo_overview(workspace_id: str, repository_id: str, agent_id: str | None = None) -> dict:
    """The graph report: what the code is made of and where to look first."""
    await guard(agent_id, workspace_id)
    await _repo(workspace_id, repository_id)
    q = {"repo": repository_id}
    head = await db.read("MATCH (r:Repository {id: $repo}) RETURN r {.full_name, .status, .head_sha, .provider, "
                         ".default_branch, indexed_at: toString(r.indexed_at)} AS repo", **q)  # fmt: skip
    counts = await db.read(
        "MATCH (f:File {repo: $repo}) RETURN coalesce(f.language, 'other') AS language, count(*) AS files, "
        "sum(f.lines) AS lines ORDER BY files DESC", **q)  # fmt: skip
    defs = await db.read(
        "UNWIND ['Class', 'Interface', 'Function', 'Method', 'Endpoint'] AS label "
        "CALL (label) { MATCH (n) WHERE label IN labels(n) AND n.repo = $repo RETURN count(n) AS n } "
        "RETURN label, n", **q)  # fmt: skip
    communities = await db.read(
        f"MATCH (c:Community {{repo: $repo}}) OPTIONAL MATCH (c)-[d:{rel('CommunityDependsOn')}]->(o) "
        "WITH c, collect({name: o.name, weight: d.weight})[..3] AS depends_on "
        "RETURN c.name AS name, c.size AS size, c.files AS files, c.cohesion AS cohesion, depends_on "
        "ORDER BY size DESC LIMIT 15", **q)  # fmt: skip
    insights = await db.read("MATCH (i:Insight {repo: $repo}) RETURN i.kind AS kind, i.title AS title, i.why AS why "
                             "ORDER BY kind, i.score DESC", **q)  # fmt: skip
    grouped: dict[str, list] = {}
    for i in insights:
        grouped.setdefault(i["kind"], []).append({"title": i["title"], "why": i["why"]})
    return {**(head[0]["repo"] if head else {}), "languages": counts,
            "definitions": {r["label"]: r["n"] for r in defs}, "communities": communities, "insights": grouped}  # fmt: skip
