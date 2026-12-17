"""Typed ontology model (R25): node and edge types, typed properties, constraints, mapping.

Same meaning as omnigraph's `.pg` admission rules where they overlap. Every refusal ends in
` [check: <name>]` so callers (and agents) can tell which rule fired.
"""

import datetime as dt
import re
from dataclasses import dataclass, field
from typing import Any

SCALARS = {"String", "Bool", "I32", "I64", "U32", "U64", "F32", "F64", "Date", "DateTime", "Blob"}
INTS = {
    "I32": (-(2**31), 2**31 - 1),
    "I64": (-(2**63), 2**63 - 1),
    "U32": (0, 2**32 - 1),
    "U64": (0, 2**64 - 1),
}
FLOATS = {"F32", "F64"}
FEEDS = ("via", "via_dst", "link", "activity", "activity_target", "derived")


class OntologyError(ValueError):
    def __init__(self, message: str, check: str):
        super().__init__(f"{message} [check: {check}]")
        self.check = check


def upper_snake(name: str) -> str:
    return re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", name).upper()


@dataclass(frozen=True)
class PropType:
    base: str  # a scalar, "enum" or "Vector"
    nullable: bool = False
    is_list: bool = False
    values: tuple[str, ...] = ()
    dims: int = 0

    def __str__(self) -> str:
        s = {"enum": f"enum({', '.join(self.values)})", "Vector": f"Vector({self.dims})"}.get(
            self.base, self.base
        )
        s = f"[{s}]" if self.is_list else s
        return s + ("?" if self.nullable else "")


@dataclass
class Prop:
    name: str
    type: PropType
    ann: dict[str, list[str]] = field(default_factory=dict)


@dataclass
class TypeDef:
    name: str
    graph: str
    props: dict[str, Prop] = field(default_factory=dict)
    ann: dict[str, list[list[str]]] = field(default_factory=dict)
    keys: list[tuple[str, ...]] = field(default_factory=list)
    uniques: list[tuple[str, ...]] = field(default_factory=list)
    indexes: list[tuple[str, ...]] = field(default_factory=list)
    ranges: list[tuple[str, float | None, float | None]] = field(default_factory=list)
    checks: list[tuple[str, str]] = field(default_factory=list)

    def first(self, ann: str) -> list[str] | None:
        return (self.ann.get(ann) or [None])[0]


@dataclass
class NodeType(TypeDef):
    interfaces: list[str] = field(default_factory=list)


@dataclass
class EdgeType(TypeDef):
    src: str = ""
    dst: str = ""
    card: tuple[int, int | None] = (0, None)

    @property
    def rel(self) -> str:
        return upper_snake(self.name)

    @property
    def feed(self) -> str:
        return next((f for f in FEEDS if f in self.ann), "derived")


@dataclass
class Ontology:
    nodes: dict[str, NodeType]
    edges: dict[str, EdgeType]

    def node(self, name: str) -> NodeType:
        if name not in self.nodes:
            raise OntologyError(f"unknown node type {name!r}", "node_type")
        return self.nodes[name]

    def edge(self, name: str) -> EdgeType:
        e = self.edges.get(name) or self.by_rel(name)
        if e is None:
            raise OntologyError(f"unknown edge type {name!r}", "edge_type")
        return e

    def by_rel(self, rel: str) -> EdgeType | None:
        return next((e for e in self.edges.values() if e.rel == rel), None)

    def touching(self, node: str) -> list[EdgeType]:
        return [e for e in self.edges.values() if node in (e.src, e.dst)]

    def coerce_node(self, name: str, props: dict[str, Any], strict: bool = False) -> dict[str, Any]:
        return _coerce(self.node(name), props, strict)

    def coerce_edge(self, name: str, props: dict[str, Any], strict: bool = False) -> dict[str, Any]:
        return _coerce(self.edge(name), props, strict)

    def summary(self) -> dict[str, Any]:
        graphs: dict[str, dict[str, int]] = {}
        for t in [*self.nodes.values(), *self.edges.values()]:
            g = graphs.setdefault(t.graph, {"nodes": 0, "edges": 0})
            g["nodes" if isinstance(t, NodeType) else "edges"] += 1
        return {
            "node_types": len(self.nodes),
            "edge_types": len(self.edges),
            "graphs": graphs,
            "edges_per_node": {n: len(self.touching(n)) for n in self.nodes},
        }

    def render(self, only: set[str] | None = None) -> str:
        """Compact schema text for agents: what exists and how it connects."""
        lines = []
        for n in self.nodes.values():
            if only and n.name not in only:
                continue
            props = ", ".join(f"{p.name}: {p.type}" for p in n.props.values())
            lines.append(f"node {n.name} {{{props}}}")
        for e in self.edges.values():
            if only and not {e.src, e.dst} & only:
                continue
            lines.append(f"({e.src})-[:{e.rel}]->({e.dst})  feed={e.feed}")
        return "\n".join(lines)


