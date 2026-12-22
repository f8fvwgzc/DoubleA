"""The public way into OpenClaw Enterprise, as a browser takes it: DNS name, certificate, password sign-in, cookie."""

import contextlib
import http.client
import json
import socket
import ssl
import urllib.error
import urllib.request
from collections.abc import Callable, Iterator
from http.cookiejar import CookieJar

import cluster
from kube import Kube, env, need
from memory import OCE


def origin() -> str:
    domain, https = need("OCE_DOMAIN", "e.g. oce.example.com; the Console is console.<it>"), env(
        "OCE_HTTPS_PORT", "443"
    )
    return f"https://console.{domain}" + ("" if https == "443" else f":{https}")


def own_ca(kube: Kube) -> str:
    if env("OCE_TLS_ISSUER") or env("OCE_EDGE", "gateway") != "gateway":
        return ""
    return kube.secret(cluster.home(kube, cluster.CERTS), "oce-public-ca").get("ca.crt", "")


class Here(http.client.HTTPSConnection):
    """`*.localhost` is this computer (RFC 6761). Browsers know that, not every Linux does."""

    def connect(self) -> None:
        plain = socket.create_connection(("127.0.0.1", self.port), self.timeout)
        self.sock = self._context.wrap_socket(plain, server_hostname=self.host)


class HereHandler(urllib.request.HTTPSHandler):
    def https_open(self, req: urllib.request.Request):
        return self.do_open(Here, req, context=self._context)


@contextlib.contextmanager
def signed_in(kube: Kube) -> Iterator[Callable[..., tuple[int, dict]]]:
    """`call(method, path, body)` as the first administrator; signed out again at the end."""
    ctx = ssl.create_default_context()
    if ca := own_ca(kube):
        ctx.load_verify_locations(cadata=ca)
    here = env("OCE_DOMAIN").endswith(".localhost")
    way = (
        [HereHandler(context=ctx), urllib.request.ProxyHandler({})]
        if here
        else [urllib.request.HTTPSHandler(context=ctx)]
    )
    web = urllib.request.build_opener(*way, urllib.request.HTTPCookieProcessor(CookieJar()))

    def call(method: str, path: str, body: dict | None = None) -> tuple[int, dict]:
        req = urllib.request.Request(origin() + path, json.dumps(body).encode() if body is not None else None, method=method,
                                     headers={"origin": origin(), "content-type": "application/json"})  # fmt: skip
        try:
            with web.open(req, timeout=30) as r:
                status, raw = r.status, r.read()
        except urllib.error.HTTPError as e:
            status, raw = e.code, e.read()
        with contextlib.suppress(ValueError):
            return status, json.loads(raw)
        return status, {}

    password = kube.secret(OCE, "occ-bootstrap-credentials").get("admin-password", "")
    status, _ = call("POST", "/api/auth/sign-in/email",
                     {"email": need("OCE_ADMIN_EMAIL", "the Console's first administrator"), "password": password})  # fmt: skip
    if status != 200:
        raise PermissionError(
            f"the Console refused the administrator's sign-in ({status}); was the password changed?"
        )
    try:
        yield call
    finally:
        call("POST", "/api/auth/sign-out", {})
