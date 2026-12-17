"""References found in work text (R25/R28): issue keys, @mentions, file paths, `symbols`, commit SHAs.

Each source node's @derived(refs) edges are replaced on every write of its text, so an edited
comment drops the links it no longer has. Targets must exist in the same workspace.
"""

import re

from ..config import ontology

ISSUE = re.compile(r"\b([A-Z][A-Z0-9]{0,9}-\d+)\b")
MENTION = re.compile(r"(?<![\w.])@([A-Za-z][\w.-]{1,40})")
PATH = re.compile(
    r"(?<![\w/.-])((?:[\w.-]+/)*[\w.-]+\.(?:py|pyi|ts|tsx|js|jsx|mjs|go|rs|java|kt|md|ya?ml|toml|json|sql|sh"
    r"|cedar|cedarschema|pg|css|html|proto))\b"
)
SYMBOL = re.compile(r"`([A-Za-z_][\w.]{1,80})(?:\(\))?`|\b([A-Za-z_]\w{2,80})\(\)")
SHA = re.compile(r"\b([0-9a-f]{7,40})\b")

# dst label → MATCH clause producing `t` for each candidate `x` (one UNWIND row)
MATCH = {
    "Issue": "MATCH (t:Issue {identifier: x}) WHERE t.ws = $ws AND t <> s",
    "User": "MATCH (t:User)-[:MEMBER_OF_WORKSPACE]->(:Workspace {id: $ws}) "
    "WHERE t.agent_key = x OR toLower(replace(t.name, ' ', '')) = toLower(x)",
    "Project": "MATCH (t:Project {ws: $ws}) WHERE size(t.name) >= 3 AND toLower(x) CONTAINS toLower(t.name)",
    "File": "CALL (x) { MATCH (f:File {ws: $ws}) WHERE f.path = x OR f.path ENDS WITH '/' + x "
    "RETURN f LIMIT 3 } WITH s, f AS t",
    "Symbol": "MATCH (t:Symbol {name: x}) WHERE t.ws = $ws",
    "Commit": "MATCH (t:Commit {ws: $ws}) WHERE t.sha STARTS WITH x",
}


def extract(text: str) -> dict[str, list[str]]:
    syms = {a or b for a, b in SYMBOL.findall(text)}
    syms = {s.rsplit(".", 1)[-1] for s in syms if not PATH.fullmatch(s)}
    return {
        "Issue": sorted(set(ISSUE.findall(text))),
        "User": sorted(set(MENTION.findall(text))),
        "Project": [text] if text.strip() else [],
        "File": sorted(set(PATH.findall(text))),
        "Symbol": sorted(syms),
        "Commit": sorted({s for s in SHA.findall(text) if not s.isdigit()}),
    }


def statements(label: str, node_id: str, ws: str | None, text: str) -> list[tuple[str, dict]]:
    edges = [
        e
        for e in ontology().edges.values()
        if e.src == label and e.feed == "derived" and "refs" in e.first("derived")
    ]
    if not edges or not ws:
        return []
    found = extract(text)
    rels = [e.rel for e in edges]
    out = [(f"MATCH (s:{label} {{id: $id}}) MATCH (s)-[r]->() WHERE type(r) IN $rels DELETE r",
            {"id": node_id, "rels": rels})]  # fmt: skip
    for e in edges:
        xs = found.get(e.dst) or []
        if not xs or e.dst not in MATCH:
            continue
        out.append((
            f"MATCH (s:{label} {{id: $id}}) UNWIND $xs AS x {MATCH[e.dst]} MERGE (s)-[:{e.rel}]->(t)",
            {"id": node_id, "ws": ws, "xs": xs},
        ))  # fmt: skip
    return out
