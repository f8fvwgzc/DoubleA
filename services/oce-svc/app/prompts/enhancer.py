"""Prompt enhancer (R36): a rough description → a structured layer-2 profile, for a person to review.

`agents.enhance_prompt` asks the model once (plan-style, JSON out) and returns the profile, its rendered text and
a unified diff against the current version. Nothing is saved here: a person accepts the diff first.
"""

import difflib
import json
import re
from typing import Any

from .assemble import render_profile

FIELDS = ("role", "goals", "do", "dont", "output_format", "examples")
INSTRUCTIONS = """You design system prompts for AI agents in DoubleA, a project tracker.
Turn the rough description into a precise agent profile. Be concrete and short; prefer checkable rules.
Reply with JSON only, no prose, exactly this shape:
{"key": "kebab-case-id", "name": "Short Name", "description": "one line",
 "role": "2-3 sentences: who the agent is and what it is for",
 "goals": ["..."], "do": ["..."], "dont": ["..."],
 "output_format": "how answers must look",
 "examples": [{"input": "...", "output": "..."}],
 "skills": ["task-breakdown"], "harness": "chat-safe | plan-safe | code-sandboxed"}"""


def request_text(description: str, name: str | None, current: dict | None, skills: list[str]) -> str:
    parts = [f"Rough description: {description.strip()}"]
    if name:
        parts.append(f"Name: {name}")
    if current:
        parts.append("Current profile (improve it, keep what is good):\n" + json.dumps(current, indent=1))
    if skills:
        parts.append(f"Known skills you may pick from: {', '.join(skills)}")
    return "\n\n".join(parts)


def parse(raw: str) -> dict[str, Any]:
    m = re.search(r"\{.*\}", raw, re.S)
    if not m:
        raise ValueError("the model did not return JSON")
    data = json.loads(m.group(0))
    profile = {f: data.get(f) for f in FIELDS}
    for f in ("goals", "do", "dont", "examples"):
        profile[f] = [x for x in (profile[f] or []) if x][:12]
    profile["role"] = str(profile["role"] or "").strip()
    if not profile["role"]:
        raise ValueError("profile has no role")
    key = re.sub(r"[^a-z0-9-]+", "-", str(data.get("key") or "").lower()).strip("-")[:79]
    return {
        "key": key if re.match(r"^[a-z][a-z0-9-]{1,78}$", key) else None,
        "name": str(data.get("name") or "").strip()[:200] or None,
        "description": str(data.get("description") or "").strip()[:500],
        "profile": profile,
        "skills": [str(s) for s in data.get("skills") or []][:10],
        "harness": str(data.get("harness") or "chat-safe"),
    }


def diff(old_body: str, new_body: str) -> str:
    return "".join(
        difflib.unified_diff(
            old_body.splitlines(keepends=True), new_body.splitlines(keepends=True), "current", "proposed"
        )
    )


def result(parsed: dict, name: str, old_body: str) -> dict:
    body = render_profile(parsed.get("name") or name, parsed["profile"])
    return {**parsed, "body": body, "diff": diff(old_body, body)}
