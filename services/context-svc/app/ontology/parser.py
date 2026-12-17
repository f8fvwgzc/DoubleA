"""Parser for the `.pg` schema language (omnigraph syntax) + DoubleA mapping annotations.

    interface <Name> { <props> }
    node <Name> [implements A, B] [@ann(...)]* { <props and body constraints> }
    edge <Name>: <From> -> <To> [@ann(...)]* [{ <props and body constraints> }]

Admission checks run after every file is read (endpoints, keys, reserved names, annotations).
"""

import re
from pathlib import Path

from .model import SCALARS, EdgeType, NodeType, Ontology, OntologyError, Prop, PropType, TypeDef, upper_snake

_COMMENT = re.compile(r"//[^\n]*|/\*.*?\*/", re.S)
_IDENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
NUMERIC = {"I32", "I64", "U32", "U64", "F32", "F64"}
MAPPING_ARITY = {"via": 1, "via_dst": 1, "link": 3, "activity": 1, "source": 1, "derived": 1, "from": 1}


class _Reader:
    def __init__(self, text: str, source: str):
        self.s, self.i, self.source = _COMMENT.sub(lambda m: " " * len(m.group()), text), 0, source

    def fail(self, msg: str) -> OntologyError:
        line = self.s.count("\n", 0, self.i) + 1
        return OntologyError(f"{self.source}:{line}: {msg}", "syntax")

    def skip(self) -> None:
        while self.i < len(self.s) and self.s[self.i].isspace():
            self.i += 1

    def eof(self) -> bool:
        self.skip()
        return self.i >= len(self.s)

    def peek(self, tok: str) -> bool:
        self.skip()
        return self.s.startswith(tok, self.i)

    def take(self, tok: str) -> bool:
        if self.peek(tok):
            self.i += len(tok)
            return True
        return False

    def expect(self, tok: str) -> None:
        if not self.take(tok):
            raise self.fail(f"expected {tok!r}")

    def ident(self) -> str:
        self.skip()
        m = _IDENT.match(self.s, self.i)
        if not m:
            raise self.fail("expected a name")
        self.i = m.end()
        return m.group()

    def raw_args(self) -> list[str]:
        """Text inside (...) split on top-level commas; strings unquoted."""
        self.expect("(")
        depth, start, quote, parts = 0, self.i, False, []
        while self.i < len(self.s):
            c = self.s[self.i]
            if quote:
                quote = c != '"' or self.s[self.i - 1] == "\\"
            elif c == '"':
                quote = True
            elif c in "([":
                depth += 1
            elif c in ")]" and depth:
                depth -= 1
            elif c == ")":
                parts.append(self.s[start : self.i])
                self.i += 1
                return [_unquote(p.strip()) for p in parts if p.strip()]
            elif c == "," and depth == 0:
                parts.append(self.s[start : self.i])
                start = self.i + 1
            self.i += 1
        raise self.fail("unclosed '('")

    def annotations(self) -> list[tuple[str, list[str]]]:
        out = []
        while self.peek("@"):
            self.i += 1
            name = self.ident()
            out.append((name, self.raw_args() if self.peek("(") else []))
        return out

    def type(self) -> PropType:
        if self.take("["):
            inner = self.type()
            self.expect("]")
            return PropType(inner.base, self.take("?"), True, inner.values, inner.dims)
        base = self.ident()
        values, dims = (), 0
        if base == "enum":
            values = tuple(self.raw_args())
        elif base == "Vector":
            dims = int(self.raw_args()[0])
        elif base not in SCALARS:
            raise self.fail(f"unknown type {base!r}")
        return PropType(base, self.take("?"), False, values, dims)


def _unquote(s: str) -> str:
    return s[1:-1].replace('\\"', '"') if len(s) >= 2 and s[0] == s[-1] == '"' else s


def _body(r: _Reader, t: TypeDef) -> None:
    r.expect("{")
    while not r.take("}"):
        if r.peek("@"):
            for name, args in r.annotations():
                _body_constraint(r, t, name, args)
            continue
        name = r.ident()
        r.expect(":")
        prop = Prop(name, r.type())
        for ann, args in r.annotations():
            if ann in ("range", "check") or (ann in ("key", "unique", "index") and args):
                _body_constraint(r, t, ann, args)  # a body constraint written after a property
            elif ann in ("key", "unique", "index"):
                getattr(t, {"key": "keys", "unique": "uniques", "index": "indexes"}[ann]).append((name,))
            else:
                prop.ann[ann] = args
        t.props[name] = prop


def _body_constraint(r: _Reader, t: TypeDef, name: str, args: list[str]) -> None:
    if name in ("key", "unique", "index"):
        getattr(t, {"key": "keys", "unique": "uniques", "index": "indexes"}[name]).append(tuple(args))
    elif name == "range":
        lo, _, hi = args[1].partition("..")
        t.ranges.append((args[0], float(lo) if lo else None, float(hi) if hi else None))
    elif name == "check":
        t.checks.append((args[0], args[1]))
    else:
        raise r.fail(f"unknown body constraint @{name}")


