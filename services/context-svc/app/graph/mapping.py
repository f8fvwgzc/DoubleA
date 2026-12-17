"""work-svc events → typed graph ops, driven by the ontology's mapping annotations (R27).

Event envelope (built by work-svc `events.commit`, or by `sync.export` with action "upsert"):
    {sync_id, ws, actor, at, entity, id, action, changes, data}
"""

import json
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Any

from ..config import ontology
from ..ontology.model import NodeType, OntologyError
from .writer import Append, Delete, Link, Next, Node, Unlink, UnlinkId, Via

# What an event is about, when that is not the entity's own node.
TARGET = {"member": ("User", "id"), "team_member": ("Team", "id"), "relation": ("Issue", "data.issue_id")}
TEXT = {"Issue": ("title", "description"), "Task": ("title", "description"), "Comment": ("body",),
        "Artifact": ("title",)}  # fmt: skip


@dataclass
class Plan:
    """Mapping tables built once from the ontology."""

    sources: dict[str, list[tuple[str, str | None, bool]]] = field(default_factory=dict)
    primary: dict[str, str] = field(default_factory=dict)
    via: dict[str, list] = field(default_factory=dict)
    via_dst: dict[str, list] = field(default_factory=dict)
    links: dict[str, list] = field(default_factory=dict)
    activity: list = field(default_factory=list)
    targets: dict[str, str] = field(default_factory=dict)


@lru_cache
def plan() -> Plan:
    o, p = ontology(), Plan()
    for n in o.nodes.values():
        for args in n.ann.get("source", []):
            for src in args:
                entity, _, path = src.partition(".")
                is_list = path.endswith("[]")
                p.sources.setdefault(entity, []).append((n.name, path.removesuffix("[]") or None, is_list))
                if not path:
                    p.primary[entity] = n.name
    for e in o.edges.values():
        if "via" in e.ann:
            p.via.setdefault(e.src, []).append((e, e.first("via")[0]))
        if "via_dst" in e.ann:
            p.via_dst.setdefault(e.dst, []).append((e, e.first("via_dst")[0]))
        for args in e.ann.get("link", []):
            when = args[3].split("=", 1) if len(args) > 3 else None
            p.links.setdefault(args[0], []).append((e, args[1], args[2], when))
        if "activity" in e.ann:
            entity, _, trigger = e.first("activity")[0].rpartition(".")
            p.activity.append((e, entity or None, trigger))
        if "activity_target" in e.ann:
            p.targets[e.dst] = e.name
    return p


def resolve(ev: dict, path: str) -> Any:
    """`id`, `ws`, `actor` from the envelope; `data.x.y` / `changes.x`; a bare name is data.<name>.
    `a|b`: the first alternative that is set (a delete event carries less than an update)."""
    if "|" in path:
        return next((v for v in (resolve(ev, alt) for alt in path.split("|")) if v), None)
    if path in ("id", "ws", "actor"):
        return ev.get(path)
    root, _, rest = path.partition(".")
    cur: Any = ev.get(root) if root in ("data", "changes") else (ev.get("data") or {}).get(root)
    for part in (rest.split(".") if root in ("data", "changes") else path.split(".")[1:]):
        if not part:
            continue
        cur = cur.get(part) if isinstance(cur, dict) else None
    return cur


def _ids(ev: dict, path: str) -> list[str]:
    """A field holding one id, a list of ids, or `list[].id`."""
    if "[]" in path:
        base, _, key = path.partition("[].")
        items = resolve(ev, base) or []
        return [str(i.get(key)) for i in items if isinstance(i, dict) and i.get(key)]
    v = resolve(ev, path)
    if isinstance(v, list):
        return [str(x) for x in v if x]
    return [str(v)] if v else []


def _props(n: NodeType, d: dict, ws: str | None) -> dict:
    props = {k: v for k, v in d.items() if k in n.props}
    if "ws" in n.props and ws:
        props["ws"] = ws
    return ontology().coerce_node(n.name, props)


def _primitive(v: Any) -> Any:
    if v is None or isinstance(v, str | int | float | bool):
        return v
    if isinstance(v, list) and all(isinstance(x, str) for x in v):
        return v
    return json.dumps(v, default=str)


def target(ev: dict) -> tuple[str, str] | None:
    p = plan()
    if ev["entity"] in TARGET:
        label, path = TARGET[ev["entity"]]
        tid = resolve(ev, path)
        return (label, str(tid)) if tid else None
    label = p.primary.get(ev["entity"])
    return (label, str(ev["id"])) if label else None


