"""One file's facts → typed graph ops (R28). Ids are namespaced by repository and file.

File      {repo}:f:{path}          defs     {file_id}#{qualified_name}
Symbol    {repo}:sym:{name}        Module   {repo}:mod:{name}
Package   {ws}:pkg:{eco}:{name}    EnvVar   {repo}:env:{name}
"""

from dataclasses import dataclass, field
from pathlib import PurePosixPath

from ..config import ontology
from ..graph.writer import Link, Node
from . import configs
from .extract import Def, Facts
from .languages import NAMES, is_doc, is_test

LABEL = {"class": "Class", "interface": "Interface", "function": "Function", "method": "Method",
         "variable": "Variable"}  # fmt: skip
DEFINES = {"Class": "DefinesClass", "Interface": "DefinesInterface", "Function": "DefinesFunction",
           "Method": "DefinesMethod", "Variable": "DefinesVariable"}  # fmt: skip
SYMBOL_EDGE = {"Class": "ClassSymbol", "Interface": "InterfaceSymbol", "Function": "FunctionSymbol",
               "Method": "MethodSymbol", "Variable": "VariableSymbol"}  # fmt: skip


@dataclass
class Ctx:
    ws: str
    repo: str
    commit: str
    ops: list = field(default_factory=list)

    def node(self, label: str, id: str, **props) -> str:
        if label != "Language":
            props = {"ws": self.ws, **props}
        props = ontology().coerce_node(label, {k: v for k, v in props.items() if v is not None})
        self.ops.append(Node(label, id, props))
        return id

    def link(self, edge: str, src: str, dst: str, **props) -> None:
        props = (
            ontology().coerce_edge(edge, {k: v for k, v in props.items() if v is not None}) if props else {}
        )
        self.ops.append(Link(edge, src, dst, None, props))

    def symbol(self, name: str) -> str:
        return self.node("Symbol", f"{self.repo}:sym:{name}", repo=self.repo, name=name)

    def package(self, eco: str, name: str) -> str:
        return self.node("Package", f"{self.ws}:pkg:{eco}:{name}", name=name, ecosystem=eco)


def file_id(repo: str, path: str) -> str:
    return f"{repo}:f:{path}"


def module_name(path: str, lang: str | None) -> str | None:
    p = PurePosixPath(path)
    if lang == "python":
        parts = list(p.with_suffix("").parts)
        if parts[-1] == "__init__":
            parts.pop()
        return ".".join(parts) or None
    if lang in ("javascript", "typescript", "tsx", "rust", "java", "go"):
        return str(p.with_suffix(""))
    return None


def file_ops(
    c: Ctx,
    path: str,
    text: str,
    size: int,
    sha: str,
    lang: str | None,
    facts: Facts | None,
    imports: list[tuple[str, str, str | None]],
    blob_key: str | None,
    chunking: tuple[int, int],
) -> None:
    """`imports`: resolved (spec, kind, target_path) where kind is file | module and confidence is in spec."""
    fid = file_id(c.repo, path)
    cfg = configs.parse(path, text)
    p = PurePosixPath(path)
    c.node("File", fid, repo=c.repo, path=path, name=p.name, ext=p.suffix.lower() or None,
           language=lang, size=size, lines=text.count("\n") + 1, sha256=sha, blob_key=blob_key,
           is_test=is_test(path), is_config=cfg is not None, is_doc=is_doc(path),
           imports=sorted({spec for spec, *_ in imports}) or None, refs=(facts.refs if facts else None) or None)  # fmt: skip
    c.link("FileInRepository", fid, c.repo)
    c.link("IndexedAt", fid, c.commit)
    if lang:
        c.link("WrittenIn", fid, c.node("Language", NAMES[lang]))
        if mod := module_name(path, lang):
            c.link(
                "FileModule",
                fid,
                c.node("Module", f"{c.repo}:mod:{mod}", repo=c.repo, name=mod, external=False),
            )
    for spec, conf, target in imports:
        if target:
            c.link("ImportsFile", fid, file_id(c.repo, target), confidence=conf)
        else:
            c.link(
                "Imports",
                fid,
                c.node("Module", f"{c.repo}:mod:{spec}", repo=c.repo, name=spec, external=True),
            )
    if facts:
        for name in sorted({n for _, names in facts.imports for n in names if n.isidentifier()}):
            c.link("ImportsSymbol", fid, c.symbol(name))
        _defs(c, fid, facts)
    if cfg:
        _config(c, fid, path, cfg)
    _chunks(
        c,
        fid,
        path,
        text,
        "code" if lang else ("config" if cfg else ("doc" if is_doc(path) else "text")),
        *chunking,
    )


