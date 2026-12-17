"""Tree-sitter AST → code facts (R28): definitions, calls, inheritance, imports, endpoints.

One generic walk with small per-language hooks. Names are kept simple (the last segment):
calls and bases are resolved later through Symbol hubs, so nothing here needs other files.
"""

from collections import Counter
from dataclasses import dataclass, field

from .languages import SPECS, parser

HTTP = {"get", "post", "put", "patch", "delete", "head", "options", "api_route"}
JAVA_HTTP = {"GetMapping": "GET", "PostMapping": "POST", "PutMapping": "PUT", "PatchMapping": "PATCH",
             "DeleteMapping": "DELETE", "RequestMapping": None}  # fmt: skip
FUNC_VALUES = {"arrow_function", "function_expression", "function", "generator_function"}
MEMBER = {"attribute", "member_expression", "selector_expression", "field_expression"}
SELF = {"self", "this", "cls", "super", "super()"}
RANK = {"direct": 0, "self": 1, "member": 2}


@dataclass
class Def:
    kind: str  # class | interface | function | method | variable
    name: str
    qn: str
    start: int
    end: int
    signature: str = ""
    docstring: str | None = None
    owner: str | None = None
    parent: str | None = None
    is_async: bool = False
    is_test: bool = False
    var_kind: str = "global"
    bases: list[str] = field(default_factory=list)
    implements: list[str] = field(default_factory=list)
    decorators: list[str] = field(default_factory=list)
    calls: Counter = field(default_factory=Counter)
    call_kind: dict[str, str] = field(default_factory=dict)  # direct < self < member (strongest kept)


@dataclass
class Facts:
    lang: str
    defs: list[Def] = field(default_factory=list)
    imports: list[tuple[str, list[str]]] = field(default_factory=list)
    endpoints: list[tuple[str, str | None, str, str]] = field(default_factory=list)
    relations: list[tuple[str, str, str]] = field(default_factory=list)
    refs: list[str] = field(default_factory=list)  # functions used as values: dispatch tables, callbacks


def last(name: str) -> str:
    for sep in ("::", ".", "/"):
        name = name.rsplit(sep, 1)[-1]
    return name.split("<", 1)[0].split("[", 1)[0].strip()


def extract(source: bytes, lang: str) -> Facts:
    w = _Walker(lang)
    root = parser(lang).parse(source).root_node
    w.walk(root, [], None)
    w.facts.refs = _refs(w, root)
    return w.facts


def _refs(w: _Walker, root) -> list[str]:
    """Local or imported function names used as values (`PARSERS = {"x": _x}`, `route(handler)`), not
    called and not declared there. Calls are already counted; these keep "possibly unused" honest."""
    imported = {n for _, ns in w.facts.imports for n in ns} | {last(s) for s, _ in w.facts.imports}
    names = {d.name for d in w.facts.defs if d.kind == "function"} | imported
    out = w.top_calls | {name for o, name in w.attr_calls if o in imported}
    for n in _descendants(root, "identifier"):
        name, p = w.text(n), n.parent
        if name not in names or name in out or p is None or p.type in IMPORT_PARENTS:
            continue
        if p.child_by_field_name("name") == n or p.child_by_field_name("function") == n:
            continue
        out.add(name)
    return sorted(out)


IMPORT_PARENTS = {
    "dotted_name",
    "aliased_import",
    "import_from_statement",
    "import_specifier",
    "import_clause",
}


