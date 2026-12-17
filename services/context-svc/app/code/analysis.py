"""Graphify-style analysis of one repository's code graph with NetworkX (R28).

Ideas adapted from graphify (Apache-2.0, github.com/Graphify-Labs/graphify), written fresh here:
- resolved call edges carry confidence: EXTRACTED (same file) · INFERRED (one definition) · AMBIGUOUS
- Louvain communities (seeded, deterministic), named after their highest-degree member, with cohesion
- god nodes (degree), bridges (betweenness), PageRank, import cycles, surprising cross-community links,
  and questions worth asking (untested hubs, possibly dead code, ambiguous calls)
Results go back into Neo4j as node metrics plus Community / ImportCycle / Insight nodes.
"""

import posixpath
from collections import Counter, defaultdict

lazy import networkx as nx

from ..graph import db, writer
from ..graph.writer import Link, Node

DEFS = ("Class", "Interface", "Function", "Method")
CONF_BONUS = {"AMBIGUOUS": 3, "INFERRED": 2, "EXTRACTED": 1}
TOP = 10


# Library / builtin names that member calls hit constantly (list.append, dict.get, db.commit …).
NOISE = frozenset(
    [
        "append",
        "add",
        "set",
        "get",
        "update",
        "pop",
        "remove",
        "insert",
        "extend",
        "keys",
        "values",
        "items",
        "join",
        "split",
        "strip",
        "format",
        "push",
        "map",
        "filter",
        "reduce",
        "forEach",
        "then",
        "catch",
        "finally",
        "log",
        "error",
        "warn",
        "info",
        "debug",
        "print",
        "len",
        "str",
        "int",
        "list",
        "dict",
        "open",
        "read",
        "write",
        "close",
        "send",
        "call",
        "apply",
        "bind",
        "emit",
        "on",
        "off",
        "has",
        "delete",
        "clear",
        "find",
        "sort",
        "toString",
        "includes",
        "slice",
        "replace",
        "run",
        "start",
        "stop",
        "next",
        "commit",
        "flush",
        "execute",
        "fetch",
        "json",
        "text",
        "encode",
        "decode",
        "copy",
        "count",
        "index",
        "sum",
        "min",
        "max",
        "some",
        "every",
        "concat",
        "assign",
        "entries",
        "resolve",
        "reject",
        "all",
        "match",
        "test",
        "exec",
        "parse",
        "dumps",
        "loads",
        "lower",
        "upper",
    ]
)
FAMILY = {
    "python": "py",
    "javascript": "js",
    "typescript": "js",
    "tsx": "js",
    "go": "go",
    "rust": "rs",
    "java": "java",
}


ENTRY = {"main", "upgrade", "downgrade"}  # called by a runner (python -m, alembic), not by code


