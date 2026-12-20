"""OCE resource builders (R90, utils/occ_resources.py): names, an agent's Configuration values, fingerprints, deploy
failure texts; no key in any Configuration oce-svc sends to OCC; the values against OCE's pinned schema."""

import asyncio
import json
import re
from pathlib import Path

import pytest
from app.config import ROOT
from app.utils import occ, occ_sync
from app.utils import occ_resources as R

from .fake_occ import BILLING, KEY_REF
from .fake_occ_rules import live_refs
from .fake_store import occ_env, settle

KEY = "sk-proj-" + "Zz9Yy8Xx7Ww6Vv5Uu4Tt" * 2
WS = "01a27ee6-dd07-7604-8665-5af59696ae24"
CONF = {"api_key": KEY, "base_url": "https://api.openai.com/v1", "default_model": "gpt-5.6-terra", "_gen": 0,
        "models": [{"id": "gpt-5.6-terra", "efforts": ["none", "low", "medium"], "default_effort": "medium"},
                   {"id": "gpt-plain", "efforts": [], "default_effort": None}]}  # fmt: skip
SCHEMA = Path(ROOT) / ".data/oce/src/deploy/runtime/openclaw-config-schema.json"


@pytest.fixture(autouse=True)
def restore():
    yield
    occ.use_transport(None)


def values(**kw) -> dict:
    spec = {"name": "Planner", "description": "Plans the work.", "model": "gpt-5.6-terra", "effort": "medium",
            "base_url": "https://api.openai.com/v1/"}  # fmt: skip
    return R.agent_values(**{**spec, **kw})


def test_names():
    assert R.ws_key(WS.upper()) == WS
    for bad in (None, "env", "../etc"):
        with pytest.raises(ValueError):
            R.ws_key(bad)
    assert R.namespace_name(WS) == "dw-01a27ee6dd07760486655af59696ae24"
    assert R.ws_of_namespace(R.namespace_name(WS)) == WS
    assert (
        R.ws_of_namespace(R.namespace_name(WS) + "-2") == WS
    ), "made again after a deleted one kept the name"
    for other in ("dw-env", "dw-livecheck", "engineering", R.namespace_name(WS) + "-x", ""):
        assert R.ws_of_namespace(other) is None
    assert R.agent_name("planner") == "planner", "the Agent's name in OCE is the agent key"


def test_agent_values_snapshot():
    assert values() == {
        "gateway": {"mode": "local", "bind": "lan", "http": {"endpoints": {"chatCompletions": {"enabled": True}}}},
        "models": {"providers": {"dw": {"api": "openai-responses", "baseUrl": "https://api.openai.com/v1",
                                        "apiKey": KEY_REF,
                                        "models": [{"id": "gpt-5.6-terra", "name": "gpt-5.6-terra", "reasoning": True,
                                                    "compat": {"supportedReasoningEfforts": ["medium"],
                                                               "reasoningEffortMap": {"off": "none"}}}]}}},
        "agents": {"defaults": {"model": {"primary": "dw/gpt-5.6-terra"},
                                "models": {"dw/gpt-5.6-terra": {"agentRuntime": {"id": "openclaw"}}},
                                "modelPolicy": {"allow": ["dw/gpt-5.6-terra"]}, "thinkingDefault": "medium",
                                "utilityModel": "", "skipBootstrap": True},
                   "entries": {"main": {"identity": {"name": "Planner"}, "description": "Plans the work."}}},
        "tools": {"profile": "minimal",
                  "deny": ["group:runtime", "gateway", "browser", "canvas", "nodes", "cron", "sessions_spawn",
                           "sessions_send", "web_search", "web_fetch"],
                  "exec": {"security": "deny"}},
    }  # fmt: skip
    assert "$include" not in json.dumps(values())


def test_name_and_description_in_the_main_entry():
    assert values(description="")["agents"]["entries"] == {"main": {"identity": {"name": "Planner"}}}
    assert len(values(description="x" * 900)["agents"]["entries"]["main"]["description"]) == 500
    assert R.conf_fp(values(name="Planner 2")) != R.conf_fp(values()), "a new name is a new Configuration"
    assert R.conf_fp(values(description="Other")) != R.conf_fp(values())


