"""Cedar engine (cedarpy, Rust core). Every allow/deny lives in policies/*.cedar (R22).

Fast path: the schema and the policy set are parsed once and reused; checks go in one batch call.
The schema also gives Cedar the action groups, so policies can say `action in Action::"work"`.
"""

import logging
from functools import lru_cache
from pathlib import Path

lazy import cedarpy

POLICY_DIR = Path(__file__).resolve().parents[2] / "policies"
NS = "DoubleA"
log = logging.getLogger("cedar")

Uid = dict  # {"type": "DoubleA::User", "id": "..."}
Entity = dict  # {"uid": Uid, "attrs": {...}, "parents": [Uid, ...]}


def policy_files() -> dict[str, str]:
    """`authz.policies` serves these as-is: the rules agents and oce-svc follow (R24)."""
    files = {p.name: p.read_text() for p in sorted(POLICY_DIR.glob("*.cedar"))}
    return {"schema.cedarschema": (POLICY_DIR / "schema.cedarschema").read_text(), **files}


@lru_cache
def schema() -> cedarpy.Schema:
    return cedarpy.Schema.from_str((POLICY_DIR / "schema.cedarschema").read_text())


@lru_cache
def _policy_text() -> str:
    return "\n".join(p.read_text() for p in sorted(POLICY_DIR.glob("*.cedar")))


@lru_cache
def policy_set() -> cedarpy.PolicySet:
    return cedarpy.PolicySet.from_str(_policy_text())


def validate() -> list[str]:
    """Policies checked against the schema at startup. Empty list = valid."""
    r = cedarpy.validate_policies(_policy_text(), schema())
    return [] if r.validation_passed else [str(e) for e in r.errors]


def uid(kind: str, id: object) -> Uid:
    return {"type": f"{NS}::{kind}", "id": str(id)}


def ref(kind: str, id: object) -> dict:
    return {"__entity": uid(kind, id)}


def entity(kind: str, id: object, attrs: dict | None = None, parents: list[Uid] | None = None) -> Entity:
    return {"uid": uid(kind, id), "attrs": attrs or {}, "parents": parents or []}


def decide(principal: Entity, checks: list[tuple[str, Entity]], context: dict) -> list[bool]:
    """One Cedar call for many (action, resource) pairs with the same principal and context."""
    if not checks:
        return []
    entities = {(principal["uid"]["type"], principal["uid"]["id"]): principal}
    for _, r in checks:
        entities.setdefault((r["uid"]["type"], r["uid"]["id"]), r)
    requests = [
        {
            "principal": principal["uid"],
            "action": {"type": f"{NS}::Action", "id": action},
            "resource": r["uid"],
            "context": context,
        }
        for action, r in checks
    ]
    results = cedarpy.is_authorized_batch(requests, policy_set(), list(entities.values()), schema())
    for req, res in zip(requests, results, strict=True):
        if res.diagnostics.errors:
            log.warning("cedar error for %s: %s", req["action"]["id"], res.diagnostics.errors)
    return [res.allowed for res in results]