def _defs(c: Ctx, fid: str, f: Facts) -> None:
    ids: dict[str, tuple[str, Def]] = {}
    local_names = {d.name for d in f.defs if d.kind != "variable"}
    for d in f.defs:
        label = LABEL[d.kind]
        did = f"{fid}#{'var:' if d.kind == 'variable' else ''}{d.qn}"
        ids.setdefault(d.qn, (did, d))
        common = {"repo": c.repo, "file_id": fid, "name": d.name, "qualified_name": d.qn}
        if d.kind == "variable":
            c.node(label, did, **common, line=d.start, kind=d.var_kind)
        else:
            extra = {"is_async": d.is_async, "is_test": d.is_test} if d.kind in ("function", "method") else {}
            if d.kind == "method":
                extra["owner"] = d.owner
            c.node(label, did, **common, start_line=d.start, end_line=d.end, signature=d.signature or None,
                   docstring=d.docstring, **extra)  # fmt: skip
        c.link(SYMBOL_EDGE[label], did, c.symbol(d.name))
        owner = ids.get(d.owner or "") if d.owner else None
        parent = ids.get(d.parent or "") if d.parent else None
        if d.kind == "method":
            c.link("DefinesMethod", fid, did)
            if owner and owner[1].kind == "class":
                c.link("HasMethod", owner[0], did)
            elif owner and owner[1].kind == "interface":
                c.link("DeclaresMethod", owner[0], did)
        elif d.kind == "variable" and owner and owner[1].kind == "class":
            c.link("HasField", owner[0], did)
        elif parent and d.kind == "function" and parent[1].kind == "function":
            c.link("NestedFunction", parent[0], did)
        elif parent and d.kind == "class" and parent[1].kind == "class":
            c.link("NestedClass", parent[0], did)
        else:
            c.link(DEFINES[label], fid, did)
        for b in d.bases:
            c.link("ExtendsInterface" if d.kind == "interface" else "InheritsFrom", did, c.symbol(b))
        for i in d.implements:
            c.link("ImplementsInterface", did, c.symbol(i))
        if d.kind in ("function", "method"):
            for name, n in d.calls.items():
                conf = "EXTRACTED" if name in local_names and d.call_kind.get(name) != "member" else None
                c.link(
                    "Calls" if d.kind == "function" else "MethodCalls",
                    did,
                    c.symbol(name),
                    count=n,
                    confidence=conf,
                    kind=d.call_kind.get(name),
                )
                if d.is_test and d.kind == "function":
                    c.link("TestsSymbol", did, c.symbol(name))
            for dec in d.decorators:
                c.link("DecoratedBy" if d.kind == "function" else "MethodDecoratedBy", did, c.symbol(dec))
    for rel, typ, trait in f.relations:
        if rel == "implements" and typ in ids and ids[typ][1].kind == "class":
            c.link("ImplementsInterface", ids[typ][0], c.symbol(trait))
    for kind, method, path, qn in f.endpoints:
        if qn not in ids:
            continue
        ep = c.node("Endpoint", f"{fid}#ep:{kind}:{method or '*'}:{path}", repo=c.repo, file_id=fid, kind=kind,
                    method=method, path=path)  # fmt: skip
        did, d = ids[qn]
        c.link("DefinesEndpoint" if d.kind == "function" else "MethodDefinesEndpoint", did, ep)


def _config(c: Ctx, fid: str, path: str, f: configs.ConfigFacts) -> None:
    cid = c.node("Config", f"{fid}#cfg", repo=c.repo, file_id=fid, kind=f.kind, path=path)
    c.link("ConfigOf", cid, fid)
    for eco, name, ver, scope in f.deps:
        c.link("DeclaresDependency", cid, c.package(eco, name), version=ver, scope=scope)
    for img in f.images:
        c.link("BuildsFrom", fid, c.package("docker", img.split("@", 1)[0].rsplit(":", 1)[0]))
    for s in f.services:
        sid = c.node("Service", f"{fid}#svc:{s['name']}", repo=c.repo, file_id=fid, name=s["name"],
                     image=s.get("image"), ports=s.get("ports") or None)  # fmt: skip
        c.link("DefinesService", cid, sid)
        for dep in s.get("depends_on") or []:
            c.link("ServiceDependsOn", sid, f"{fid}#svc:{dep}")
        if s.get("image"):
            c.link("UsesImage", sid, c.package("docker", str(s["image"]).split("@", 1)[0].rsplit(":", 1)[0]))
        for e in s.get("env") or []:
            c.link("ServiceUsesEnvVar", sid, c.node("EnvVar", f"{c.repo}:env:{e}", repo=c.repo, name=e))
    for w in f.workflows:
        wid = c.node("Workflow", f"{fid}#wf", repo=c.repo, file_id=fid, name=w["name"] or path,
                     triggers=w["triggers"] or None)  # fmt: skip
        c.link("DefinesWorkflow", cid, wid)
        for j in w["jobs"]:
            jid = c.node(
                "Job",
                f"{fid}#job:{j['name']}",
                repo=c.repo,
                file_id=fid,
                name=j["name"],
                runs_on=j["runs_on"],
            )
            c.link("HasJob", wid, jid)
            for n in j["needs"]:
                c.link("JobNeeds", jid, f"{fid}#job:{n}")
            for u in j["uses"]:
                if not u.startswith("./"):
                    c.link("UsesAction", jid, c.package("github_action", u.partition("@")[0]))
    names = {s["name"] for s in f.scripts}
    for s in f.scripts:
        sid = c.node("Script", f"{fid}#script:{s['name']}", repo=c.repo, file_id=fid, name=s["name"],
                     kind=s["kind"], command=s.get("command"))  # fmt: skip
        c.link("DefinesScript", cid, sid)
        for call in set(s["calls"]) & names - {s["name"]}:
            c.link("ScriptCalls", sid, f"{fid}#script:{call}")
    for e in f.env:
        c.link("DeclaresEnvVar", cid, c.node("EnvVar", f"{c.repo}:env:{e}", repo=c.repo, name=e))


def _chunks(c: Ctx, fid: str, path: str, text: str, kind: str, size: int, overlap: int) -> None:
    lines = text.splitlines()
    step = max(1, size - overlap)
    for n, start in enumerate(range(0, max(len(lines), 1), step)):
        body = "\n".join(lines[start : start + size]).strip()
        if body:
            ch = c.node("Chunk", f"{fid}#ch{n}", repo=c.repo, file_id=fid, path=path, kind=kind, text=body[:8000],
                        start_line=start + 1, end_line=min(start + size, len(lines)))  # fmt: skip
            c.link("ChunkOfFile", ch, fid)
        if start + size >= len(lines):
            break
