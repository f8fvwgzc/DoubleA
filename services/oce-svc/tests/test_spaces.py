"""Control namespaces (app/utils/spaces.py, R91): whose a stored key is, which models a namespace has, and two calls
that make the same thing at once."""

import asyncio
import uuid
from types import SimpleNamespace as NS

import pytest
from app.features import catalog, registry
from app.models import Skill, Space
from app.utils import models, spaces
from doublea_common.jsonrpc import RpcError
from sqlalchemy.exc import IntegrityError

SHARED = spaces.shared  # the real one: conftest.py replaces it for every test
TEAM = Space(id=uuid.uuid7(), key="team-a", name="A", openai={}, openai_secret=None)
THEIRS = spaces.stored(TEAM.id, "pricing")
ENV = {"api_key": "sk-env-0000000000", "base_url": "https://api.openai.com/v1", "default_model": "gpt-a",
       "models": [{"id": "gpt-a"}, {"id": "gpt-b"}]}  # fmt: skip


class Db:
    """The ids of the namespaces, and oce.skills."""

    def __init__(self, *keys: str):
        self.skills = {k: Skill(key=k, name=k, description="", body="x", version=1) for k in keys}
        self.deleted: list[str] = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_):
        return False

    async def scalars(self, q):
        ids = "spaces.id" in str(q)
        return NS(all=lambda: [TEAM.id] if ids else list(self.skills.values()))

    async def get(self, _model, key):
        return self.skills.get(key)

    async def execute(self, _q):
        return NS(scalars=list)

    async def delete(self, row):
        self.deleted.append(row.key)

    def add(self, row):
        self.skills[row.key] = row

    async def commit(self): ...


def test_only_the_ending_of_a_namespace_makes_a_key_its_own():
    keys = {
        "estimation",
        "code-optimization",
        f"x-{uuid.uuid4().hex[-12:]}",
    }  # 12 letters or digits are no proof
    assert asyncio.run(SHARED(Db(), [*keys, THEIRS])) == keys


def test_work_svc_neither_sees_nor_changes_a_namespaces_skills(monkeypatch):
    db = Db("estimation", THEIRS)
    monkeypatch.setattr(spaces, "shared", SHARED)
    monkeypatch.setattr(catalog, "Session", lambda: db)
    monkeypatch.setattr(catalog, "as_dict", lambda s: {"key": s.key})
    assert asyncio.run(catalog.skills_list()) == [{"key": "estimation"}]
    for call, code in ((catalog.skills_upsert({"key": THEIRS, "name": "x", "body": "mine"}), -32009),
                       (catalog.skills_delete(THEIRS), -32004)):  # fmt: skip
        with pytest.raises(RpcError) as e:
            asyncio.run(call)
        assert e.value.code == code
    assert db.skills[THEIRS].body == "x" and not db.deleted
    asyncio.run(catalog.skills_delete("estimation"))
    assert db.deleted == ["estimation"]


def test_an_agent_of_work_svc_names_nothing_of_a_namespace(monkeypatch):
    monkeypatch.setattr(spaces, "shared", SHARED)
    monkeypatch.setattr(registry, "Session", Db)
    for more in ({"key": THEIRS}, {"skills": [THEIRS]}, {"harness_key": THEIRS}):
        with pytest.raises(RpcError, match=f"used by a control namespace: {THEIRS}"):
            asyncio.run(registry.agents_upsert({"key": "planner", "name": "P"} | more, str(uuid.uuid4())))


def space(secret: str | None = None, **openai) -> Space:
    return Space(id=TEAM.id, key="team-a", openai=openai, openai_secret=secret)


def test_the_installations_key_is_only_for_its_own_models():
    own = [{"id": "gpt-b"}, {"id": "expensive"}]
    kept = spaces.openai_conf(space(models=own), ENV)  # e.g. saved before its own key was removed
    assert (kept["models"], kept["default_model"], kept["api_key"]) == (
        [{"id": "gpt-b"}],
        "gpt-b",
        ENV["api_key"],
    )
    assert spaces.openai_models(space(models=[{"id": "expensive"}]), ENV)["models"] == ENV["models"]
    assert spaces.openai_models(space("sealed", models=own), ENV) == {"models": own, "default_model": "gpt-b"}


def test_the_installations_key_is_only_for_its_own_efforts():
    env = {**ENV, "models": [{"id": "gpt-a", "efforts": ["low", "medium"], "default_effort": "medium"},
                             {"id": "gpt-b", "efforts": [], "default_effort": None}]}  # fmt: skip

    def run(want: str | None, secret: str | None = None, **model) -> tuple[str, str | None]:
        conf = spaces.openai_models(space(secret, models=[{"id": "gpt-a", **model}]), env)
        return models.pick(conf, None, want)

    more = {"efforts": ["low", "max"], "default_effort": "max"}
    assert run(None, **more) == run("max", **more) == ("gpt-a", "low")
    assert run("max", "sealed", **more) == ("gpt-a", "max")  # its own key, its own choice
    assert run("medium", efforts=["low"]) == ("gpt-a", "low")  # it may allow less
    for nothing in ({"efforts": ["max"], "default_effort": "max"}, {"efforts": []}):
        assert run(None, **nothing) == ("gpt-a", "medium")  # never without an effort: OpenAI would choose one
    plain = spaces.openai_models(space(models=[{"id": "gpt-b", "efforts": ["high"]}]), env)
    assert models.pick(plain, None, "high") == ("gpt-b", None)


def test_a_namespace_is_told_where_its_openai_settings_are():
    conf = spaces.openai_conf(space(), {**ENV, "api_key": None})
    with pytest.raises(models.ModelError, match="PUT /v1/namespaces/team-a/openai"):
        models.require_key(conf)
    with pytest.raises(models.ModelError, match="PUT /v1/namespaces/team-a/openai"):
        models.pick({**conf, "models": []}, None, None)


def test_the_second_of_two_creates_becomes_an_update():
    calls = []

    @spaces.upsert
    async def put(name, *, fails):
        calls.append(name)
        if len(calls) <= fails:
            raise IntegrityError("insert", {}, Exception("duplicate key"))
        return name

    assert asyncio.run(put("a", fails=1)) == "a" and calls == ["a", "a"]
    calls.clear()
    with pytest.raises(IntegrityError):
        asyncio.run(put("a", fails=2))
