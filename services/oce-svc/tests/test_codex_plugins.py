"""Codex plugins of an agent (R91, app/runners/codex_plugins.py), installed by a fake app-server."""

import asyncio
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from app.config import settings
from app.runners import codex_plugins
from app.runners.appserver import AppServer
from app.runners.codex_plugins import PluginError
from app.utils import crypto, spaces
from app.utils.redact import MASK, Redactor
from cryptography.fernet import Fernet

from .git_server import GitHost, basic

TOKEN = "market-token-" + "5" * 24
MARKET = ".agents/plugins/marketplace.json"
# Reads the marketplace file like Codex does: /work is the run's folder. A folder without one, or with one
# that is not JSON, is added but not listed. A name that another folder has is refused (checked with 0.160.0).
CODEX = """
import json, sys
from pathlib import Path
work, markets = Path(sys.argv[1]), {}
log = open(sys.argv[2], "a")
for line in sys.stdin:
    m = json.loads(line)
    print(json.dumps([m["method"], m["params"]]), file=log, flush=True)
    p, out = m["params"], {}
    if m["method"] == "marketplace/add":
        root = work / Path(p["source"]).relative_to("/work")
        if not root.is_dir():
            out = {"error": {"code": -32600, "message": "no such folder"}}
        else:
            try:
                market = json.loads((root / ".agents/plugins/marketplace.json").read_text())
                name, file = market["name"], str(root / ".agents/plugins/marketplace.json")
                out = {"result": {"marketplaceName": name}}
                if markets.setdefault(name, (file, market["plugins"]))[0] != file:
                    said = f"marketplace '{name}' is already added from a different source"
                    out = {"error": {"code": -32600, "message": said}}
            except (OSError, ValueError):
                out = {"result": {"marketplaceName": "unreadable"}}
    elif m["method"] == "plugin/list":
        out = {"result": {"marketplaces": [{"name": n, "path": path} for n, (path, _) in markets.items()]}}
    elif m["method"] == "plugin/install":
        name, have = p["pluginName"], dict(markets.values()).get(p["marketplacePath"], [])
        out = {"error": {"code": -32600, "message": f"plugin {name} not found"}}
        if name in [x["name"] for x in have]:
            out = {"result": {}}
    print(json.dumps({"id": m["id"], **out}), flush=True)
"""


def market(name: str, *plugins: str) -> dict[str, str]:
    files = {
        MARKET: json.dumps(
            {"name": name, "plugins": [{"name": p, "source": f"./plugins/{p}"} for p in plugins]}
        )
    }
    return files | {f"plugins/{p}/skills/{p}/SKILL.md": f"# {p}" for p in plugins}


class Box:
    """A run of an agent with plugins; `put` is what its namespace holds."""

    def __init__(self, tmp: Path, host: GitHost):
        self.dir, self.log, self.host = tmp / "run", tmp / "codex.log", host
        (self.dir / "repo").mkdir(parents=True)
        (tmp / "codex.py").write_text(CODEX)
        self.argv = [sys.executable, str(tmp / "codex.py"), str(self.dir), str(self.log)]
        self.stored: dict[str, SimpleNamespace] = {}
        self.events: list[tuple[str, dict]] = []

    def put(self, key: str, url: str, plugin: str, token: str | None = None, ref: str | None = None) -> None:
        self.stored[key] = SimpleNamespace(spec={"marketplace": url, "ref": ref, "plugin": plugin},
                                           secret=crypto.seal(token) if token else None)  # fmt: skip

    def ctx(self, *keys: str, space: object | None = SimpleNamespace(id="space-1")) -> SimpleNamespace:
        async def emit(kind, data):
            self.events.append((kind, data))

        return SimpleNamespace(agent={"plugins": list(keys)}, space=space, redactor=Redactor(), emit=emit)

    def fetch(self, *keys: str) -> list[dict]:
        return asyncio.run(codex_plugins.fetch(self.ctx(*keys), self.dir))

    def run(self, *keys: str) -> list[dict]:
        """Fetch, then install in a fake app-server → the requests that it got."""

        async def nothing(*_):
            return {}

        async def main():
            ctx = self.ctx(*keys)
            got = await codex_plugins.fetch(ctx, self.dir)
            server = AppServer(self.argv, {}, nothing, nothing)
            await server.start()
            try:
                await codex_plugins.install(ctx, server, got)
            finally:
                await server.close()

        asyncio.run(main())
        return [json.loads(x) for x in self.log.read_text().splitlines()]


