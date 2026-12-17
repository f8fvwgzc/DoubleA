"""Web search for agents (R87): OpenAI's hosted `web_search`, run by oce-svc with the workspace's own key.

Why here and not in the chat runtime or Codex: their built-in search would bypass Cedar and the run's event log. This tool
goes through the same bridge as every DoubleA tool (chat function tool, Codex `/mcp`), so Cedar decides
(`tool.web_search`, under `tools.read`), every call is a `tool.call` / `tool.result` event, and the search runs on
OpenAI's side: it works with the sandbox network off. The key and base URL come from the model router (R59: only
the workspace's enabled models); nothing about the key reaches the tool result or the logs.

Entries are plain tuples (name, description, JSON schema, gate, handler), like platform_tools.py.
"""

import logging
import re
from typing import Any

import httpx

from ..utils import models

log = logging.getLogger("oce.web")

TIMEOUT_S = 90
MAX_ANSWER = 6000
MAX_SOURCES = 12
DOMAIN = re.compile(r"^(?!-)[a-z0-9-]{1,63}(?<!-)(\.(?!-)[a-z0-9-]{1,63}(?<!-))+$")
INSTRUCTIONS = (
    "Search the web for the request. Answer in short plain text with the facts found, and say when sources "
    "disagree or nothing was found. Do not invent sources."
)


class WebSearchError(Exception):
    """A clean message for the model; never holds the key, headers or the upstream body."""


def _domains(raw: Any) -> list[str]:
    out = []
    for d in raw or []:
        d = str(d).strip().lower().removeprefix("https://").removeprefix("http://").split("/")[0]
        if DOMAIN.match(d) and d not in out:
            out.append(d)
    return out[:20]


def request_body(model: str, effort: str | None, query: str, domains: list[str]) -> dict:
    tool: dict = {"type": "web_search", "search_context_size": "medium"}
    if domains:
        tool["filters"] = {"allowed_domains": domains}
    body = {
        "model": model,
        "instructions": INSTRUCTIONS,
        "input": query,
        "tools": [tool],
        "tool_choice": "auto",
        "include": ["web_search_call.action.sources"],
        "max_output_tokens": 2000,
        "store": False,
    }
    if effort:  # the router only returns efforts the admin enabled for this model
        body["reasoning"] = {"effort": effort}
    return body


def parse(data: dict) -> dict:
    """Answer text + cited sources (url_citation annotations first, then the search call's sources)."""
    texts, sources, seen = [], [], set()

    def add(url: Any, title: Any) -> None:
        if isinstance(url, str) and url.startswith(("http://", "https://")) and url not in seen:
            seen.add(url)
            sources.append({"title": str(title or url)[:200], "url": url[:500]})

    searches = 0
    for item in data.get("output") or []:
        if item.get("type") == "web_search_call":
            searches += 1
            for s in (item.get("action") or {}).get("sources") or []:
                add(s.get("url"), s.get("title"))
        elif item.get("type") == "message":
            for part in item.get("content") or []:
                if part.get("type") == "output_text":
                    texts.append(part.get("text") or "")
                    for a in part.get("annotations") or []:
                        if a.get("type") == "url_citation":
                            add(a.get("url"), a.get("title"))
    cited = [s for s in sources if s["url"] in "".join(texts)] or sources
    rest = [s for s in sources if s not in cited]
    return {
        "answer": "\n".join(texts).strip()[:MAX_ANSWER],
        "sources": (cited + rest)[:MAX_SOURCES],
        "searches": searches,
    }


async def search(workspace_id: str, query: str, domains: list[str] | None = None) -> dict:
    route = await models.route(workspace_id, None, None)  # enabled models only
    body = request_body(route.model, route.effort, query, _domains(domains))
    try:
        async with httpx.AsyncClient(timeout=TIMEOUT_S) as http:
            r = await http.post(
                f"{route.base_url}/responses", json=body, headers={"Authorization": f"Bearer {route.api_key}"}
            )
    except httpx.HTTPError as e:
        log.warning("web_search transport error: %s", type(e).__name__)
        raise WebSearchError("web search is not reachable right now") from None
    if r.status_code != 200:
        log.warning("web_search upstream status %s", r.status_code)
        msg = {401: "the workspace OpenAI key was refused", 403: "the workspace OpenAI key may not use web search",
               429: "OpenAI rate limit or no credits left"}.get(r.status_code, f"web search failed ({r.status_code})")  # fmt: skip
        raise WebSearchError(msg)
    return parse(r.json())


async def _web_search(c, a: dict) -> Any:
    query = str(a.get("query") or "").strip()
    if not query:
        return {"error": "query is empty"}
    try:
        return await search(c.workspace_id, query[:1000], a.get("domains"))
    except WebSearchError as e:
        return {"error": str(e)}
    except (
        models.ModelError,
        models.ModelUnavailable,
    ) as e:  # not set up / settings changing: say so, don't fail
        return {"error": e.message}


SPECS = [
    (
        "web_search",
        "Search the public web (current facts, docs, releases, prices). Returns a short answer with source links. "
        "Optional domains limits the search to those sites, e.g. ['docs.python.org'].",
        {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "what to find, as a full question"},
                "domains": {"type": "array", "items": {"type": "string"}, "description": "only these sites"},
            },
            "required": ["query"],
            "additionalProperties": False,
        },
        ("tool", "web_search"),
        _web_search,
    ),
]
