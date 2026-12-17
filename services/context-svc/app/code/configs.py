"""Config files → dependencies, services, workflows, scripts, env var names (R28).

Values of env vars are never read: `.env.example` gives names only, real `.env` files are ignored
by the indexer before they reach here.
"""

import contextlib
import json
import re
import tomllib
from dataclasses import dataclass, field
from pathlib import PurePosixPath

lazy import yaml

REQ = re.compile(r"^\s*([A-Za-z0-9][A-Za-z0-9._-]*)(?:\[[^\]]*\])?\s*(.*)$")
MAKE_TARGET = re.compile(r"^([A-Za-z0-9][\w.-]*)\s*:(?!=)")
MAKE_CALL = re.compile(r"\$\(MAKE\)\s+([\w.-]+)|\bmake\s+([\w.-]+)")
NPM_CALL = re.compile(r"\b(?:npm run|pnpm(?: run)?|yarn(?: run)?|bun run)\s+([\w:.-]+)")
ENV_NAME = re.compile(r"^\s*(?:export\s+)?([A-Z_][A-Z0-9_]*)\s*=")


@dataclass
class ConfigFacts:
    kind: str
    deps: list[tuple[str, str, str | None, str]] = field(
        default_factory=list
    )  # ecosystem, name, version, scope
    services: list[dict] = field(default_factory=list)  # name, image, ports, depends_on, env
    workflows: list[dict] = field(default_factory=list)  # name, triggers, jobs[name, runs_on, needs, uses]
    scripts: list[dict] = field(default_factory=list)  # name, kind, command, calls
    env: list[str] = field(default_factory=list)
    images: list[str] = field(default_factory=list)  # Dockerfile FROM


def kind_of(path: str) -> str | None:
    p = PurePosixPath(path)
    name = p.name.lower()
    if name == "pyproject.toml":
        return "pyproject"
    if name.startswith("requirements") and name.endswith(".txt"):
        return "requirements"
    if name == "package.json":
        return "package_json"
    if name == "cargo.toml":
        return "cargo"
    if name == "go.mod":
        return "go_mod"
    if name == "dockerfile" or name.startswith("dockerfile.") or name.endswith(".dockerfile"):
        return "dockerfile"
    if re.fullmatch(r"(docker-)?compose(\.[\w-]+)?\.ya?ml", name):
        return "compose"
    if ".github/workflows/" in "/" + path and p.suffix in (".yml", ".yaml"):
        return "github_workflow"
    if name in ("makefile", "gnumakefile") or p.suffix == ".mk":
        return "makefile"
    if name == ".env.example" or name.endswith(".env.example"):
        return "env_example"
    return None


def parse(path: str, text: str) -> ConfigFacts | None:
    kind = kind_of(path)
    if not kind:
        return None
    f = ConfigFacts(kind)
    # a broken config still gets its Config node; just no facts
    with contextlib.suppress(
        ValueError, TypeError, KeyError, AttributeError, tomllib.TOMLDecodeError, yaml.YAMLError
    ):
        PARSERS[kind](text, f)
    return f


def _pep508(spec: str, scope: str, f: ConfigFacts) -> None:
    spec = spec.split(";", 1)[0].strip()
    m = REQ.match(spec)
    if m and not spec.startswith(("-", "#", "git+", "http")):
        f.deps.append(("pypi", m.group(1).lower().replace("_", "-"), m.group(2).strip() or None, scope))


def _pyproject(text: str, f: ConfigFacts) -> None:
    d = tomllib.loads(text)
    proj = d.get("project") or {}
    for s in proj.get("dependencies") or []:
        _pep508(s, "runtime", f)
    for group in (proj.get("optional-dependencies") or {}).values():
        for s in group:
            _pep508(s, "optional", f)
    for group in (d.get("dependency-groups") or {}).values():
        for s in group:
            if isinstance(s, str):
                _pep508(s, "dev", f)
    for s in ((d.get("tool") or {}).get("uv") or {}).get("dev-dependencies") or []:
        _pep508(s, "dev", f)
    for name, target in (proj.get("scripts") or {}).items():
        f.scripts.append({"name": name, "kind": "uv", "command": target, "calls": []})


def _requirements(text: str, f: ConfigFacts) -> None:
    for line in text.splitlines():
        line = line.split("#", 1)[0].strip()
        if line:
            _pep508(line, "runtime", f)


def _package_json(text: str, f: ConfigFacts) -> None:
    d = json.loads(text)
    scopes = {"dependencies": "runtime", "devDependencies": "dev", "peerDependencies": "runtime",
              "optionalDependencies": "optional"}  # fmt: skip
    for key, scope in scopes.items():
        for name, ver in (d.get(key) or {}).items():
            f.deps.append(("npm", name, str(ver), scope))
    for name, cmd in (d.get("scripts") or {}).items():
        f.scripts.append(
            {"name": name, "kind": "npm", "command": str(cmd), "calls": NPM_CALL.findall(str(cmd))}
        )