def ops_for(ev: dict, old: dict | None = None) -> tuple[list, list[tuple[str, str, str, str]]]:
    """Ops for one event, plus text-reference jobs (label, id, ws, text) for refs.py."""
    p, o = plan(), ontology()
    entity, action, ws = ev["entity"], ev["action"], ev.get("ws")
    ops: list = []
    texts: list = []
    data = ev.get("data") or {}

    if action == "deleted":
        if entity in p.primary:
            ops.append(Delete(p.primary[entity], str(ev["id"])))
        for e, src_path, dst_path, _ in p.links.get(entity, []):
            src, dst = resolve(ev, src_path), resolve(ev, dst_path)
            if src and dst:  # e.g. team_member: this one user leaves this one team
                ops.append(Unlink(e.name, str(src), str(dst)))
            else:  # e.g. relation: the event id names the link
                ops.append(UnlinkId(e.name, f"{entity}:{ev['id']}"))
    else:
        for label, path, is_list in p.sources.get(entity, []):
            items = resolve(ev, f"data.{path}") if path else data
            for d in (items or []) if is_list else [items]:
                if not isinstance(d, dict) or not d.get("id"):
                    continue
                n = o.node(label)
                ops.append(Node(label, str(d["id"]), _props(n, d, ws)))
                scoped = {**ev, "data": d}
                for e, path_ in p.via.get(label, []):
                    if _has(scoped, path_):
                        ops.append(Via(e.name, str(d["id"]), _ids(scoped, path_)))
                for e, path_ in p.via_dst.get(label, []):
                    if _has(scoped, path_):
                        ops.append(Via(e.name, str(d["id"]), _ids(scoped, path_), reverse=True))
                if label in TEXT and path is None:
                    text = "\n".join(str(d.get(f) or "") for f in TEXT[label])
                    texts.append((label, str(d["id"]), ws, text))
        for e, src_path, dst_path, when in p.links.get(entity, []):
            src, dst = resolve(ev, src_path), resolve(ev, dst_path)
            if not src or not dst:
                continue
            if when and str(resolve(ev, when[0])) != when[1]:
                ops.append(Unlink(e.name, str(src), str(dst)))
                continue
            props = {
                k: _primitive(resolve(ev, pr.ann["from"][0])) for k, pr in e.props.items() if "from" in pr.ann
            }
            lid = _link_id(entity, str(ev["id"]), str(src), str(dst))
            ops.append(Link(e.name, str(src), str(dst), lid, o.coerce_edge(e.name, props)))

    sync_id = int(ev.get("sync_id") or 0)
    if sync_id and action != "upsert":
        ops += _activity(ev, sync_id, old or {})
    return ops, texts


def _link_id(entity: str, eid: str, src: str, dst: str) -> str:
    """One id per link. A relation event's id names the link; a team_member event's id is the team,
    shared by every member, so the endpoints name it."""
    return f"{entity}:{src}->{dst}" if eid in (src, dst) else f"{entity}:{eid}"


def _has(ev: dict, path: str) -> bool:
    if path in ("ws", "actor", "id"):
        return True
    base = path.partition("[]")[0].removeprefix("data.")
    return base in (ev.get("data") or {})


def _activity(ev: dict, sync_id: int, old: dict) -> list:
    p, ws, actor = plan(), ev.get("ws"), ev.get("actor")
    entity, action, changes = ev["entity"], ev["action"], ev.get("changes") or {}
    aid = f"act:{sync_id}"
    props = {"ws": ws, "sync_id": sync_id, "action": action, "entity_type": entity,
             "entity_id": str(ev["id"]), "at": ev.get("at"), "changes": json.dumps(changes, default=str)}  # fmt: skip
    node = ontology().coerce_node("Activity", {k: v for k, v in props.items() if v})
    ops: list = [Node("Activity", aid, node)]
    ops.append(Via("ActivityOf", aid, [ws] if ws else []))
    ops.append(Via("PerformedBy", aid, [str(actor)] if actor else []))
    ops.append(Next(aid, str(ev["id"]), sync_id))
    tgt = target(ev) if action != "deleted" else None
    if tgt and tgt[0] in p.targets:
        ops.append(Link(p.targets[tgt[0]], aid, tgt[1]))
    if entity == "member" and "Workspace" in p.targets and ws:
        ops.append(Link(p.targets["Workspace"], aid, ws))
    if not actor or action == "deleted":
        return ops
    base = {"at": node.get("at"), "sync_id": sync_id}
    for e, ent, trigger in p.activity:
        if ent and ent != entity:
            continue
        if not ent and p.primary.get(entity) != e.dst:
            continue
        if trigger == action:
            extra: dict = {}
        elif action == "updated" and trigger in changes:
            extra = {
                "field": trigger,
                "to": _primitive(changes[trigger]),
                "from": _primitive(old.get(trigger)),
            }
        else:
            continue
        dst = _dst(ev, e.dst, tgt)
        if dst:
            ops.append(Append(e.name, str(actor), dst, sync_id, {**base, **extra}))
    return ops


def _dst(ev: dict, label: str, tgt: tuple[str, str] | None) -> str | None:
    if tgt and tgt[0] == label:
        return tgt[1]
    if label == "Workspace":
        return ev.get("ws")
    return None


def old_fields(ev: dict) -> tuple[str, str, list[str]] | None:
    """For an update: which node props to read before writing (for activity `from`)."""
    label = plan().primary.get(ev["entity"])
    if ev["action"] != "updated" or not label:
        return None
    fields = [f for f in (ev.get("changes") or {}) if f in ontology().node(label).props]
    return (label, str(ev["id"]), fields) if fields else None


__all__ = ["OntologyError", "ops_for", "old_fields", "plan", "resolve", "target"]
