"""context-graph.yaml + the ontology it names, loaded once.

`${NAME}` and `${NAME:-default}` expand from the environment (repo-root .env via `uv run --env-file`).
"""

import os
import re
from functools import lru_cache
from pathlib import Path
from typing import Any

lazy import yaml

from .ontology.model import Ontology
from .ontology.parser import load

ROOT = Path(__file__).resolve().parents[1]
GRAPH_DIR = Path(os.environ.get("CONTEXT_GRAPH_DIR", ROOT / "graph"))
_VAR = re.compile(r"\$\{([A-Z0-9_]+)(?::-([^}]*))?\}")


def _expand(v: Any) -> Any:
    if isinstance(v, str):
        return _VAR.sub(lambda m: os.environ.get(m.group(1)) or (m.group(2) or ""), v)
    if isinstance(v, list):
        return [_expand(x) for x in v]
    if isinstance(v, dict):
        return {k: _expand(x) for k, x in v.items()}
    return v


@lru_cache
def cfg() -> dict[str, Any]:
    return _expand(yaml.safe_load((GRAPH_DIR / "context-graph.yaml").read_text()))


@lru_cache
def ontology() -> Ontology:
    return load([GRAPH_DIR / g["schema"] for g in cfg()["graphs"].values()])


def section(name: str) -> dict[str, Any]:
    return cfg().get(name) or {}


def cache_dir() -> Path:
    p = Path(section("sources").get("cache_dir") or ".cache/repos")
    return p if p.is_absolute() else ROOT / p


def local_roots() -> list[Path]:
    raw = section("sources").get("local", {}).get("roots") or ""
    return [Path(r).expanduser().resolve() for r in raw.split(",") if r.strip()]


def stored_queries() -> dict[str, str]:
    qdir = GRAPH_DIR / (cfg().get("queries") or "queries/")
    return {p.stem: p.read_text() for p in sorted(qdir.glob("*.cypher"))}