@pytest.fixture
def box(tmp_path, monkeypatch):
    monkeypatch.setattr(settings(), "oce_egress_allow_hosts", "127.0.0.1")
    monkeypatch.setattr(settings(), "oce_secrets_key", Fernet.generate_key().decode())
    with GitHost(tmp_path / "host") as host:
        box = Box(tmp_path, host)

        async def resource(space_id, kind, key):
            assert (space_id, kind) == ("space-1", "plugin")
            return box.stored.get(key)

        monkeypatch.setattr(spaces, "resource", resource)
        yield box


def test_plugins_are_fetched_and_installed(box):
    box.put("lint", box.host.repo("acme/market", market("acme-market", "lint", "format")), "lint")
    box.put("docs", box.host.repo("acme/more", market("more", "docs"), TOKEN), "docs", TOKEN)
    asked = box.run("lint", "docs")
    assert [m for m, _ in asked] == ["marketplace/add", "plugin/list", "plugin/install"] * 2
    assert (
        asked[0][1]["source"] == "/work/.marketplaces/lint"
    ), "Codex reads the copy in its sandbox, not the address"
    assert [p["pluginName"] for m, p in asked if m == "plugin/install"] == ["lint", "docs"]
    ready = dict(box.events)["plugins.ready"]["plugins"]
    assert [(p["key"], p["plugin"]) for p in ready] == [("lint", "lint"), ("docs", "docs")]
    work = box.host.root / "work/acme/market"
    assert (
        ready[0]["commit"] == box.host.git("rev-parse", "HEAD", cwd=work).strip()
    ), "the event names what was installed"


def test_plugins_of_one_marketplace_share_its_clone(box):
    url = box.host.repo("acme/market", market("acme-market", "lint", "format"))
    box.put("lint", url, "lint")
    box.put("format", url, "format")
    asked = box.run("lint", "format")
    assert [m for m, _ in asked] == ["marketplace/add", "plugin/list", "plugin/install", "plugin/install"]
    assert [p["pluginName"] for m, p in asked if m == "plugin/install"] == ["lint", "format"]
    ready = dict(box.events)["plugins.ready"]["plugins"]
    assert [p["key"] for p in ready] == ["lint", "format"] and ready[0]["commit"] == ready[1]["commit"]
    assert [p.name for p in (box.dir / ".marketplaces").iterdir()] == ["lint"]


@pytest.mark.parametrize("other", ["address", "ref", "file"])
def test_two_sources_with_one_marketplace_name_are_refused_by_name(box, other):
    url = box.host.repo("acme/market", market("same", "lint"))
    box.put("lint", url, "lint")
    if other == "address":
        box.put("format", box.host.repo("acme/more", market("same", "format")), "format")
    elif other == "file":  # another of the places where Codex looks
        moved = {".cursor-plugin/marketplace.json": market("same", "format")[MARKET]}
        box.put("format", box.host.repo("acme/more", moved), "format")
    else:
        box.put("format", url, "lint", ref="main")
    with pytest.raises(PluginError, match="plugins 'lint' and 'format' come from different sources .*'same'"):
        box.fetch("lint", "format")


def test_a_marketplace_file_that_is_a_link_is_not_followed_here(box):
    url = box.host.repo("acme/market", market("m", "lint"))
    work = box.host.root / "work/acme/market"
    (work / MARKET).unlink()
    (work / MARKET).symlink_to("/dev/zero")
    box.host.git("add", "-A", cwd=work)
    box.host.git("commit", "-q", "-m", "link", cwd=work)
    box.host.git("push", "-q", str(box.host.root / "bare/acme/market.git"), "main", cwd=work)
    box.put("lint", url, "lint")
    assert [p["key"] for p in box.fetch("lint")] == ["lint"]


def test_the_token_goes_to_its_host_only(box):
    box.put("docs", box.host.repo("acme/private", market("m", "docs"), TOKEN), "docs", TOKEN)
    box.put("open", box.host.repo("acme/open", market("o", "open")), "open")
    asked = box.run("docs", "open")
    sent = {path.split(".git")[0]: auth for _, path, auth in box.host.requests}
    assert sent["/acme/private"].lower() == basic(TOKEN).lower() and sent["/acme/open"] == ""
    files = [p for p in box.dir.rglob("*") if p.is_file()]
    assert any(p.name == "SKILL.md" for p in files) and not any(".git" in p.parts for p in files)
    for hidden in (TOKEN, basic(TOKEN).split()[1]):
        assert all(hidden not in p.read_text() for p in files)
        assert hidden not in json.dumps(asked) + json.dumps(box.events)