async def _load(rid: str) -> tuple[nx.DiGraph, list[dict]]:
    G = nx.DiGraph()
    langs: dict[str, str | None] = {}
    for label in ("File", *DEFS):
        for r in await db.read(
            f"MATCH (n:{label} {{repo: $repo}}) RETURN n.id AS id, coalesce(n.qualified_name, n.path) AS name, "
            "coalesce(n.file_id, n.id) AS file, coalesce(n.is_test, false) AS test, n.language AS lang, "
            "n.owner AS owner, EXISTS { (n)-[:DECORATED_BY|METHOD_DECORATED_BY]->() } AS decorated, "
            f"{'n.refs' if label == 'File' else 'null'} AS refs", repo=rid,
        ):  # fmt: skip
            if label == "File":
                langs[r["id"]] = r["lang"]
                G.graph.setdefault("used", set()).update(r["refs"] or [])
            G.add_node(r["id"], label=label, name=r["name"], file=r["file"], test=r["test"] or "/tests/" in r["file"],
                       owner=r["owner"], decorated=r["decorated"], short=_last(r["name"], label))  # fmt: skip
    for _, d in G.nodes(data=True):
        d["lang"] = FAMILY.get(langs.get(d["file"]) or "")
    contains = ("MATCH (a:File|Class|Interface|Function {repo: $repo})-[r:DEFINES_CLASS|DEFINES_INTERFACE|"
                "DEFINES_FUNCTION|DEFINES_METHOD|HAS_METHOD|DECLARES_METHOD|NESTED_CLASS|NESTED_FUNCTION]->(b) "
                "RETURN a.id AS a, b.id AS b")  # fmt: skip
    for r in await db.read(contains, repo=rid):
        G.add_edge(r["a"], r["b"], relation="contains", weight=1.0)
    for r in await db.read(
        "MATCH (a:File {repo: $repo})-[r:IMPORTS_FILE]->(b:File) RETURN a.id AS a, b.id AS b, r.confidence AS c",
        repo=rid,
    ):
        G.add_edge(r["a"], r["b"], relation="imports", weight=1.0, confidence=r["c"] or "INFERRED")
    for r in await db.read(
        "MATCH (:File {repo: $repo})-[:IMPORTS_SYMBOL]->(s:Symbol) RETURN DISTINCT s.name AS n", repo=rid
    ):
        G.graph.setdefault("used", set()).add(r["n"])
    imported = defaultdict(set)
    for u, v, rel in G.edges(data="relation"):
        if rel == "imports":
            imported[u].add(v)
    by_name = defaultdict(list)
    for n, d in G.nodes(data=True):
        if d["label"] != "File":
            by_name[d["short"]].append(n)
    for r in await db.read(
        "MATCH (a:Class|Interface {repo: $repo})-[:INHERITS_FROM|IMPLEMENTS_INTERFACE|EXTENDS_INTERFACE]->(s:Symbol) "
        "RETURN a.id AS a, s.name AS name", repo=rid,
    ):  # fmt: skip
        for t, conf in _resolve(G, r["a"], r["name"], "direct", by_name, imported, ("Class", "Interface")):
            G.add_edge(r["a"], t, relation="inherits", weight=1.0, confidence=conf)
    calls = await db.read(
        "MATCH (a:Function|Method {repo: $repo})-[c:CALLS|METHOD_CALLS]->(s:Symbol) "
        "RETURN a.id AS a, labels(a)[0] AS label, s.id AS s, s.name AS name, c.count AS n, "
        "c.confidence AS conf, coalesce(c.kind, 'direct') AS kind", repo=rid,
    )  # fmt: skip
    for r in calls:
        if r["a"] not in G:
            continue
        hits = _resolve(G, r["a"], r["name"], r["kind"], by_name, imported, ("Function", "Method", "Class"))
        r["new"] = hits[0][1] if hits else None
        for t, conf in hits:
            prev = G.get_edge_data(r["a"], t)
            if prev is None or prev["relation"] != "contains":
                G.add_edge(r["a"], t, relation="calls", weight=float(r["n"] or 1) / len(hits), confidence=conf,
                           symbol=r["name"])  # fmt: skip
    return G, calls


def _last(name: str, label: str) -> str:
    return posixpath.basename(name) if label == "File" else name.rsplit(".", 1)[-1]


def _resolve(G, src: str, name: str, kind: str, by_name, imported, labels) -> list[tuple[str, str]]:
    """Name → definitions, graphify-style: same language only; same file EXTRACTED; imported file or
    a single candidate INFERRED; a few candidates AMBIGUOUS; noisy member calls are not resolved."""
    me = G.nodes[src]
    if kind == "member" and name in NOISE:
        return []
    cands = [t for t in by_name.get(name, []) if t != src and G.nodes[t]["label"] in labels
             and G.nodes[t]["lang"] == me["lang"]]  # fmt: skip
    if kind == "self":
        owner = me.get("owner")
        same = [
            t
            for t in cands
            if G.nodes[t]["file"] == me["file"] and (not owner or G.nodes[t].get("owner") == owner)
        ]
        return [(t, "EXTRACTED") for t in same[:1]]
    if kind == "member":
        cands = [
            t for t in cands if G.nodes[t]["label"] == "Method" or G.nodes[t]["file"] in imported[me["file"]]
        ]
    local = [t for t in cands if G.nodes[t]["file"] == me["file"]]
    if local and kind == "direct":
        return [(t, "EXTRACTED") for t in local[:1]]
    via_import = [t for t in cands if G.nodes[t]["file"] in imported[me["file"]]]
    if len(via_import) == 1:
        return [(via_import[0], "INFERRED")]
    pool = via_import or cands
    if len(pool) == 1:
        return [(pool[0], "INFERRED")]
    if 1 < len(pool) <= 3:
        return [(t, "AMBIGUOUS") for t in pool]
    return []