def parse(text: str, graph: str, interfaces: dict[str, NodeType], onto: Ontology) -> None:
    r = _Reader(text, graph)
    while not r.eof():
        kw = r.ident()
        if kw == "interface":
            t = NodeType(r.ident(), graph)
            _body(r, t)
            interfaces[t.name] = t
        elif kw == "node":
            n = NodeType(r.ident(), graph)
            if r.take("implements"):
                n.interfaces.append(r.ident())
                while r.take(","):
                    n.interfaces.append(r.ident())
            for ann, args in r.annotations():
                n.ann.setdefault(ann, []).append(args)
            _body(r, n)
            _add(r, onto.nodes, n, onto)
        elif kw == "edge":
            e = EdgeType(r.ident(), graph)
            r.expect(":")
            e.src = r.ident()
            r.expect("->")
            e.dst = r.ident()
            for ann, args in r.annotations():
                if ann == "card":
                    lo, _, hi = args[0].partition("..")
                    e.card = (int(lo or 0), int(hi) if hi else None)
                else:
                    e.ann.setdefault(ann, []).append(args)
            if r.peek("{"):
                _body(r, e)
            _add(r, onto.edges, e, onto)
        else:
            raise r.fail(f"expected interface, node or edge, got {kw!r}")


def _add(r: _Reader, into: dict, t: TypeDef, onto: Ontology) -> None:
    if t.name in onto.nodes or t.name in onto.edges:
        raise r.fail(f"type {t.name!r} is declared twice")
    into[t.name] = t


def load(paths: list[Path]) -> Ontology:
    onto, interfaces = Ontology({}, {}), {}
    for p in paths:
        parse(p.read_text(), p.stem, interfaces, onto)
    _implement(onto, interfaces)
    admit(onto)
    return onto


def _implement(onto: Ontology, interfaces: dict[str, NodeType]) -> None:
    """Interfaces may live in any file, so they are applied once every file is read."""
    for n in onto.nodes.values():
        props, keys, uniques, indexes = {}, [], [], []
        for i in n.interfaces:
            if i not in interfaces:
                raise OntologyError(f"node {n.name}: unknown interface {i!r}", "interface")
            base = interfaces[i]
            props.update(base.props)
            keys, uniques, indexes = keys + base.keys, uniques + base.uniques, indexes + base.indexes
        n.props = {**props, **n.props}
        n.keys, n.uniques, n.indexes = keys + n.keys, uniques + n.uniques, indexes + n.indexes


def admit(onto: Ontology) -> None:
    """Schema admission: the rules a schema must meet before any write uses it."""
    rels: dict[str, str] = {}
    for t in [*onto.nodes.values(), *onto.edges.values()]:
        for p in t.props.values():
            if p.name.startswith("_"):
                raise OntologyError(f"{t.name}.{p.name}: names starting with '_' are reserved", "reserved")
        for prop, *_ in t.ranges:
            if prop not in t.props or t.props[prop].type.base not in NUMERIC:
                raise OntologyError(f"{t.name}: @range needs a numeric property, got {prop!r}", "range")
        for prop, pattern in t.checks:
            if prop not in t.props or t.props[prop].type.base != "String":
                raise OntologyError(f"{t.name}: @check needs a String property, got {prop!r}", "check")
            re.compile(pattern)
        for tup in [*t.keys, *t.uniques, *t.indexes]:
            for prop in tup:
                if prop not in t.props:
                    raise OntologyError(f"{t.name}: constraint names unknown property {prop!r}", "constraint")
        for name, arglists in t.ann.items():
            for args in arglists:
                if len(args) < MAPPING_ARITY.get(name, 0):
                    raise OntologyError(
                        f"{t.name}: @{name} needs {MAPPING_ARITY[name]} argument(s)", "mapping"
                    )
    for n in onto.nodes.values():
        if n.keys != [("id",)]:
            raise OntologyError(f"node {n.name} needs exactly `id: String @key`", "key")
        if n.props["id"].type != PropType("String"):
            raise OntologyError(f"{n.name}.id must be a non-null String", "key")
    for e in onto.edges.values():
        for end in (e.src, e.dst):
            if end not in onto.nodes:
                raise OntologyError(f"edge {e.name}: endpoint {end!r} is not a node type", "endpoint")
        if {"from", "to"} & set(e.props) and e.feed != "activity":
            raise OntologyError(f"edge {e.name}: 'from' and 'to' are reserved on edges", "reserved")
        lo, hi = e.card
        if hi is not None and lo > hi:
            raise OntologyError(f"edge {e.name}: @card({lo}..{hi}) is empty", "card")
        if e.rel in rels:
            raise OntologyError(f"edges {rels[e.rel]} and {e.name} map to the same type {e.rel}", "rel")
        rels[e.rel] = e.name
        assert upper_snake(e.name) == e.rel