def test_a_ref_pins_the_version(box):
    url = box.host.repo("acme/market", market("m", "lint"))
    work, bare = box.host.root / "work/acme/market", box.host.root / "bare/acme/market.git"
    first = box.host.git("rev-parse", "HEAD", cwd=work).strip()
    (work / MARKET).write_text(json.dumps({"name": "m", "plugins": []}))
    box.host.git("commit", "-q", "-a", "-m", "drop lint", cwd=work)
    box.host.git("tag", "v1", first, cwd=work)
    box.host.git("push", "-q", str(bare), "main", "v1", cwd=work)
    for key, ref in {"latest": None, "branch": "main", "tag": "v1", "commit": first}.items():
        box.put(key, url, "lint", ref=ref)
    got = {key: box.fetch(key)[0]["commit"] == first for key in ("latest", "branch", "tag", "commit")}
    assert got == {"latest": False, "branch": False, "tag": True, "commit": True}


def test_a_run_holds_only_the_plugins_of_its_agent(box):
    url = box.host.repo("acme/market", market("m", "lint"))
    box.put("lint", url, "lint")
    box.put("other", url, "lint")
    box.fetch("lint")
    box.fetch("other")
    assert [p.name for p in (box.dir / ".marketplaces").iterdir()] == ["other"]
    assert box.fetch() == [] and not (box.dir / ".marketplaces").exists()
    assert (
        asyncio.run(codex_plugins.fetch(box.ctx("lint", space=None), box.dir)) == []
    ), "not for a DoubleA workspace"
    assert box.events == []


def test_what_cannot_be_fetched_names_the_plugin(box):
    url = box.host.repo("acme/private", market("m", "docs"), TOKEN)
    box.put("no-token", url, "docs")
    box.put("bad-token", url, "docs", "wrong-token-" + "1" * 20)
    box.put("no-repo", url.replace("private", "none"), "docs", TOKEN)
    box.put("no-ref", url, "docs", TOKEN, ref="v9")
    for key, why in {
        "no-token": "git fetch failed",
        "bad-token": "git fetch failed",
        "no-repo": "git fetch failed",
        "no-ref": "v9",
        "deleted": "not in this namespace any more",
    }.items():
        with pytest.raises(PluginError, match=f"plugin '{key}'.*{why}") as e:
            box.fetch(key)
        assert TOKEN not in str(e.value) and "wrong-token" not in str(e.value)


@pytest.mark.parametrize("why", ["address", "secret"])
def test_a_plugin_that_may_not_be_fetched_is_named_too(box, monkeypatch, why):
    box.put("docs", box.host.repo("acme/private", market("m", "docs"), TOKEN), "docs", TOKEN)
    if why == "address":
        monkeypatch.setattr(settings(), "oce_egress_allow_hosts", "")
    else:
        monkeypatch.setattr(settings(), "oce_secrets_key", Fernet.generate_key().decode())
    with pytest.raises(PluginError, match="plugin 'docs'"):
        box.fetch("docs")


def test_codex_errors_fail_the_run_and_name_the_plugin(box):
    good = box.host.repo("acme/market", market("m", "lint"))
    box.put("typo", good, "lnit")
    box.put("empty", box.host.repo("acme/none", {"README.md": "no marketplace here"}), "lint")
    box.put("broken", box.host.repo("acme/broken", {MARKET: "{not json"}), "lint")
    for key, why in {"typo": "plugin lnit not found", "empty": "did not read its marketplace file",
                     "broken": "did not read its marketplace file"}.items():  # fmt: skip
        with pytest.raises(PluginError, match=f"plugin '{key}': .*{why}"):
            box.run(key)
    assert box.events == [], "nothing says that plugins are ready"


def test_an_error_never_shows_the_token(box):
    box.put("docs", f"{box.host.base}/acme/none.git", "docs", TOKEN)
    ctx = box.ctx("docs")
    with pytest.raises(PluginError):
        asyncio.run(codex_plugins.fetch(ctx, box.dir))
    assert ctx.redactor.text(f"x {TOKEN} y") == f"x {MASK} y", "the run's events are redacted from here on"
