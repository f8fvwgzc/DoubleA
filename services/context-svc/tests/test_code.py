"""R28: code knowledge without a database — tree-sitter facts, configs, imports, archive safety, analysis."""

import io
import tarfile

import networkx as nx
from app.code import analysis, configs
from app.code.extract import extract
from app.code.imports import Index, resolve
from app.repos.github_app import safe_extract

PY = b'''
from .store import save, load
from ..code import indexer

def _a(t): return t
TABLE = {"a": _a}

@router.get("/items/{id}")
async def get_item(id: str):
    """Read one item."""
    save(id)
    indexer.index(id)
    return load(id)

class Repo(Base):
    def put(self, x):
        self.check(x)
        x.append(1)
'''


def test_python_defs_calls_endpoints_and_refs():
    f = extract(PY, "python")
    defs = {d.qn: d for d in f.defs}
    assert {"get_item", "Repo", "Repo.put", "_a"} <= set(defs)
    get = defs["get_item"]
    assert get.is_async and get.docstring == "Read one item."
    assert get.call_kind["save"] == "direct" and get.call_kind["index"] == "member"
    assert defs["Repo.put"].call_kind["check"] == "self"
    assert defs["Repo"].bases == ["Base"]
    assert ("http", "GET", "/items/{id}", "get_item") in f.endpoints
    assert ".store" in [spec for spec, _ in f.imports]
    assert "_a" in f.refs  # used through TABLE, not called
    assert "index" in f.refs  # indexer.index(): a call through an imported module


def test_tsx_component_and_imports():
    f = extract(
        b'import { cn } from "@/lib/utils";\nexport function Card() { return <Box class={cn("a")} />; }',
        "tsx",
    )
    card = next(d for d in f.defs if d.name == "Card")
    assert card.calls["cn"] == 1 and card.calls["Box"] == 1
    assert f.imports == [("@/lib/utils", ["cn"])]


def test_configs_keep_names_never_values():
    pkg = configs.parse("package.json", '{"dependencies": {"solid-js": "^1.9"}, "scripts": {"dev": "vite"}}')
    assert ("npm", "solid-js", "^1.9", "runtime") in pkg.deps and pkg.scripts[0]["name"] == "dev"
    env = configs.parse(".env.example", "OPENAI_API_KEY=sk-real-looking\n# c\nDB_URL=postgres://x\n")
    assert env.env == ["OPENAI_API_KEY", "DB_URL"] and "sk-real-looking" not in repr(env)
    assert configs.kind_of(".env") is None and configs.kind_of(".env.local") is None
    compose = configs.parse("compose.yaml", "services:\n  db:\n    image: pgvector/pgvector:pg17\n"
                            "    environment: {POSTGRES_PASSWORD: secret}\n  api:\n    build: .\n    depends_on: [db]\n")  # fmt: skip
    svc = {s["name"]: s for s in compose.services}
    assert svc["api"]["depends_on"] == ["db"] and svc["db"]["env"] == ["POSTGRES_PASSWORD"]
    assert "secret" not in repr(compose)
    wf = configs.parse(".github/workflows/ci.yml", "on: [push]\njobs:\n  test:\n    runs-on: ubuntu-latest\n"
                       "    steps: [{uses: actions/checkout@v4}]\n  deploy:\n    needs: test\n    runs-on: x\n")  # fmt: skip
    jobs = {j["name"]: j for j in wf.workflows[0]["jobs"]}
    assert jobs["deploy"]["needs"] == ["test"] and wf.workflows[0]["triggers"] == ["push"]
    assert ("github_action", "actions/checkout", "v4", "build") in wf.deps


def test_import_resolution_confidence():
    ix = Index({"app/a.py", "app/store.py", "app/code/indexer.py", "src/lib/utils.ts", "src/x/Card.tsx"})
    assert resolve("python", "app/a.py", ".store", ["save"], ix)[0][1:] == ("EXTRACTED", "app/store.py")
    hit = resolve("python", "app/features/x.py", "app.code", ["indexer"], ix)
    assert hit[0][2] == "app/code/indexer.py"  # `from pkg import module` → the module file
    assert resolve("typescript", "src/x/Card.tsx", "@/lib/utils", ["cn"], ix)[0][2] == "src/lib/utils.ts"
    assert resolve("python", "app/a.py", "numpy", [], ix)[0][2] is None


def _tar(members: list[tarfile.TarInfo], data: bytes = b"x") -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as t:
        for m in members:
            t.addfile(m, io.BytesIO(data) if m.isfile() else None)
    return buf.getvalue()


def test_safe_extract_refuses_escapes_and_links(tmp_path):
    def f(name):
        m = tarfile.TarInfo(name)
        m.size = 1
        return m

    link = tarfile.TarInfo("top/evil-link")
    link.type, link.linkname = tarfile.SYMTYPE, "/etc/passwd"
    arc = tmp_path / "a.tgz"
    arc.write_bytes(_tar([f("top/ok/file.py"), f("top/../../escape.py"), f("/abs.py"), link]))
    out = tmp_path / "out"
    assert safe_extract(arc, out) == 1
    assert (out / "ok/file.py").read_bytes() == b"x"
    assert not (tmp_path / "escape.py").exists() and not (out / "evil-link").exists()


def _node(G, id, label, name, file, **kw):
    G.add_node(id, label=label, name=name, file=file, test=False, owner=None, decorated=False,
               short=name.rsplit(".", 1)[-1], lang="py", **kw)  # fmt: skip


def test_analysis_gods_cycles_and_unused():
    G = nx.DiGraph()
    for f in ("a", "b", "c"):
        _node(G, f, "File", f"{f}.py", f)
    _node(G, "hub", "Function", "hub", "a")
    for i in range(6):
        _node(G, f"u{i}", "Function", f"user{i}", "b" if i % 2 else "c")
        G.add_edge(f"u{i}", "hub", relation="calls", weight=1.0, confidence="INFERRED")
    _node(G, "dead", "Function", "dead", "c")
    _node(G, "up", "Function", "upgrade", "c")
    G.add_edge("a", "b", relation="imports", weight=1.0, confidence="EXTRACTED")
    G.add_edge("b", "a", relation="imports", weight=1.0, confidence="EXTRACTED")
    a = analysis.analyse(G)
    assert a["gods"][0] == "hub"
    assert any(set(c) == {"a", "b"} for c in a["cycles"])
    unused = [q["node"] for q in a["questions"] if q["kind"] == "isolated"]
    assert "dead" in unused and "up" not in unused  # alembic entry points are not "unused"
