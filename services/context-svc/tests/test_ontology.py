"""R25: the typed ontology loads, is big enough, and refuses bad schemas and bad writes."""

import datetime as dt

import pytest
from app.config import cfg, ontology
from app.ontology.model import Ontology, OntologyError
from app.ontology.parser import admit, load, parse

CORE = ["Workspace", "Team", "Project", "Issue", "Task", "Artifact", "User", "Comment", "Activity"]


def test_at_least_150_edge_types():
    assert len(ontology().edges) >= 150


@pytest.mark.parametrize("node", CORE)
def test_core_types_have_15_edge_types(node):
    assert len(ontology().touching(node)) >= 15, node


def test_every_edge_is_its_own_relationship_type():
    rels = [e.rel for e in ontology().edges.values()]
    assert len(rels) == len(set(rels))
    assert ontology().edge("AssignedTo").rel == "ASSIGNED_TO"
    assert ontology().edge("ASSIGNED_TO").name == "AssignedTo"


def test_every_graph_in_config_is_loaded():
    assert set(ontology().summary()["graphs"]) == set(cfg()["graphs"])


def _schema(text: str) -> Ontology:
    o, ifaces = Ontology({}, {}), {}
    parse(text, "t", ifaces, o)
    admit(o)
    return o


GOOD = """
node Person { id: String @key  age: I32?  email: String? @unique  role: enum(dev, pm)  @range(age, 0..150) }
node Company { id: String @key  name: String @index  code: String?  @check(code, "^[A-Z]+$") }
edge WorksAt: Person -> Company @card(0..1) { since: Date? }
"""


def test_coercion_converts_and_checks_types():
    o = _schema(GOOD)
    out = o.coerce_node("Person", {"id": "p1", "age": 30, "role": "dev", "extra": 1})
    assert out == {"id": "p1", "age": 30, "role": "dev"}
    assert o.coerce_edge("WorksAt", {"since": "2026-01-02"}) == {"since": dt.date(2026, 1, 2)}


@pytest.mark.parametrize(
    "node,props,check",
    [
        ("Person", {"age": 200}, "range"),
        ("Person", {"age": "x"}, "type"),
        ("Person", {"role": "ceo"}, "enum"),
        ("Person", {"id": None}, "nullable"),
        ("Company", {"code": "abc"}, "check"),
        ("Person", {"nope": 1}, "closed"),
    ],
)
def test_bad_writes_are_refused(node, props, check):
    with pytest.raises(OntologyError) as e:
        _schema(GOOD).coerce_node(node, props, strict=True)
    assert e.value.check == check
    assert str(e.value).endswith(f"[check: {check}]")


@pytest.mark.parametrize(
    "text,check",
    [
        ("node A { id: String @key }\nedge E: A -> B", "endpoint"),
        ("node A { name: String }", "key"),
        ("node A { id: String @key  _x: I32 }", "reserved"),
        ("node A { id: String @key  n: String  @range(n, 0..1) }", "range"),
        ("node A { id: String @key }\nedge E: A -> A @card(2..1)", "card"),
        ("node A { id: String @key }\nnode A { id: String @key }", "syntax"),
        ("node A { id: Strng @key }", "syntax"),
        ("node A { id: String @key }\nedge E: A -> A @link(x)", "mapping"),
    ],
)
def test_bad_schemas_are_refused(text, check):
    with pytest.raises(OntologyError) as e:
        _schema(text)
    assert e.value.check == check


def test_interfaces_can_live_in_another_file(tmp_path):
    (tmp_path / "a.pg").write_text("node X implements Base { name: String }")
    (tmp_path / "b.pg").write_text("interface Base { id: String @key }")
    o = load([tmp_path / "a.pg", tmp_path / "b.pg"])
    assert list(o.node("X").props) == ["id", "name"]


def test_render_is_compact_schema_for_agents():
    text = ontology().render({"Issue"})
    assert "node Issue {" in text and "(Issue)-[:ASSIGNED_TO]->(User)" in text


def test_repository_links_to_many_projects():  # R76
    e = ontology().edge("RepositoryOfProject")
    assert (e.src, e.dst, e.rel) == ("Repository", "Project", "REPOSITORY_OF_PROJECT")
    assert e.first("via")[0] == "project_ids" and "card" not in e.ann  # many projects, replaced per event


def test_issue_identifiers_are_unique_per_workspace_only():  # two workspaces may both have ENG-1
    n = ontology().node("Issue")
    assert ("ws", "identifier") in n.uniques and ("identifier",) not in n.uniques


def test_retired_constraints_are_dropped_without_prune(monkeypatch):
    """An old global key (dx_issue_identifier_unique) would refuse valid writes on volumes made before the fix."""
    import asyncio

    from app.graph import schema

    done = []

    async def plan():
        return {"declared": 1, "create": [], "rebuild": [], "by_kind": {},
                "stale": ["dx_issue_identifier_unique", "dx_cycle_ws"]}  # fmt: skip

    async def existing():
        return {"dx_issue_identifier_unique": "constraint", "dx_cycle_ws": "range"}

    async def write(cypher, **_):
        done.append(cypher)

    monkeypatch.setattr(schema, "plan", plan)
    monkeypatch.setattr(schema, "existing", existing)
    monkeypatch.setattr(schema.db, "write", write)
    out = asyncio.run(schema.apply(prune=False))
    assert (
        done == ["DROP CONSTRAINT dx_issue_identifier_unique IF EXISTS"]
        and out["dropped"] == done[0].split()[2:3]
    )
