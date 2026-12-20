"""Secrets at rest (app/utils/crypto.py) and the addresses oce-svc may call (app/utils/egress.py), R91."""

import asyncio
import socket
from types import SimpleNamespace as NS

import httpx
import pytest
from app.utils import crypto, egress
from app.utils.crypto import SecretsUnavailable
from app.utils.egress import EgressError
from cryptography.fernet import Fernet

CLIENT = httpx.AsyncClient


# ---- crypto ----
@pytest.fixture
def key(monkeypatch):
    def use(value: str) -> None:
        monkeypatch.setattr(crypto, "settings", lambda: NS(oce_secrets_key=value))

    use(Fernet.generate_key().decode())
    return use


def test_a_secret_is_sealed_and_opened_again(key):
    blobs = {crypto.seal("sk-ключ-123"), crypto.seal("sk-ключ-123")}
    assert len(blobs) == 2 and not any("sk-" in b for b in blobs)
    assert {crypto.reveal(b) for b in blobs} == {"sk-ключ-123"}


def test_another_key_or_a_changed_text_does_not_open_it(key):
    blob = crypto.seal("secret")
    with pytest.raises(SecretsUnavailable, match="Save the secret again"):
        crypto.reveal(blob[:-6] + "AAAA==")
    key(Fernet.generate_key().decode())
    with pytest.raises(SecretsUnavailable, match="OCE_SECRETS_KEY was changed"):
        crypto.reveal(blob)


def test_without_a_good_key_nothing_is_stored_and_the_text_names_the_setting(key):
    for value, why in (
        ("", "is not set"),
        ("short", "is not a Fernet key"),
        ("é" * 44, "is not a Fernet key"),
    ):
        key(value)
        for use in (crypto.seal, crypto.reveal):
            with pytest.raises(SecretsUnavailable, match=f"OCE_SECRETS_KEY {why}") as e:
                use("my-secret")
            assert "my-secret" not in str(e.value) and "short" not in str(e.value)


def test_a_hint_shows_at_most_four_characters_of_a_long_secret():
    assert crypto.hint(" sk-1234567890abcd ") == "…abcd"
    assert crypto.hint("12345678901") == crypto.hint("") == "set"


def test_a_digest_is_the_same_for_the_same_key_only():
    assert crypto.digest("a") == crypto.digest("a") != crypto.digest("b") and len(crypto.digest("a")) == 64


# ---- egress: which addresses ----
@pytest.fixture(autouse=True)
def allow(monkeypatch):
    def hosts(value: str) -> None:
        monkeypatch.setattr(egress, "settings", lambda: NS(oce_egress_allow_hosts=value))

    hosts("")
    monkeypatch.setattr(egress, "TRANSPORT", None)
    return hosts


@pytest.fixture
def dns(monkeypatch):
    """`dns("10.0.0.1", …)`: every name has these addresses. It returns the names that were looked up."""
    asked = []

    def use(*found):
        async def getaddrinfo(_, host, port, **kw):
            asked.append(host)
            if not found:
                raise socket.gaierror(8, "not known")
            return [(socket.AF_INET6 if ":" in ip else socket.AF_INET, 1, 6, "", (ip, port)) for ip in found]

        monkeypatch.setattr(asyncio.base_events.BaseEventLoop, "getaddrinfo", getaddrinfo)
        return asked

    return use


def check(url: str) -> str | None:
    return asyncio.run(egress.check(url))


PRIVATE = [
    "127.0.0.1", "127.8.8.8", "0.0.0.0", "10.0.0.1", "172.16.0.1", "192.168.1.1", "100.64.0.1", "198.18.0.1",
    "240.0.0.1",
    "255.255.255.255", "224.0.0.1", "169.254.1.1", "169.254.169.254", "169.254.170.2", "fd00:ec2::254",
    "::1", "::", "fe80::1",
    "fc00::1", "ff02::1", "::ffff:127.0.0.1", "::ffff:10.0.0.1", "::ffff:169.254.169.254",
    "::ffff:a9fe:a9fe", "2002:7f00:1::",
    "2002:a9fe:a9fe::", "64:ff9b:1::a00:1", "2001:db8::1",
]  # fmt: skip


