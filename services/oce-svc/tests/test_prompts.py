"""Prompt assembly (docs/prompts.md): layer order, stable hash, enhancer parsing."""

import json

import pytest
from app.prompts import enhancer
from app.prompts.assemble import assemble, render_profile

HARNESS = {"key": "plan-safe", "runner": "oce", "output": "json", "sandbox": "read-only", "approval": "every-write",
           "network": "off", "max_output_tokens": 2000, "timeout_s": 600, "max_tool_calls": 20}  # fmt: skip
RULES = {"tools_allow": ["context_read"], "actions": ["comment.create"], "tools_deny": []}


def build(**over):
    args = dict(kind="propose", agent_name="Planner", profile_body=render_profile("Planner", {"role": "You plan."}),
                skills=[{"key": "task-breakdown", "name": "Task breakdown", "body": "Split it."}], harness=HARNESS,
                rules=RULES, tool_names=["issues_get", "tasks_propose"], context_pack={"issue": {"title": "Login"}},
                input_text="Propose tasks for issue ENG-1")  # fmt: skip
    return assemble(**{**args, **over})


def test_layers_in_order():
    a = build()
    names = [x["name"] for x in a.layers]
    assert names == ["base", "profile", "skills", "harness", "rules", "context", "input"]
    order = [a.system.index(s) for s in ("You plan.", "Split it.", "issues_get", "Login")]
    assert order == sorted(order), "profile < skills < rules < context"
    assert a.input == "Propose tasks for issue ENG-1"
    assert "Propose tasks for issue" not in a.system, "user input stays out of the system prompt"


def test_hash_is_stable_and_tracks_every_layer():
    assert build().hash == build().hash
    assert build(input_text="other").hash != build().hash
    assert build(tool_names=["issues_get"]).hash != build().hash
    assert build(context_pack=None).hash != build().hash


def test_context_pack_is_capped():
    a = build(context_pack={"blob": "x" * 50_000})
    assert len(a.system) < 30_000
    assert "(cut)" in a.system


def test_enhancer_parses_and_diffs():
    raw = "Sure:\n" + json.dumps({"key": "Release Notes!", "name": "Release notes", "role": "You write notes.",
                                  "goals": ["Short", ""], "do": ["Group by area"], "harness": "chat-safe"})  # fmt: skip
    p = enhancer.parse(raw)
    assert p["key"] == "release-notes"
    assert p["profile"]["goals"] == ["Short"]
    out = enhancer.result(p, "Release notes", "# Old\n")
    assert out["body"].startswith("#") and "-# Old" in out["diff"]


def test_enhancer_rejects_profile_without_role():
    with pytest.raises(ValueError):
        enhancer.parse('{"name": "x"}')