def test_environment_references_in_a_name_or_description_are_escaped():
    """ENV-REF-IN-NAME: the OpenClaw runtime replaces `${NAME}` in every configuration string. A person or a
    model writes the name and the description, so there it must stay text: no unset variable that stops every
    deploy, and no way to read OCE_MODEL_API_KEY into the agent's name."""
    cases = {"${A}": "$${A}", "x ${A:-b} y": "x $${A:-b} y", "$${A}": "$$${A}",
             "a${A}${B_2}": "a$${A}$${B_2}", "${A:-${B}}": "${A:-$${B}}",
             "${lower} ${A-b} ${A $5 $A {A}": "${lower} ${A-b} ${A $5 $A {A}"}  # fmt: skip
    for text, safe in cases.items():
        assert R.literal(text) == safe and live_refs(safe) == [], text
    assert live_refs("${A} $${B} ${C:-x}") == ["${A}", "${C:-x}"], "the check itself"
    main = values(name=KEY_REF, description="Deploys to ${TARGET_ENV}")["agents"]["entries"]["main"]
    assert main == {"identity": {"name": "$" + KEY_REF}, "description": "Deploys to $${TARGET_ENV}"}
    long = values(description="${A}" * 200)
    assert len(long["agents"]["entries"]["main"]["description"]) == 500 and live_refs(json.dumps(long)) == [
        KEY_REF
    ]
    assert live_refs(json.dumps(values(name=KEY_REF))) == [
        KEY_REF
    ], "only the provider's own apiKey reference"
    assert R.conf_fp(values(name="${A}")) != R.conf_fp(values(name="$${A}"))


def test_the_fake_refuses_an_environment_reference_outside_the_provider_key(monkeypatch):
    e = occ_env(monkeypatch, CONF)
    e.store.add("planner", WS, name="${OCE_MODEL_API_KEY}", description="Deploys to ${TARGET_ENV}")

    async def go():
        res = await occ_sync.sync_workspace(WS)
        raw = values()
        raw["agents"]["entries"]["main"]["description"] = "Deploys to ${TARGET_ENV}"  # as before the fix
        ns = e.store.ns[WS]["namespace_id"]
        with pytest.raises(occ.OccError) as refused:
            await occ.client().post(f"/namespaces/{ns}/configurations", {"kind": "agent", "values": raw})
        await settle()
        return res, refused.value

    res, refused = asyncio.run(go())
    assert res["errors"] == {} and [a["key"] for a in res["agents"]] == ["planner"], "the escaped values pass"
    stored = e.occ.configurations[e.store.row("planner")["configuration_id"]]["values"]
    assert stored["agents"]["entries"]["main"] == {"identity": {"name": "$${OCE_MODEL_API_KEY}"},
                                                   "description": "Deploys to $${TARGET_ENV}"}  # fmt: skip
    assert (refused.status, refused.code) == (400, "INVALID_REQUEST") and "description" in refused.message


def test_effort_none_and_no_efforts():
    off = values(effort="none", base_url=None)["agents"]["defaults"]
    assert off["thinkingDefault"] == "off", "effort none is OpenClaw's off, mapped back to OpenAI's none"
    plain = values(model="gpt-plain", effort=None, base_url=None)
    row = plain["models"]["providers"]["dw"]["models"][0]
    assert row == {"id": "gpt-plain", "name": "gpt-plain"}, "no reasoning, no compat"
    assert "thinkingDefault" not in plain["agents"]["defaults"]


def test_fingerprints():
    fp = R.key_fp(KEY, "https://api.openai.com/v1")
    assert (
        len(fp) == 16
        and KEY not in fp
        and fp == R.key_fp(KEY, None) == R.key_fp(KEY, "https://api.openai.com/v1/")
    )
    assert fp != R.key_fp(KEY + "x", None) and fp != R.key_fp(KEY, "https://proxy.example.com/v1")
    a = values(effort="low")
    assert R.conf_fp(a) == R.conf_fp(json.loads(json.dumps(a, sort_keys=True)))
    assert R.conf_fp(a) != R.conf_fp(values(effort="high"))
    assert R.deploy_fp(R.conf_fp(a), fp) != R.deploy_fp(
        R.conf_fp(a), R.key_fp("sk-other-key-000000000", None)
    )


def test_deploy_failure_texts():
    e = R.error_of(BILLING)
    assert e == {"code": "RUNTIME_MODEL_PROBE_FAILED", "message": BILLING["message"], "detail": "billing"}
    assert "no credits" in R.reason(e, "Planner", "m") and "platform.openai.com" in R.reason(
        e, "Planner", "m"
    )
    assert "OpenAI refused the key" in R.reason(
        {"code": "X", "detail": "AUTHENTICATION_FAILED"}, "Planner", "m"
    )
    assert "choose another model for Planner" in R.reason(
        {"code": "X", "detail": "no_model"}, "Planner", "gpt-z"
    )
    assert R.reason({"code": "DEPLOY_TIMEOUT"}, "Planner", "m") == (
        "Planner could not start in OpenClaw Enterprise (DEPLOY_TIMEOUT): try again"
    )
    assert "public, on port 443" in R.reason({"code": "RUNTIME_MODEL_PROBE_TIMEOUT"}, "Planner", "m")
    assert R.error_of(None)["code"] == "DEPLOY_FAILED"
    leaked = R.error_of({"code": "E", "message": f"bad key {KEY}"})
    assert KEY not in json.dumps(leaked)