@pytest.mark.parametrize("ip", PRIVATE)
def test_an_inside_address_is_refused_as_an_ip_and_behind_a_name(ip, dns):
    with pytest.raises(EgressError, match="is not a public address"):
        check(f"https://[{ip}]/x" if ":" in ip else f"https://{ip}/x")
    dns(ip)
    with pytest.raises(EgressError, match="looks-fine.example.com is not a public address"):
        check("https://looks-fine.example.com/x")


@pytest.mark.parametrize(
    "host",
    ["2130706433", "0x7f000001", "0x7f.1", "127.1", "0", "localhost", "LOCALHOST", "localhost.", "ⓛocalhost"],
)
def test_other_ways_to_write_loopback_are_refused(host):
    with pytest.raises(EgressError, match="is not a public address"):
        check(f"https://{host}/x")


def test_a_public_name_gives_the_address_to_connect_to(dns):
    dns("2606:4700::1111", "1.1.1.1")
    assert check("https://api.example.com/x") == "1.1.1.1"
    dns("2606:4700::1111")
    assert check("https://api.example.com/x") == "2606:4700::1111"
    dns("::ffff:8.8.8.8")
    assert check("https://api.example.com/x") == "::ffff:8.8.8.8"


def test_one_inside_address_among_public_ones_is_enough_to_refuse(dns):
    for found in (("1.1.1.1", "10.0.0.1"), ("10.0.0.1", "1.1.1.1"), ("1.1.1.1", "::1")):
        dns(*found)
        with pytest.raises(EgressError, match="is not a public address"):
            check("https://api.example.com/x")


def test_a_name_that_does_not_exist_says_so(dns):
    dns()
    with pytest.raises(EgressError, match="nowhere.example.com could not be resolved"):
        check("https://nowhere.example.com/")


@pytest.mark.parametrize("ip", ["64:ff9b::169.254.169.254", "64:ff9b::a00:1", "::10.0.0.1", "fec0::1"])
def test_more_ways_to_write_an_inside_address_in_ipv6(ip):
    with pytest.raises(EgressError, match="is not a public address"):
        check(f"https://[{ip}]/x")


@pytest.mark.parametrize("host", ["a" * 64 + ".example.com", "api..example.com"])
def test_a_name_that_cannot_exist_is_refused_like_an_unknown_one(host):
    with pytest.raises(EgressError):
        check(f"https://{host}/")


# ---- egress: which URLs ----
@pytest.mark.parametrize(("url", "why"), [
    ("ftp://example.com", "must start with https://"), ("file:///etc/passwd", "must start"),
    ("example.com", "must start"),
    ("https://", "must start"), ("gopher://127.0.0.1:6379/_x", "must start"),
    ("https://user:pass@example.com", "user name or password"),
    ("https://example.com@127.0.0.1/", "user name or password"), ("https://example.com/#x", "#fragment"),
    ("https://example.com:99999/", "not a valid URL"), ("https://[::1/", "not a valid URL"),
    ("http://example.com/", "http is only allowed for hosts in OCE_EGRESS_ALLOW_HOSTS")])  # fmt: skip
def test_a_url_that_can_never_be_used(url, why):
    with pytest.raises(EgressError, match=why):
        egress.parse(url)
    with pytest.raises(EgressError, match=why):
        check(url)


def test_the_port_comes_from_the_url_or_the_scheme(allow):
    allow("localhost")
    assert egress.parse("https://example.com/x") == ("https", "example.com", 443)
    assert egress.parse("https://example.com:8443") == ("https", "example.com", 8443)
    assert egress.parse("http://localhost/x") == ("http", "localhost", 80)


def test_a_url_with_a_control_character_is_refused():
    for url in (
        "https://example.com/a\tb",
        "https://exa\nmple.com/",
        "https://example.com/a b",
        "https://example.com/\x7f",
    ):
        with pytest.raises(EgressError):
            egress.parse(url)


def test_a_url_that_httpx_does_not_take_is_no_crash(monkeypatch, dns):
    dns("1.1.1.1")
    with pytest.raises(EgressError, match="not a valid URL"):
        send(monkeypatch, httpx.Response(200), url="https://ⓛocalhost/x")
    with pytest.raises(EgressError, match="cannot be sent"):
        send(monkeypatch, httpx.Response(200), headers={"Authorization": "Bearer ключ"})