def _pagerank(G: nx.DiGraph, d: float = 0.85, rounds: int = 40) -> dict[str, float]:
    """Plain power iteration (no scipy needed)."""
    n = G.number_of_nodes()
    if not n:
        return {}
    rank = dict.fromkeys(G, 1.0 / n)
    out_w = {u: sum(w for _, _, w in G.out_edges(u, data="weight", default=1.0)) for u in G}
    for _ in range(rounds):
        sink = sum(rank[u] for u in G if not out_w[u])
        new = dict.fromkeys(G, (1 - d) / n + d * sink / n)
        for u, v, w in G.edges(data="weight", default=1.0):
            new[v] += d * rank[u] * w / out_w[u]
        rank = new
    return rank


def _cohesion(U: nx.Graph, members: set[str]) -> float:
    n = len(members)
    if n <= 1:
        return 1.0
    inside = sum(1 for u in members for v in U[u] if v in members and v != u) // 2
    return round(min(1.0, inside / (n * (n - 1) / 2)), 4)


def _top_dir(G: nx.DiGraph, node: str) -> str:
    path = G.nodes[node]["file"].split(":f:", 1)[-1]
    return path.split("/", 1)[0] if "/" in path else ""


def analyse(G: nx.DiGraph) -> dict:
    U = G.to_undirected()
    deg = dict(U.degree())
    parts = (
        nx.community.louvain_communities(U, weight="weight", resolution=1.0, seed=42)
        if U.number_of_edges()
        else []
    )
    parts = sorted((p for p in parts if len(p) >= 3), key=lambda p: (-len(p), min(p)))
    comm = {n: cid for cid, p in enumerate(parts) for n in p}
    k = min(256, U.number_of_nodes()) if U.number_of_nodes() > 2000 else None
    btw = nx.betweenness_centrality(U, k=k, seed=42) if U.number_of_edges() else {}
    pr = _pagerank(G)
    real = [
        n
        for n in G
        if G.nodes[n]["label"] != "File" and not G.nodes[n]["test"] and G.nodes[n]["short"] not in NOISE
    ]
    gods = sorted(real, key=lambda n: (-deg[n], n))[:TOP]
    bridges = [n for n in sorted(real, key=lambda n: (-btw.get(n, 0), n))[:TOP] if btw.get(n, 0) > 0]
    communities = []
    for cid, members in enumerate(parts):
        named = [
            m for m in members if G.nodes[m]["label"] != "File" and G.nodes[m]["short"] not in NOISE
        ] or list(members)
        hub = min(named, key=lambda n: (-deg[n], n))
        files = {G.nodes[m]["file"] for m in members}
        where = Counter(posixpath.dirname(f.split(":f:", 1)[-1]) for f in files).most_common(1)[0][0]
        name = f"{'/'.join(where.split('/')[-2:]) or '.'} · {_short(G, hub)}"
        communities.append({"cid": cid, "members": sorted(members), "hub": hub, "name": name,
                            "size": len(members), "files": len(files), "cohesion": _cohesion(U, members)})  # fmt: skip
    links = Counter()
    for u, v, rel in G.edges(data="relation"):
        if rel != "contains" and u in comm and v in comm and comm[u] != comm[v]:
            links[(comm[u], comm[v])] += 1
    return {"G": G, "deg": deg, "btw": btw, "pr": pr, "comm": comm, "communities": communities,
            "gods": gods, "bridges": bridges, "depends": links, "cycles": _cycles(G),
            "surprises": _surprises(G, comm, deg), "questions": _questions(G, comm, deg, btw, bridges, gods)}  # fmt: skip


def _short(G: nx.DiGraph, n: str) -> str:
    return G.nodes[n]["short"] or n


def _where(G: nx.DiGraph, n: str) -> str:
    """`qualified.name` (path/file.py) for titles."""
    d = G.nodes[n]
    path = d["file"].split(":f:", 1)[-1]
    return path if d["label"] == "File" else f"{d['name']} ({posixpath.basename(path)})"


def _cycles(G: nx.DiGraph) -> list[list[str]]:
    F = nx.DiGraph((u, v) for u, v, rel in G.edges(data="relation") if rel == "imports" and u != v)
    seen, out = set(), []
    for cyc in nx.simple_cycles(F, length_bound=5):
        key = frozenset(cyc)
        if key not in seen:
            seen.add(key)
            out.append(cyc)
        if len(out) >= 200:
            break
    return sorted(out, key=lambda c: (len(c), sorted(c)))[:20]