def test_a_refused_occ_key_is_not_blamed_on_openai():
    """occ-401-blamed-on-openai: OCC's own 401 is about OCC_API_KEY, and a new key needs a restart."""
    said = R.reason({"code": "UNAUTHENTICATED", "message": "m", "detail": None}, "Planner", "m")
    assert said == R.OCC_KEY and "OCC_API_KEY" in said and "stop and start oce-svc" in said
    assert "OpenAI" not in said
    forbidden = R.reason({"code": "FORBIDDEN", "message": "m", "detail": None}, "Planner", "m")
    assert "OCC_API_KEY" in forbidden and "OpenAI" not in forbidden
    assert "OpenAI refused the key" not in R.reason({"code": "AUTHZ_CACHE", "detail": None}, "Planner", "m")


def test_no_key_in_any_configuration_sent(monkeypatch):
    """Every agent's values go to OCC with `${OCE_MODEL_API_KEY}`: the key only in the Source's `secret`."""
    env = occ_env(monkeypatch, CONF)
    env.store.add("planner", WS, name="Planner", description="Plans.")
    env.store.add("coder", WS, model="gpt-plain")
    env.store.add("quick", WS, effort="none")

    async def main():
        res = await occ_sync.sync_workspace(WS)
        await settle()
        return res

    res = asyncio.run(main())
    assert not res.get("error") and len(res["agents"]) == 3
    configs = env.occ.calls(path=r"/namespaces/[^/]+/configurations(/[^/]+)?")
    assert len(configs) == 3 and all(KEY not in json.dumps(c["json"]) for c in configs)
    for r in env.occ.requests:
        carries = KEY in json.dumps(r["json"]) or KEY in json.dumps(r["headers"])
        assert not carries or re.fullmatch(r"/namespaces/[^/]+/credential-sources(/[^/]+)?", r["path"]), r[
            "path"
        ]
    assert list(env.occ.secrets.values()) == [KEY]
    assert all(
        KEY not in json.dumps(row, default=str)
        for row in [*env.store.ns.values(), *env.store.agents.values()]
    )


# ---- the values against the schema OCE pins (the OCE checkout: `make oce-src`) ----
def _problems(schema: dict, root: dict, value, path: str = "") -> list[str]:
    """A small JSON Schema check, enough for our values: $ref, type, enum, const, properties, required,
    additionalProperties, propertyNames, items, anyOf / oneOf."""
    while "$ref" in schema:
        node = root
        for part in schema["$ref"].split("/")[1:]:
            node = node[part]
        schema = node
    for many in ("anyOf", "oneOf"):
        if many in schema:
            tries = [_problems(s, root, value, path) for s in schema[many]]
            return [] if any(not t for t in tries) else min(tries, key=len)
    kinds = {
        "object": dict,
        "array": list,
        "string": str,
        "boolean": bool,
        "number": (int, float),
        "integer": int,
    }
    want = schema.get("type")
    want = [want] if isinstance(want, str) else want or []
    if want and not any(isinstance(value, kinds[t]) for t in want if t in kinds):
        return [f"{path or '/'}: not {want}"]
    if "enum" in schema and value not in schema["enum"] or "const" in schema and value != schema["const"]:
        return [f"{path}: {value!r} is not allowed"]
    out: list[str] = []
    if isinstance(value, dict):
        props, extra = schema.get("properties") or {}, schema.get("additionalProperties", True)
        names = (schema.get("propertyNames") or {}).get("pattern")
        out += [f"{path}/{name}: missing" for name in schema.get("required") or [] if name not in value]
        for name, item in value.items():
            if names and not re.search(names, name):
                out.append(f"{path}/{name}: not an allowed name")
            if name in props:
                out += _problems(props[name], root, item, f"{path}/{name}")
            elif extra is False:
                out.append(f"{path}/{name}: unknown setting")
            elif isinstance(extra, dict):
                out += _problems(extra, root, item, f"{path}/{name}")
    if isinstance(value, list) and isinstance(schema.get("items"), dict):
        for i, item in enumerate(value):
            out += _problems(schema["items"], root, item, f"{path}/{i}")
    return out


@pytest.mark.skipif(not SCHEMA.is_file(), reason="no OCE checkout (make oce-src)")
def test_the_values_pass_the_pinned_schema():
    schema = json.loads(SCHEMA.read_text())["schema"]
    for v in (values(), values(description="", effort=None, model="gpt-plain"), values(effort="none")):
        assert _problems(schema, schema, v) == []
    wrong = values()
    wrong["agents"]["entries"]["main"]["prompt"] = "x"
    assert _problems(schema, schema, wrong) == [
        "/agents/entries/main/prompt: unknown setting"
    ], "the check bites"
