"""Neo4j schema as code (R26): constraints and indexes derived from the ontology + config.

Rules (Neo4j Community):
- `@key(id)` and `@unique` → uniqueness constraint (it brings its own RANGE index).
- `@index` → RANGE index (composite for a tuple); String props named in `indexes.text_props` also
  get a TEXT index (CONTAINS / ENDS WITH).
- Activity edges → relationship indexes on `at` and `sync_id`; link edges → `link_id`;
  edge `@index` props and `indexes.relationship` → relationship RANGE indexes.
- `indexes.fulltext` → FULLTEXT, `indexes.vector` → VECTOR (`filter` props stored in the index too),
  HNSW settings from `indexes.hnsw` (R68).
Everything we own is named `dx_*`. `plan()` diffs against SHOW INDEXES / SHOW CONSTRAINTS;
`apply()` creates what is missing (IF NOT EXISTS) and drops stale `dx_*` only with `prune`. A vector
index whose settings differ from the config is rebuilt (drop + create): it is derived data, the vectors
stay on the nodes, and another size or model re-embeds anyway (`emb_model`).
"""

import logging
import re
from dataclasses import dataclass

from ..config import ontology, section
from . import db

log = logging.getLogger("schema")


@dataclass(frozen=True)
class Item:
    name: str
    kind: str  # constraint | range | text | rel_range | fulltext | vector
    cypher: str
    config: tuple = ()  # vector: the indexConfig pairs we set, compared with SHOW INDEXES


def _n(*parts: str) -> str:
    return "dx_" + "_".join(re.sub(r"[^A-Za-z0-9]+", "_", p).strip("_").lower() for p in parts)


def desired() -> list[Item]:
    o, idx = ontology(), section("indexes")
    text_props = set(idx.get("text_props") or [])
    items: dict[str, Item] = {}

    def add(i: Item) -> None:
        items.setdefault(i.name, i)

    for n in o.nodes.values():
        unique = {tuple(t) for t in [*n.keys, *n.uniques]}
        for tup in unique:
            on = ", ".join(f"n.{p}" for p in tup)
            on = on if len(tup) == 1 else f"({on})"
            add(Item(_n(n.name, *tup, "unique"), "constraint",
                     f"CREATE CONSTRAINT {_n(n.name, *tup, 'unique')} IF NOT EXISTS "
                     f"FOR (n:{n.name}) REQUIRE {on} IS UNIQUE"))  # fmt: skip
        for tup in n.indexes:
            if tuple(tup) in unique:
                continue
            on = ", ".join(f"n.{p}" for p in tup)
            add(Item(_n(n.name, *tup), "range",
                     f"CREATE RANGE INDEX {_n(n.name, *tup)} IF NOT EXISTS FOR (n:{n.name}) ON ({on})"))  # fmt: skip
            if len(tup) == 1 and tup[0] in text_props and n.props[tup[0]].type.base == "String":
                add(Item(_n(n.name, tup[0], "text"), "text",
                         f"CREATE TEXT INDEX {_n(n.name, tup[0], 'text')} IF NOT EXISTS "
                         f"FOR (n:{n.name}) ON (n.{tup[0]})"))  # fmt: skip

    rel_props: dict[str, set[str]] = {}
    for e in o.edges.values():
        props = {p for t in e.indexes for p in t}
        if e.feed == "activity":
            props |= {"at", "sync_id"}
        if e.feed == "link":
            props.add("link_id")
        rel_props.setdefault(e.rel, set()).update(props)
    for extra in idx.get("relationship") or []:
        rel_props.setdefault(o.edge(extra["edge"]).rel, set()).update(extra["props"])
    for rel, props in sorted(rel_props.items()):
        for p in sorted(props):
            add(Item(_n("r", rel, p), "rel_range",
                     f"CREATE RANGE INDEX {_n('r', rel, p)} IF NOT EXISTS FOR ()-[r:{rel}]-() ON (r.{p})"))  # fmt: skip

    for name, ft in (idx.get("fulltext") or {}).items():
        labels = "|".join(ft["labels"])
        on = ", ".join(f"n.{p}" for p in ft["props"])
        opts = (
            f" OPTIONS {{indexConfig: {{`fulltext.analyzer`: '{ft['analyzer']}'}}}}"
            if ft.get("analyzer")
            else ""
        )
        conf = (("labels", tuple(sorted(ft["labels"]))), ("props", tuple(sorted(ft["props"]))),
                ("fulltext.analyzer", ft.get("analyzer")))  # fmt: skip
        add(Item(_n("ft", name), "fulltext",
                 f"CREATE FULLTEXT INDEX {_n('ft', name)} IF NOT EXISTS FOR (n:{labels}) ON EACH [{on}]{opts}", conf))  # fmt: skip
    for name, v in (idx.get("vector") or {}).items():
        conf = vector_config(v)
        opts = ", ".join(f"`{k}`: {val!r}" for k, val in conf)
        with_ = f" WITH [{', '.join(f'n.{p}' for p in v['filter'])}]" if v.get("filter") else ""
        add(Item(_n("vec", name), "vector",
                 f"CREATE VECTOR INDEX {_n('vec', name)} IF NOT EXISTS FOR (n:{v['label']}) "
                 f"ON (n.{v['prop']}){with_} OPTIONS {{indexConfig: {{{opts}}}}}", conf))  # fmt: skip
    return list(items.values())