def test_a_public_address_behind_nat64_is_fine(dns):
    dns("64:ff9b::8.8.8.8")
    assert check("https://api.example.com/") == "64:ff9b::8.8.8.8"


# ---- egress: the operator's list ----
def test_a_host_on_the_list_may_be_inside_and_plain_http(allow, dns):
    asked = dns("10.0.0.1")
    allow(" billing.team-a.svc , *.svc.cluster.local,127.0.0.1, ::1 ,")
    for url in ("http://billing.team-a.svc/x", "http://BILLING.team-a.svc:8080",
            "https://a.b.svc.cluster.local",
                "http://127.0.0.1:9", "http://[::1]:9"):  # fmt: skip
        assert check(url) is None
    assert asked == []  # used by name, as the cluster resolves it


def test_the_list_matches_whole_hosts_only(allow, dns):
    dns("10.0.0.1")
    allow("billing.svc,*.cluster.local")
    for host in (
        "billing.svc.evil.example",
        "xbilling.svc",
        "cluster.local",
        "a.cluster.local.evil.example",
        "10.0.0.1",
    ):
        with pytest.raises(EgressError, match="is not a public address"):
            check(f"https://{host}/")
        with pytest.raises(EgressError, match="http is only allowed"):
            check(f"http://{host}/")


# ---- egress: the call ----
def send(monkeypatch, answer, url="https://api.example.com:8443/v1/x?a=1", **kw):
    """`request` with httpx's real client on a fake network → (what went out, the answer)."""
    sent = []

    async def handler(r: httpx.Request) -> httpx.Response:
        sent.append(r)
        return await answer(r) if callable(answer) else answer

    monkeypatch.setattr(
        egress.httpx, "AsyncClient", lambda **c: CLIENT(**c | {"transport": httpx.MockTransport(handler)})
    )
    return sent, asyncio.run(egress.request("POST", url, **kw))


def test_it_connects_to_the_address_it_checked_and_tls_still_proves_the_name(monkeypatch, dns):
    asked = dns("1.1.1.1")
    sent, r = send(
        monkeypatch,
        httpx.Response(200, json={"ok": 1}),
        json={"b": 2},
        headers={"X-Key": "k"},
        params={"c": "3"},
    )
    assert r.json() == {"ok": 1} and asked == ["api.example.com"]
    out = sent[0]
    assert (out.url.host, out.url.port, out.url.path) == ("1.1.1.1", 8443, "/v1/x")
    assert (
        out.headers["host"] == "api.example.com:8443" and out.extensions["sni_hostname"] == "api.example.com"
    )
    assert out.headers["x-key"] == "k" and out.content == b'{"b":2}' and out.url.params["c"] == "3"


def test_a_redirect_is_returned_and_never_followed(monkeypatch, dns):
    dns("1.1.1.1")
    sent, r = send(monkeypatch, httpx.Response(302, headers={"location": "http://169.254.169.254/latest"}))
    assert r.status_code == 302 and len(sent) == 1


def test_a_refused_address_is_never_called(monkeypatch, dns):
    dns("169.254.169.254")
    with pytest.raises(EgressError):
        send(monkeypatch, lambda r: pytest.fail("called"))


def test_too_much_too_slow_and_not_there(monkeypatch, dns):
    dns("1.1.1.1")

    async def drip(_):
        await asyncio.sleep(30)

    async def gone(r):
        raise httpx.ConnectError("secret host detail", request=r)

    with pytest.raises(EgressError, match="larger than 2 MB"):
        send(monkeypatch, httpx.Response(200, content=b"x" * (egress.MAX_BODY + 1)))
    assert (
        len(send(monkeypatch, httpx.Response(200, content=b"x" * egress.MAX_BODY))[1].content)
        == egress.MAX_BODY
    )
    with pytest.raises(EgressError, match=r"no answer within 0\.05 s"):
        send(monkeypatch, drip, timeout_s=0.05)
    with pytest.raises(EgressError, match=r"^not reachable \(ConnectError\)$"):
        send(monkeypatch, gone)
