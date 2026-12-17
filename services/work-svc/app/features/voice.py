"""Voice in the agent chat (R82). The workspace's OpenAI key (Organization settings, else the `.env` fallback) stays
on the server: it is never logged or returned, and OpenAI's error texts are not passed on when they could echo it.

- Voice note: the browser records (webm / ogg), we transcribe with `gpt-transcribe`
  (`POST {base}/audio/transcriptions`, `languages[]` hints) and the text goes into the composer.
- Live voice: we mint a short-lived Realtime key (`POST {base}/realtime/client_secrets`); the browser opens WebRTC
  to `calls_url` (`{base}/realtime/calls`, the same base the key came from) with it. The voice model only talks: every lookup or action goes
  through its `ask_agent` tool, which the browser answers with a normal `POST /chat` turn (same chat, agent,
  approval mode, model, skills), so Cedar, approvals and run history apply as for typed chat.
Model ids checked against OpenAI's docs on 2026-12-17: `gpt-realtime-2.1` (gpt-realtime-2 shuts down 2027-06-01).
"""

import logging
import re

from fastapi import APIRouter, Depends, Form, HTTPException, Response, UploadFile
from sqlalchemy.ext.asyncio import AsyncSession
lazy import httpx

from ..config import settings
from ..db import get_db
from ..middleware.principal import Principal, current
from ..schemas import RealtimeIn, RealtimeSessionOut, TranscriptOut
from ..utils.flags import agentic_enabled
from . import agent_chats, agent_models, agents
from .files import clean_path

router = APIRouter(prefix="/api/v1/agentic/voice", tags=["voice"], dependencies=[Depends(agentic_enabled)])
log = logging.getLogger("voice")
MAX_AUDIO = 25 * 1024 * 1024
SECRET_TTL_S = 300  # the browser connects at once; the call itself may last longer
VOICE = "marin"
ASK_AGENT = {
    "type": "function",
    "name": "ask_agent",
    "description": "Ask the DoubleA agent. It reads and changes the person's work (issues, tasks, projects, "
    "iterations, code) within their permissions. Pass the request in the person's own words.",
    "parameters": {"type": "object", "properties": {"request": {"type": "string", "description": "What to ask"}},
                   "required": ["request"]},
}  # fmt: skip
INSTRUCTIONS = """You are the voice of "{name}", an agent in DoubleA, a work tracker. {about}
Speak briefly and naturally, in the person's language.
For anything about their work (issues, tasks, projects, iterations, people, code, status) and for every action,
call ask_agent with the person's request in their own words, then tell them the answer in a sentence or two.
Never say you looked something up or did something unless ask_agent's answer says so. Never invent ids or numbers.
If ask_agent says an action waits for approval, ask the person to accept or decline it on screen."""


def _clean(text: str, key: str) -> str:
    """OpenAI's error text without anything key-like."""
    return re.sub(r"\b(sk|ek)-[A-Za-z0-9_*.\-]+", "[key]", text.replace(key, "[key]"))[:300]


def _fail(r, key: str, what: str) -> HTTPException:
    if r.status_code in (401, 403):
        return HTTPException(
            502, "OpenAI rejected the workspace's API key: check Organization settings → OpenAI"
        )
    try:
        msg = (r.json().get("error") or {}).get("message") or ""
    except ValueError, AttributeError:
        msg = ""
    status = 422 if r.status_code in (400, 413, 415, 422) else 502
    return HTTPException(
        status, f"OpenAI {what} failed ({r.status_code}){': ' + _clean(msg, key) if msg else ''}"
    )


async def _post(url: str, key: str, what: str, seconds: float, **kw) -> dict:
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(seconds, connect=10)) as c:
            r = await c.post(url, headers={"Authorization": f"Bearer {key}"}, **kw)
    except httpx.HTTPError as e:
        raise HTTPException(503, f"OpenAI unreachable for {what}: {type(e).__name__}") from e
    if r.status_code >= 400:
        log.warning("openai %s answered %s", what, r.status_code)
        raise _fail(r, key, what)
    try:
        return r.json()
    except ValueError as e:
        raise HTTPException(502, f"OpenAI {what}: the answer was not JSON") from e


@router.post("/transcribe")
async def transcribe_voice(
    file: UploadFile,
    languages: list[str] = Form(default=[], max_length=5),
    p: Principal = Depends(current),
    db: AsyncSession = Depends(get_db),
) -> TranscriptOut:
    """A voice note (webm, ogg, mp3, m4a, wav; at most 25 MB) → its text. `languages`: ISO-639-1 hints ("en")."""
    ws = await agents.in_workspace(db, p, "agent.use")
    conf = await agent_models.openai_conf(db, ws)
    key = agent_models.require_key(conf)
    if bad := [x for x in languages if not re.fullmatch(r"[a-z]{2}", x)]:
        raise HTTPException(422, f"languages are ISO-639-1 codes like 'en', not '{bad[0][:10]}'")
    data = await file.read(MAX_AUDIO + 1)
    if len(data) > MAX_AUDIO:
        raise HTTPException(413, "audio too large (max 25 MB)")
    if not data:
        raise HTTPException(422, "the recording is empty")
    name, _ = clean_path(None, file.filename or "voice.webm")
    form: dict = {"model": settings().openai_transcribe_model, "response_format": "json"}
    if languages:
        form["languages[]"] = list(dict.fromkeys(languages))  # httpx sends one field per value
    files = {"file": (name, data, file.content_type or "audio/webm")}
    d = await _post(
        f"{conf['base_url']}/audio/transcriptions", key, "transcription", 120, data=form, files=files
    )
    return TranscriptOut(text=str(d.get("text") or "").strip())


@router.post("/realtime")
async def create_voice_session(
    body: RealtimeIn, response: Response, p: Principal = Depends(current), db: AsyncSession = Depends(get_db)
) -> RealtimeSessionOut:
    """An ephemeral key for one live voice call with this agent (and chat). Not cached anywhere."""
    response.headers["Cache-Control"] = "no-store"
    ws = await agents.in_workspace(db, p, "agent.use")
    agent = await agents.find(db, ws, body.agent_key)
    if body.chat_id:
        await agent_chats.owned(db, p, body.chat_id)
    conf = await agent_models.openai_conf(db, ws)
    key = agent_models.require_key(conf)
    model = settings().openai_realtime_model
    about = " ".join((agent.description or "").split())[:500]
    about = about + "." if about and not about.endswith((".", "!", "?")) else about
    session = {"type": "realtime", "model": model, "instructions": INSTRUCTIONS.format(name=agent.name, about=about),
               "audio": {"output": {"voice": VOICE}}, "tools": [ASK_AGENT], "tool_choice": "auto"}  # fmt: skip
    payload = {"expires_after": {"anchor": "created_at", "seconds": SECRET_TTL_S}, "session": session}
    d = await _post(f"{conf['base_url']}/realtime/client_secrets", key, "realtime session", 30, json=payload)
    secret = d.get("client_secret") if isinstance(d.get("client_secret"), dict) else {}
    value, expires = d.get("value") or secret.get("value"), d.get("expires_at") or secret.get("expires_at")
    if not value or not expires:
        raise HTTPException(502, "OpenAI realtime session: no client secret in the answer")
    # The call goes where the secret was minted: an ephemeral key only works on its own base URL
    return RealtimeSessionOut(client_secret=value, expires_at=int(expires), calls_url=f"{conf['base_url']}/realtime/calls",
                              model=(d.get("session") or {}).get("model") or model)  # fmt: skip
