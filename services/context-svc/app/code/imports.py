"""Resolve import specs to files inside the repository (graphify-style confidence).

EXTRACTED  the spec names the file exactly (relative JS/TS import, relative Python import)
INFERRED   one file matches by module path
AMBIGUOUS  several files match; the one nearest the importer is kept
No match → an external Module.
"""

import posixpath
from collections import defaultdict

JS_EXT = (".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", "/index.ts", "/index.tsx", "/index.js", "/index.jsx")
JS_ALIASES = ("@/", "~/")


class Index:
    def __init__(self, paths: set[str]):
        self.paths = paths
        self.dirs: dict[str, list[str]] = defaultdict(list)
        for p in paths:
            self.dirs[posixpath.dirname(p)].append(p)

    def suffix(self, *ends: str) -> list[str]:
        return [p for p in self.paths if any(p == e or p.endswith("/" + e) for e in ends)]


def _nearest(importer: str, found: list[str]) -> tuple[str, str] | None:
    if not found:
        return None
    if len(found) == 1:
        return found[0], "INFERRED"
    common = lambda p: len(posixpath.commonpath([importer, p]))  # noqa: E731
    best = sorted(found, key=lambda p: (-common(p), len(p), p))
    return best[0], "AMBIGUOUS"


def resolve(
    lang: str, importer: str, spec: str, names: list[str], ix: Index
) -> list[tuple[str, str | None, str | None]]:
    """[(spec, confidence, target_path)]; target None means external."""
    if lang == "python" and names:  # `from pkg import module`: the modules are what is imported
        subs = [(f"{spec}.{n}" if not spec.endswith(".") else f"{spec}{n}") for n in names]
        found = [(s, h) for s in subs if (h := _one(lang, importer, s, ix))]
        if found:
            return [(s, h[1], h[0]) for s, h in found]
    hit = _one(lang, importer, spec, ix)
    if hit is None:
        return [(spec, None, None)]
    return [(spec, hit[1], hit[0])]


def _one(lang: str, importer: str, spec: str, ix: Index) -> tuple[str, str] | None:
    here = posixpath.dirname(importer)
    if lang == "python":
        level = len(spec) - len(spec.lstrip("."))
        mod = spec.lstrip(".").replace(".", "/")
        if level:
            base = here
            for _ in range(level - 1):
                base = posixpath.dirname(base)
            for cand in (
                (f"{base}/{mod}.py", f"{base}/{mod}/__init__.py") if mod else (f"{base}/__init__.py",)
            ):
                cand = cand.lstrip("/")
                if cand in ix.paths:
                    return cand, "EXTRACTED"
            return None
        return _nearest(importer, ix.suffix(f"{mod}.py", f"{mod}/__init__.py", f"{mod}.pyi")) if mod else None
    if lang in ("javascript", "typescript", "tsx"):
        if spec.startswith("."):
            base = posixpath.normpath(posixpath.join(here, spec))
            for cand in (base, *(base + e for e in JS_EXT)):
                if cand in ix.paths:
                    return cand, "EXTRACTED"
            return None
        if spec.startswith(JS_ALIASES):
            rest = spec[2:]
            found = [p for p in ix.paths for e in ("", *JS_EXT) if p.endswith(f"src/{rest}{e}")]
            return _nearest(importer, sorted(set(found)))
        return None
    if lang == "go":
        parts = spec.split("/")
        for n in range(len(parts), 0, -1):
            tail = "/".join(parts[-n:])
            dirs = [d for d in ix.dirs if d == tail or d.endswith("/" + tail)]
            if dirs and "." in parts[0]:
                files = [
                    p for d in dirs for p in ix.dirs[d] if p.endswith(".go") and not p.endswith("_test.go")
                ]
                return _nearest(importer, files[:1] if len(dirs) == 1 else files)
        return None
    if lang == "rust":
        parts = spec.split("::")
        if parts[0] in ("crate", "self", "super"):
            mod = "/".join(parts[1:])
            return (
                _nearest(importer, ix.suffix(f"src/{mod}.rs", f"src/{mod}/mod.rs", f"{mod}.rs"))
                if mod
                else None
            )
        return None
    if lang == "java":
        return _nearest(importer, ix.suffix(spec.replace(".", "/") + ".java"))
    return None