def _coerce(t: TypeDef, props: dict[str, Any], strict: bool) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for k, v in props.items():
        p = t.props.get(k)
        if p is None:
            if strict:
                raise OntologyError(f"{t.name} has no property {k!r}", "closed")
            continue
        out[k] = _value(t.name, p, v)
    for prop, lo, hi in t.ranges:
        _range(t.name, prop, out.get(prop), lo, hi)
    for prop, pattern in t.checks:
        if out.get(prop) is not None and not re.fullmatch(pattern, out[prop]):
            raise OntologyError(f"{t.name}.{prop}={out[prop]!r} does not match {pattern!r}", "check")
    return out


def _value(owner: str, p: Prop, v: Any) -> Any:
    where = f"{owner}.{p.name}"
    if v is None:
        if not p.type.nullable:
            raise OntologyError(f"{where} is not nullable", "nullable")
        return None
    if p.type.is_list:
        if not isinstance(v, list | tuple):
            raise OntologyError(f"{where} expects a list", "type")
        return [_scalar(where, p.type, x) for x in v]
    return _scalar(where, p.type, v)


def _scalar(where: str, t: PropType, v: Any) -> Any:  # noqa: C901 — one branch per type
    b = t.base
    if b in ("String", "Blob"):
        if isinstance(v, str):
            return v
    elif b == "Bool":
        if isinstance(v, bool):
            return v
    elif b in INTS:
        if isinstance(v, int) and not isinstance(v, bool):
            lo, hi = INTS[b]
            if not lo <= v <= hi:
                raise OntologyError(f"{where}={v} is outside {b}", "range")
            return v
    elif b in FLOATS:
        if isinstance(v, int | float) and not isinstance(v, bool):
            return float(v)
    elif b == "Date":
        if isinstance(v, dt.date) and not isinstance(v, dt.datetime):
            return v
        if isinstance(v, str):
            return dt.date.fromisoformat(v[:10])
    elif b == "DateTime":
        if isinstance(v, str):
            v = dt.datetime.fromisoformat(v.replace("Z", "+00:00"))
        if isinstance(v, dt.datetime):
            return v if v.tzinfo else v.replace(tzinfo=dt.UTC)
    elif b == "enum":
        if isinstance(v, str) and v in t.values:
            return v
        raise OntologyError(f"{where}={v!r} is not one of {', '.join(t.values)}", "enum")
    elif b == "Vector":
        if isinstance(v, list | tuple) and len(v) == t.dims and all(isinstance(x, int | float) for x in v):
            return [float(x) for x in v]
        raise OntologyError(f"{where} expects Vector({t.dims})", "vector")
    raise OntologyError(f"{where} expects {t}, got {type(v).__name__}", "type")


def _range(owner: str, prop: str, v: Any, lo: float | None, hi: float | None) -> None:
    values = v if isinstance(v, list) else [v]
    for x in values:
        if x is None:
            continue
        if (lo is not None and x < lo) or (hi is not None and x > hi):
            raise OntologyError(f"{owner}.{prop}={x} is outside {lo}..{hi}", "range")