def _cargo(text: str, f: ConfigFacts) -> None:
    d = tomllib.loads(text)
    for key, scope in (
        ("dependencies", "runtime"),
        ("dev-dependencies", "dev"),
        ("build-dependencies", "build"),
    ):
        for name, spec in (d.get(key) or {}).items():
            ver = spec if isinstance(spec, str) else (spec or {}).get("version")
            f.deps.append(("cargo", name, ver, scope))
    for name, spec in ((d.get("workspace") or {}).get("dependencies") or {}).items():
        f.deps.append(
            ("cargo", name, spec if isinstance(spec, str) else (spec or {}).get("version"), "runtime")
        )


def _go_mod(text: str, f: ConfigFacts) -> None:
    block = False
    for line in text.splitlines():
        line = line.split("//", 1)[0].strip()
        if line.startswith("require ("):
            block = True
            continue
        if block and line == ")":
            block = False
            continue
        parts = line.removeprefix("require ").split() if (block or line.startswith("require ")) else []
        if len(parts) >= 2:
            f.deps.append(("go", parts[0], parts[1], "runtime"))


def _dockerfile(text: str, f: ConfigFacts) -> None:
    for line in text.splitlines():
        m = re.match(r"^\s*FROM\s+(?:--platform=\S+\s+)?(\S+)", line, re.I)
        if m and not m.group(1).startswith("$"):
            f.images.append(m.group(1))
            f.deps.append(
                ("docker", m.group(1).split("@", 1)[0].rsplit(":", 1)[0], _tag(m.group(1)), "build")
            )


def _tag(image: str) -> str | None:
    base = image.split("@", 1)[0]
    return base.rsplit(":", 1)[1] if ":" in base.rsplit("/", 1)[-1] else None


def _compose(text: str, f: ConfigFacts) -> None:
    d = yaml.safe_load(text) or {}
    for name, svc in (d.get("services") or {}).items():
        svc = svc or {}
        env = svc.get("environment") or {}
        names = list(env) if isinstance(env, dict) else [str(e).split("=", 1)[0] for e in env]
        deps = svc.get("depends_on") or []
        f.services.append({
            "name": name, "image": svc.get("image"), "ports": [str(p) for p in svc.get("ports") or []],
            "depends_on": list(deps) if isinstance(deps, dict | list) else [], "env": names,
        })  # fmt: skip
        if svc.get("image"):
            img = str(svc["image"])
            f.deps.append(("docker", img.split("@", 1)[0].rsplit(":", 1)[0], _tag(img), "runtime"))


def _workflow(text: str, f: ConfigFacts) -> None:
    d = yaml.safe_load(text) or {}
    on = d.get("on", d.get(True))  # YAML 1.1 reads `on:` as True
    triggers = list(on) if isinstance(on, dict | list) else ([str(on)] if on else [])
    jobs = []
    for jname, job in (d.get("jobs") or {}).items():
        job = job or {}
        needs = job.get("needs") or []
        uses = [s["uses"] for s in job.get("steps") or [] if isinstance(s, dict) and s.get("uses")]
        if job.get("uses"):
            uses.append(job["uses"])
        jobs.append({"name": jname, "runs_on": str(job.get("runs-on") or "") or None,
                     "needs": [needs] if isinstance(needs, str) else list(needs), "uses": uses})  # fmt: skip
        for u in uses:
            if not u.startswith("./"):
                name, _, ver = u.partition("@")
                f.deps.append(("github_action", name, ver or None, "build"))
    f.workflows.append(
        {"name": str(d.get("name") or ""), "triggers": [str(t) for t in triggers], "jobs": jobs}
    )


def _makefile(text: str, f: ConfigFacts) -> None:
    current = None
    for line in text.splitlines():
        m = MAKE_TARGET.match(line)
        if m and m.group(1) not in (".PHONY", ".DEFAULT_GOAL"):
            current = {"name": m.group(1), "kind": "make", "command": None, "calls": []}
            prereqs = line.split(":", 1)[1].split("#", 1)[0].split()
            current["calls"] += [p for p in prereqs if re.fullmatch(r"[\w.-]+", p)]
            f.scripts.append(current)
        elif current and line.startswith("\t"):
            cmd = line.strip()
            current["command"] = current["command"] or cmd[:240]
            current["calls"] += [a or b for a, b in MAKE_CALL.findall(cmd)]
        elif line.strip() and not line.startswith((" ", "#")):
            current = None


def _env_example(text: str, f: ConfigFacts) -> None:
    f.env = [m.group(1) for line in text.splitlines() if (m := ENV_NAME.match(line))]


PARSERS = {"pyproject": _pyproject, "requirements": _requirements, "package_json": _package_json,
           "cargo": _cargo, "go_mod": _go_mod, "dockerfile": _dockerfile, "compose": _compose,
           "github_workflow": _workflow, "makefile": _makefile, "env_example": _env_example}  # fmt: skip