def _surprises(G: nx.DiGraph, comm: dict, deg: dict) -> list[dict]:
    found = []
    for u, v, data in G.edges(data=True):
        if data["relation"] == "contains" or G.nodes[u]["file"] == G.nodes[v]["file"]:
            continue
        score, why = CONF_BONUS.get(data.get("confidence") or "EXTRACTED", 1), []
        if data.get("confidence") in ("AMBIGUOUS", "INFERRED"):
            why.append(f"{data['confidence'].lower()} link, resolved by name")
        if _top_dir(G, u) != _top_dir(G, v):
            score += 2
            why.append("crosses top-level directories")
        if comm.get(u) is not None and comm.get(v) is not None and comm[u] != comm[v]:
            score += 1
            why.append("bridges separate communities")
        if min(deg[u], deg[v]) <= 2 and max(deg[u], deg[v]) >= 5:
            score += 1
            why.append("a peripheral node reaches a hub")
        if score >= 4:
            found.append({"u": u, "v": v, "score": score, "why": why, "relation": data["relation"]})
    return sorted(found, key=lambda s: (-s["score"], s["u"], s["v"]))[:TOP]


def _questions(G, comm, deg, btw, bridges, gods) -> list[dict]:
    qs = []
    for n in bridges[:3]:
        near = sorted({comm[m] for m in nx.all_neighbors(G, n) if m in comm and comm[m] != comm.get(n)})
        if near:
            qs.append({"kind": "bridge", "node": n, "title": f"Why does `{_where(G, n)}` connect {len(near) + 1} areas?",
                       "why": f"High betweenness ({btw[n]:.3f}): changes here ripple across communities."})  # fmt: skip
    for n in gods:
        if not any(G.nodes[p]["test"] for p in G.predecessors(n)):
            qs.append({"kind": "question", "node": n, "title": f"Is `{_where(G, n)}` covered by tests?",
                       "why": f"{deg[n]} connections and no test calls it directly."})  # fmt: skip
    dead = [n for n in G if G.nodes[n]["label"] == "Function" and G.nodes[n]["lang"] == "py"
            and not G.nodes[n]["test"] and not G.nodes[n]["decorated"] and not _short(G, n).startswith("__")
            and "." not in G.nodes[n]["name"] and _short(G, n) not in G.graph.get("used", ())
            and _short(G, n) not in ENTRY
            and not any(d.get("relation") == "calls" for *_, d in G.in_edges(n, data=True))]  # fmt: skip
    for n in sorted(dead, key=lambda n: G.nodes[n]["name"])[:TOP]:
        qs.append({"kind": "isolated", "node": n, "title": f"Is `{_where(G, n)}` still used?",
                   "why": "Nothing in the repository calls it (entry points and dynamic calls are not seen)."})  # fmt: skip
    amb = Counter(d.get("symbol") for _, _, d in G.edges(data=True) if d.get("confidence") == "AMBIGUOUS")
    for name, n in amb.most_common(3):
        qs.append({"kind": "question", "node": None, "title": f"Which `{name}` is meant?",
                   "why": f"{n} call sites match several definitions named `{name}`."})  # fmt: skip
    return qs


async def run(rid: str, ws: str) -> dict:
    G, calls = await _load(rid)
    if not G.number_of_nodes():
        return {"nodes": 0}
    a = analyse(G)
    await _write(rid, ws, a, calls)
    return {"nodes": G.number_of_nodes(), "edges": G.number_of_edges(), "communities": len(a["communities"]),
            "gods": len(a["gods"]), "bridges": len(a["bridges"]), "cycles": len(a["cycles"]),
            "surprises": len(a["surprises"]), "questions": len(a["questions"])}  # fmt: skip