class _Walker:
    def __init__(self, lang: str):
        self.lang, self.spec, self.facts = lang, SPECS[lang], Facts(lang)
        self.top_calls: set[str] = set()  # calls outside any function (tables built at import time)
        self.attr_calls: set[tuple[str, str]] = set()  # (object, name), for `module.fn()`

    @staticmethod
    def text(n) -> str:
        return n.text.decode("utf-8", "replace") if n is not None else ""

    def walk(self, n, stack: list[Def], owner: str | None) -> None:
        t, sp = n.type, self.spec
        is_type = t in sp.classes or t in sp.interfaces or (t == "type_spec" and self._go_kind(n))
        if is_type and (d := self._type(n, stack)):
            self._add(d)
            for c in n.children:
                self.walk(c, [*stack, d], d.qn)
            return
        if t in sp.functions and (d := self._function(n, stack, owner)):
            self._add(d)
            for c in n.children:
                self.walk(c, [*stack, d], None)
            return
        if t == "impl_item":
            typ = last(self.text(n.child_by_field_name("type")))
            if trait := n.child_by_field_name("trait"):
                self.facts.relations.append(("implements", typ, last(self.text(trait))))
            for c in n.children:
                self.walk(c, stack, typ)
            return
        if t in sp.calls:
            self._call(n, stack)
        elif t in sp.imports:
            self._import(n)
        elif t == "assignment" and self.lang == "python":
            self._py_var(n, stack)
        for c in n.children:
            self.walk(
                c, stack, owner if t in sp.containers or t in ("class_body", "block", "body") else owner
            )

    def _add(self, d: Def) -> None:
        self.facts.defs.append(d)

    def _qn(self, stack: list[Def], name: str, owner: str | None = None) -> str:
        base = owner or (stack[-1].qn if stack else "")
        return f"{base}.{name}" if base else name

    def _go_kind(self, n) -> str | None:
        typ = n.child_by_field_name("type")
        return (
            {"struct_type": "class", "interface_type": "interface"}.get(typ.type) if typ is not None else None
        )

    def _type(self, n, stack: list[Def]) -> Def | None:
        name = self.text(n.child_by_field_name("name"))
        if not name:
            return None
        kind = "interface" if n.type in self.spec.interfaces or self._go_kind(n) == "interface" else "class"
        d = Def(kind, name, self._qn(stack, name), n.start_point[0] + 1, n.end_point[0] + 1)
        d.signature = self._signature(n)
        d.docstring = self._doc(n)
        self._heritage(n, d)
        return d

    def _heritage(self, n, d: Def) -> None:
        def names(node) -> list[str]:
            return [last(self.text(c)) for c in node.named_children if c.type != "keyword_argument"]

        if self.lang == "python" and (sup := n.child_by_field_name("superclasses")) is not None:
            d.bases = names(sup)
        for c in n.named_children:
            if c.type == "class_heritage":
                for h in c.named_children:
                    if h.type == "extends_clause":
                        d.bases += [last(self.text(h.child_by_field_name("value") or h.named_children[0]))]
                    elif h.type == "implements_clause":
                        d.implements += names(h)
                    else:  # JavaScript: the expression itself
                        d.bases.append(last(self.text(h)))
            elif c.type in ("extends_type_clause", "extends_interfaces"):
                d.bases += [last(self.text(x)) for x in _types(c)]
            elif c.type == "superclass":
                d.bases += [last(self.text(x)) for x in c.named_children]
            elif c.type == "super_interfaces":
                d.implements += [last(self.text(x)) for x in _types(c)]

    def _function(self, n, stack: list[Def], owner: str | None) -> Def | None:
        if n.type == "variable_declarator":
            value = n.child_by_field_name("value")
            name = self.text(n.child_by_field_name("name"))
            if value is None or value.type not in FUNC_VALUES:
                if not stack and name and n.child_by_field_name("name").type == "identifier":
                    kind = "constant" if name.isupper() else "global"
                    self._add(
                        Def("variable", name, name, n.start_point[0] + 1, n.end_point[0] + 1, var_kind=kind)
                    )
                return None
            body_node = value
        else:
            body_node = n
            name = self.text(n.child_by_field_name("name"))
        if not name:
            return None
        if n.type == "method_declaration" and self.lang == "go":
            recv = n.child_by_field_name("receiver")
            owner = (
                last(self.text(recv.named_children[0].child_by_field_name("type"))).lstrip("*")
                if recv
                else owner
            )
        in_fn = bool(stack) and stack[-1].kind in ("function", "method")
        kind = "method" if owner and not in_fn else "function"
        d = Def(kind, name, self._qn(stack, name, owner if kind == "method" else None),
                n.start_point[0] + 1, n.end_point[0] + 1, owner=owner if kind == "method" else None)  # fmt: skip
        d.parent = stack[-1].qn if in_fn else None
        d.signature = self._signature(body_node if n.type == "variable_declarator" else n)
        d.docstring = self._doc(n)
        d.is_async = any(c.type == "async" for c in body_node.children)
        d.is_test = name.startswith(("test_", "Test")) or (name.startswith("test") and self.lang != "python")
        self._decorators(n, d)
        return d

    def _decorators(self, n, d: Def) -> None:
        if self.lang == "python" and n.parent is not None and n.parent.type == "decorated_definition":
            for dec in (c for c in n.parent.children if c.type == "decorator"):
                expr = dec.named_children[0] if dec.named_children else None
                call = expr if expr is not None and expr.type == "call" else None
                fn = call.child_by_field_name("function") if call is not None else expr
                d.decorators.append(last(self.text(fn)))
                if call is not None and fn is not None and fn.type == "attribute":
                    self._py_endpoint(last(self.text(fn)), call, d)
        if self.lang == "java":
            mods = next((c for c in n.children if c.type == "modifiers"), None)
            for a in (c for c in (mods.children if mods else []) if "annotation" in c.type):
                name = self.text(a.child_by_field_name("name"))
                d.decorators.append(name)
                args = a.child_by_field_name("arguments")
                path = _first_string(self, args) if args is not None else None
                if name in JAVA_HTTP and path:
                    self.facts.endpoints.append(("http", JAVA_HTTP[name], path, d.qn))

    def _py_endpoint(self, attr: str, call, d: Def) -> None:
        path = _first_string(self, call.child_by_field_name("arguments"))
        if not path:
            return
        if attr in HTTP:
            self.facts.endpoints.append(("http", None if attr == "api_route" else attr.upper(), path, d.qn))
        elif attr == "websocket":
            self.facts.endpoints.append(("websocket", None, path, d.qn))
        elif attr == "method":
            self.facts.endpoints.append(("jsonrpc", None, path, d.qn))

    def _call(self, n, stack: list[Def]) -> None:
        target = next((d for d in reversed(stack) if d.kind in ("function", "method")), None)
        fn = (n.child_by_field_name("function") or n.child_by_field_name("constructor")
              or n.child_by_field_name("name") or n.child_by_field_name("type"))  # fmt: skip
        if fn is None:
            return
        name = self.text(fn.child_by_field_name("property") or fn.child_by_field_name("attribute")
                         or fn.child_by_field_name("field") or fn.child_by_field_name("name") or fn)  # fmt: skip
        name = last(name)
        if n.type.startswith("jsx_") and not name[:1].isupper():
            return  # <div>, not a component
        if name.isidentifier():
            obj = n.child_by_field_name("object") if n.type == "method_invocation" else None
            if fn.type in MEMBER:
                obj = (
                    fn.child_by_field_name("object")
                    or fn.child_by_field_name("operand")
                    or fn.child_by_field_name("value")
                )
            if obj is not None and obj.type == "identifier":
                self.attr_calls.add((self.text(obj), name))
            if target is None:
                self.top_calls.add(name)
                return
            target.calls[name] += 1
            kind = (
                "direct"
                if obj is None and fn.type not in MEMBER
                else ("self" if self.text(obj) in SELF else "member")
            )
            if RANK[kind] < RANK[target.call_kind.get(name, "member")] or name not in target.call_kind:
                target.call_kind[name] = kind

    def _import(self, n) -> None:
        if self.lang == "python":
            mod = n.child_by_field_name("module_name")
            names = [last(self.text(c.child_by_field_name("name") or c))
                     for c in n.children_by_field_name("name")]  # fmt: skip
            if mod is None:
                self.facts.imports += [(self.text(c.child_by_field_name("name") or c), [])
                                       for c in n.children_by_field_name("name")]  # fmt: skip
            else:
                self.facts.imports.append((self.text(mod), names))
        elif self.lang in ("javascript", "typescript", "tsx"):
            src = n.child_by_field_name("source")
            names = [self.text(c.child_by_field_name("name")) for c in _descendants(n, "import_specifier")]
            names += [self.text(c) for c in _descendants(n, "identifier") if c.parent.type == "import_clause"]
            if src is not None:
                self.facts.imports.append((self.text(src).strip("'\"`"), [x for x in names if x]))
        elif self.lang == "go":
            self.facts.imports.append((self.text(n.child_by_field_name("path")).strip('"'), []))
        elif self.lang == "rust":
            raw = self.text(n.child_by_field_name("argument"))
            mod, _, rest = raw.partition("::{")
            names = [last(x) for x in rest.rstrip("}").split(",") if x.strip() and x.strip() != "self"]
            self.facts.imports.append((mod if rest else raw.rsplit("::", 1)[0], names or [last(raw)]))
        elif self.lang == "java":
            raw = self.text(n.named_children[0]) if n.named_children else ""
            self.facts.imports.append((raw.rsplit(".", 1)[0], [last(raw)]))

    def _py_var(self, n, stack: list[Def]) -> None:
        if stack and stack[-1].kind != "class":
            return
        left = n.child_by_field_name("left")
        if left is None or left.type != "identifier":
            return
        name = self.text(left)
        kind = "field" if stack else ("constant" if name.isupper() else "global")
        self._add(Def("variable", name, self._qn(stack, name), n.start_point[0] + 1, n.end_point[0] + 1,
                      var_kind=kind, owner=stack[-1].qn if stack else None))  # fmt: skip

    def _signature(self, n) -> str:
        body = n.child_by_field_name("body")
        raw = n.text[: body.start_byte - n.start_byte] if body is not None else n.text.split(b"\n", 1)[0]
        return " ".join(raw.decode("utf-8", "replace").split())[:240]

    def _doc(self, n) -> str | None:
        body = n.child_by_field_name("body")
        if self.lang == "python" and body is not None and body.named_children:
            first = body.named_children[0]
            if (
                first.type == "expression_statement"
                and first.named_children
                and first.named_children[0].type == "string"
            ):
                return self.text(first.named_children[0]).strip("\"' \n")[:400] or None
            return None
        prev = n.prev_named_sibling
        if prev is not None and prev.type in ("comment", "line_comment", "block_comment"):
            return " ".join(self.text(prev).strip("/*! \n").split())[:400] or None
        return None


def _types(n) -> list:
    out = []
    for c in n.named_children:
        out += c.named_children if c.type == "type_list" else [c]
    return out


def _descendants(n, typ: str):
    for c in n.named_children:
        if c.type == typ:
            yield c
        yield from _descendants(c, typ)


def _first_string(w: _Walker, args) -> str | None:
    if args is None:
        return None
    for c in args.named_children:
        if c.type in ("string", "string_literal", "interpreted_string_literal"):
            return w.text(c).strip("\"'")
        for s in _descendants(c, "string_content"):
            return w.text(s)
    return None