def vector_config(v: dict) -> tuple:
    h = section("indexes").get("hnsw") or {}
    conf = [("vector.dimensions", int(v["dimensions"])), ("vector.similarity_function", str(v["similarity"]))]
    conf += [(f"vector.hnsw.{k}", int(h[k])) for k in ("m", "ef_construction") if h.get(k)]
    if h.get("expansion"):
        conf.append(("vector.default_search_expansion_factor", float(h["expansion"])))
    return tuple(conf)


def drifted(want: tuple, have: dict) -> bool:
    """A declared setting (vector config; full-text labels, props, analyzer) that Neo4j holds otherwise.
    Strings compare case-insensitively; an undeclared (None) setting is not compared."""

    def norm(x):
        if isinstance(x, tuple):
            return tuple(norm(y) for y in x)
        return x.lower() if isinstance(x, str) else float(x)

    return any(v is not None and (k not in have or norm(have[k]) != norm(v)) for k, v in want)


def vector_index(label: str) -> str | None:
    """Name of the vector index on `label` (indexes.vector), if any."""
    for name, v in (section("indexes").get("vector") or {}).items():
        if v["label"] == label:
            return _n("vec", name)
    return None


async def existing() -> dict[str, str]:
    """name → kind for everything in Neo4j (constraint-backing indexes share the constraint name)."""
    found = {r["name"]: r["type"].lower() for r in await db.read("SHOW INDEXES YIELD name, type")}
    found |= {r["name"]: "constraint" for r in await db.read("SHOW CONSTRAINTS YIELD name")}
    return found


async def plan() -> dict:
    want, have = desired(), await existing()
    names = {i.name for i in want}
    live = {r["name"]: {**((r["options"] or {}).get("indexConfig") or {}), "labels": tuple(sorted(r["labels"] or [])),
                        "props": tuple(sorted(r["props"] or []))}
            for r in await db.read("SHOW INDEXES YIELD name, type, labelsOrTypes, properties, options "
                                   "WHERE type IN ['VECTOR', 'FULLTEXT'] "
                                   "RETURN name, labelsOrTypes AS labels, properties AS props, options")}  # fmt: skip
    rebuild = [
        i.name
        for i in want
        if i.kind in ("vector", "fulltext") and i.name in live and drifted(i.config, live[i.name])
    ]
    create = [i for i in want if i.name not in have or i.name in rebuild]
    stale = sorted(n for n in have if n.startswith("dx_") and n not in names)
    by_kind: dict[str, int] = {}
    for i in want:
        by_kind[i.kind] = by_kind.get(i.kind, 0) + 1
    return {
        "declared": len(want),
        "by_kind": by_kind,
        "create": [{"name": i.name, "kind": i.kind, "cypher": i.cypher} for i in create],
        "rebuild": rebuild,
        "stale": stale,
    }


async def apply(prune: bool | None = None) -> dict:
    p = await plan()
    prune = section("neo4j").get("prune", False) if prune is None else prune
    for name in p["rebuild"]:
        log.info("schema: rebuilding %s (settings changed)", name)
        await db.write(f"DROP INDEX {name} IF EXISTS")
    for item in p["create"]:
        await db.write(item["cypher"])
    dropped = []
    retired = set(section("neo4j").get("retired") or []) & set(p["stale"])  # dropped even without prune
    if prune or retired:
        kinds = await existing()
        for name in p["stale"] if prune else sorted(retired):
            what = "CONSTRAINT" if kinds.get(name) == "constraint" else "INDEX"
            await db.write(f"DROP {what} {name} IF EXISTS")
            dropped.append(name)
    if p["create"]:
        await db.write("CALL db.awaitIndexes(300)")
    log.info("schema: %d declared, %d created, %d dropped", p["declared"], len(p["create"]), len(dropped))
    return {
        "declared": p["declared"],
        "created": len(p["create"]),
        "rebuilt": p["rebuild"],
        "dropped": dropped,
        "by_kind": p["by_kind"],
    }