async def _write(rid: str, ws: str, a: dict, calls: list[dict]) -> None:
    G = a["G"]
    gods, bridges = set(a["gods"]), set(a["bridges"])
    by_label = defaultdict(list)
    for n, data in G.nodes(data=True):
        by_label[data["label"]].append({"id": n, "d": a["deg"][n], "pr": round(a["pr"].get(n, 0.0), 6),
                                        "b": round(a["btw"].get(n, 0.0), 6), "c": a["comm"].get(n),
                                        "g": n in gods, "br": n in bridges})  # fmt: skip
    stmts = [("MATCH (n:Community|ImportCycle|Insight {repo: $repo}) DETACH DELETE n", {"repo": rid})]
    for label, rows in by_label.items():
        stmts.append((f"UNWIND $rows AS x MATCH (n:{label} {{id: x.id}}) SET n.degree = x.d, n.pagerank = x.pr, "
                      "n.betweenness = x.b, n.community = x.c, n.god = x.g, n.bridge = x.br", {"rows": rows}))  # fmt: skip
    conf = defaultdict(list)
    for r in calls:
        if r.get("new") and r["new"] != r["conf"]:
            conf[r["label"]].append({"a": r["a"], "s": r["s"], "c": r["new"]})
    for label, rows in conf.items():
        rel = "CALLS" if label == "Function" else "METHOD_CALLS"
        stmts.append((f"UNWIND $rows AS x MATCH (a:{label} {{id: x.a}})-[r:{rel}]->(:Symbol {{id: x.s}}) "
                      "SET r.confidence = x.c", {"rows": rows}))  # fmt: skip
    await db.write_many(stmts)

    ops: list = []
    cid_id = lambda cid: f"{rid}:com:{cid}"  # noqa: E731
    for c in a["communities"]:
        ops.append(Node("Community", cid_id(c["cid"]), {"ws": ws, "repo": rid, "cid": c["cid"], "name": c["name"],
                        "size": c["size"], "files": c["files"], "cohesion": c["cohesion"], "hub": c["hub"]}))  # fmt: skip
        ops.append(Link("CommunityOf", cid_id(c["cid"]), rid))
        for m in c["members"]:
            ops.append(Link(f"{G.nodes[m]['label']}InCommunity", m, cid_id(c["cid"])))
        if G.nodes[c["hub"]]["label"] != "File":
            ops.append(Link("CommunityHub", cid_id(c["cid"]), f"{rid}:sym:{_short(G, c['hub'])}"))
    for (x, y), w in a["depends"].most_common(200):
        ops.append(Link("CommunityDependsOn", cid_id(x), cid_id(y), None, {"weight": w}))
    for i, cyc in enumerate(a["cycles"]):
        cyc_id = f"{rid}:cyc:{i}"
        paths = [G.nodes[f]["name"] for f in cyc]
        ops.append(Node("ImportCycle", cyc_id, {"ws": ws, "repo": rid, "files": paths, "length": len(cyc)}))
        ops.append(Link("ImportCycleOf", cyc_id, rid))
        ops += [Link("FileInImportCycle", f, cyc_id) for f in cyc]
    ops += _insights(rid, ws, a, cid_id)
    await writer.run(ops)


def _insights(rid: str, ws: str, a: dict, cid_id) -> list:
    G, ops, n = a["G"], [], 0

    def add(kind: str, title: str, why: str, score: float, about: list[str], community: int | None = None):
        nonlocal n
        iid = f"{rid}:ins:{n}"
        n += 1
        ops.append(Node("Insight", iid, {"ws": ws, "repo": rid, "kind": kind, "title": title[:300], "why": why[:600],
                                         "score": float(score)}))  # fmt: skip
        ops.append(Link("InsightOf", iid, rid))
        for node in about:
            if G.nodes[node]["label"] == "File":
                ops.append(Link("InsightAboutFile", iid, node))
            else:
                ops.append(Link("InsightAboutSymbol", iid, f"{rid}:sym:{_short(G, node)}"))
        if community is not None:
            ops.append(Link("InsightAboutCommunity", iid, cid_id(community)))

    names = {c["cid"]: c["name"] for c in a["communities"]}
    for g in a["gods"]:
        c = a["comm"].get(g)
        add("god_node", f"`{_where(G, g)}` is a core abstraction",
            f"{a['deg'][g]} connections" + (f"; hub of `{names[c]}`" if c is not None else ""), a["deg"][g], [g], c)  # fmt: skip
    for b in a["bridges"]:
        add("bridge", f"`{_where(G, b)}` bridges parts of the code", f"betweenness {a['btw'][b]:.3f}",
            a["btw"][b], [b], a["comm"].get(b))  # fmt: skip
    for cyc in a["cycles"]:
        add("import_cycle", "Import cycle: " + " → ".join(posixpath.basename(G.nodes[f]["name"]) for f in cyc),
            f"{len(cyc)} files import each other in a loop", 10 - len(cyc), cyc)  # fmt: skip
    for s in a["surprises"]:
        add("surprise", f"`{_where(G, s['u'])}` {s['relation']} `{_where(G, s['v'])}`", "; ".join(s["why"]),
            s["score"], [s["u"], s["v"]])  # fmt: skip
    for q in a["questions"]:
        add("isolated" if q["kind"] == "isolated" else "question", q["title"], q["why"], 1,
            [q["node"]] if q["node"] else [])  # fmt: skip
    return ops
