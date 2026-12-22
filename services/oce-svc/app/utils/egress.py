"""Outgoing calls to addresses that were configured through `/v1` (R91): service adapters, an authz-svc, an OpenAI
base URL, plugin marketplaces, repositories and channels (R92).

Whoever may configure a namespace must not be able to read the cluster's inside through oce-svc. So an address must
be https and resolve to public addresses only, unless its host matches OCE_EGRESS_ALLOW_HOSTS (`billing.team-a.svc`,
`*.svc.cluster.local`, `localhost`), which the installation's operator sets. Such a host may also use http.

`request` connects to the address it checked (the name is not resolved a second time) and never follows a redirect.
"""

import asyncio
import fnmatch
import ipaddress
import socket
from typing import Any
from urllib.parse import urlsplit

lazy import httpx

from ..config import settings

TRANSPORT: Any = None  # tests: an httpx transport that answers instead of the network
MAX_BODY = 2_000_000
# IPv6 ranges whose last 32 bits are an IPv4 address: NAT64, and the old "IPv4-compatible" form
V4_IN_V6 = [ipaddress.ip_network(n) for n in ("64:ff9b::/96", "::/96")]


class EgressError(Exception):
    """The address is refused, or did not answer. The text is safe to show."""


def allowed_host(host: str) -> bool:
    patterns = [p.strip().lower() for p in settings().oce_egress_allow_hosts.split(",") if p.strip()]
    return any(fnmatch.fnmatchcase(host.lower(), p) for p in patterns)


def _public(address: str) -> bool:
    ip = ipaddress.ip_address(address)
    if isinstance(ip, ipaddress.IPv6Address):
        if ip.is_site_local:
            return False
        if v4 := ip.ipv4_mapped or ip.sixtofour:
            ip = v4
        elif any(ip in n for n in V4_IN_V6):
            ip = ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF)
    return ip.is_global and not ip.is_multicast


def parse(url: str) -> tuple[str, str, int]:
    """(scheme, host, port), or EgressError for an address that can never be used."""
    if any(c <= " " or c == "\x7f" for c in url):  # urlsplit drops some of them, httpx refuses them
        raise EgressError("the URL must not hold spaces, tabs or line breaks")
    try:
        u = urlsplit(url)
        host, port = u.hostname or "", u.port
    except ValueError:
        raise EgressError("not a valid URL") from None
    if u.scheme not in ("https", "http") or not host:
        raise EgressError("the URL must start with https://")
    if u.username is not None or u.password is not None:
        raise EgressError("the URL must not hold a user name or password: use the secret field")
    if u.fragment:
        raise EgressError("the URL must not have a #fragment")
    if u.scheme == "http" and not allowed_host(host):
        raise EgressError(f"{host}: http is only allowed for hosts in OCE_EGRESS_ALLOW_HOSTS; use https")
    return u.scheme, host, port or (443 if u.scheme == "https" else 80)


def origin(url: str) -> tuple[str, str | None, int | None]:
    """Where a secret goes: it may follow to another path, never to another one of these."""
    u = urlsplit(url)
    return u.scheme, u.hostname, u.port or {"https": 443, "http": 80}.get(u.scheme)


async def check(url: str) -> str | None:
    """Refuse an address that oce-svc must not call. → the IP to connect to; None: the host is on the operator's
    list, so its name is used as it is."""
    _, host, port = parse(url)
    if allowed_host(host):
        return None
    try:
        found = await asyncio.get_running_loop().getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except OSError, UnicodeError:  # UnicodeError: a name that cannot exist, e.g. a label over 63 characters
        raise EgressError(f"{host} could not be resolved") from None
    ips = [str(a[4][0]).split("%")[0] for a in found]
    if not ips or not all(_public(ip) for ip in ips):
        raise EgressError(f"{host} is not a public address: add it to OCE_EGRESS_ALLOW_HOSTS to allow it")
    return next((ip for ip in ips if ":" not in ip), ips[0])


async def request(method: str, url: str, *, headers: dict | None = None, json: Any = None,
                  params: dict | None = None, content: bytes | None = None, timeout_s: float = 30.0) -> httpx.Response:  # fmt: skip
    """One call to a configured address. Raises EgressError when it is refused, too slow, or gives too much."""
    ip = await check(url) if TRANSPORT is None else (parse(url) and None)
    try:
        target = httpx.URL(url)
    except httpx.InvalidURL:
        raise EgressError("not a valid URL") from None
    ext, head = {}, dict(headers or {})
    if ip:  # connect to the address that was checked; TLS still proves the name
        head["Host"] = target.netloc.decode()
        ext = {"sni_hostname": target.host}
        target = target.copy_with(host=ip)
    try:
        async with httpx.AsyncClient(timeout=timeout_s, transport=TRANSPORT, follow_redirects=False,
                                     trust_env=False) as c:  # fmt: skip
            async with asyncio.timeout(timeout_s):
                async with c.stream(
                    method, target, headers=head, json=json, params=params, content=content, extensions=ext
                ) as r:
                    body = bytearray()
                    async for part in r.aiter_bytes():
                        body += part
                        if len(body) > MAX_BODY:
                            raise EgressError("the answer is larger than 2 MB")
                    # the body is decoded already, so the headers that describe its encoding must go
                    kept = [(k, v) for k, v in r.headers.multi_items()
                            if k.lower() not in ("content-encoding", "content-length", "transfer-encoding")]  # fmt: skip
                    return httpx.Response(r.status_code, headers=kept, content=bytes(body), request=r.request)
    except UnicodeError:
        raise EgressError("a header holds characters that cannot be sent: is the secret right?") from None
    except TimeoutError, httpx.TimeoutException:
        raise EgressError(f"no answer within {timeout_s:g} s") from None
    except httpx.HTTPError as e:
        raise EgressError(f"not reachable ({type(e).__name__})") from None
